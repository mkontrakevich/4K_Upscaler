from __future__ import annotations

import base64
import hashlib

import json
import mimetypes
import os
import re
import shutil
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote
from typing import Any

import cloudflare_bridge as bridge
import editorial_tech_service
from portrait_source_lock import portrait_master, text_master, selective_text_master, decode_text_masks, read_text_mask_prefix


STARTED_AT = time.time()
CONTAINER_BUILD_ID = os.environ.get("MG4K_CONTAINER_BUILD_ID", "unknown").strip() or "unknown"
RESULT_PERSIST_ATTEMPTS = max(1, int(os.environ.get("MG4K_RESULT_PERSIST_ATTEMPTS", "5")))
RESULT_PERSIST_RETRY_SECONDS = max(0.25, float(os.environ.get("MG4K_RESULT_PERSIST_RETRY_SECONDS", "3")))
PAID_START_STABILIZATION_SECONDS = max(
    0.0,
    float(os.environ.get("MG4K_PAID_START_STABILIZATION_SECONDS", "90")),
)
JOBS_ROOT = Path(os.environ.get("MG4K_JOBS_ROOT", "/tmp/mg4k-jobs")).resolve()
JOBS_ROOT.mkdir(parents=True, exist_ok=True)

_STATE_LOCK = threading.RLock()
_JOBS: dict[str, dict[str, Any]] = {}
_DECISION_EVENTS: dict[str, threading.Event] = {}
_RUNNERS: dict[str, threading.Thread] = {}
_STARTING: set[str] = set()  # in-progress HTTP admission; not a processing slot
_PROCESSING_LOCK = threading.Lock()


def _state_file(job_id: str) -> Path:
    return JOBS_ROOT / job_id / "service_state.json"


def _save_state(job_id: str) -> None:
    with _STATE_LOCK:
        state = dict(_JOBS.get(job_id) or {})
    path = _state_file(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.partial")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _set_state(job_id: str, **updates: Any) -> dict[str, Any]:
    with _STATE_LOCK:
        state = _JOBS.setdefault(job_id, {"id": job_id})
        state.update(updates)
        state["updated_at"] = time.time()
        result = dict(state)
    _save_state(job_id)
    return result


def _public_state(job_id: str) -> dict[str, Any] | None:
    with _STATE_LOCK:
        state = _JOBS.get(job_id)
        if not state:
            return None
        classified = _classify_failure(state.get("error"), state.get("diagnostic_excerpt")) if (state.get("error") or state.get("diagnostic_excerpt")) else {}
        return {
            "id": job_id,
            "build_id": CONTAINER_BUILD_ID,
            "status": state.get("status", "queued"),
            "stage": state.get("stage", "queued"),
            "progress": int(state.get("progress", 0) or 0),
            "error": state.get("error"),
            "diagnostic_excerpt": state.get("diagnostic_excerpt"),
            "validation": state.get("validation"),
            "decision": state.get("decision"),
            "result_available": bool(state.get("result_path") and Path(str(state.get("result_path"))).is_file()),
            "result_persisted": bool(state.get("result_persisted")),
            "result_persist_attempts": int(state.get("result_persist_attempts", 0) or 0),
            "result_persist_warning": state.get("result_persist_warning"),
            "provider_cost_usd": state.get("provider_cost_usd"),
            "provider_request_count": int(state.get("provider_request_count", 0) or 0),
            "provider_cost_complete": bool(state.get("provider_cost_complete")),
            "provider_cost_provider": state.get("provider_cost_provider"),
            "diagnostic_code": classified.get("code"),
            "diagnostic_layer": classified.get("layer"),
            "diagnostic_summary": classified.get("summary"),
            "diagnostic_action": classified.get("action"),
            "diagnostic_retryable": classified.get("retryable"),
            "diagnostic_http_status": classified.get("http_status"),
            "diagnostic_provider_model": classified.get("provider_model"),
            "diagnostic_routing_step": classified.get("routing_step"),
        }


def _classify_failure(error_text: str | None, diagnostic_excerpt: str | None = None) -> dict[str, Any]:
    text = "\n".join(part for part in [str(error_text or ""), str(diagnostic_excerpt or "")] if part).strip()
    lowered = text.casefold()

    http_status = None
    match = re.search(r"HTTP\s+(\d{3})", text, flags=re.I)
    if match:
        try:
            http_status = int(match.group(1))
        except ValueError:
            http_status = None

    model = None
    model_match = re.search(r"\b(google/[a-z0-9._-]+|openai/[a-z0-9._-]+|anthropic/[a-z0-9._-]+|[a-z0-9._-]+/[a-z0-9._-]+)\b", text, flags=re.I)
    if model_match:
        model = model_match.group(1)

    routing_step = None
    route_match = re.search(r'"failed_routing_step"\s*:\s*"([^"]+)"', text)
    if route_match:
        routing_step = route_match.group(1)

    result = {
        "code": "PIPELINE_RUNTIME_ERROR",
        "layer": "pipeline",
        "summary": "Сбой внутри контура обработки.",
        "action": "Откройте DEBUGGER и сохраните диагностический пакет. Повтор запуска допустим только после проверки причины.",
        "retryable": False,
        "http_status": http_status,
        "provider_model": model,
        "routing_step": routing_step,
    }

    if "portrait_" in lowered:
        result.update({"code":"PORTRAIT_LOCK_HOLD","layer":"portrait_source_lock",
                       "summary":"Портрет не прошёл техническую проверку",
                       "action":"Проверьте исходный файл. Генерация не запускалась.", "retryable":False})
    elif "this model is not available in your region" in lowered or "geo restrictions" in lowered:
        result.update({
            "code": "PROVIDER_REGION_BLOCKED",
            "layer": "openrouter_routing",
            "summary": "OpenRouter отклонил модель из-за регионального ограничения точки выполнения.",
            "action": "Повтор с тем же маршрутом бессмыслен. Нужен другой доступный endpoint/model route либо перенос генеративного вызова в разрешённый регион.",
            "retryable": False,
            "http_status": http_status or 403,
        })
    elif http_status == 429 or "rate limit" in lowered or "too many requests" in lowered:
        result.update({
            "code": "PROVIDER_RATE_LIMIT",
            "layer": "provider",
            "summary": "Провайдер ограничил частоту запросов.",
            "action": "Подождите и повторите позже. Автоматический бесконечный retry запрещён.",
            "retryable": True,
            "http_status": http_status or 429,
        })
    elif http_status in {401, 403} and ("key" in lowered or "auth" in lowered or "unauthorized" in lowered):
        result.update({
            "code": "PROVIDER_AUTH_FAILED",
            "layer": "provider_auth",
            "summary": "Провайдер отклонил авторизацию API.",
            "action": "Проверьте серверный OpenRouter credential и его права. Ключ в UI не выводится.",
            "retryable": False,
        })
    elif "provider_credit_check_unavailable" in lowered:
        result.update({"code":"PROVIDER_CREDIT_CHECK_UNAVAILABLE","layer":"provider_billing",
                       "summary":"Проверка кредитов недоступна","retryable":False})
    elif http_status == 402 or "insufficient" in lowered and ("credit" in lowered or "balance" in lowered):
        result.update({
            "code": "PROVIDER_CREDITS_EXHAUSTED",
            "layer": "provider_billing",
            "summary": "Недостаточно кредитов у API-провайдера.",
            "action": "Проверьте баланс OpenRouter перед новым платным запуском.",
            "retryable": False,
        })
    elif "timeout" in lowered or "timed out" in lowered:
        result.update({
            "code": "PROVIDER_TIMEOUT",
            "layer": "provider_network",
            "summary": "API-провайдер не ответил в установленный таймаут.",
            "action": "Проверьте сеть и состояние провайдера. Допустим ограниченный повтор.",
            "retryable": True,
        })
    elif http_status is not None and 500 <= http_status <= 599:
        result.update({
            "code": "PROVIDER_UPSTREAM_ERROR",
            "layer": "provider",
            "summary": f"Провайдер вернул HTTP {http_status}.",
            "action": "Это внешний upstream-сбой. Сохраните диагностику и повторите позднее.",
            "retryable": True,
        })
    elif "container" in lowered and ("restart" in lowered or "destroy" in lowered or "lost" in lowered):
        result.update({
            "code": "CONTAINER_STATE_LOST",
            "layer": "cloudflare_container",
            "summary": "Потеряно состояние временного Cloudflare Container.",
            "action": "Проверьте наличие сохранённого RESULT. Не запускайте платную регенерацию автоматически.",
            "retryable": False,
        })

    return result


def _safe_pipeline_tail(path: Path, max_chars: int = 5000) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""
    # Never expose credentials or embedded image payloads in cloud diagnostics.
    text = re.sub(r"sk-or-v1-[A-Za-z0-9_-]+", "<OPENROUTER_KEY_REDACTED>", text)
    text = re.sub(r"Bearer\s+[A-Za-z0-9._-]+", "Bearer <REDACTED>", text, flags=re.I)
    text = re.sub(r"data:image/[^;]+;base64,[A-Za-z0-9+/=]+", "<EMBEDDED_IMAGE_REDACTED>", text)
    return text[-max_chars:].strip()


def _wait_for_decision(job_id: str) -> str:
    event = _DECISION_EVENTS.setdefault(job_id, threading.Event())
    while True:
        event.wait(timeout=2.0)
        with _STATE_LOCK:
            decision = str((_JOBS.get(job_id) or {}).get("decision") or "")
        if decision in {"approve", "reject", "skip"}:
            return decision


def _wait_for_paid_generation_stability(job_id: str) -> None:
    """Do not enter the paid generation path during a fresh Container rollout.

    Cloudflare can terminate a newly started Container while overlapping
    deployments settle. Waiting until the Container has remained alive for a
    minimum uptime makes that termination happen before the paid API path.
    """
    required = max(0.0, PAID_START_STABILIZATION_SECONDS)
    if required <= 0:
        return

    deadline = STARTED_AT + required
    while True:
        remaining = deadline - time.time()
        if remaining <= 0:
            _set_state(
                job_id,
                status="processing",
                stage="paid_generation_stability_verified",
                progress=23,
                rollout_stabilization_remaining_seconds=0,
            )
            return

        _set_state(
            job_id,
            status="processing",
            stage="processor_stabilizing_before_paid_generation",
            progress=22,
            rollout_stabilization_remaining_seconds=max(1, int(remaining + 0.999)),
        )
        time.sleep(min(2.0, remaining))



def _persist_candidate_to_worker(
    job_id: str,
    path: Path,
    validation: dict[str, Any] | None,
    status: str,
    progress_value: int,
    cost_summary: dict[str, Any] | None = None,
) -> None:
    """Persist RESULT to Worker/R2 while the Container is definitely alive.

    This is deliberately executed before human review/final completion so the
    generated bytes no longer depend on the lifetime of the ephemeral
    Container. It does not invoke the generation pipeline.
    """
    token = os.environ.get("MG4K_PROCESSOR_TOKEN", "").strip()
    if not token:
        raise RuntimeError("MG4K_PROCESSOR_TOKEN is missing; RESULT cannot be persisted safely.")

    attempts = max(1, RESULT_PERSIST_ATTEMPTS)
    last_error = ""
    for attempt in range(1, attempts + 1):
        _set_state(
            job_id,
            status="processing",
            stage="result_persist_r2" if attempt == 1 else "result_persist_retry",
            progress=progress_value,
            result_path=str(path),
            result_persisted=False,
            result_persist_attempts=attempt,
            result_persist_warning=last_error or None,
        )
        try:
            bridge.upload_candidate(token, job_id, path, validation, status, cost_summary=cost_summary)
            _set_state(
                job_id,
                result_persisted=True,
                result_persist_warning=None,
                result_persist_attempts=attempt,
            )
            return
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            _set_state(
                job_id,
                result_persisted=False,
                result_persist_warning=last_error[:1200],
                result_persist_attempts=attempt,
            )
            if attempt < attempts:
                time.sleep(max(0.25, RESULT_PERSIST_RETRY_SECONDS))

    raise RuntimeError(
        f"RESULT was generated but Worker/R2 persistence failed after {attempts} attempts: {last_error}"
    )


def _process_portrait_job(job_id: str, source_path: Path, job_dir: Path, text=False) -> None:
    """Dedicated zero-generation path; never enters donor pipeline."""
    cost = {"cost_usd": 0.0, "request_count": 0, "complete": True, "provider": "local"}
    _set_state(job_id, status="processing", stage="portrait_waiting", progress=13,
               provider_cost_usd=0.0, provider_request_count=0,
               provider_cost_complete=True, provider_cost_provider="local")
    with _PROCESSING_LOCK:
        _set_state(job_id, stage="portrait_source_restore", progress=25)
        candidate = job_dir / "portrait" / ("TEXT_LOCK_4K.png" if text else "PORTRAIT_LOCK_4K.png")
        validation = text_master(source_path, candidate) if text else portrait_master(source_path, candidate)
        _set_state(job_id, stage="portrait_source_qa", progress=80, validation=validation)
    _persist_candidate_to_worker(job_id, candidate, validation, "review", 88, cost_summary=cost)
    _set_state(job_id, status="review", stage="awaiting_approval", progress=90,
               result_path=str(candidate), result_persisted=True, validation=validation, error=None)
    decision = _wait_for_decision(job_id)
    if decision != "approve":
        _set_state(job_id, status="skipped" if decision=="skip" else "failed",
                   stage="skipped_by_user" if decision=="skip" else "rejected",
                   progress=100, error=None if decision=="skip" else "rejected_by_user")
        return
    # Worker approval refers to exactly the persisted bytes, never reprocess them.
    _persist_candidate_to_worker(job_id, candidate, validation, "done", 99, cost_summary=cost)
    _set_state(job_id, status="done", stage="final", progress=100, validation=validation,
               result_path=str(candidate), result_persisted=True, error=None)


def _process_job(job_id: str) -> None:
    job_dir = JOBS_ROOT / job_id
    source_dir = job_dir / "source"
    log_file = job_dir / "bridge_pipeline.log"

    try:
        with _STATE_LOCK:
            job = dict(_JOBS[job_id])

        source_path = Path(str(job.get("source_path") or ""))
        if not source_path.is_file():
            raise RuntimeError(f"Container source is missing: {source_path}")

        if job.get("mode") == "portrait_lock":
            _process_portrait_job(job_id, source_path, job_dir)
            return
        if job.get("mode") == "text_lock":
            _process_portrait_job(job_id, source_path, job_dir, text=True)
            return

        env = bridge.pipeline_env(source_dir, job)

        # Only compute-heavy pipeline phases are serialized. Human review must
        # never hold the processing slot, otherwise one image waiting for an
        # operator decision blocks every later image at runner_started.
        _set_state(
            job_id,
            status="processing",
            stage="waiting_for_processing_slot",
            progress=13,
            error=None,
        )
        with _PROCESSING_LOCK:
            _set_state(job_id, status="processing", stage="source_received", progress=15, error=None)

            _set_state(job_id, status="processing", stage="prepare_generation_state", progress=20)
            init_rc = bridge.run_pipeline(["--limit", "1"], env, log_file)
            active = bridge.active_state(source_dir)
            status = str(active.get("status") or "")
            if status != "AWAITING_EXPLICIT_DONOR_GENERATION":
                raise RuntimeError(
                    "Pipeline preparation did not reach AWAITING_EXPLICIT_DONOR_GENERATION. "
                    f"exit={init_rc}; state={status or 'unknown'}"
                )

            _wait_for_paid_generation_stability(job_id)

            _set_state(job_id, status="processing", stage="nano_banana_generation", progress=24)
            generation_rc = bridge.run_pipeline(
                ["--limit", "1", "--force-generation", "--donor-only", "--auto-generate-current"],
                env,
                log_file,
            )
            active = bridge.active_state(source_dir)
            status = str(active.get("status") or "")
            if generation_rc not in {0, 3, 4, 5, 7}:
                tail = _safe_pipeline_tail(log_file)
                _set_state(job_id, diagnostic_excerpt=tail)
                raise RuntimeError(
                    "Nano Banana generation subprocess failed. "
                    f"exit={generation_rc}; state={status or 'unknown'}"
                    + (f" | pipeline_tail: {tail[-1800:]}" if tail else "")
                )

            if status == "AWAITING_RAW_REVIEW":
                _set_state(job_id, status="processing", stage="arch_lock_validation", progress=55)
                bridge.run_pipeline(["--limit", "1", "--force-processing"], env, log_file)
                active = bridge.active_state(source_dir)
                status = str(active.get("status") or "")

            if status == "AWAITING_EXPLICIT_DONOR_GENERATION":
                if os.environ.get("MG4K_SINGLE_PAID_ATTEMPT") == "1":
                    raise RuntimeError("PAID_REPLACEMENT_REQUIRES_EXPLICIT_OPERATOR_ACTION")
                _set_state(job_id, status="processing", stage="replacement_generation", progress=34)
                bridge.run_pipeline(
                    [
                        "--limit", "1", "--force-generation", "--donor-only",
                        "--auto-generate-current", "--authorize-replacement-donor",
                    ],
                    env,
                    log_file,
                )
                active = bridge.active_state(source_dir)
                status = str(active.get("status") or "")
                if status == "AWAITING_RAW_REVIEW":
                    _set_state(job_id, status="processing", stage="arch_lock_validation", progress=55)
                    bridge.run_pipeline(["--limit", "1", "--force-processing"], env, log_file)
                    active = bridge.active_state(source_dir)
                    status = str(active.get("status") or "")

            candidate = bridge.candidate_path(active)
            if not candidate:
                raise RuntimeError(
                    "Pipeline did not produce a reviewable candidate. "
                    f"Current state: {status or 'unknown'}. See {log_file}"
                )

            cost_summary = bridge.generation_cost_summary(source_dir)
            _set_state(
                job_id,
                provider_cost_usd=cost_summary.get("cost_usd"),
                provider_request_count=int(cost_summary.get("request_count", 0) or 0),
                provider_cost_complete=bool(cost_summary.get("complete")),
                provider_cost_provider=str(cost_summary.get("provider") or "openrouter"),
            )
            validation = bridge.report_validation(active)
            if job.get("mode")=="selective_text_lock":
                if not validation or validation.get("passed") is not True or validation.get("mandatory_failures") or validation.get("failed_checks") or str(validation.get("decision","")).upper().startswith("REJECTED"):
                    raise RuntimeError("TEXT_SELECTIVE_SCENE_QA_HOLD")
                _set_state(job_id,stage="text_region_restore",progress=80)
                protected=job_dir/"text"/"TEXT_LOCK_SELECTIVE_4K.png"
                proof=selective_text_master(source_path,candidate,protected,job["text_regions"],job["text_mask"])
                validation={**validation,"selective_text_lock":proof}
                candidate=protected

        # Persist the generated candidate to Worker/R2 before review. The
        # Container may disappear at any point after this line without losing
        # the paid generation result.
        _persist_candidate_to_worker(job_id, candidate, validation, "review", 88, cost_summary=cost_summary)
        _set_state(
            job_id,
            status="review",
            stage="awaiting_approval",
            progress=90,
            validation=validation,
            result_path=str(candidate),
            result_persisted=True,
            error=None,
        )

        # IMPORTANT: no processing lock is held while a person reviews RESULT.
        decision = _wait_for_decision(job_id)

        if decision == "skip":
            _set_state(job_id, status="skipped", stage="skipped_by_user", progress=100)
            return

        if decision == "reject":
            _set_state(
                job_id,
                status="processing",
                stage="operator_reject_waiting_slot",
                progress=95,
            )
            with _PROCESSING_LOCK:
                _set_state(job_id, status="processing", stage="operator_reject", progress=96)
                bridge.run_pipeline(["--reject-final"], env, log_file)
            _set_state(
                job_id,
                status="failed",
                stage="rejected",
                progress=100,
                error="rejected_by_user",
            )
            return

        if job.get("mode")=="selective_text_lock":
            # The composited PNG was the actual reviewed artifact; never replace it with raw donor FINAL.
            _persist_candidate_to_worker(job_id,candidate,validation,"done",99,cost_summary=cost_summary)
            _set_state(job_id,status="done",stage="final",progress=100,validation=validation,result_path=str(candidate),result_persisted=True,error=None)
            return

        _set_state(
            job_id,
            status="processing",
            stage="operator_approve_waiting_slot",
            progress=95,
        )
        with _PROCESSING_LOCK:
            _set_state(job_id, status="processing", stage="operator_approve", progress=96)
            approve_rc = bridge.run_pipeline(["--approve-final"], env, log_file)
            active = bridge.active_state(source_dir)
            final = bridge.candidate_path(active) or candidate
            if approve_rc not in {0, 6} or not final.is_file():
                raise RuntimeError(
                    f"FINAL approval failed. exit={approve_rc}; candidate={final}"
                )

        # Final approval can change the output path; persist that exact FINAL
        # before marking the Container job complete.
        _persist_candidate_to_worker(job_id, final, validation, "done", 99, cost_summary=cost_summary)
        _set_state(
            job_id,
            status="done",
            stage="final",
            progress=100,
            validation=validation,
            result_path=str(final),
            result_persisted=True,
            error=None,
        )

    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        diagnostic = {
            "job_id": job_id,
            "stage": "container_push_processor",
            "exception_type": type(exc).__name__,
            "exception": str(exc),
            "traceback": traceback.format_exc(),
            "api_secrets_included": False,
            "user_image_bytes_included": False,
            "pipeline_log": str(log_file),
        }
        diag_path = job_dir / "failure.json"
        diag_path.parent.mkdir(parents=True, exist_ok=True)
        diag_path.write_text(json.dumps(diagnostic, ensure_ascii=False, indent=2), encoding="utf-8")
        tail = _safe_pipeline_tail(log_file)
        cost_summary = bridge.generation_cost_summary(source_dir)
        _set_state(
            job_id,
            provider_cost_usd=cost_summary.get("cost_usd"),
            provider_request_count=int(cost_summary.get("request_count", 0) or 0),
            provider_cost_complete=bool(cost_summary.get("complete")),
            provider_cost_provider=str(cost_summary.get("provider") or "openrouter"),
            status="failed",
            stage="container_processing_failed",
            error=detail[:1800],
            diagnostic_excerpt=tail,
        )


def _runner_entry(job_id: str) -> None:
    try:
        _set_state(job_id, stage="runner_started", progress=12, runner_started_at=time.time())
        _process_job(job_id)
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        try:
            _set_state(
                job_id,
                status="failed",
                stage="runner_failed",
                error=detail[:1800],
            )
        except Exception:
            pass
    finally:
        with _STATE_LOCK:
            _RUNNERS.pop(job_id, None)


def _ensure_job_runner(job_id: str) -> bool:
    with _STATE_LOCK:
        state = _JOBS.get(job_id)
        if not state:
            return False
        if state.get("status") in {"review", "done", "failed", "skipped", "decision_pending"}:
            return False
        current = _RUNNERS.get(job_id)
        if current and current.is_alive():
            return False
        thread = threading.Thread(
            target=_runner_entry,
            args=(job_id,),
            name=f"mg4k-job-{job_id[:8]}",
            daemon=False,
        )
        _RUNNERS[job_id] = thread
        thread.start()
        return True


class ProcessorHandler(BaseHTTPRequestHandler):
    server_version = "MG4KCloudProcessor/8.8.1-result-persist-r11b"

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("cache-control", "no-store")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _job_id(self, suffix: str) -> str | None:
        parts = [part for part in self.path.split("/") if part]
        if len(parts) == 3 and parts[0] == "jobs" and parts[2] == suffix:
            return parts[1]
        return None

    def do_GET(self) -> None:
        if editorial_tech_service.route(self, "GET"):
            return
        if self.path == "/healthz":
            self._json(200, {
                "status": "ok",
                "service": "mg4k-cloud-processor",
                "version": "8.8.1-result-persist-r11b",
                "build_id": CONTAINER_BUILD_ID,
                "uptime_seconds": int(time.time() - STARTED_AT),
                "portrait_lock_version": 1,
                "text_lock_version": 1,
                "selective_text_lock_version": 2,
                "text_mask_transport": "source-prefix-v1",
                "dispatch_admission_version": 1,
                "text_vision_version": 1,
                "editorial_geometry_policy_version": __import__("scripts.editorial_auto_vertical_perspective",fromlist=["CANVAS_POLICY_VERSION"]).CANVAS_POLICY_VERSION,
                "editorial_photometry_policy": __import__("scripts.editorial_auto_photometry",fromlist=["POLICY"]).POLICY,
                "editorial_plumb_line_policy": __import__("scripts.editorial_plumb_line_guard",fromlist=["POLICY"]).POLICY,
                "ephemeral_jobs": True,
                "persistent_user_database": False,
                "transport": "worker-push-runner-watchdog",
                "active_runners": sum(1 for thread in _RUNNERS.values() if thread.is_alive()),
                "processing_slot_locked": _PROCESSING_LOCK.locked(),
            })
            return

        job_id = self._job_id("status")
        if job_id:
            state = _public_state(job_id)
            if not state:
                self._json(404, {"error": "job_not_found"})
                return
            if state.get("status") == "queued":
                _ensure_job_runner(job_id)
                state = _public_state(job_id) or state
            self._json(200, state)
            return

        job_id = self._job_id("result")
        if job_id:
            with _STATE_LOCK:
                state = dict(_JOBS.get(job_id) or {})
            path = Path(str(state.get("result_path") or ""))
            if not path.is_file():
                self._json(404, {"error": "result_not_ready"})
                return
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            size = path.stat().st_size
            self.send_response(200)
            self.send_header("content-type", content_type)
            self.send_header("content-length", str(size))
            self.send_header("cache-control", "no-store")
            self.send_header("x-mg4k-filename", path.name)
            self.end_headers()
            with path.open("rb") as fh:
                shutil.copyfileobj(fh, self.wfile, length=1024 * 1024)
            return

        self._json(404, {"error": "not_found"})

    def do_POST(self) -> None:
        if editorial_tech_service.route(self, "POST"):
            return
        if self.path == "/text-vision/detect":
            # Never run OCR concurrently with the generation processing slot.
            if not _PROCESSING_LOCK.acquire(blocking=False):
                self._json(409, {"error": "ocr_processor_busy", "retryable": True})
                return
            try:
                from marins_text_vision import MAX_BYTES, detect_text
                try:
                    length = int(self.headers.get("content-length") or self.headers.get("x-mg4k-source-size") or "0")
                except ValueError:
                    length = 0
                if not 0 < length <= MAX_BYTES:
                    self._json(413 if length > MAX_BYTES else 400, {"error": "ocr_invalid_bytes"})
                    return
                self.connection.settimeout(30)
                data = self.rfile.read(length)
                if len(data) != length:
                    self._json(400, {"error": "ocr_incomplete_upload"})
                    return
                self._json(200, detect_text(data))
            except ValueError as exc:
                code = str(exc)
                self._json(422, {"error": code if code.startswith("ocr_") and len(code) < 80 else "ocr_invalid_raster"})
            except Exception as exc:
                # Do not log source images, text or credentials.
                print("MARINS_TEXT_VISION_ERROR", type(exc).__name__, flush=True)
                self._json(503, {"error": "ocr_inference_failed", "retryable": True})
            finally:
                _PROCESSING_LOCK.release()
            return
        job_id = self._job_id("start")
        if job_id:
            # UUID is an internal job identity and filesystem component.
            if not re.fullmatch(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}", job_id):
                self._json(400, {"error": "invalid_job_id"})
                return
            with _STATE_LOCK:
                existing = _JOBS.get(job_id)
                if existing:
                    expected = existing.get("source_sha256")
                    if expected and (expected != self.headers.get("x-mg4k-source-sha256") or
                            str(existing.get("source_bytes")) != self.headers.get("x-mg4k-source-size") or
                            existing.get("mode") != (self.headers.get("x-mg4k-mode") or "generative") or
                            existing.get("text_mask_sha256") != (self.headers.get("x-mg4k-mask-sha256") or None)):
                        self._json(409, {"error": "job_source_mismatch"})
                    else:
                        # Even failed/skipped jobs are immutable admissions.
                        self._json(200, _public_state(job_id) or {"id": job_id})
                    return
                if job_id in _STARTING or _state_file(job_id).exists():
                    self._json(409, {"error": "job_admission_already_exists"})
                    return
                _STARTING.add(job_id)
            try:
                self._admit_start(job_id)
            finally:
                with _STATE_LOCK:
                    _STARTING.discard(job_id)
            return

        job_id = self._job_id("decision")
        if job_id:
            length = int(self.headers.get("content-length") or "0")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                self._json(400, {"error": "invalid_json"})
                return
            action = str(payload.get("action") or "").lower()
            if action not in {"approve", "reject", "skip"}:
                self._json(400, {"error": "invalid_decision"})
                return
            with _STATE_LOCK:
                if job_id not in _JOBS:
                    self._json(404, {"error": "job_not_found"})
                    return
                _JOBS[job_id]["decision"] = action
                _JOBS[job_id]["updated_at"] = time.time()
                event = _DECISION_EVENTS.setdefault(job_id, threading.Event())
                event.set()
            _save_state(job_id)
            self._json(200, {"ok": True, "decision": action})
            return

        self._json(404, {"error": "not_found"})

    def _admit_start(self, job_id: str) -> None:
        transport = self.headers.get("x-mg4k-mask-transport") or ""
        try:
            prefix_length = int(self.headers.get("x-mg4k-mask-size") or "0")
            length = int(self.headers.get("x-mg4k-source-size") or self.headers.get("content-length") or "0")
            if not 0 < length <= 50 * 1024 * 1024: raise ValueError("invalid_source_size")
            expected_sha = self.headers.get("x-mg4k-source-sha256") or ""
            if not re.fullmatch(r"[a-f0-9]{64}",expected_sha): raise ValueError("source_sha_required")
            if transport:
                if transport != "source-prefix-v1" or not 1 <= prefix_length <= 3_000_000: raise ValueError("invalid_mask_transport")
                if self.headers.get("x-mg4k-mode") != "selective_text_lock": raise ValueError("invalid_mask_mode")
            elif prefix_length: raise ValueError("unexpected_mask_prefix")
            if self.headers.get("content-length") and int(self.headers["content-length"]) != length + prefix_length: raise ValueError("invalid_body_size")
        except (TypeError, ValueError):
            self._json(400, {"error": "invalid_source_or_mask_size"}); return

        filename = unquote(self.headers.get("x-mg4k-filename") or "source.jpg")
        try:
            locks = json.loads(self.headers.get("x-mg4k-locks") or "{}")
        except Exception:
            self._json(400, {"error": "invalid_lock_profile"})
            return

        prompt_override = ""
        prompt_b64 = str(self.headers.get("x-mg4k-prompt-b64") or "").strip()
        if prompt_b64:
            try:
                padded = prompt_b64 + "=" * ((4 - len(prompt_b64) % 4) % 4)
                prompt_override = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8").strip()
            except Exception:
                self._json(400, {"error": "invalid_prompt_encoding"})
                return
            if len(prompt_override) > 30000:
                self._json(413, {"error": "prompt_too_long", "max_chars": 30000})
                return

        mode = self.headers.get("x-mg4k-mode") or "generative"
        if mode not in {"generative", "portrait_lock", "text_lock", "selective_text_lock"}:
            self._json(400, {"error": "unsupported_processing_mode"})
            return
        self.connection.settimeout(60)
        try:
            text_regions=json.loads(self.headers.get("x-mg4k-text-regions") or "[]")
            text_mask=self.headers.get("x-mg4k-text-mask") or ""
            if transport:
                if text_mask: raise ValueError("duplicate_mask_transport")
                text_mask=read_text_mask_prefix(self.rfile,prefix_length,self.headers.get("x-mg4k-mask-sha256"))
                if not re.fullmatch(r"[a-f0-9]{64}",self.headers.get("x-mg4k-source-sha256") or ""):
                    raise ValueError("text_mask_source_sha_required")
            if mode=="selective_text_lock" and (not isinstance(text_regions,list) or not 1<=len(text_regions)<=48 or any(not isinstance(b,list) or len(b)!=4 or any(type(v)!=int or not 0<=v<=10000 for v in b) or b[2]<=b[0] or b[3]<=b[1] for b in text_regions)):
                raise ValueError("invalid_regions")
            if mode=="selective_text_lock": decode_text_masks(text_mask,text_regions)
        except Exception:
            self._json(400,{"error":"text_regions_required"});return
        safe_name = Path(filename).name or "source.jpg"
        if safe_name in {".",".."}:
            self._json(400,{"error":"invalid_source_filename"});return
        job_dir = JOBS_ROOT / job_id
        source_dir = job_dir / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        source_path = source_dir / safe_name
        remaining = length
        source_hash = hashlib.sha256()
        staging_path = source_path.with_name(source_path.name + ".upload-partial")
        upload_failure = None
        try:
            with staging_path.open("wb") as fh:
                while remaining > 0:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    fh.write(chunk)
                    source_hash.update(chunk)
                    remaining -= len(chunk)
            if remaining != 0:
                upload_failure = (400, "incomplete_source_upload")
            elif source_hash.hexdigest()!=expected_sha:
                upload_failure = (409, "text_mask_source_mismatch" if transport else "source_integrity_mismatch")
            else:
                staging_path.replace(source_path)
        except (TimeoutError, ConnectionError):
            upload_failure = (408, "source_upload_interrupted")
        finally:
            # Do not publish an error response before the staging file is
            # removed: the HTTP client can observe the response while this
            # request thread is still unwinding its finally block.
            staging_path.unlink(missing_ok=True)
        if upload_failure:
            status, error = upload_failure
            self._json(status, {"error": error})
            return

        with _STATE_LOCK:
            _JOBS[job_id] = {
                "id": job_id,
                "filename": safe_name,
                "locks": locks,
                "prompt_override": prompt_override or None,
                "mode": mode,
                "text_regions": text_regions,
                "text_mask": text_mask,
                "source_path": str(source_path),
                "source_sha256": expected_sha,
                "source_bytes": length,
                "text_mask_sha256": self.headers.get("x-mg4k-mask-sha256") or None,
                "status": "queued",
                "stage": "container_job_received",
                "progress": 10,
                "error": None,
                "validation": None,
                "decision": None,
                "result_path": None,
                "created_at": time.time(),
            }
            _DECISION_EVENTS[job_id] = threading.Event()
            # Status cannot start the runner until durable local admission exists.
            try:
                _save_state(job_id)
            except OSError:
                _JOBS.pop(job_id,None)
                _DECISION_EVENTS.pop(job_id,None)
                self._json(503,{"error":"job_admission_persist_failed"})
                return
        _ensure_job_runner(job_id)
        self._json(202, _public_state(job_id) or {"id": job_id})
        return

    def log_message(self, format: str, *args: object) -> None:
        return


def main() -> int:
    port = int(os.environ.get("MG4K_HEALTH_PORT", "8080"))
    server = ThreadingHTTPServer(("0.0.0.0", port), ProcessorHandler)
    print(f"MG4K push processor listening on :{port}")
    server.serve_forever(poll_interval=0.5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

