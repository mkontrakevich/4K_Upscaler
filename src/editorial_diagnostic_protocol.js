// Diagnostic records are forensic evidence, never authority to approve a master.
const ROOT=id=>"tropicana-park/editorial-jobs/"+id+"/diagnostics/technical-candidate.json";
const hex=b=>Array.from(new Uint8Array(b),v=>v.toString(16).padStart(2,"0")).join("");
const MAX=4*1024*1024;
const privateField=/^(?:authorization|cookie|set-cookie|.*token|.*api[_-]?key|.*secret|password|credentials|headers|access_hash|owner_session_id|master_key|source_key|gps.*|.*gps|latitude|longitude|raw_response|raw_request|provider_response|provider_request)$/i;
function sanitize(value){
 if(Array.isArray(value))return value.map(sanitize);
 if(value&&typeof value==="object")return Object.fromEntries(Object.entries(value).filter(([k])=>!privateField.test(k)).map(([k,v])=>[k,sanitize(v)]));
 return value;
}
export async function archiveTechnicalCandidate(env,id,job,qa){
 if(!qa||qa.job_id!==id||qa.source_sha256!==job.source_sha256)return false;
 const record={schema:1,policy:"MARINS_DIAGNOSTIC_PROTOCOL_V1",trust:"UNVERIFIED_PROCESSOR_MEASUREMENTS",
  job_id:id,source_sha256:job.source_sha256,revision_num:job.revision_num||1,
  captured_at:new Date().toISOString(),measurements:sanitize(qa)};
 const bytes=new TextEncoder().encode(JSON.stringify(record));
 if(bytes.length>MAX)throw Error("DIAGNOSTIC_PROTOCOL_SIZE_LIMIT");
 const digest=await crypto.subtle.digest("SHA-256",bytes);
 const saved=await env.TROPICANA_EDITORIAL_R2.put(ROOT(id),bytes,{onlyIf:new Headers({"If-None-Match":"*"}),
  sha256:digest,httpMetadata:{contentType:"application/json"},customMetadata:{kind:"UNVERIFIED_TECHNICAL_DIAGNOSTIC",job_id:id,source_sha256:job.source_sha256,sha256:hex(digest)}});
 if(!saved&&!await readTechnicalCandidate(env,id,job))throw Error("DIAGNOSTIC_PROTOCOL_INTEGRITY_HOLD");
 return true;
}
export async function readTechnicalCandidate(env,id,job){
 const o=await env.TROPICANA_EDITORIAL_R2.get(ROOT(id));
 if(!o||o.size>MAX||o.customMetadata?.kind!=="UNVERIFIED_TECHNICAL_DIAGNOSTIC"||o.customMetadata?.job_id!==id||o.customMetadata?.source_sha256!==job.source_sha256)return null;
 const bytes=await o.arrayBuffer();
 const digest=hex(await crypto.subtle.digest("SHA-256",bytes));
 if(digest!==o.customMetadata?.sha256)return null;
 let r;try{r=JSON.parse(new TextDecoder().decode(bytes))}catch{return null}
 return r?.job_id===id&&r.source_sha256===job.source_sha256&&r.measurements?.job_id===id&&r.measurements.source_sha256===job.source_sha256&&r.trust==="UNVERIFIED_PROCESSOR_MEASUREMENTS"?r:null;
}
export function diagnosticStatus(processing){
 const p=processing||{};
 return {status:p.status||null,stage:p.stage||null,last_processing_stage:p.last_processing_stage||null,
  progress:p.progress??null,last_processing_progress:p.last_processing_progress??null,
  error:p.error||null,updated_at:p.updated_at||null};
}
