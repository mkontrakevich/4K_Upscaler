// Reconstruct missing review metadata from the canonical archived artifact.
// Never approve/reject a candidate or dispatch a generator from this module.
export async function recoverReviewReceipt(bucket, job, validateProtected) {
  if (job?.status !== "review" || job.decision || !job.id || !job.access_hash || !(Number(job.result_bytes)>0)) return null;
  const protectedMode = ["portrait_lock","text_lock","selective_text_lock"].includes(job.mode);
  const kind = protectedMode ? "RESULT" : "DONOR_RAW";
  const prefix = `archive/jobs/${job.id}/${kind}/`;
  const name = String(job.result_key||"").split("/").pop();
  const sha = String(job.result_checksum_sha256||"");
  if (!name && !/^[a-f0-9]{64}$/.test(sha)) return null;
  const listed = await bucket.list({prefix,limit:1000});
  if (listed.truncated) return null; // ambiguous history: leave the job protected
  const candidates = [];
  for (const entry of listed.objects || []) {
    if (!entry.key.startsWith(prefix) || Number(entry.size)!==Number(job.result_bytes)) continue;
    const h = await bucket.head(entry.key);
    const m = h?.customMetadata || {};
    const digest = String(m.sha256||"");
    const mime = String(h?.httpMetadata?.contentType||"");
    if (!h || Number(h.size)!==Number(job.result_bytes) ||
      m.job_id!==job.id || m.job_access_hash!==job.access_hash || m.kind!==kind ||
      m.status!=="review" || !/^image\//.test(mime) ||
      !/^[a-f0-9]{64}$/.test(digest) || (name && m.original_name!==name) ||
      (sha && sha!==digest) || (protectedMode && !validateProtected(job,digest))) continue;
    candidates.push({key:entry.key,h,digest,mime});
  }
  if (candidates.length!==1) return null;
  const {key,h,digest,mime}=candidates[0];
  return {
    ...job,
    result_key:null,
    ...(protectedMode ? {archive_result_key:key} : {archive_donor_keys:[...new Set([...(job.archive_donor_keys||[]),key])]}),
    result_checksum_sha256:digest,
    result_content_type:mime,
    result_persisted_at:h.customMetadata.archived_at||h.uploaded?.toISOString?.()||new Date().toISOString(),
    result_persist_source:"archive_receipt_reconciliation",
    review_detached_from_container:true,
    container_dispatched:false,
    result_sync_warning:null,
  };
}

export function dispatchFailureDiagnostic(message, attempted) {
  const raw=String(message||"");
  if (attempted) return {
    code:"CONTAINER_DISPATCH_UNCERTAIN",summary:"Передача задания не подтверждена процессором.",
    action:"Проверьте статус задачи. Автоматический повтор платного вызова заблокирован.",retryable:false,route:"container/jobs/start"
  };
  if (/processor_(?:recycle|rollout)_waiting_for_inflight_job/.test(raw)) return {
    code:"PROCESSOR_ACTIVE_JOB_HOLD",summary:"Контейнер занят сохранением или обработкой другого задания.",
    action:"Дождитесь освобождения процессора и повторите запуск. Генератор ещё не вызывался.",retryable:true,route:"processor/prestart"
  };
  if (/Maximum number of running container instances exceeded|capacity_recovery/i.test(raw)) return {
    code:"PROCESSOR_CAPACITY_HOLD",summary:"Доступная ёмкость контейнеров исчерпана.",
    action:"Дождитесь освобождения существующего контейнера; генератор не вызывался.",retryable:true,route:"processor/capacity"
  };
  if (/text_mask_artifact_lineage_failed/i.test(raw)) return {
    code:"PROCESSOR_TEXT_MASK_LINEAGE_HOLD",summary:"Маска защиты не соответствует сохранённому исходнику.",
    action:"Повторно проверьте исходную маску и её SHA; генератор не вызывался.",retryable:false,route:"r2/text-mask"
  };
  if (/PROCESSOR_SHARED_SECRET|OPENROUTER_API_KEY.*not configured/.test(raw)) return {
    code:"PROCESSOR_CONFIGURATION_HOLD",summary:"Не настроена обязательная конфигурация процессора.",
    action:"Администратор должен проверить привязки и секреты без вывода их значений.",retryable:false,route:"processor/configuration"
  };
  if (/container_build_mismatch|health_mismatch/.test(raw)) return {
    code:"PROCESSOR_HEALTH_MISMATCH",summary:"Контейнер не прошёл проверку версии или готовности.",
    action:"Повторите запуск после восстановления контейнера. Генератор ещё не вызывался.",retryable:true,route:"processor/healthz"
  };
  if (/source_missing|source.*integrity/i.test(raw)) return {
    code:"PROCESSOR_SOURCE_UNAVAILABLE",summary:"Исходник не найден или не прошёл контроль целостности.",
    action:"Восстановите исходный файл и повторите запуск.",retryable:false,route:"r2/source"
  };
  return {code:"PROCESSOR_PRESTART_FAILED",summary:"Не удалось подготовить облачный процессор.",
    action:"Повторите запуск. Запрос к генератору не отправлялся.",retryable:true,route:"processor/prestart"};
}

