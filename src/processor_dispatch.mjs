// The R2 archive is durable; the job KV is eventually consistent. Never use a
// KV read/write pair as an exclusive permission to send a paid POST.
// Claim objects contain no image, prompt, credentials or user access token.
const prefix=id=>`archive/jobs/${id}/_dispatch_`;
export const DISPATCH_CONFIRM_GRACE_MS=120_000;
const SHA=/^[a-f0-9]{64}$/;
export function dispatchIdentity(job,instanceName){
  if(!/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i.test(job?.id||"") || !SHA.test(job.source_sha256||"") ||
      !Number.isSafeInteger(job.bytes)||job.bytes<=0||!instanceName)throw Error("source_integrity_missing");
  const mode=job.mode||"generative",textMaskSha=mode==="selective_text_lock"?job.text_mask_sha256:null;
  if(mode==="selective_text_lock"&&!SHA.test(textMaskSha||""))throw Error("text_mask_artifact_lineage_failed");
  return {jobId:job.id,sourceSha:job.source_sha256,sourceBytes:job.bytes,instanceName,mode,textMaskSha};
}
const same=(record,identity)=>Object.entries(identity).every(([k,v])=>record?.[k]===v);
const options=()=>({onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}});
export async function acquireDispatchClaim(bucket,identity,at){
  const key=prefix(identity.jobId)+"claim.json";
  const record={schema:"mg4k-dispatch-claim-v1",...identity,at};
  return Boolean(await bucket.put(key,JSON.stringify(record),options()));
}
export async function readDispatchClaim(bucket,identity){
  const obj=await bucket.get(prefix(identity.jobId)+"claim.json");
  if(!obj)throw Error("dispatch_claim_unavailable");
  const r=await obj.json();
  if(r.schema!=="mg4k-dispatch-claim-v1"||!same(r,identity)||!Number.isFinite(Date.parse(r.at)))throw Error("dispatch_claim_lineage_failed");
  return r;
}
export async function recordDispatchIntent(bucket,identity,at){
  const record={schema:"mg4k-dispatch-intent-v1",...identity,at};
  const stored=await bucket.put(prefix(identity.jobId)+"intent.json",JSON.stringify(record),options());
  if(!stored)throw Error("dispatch_intent_already_exists");
  return record;
}
export async function readDispatchIntent(bucket,identity){
  const obj=await bucket.get(prefix(identity.jobId)+"intent.json");
  if(!obj)return null;
  const r=await obj.json();
  if(r.schema!=="mg4k-dispatch-intent-v1"||!same(r,identity)||!Number.isFinite(Date.parse(r.at)))throw Error("dispatch_intent_lineage_failed");
  return r;
}
export function validDispatchState(state,id,build){
  return state?.id===id&&state.build_id===build&&["queued","processing","review","decision_pending","done","failed","skipped"].includes(state.status);
}
export function withinDispatchGrace(at,clock=Date.now()){
  const time=Date.parse(at);
  return Number.isFinite(time)&&clock-time>=0&&clock-time<DISPATCH_CONFIRM_GRACE_MS;
}
