// Read-only provider preflight. Do not return keys, account totals, raw provider bodies or URLs.
export async function providerCreditPreflight(env, fetcher=fetch) {
  const minimum=Number(env.MG4K_MIN_PROVIDER_CREDITS_USD||"0.50");
  const key=String(env.OPENROUTER_API_KEY||"").trim();
  const management=String(env.OPENROUTER_MANAGEMENT_KEY||"").trim();
  const fail=(code,summary,reason,endpoint=null,http_status=null)=>({ok:false,code,summary,reason,endpoint,http_status});
  const unavailable=(summary,reason,endpoint=null,http_status=null)=>fail("PROVIDER_CREDIT_CHECK_UNAVAILABLE",summary,reason,endpoint,http_status);
  const exhausted=(reason,endpoint)=>fail("PROVIDER_CREDITS_EXHAUSTED","Недостаточно кредитов",reason,endpoint,402);
  if(!Number.isFinite(minimum)||minimum<=0)return unavailable("Некорректный резерв кредитов","invalid_minimum");
  if(!key)return unavailable("Ключ генерации не настроен","generation_key_missing","key");
  const get=async(path,token)=>{
    const controller=new AbortController();
    const timer=setTimeout(()=>controller.abort(),8000);
    try{
      const r=await fetcher("https://openrouter.ai/api/v1/"+path,{method:"GET",headers:{Authorization:"Bearer "+token},signal:controller.signal});
      if(!r.ok){
        const status=Number(r.status);
        const summary=path==="credits"&&[401,403].includes(status)?
          "Нет доступа к балансу OpenRouter ("+status+")":
          path==="key"&&[401,403].includes(status)?
          "Ключ генерации не авторизован ("+status+")":
          "Ошибка проверки кредитов ("+status+")";
        return unavailable(summary,"upstream_http",path,status);
      }
      let body;try{body=await r.json();}catch{return unavailable("Некорректный ответ OpenRouter","invalid_json",path);}
      if(!body?.data||typeof body.data!=="object")return unavailable("Некорректный ответ OpenRouter","invalid_schema",path);
      return {ok:true,data:body.data};
    }catch{return unavailable("Нет связи с OpenRouter",controller.signal.aborted?"timeout":"network_error",path);}
    finally{clearTimeout(timer);}
  };
  const kr=await get("key",key);
  let keyWarning=null;
  if(!kr.ok){
    if(!creditAllowsGeneration(kr))return kr;
    keyWarning=kr;
  }else{
    const k=kr.data;
    if(k.is_free_tier===true)return exhausted("free_tier","key");
    if(k.limit_remaining!==null&&(typeof k.limit_remaining!=="number"||!Number.isFinite(k.limit_remaining)))
      keyWarning=unavailable("OpenRouter не вернул лимит ключа","invalid_key_limit","key");
    else if(k.limit_remaining!==null&&k.limit_remaining<minimum)return exhausted("key_limit","key");
  }
  if(!management)return unavailable("Ключ проверки баланса не настроен","management_key_missing","credits");
  if(key===management)return unavailable("Для баланса нужен отдельный Management Key","management_key_matches_generation_key","credits");
  const cr=await get("credits",management);
  if(!cr.ok)return cr;
  const c=cr.data;
  if(typeof c.total_credits!=="number"||typeof c.total_usage!=="number"||
    !Number.isFinite(c.total_credits)||!Number.isFinite(c.total_usage))
    return unavailable("OpenRouter не вернул баланс","invalid_account_balance","credits");
  if(c.total_credits-c.total_usage<minimum)return exhausted("account_balance","credits");
  return keyWarning||{ok:true,minimum_usd:minimum,account_checked:true,key_checked:true};
}

// A failed optional read-only check is not evidence of insufficient funds.
// Confirmed insufficient funds or an invalid generation credential remain hard stops.
export function creditAllowsGeneration(credit){
  if(credit?.ok===true)return true;
  return credit?.code==="PROVIDER_CREDIT_CHECK_UNAVAILABLE"&&
    credit.reason!=="generation_key_missing"&&credit.reason!=="invalid_minimum"&&credit.http_status!==402&&
    !(credit.endpoint==="key"&&[401,403].includes(credit.http_status));
}

// Only resume a confirmed billing refusal/preflight HOLD; never a timeout,
// accepted generation, replacement-donor failure or result persistence issue.
export function canResumeCreditJob(job){
  return job?.status==="failed"&&job.mode==="generative"&&
    ["PROVIDER_CREDITS_EXHAUSTED","PROVIDER_CREDIT_CHECK_UNAVAILABLE"].includes(job.diagnostic_code)&&
    !job.result_key&&!job.archive_result_key&&!job.archive_final_key&&
    !job.container_result_available&&!(job.archive_donor_keys||[]).length&&
    Number(job.provider_request_count||0)<=1&&
    Number(job.provider_cost_usd||0)===0&&
    (job.diagnostic_code==="PROVIDER_CREDIT_CHECK_UNAVAILABLE"||job.diagnostic_http_status===402||job.stage==="provider_credit_hold");
}
