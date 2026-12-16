// Source-indexed evidence, not an authorization or a learned model.
// The existing owner session or job bearer remains the authority for access.
const ID=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const SHA=/^[0-9a-f]{64}$/;
const root=id=>"tropicana-park/editorial-jobs/"+id+"/";
const prefix=sha=>"tropicana-park/geometry-experience/"+sha+"/";
const key=(job)=>prefix(job.source_sha256)+job.job_id+".json";
const hex=b=>Array.from(new Uint8Array(b),v=>v.toString(16).padStart(2,"0")).join("");
const fromHex=s=>Uint8Array.from(s.match(/../g)||[],h=>parseInt(h,16)).buffer;
const maxBytes=8*1024*1024;
const policy="GEOMETRY_EXPERIENCE_V1";
const jsonOptions={httpMetadata:{contentType:"application/json"},onlyIf:new Headers({"If-None-Match":"*"})};
const shaOK=s=>SHA.test(String(s||""));
const idOK=s=>ID.test(String(s||""));

export function candidateArtifactValid(artifact,job,n){
 return !!(artifact&&artifact.source_sha256===job.source_sha256&&shaOK(artifact.sha256)&&
  Number.isSafeInteger(artifact.bytes)&&artifact.bytes>=4&&artifact.bytes<=maxBytes&&
  Number.isInteger(artifact.width)&&Number.isInteger(artifact.height)&&artifact.width>0&&artifact.height>0&&
  artifact.width<=1800&&artifact.height<=1800&&artifact.kind===(n===0?"POST_OPTICS_REFERENCE_PREVIEW":"ACTUAL_SOLVER_OUTPUT_PREVIEW"));
}
function artifactKey(id,n){return root(id)+"diagnostics/geometry-attempt-"+n+".jpg";}
function headValid(o,job,n,a){
 return !!(o&&o.size===a.bytes&&o.httpMetadata?.contentType==="image/jpeg"&&
  o.customMetadata?.kind==="GEOMETRY_EXPERIENCE_PREVIEW"&&o.customMetadata?.job_id===job.job_id&&
  o.customMetadata?.source_sha256===job.source_sha256&&o.customMetadata?.attempt===String(n)&&
  o.customMetadata?.sha256===a.sha256&&o.checksums?.sha256&&hex(o.checksums.sha256)===a.sha256);
}
async function readRecord(env,job){
 const o=await env.TROPICANA_EDITORIAL_R2.get(key(job));if(!o||o.size>1024*1024)return null;
 const bytes=await o.arrayBuffer();
 const digest=hex(await crypto.subtle.digest("SHA-256",bytes));
 if(!o.checksums?.sha256||hex(o.checksums.sha256)!==digest||o.customMetadata?.sha256!==digest)return null;
 let r;try{r=JSON.parse(new TextDecoder().decode(bytes))}catch{return null}
 return r?.policy===policy&&r.job_id===job.job_id&&r.source_sha256===job.source_sha256&&
  Array.isArray(r.attempts)&&r.attempts.length<=3?r:null;
}
export async function persistGeometryExperience(env,id,job,qa,fetchPreview){
 if(qa?.job_id!==id||qa.source_sha256!==job.source_sha256||job.job_id!==id)return false;
 const e=qa.geometry_experience,review=qa.adaptive_geometry_review;
 // Older processors and explicit manual corrections have no adaptive archive.
 if(e?.policy!==policy||e.source_sha256!==job.source_sha256||!review||!Array.isArray(review.attempts)||
  review.attempts.length>3)return false;
 const bucket=env.TROPICANA_EDITORIAL_R2;
 // A retry never overwrites an earlier immutable observation.
 const existing=await readRecord(env,job);
 if(existing)return true;
 async function save(n,a){
  if(!candidateArtifactValid(a,job,n))return false;
  const k=artifactKey(id,n),old=await bucket.head(k);
  if(old)return headValid(old,job,n,a);
  const response=await fetchPreview(n);
  if(!response.ok||response.headers.get("content-type")!=="image/jpeg"||
   Number(response.headers.get("content-length"))!==a.bytes)return false;
  const bytes=await response.arrayBuffer();
  if(bytes.byteLength!==a.bytes||hex(await crypto.subtle.digest("SHA-256",bytes))!==a.sha256)return false;
  const signature=new Uint8Array(bytes,0,2);
  if(signature[0]!==255||signature[1]!==216)return false;
  await bucket.put(k,bytes,{...jsonOptions,sha256:fromHex(a.sha256),httpMetadata:{contentType:"image/jpeg"},
   customMetadata:{kind:"GEOMETRY_EXPERIENCE_PREVIEW",job_id:id,source_sha256:job.source_sha256,
    attempt:String(n),sha256:a.sha256}});
  return headValid(await bucket.head(k),job,n,a);
 }
 async function safelySave(n,a){try{return await save(n,a)}catch{return false}}
 const reference=e.reference?{...e.reference,available:await safelySave(0,e.reference)}:null;
 const attempts=[];
 for(const [i,t] of review.attempts.entries()){
  const n=i+1;
  const available=t.rendered_candidate===true&&t.attempt_number===n&&await safelySave(n,t.artifact);
  attempts.push({...t,attempt_number:n,artifact_available:!!available});
 }
 const record={policy,source_sha256:job.source_sha256,job_id:id,root_job_id:job.root_job_id||id,
  revision_num:job.revision_num||1,captured_at:new Date().toISOString(),
  trust:"UNVERIFIED_PROCESSOR_MEASUREMENTS",technical_version:qa.technical_version,
  master_sha256:qa.master_sha256,geometry:qa.geometry,coordinate_basis:e.coordinate_basis,
  native_dimensions:e.native_dimensions,optics_proof_sha256:e.optics_proof_sha256,
  engine_fingerprint:e.engine_fingerprint,engine_files:e.engine_files,
  prior_approved_job_id:e.prior_approved_job_id||null,preferred_profile:review.historical_preferred_profile||null,
  archive_error:e.archive_error||null,history_error:e.history_error||null,
  reference,attempts,selected_attempt:review.selected_attempt,status:review.status,
  no_hdr:true,no_generation:true,
  optical_proof:qa.auto_optics_correction||null,
  final_frontal_review:qa.final_frontal_review||null};
 const bytes=new TextEncoder().encode(JSON.stringify(record));
 if(bytes.length>1024*1024)throw Error("GEOMETRY_EXPERIENCE_SIZE_LIMIT");
 const digest=await crypto.subtle.digest("SHA-256",bytes);
 await bucket.put(key(job),bytes,{...jsonOptions,sha256:digest,
  customMetadata:{kind:"GEOMETRY_EXPERIENCE_RECORD",job_id:id,source_sha256:job.source_sha256,sha256:hex(digest)}});
 return !!await readRecord(env,job);
}
async function readJSON(bucket,k){const o=await bucket.get(k);return o?o.json().catch(()=>null):null;}
async function authorizedHistoryJob(env,job,id){
 if(!idOK(id)||id===job.job_id)return null;
 const other=await readJSON(env.TROPICANA_EDITORIAL_R2,root(id)+"job.json");
 if(!other||other.job_id!==id||other.source_sha256!==job.source_sha256||
   !(other.owner_session_id&&other.owner_session_id===job.owner_session_id||
     other.access_hash&&other.access_hash===job.access_hash))return null;
 return other;
}
async function previousRecords(env,job){
 const bucket=env.TROPICANA_EDITORIAL_R2;
 if(!shaOK(job.source_sha256)||typeof bucket.list!=="function")return [];
 const objects=[];
 let cursor;
 for(let page=0;page<3;page++){
  const found=await bucket.list({prefix:prefix(job.source_sha256),limit:100,...(cursor?{cursor}:{})});
  objects.push(...(found.objects||[]));
  if(!found.truncated||!found.cursor)break;
  cursor=found.cursor;
 }
 const result=[];
 for(const obj of objects){
  const id=obj.key.slice(prefix(job.source_sha256).length,-5);
  const other=await authorizedHistoryJob(env,job,id);
  if(!other)continue;
  const record=await readRecord(env,other);if(!record)continue;
  // The actual immutable human decision, not a label in the experience record.
  const decision=await readJSON(bucket,root(id)+"technical/decision.json");
  const validDecision=decision?.job_id===id&&decision.source_sha256===job.source_sha256&&decision.master_sha256===record.master_sha256?decision:null;
  result.push({record,decision:validDecision});
 }
 return result.sort((a,b)=>String(b.record.captured_at).localeCompare(String(a.record.captured_at)));
}
export async function geometryHistoryHint(env,job){
 // Only a human-approved result with a verified TIFF may prioritize a detector.
 // Never reuse matrices, skip standard analysis, or relax any QA threshold.
 const bucket=env.TROPICANA_EDITORIAL_R2;
 for(const {record:r,decision:d} of await previousRecords(env,job)){
  const a=r.attempts.find(a=>a.attempt_number===r.selected_attempt);
  if(d?.decision!=="APPROVED"||d.visual_qa_checks?.geometry!==true||r.status!=="APPLIED"||
    !a?.artifact_available||!["SHADOW_DETAIL","LONG_STRUCTURAL_LINES"].includes(a.profile)||
    !shaOK(r.optics_proof_sha256)||!shaOK(r.master_sha256)||r.coordinate_basis!=="POST_OPTICS_PRE_WARP")continue;
  const q=await readJSON(bucket,root(r.job_id)+"technical/qa.json");
  const h=await bucket.head(root(r.job_id)+"technical/master16.tif");
  if(q?.job_id!==r.job_id||q.source_sha256!==job.source_sha256||q.master_sha256!==r.master_sha256||
    q.technical_status!=="TECHNICAL_QA_PASS"||q.HDR_applied!==false||q.generative_processing!==false||
    !h||h.size!==q.master_bytes||h.customMetadata?.sha256!==r.master_sha256||
    !h.checksums?.sha256||hex(h.checksums.sha256)!==r.master_sha256)continue;
  return {job_id:r.job_id,source_sha256:r.source_sha256,optics_proof_sha256:r.optics_proof_sha256,
   native_dimensions:r.native_dimensions,coordinate_basis:r.coordinate_basis,profile:a.profile};
 }
 return null;
}
export async function geometryExperienceStatus(env,job){
 const record=await readRecord(env,job);
 const feedback=await experienceFeedback(env,job);
 const previous=await Promise.all((await previousRecords(env,job)).slice(0,12).map(async({record:r,decision:d})=>({
  job_id:r.job_id,revision_num:r.revision_num,captured_at:r.captured_at,status:r.status,
  technical_version:r.technical_version,selected_profile:r.attempts.find(a=>a.attempt_number===r.selected_attempt)?.profile||null,
  decision:d?.decision||null,geometry:r.geometry,engine_fingerprint:r.engine_fingerprint,
  selected_residual_deg:r.attempts.find(a=>a.attempt_number===r.selected_attempt)?.residual_deg??null,
  note:d?.note||null,candidate_reviews:(await Promise.all(r.attempts.map(a=>readCandidateReview(env,{...job,job_id:r.job_id},a.attempt_number)))).filter(Boolean).map(e=>({attempt_number:e.attempt_number,decision:e.decision,at:e.at,note:e.note}))})));
 if(!record&&!previous.length)return null;
 const candidate_reviews=(await Promise.all((record?.attempts||[]).map(a=>readCandidateReview(env,job,a.attempt_number)))).filter(Boolean);
 return {current:record,previous,feedback,candidate_reviews,
  comparison_warning:previous.some(p=>p.decision==="APPROVED")&&record&&["UNCONFIRMED","PARTIAL"].includes(record.status)?
   "PREVIOUS_APPROVED_CURRENT_UNCONFIRMED":null};
}
export async function geometryExperiencePreview(env,job,n){
 if(!Number.isInteger(n)||n<0||n>3)return null;
 const r=await readRecord(env,job);if(!r)return null;
 const a=n===0?r.reference:r.attempts.find(t=>t.attempt_number===n)?.artifact;
 const available=n===0?r.reference?.available:r.attempts.find(t=>t.attempt_number===n)?.artifact_available;
 if(!available||!candidateArtifactValid(a,job,n))return null;
 const o=await env.TROPICANA_EDITORIAL_R2.get(artifactKey(job.job_id,n));
 return headValid(o,job,n,a)?o:null;
}


// Visual decisions concern exact archived previews, not a TIFF which may
// contain different pixels. The operator can accept any real candidate.
function reviewKey(job,n){return root(job.job_id)+"diagnostics/geometry-candidate-review/"+n+".json";}
export async function readCandidateReview(env,job,n){
 if(!Number.isInteger(n)||n<1||n>3)return null;
 const o=await env.TROPICANA_EDITORIAL_R2.get(reviewKey(job,n));if(!o||o.size>8192)return null;
 const bytes=await o.arrayBuffer(),digest=hex(await crypto.subtle.digest("SHA-256",bytes));
 if(!o.checksums?.sha256||hex(o.checksums.sha256)!==digest||o.customMetadata?.sha256!==digest)return null;
 let event;try{event=JSON.parse(new TextDecoder().decode(bytes))}catch{return null}
 if(event?.policy!=="OPERATOR_GEOMETRY_ACCEPTANCE_V1"||event.job_id!==job.job_id||
   event.source_sha256!==job.source_sha256||event.attempt_number!==n||event.decision!=="ACCEPTED"||
   !shaOK(event.preview_sha256))return null;
 const r=await readRecord(env,job),a=r?.attempts.find(t=>t.attempt_number===n);
 return a?.artifact_available&&a.artifact?.sha256===event.preview_sha256?event:null;
}
export async function acceptGeometryCandidate(env,job,input){
 const n=input?.attempt_number;
 if(!Number.isInteger(n)||n<1||n>3||!shaOK(input?.preview_sha256))return null;
 const r=await readRecord(env,job),a=r?.attempts.find(t=>t.attempt_number===n);
 if(!a?.artifact_available||a.artifact?.sha256!==input.preview_sha256||!await geometryExperiencePreview(env,job,n))return null;
 const existing=await readCandidateReview(env,job,n);if(existing)return existing;
 const note=typeof input.note==="string"?input.note.trim():"";
 if(note.length>1000)return null;
 const event={policy:"OPERATOR_GEOMETRY_ACCEPTANCE_V1",decision:"ACCEPTED",job_id:job.job_id,
   source_sha256:job.source_sha256,attempt_number:n,preview_sha256:a.artifact.sha256,
   solver_selection:a.selection||null,system_selected:a.selected_for_output===true,
   note,at:new Date().toISOString(),effect:"GEOMETRY_PREVIEW_ACCEPTED_NOT_TIFF_APPROVAL"};
 const bytes=new TextEncoder().encode(JSON.stringify(event)),digest=await crypto.subtle.digest("SHA-256",bytes);
 await env.TROPICANA_EDITORIAL_R2.put(reviewKey(job,n),bytes,{...jsonOptions,sha256:digest,
   customMetadata:{sha256:hex(digest),source_sha256:job.source_sha256,job_id:job.job_id}});
 return await readCandidateReview(env,job,n);
}

export async function recordGeometryExperienceFeedback(env,job,input){
 const n=input?.attempt_number;
 if(!Number.isInteger(n)||n<1||n>3||!["REFERENCE_GOOD","REJECTED","UNCERTAIN"].includes(input?.assessment)||
  typeof input.note!=="string"||input.note.trim().length<3||input.note.trim().length>1000)return null;
 const r=await readRecord(env,job);
 const a=r?.attempts.find(t=>t.attempt_number===n);
 if(!a?.artifact_available||a.artifact?.sha256!==input.preview_sha256||
  !await geometryExperiencePreview(env,job,n))return null;
 const event={policy:"GEOMETRY_EXPERIENCE_FEEDBACK_V1",event_id:crypto.randomUUID(),
   job_id:job.job_id,source_sha256:job.source_sha256,attempt_number:n,preview_sha256:a.artifact.sha256,
   assessment:input.assessment,note:input.note.trim(),at:new Date().toISOString(),
   effect:"REFERENCE_ONLY_NO_APPROVAL_OR_HANDOFF"};
 const bytes=new TextEncoder().encode(JSON.stringify(event));
 const digest=await crypto.subtle.digest("SHA-256",bytes);
 const saved=await env.TROPICANA_EDITORIAL_R2.put(root(job.job_id)+"diagnostics/geometry-experience-feedback/"+event.event_id+".json",
   bytes,{...jsonOptions,sha256:digest,customMetadata:{sha256:hex(digest),source_sha256:job.source_sha256,job_id:job.job_id}});
 return saved?event:null;
}
async function experienceFeedback(env,job){
 const bucket=env.TROPICANA_EDITORIAL_R2;
 if(typeof bucket.list!=="function")return [];
 const p=root(job.job_id)+"diagnostics/geometry-experience-feedback/";
 const objects=await bucket.list({prefix:p,limit:100});
 const result=[];
 for(const item of objects.objects||[]){
  const o=await bucket.get(item.key);if(!o||o.size>8192)continue;
  const bytes=await o.arrayBuffer();
  const sha=hex(await crypto.subtle.digest("SHA-256",bytes));
  if(!o.checksums?.sha256||hex(o.checksums.sha256)!==sha||o.customMetadata?.sha256!==sha)continue;
  let event;try{event=JSON.parse(new TextDecoder().decode(bytes))}catch{continue}
  if(event?.job_id===job.job_id&&event.source_sha256===job.source_sha256&&event.policy==="GEOMETRY_EXPERIENCE_FEEDBACK_V1")result.push(event);
 }
 return result.sort((a,b)=>a.at.localeCompare(b.at)).slice(-30);
}
