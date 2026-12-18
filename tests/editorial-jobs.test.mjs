import test from "node:test";
import assert from "node:assert/strict";
import {createEditorialIntakeJob,editorialJobApi,verifyEditorialArtisticInput} from "../src/editorial_jobs.js";
import {persistGeometryExperience,geometryHistoryHint,geometryExperienceStatus} from "../src/editorial_geometry_experience.js";

function mockR2(){
 const map=new Map();
 const toBytes=x=>typeof x==="string"?new TextEncoder().encode(x):x instanceof Uint8Array?x:new Uint8Array(x);
 return {
   map,
   async put(key,body,opts={}){
     if(opts.onlyIf?.get?.("If-None-Match")==="*"&&map.has(key))return null;
     const bytes=toBytes(body);
     const digest=await crypto.subtle.digest("SHA-256",bytes);
     const valid=!opts.sha256||[...new Uint8Array(opts.sha256)].every((b,i)=>b===new Uint8Array(digest)[i]);
     if(!valid)throw Error("r2_sha256_mismatch");
     // Emulate R2's atomic onlyIf at commit, not before asynchronous hashing.
     if(opts.onlyIf?.get?.("If-None-Match")==="*"&&map.has(key))return null;
     map.set(key,{bytes,httpMetadata:opts.httpMetadata||{},customMetadata:opts.customMetadata||{},
       checksums:opts.sha256?{sha256:digest}:{}});
     return {key,size:bytes.length};
   },
   async delete(keys){for(const key of Array.isArray(keys)?keys:[keys])map.delete(key)},
   async list({prefix="",limit=100,cursor}={}){const keys=[...map.keys()].filter(k=>k.startsWith(prefix)).sort();const start=Number(cursor||0),next=start+limit;return {objects:keys.slice(start,next).map(key=>({key})),truncated:next<keys.length,cursor:next<keys.length?String(next):undefined}},
   async head(key){const obj=map.get(key);return obj?{size:obj.bytes.length,httpMetadata:obj.httpMetadata,customMetadata:obj.customMetadata,checksums:obj.checksums}:null},
   async get(key,opts={}){const obj=map.get(key);if(!obj)return null;
     const part=opts.range?obj.bytes.subarray(opts.range.offset||0,(opts.range.offset||0)+(opts.range.length||obj.bytes.length)):obj.bytes;
     return {
       size:obj.bytes.length,body:part,httpMetadata:obj.httpMetadata,customMetadata:obj.customMetadata,checksums:obj.checksums,
       async arrayBuffer(){return part.buffer.slice(part.byteOffset,part.byteOffset+part.byteLength)},
       async json(){return JSON.parse(new TextDecoder().decode(part))}
     };
   }
 };
}
function harness(){
 const r2=mockR2(),mg4k=mockR2(),env={TROPICANA_EDITORIAL_R2:r2,TEMP_BUFFER_R7:mg4k};
 const session={id:"session-allow"};
 const authorize=async request=>request.headers.get("x-session-id")==="session-allow"&&request.headers.get("x-session-token")==="secret"?session:null;
 const call=(path,method="GET",body,allow=true,editorialBearer="")=> {
   const url=new URL("https://app.example"+path);
   const headers=allow?{"x-session-id":"session-allow","x-session-token":"secret"}:{"x-session-id":"intruder","x-session-token":"wrong"};
   if(editorialBearer)headers["x-editorial-job-token"]=editorialBearer;
   if(body)headers["content-type"]="application/json";
   const request=new Request(url,{method,headers,body:body?JSON.stringify(body):undefined});
   return editorialJobApi(request,env,url,authorize);
 };
 const formCall=(path,fileBytes,allow=true,editorialBearer="")=>{
   const url=new URL("https://app.example"+path);
   const headers=allow?{"x-session-id":"session-allow","x-session-token":"secret"}:
                       {"x-session-id":"intruder","x-session-token":"wrong"};
   if(editorialBearer)headers["x-editorial-job-token"]=editorialBearer;
   const form=new FormData();
   form.append("file",new Blob([fileBytes],{type:"image/png"}),"corrected-version.png");
   return editorialJobApi(new Request(url,{method:"POST",headers,body:form}),env,url,authorize);
 };
 return {r2,mg4k,env,session,call,formCall};
}
const QA_CHECKS={preview_reviewed:true,geometry:true,materials:true,no_hdr:true};
async function intake(h){
 return createEditorialIntakeJob(h.env,h.session,{filename:"New_photo.jpg",mime:"image/jpeg",source_key:"tropicana-park/DSC09818/uploads/session-allow/test.jpg",source_sha256:"a".repeat(64),bytes:22000});
}
async function tech(h,job){
 const geom=job.correction_plan?.type==="GEOMETRY_FACADE_QUAD_V1";
 const masterKey="tropicana-park/editorial-jobs/"+job.job_id+"/technical/master16.tif";
 const bytes=new Uint8Array(1100000);bytes.set([73,73,43,0]); // Genuine BigTIFF magic for negative file-type gate.
 if(job.correction_plan)bytes[256]=job.revision_num||2;
 const digest=await crypto.subtle.digest("SHA-256",bytes);
 const sha=[...new Uint8Array(digest)].map(v=>v.toString(16).padStart(2,"0")).join("");
 await h.r2.put(masterKey,bytes,{
   sha256:digest,httpMetadata:{contentType:"image/tiff"},customMetadata:{sha256:sha}
 });
 const proxyBytes=new TextEncoder().encode("REAL_JPEG_PROXY_TEST_BYTES_LONG_ENOUGH");
 const proxyDigest=await crypto.subtle.digest("SHA-256",proxyBytes);
 const proxySHA=[...new Uint8Array(proxyDigest)].map(v=>v.toString(16).padStart(2,"0")).join("");
 await h.r2.put("tropicana-park/editorial-jobs/"+job.job_id+"/technical/fullres-preview.jpg",proxyBytes,{
   sha256:proxyDigest,httpMetadata:{contentType:"image/jpeg"},customMetadata:{sha256:proxySHA}
 });
 await h.r2.put("tropicana-park/editorial-jobs/"+job.job_id+"/technical/qa.json",JSON.stringify({
   job_id:job.job_id,source_sha256:job.source_sha256,
   master_key:masterKey,master_sha256:sha,master_bytes:1100000,
   preview_sha256:proxySHA,preview_bytes:proxyBytes.byteLength,
   master_bit_depth:16,technical_status:"TECHNICAL_QA_PASS",
   width:640,height:480,source_signal_bits:8,source_kind:"RASTER",
   technical_version:job.correction_plan?(geom?"CONTROLLED_GEOMETRY_RECTIFICATION_V1":"DETERMINISTIC_PHOTOMETRIC_REWORK_V1"):"AUTO_TECH_MASTER_V2",
   geometry:job.correction_plan?.parent_context?.geometry||(geom?"CONTROLLED_PROJECTIVE_WARP":"IDENTITY_NO_CORRECTION"),
   parent_input_sha256:job.correction_plan?.photometric_policy==="EXPLICIT_PARENT_MASTER_V2"?job.correction_plan.parent_master_sha256:null,
   auto_optics_correction:job.correction_plan?null:{
     schema:2,engine:"AUTO_PROFILED_OPTICS_V2",status:"HOLD",completeness:"NONE",
     reason:"OPTICS_METADATA_INCOMPLETE",profile_verified:false,profile_id:null,
     HDR_applied:false,generative_processing:false,
     distortion:{status:"HOLD",reason:"OPTICS_METADATA_INCOMPLETE",profile_verified:false,HDR_applied:false,generative_processing:false},
     chromatic_aberration:{status:"HOLD",reason:"OPTICS_METADATA_INCOMPLETE",profile_verified:false,HDR_applied:false,generative_processing:false},
     vignetting:{status:"HOLD",reason:"OPTICS_METADATA_INCOMPLETE",profile_verified:false,HDR_applied:false,generative_processing:false},
     crop_area_fraction:0,invalid_source_fraction:0,changed_mean_absolute_fraction:0
   },
   auto_geometry_correction:job.correction_plan?null:{
     schema:1,engine:"AUTO_CAMERA_ROLL_SAFE_CROP_V1",status:"NO_CHANGE_NEEDED",
     geometry_transform:"IDENTITY",HDR_applied:false,generative_processing:false
   },
   auto_vertical_perspective_correction:job.correction_plan?null:{
     schema:1,engine:"AUTO_VERTICAL_PERSPECTIVE_V1",status:"HOLD",
     reason:"VERTICAL_VP_INSUFFICIENT_LINES",geometry_transform:"IDENTITY",HDR_applied:false,generative_processing:false
   },
   auto_photometric_correction:job.correction_plan?null:{
     schema:1,engine:"AUTO_NEUTRAL_PHOTOMETRY_V1",status:"NO_CHANGE_NEEDED",
     exposure_status:"NO_CHANGE_NEEDED",color_status:"NO_CHANGE_NEEDED",
     HDR_applied:false,local_tone_mapping:false,generative_processing:false,operations:[]
   },
   HDR_applied:false,virtual_exposures:false,local_HDR:false,
   qa_checks:{HDR_ABSENT:"PASS",SOURCE_SHA256:"PASS",
     GEOMETRY_UNCHANGED:geom?"NOT_APPLICABLE":"PASS",
     GEOMETRY_TRANSFORM_EVIDENCED:geom?"PASS":"NOT_APPLICABLE",
     TIFF_READBACK:"PASS",
     PARENT_MASTER_SHA256:"PASS",PARENT_GEOMETRY_PRESERVED:"PASS",
     AUTO_OPTICS_PROFILE_VERIFIED:geom?"NOT_APPLICABLE":"HOLD",
     AUTO_OPTICS_CORRECTED:geom?"NOT_APPLICABLE":"HOLD",
     AUTO_LENS_DISTORTION_CORRECTED:geom?"NOT_APPLICABLE":"HOLD",
     AUTO_CA_CORRECTED:geom?"NOT_APPLICABLE":"HOLD",
     AUTO_VIGNETTING_CORRECTED:geom?"NOT_APPLICABLE":"HOLD",
     AUTO_GEOMETRY_CORRECTED:geom?"NOT_APPLICABLE":"NO_CHANGE_NEEDED",
     AUTO_VERTICAL_PERSPECTIVE_CORRECTED:geom?"NOT_APPLICABLE":"HOLD",
     AUTO_EXPOSURE_CORRECTED:geom?"NOT_APPLICABLE":"NO_CHANGE_NEEDED",
     AUTO_COLOR_CORRECTED:geom?"NOT_APPLICABLE":"NO_CHANGE_NEEDED"},
   correction_status:job.correction_plan?"APPLIED":"NOT_REQUESTED",
   correction:job.correction_plan?{correction_status:"APPLIED",
     parent_job_id:job.correction_plan.parent_job_id,
     parent_master_sha256:job.correction_plan.parent_master_sha256,
     remarks_sha256:job.correction_plan.remarks_sha256,
     changed_mean_absolute_fraction:.02,
     ...(job.correction_plan.photometric_policy==="EXPLICIT_PARENT_MASTER_V2"?{
       photometric_policy:"EXPLICIT_PARENT_MASTER_V2",geometry_reference:"VERIFIED_PARENT_MASTER",
       photometric_parameters:job.correction_plan.photometric_parameters,
       clipped_pixel_fraction:0,new_black_fraction:0}:{}),
     geometry_transform:geom?"CONTROLLED_PROJECTIVE_WARP":"IDENTITY",
     operations:geom?[{op:"PROJECTIVE_RECTIFY_MARKED_FACADE",point_count:4}]:
       [{op:"GLOBAL_EXPOSURE",ev:.25}],
     ...(geom?{perspective_corrected:true,off_plane_geometry_review_required:true,
       source_quad_norm:job.correction_plan.source_quad_norm,
       invalid_border_fraction:0,max_normalized_displacement:.035}:{}),
     HDR_applied:false,generative_processing:false}:null
 }),{httpMetadata:{contentType:"application/json"}});
 return sha;
}
test("new upload is awaiting processing and never pretends to have a progress percentage",async()=>{
 const h=harness(),job=await intake(h);
 const resp=await h.call("/api/editorial/job/status?job="+job.job_id);
 const data=await resp.json();
 assert.equal(resp.status,200);
 assert.equal(data.status,"AWAITING_TECH_PROCESSING");
 assert.equal(data.progress,null);
 assert.equal(data.can_approve,false);
 assert.equal(data.can_handoff,false);
 assert.equal(data.auto_generation,false);
 for(const op of ["decision","handoff"]){
   const r=await h.call("/api/editorial/job/"+op+"?job="+job.job_id,"POST",op==="decision"?{decision:"APPROVED",master_sha256:"c".repeat(64),checks:QA_CHECKS}:undefined);
   assert.equal(r.status,409);
 }
});
test("mislabelled binary cannot be approved as 16-bit TIFF",async()=>{
 const h=harness(),job=await intake(h);const sha=await tech(h,job);
 const k="tropicana-park/editorial-jobs/"+job.job_id+"/technical/master16.tif";
 const bad=new Uint8Array(1100000);
 const digest=await crypto.subtle.digest("SHA-256",bad);
 const checksum=[...new Uint8Array(digest)].map(v=>v.toString(16).padStart(2,"0")).join("");
 await h.r2.put(k,bad,{sha256:digest,httpMetadata:{contentType:"image/tiff"},customMetadata:{sha256:checksum}});
 const qaKey="tropicana-park/editorial-jobs/"+job.job_id+"/technical/qa.json";
 const qa=await (await h.r2.get(qaKey)).json();qa.master_sha256=checksum;
 await h.r2.put(qaKey,JSON.stringify(qa),{httpMetadata:{contentType:"application/json"}});
 const data=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(data.can_approve,false);
 assert.equal(data.technical_master_ready,false);
});
test("verified source evidence is explicit and never substitutes for visual QA",async()=>{
 const h=harness(),job=await intake(h);
 let data=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(data.source_verification.status,"PENDING");
 assert.equal(data.source_verification.visual_review,"PENDING_HUMAN_QA");
 await tech(h,job);
 data=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(data.source_verification.status,"TECHNICAL_PASS");
 assert.equal(data.source_verification.sha256_status,"PASS");
 assert.equal(data.source_verification.raster_status,"PASS");
 assert.equal(data.source_verification.geometry_preservation,"PASS");
 assert.equal(data.source_verification.width,640);
 assert.equal(data.source_verification.height,480);
 assert.equal(data.source_verification.signal_bits,8);
 assert.equal(data.source_verification.perspective_correction,"NOT_PERFORMED");
 assert.equal(data.source_verification.optical_correction,"HOLD_UNCALIBRATED");
 assert.equal(data.source_verification.visual_review,"PENDING_HUMAN_QA");
 assert.equal(data.can_approve,true);
 assert.equal(data.can_handoff,false);
});
test("missing actual source-integrity proof blocks Tech Master QA and handoff",async()=>{
 const h=harness(),job=await intake(h);
 await tech(h,job);
 const p="tropicana-park/editorial-jobs/"+job.job_id+"/technical/qa.json";
 const q=await (await h.r2.get(p)).json();
 delete q.qa_checks.SOURCE_SHA256;
 await h.r2.put(p,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});
 const data=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(data.technical_master_ready,false);
 assert.equal(data.can_approve,false);
 assert.equal(data.can_download,false);
 assert.equal(data.can_handoff,false);
 assert.equal(data.source_verification.status,"PENDING");
});
test("per-job access is bound to authenticated session",async()=>{
 const h=harness(),job=await intake(h);
 for(const op of ["status","download"]){
   const r=await h.call("/api/editorial/job/"+op+"?job="+job.job_id,"GET",null,false);
   assert.equal(r.status,404);
 }
});
test("opaque durable job token restores QA status after short session expires",async()=>{
 const h=harness(),job=await intake(h);
 assert.match(job.job_token,/^[a-f0-9]{64}$/);
 const record=await (await h.r2.get("tropicana-park/editorial-jobs/"+job.job_id+"/job.json")).json();
 assert.equal(record.job_token,undefined);
 assert.match(record.access_hash,/^[0-9a-f]{64}$/);
 let r=await h.call("/api/editorial/job/status?job="+job.job_id,"GET",null,false,job.job_token);
 assert.equal(r.status,200);
 r=await h.call("/api/editorial/job/status?job="+job.job_id,"GET",null,false,"a".repeat(64));
 assert.equal(r.status,404);
});
test("only verified technical NO HDR evidence unlocks QA; approval enables download and staged handoff",async()=>{
 const h=harness(),job=await intake(h);
 const sha=await tech(h,job);
 let r=await h.call("/api/editorial/job/status?job="+job.job_id);
 let d=await r.json();
 assert.equal(d.status,"AWAITING_HUMAN_QA");assert.equal(d.can_approve,true);
 r=await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{decision:"APPROVED",master_sha256:"c".repeat(64),checks:QA_CHECKS});
 assert.equal(r.status,409);
 r=await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{decision:"APPROVED",master_sha256:sha});
 assert.equal(r.status,400);
 r=await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS});
 assert.equal(r.status,200);
 r=await h.call("/api/editorial/job/status?job="+job.job_id);d=await r.json();
 assert.equal(d.can_download,true);assert.equal(d.can_handoff,true);
 r=await h.call("/api/editorial/job/download?job="+job.job_id);
 assert.equal(r.status,200);assert.equal(r.headers.get("content-type"),"image/tiff");
 r=await h.call("/api/editorial/job/handoff?job="+job.job_id,"POST");
 d=await r.json();
 assert.equal(d.stage,"MG4K_MASTER_IMPORTED");assert.equal(d.generation_started,false);
 const o=await h.r2.get("tropicana-park/editorial-jobs/"+job.job_id+"/handoff.json");
 const manifest=await o.json();
 assert.equal(manifest.locks.geometry,"HARD");assert.equal(manifest.mg4k_locks.camera,"hard");
 assert.equal(manifest.generation_authorized,false);
 assert.equal(manifest.mg4k_master_key,"editorial-imports/"+job.job_id+"/approved-master16.tif");
 const original=await h.r2.get(manifest.master_key), imported=await h.mg4k.get(manifest.mg4k_master_key);
 assert.equal(imported.size,original.size);
 assert.equal(imported.httpMetadata.contentType,"image/tiff");
 assert.equal(imported.bytes?.byteLength||imported.size,1100000);
 let view=await h.call("/api/editorial/job/import-status?job="+job.job_id);
 assert.equal(view.status,200);
 const summary=await view.json();
 assert.equal(summary.generation_started,false);
 assert.equal(summary.master_sha256,sha);
 assert.equal(summary.mg4k_locks.geometry,"hard");
 view=await h.call("/api/editorial/job/import-status?job="+job.job_id,"GET",null,false);
 assert.equal(view.status,404);
 const repeat=await h.call("/api/editorial/job/handoff?job="+job.job_id,"POST");
 assert.equal(repeat.status,200);
 assert.equal((await h.mg4k.get(manifest.mg4k_master_key)).size,1100000);
 const proxyObj=await h.r2.get("tropicana-park/editorial-jobs/"+job.job_id+"/technical/fullres-preview.jpg");
 const accepted=await verifyEditorialArtisticInput(h.env,job.job_id,job.job_token,proxyObj.body);
 assert.equal(accepted.locks.camera,"hard");
 assert.equal(accepted.approved_master_sha256,sha);
 await assert.rejects(
   verifyEditorialArtisticInput(h.env,job.job_id,job.job_token,new Uint8Array([1,2,3])),
   /editorial_import_bytes_do_not_match/
 );
 await assert.rejects(
   verifyEditorialArtisticInput(h.env,job.job_id,"f".repeat(64),proxyObj.body),
   /editorial_import_forbidden/
 );
});
test("rework decision is immutable and cannot be overwritten or handed off",async()=>{
 const h=harness(),job=await intake(h);
 const sha=await tech(h,job);
 let r=await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{decision:"REWORK_REQUESTED",master_sha256:sha,
   categories:["geometry"],note:"Straighten verticals and retain unchanged architectural geometry"});
 assert.equal(r.status,200);
 r=await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS});
 assert.equal(r.status,409);
 r=await h.call("/api/editorial/job/handoff?job="+job.job_id,"POST");
 assert.equal(r.status,409);
});

test("invalid MG4K storage leaves no falsely completed handoff",async()=>{
 const h=harness(),job=await intake(h);const sha=await tech(h,job);
 await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS});
 delete h.env.TEMP_BUFFER_R7;
 const r=await h.call("/api/editorial/job/handoff?job="+job.job_id,"POST");
 assert.equal(r.status,503);
 const record=await h.r2.get("tropicana-park/editorial-jobs/"+job.job_id+"/handoff.json");
 assert.equal(record,null);
});

test("structured rework is an immutable QA decision; approval and handoff stay blocked",async()=>{
 const h=harness(),job=await intake(h),master=await tech(h,job);
 const endpoint="/api/editorial/job/decision?job="+job.job_id;
 let r=await h.call(endpoint,"POST",{decision:"REWORK_REQUESTED",master_sha256:master,categories:[],note:"Please fix geometry precisely"});
 assert.equal(r.status,400);
 r=await h.call(endpoint,"POST",{decision:"REWORK_REQUESTED",master_sha256:master,
   categories:["geometry","materials"],note:"Correct verticals without changing any facade detail"});
 assert.equal(r.status,200);
 const d=await r.json();assert.equal(d.decision,"REWORK_REQUESTED");
 const status=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(status.status,"REWORK_REQUESTED");
 assert.equal(status.revision_num,1);
 assert.equal(status.can_approve,false);
 assert.equal(status.can_rework,true);
 assert.equal(status.can_retry_rework,true);
 assert.equal(status.can_upload_revision,true);
 assert.deepEqual(status.rework.categories,["geometry","materials"]);
 assert.equal(status.rework.note,"Correct verticals without changing any facade detail");
 r=await h.call(endpoint,"POST",{decision:"APPROVED",master_sha256:master,checks:QA_CHECKS});
 assert.equal(r.status,409);
 r=await h.call("/api/editorial/job/download?job="+job.job_id);
 assert.equal(r.status,409);
 r=await h.call("/api/editorial/job/handoff?job="+job.job_id,"POST");
 assert.equal(r.status,409);
 const saved=await (await h.r2.get("tropicana-park/editorial-jobs/"+job.job_id+"/technical/decision.json")).json();
 assert.equal(saved.master_sha256,master);
 assert.equal(saved.decision,"REWORK_REQUESTED");
});
test("revised upload creates V2 with original+V1 immutable and repeats Tech QA before MG4K",async()=>{
 const h=harness(),job=await intake(h),master=await tech(h,job);
 const dispatched=[];
 h.env.TROPICANA_TECH_WORKFLOW={async create(info){dispatched.push(info);return {id:info.id}}};
 await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{
   decision:"REWORK_REQUESTED",master_sha256:master,
   categories:["geometry"],note:"Correct verticals and perspective with strict architectural locks"
 });
 const bytes=new Uint8Array(34000);bytes.set([137,80,78,71,13,10,26,10]);bytes[101]=43;
 const revise="/api/editorial/job/revision?job="+job.job_id;
 let r=await h.formCall(revise,bytes,false);
 assert.equal(r.status,404);
 r=await h.formCall(revise,bytes,false,job.job_token);
 assert.equal(r.status,201);
 const created=await r.json();
 assert.equal(created.revision_num,2);
 assert.equal(created.parent_job_id,job.job_id);
 assert.equal(created.root_job_id,job.job_id);
 assert.equal(created.status,"QUEUED");
 assert.equal(created.generation_started,false);
 assert.equal(dispatched.length,1);
 assert.equal(dispatched[0].id,created.job_id);
 assert.notEqual(created.job_id,job.job_id);
 const parent=await (await h.r2.get("tropicana-park/editorial-jobs/"+job.job_id+"/job.json")).json();
 const child=await (await h.r2.get("tropicana-park/editorial-jobs/"+created.job_id+"/job.json")).json();
 assert.equal(parent.parent_job_id,null);
 assert.equal(parent.revision_num,1);
 assert.equal(child.parent_job_id,job.job_id);
 assert.equal(child.revision_num,2);
 assert.equal(child.access_hash,parent.access_hash);
 assert.notEqual(child.source_key,parent.source_key);
 const revisionLink=await (await h.r2.get("tropicana-park/editorial-jobs/"+job.job_id+"/rework/revision.json")).json();
 assert.equal(revisionLink.job_id,created.job_id);
 const statusParent=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(statusParent.status,"REVISION_CREATED");
 assert.equal(statusParent.next_revision_job_id,created.job_id);
 const statusChild=await (await h.call("/api/editorial/job/status?job="+created.job_id,"GET",null,false,job.job_token)).json();
 assert.equal(statusChild.status,"QUEUED");
 assert.equal(statusChild.progress,0);
 assert.equal(statusChild.can_start_processing,false);
 assert.equal(statusChild.can_approve,false);
 assert.equal(statusChild.parent_job_id,job.job_id);
 const source=await h.call("/api/editorial/job/source?job="+created.job_id,"GET",null,false,job.job_token);
 assert.equal(source.status,200);
 assert.equal(source.headers.get("content-type"),"image/png");
 const a=await source.arrayBuffer();
 assert.equal(a.byteLength,34000);
 r=await h.formCall(revise,bytes);
 assert.equal(r.status,409);
 assert.equal((await h.r2.get("tropicana-park/editorial-jobs/"+job.job_id+"/technical/master16.tif")).size,1100000);
 const childMaster=await tech(h,child);
 r=await h.call("/api/editorial/job/decision?job="+created.job_id,"POST",{
   decision:"APPROVED",master_sha256:childMaster,checks:QA_CHECKS},false,job.job_token);
 assert.equal(r.status,200);
 r=await h.call("/api/editorial/job/handoff?job="+created.job_id,"POST",null,false,job.job_token);
 assert.equal(r.status,200);
 const handoff=await (await h.r2.get("tropicana-park/editorial-jobs/"+created.job_id+"/handoff.json")).json();
 assert.equal(handoff.master_sha256,childMaster);
 assert.notEqual(handoff.master_sha256,undefined);
 assert.equal(handoff.generation_authorized,false);
 const originalDecision=await (await h.r2.get("tropicana-park/editorial-jobs/"+job.job_id+"/technical/decision.json")).json();
 assert.equal(originalDecision.decision,"REWORK_REQUESTED");
});
test("unchanged revised source is held; already rejected job requires new version",async()=>{
 const h=harness(),job=await intake(h),master=await tech(h,job);
 await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{
   decision:"REWORK_REQUESTED",master_sha256:master,categories:["color"],note:"Fix white balance while preserving actual material colors"
 });
 const bytes=new Uint8Array(20000);
 const digest=await crypto.subtle.digest("SHA-256",bytes);
 const identicalSHA=[...new Uint8Array(digest)].map(v=>v.toString(16).padStart(2,"0")).join("");
 // Simulate a correction identical to the registered source (no-op).
 const k="tropicana-park/editorial-jobs/"+job.job_id+"/job.json";
 const stored=await (await h.r2.get(k)).json();
 stored.source_sha256=identicalSHA;
 await h.r2.put(k,JSON.stringify(stored),{httpMetadata:{contentType:"application/json"}});
 const r=await h.formCall("/api/editorial/job/revision?job="+job.job_id,bytes);
 assert.equal(r.status,409);
 const result=await r.json();assert.equal(result.error,"revision_source_unchanged");
});

test("concurrent corrected-source submissions allow exactly one version and clean up losers",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{
   decision:"REWORK_REQUESTED",master_sha256:sha,categories:["detail"],
   note:"Correct image detail without sharpening architectural edges unnaturally"
 });
 const launched=[];
 h.env.TROPICANA_TECH_WORKFLOW={async create(x){launched.push(x.id);return {id:x.id}}};
 const image=new Uint8Array(25000);image[0]=137;image[1]=80;image[88]=73;
 const path="/api/editorial/job/revision?job="+job.job_id;
 const [a,b]=await Promise.all([h.formCall(path,image),h.formCall(path,image)]);
 const statuses=[a.status,b.status].sort();
 assert.deepEqual(statuses,[201,409]);
 assert.equal(launched.length,1);
 const root="tropicana-park/editorial-jobs/"+job.job_id+"/";
 const revision=await (await h.r2.get(root+"rework/revision.json")).json();
 assert.equal(launched[0],revision.job_id);
 const childRecords=[...h.r2.map.keys()].filter(k=>k.startsWith("tropicana-park/editorial-jobs/")&&
   k.endsWith("/job.json")&&k!==root+"job.json");
 assert.equal(childRecords.length,1);
 const revisedInputs=[...h.r2.map.keys()].filter(k=>k.startsWith("tropicana-park/editorial-revisions/"));
 assert.equal(revisedInputs.length,1);
});

test("auto rework geometry requires anchors; no V2 and no paid generation",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{
   decision:"REWORK_REQUESTED",master_sha256:sha,
   categories:["geometry"],note:"Correct facade perspective with verified architectural controls"
 });
 const st=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(st.can_auto_rework,false);
 const runs=[];h.env.TROPICANA_TECH_WORKFLOW={async create(x){runs.push(x);return x}};
 const r=await h.call("/api/editorial/job/rework/auto?job="+job.job_id,"POST",{});
 assert.equal(r.status,409);
 const body=await r.json();assert.equal(body.status,"HOLD");
 assert.equal(body.generation_started,false);
 assert.equal(runs.length,0);
 assert.equal(await h.r2.get("tropicana-park/editorial-jobs/"+job.job_id+"/rework/revision.json"),null);
});

test("auto V2 preserves source, changes master and keeps human QA mandatory",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{
  decision:"REWORK_REQUESTED",master_sha256:sha,categories:["exposure","color"],
  note:"Fix measured underexposure and neutral white balance"
 });
 const created=[];h.env.TROPICANA_TECH_WORKFLOW={async create(x){created.push(x);return x}};
 const forbidden=await h.call("/api/editorial/job/rework/auto?job="+job.job_id,"POST",{},false);
 assert.equal(forbidden.status,404);
 const missing=await h.call("/api/editorial/job/rework/auto?job="+job.job_id,"POST",{});
 assert.equal(missing.status,422);assert.equal(created.length,0);
 const res=await h.call("/api/editorial/job/rework/auto?job="+job.job_id,"POST",{photometric_parameters:{exposure:.25,color:[1.02,1,.98]}});
 assert.equal(res.status,201);
 const out=await res.json();assert.equal(out.source_unchanged,true);
 assert.equal(out.generation_started,false);
 assert.equal(created.length,1);assert.equal(created[0].id,out.job_id);
 const k="tropicana-park/editorial-jobs/";
 const original=await (await h.r2.get(k+job.job_id+"/job.json")).json();
 const v2=await (await h.r2.get(k+out.job_id+"/job.json")).json();
 assert.equal(v2.source_key,original.source_key);
 assert.equal(v2.source_sha256,original.source_sha256);
 assert.equal(v2.access_hash,original.access_hash);
 assert.equal(v2.correction_plan.parent_master_sha256,sha);
 assert.equal(v2.correction_plan.geometry_transform,"IDENTITY");
 const unready=await (await h.call("/api/editorial/job/status?job="+v2.job_id,"GET",null,false,job.job_token)).json();
 assert.equal(unready.can_approve,false);
 const correctedSha=await tech(h,v2);assert.notEqual(correctedSha,sha);
 const ready=await (await h.call("/api/editorial/job/status?job="+v2.job_id,"GET",null,false,job.job_token)).json();
 assert.equal(ready.technical_master_ready,true);
 assert.equal(ready.technical_correction.status,"APPLIED");
 assert.equal(ready.can_handoff,false);
 const blocked=await h.call("/api/editorial/job/handoff?job="+v2.job_id,"POST",null,false,job.job_token);
 assert.equal(blocked.status,409);
 const approved=await h.call("/api/editorial/job/decision?job="+v2.job_id,"POST",{
  decision:"APPROVED",master_sha256:correctedSha,checks:QA_CHECKS
 },false,job.job_token);
 assert.equal(approved.status,200);
 const status=await (await h.call("/api/editorial/job/status?job="+v2.job_id,"GET",null,false,job.job_token)).json();
 assert.equal(status.can_handoff,true);
 assert.equal((await h.call("/api/editorial/job/rework/auto?job="+job.job_id,"POST",{})).status,409);
});

test("auto correction HOLD permits controlled corrected-source V3 without overwriting V1/V2",async()=>{
 const h=harness(),v1=await intake(h),sha=await tech(h,v1);
 await h.call("/api/editorial/job/decision?job="+v1.job_id,"POST",{
  decision:"REWORK_REQUESTED",master_sha256:sha,categories:["exposure"],
  note:"Exposure needs measured correction; review all bright regions"
 });
 h.env.TROPICANA_TECH_WORKFLOW={async create(x){return {id:x.id}}};
 const auto=await (await h.call("/api/editorial/job/rework/auto?job="+v1.job_id,"POST",{photometric_parameters:{exposure:.25}})).json();
 const v2=auto.job_id;
 await h.r2.put("tropicana-park/editorial-jobs/"+v2+"/processing-state.json",
  JSON.stringify({job_id:v2,status:"HOLD",stage:"correction_hold",
   message:"No safe change measurable",progress:null}),
  {httpMetadata:{contentType:"application/json"}});
 const state=await (await h.call("/api/editorial/job/status?job="+v2,"GET",null,false,v1.job_token)).json();
 assert.equal(state.status,"HOLD");
 assert.equal(state.can_upload_revision,true);
 assert.equal(state.can_approve,false);
 assert.equal(state.can_handoff,false);
 const img=new Uint8Array(30000);img.set([137,80,78,71,13,10,26,10]);img[20]=92;
 const created=await h.formCall("/api/editorial/job/revision?job="+v2,img,false,v1.job_token);
 assert.equal(created.status,201);
 const result=await created.json();
 assert.equal(result.revision_num,3);
 const v3=await (await h.r2.get("tropicana-park/editorial-jobs/"+result.job_id+"/job.json")).json();
 assert.equal(v3.parent_job_id,v2);
 assert.equal(v3.root_job_id,v1.job_id);
 assert.equal(v3.correction_plan,null);
 const old=await (await h.r2.get("tropicana-park/editorial-jobs/"+v1.job_id+"/technical/decision.json")).json();
 assert.equal(old.decision,"REWORK_REQUESTED");
});

test("guided facade geometry rejects missing points, validates ownership, creates real V2 with human QA",async()=>{
 const h=harness(),v1=await intake(h),sha=await tech(h,v1);
 await h.call("/api/editorial/job/decision?job="+v1.job_id,"POST",{
  decision:"REWORK_REQUESTED",master_sha256:sha,
  categories:["geometry"],note:"Straighten facade verticals and perspective using verified four corners"
 });
 const st=await (await h.call("/api/editorial/job/status?job="+v1.job_id)).json();
 assert.equal(st.can_geometry_rework,true);
 const path="/api/editorial/job/rework/geometry?job="+v1.job_id;
 const source_quad_norm=[[0.18,0.23],[0.82,0.225],[0.825,0.77],[0.175,0.775]];
 const plan={source_quad_norm,facade_assumption_confirmed:true};
 let r=await h.call(path,"POST",plan,false);
 assert.equal(r.status,404,"session and capability required");
 r=await h.call(path,"POST",{source_quad_norm:source_quad_norm.slice(0,3),facade_assumption_confirmed:true});
 assert.equal(r.status,422,"four anchors are mandatory");
 r=await h.call(path,"POST",{source_quad_norm,facade_assumption_confirmed:false});
 assert.equal(r.status,422,"human rectangular-plane confirmation is mandatory");
 const invalid=[source_quad_norm[0],source_quad_norm[2],source_quad_norm[1],source_quad_norm[3]];
 r=await h.call(path,"POST",{source_quad_norm:invalid,facade_assumption_confirmed:true});
 assert.equal(r.status,422,"invalid order must HOLD without job creation");
 const launched=[];
 h.env.TROPICANA_TECH_WORKFLOW={async create(x){launched.push(x.id);return {id:x.id}}};
 r=await h.call(path,"POST",plan);
 assert.equal(r.status,201);
 const data=await r.json();
 assert.equal(data.revision_num,2);
 assert.equal(data.source_unchanged,true);
 assert.equal(data.generation_started,false);
 assert.equal(launched.length,1);
 assert.equal(launched[0],data.job_id);
 const k="tropicana-park/editorial-jobs/";
 const a=await (await h.r2.get(k+v1.job_id+"/job.json")).json();
 const child=await (await h.r2.get(k+data.job_id+"/job.json")).json();
 assert.equal(child.parent_job_id,v1.job_id);
 assert.equal(child.root_job_id,v1.job_id);
 assert.equal(child.source_key,a.source_key);
 assert.equal(child.source_sha256,a.source_sha256);
 assert.equal(child.access_hash,a.access_hash);
 assert.equal(child.correction_plan.geometry_transform,"CONTROLLED_PROJECTIVE_WARP");
 assert.deepEqual(child.correction_plan.source_quad_norm,source_quad_norm);
 assert.equal(child.correction_plan.HDR_allowed,false);
 const before=await (await h.call("/api/editorial/job/status?job="+data.job_id,"GET",null,false,v1.job_token)).json();
 assert.equal(before.can_approve,false);
 assert.equal(before.can_handoff,false);
 const master=await tech(h,child);
 assert.notEqual(master,sha);
 const after=await (await h.call("/api/editorial/job/status?job="+data.job_id,"GET",null,false,v1.job_token)).json();
 assert.equal(after.technical_master_ready,true);
 assert.equal(after.source_verification.geometry_preservation,"CORRECTED_PENDING_HUMAN_QA");
 assert.equal(after.technical_correction.geometry_correction,"CONTROLLED_PENDING_VISUAL_QA");
 assert.equal(after.technical_correction.evidence.perspective_corrected,true);
 assert.equal(after.can_handoff,false);
 const blocked=await h.call("/api/editorial/job/handoff?job="+data.job_id,"POST",null,false,v1.job_token);
 assert.equal(blocked.status,409);
 r=await h.call(path,"POST",plan);
 assert.equal(r.status,409,"second geometry V2 must not overwrite first");
 const saved=await (await h.r2.get(k+v1.job_id+"/technical/decision.json")).json();
 assert.equal(saved.decision,"REWORK_REQUESTED");
});
test("geometry QA fails closed if provenance claims unchanged or lacks controlled projective evidence",async()=>{
 const h=harness(),v1=await intake(h),sha=await tech(h,v1);
 await h.call("/api/editorial/job/decision?job="+v1.job_id,"POST",{
  decision:"REWORK_REQUESTED",master_sha256:sha,categories:["geometry"],
  note:"Correct four-corner planar facade, preserve off-plane objects"
 });
 h.env.TROPICANA_TECH_WORKFLOW={async create(x){return x}};
 const plan={source_quad_norm:[[0.18,0.23],[0.82,0.225],[0.825,0.77],[0.175,0.775]],facade_assumption_confirmed:true};
 const created=await (await h.call("/api/editorial/job/rework/geometry?job="+v1.job_id,"POST",plan)).json();
 const k="tropicana-park/editorial-jobs/";
 const child=await (await h.r2.get(k+created.job_id+"/job.json")).json();
 await tech(h,child);
 const path=k+created.job_id+"/technical/qa.json";
 const qa=await (await h.r2.get(path)).json();
 qa.qa_checks.GEOMETRY_TRANSFORM_EVIDENCED="PENDING";
 await h.r2.put(path,JSON.stringify(qa),{httpMetadata:{contentType:"application/json"}});
 const status=await (await h.call("/api/editorial/job/status?job="+created.job_id,"GET",null,false,v1.job_token)).json();
 assert.equal(status.technical_master_ready,false);
 assert.equal(status.can_approve,false);
 assert.equal(status.can_handoff,false);
});


test("geometry may be previewed without deciding V1, then one deliberate commit creates V2",async()=>{
 const h=harness(),v1=await intake(h),sha=await tech(h,v1);
 const quad=[[.18,.23],[.82,.225],[.825,.77],[.175,.775]];
 const uri="/api/editorial/job/rework/geometry?job="+v1.job_id;
 let state=await (await h.call("/api/editorial/job/status?job="+v1.job_id)).json();
 assert.equal(state.can_geometry_rework,true,"geometry action must be exposed before rework");
 assert.equal(state.can_rework,true);
 assert.equal(state.approval,null,"source V1 still awaits a human decision");
 const k="tropicana-park/editorial-jobs/"+v1.job_id+"/";
 const reason="Исправить перспективу по 4 точкам без изменения архитектурных деталей";
 const plan={source_quad_norm:quad,facade_assumption_confirmed:true,
   master_sha256:sha,note:reason,commit_parent_return:true};
 let req=await h.call(uri,"POST",plan,false);
 assert.equal(req.status,404,"anonymous caller must never modify V1");
 req=await h.call(uri,"POST",{...plan,source_quad_norm:quad.slice(0,3)});
 assert.equal(req.status,422,"missing controls rejected");
 req=await h.call(uri,"POST",{...plan,commit_parent_return:false});
 assert.equal(req.status,422,"no implied irreversible return");
 req=await h.call(uri,"POST",{...plan,master_sha256:"f".repeat(64)});
 assert.equal(req.status,422,"stale master rejected");
 assert.equal(await h.r2.get(k+"technical/decision.json"),null);
 assert.equal(await h.r2.get(k+"rework/revision.json"),null);
 const started=[];
 h.env.TROPICANA_TECH_WORKFLOW={async create(x){started.push(x);return {id:x.id}}};
 req=await h.call(uri,"POST",plan);
 assert.equal(req.status,201);
 const result=await req.json();
 assert.equal(result.revision_num,2);
 assert.equal(result.source_unchanged,true);
 assert.equal(result.generation_started,false);
 assert.equal(started.length,1);
 const decision=await (await h.r2.get(k+"technical/decision.json")).json();
 assert.equal(decision.decision,"REWORK_REQUESTED");
 assert.deepEqual(decision.categories,["geometry"]);
 assert.equal(decision.master_sha256,sha);
 assert.equal(decision.note,reason);
 const parent=await (await h.r2.get(k+"job.json")).json();
 const child=await (await h.r2.get("tropicana-park/editorial-jobs/"+result.job_id+"/job.json")).json();
 assert.equal(child.source_key,parent.source_key);
 assert.equal(child.source_sha256,parent.source_sha256);
 assert.equal(child.parent_job_id,v1.job_id);
 assert.equal(child.correction_plan.geometry_transform,"CONTROLLED_PROJECTIVE_WARP");
 state=await (await h.call("/api/editorial/job/status?job="+result.job_id,"GET",null,false,v1.job_token)).json();
 assert.equal(state.can_handoff,false);
 assert.equal(state.can_approve,false);
 const master=await tech(h,child);
 assert.notEqual(master,sha);
 state=await (await h.call("/api/editorial/job/status?job="+result.job_id,"GET",null,false,v1.job_token)).json();
 assert.equal(state.technical_master_ready,true);
 assert.equal(state.can_handoff,false);
 req=await h.call(uri,"POST",plan);
 assert.equal(req.status,409,"one parent source cannot silently spawn duplicate V2s");
});


test("auto geometry observations are shown separately from actual correction",async()=>{
 const h=harness(),job=await intake(h);
 await tech(h,job);
 const p="tropicana-park/editorial-jobs/"+job.job_id+"/technical/qa.json";
 const qa=await (await h.r2.get(p)).json();
 qa.auto_geometry_analysis={
   status:"OBSERVATION_ONLY",pixels_corrected:false,automatic_correction_applied:false,
   vertical_inlier_count:12,verticals:{median_tilt_deg:2.35,status:"CANDIDATE_FOR_VALIDATION"},
   scene:{intent:"FRONT_CANDIDATE",confidence:.93}
 };
 await h.r2.put(p,JSON.stringify(qa),{httpMetadata:{contentType:"application/json"}});
 let st=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(st.automatic_geometry_analysis.status,"OBSERVATION_ONLY");
 assert.equal(st.automatic_geometry_analysis.vertical_lines,12);
 assert.equal(st.automatic_geometry_analysis.vertical_tilt_deg,2.35);
 assert.equal(st.automatic_geometry_analysis.correction_applied,false);
 assert.equal(st.automatic_geometry_analysis.intent,"FRONT_CANDIDATE");
 assert.equal(st.source_verification.perspective_correction,"NOT_PERFORMED");
 assert.equal(st.can_handoff,false);
 delete qa.auto_geometry_analysis;
 await h.r2.put(p,JSON.stringify(qa),{httpMetadata:{contentType:"application/json"}});
 st=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(st.automatic_geometry_analysis,null,"old jobs must not receive fake analysis");
});


test("active TECH MASTER V2 performs geometry in the primary pass and disables legacy reprocess",async()=>{
 const h=harness(),job=await intake(h);await tech(h,job);
 const current=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(current.can_auto_geometry_reprocess,false);
 assert.equal(current.can_geometry_rework,true,"guided four-corner fallback remains available for human-requested rework");
 assert.equal(current.technical_master_ready,true);
 assert.equal(current.can_approve,true);
 assert.equal(current.can_handoff,false);
 const uri="/api/editorial/job/auto-geometry?job="+job.job_id;
 const reply=await h.call(uri,"POST",{});
 assert.equal(reply.status,409,"primary automatic geometry must not spawn a redundant V2");
});

test("automatic camera levelling evidence must pass independent QA checks",async()=>{
 const h=harness(),job=await intake(h);
 await tech(h,job);
 const p="tropicana-park/editorial-jobs/"+job.job_id+"/technical/qa.json";
 const original=await (await h.r2.get(p)).json();
 const base={
   schema:1,engine:"AUTO_CAMERA_ROLL_SAFE_CROP_V1",status:"APPLIED",
   geometry_transform:"AUTO_CAMERA_ROLL_CORRECTION",
   HDR_applied:false,generative_processing:false,
   vertical_residual_before_deg:2.35,vertical_residual_after_deg:.19,
   crop_area_fraction:.074,lost_salient_edge_fraction:.015,
   invalid_border_fraction:0,changed_mean_absolute_fraction:.038,
   camera_roll_correction_deg:-2.35,
   operations:[{op:"AUTOMATIC_CAMERA_ROLL_LEVEL",angle_deg:-2.35}]
 };
 const variant=(correction,qaChecks={})=>({
   ...original,geometry:"AUTO_CAMERA_ROLL_CORRECTION",
   auto_geometry_correction:correction,
   qa_checks:{...original.qa_checks,GEOMETRY_UNCHANGED:"NOT_APPLICABLE",
     GEOMETRY_TRANSFORM_EVIDENCED:"PASS",AUTO_GEOMETRY_CORRECTED:"PASS",...qaChecks}
 });
 const check=async qa=>{
   await h.r2.put(p,JSON.stringify(qa),{httpMetadata:{contentType:"application/json"}});
   return (await (await h.call("/api/editorial/job/status?job="+job.job_id)).json());
 };
 let result=await check(variant(base));
 assert.equal(result.technical_master_ready,true);
 assert.equal(result.source_verification.geometry_preservation,"AUTO_LEVELLED_PENDING_HUMAN_QA");
 assert.equal(result.automatic_geometry_analysis,null,"no fabricated B1 evidence");
 assert.equal(result.can_handoff,false);
 const invalids=[
   variant({...base,vertical_residual_after_deg:1.2}),
   variant({...base,invalid_border_fraction:.01}),
   variant({...base,crop_area_fraction:.2}),
   variant({...base,operations:[]}),
   variant({...base,changed_mean_absolute_fraction:0}),
   variant({...base,geometry_transform:"IDENTITY"}),
   variant({...base,HDR_applied:true}),
   variant(base,{AUTO_GEOMETRY_CORRECTED:"NOT_APPLICABLE"})
 ];
 for(const invalid of invalids){
   result=await check(invalid);
   assert.equal(result.technical_master_ready,false,"tampered automatic evidence accepted");
   assert.equal(result.can_approve,false);
   assert.equal(result.can_handoff,false);
 }
});


test("explicit automatic frontality creates an immutable-source job without pretending human anchors",async()=>{
 const h=harness(),v1=await intake(h),sha=await tech(h,v1);
 const qaKey="tropicana-park/editorial-jobs/"+v1.job_id+"/technical/qa.json";
 const qa=await (await h.r2.get(qaKey)).json();
 qa.auto_geometry_analysis={status:"OBSERVATION_ONLY",scene:{intent:"FRONT_CANDIDATE"}};
 await h.r2.put(qaKey,JSON.stringify(qa));
 await h.call("/api/editorial/job/decision?job="+v1.job_id,"POST",{
  decision:"REWORK_REQUESTED",master_sha256:sha,categories:["geometry"],
  note:"Correct the horizontal perspective of this frontal facade"
 });
 const uri="/api/editorial/job/rework/geometry?job="+v1.job_id;
 const launched=[];h.env.TROPICANA_TECH_WORKFLOW={async create(x){launched.push(x);return {id:x.id}}};
 const input={anchor_mode:"AUTO_FRONT",frontality_requested:true};
 assert.equal((await h.call(uri,"POST",input,false)).status,404);
 assert.equal((await h.call(uri,"POST",{...input,frontality_requested:false})).status,422);
 const response=await h.call(uri,"POST",input);
 assert.equal(response.status,201);
 const d=await response.json();
 assert.equal(d.generation_started,false);
 assert.equal(launched.length,1);
 const child=await (await h.r2.get("tropicana-park/editorial-jobs/"+d.job_id+"/job.json")).json();
 assert.equal(child.source_sha256,v1.source_sha256);
 assert.equal(child.source_key,v1.source_key);
 assert.equal(child.correction_plan.anchor_mode,"AUTO_FRONT");
 assert.equal(child.correction_plan.frontality_requested,true);
 assert.equal(child.correction_plan.source_quad_norm,undefined);
 assert.equal(child.correction_plan.facade_assumption_confirmed,undefined);
 assert.equal(child.correction_plan.HDR_allowed,false);
 assert.equal(child.correction_plan.human_approval_required,true);
 const pending=await (await h.call("/api/editorial/job/status?job="+d.job_id)).json();
 assert.equal(pending.can_handoff,false);
 assert.equal(pending.can_approve,false);
});

test("measured angled geometry HOLD cannot be approved and can be reprocessed from original",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const prefix="tropicana-park/editorial-jobs/";
 const key=prefix+job.job_id+"/technical/qa.json";
 const q=await (await h.r2.get(key)).json();
 q.auto_geometry_analysis={status:"OBSERVATION_ONLY",scene:{intent:"ANGLE"},verticals:{status:"CANDIDATE_FOR_VALIDATION",median_tilt_deg:-1.1791}};
 q.auto_geometry_correction={...q.auto_geometry_correction,status:"HOLD",reason:"INDEPENDENT_VERTICAL_SUPPORT_INSUFFICIENT"};
 q.auto_vertical_perspective_correction={...q.auto_vertical_perspective_correction,status:"NO_CHANGE_NEEDED"};
 q.qa_checks={...q.qa_checks,AUTO_GEOMETRY_CORRECTED:"HOLD",AUTO_VERTICAL_PERSPECTIVE_CORRECTED:"NO_CHANGE_NEEDED"};
 await h.r2.put(key,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});
 const status=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(status.geometry_hold,true);
 assert.equal(status.geometry_hold_reason,"VERTICALS_UNCONFIRMED");
 assert.equal(status.source_verification.geometry_preservation,"GEOMETRY_HOLD");
 assert.equal(status.can_approve,false);
 assert.equal(status.can_auto_geometry_reprocess,true);
 assert.equal((await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS})).status,409);
 const launches=[];h.env.TROPICANA_TECH_WORKFLOW={async create(x){launches.push(x)}};
 const uri="/api/editorial/job/auto-geometry?job="+job.job_id;
 assert.equal((await h.call(uri,"POST",{},false)).status,404);
 const res=await h.call(uri,"POST",{});
 assert.equal(res.status,201);
 const d=await res.json(),child=await (await h.r2.get(prefix+d.job_id+"/job.json")).json();
 assert.equal(child.source_sha256,job.source_sha256);
 assert.equal(child.source_key,job.source_key);
 assert.equal(child.correction_plan,null);
 assert.equal(launches.length,1);
 assert.equal((await h.call(uri,"POST",{})).status,409);
});

test("old failed automatic facade version can retry without a master or reupload",async()=>{
 const h=harness(),root=await intake(h);
 const child=await createEditorialIntakeJob(h.env,h.session,{filename:root.filename,mime:root.mime,source_key:root.source_key,source_sha256:root.source_sha256,bytes:root.source_bytes,parent_job_id:root.job_id,root_job_id:root.job_id,revision_num:2,inherit_access_hash:root.access_hash,correction_plan:{type:"GEOMETRY_FACADE_QUAD_V1",anchor_mode:"AUTO_FRONT",parent_master_sha256:"b".repeat(64),categories:["geometry"]}});
 const prefix="tropicana-park/editorial-jobs/";
 await h.r2.put(prefix+child.job_id+"/processing-state.json",JSON.stringify({status:"HOLD",stage:"correction_hold",error:"CORRECTION_HOLD:multiple_architectural_directions_detected"}));
 const status=await (await h.call("/api/editorial/job/status?job="+child.job_id)).json();
 assert.equal(status.can_auto_geometry_reprocess,true);
 h.env.TROPICANA_TECH_WORKFLOW={async create(x){}};
 const res=await h.call("/api/editorial/job/auto-geometry?job="+child.job_id,"POST",{});
 assert.equal(res.status,201);
 const result=await res.json(),v3=await (await h.r2.get(prefix+result.job_id+"/job.json")).json();
 assert.equal(v3.revision_num,3);
 assert.equal(v3.source_sha256,root.source_sha256);
 assert.equal(v3.source_key,root.source_key);
 assert.equal(v3.correction_plan,null);
});

test("mixed legacy return can be retried with a supported selection and V2 can be returned again",async()=>{
 const h=harness(),v1=await intake(h),sha=await tech(h,v1),prefix="tropicana-park/editorial-jobs/";
 const decision={decision:"REWORK_REQUESTED",master_sha256:sha,categories:["geometry","exposure","detail"],note:"Выровнять вертикали"};
 assert.equal((await h.call("/api/editorial/job/decision?job="+v1.job_id,"POST",decision)).status,200);
 const launch=[];h.env.TROPICANA_TECH_WORKFLOW={async create(x){launch.push(x)}};
 const uri="/api/editorial/job/rework/retry?job="+v1.job_id;
 assert.equal((await h.call(uri,"POST",{master_sha256:sha,categories:decision.categories,note:decision.note})).status,422);
 const input={master_sha256:sha,categories:["exposure"],note:"Исправить экспозицию",photometric_parameters:{exposure:.25}};
 assert.equal((await h.call(uri,"POST",input,false)).status,404);
 assert.equal((await h.call(uri,"POST",{...input,master_sha256:"f".repeat(64)})).status,422);
 const res=await h.call(uri,"POST",input);assert.equal(res.status,201);
 const d=await res.json(),child=await (await h.r2.get(prefix+d.job_id+"/job.json")).json();
 assert.equal(child.revision_num,2);
 assert.equal(child.source_key,v1.source_key);
 const saved=await (await h.r2.get(prefix+v1.job_id+"/technical/decision.json")).json();
 assert.deepEqual(saved.categories,decision.categories);
 const link=await (await h.r2.get(prefix+v1.job_id+"/rework/revision.json")).json();
 assert.deepEqual(link.retry_selection.categories,["exposure"]);
 assert.equal((await h.call(uri,"POST",input)).status,409);
 const sha2=await tech(h,child);
 const state=await (await h.call("/api/editorial/job/status?job="+child.job_id)).json();
 assert.equal(state.can_rework,true);
 const r2=await h.call("/api/editorial/job/decision?job="+child.job_id,"POST",{decision:"REWORK_REQUESTED",master_sha256:sha2,categories:["color"],note:"Уточнить баланс белого"});
 assert.equal(r2.status,200);
 const r3=await h.call("/api/editorial/job/rework/retry?job="+child.job_id,"POST",{master_sha256:sha2,categories:["color"],note:"Уточнить баланс белого",photometric_parameters:{color:[1.02,1,.98]}});
 assert.equal(r3.status,201);
 const v3=await (await h.r2.get(prefix+(await r3.json()).job_id+"/job.json")).json();
 assert.equal(v3.revision_num,3);
 assert.equal(v3.source_sha256,v1.source_sha256);
 assert.equal(launch.length,2);
});

test("revision progress comes from its own server state and never reaches 100 before verified QA",async()=>{
 const h=harness(),parent=await intake(h);
 const child=await createEditorialIntakeJob(h.env,h.session,{filename:parent.filename,mime:parent.mime,source_key:parent.source_key,source_sha256:parent.source_sha256,bytes:parent.source_bytes,parent_job_id:parent.job_id,root_job_id:parent.job_id,revision_num:2,inherit_access_hash:parent.access_hash});
 const url="/api/editorial/job/status?job="+child.job_id,key="tropicana-park/editorial-jobs/"+child.job_id+"/processing-state.json";
 const state=async()=>await (await h.call(url)).json();
 assert.equal((await state()).progress,0);
 assert.equal((await state()).status,"QUEUED");
 await h.r2.put(key,JSON.stringify({status:"PROCESSING",stage:"geometry_correction",progress:55}));
 assert.equal((await state()).progress,55);
 assert.equal((await state()).stage,"geometry_correction");
 await h.r2.put(key,JSON.stringify({status:"TECHNICAL_QA_PENDING",stage:"master_storage",progress:100}));
 assert.equal((await state()).progress,99);
 assert.equal((await state()).technical_master_ready,false);
 await h.r2.put(key,JSON.stringify({status:"HOLD",stage:"correction_hold",progress:null}));
 assert.equal((await state()).progress,null);
 await tech(h,child);
 assert.equal((await state()).progress,100);
 assert.equal((await state()).technical_master_ready,true);
});

test("frontal geometry return uses two-axis solver instead of repeating unchanged automatic pass",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const prefix="tropicana-park/editorial-jobs/";
 const p=prefix+job.job_id+"/technical/qa.json";
 const qa=await (await h.r2.get(p)).json();
 qa.auto_geometry_analysis={status:"OBSERVATION_ONLY",scene:{intent:"FRONT_CANDIDATE",confidence:.9253},vertical_inlier_count:21,verticals:{status:"CANDIDATE_FOR_VALIDATION",median_tilt_deg:-.625,weighted_mad_deg:.4982}};
 qa.auto_geometry_correction={...qa.auto_geometry_correction,status:"HOLD",reason:"CAMERA_ROLL_UNCERTAIN_OR_LARGE"};
 await h.r2.put(p,JSON.stringify(qa));
 const state=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(state.frontal_rework_available,true);
 assert.equal(state.can_approve,false);
 const input={decision:"REWORK_REQUESTED",master_sha256:sha,categories:["geometry"],note:"Исправить фронтальную перспективу"};
 assert.equal((await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",input)).status,200);
 h.env.TROPICANA_TECH_WORKFLOW={async create(){}};
 const res=await h.call("/api/editorial/job/rework/retry?job="+job.job_id,"POST",input);
 assert.equal(res.status,201);
 const child=await(await h.r2.get(prefix+(await res.json()).job_id+"/job.json")).json();
 assert.equal(child.correction_plan.anchor_mode,"AUTO_FRONT");
 assert.equal(child.source_key,job.source_key);
});


test("post-pitch frontal HOLD cannot be presented as complete geometry or approved",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const key="tropicana-park/editorial-jobs/"+job.job_id+"/technical/qa.json";
 const q=await (await h.r2.get(key)).json();
 q.auto_geometry_analysis={status:"OBSERVATION_ONLY",scene:{intent:"UNKNOWN"},verticals:{status:"HOLD",median_tilt_deg:1.3376}};
 q.auto_vertical_perspective_correction={...q.auto_vertical_perspective_correction,frontality_review:{intent:"FRONT_CANDIDATE",status:"HOLD",reason:"FRONT_RESIDUAL_QA_FAILED",before:{p90_deg:.84},after:{p90_deg:.64}}};
 await h.r2.put(key,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});
 const st=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(st.geometry_hold,true);
 assert.equal(st.can_approve,false);
 assert.equal(st.can_auto_geometry_reprocess,true);
 assert.equal(st.geometry_hold_reason,"FRONTAL_AXES_UNCONFIRMED");
 assert.equal(st.automatic_geometry_analysis.frontality_review.status,"HOLD");
 assert.equal((await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS})).status,409);
});


test("evidence-only photometry proof rejects invented exposure adjustments",async()=>{
 const h=harness(),job=await intake(h);await tech(h,job);
 const key="tropicana-park/editorial-jobs/"+job.job_id+"/technical/qa.json";
 const q=await (await h.r2.get(key)).json();
 q.auto_photometric_correction={...q.auto_photometric_correction,policy_version:2,policy:"EVIDENCE_ONLY_V2",status:"HOLD",exposure_status:"HOLD",color_status:"HOLD",exposure_ev:0,gain_rgb:[1,1,1],changed_mean_absolute_fraction:0,operations:[],decision:"PRESERVE_SOURCE_TONE_AND_COLOR",evidence:{assessment:"OBSERVATION_ONLY",exposure_reference_verified:false,neutral_reference_verified:false}};
 await h.r2.put(key,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});
 const st=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(st.technical_master_ready,true);
 assert.equal(st.source_verification.photometric_policy,"EVIDENCE_ONLY_V2");
 q.auto_photometric_correction.exposure_ev=-.46;
 await h.r2.put(key,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});
 const invalid=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(invalid.technical_master_ready,false);
});


test("crop-blocked high-confidence geometry reports HOLD and can retry from original",async()=>{
 const h=harness(),job=await intake(h);await tech(h,job);
 const key="tropicana-park/editorial-jobs/"+job.job_id+"/technical/qa.json";
 const q=await (await h.r2.get(key)).json();
 q.auto_geometry_analysis={scene:{intent:"UNKNOWN"},verticals:{status:"HOLD",median_tilt_deg:2.3602}};
 q.auto_vertical_perspective_correction={...q.auto_vertical_perspective_correction,
  reason:"VERTICAL_PERSPECTIVE_SAFE_CROP_OR_DRIFT_LIMIT",evidence:{angular_support_ratio:.94118}};
 await h.r2.put(key,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});
 const st=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(st.geometry_hold,true);
 assert.equal(st.can_approve,false);
 assert.equal(st.can_auto_geometry_reprocess,true);
 assert.equal(st.geometry_hold_reason,"FULL_EXTENT_LIMIT");
 assert.equal(st.automatic_geometry_analysis.perspective_reason,"VERTICAL_PERSPECTIVE_SAFE_CROP_OR_DRIFT_LIMIT");
});

test("declared neutral canvas is accepted only with full-extent proof",async()=>{
 const h=harness(),job=await intake(h);await tech(h,job);
 const key="tropicana-park/editorial-jobs/"+job.job_id+"/technical/qa.json";
 const q=await (await h.r2.get(key)).json();
 q.auto_geometry_analysis={status:"OBSERVATION_ONLY",scene:{intent:"UNKNOWN"},verticals:{status:"HOLD",median_tilt_deg:2.3602}};
 q.geometry="AUTO_VERTICAL_PERSPECTIVE_CORRECTION";
 q.qa_checks.GEOMETRY_UNCHANGED="NOT_APPLICABLE";q.qa_checks.GEOMETRY_TRANSFORM_EVIDENCED="PASS";
 q.qa_checks.AUTO_VERTICAL_PERSPECTIVE_CORRECTED="PASS";
 q.auto_vertical_perspective_correction={...q.auto_vertical_perspective_correction,status:"APPLIED",geometry_transform:"AUTO_VERTICAL_PERSPECTIVE_CORRECTION",
  crop_area_fraction:0,invalid_border_fraction:.2,max_corner_drift_fraction:.11,vertical_residual_after_deg:.05,changed_mean_absolute_fraction:.09,
  operations:[{op:"AUTO_VERTICAL_PERSPECTIVE"}],canvas_policy_version:3,canvas_review:{status:"BACKGROUND_FILLED",source_extent_preserved:true,blank_pixels_excluded_from_geometry_QA:true,generative_fill:false,background_fraction:.2,background_rgb16:[32768,32768,32768],projected_source_corners_norm:[[.01,.01],[.99,.1],[.85,.99],[.05,.9]]}};
 await h.r2.put(key,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});
 const st=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(st.technical_master_ready,true);
 assert.equal(st.automatic_geometry_analysis.canvas_review.background_fraction,.2);
 q.auto_vertical_perspective_correction.canvas_review.source_extent_preserved=false;
 await h.r2.put(key,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});
 const bad=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(bad.technical_master_ready,false);
});


test("canvas completion requires approved masked master, explicit single paid confirmation and owner access",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const root="tropicana-park/editorial-jobs/"+job.job_id+"/",k=root+"technical/qa.json";
 const q=await (await h.r2.get(k)).json();
 q.auto_geometry_analysis={status:"OBSERVATION_ONLY",scene:{intent:"ANGLE"},verticals:{status:"HOLD",median_tilt_deg:2.3602}};
 q.geometry="AUTO_VERTICAL_PERSPECTIVE_CORRECTION";
 q.qa_checks.GEOMETRY_UNCHANGED="NOT_APPLICABLE";q.qa_checks.GEOMETRY_TRANSFORM_EVIDENCED="PASS";q.qa_checks.AUTO_VERTICAL_PERSPECTIVE_CORRECTED="PASS";
 q.auto_vertical_perspective_correction={...q.auto_vertical_perspective_correction,status:"APPLIED",geometry_transform:"AUTO_VERTICAL_PERSPECTIVE_CORRECTION",
   homography:[[.8,.1,10],[0,.8,20],[0,0,1]],crop_area_fraction:0,invalid_border_fraction:.2,max_corner_drift_fraction:.11,vertical_residual_after_deg:.05,changed_mean_absolute_fraction:.09,
   operations:[{op:"AUTO_VERTICAL_PERSPECTIVE"}],canvas_policy_version:3,canvas_review:{status:"BACKGROUND_FILLED",source_extent_preserved:true,source_crop_fraction:0,valid_mask_sha256:"d".repeat(64),blank_pixels_excluded_from_geometry_QA:true,generative_fill:false,background_fraction:.2,background_rgb16:[32768,32768,32768],projected_source_corners_norm:[[.01,.01],[.99,.1],[.85,.99],[.05,.9]]}};
 await h.r2.put(k,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});
 const launches=[];h.env.TROPICANA_TECH_WORKFLOW={async create(x){launches.push(x)}};h.env.OPENROUTER_API_KEY="test-key-never-used";
 const url="/api/editorial/job/canvas-fill?job="+job.job_id;
 const body={paid_confirmed:true,master_sha256:sha};
 assert.equal((await h.call(url,"POST",body,false)).status,404);
 assert.equal((await h.call(url,"POST",body)).status,409);
 const approve=await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS});
 assert.equal(approve.status,200);
 const st=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(st.can_canvas_fill,true);
 assert.equal(st.can_handoff,false);
 assert.equal((await h.call("/api/editorial/job/handoff?job="+job.job_id,"POST")).status,409);
 assert.equal((await h.call(url,"POST",{...body,paid_confirmed:false})).status,422);
 const started=await h.call(url,"POST",body);assert.equal(started.status,202);
 const run=(await started.json()).run_id;
 assert.equal(launches.length,1);assert.equal(launches[0].params.canvas_fill_run_id,run);
 assert.equal((await h.call(url,"POST",body)).status,409);
 assert.equal(launches.length,1);
 const current=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(current.canvas_fill.status,"QUEUED");assert.equal(current.canvas_fill.can_preview,false);
 assert.equal((await h.call("/api/editorial/job/canvas-preview?job="+job.job_id)).status,409);
 assert.equal((await h.call("/api/editorial/job/canvas-download?job="+job.job_id)).status,409);
 assert.equal((await (await h.r2.get(k)).json()).master_sha256,sha);
 const runRoot=root+"canvas-fill/"+run+"/";
 const oldRequest=await (await h.r2.get(runRoot+"request.json")).json();
 await h.r2.put(runRoot+"request.json",JSON.stringify({...oldRequest,seam_policy:"SURFACE_LAYER_COMPOSITE_V3"}));
 await h.r2.put(runRoot+"state.json",JSON.stringify({status:"HOLD",error:"CANVAS_PROCESSOR_STATE_LOST"}));
 assert.equal((await h.call(url,"POST",{master_sha256:sha,reuse_donor:true})).status,409);
 const bytes=new Uint8Array(2048);bytes.set([255,216,255]);
 const digest=await crypto.subtle.digest("SHA-256",bytes);
 const donorSHA=[...new Uint8Array(digest)].map(v=>v.toString(16).padStart(2,"0")).join("");
 await h.r2.put(runRoot+"donor.input",bytes,{sha256:digest,httpMetadata:{contentType:"image/jpeg"},customMetadata:{sha256:donorSHA,object_mask_sha256:"e".repeat(64)}});
 await h.r2.put(runRoot+"object-mask-receipt.json",JSON.stringify({policy:"OBJECT_AWARE_CANVAS_FILL_V1",seam_policy:"SURFACE_LAYER_COMPOSITE_V3",seed_collar:true,layer_sha256:"f".repeat(64),layer_count:1,mask_sha256:"e".repeat(64),edit_fraction:.25}));
 await h.r2.put(runRoot+"object-manifest.json",JSON.stringify({policy:"OBJECT_AWARE_CANVAS_FILL_V1"}));
 delete h.env.OPENROUTER_API_KEY;
 const held=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(held.canvas_fill.can_reuse_donor,true);
 const recovered=await h.call(url,"POST",{master_sha256:sha,reuse_donor:true,paid_confirmed:false});
 assert.equal(recovered.status,202);
 const next=(await recovered.json()).run_id;
 const request=await (await h.r2.get(root+"canvas-fill/"+next+"/request.json")).json();
 assert.equal(request.reuse_from_run,run);
 assert.equal(request.seam_policy,"INDEPENDENT_SURFACE_MATTES_V4");
 assert.equal(request.paid_confirmed,false);
 assert.equal(launches.length,2);
 assert.equal((await h.call(url,"POST",{master_sha256:sha,reuse_donor:true})).status,409);
 const handoff="/api/editorial/job/handoff?job="+job.job_id;
 assert.equal((await h.call(handoff,"POST")).status,409);
 const out=root+"canvas-fill/"+next+"/";
 async function putAsset(name,b,mime){
   const d=await crypto.subtle.digest("SHA-256",b),s=[...new Uint8Array(d)].map(v=>v.toString(16).padStart(2,"0")).join("");
   await h.r2.put(out+name,b,{sha256:d,httpMetadata:{contentType:mime},customMetadata:{sha256:s}});return s;
 }
 const filled=new Uint8Array(1200000);filled.set([73,73,43,0,9]);
 const preview=new Uint8Array(2048);preview.set([255,216,255,9]);
 const outputSHA=await putAsset("filled16.tif",filled,"image/tiff"),previewSHA=await putAsset("preview.jpg",preview,"image/jpeg");
 const proof={policy:"MASKED_CANVAS_FILL_V1",status:"AWAITING_HUMAN_QA",master_sha256:sha,original_source_sha256:job.source_sha256,
  width:q.width,height:q.height,bit_depth:16,protected_pixels_unchanged:true,protected_sha256:"b".repeat(64),geometry_transform:"IDENTITY",generation_scope:"OBJECT_AWARE_CANVAS",object_policy:"OBJECT_AWARE_CANVAS_FILL_V1",seam_policy:"INDEPENDENT_SURFACE_MATTES_V4",layer_sha256:"f".repeat(64),layer_count:1,seam_overlap_qa:{seed_collar:true,tone_field:"SURFACE_LAYER_MATCH",surface_checks:[],matte_policy:"INDEPENDENT_TONE_DETAIL_MATTES",surface_mattes:[{id:1,label:"sky"}],old_contour_checks:[]},object_mask_sha256:"e".repeat(64),base_coverage:true,base_fraction:.2,edited_fraction:.25,HDR_applied:false,generated_fraction:.25,donor_sha256:donorSHA,output_sha256:outputSHA,output_bytes:filled.length,preview_sha256:previewSHA,preview_bytes:preview.length,alignment:{alignment_p90_fraction:0},generated_signal_native_dimensions:[640,480]};
 await h.r2.put(out+"object-mask-receipt.json",JSON.stringify({policy:"OBJECT_AWARE_CANVAS_FILL_V1",seam_policy:"INDEPENDENT_SURFACE_MATTES_V4",seed_collar:true,layer_sha256:"f".repeat(64),layer_count:1,mask_sha256:"e".repeat(64),edit_fraction:.25}));
 await h.r2.put(out+"proof.json",JSON.stringify(proof));
 await h.r2.put(out+"state.json",JSON.stringify({status:"AWAITING_HUMAN_QA"}));
 assert.equal((await h.call(handoff,"POST")).status,409);
 const decide="/api/editorial/job/canvas-decision?job="+job.job_id;
 assert.equal((await h.call(decide,"POST",{decision:"APPROVED",run_id:next,output_sha256:outputSHA,seam_reviewed:false})).status,409);
 assert.equal((await h.call(decide,"POST",{decision:"APPROVED",run_id:next,output_sha256:outputSHA,seam_reviewed:true})).status,200);
 const save=await h.call("/api/editorial/job/canvas-download?job="+job.job_id);
 assert.equal(save.status,200);assert.deepEqual(new Uint8Array(await save.arrayBuffer()),filled);
 const received=await h.call(handoff,"POST");assert.equal(received.status,200);
 const record=await (await h.r2.get(out+"handoff.json")).json();
 assert.equal(record.master_sha256,outputSHA);assert.equal(record.parent_master_sha256,sha);
 assert.deepEqual((await h.mg4k.get(record.mg4k_master_key)).body,filled);
 const r=await h.call("/api/editorial/job/import-preview?job="+job.job_id);
 assert.equal(r.status,200);assert.equal(r.headers.get("x-editorial-master-sha256"),outputSHA);
 assert.deepEqual(new Uint8Array(await r.arrayBuffer()),preview);
 const verified=await verifyEditorialArtisticInput(h.env,job.job_id,job.job_token,preview);
 assert.equal(verified.approved_master_sha256,outputSHA);
 await assert.rejects(verifyEditorialArtisticInput(h.env,job.job_id,job.job_token,(await h.r2.get(root+"technical/fullres-preview.jpg")).body),/bytes_do_not_match/);
 assert.equal((await (await h.r2.get(k)).json()).master_sha256,sha);
});


test("DSC03800 regression: post-pitch angled scene must not invoke AUTO_FRONT on first return",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const prefix="tropicana-park/editorial-jobs/",k=prefix+job.job_id+"/technical/qa.json";
 const q=await (await h.r2.get(k)).json();
 q.auto_geometry_analysis={status:"OBSERVATION_ONLY",scene:{intent:"UNKNOWN",confidence:.69}};
 q.geometry="AUTO_VERTICAL_PERSPECTIVE_CORRECTION";
 q.qa_checks.GEOMETRY_UNCHANGED="NOT_APPLICABLE";q.qa_checks.GEOMETRY_TRANSFORM_EVIDENCED="PASS";
 q.qa_checks.AUTO_VERTICAL_PERSPECTIVE_CORRECTED="PASS";
 q.auto_vertical_perspective_correction={...q.auto_vertical_perspective_correction,status:"APPLIED",geometry_transform:"AUTO_VERTICAL_PERSPECTIVE_CORRECTION",
   crop_area_fraction:.1,invalid_border_fraction:0,max_corner_drift_fraction:.11,vertical_residual_after_deg:.05,changed_mean_absolute_fraction:.09,
   operations:[{op:"AUTO_VERTICAL_PERSPECTIVE"}],frontality_review:{intent:"ANGLE",status:"NOT_APPLICABLE"}};
 await h.r2.put(k,JSON.stringify(q));
 const st=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(st.automatic_geometry_analysis.intent,"ANGLE");
 assert.equal(st.frontal_rework_available,false);
 assert.equal(st.can_auto_geometry_reprocess,true);
 assert.equal((await h.call("/api/editorial/job/rework/geometry?job="+job.job_id,"POST",{anchor_mode:"AUTO_FRONT",frontality_requested:true})).status,409);
 const input={decision:"REWORK_REQUESTED",master_sha256:sha,categories:["geometry"],note:"Исправить геометрию, сохраняя угловой ракурс"};
 assert.equal((await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",input)).status,200);
 const launches=[];h.env.TROPICANA_TECH_WORKFLOW={async create(x){launches.push(x)}};
 const response=await h.call("/api/editorial/job/rework/retry?job="+job.job_id,"POST",input);
 assert.equal(response.status,201);
 const child=await (await h.r2.get(prefix+(await response.json()).job_id+"/job.json")).json();
 assert.equal(child.correction_plan,null);
 assert.equal(child.source_key,job.source_key);
 assert.equal(child.geometry_retry_reference_sha256,sha);
 assert.equal(launches.length,1);
 await tech(h,child);
 const result=await (await h.call("/api/editorial/job/status?job="+child.job_id)).json();
 assert.equal(result.geometry_retry_unchanged,true);
});


test("residual radial curvature detected after projective correction blocks technical approval",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const k="tropicana-park/editorial-jobs/"+job.job_id+"/technical/qa.json",q=await (await h.r2.get(k)).json();
 q.final_plumb_line_review={policy:"PLUMB_LINE_GUARD_V1",status:"RESIDUAL_CURVATURE_DETECTED",line_count:12,median_deviation_fraction:.0014};
 await h.r2.put(k,JSON.stringify(q));
 const st=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(st.geometry_hold,true);
 assert.equal(st.can_approve,false);
 assert.equal(st.geometry_hold_reason,"RESIDUAL_CURVATURE");
 assert.equal(st.source_verification.plumb_line_review.status,"RESIDUAL_CURVATURE_DETECTED");
 const res=await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS});
 assert.equal(res.status,409);
});

import {canvasDonorMime} from "../src/editorial_canvas_fill.js";
test("canvas donor MIME sniffing accepts actual PNG JPEG WebP signatures only",()=>{
 assert.equal(canvasDonorMime(Uint8Array.from([137,80,78,71,13,10,26,10])),"image/png");
 assert.equal(canvasDonorMime(Uint8Array.from([255,216,255])),"image/jpeg");
 assert.equal(canvasDonorMime(Uint8Array.from([82,73,70,70,0,0,0,0,87,69,66,80])),"image/webp");
 assert.equal(canvasDonorMime(Uint8Array.from([137,80,78,71])),null);
 assert.equal(canvasDonorMime(new TextEncoder().encode("{invalid payload}")),null);
});


test("scene intelligence is source bound, cached, strictly validated and never a warp authority",async()=>{
 const {analyzeScene,validateScene,scenePending,sceneForStatus}=await import("../src/editorial_scene_intelligence.js");
 const bucket=mockR2(),bytes=new Uint8Array(22000);bytes.set([255,216,255]);
 const sha=[...new Uint8Array(await crypto.subtle.digest("SHA-256",bytes))].map(x=>x.toString(16).padStart(2,"0")).join("");
 const job={job_id:"11111111-1111-4111-8111-111111111111",source_key:"source",source_bytes:bytes.length,source_sha256:sha,mime:"image/jpeg"};
 await bucket.put("source",bytes);
 const env={TROPICANA_EDITORIAL_R2:bucket,OPENROUTER_API_KEY:"mock-only"};
 let requests=0;
 const model={type:"PSEUDO_FRONTAL",confidence:.92,intent:"RECTIFY_MAIN_PLANE",roi:[.1,.2,.9,.8],subject:"Фасад",reason:"Главная плоскость",homography:[1,2,3]};
 const mock=async(url,options)=>{
  requests++;
  assert.equal(url,"https://openrouter.ai/api/v1/chat/completions");
  const body=JSON.parse(options.body);assert.ok(body.messages[0].content[1].image_url.url.startsWith("data:image/jpeg;base64,"));
  return Response.json({choices:[{message:{content:JSON.stringify(model)}}],usage:{cost:.002}});
 };
 const r=await analyzeScene(env,job,mock);assert.equal(r.status,"READY");assert.equal(r.scene.intent,"RECTIFY_MAIN_PLANE");assert.equal(r.scene.homography,undefined);
 assert.equal(r.source_sha256,sha);assert.equal(r.usage.cost_usd,.002);
 assert.equal((await analyzeScene(env,job,mock)).status,"READY");assert.equal(requests,1);
 assert.equal((await analyzeScene(env,{...job,source_sha256:"b".repeat(64)},mock)).status,"HOLD");assert.equal(requests,1);
 assert.equal(validateScene({...model,confidence:.6}).intent,"UNCERTAIN");
 assert.equal(validateScene({...model,type:"PORTRAIT"}).intent,"UNCERTAIN");
 assert.equal(validateScene({...model,roi:[.8,.1,.2,.9]}).roi,null);
 assert.throws(()=>validateScene({...model,type:"WRONG"}),/invalid_schema/);
 assert.equal(scenePending({status:"PENDING",started_at:Date.now()}),true);
 assert.equal(sceneForStatus({status:"PENDING",started_at:0}).status,"HOLD");
 const h=harness(),j=await intake(h),url="/api/editorial/job/scene-analysis?job="+j.job_id;
 assert.equal((await h.call(url,"POST",{},true)).status,422);
 assert.equal((await h.call(url,"POST",{paid_confirmed:true},false)).status,404);
});

test("semantic main-plane hypothesis cannot be approved without measured frontal QA",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const k="tropicana-park/editorial-jobs/"+job.job_id+"/technical/qa.json",q=await (await h.r2.get(k)).json();
 q.auto_geometry_analysis={scene:{intent:"UNKNOWN"},semantic_advice:{mode:"MAIN_PLANE",type:"PSEUDO_FRONTAL",roi:[.1,.1,.9,.9]}};
 await h.r2.put(k,JSON.stringify(q));
 const st=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(st.geometry_hold,true);
 assert.equal(st.can_approve,false);
 assert.equal(st.geometry_hold_reason,"FRONTAL_AXES_UNCONFIRMED");
 assert.equal((await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS})).status,409);
});

test("rejected technical preview is private, source-bound and never an approved master",async()=>{
 const h=harness(),job=await intake(h),root="tropicana-park/editorial-jobs/"+job.job_id+"/";
 const bytes=Uint8Array.from([255,216,255,217]),digest=await crypto.subtle.digest("SHA-256",bytes);
 const sha=[...new Uint8Array(digest)].map(v=>v.toString(16).padStart(2,"0")).join("");
 const key=root+"diagnostics/rejected-preview.jpg";
 const metadata={sha256:sha,source_sha256:job.source_sha256,job_id:job.job_id,kind:"UNVERIFIED_TECH_PREVIEW"};
 await h.r2.put(root+"processing-state.json",JSON.stringify({status:"FAILED",error:"technical_QA_proof_HOLD:PERSPECTIVE_PROOF"}));
 await h.r2.put(key,bytes,{sha256:digest,httpMetadata:{contentType:"image/jpeg"},customMetadata:metadata});
 const endpoint="/api/editorial/job/",suffix="?job="+job.job_id;
 const status=await (await h.call(endpoint+"status"+suffix)).json();
 assert.equal(status.rejected_preview_available,true);
 assert.equal(status.technical_master_ready,false);
 assert.equal(status.can_approve,false);assert.equal(status.can_download,false);assert.equal(status.can_handoff,false);
 const view=await h.call(endpoint+"rejected-preview"+suffix);
 assert.equal(view.status,200);assert.equal(view.headers.get("content-type"),"image/jpeg");
 assert.deepEqual(new Uint8Array(await view.arrayBuffer()),bytes);
 assert.equal((await h.call(endpoint+"rejected-preview"+suffix,"GET",undefined,false)).status,404);
 assert.equal((await h.call(endpoint+"preview"+suffix)).status,409);
 await h.r2.put(key,bytes,{sha256:digest,httpMetadata:{contentType:"image/jpeg"},customMetadata:{...metadata,source_sha256:"b".repeat(64)}});
 assert.equal((await h.call(endpoint+"rejected-preview"+suffix)).status,409);
 assert.equal((await (await h.call(endpoint+"status"+suffix)).json()).rejected_preview_available,false);
});

test("bounded scene photometry requires auditable exposure, gains, and no HDR fusion",async()=>{
 const h=harness(),job=await intake(h);await tech(h,job);
 const key="tropicana-park/editorial-jobs/"+job.job_id+"/technical/qa.json";
 const q=await (await h.r2.get(key)).json();
 const gain=[.97,1,1.03],ev=.25;
 q.auto_photometric_correction={...q.auto_photometric_correction,policy_version:3,policy:"BOUNDED_SCENE_PHOTOMETRY_V3",status:"APPLIED",exposure_status:"APPLIED",color_status:"APPLIED",exposure_ev:ev,gain_rgb:gain,changed_mean_absolute_fraction:.012,clipped_pixel_fraction:0,operations:[{op:"GLOBAL_LINEAR_EXPOSURE",ev},{op:"GLOBAL_BOUNDED_RGB_GAIN",gain_rgb:gain}],decision:"BOUNDED_CORRECTION_PENDING_VISUAL_QA",evidence:{assessment:"BOUNDED_HEURISTIC_NOT_CALIBRATED",scene_type:"FRONTAL",exposure_reference_verified:false,neutral_reference_verified:false,exposure_analysis:{fusion:false,recovers_missing_detail:false},new_clipped_fraction:0,applied_exposure_ev:ev,applied_gain_rgb:gain,neutral_vote_tiles:8}};
 async function state(){await h.r2.put(key,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});return (await h.call("/api/editorial/job/status?job="+job.job_id)).json()}
 const valid=await state();assert.equal(valid.technical_master_ready,true);assert.equal(valid.source_verification.photometric_policy,"BOUNDED_SCENE_PHOTOMETRY_V3");
 q.auto_photometric_correction.exposure_ev=.8;assert.equal((await state()).technical_master_ready,false);
 q.auto_photometric_correction.exposure_ev=ev;q.auto_photometric_correction.evidence.exposure_analysis.fusion=true;
 assert.equal((await state()).technical_master_ready,false);
});

test("persistence and API share strict full-extent proof for padded geometry revisions",async()=>{
 const {fullExtentProof}=await import("../src/editorial_full_extent_proof.js");
 const p={canvas_policy_version:3,crop_area_fraction:0,invalid_border_fraction:.14,
  homography:[[.9,0,10],[0,.9,10],[0,0,1]],
  canvas_review:{status:"BACKGROUND_FILLED",source_extent_preserved:true,source_crop_fraction:0,
   blank_pixels_excluded_from_geometry_QA:true,generative_fill:false,background_fraction:.14,
   background_rgb16:[32768,32768,32768],valid_mask_sha256:"d".repeat(64),
   projected_source_corners_norm:[[.05,.05],[.95,.05],[.95,.95],[.05,.95]]}};
 assert.equal(fullExtentProof(p),true);
 for(const bad of [{crop_area_fraction:.01},{invalid_border_fraction:.46},
 {canvas_review:{...p.canvas_review,valid_mask_sha256:"invalid"}},
 {canvas_review:{...p.canvas_review,source_extent_preserved:false}},
 {canvas_review:{...p.canvas_review,generative_fill:true}},
 {canvas_review:{...p.canvas_review,background_fraction:.12}}]){
  assert.equal(fullExtentProof({...p,...bad}),false);
 }
 const {readFileSync}=await import("node:fs");
 const worker=readFileSync("src/editorial_tech_workflow.js","utf8");
 assert.ok(worker.includes("q.invalid_border_fraction<=.001||fullExtentProof(q)"));
 assert.ok(worker.includes("(ag?.invalid_border_fraction!==0&&!fullExtentProof(ag))"));
});

test("rejected technical diagnostic survives QA refusal without creating an approved master",async()=>{
 const {archiveTechnicalCandidate,readTechnicalCandidate}=await import("../src/editorial_diagnostic_protocol.js");
 const h=harness(),job=await intake(h),id=job.job_id,root="tropicana-park/editorial-jobs/"+id+"/";
 const q={job_id:id,source_sha256:job.source_sha256,technical_status:"TECHNICAL_QA_PASS",
  auto_geometry_analysis:{scene:{intent:"FRONT_CANDIDATE"},confidence:.95},correction:{invalid_border_fraction:.14},
  auto_photometric_correction:{exposure_ev:.25,gain_rgb:[1,1,1]},api_key:"never-store",nested:{authorization:"secret",value:7}};
 assert.equal(await archiveTechnicalCandidate(h.env,id,job,q),true);
 await h.r2.put(root+"processing-state.json",JSON.stringify({status:"FAILED",stage:"technical_failed",last_processing_stage:"master_verification",last_processing_progress:94,error:"technical_QA_proof_HOLD:REVISION_PROOF:FULL_EXTENT_OR_BORDER,SOURCE_QUAD"}));
 const endpoint="/api/editorial/job/diagnostics?job="+id;
 const response=await h.call(endpoint);assert.equal(response.status,200);
 const d=await response.json();assert.equal(d.overall,"HOLD");assert.equal(d.candidate_available,true);
 assert.equal(d.candidate.trust,"UNVERIFIED_PROCESSOR_MEASUREMENTS");
 assert.equal(d.candidate.measurements.correction.invalid_border_fraction,.14);
 assert.equal(d.candidate.measurements.api_key,undefined);assert.equal(d.candidate.measurements.nested.authorization,undefined);
 assert.deepEqual(d.failed_criteria,["FULL_EXTENT_OR_BORDER","SOURCE_QUAD"]);
 assert.equal(d.processing.last_processing_stage,"master_verification");
 assert.equal((await h.call(endpoint,"GET",undefined,false)).status,404);
 const status=await (await h.call("/api/editorial/job/status?job="+id)).json();
 assert.equal(status.technical_master_ready,false);assert.equal(status.can_approve,false);assert.equal(status.can_download,false);
 assert.equal(await archiveTechnicalCandidate(h.env,id,job,{...q,source_sha256:"b".repeat(64)}),false);
 await archiveTechnicalCandidate(h.env,id,job,{...q,correction:{invalid_border_fraction:0}});
 assert.equal((await readTechnicalCandidate(h.env,id,job)).measurements.correction.invalid_border_fraction,.14);
 await h.r2.put(root+"diagnostics/technical-candidate.json","{}");
 assert.equal(await readTechnicalCandidate(h.env,id,job),null);
 assert.equal((await (await h.call(endpoint)).json()).candidate_available,false);
});

test("draft remains downloadable on geometry HOLD without final approval or handoff",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const root="tropicana-park/editorial-jobs/"+job.job_id+"/";
 const proof=await (await h.r2.get(root+"technical/qa.json")).json();
 proof.auto_geometry_analysis={semantic_advice:{mode:"MAIN_PLANE"}};
 await h.r2.put(root+"technical/qa.json",JSON.stringify(proof));
 const ep=(x,id=job.job_id)=>"/api/editorial/job/"+x+"?job="+id;
 const st=await (await h.call(ep("status"))).json();
 assert.equal(st.geometry_hold,true);
 assert.equal(st.can_approve,false);
 assert.equal(st.draft_result.sha256,sha);
 const draft=await h.call(ep("draft-download"));
 assert.equal(draft.status,200);
 assert.match(draft.headers.get("content-disposition"),/DRAFT_UNAPPROVED/);
 assert.equal((await h.call(ep("draft-download"),"GET",null,false)).status,404);
 assert.equal((await h.call(ep("download"))).status,409);
 assert.equal((await h.call(ep("handoff"),"POST",{})).status,409);
 assert.equal((await h.call(ep("geometry-feedback"),"POST",{label:"UPPER_RIGHT_DOWN",master_sha256:"f".repeat(64)})).status,409);
 assert.equal((await h.call(ep("geometry-feedback"),"POST",{label:"UPPER_RIGHT_DOWN",master_sha256:sha})).status,200);
 assert.equal((await (await h.call(ep("status"))).json()).geometry_feedback,"UPPER_RIGHT_DOWN");
 h.env.TROPICANA_TECH_WORKFLOW={create:async()=>({})};
 const next=await h.call(ep("rework/geometry"),"POST",{anchor_mode:"AUTO_FRONT",frontality_requested:true,
   dominant_facade_confirmed:true,commit_parent_return:true,master_sha256:sha,note:"The top horizontal line falls to the right."});
 assert.equal(next.status,201);
 const childId=(await next.json()).job_id, childRoot="tropicana-park/editorial-jobs/"+childId+"/";
 const child=await (await h.r2.get(childRoot+"job.json")).json();
 assert.equal(child.correction_plan.frontal_review_focus,"UPPER_AND_LOWER_HORIZONTALS");
 await h.r2.put(childRoot+"processing-state.json",JSON.stringify({status:"HOLD"}));
 assert.equal((await (await h.call(ep("status",childId))).json()).draft_result.previous,true);
 assert.equal((await h.call(ep("draft-download",childId))).status,200);
 // Corrupted parent is not exposed as a child's fallback.
 await h.r2.put(root+"technical/master16.tif",new Uint8Array(1100000),{httpMetadata:{contentType:"image/tiff"}});
 assert.equal((await h.call(ep("draft-download",childId))).status,409);
});

test("frontality warning unlocks masked fill only, without approving geometry or authorizing payment",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const root="tropicana-park/editorial-jobs/"+job.job_id+"/",k=root+"technical/qa.json";
 const q=await (await h.r2.get(k)).json();
 q.auto_geometry_analysis={status:"OBSERVATION_ONLY",scene:{intent:"ANGLE"},verticals:{status:"HOLD",median_tilt_deg:2.3602}};
 q.geometry="AUTO_VERTICAL_PERSPECTIVE_CORRECTION";
 q.qa_checks.GEOMETRY_UNCHANGED="NOT_APPLICABLE";q.qa_checks.GEOMETRY_TRANSFORM_EVIDENCED="PASS";q.qa_checks.AUTO_VERTICAL_PERSPECTIVE_CORRECTED="PASS";
 q.auto_vertical_perspective_correction={...q.auto_vertical_perspective_correction,status:"APPLIED",geometry_transform:"AUTO_VERTICAL_PERSPECTIVE_CORRECTION",
   homography:[[.8,.1,10],[0,.8,20],[0,0,1]],crop_area_fraction:0,invalid_border_fraction:.2,max_corner_drift_fraction:.11,vertical_residual_after_deg:.05,changed_mean_absolute_fraction:.09,
   operations:[{op:"AUTO_VERTICAL_PERSPECTIVE"}],canvas_policy_version:3,canvas_review:{status:"BACKGROUND_FILLED",source_extent_preserved:true,source_crop_fraction:0,valid_mask_sha256:"d".repeat(64),blank_pixels_excluded_from_geometry_QA:true,generative_fill:false,background_fraction:.2,background_rgb16:[32768,32768,32768],projected_source_corners_norm:[[.01,.01],[.99,.1],[.85,.99],[.05,.9]]}};

 q.auto_geometry_analysis.semantic_advice={mode:"MAIN_PLANE"};
 await h.r2.put(k,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});
 const ep=x=>"/api/editorial/job/"+x+"?job="+job.job_id;
 let st=await (await h.call(ep("status"))).json();
 assert.equal(st.can_accept_canvas_warning,true);
 assert.equal(st.can_canvas_fill,false);
 assert.equal((await h.call(ep("canvas-geometry-consent"),"POST",{master_sha256:sha,continue_with_warning:true},false)).status,404);
 assert.equal((await h.call(ep("canvas-geometry-consent"),"POST",{master_sha256:"f".repeat(64),continue_with_warning:true})).status,409);
 assert.equal((await h.call(ep("canvas-geometry-consent"),"POST",{master_sha256:sha,continue_with_warning:true})).status,200);
 st=await (await h.call(ep("status"))).json();
 assert.equal(st.geometry_hold,true);
 assert.equal(st.canvas_geometry_warning,true);
 assert.equal(st.can_canvas_fill,true);
 assert.equal(st.can_approve,false);
 assert.equal(st.can_handoff,false);
 assert.equal((await h.call(ep("canvas-fill"),"POST",{master_sha256:sha,paid_confirmed:false})).status,422);
 h.env.TROPICANA_TECH_WORKFLOW={create:async()=>({})};h.env.OPENROUTER_API_KEY="test";
 const filled=await h.call(ep("canvas-fill"),"POST",{master_sha256:sha,paid_confirmed:true});
 assert.equal(filled.status,202);
 const run=(await filled.json()).run_id;
 const request=await (await h.r2.get(root+"canvas-fill/"+run+"/request.json")).json();
 assert.equal(request.geometry_warning,"FRONTAL_AXES_UNCONFIRMED");
 assert.equal((await h.call(ep("handoff"),"POST",{})).status,409);
 });


test("low-confidence night RAW with strong residual tilt is a downloadable draft, not a finished correction",async()=>{
 const h=harness(),job=await intake(h);await tech(h,job);
 const key="tropicana-park/editorial-jobs/"+job.job_id+"/technical/qa.json";
 const q=await (await h.r2.get(key)).json();
 q.auto_geometry_analysis={status:"OBSERVATION_ONLY",scene:{intent:"UNKNOWN",confidence:.69},
   vertical_track_count:10,vertical_inlier_count:32,verticals:{status:"HOLD",median_tilt_deg:4.7187,
     weighted_mad_deg:1.2076,spatial_x_span:.6029,spatial_y_span:.8273}};
 q.auto_vertical_perspective_correction={...q.auto_vertical_perspective_correction,status:"HOLD",reason:"VERTICAL_VP_UNSTABLE"};
 q.auto_geometry_correction={...q.auto_geometry_correction,status:"HOLD",reason:"INDEPENDENT_VERTICAL_SUPPORT_INSUFFICIENT"};
 q.auto_photometric_correction={schema:1,engine:"AUTO_NEUTRAL_PHOTOMETRY_V1",policy_version:2,policy:"EVIDENCE_ONLY_V2",
   status:"HOLD",exposure_status:"HOLD",exposure_reason:"HISTOGRAM_DOES_NOT_ESTABLISH_EXPOSURE_ERROR",
   color_status:"HOLD",color_reason:"LOW_CHROMA_DOES_NOT_ESTABLISH_NEUTRAL_REFERENCE",exposure_ev:0,gain_rgb:[1,1,1],changed_mean_absolute_fraction:0,operations:[],
   HDR_applied:false,local_tone_mapping:false,generative_processing:false,decision:"PRESERVE_SOURCE_TONE_AND_COLOR",
   evidence:{assessment:"OBSERVATION_ONLY",exposure_reference_verified:false,neutral_reference_verified:false}};
 q.adaptive_geometry_review={policy:"ADAPTIVE_GEOMETRY_V1",status:"UNCONFIRMED",attempt_count:3,max_attempts:3,selected_attempt:1,
   attempts:[{profile:"STANDARD"},{profile:"SHADOW_DETAIL"},{profile:"LONG_STRUCTURAL_LINES"}]};
 q.qa_checks={...q.qa_checks,AUTO_GEOMETRY_CORRECTED:"HOLD",AUTO_VERTICAL_PERSPECTIVE_CORRECTED:"HOLD",
   AUTO_EXPOSURE_CORRECTED:"HOLD",AUTO_COLOR_CORRECTED:"HOLD"};
 await h.r2.put(key,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});
 const s=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(s.status,"GEOMETRY_HOLD");
 assert.equal(s.progress,100);
 assert.equal(s.can_approve,false);
 assert.equal(s.frontal_rework_available,false);
 assert.equal(s.can_auto_geometry_reprocess,true);
 assert.equal(s.draft_result?.geometry_approved,false);
 assert.equal(s.processing_summary.quality,"GEOMETRY_REVIEW_REQUIRED");
 assert.equal(s.processing_summary.geometry_confirmed,false);
 const rows=Object.fromEntries(s.processing_summary.rows.map(r=>[r.id,r]));
 assert.equal(rows.verticals.status,"UNCONFIRMED");
 assert.match(rows.verticals.detail,/4\.72/);
 assert.equal(rows.perspective.status,"UNCONFIRMED");
 assert.equal(rows.exposure.status,"PRESERVED");
 assert.equal(rows.retry.status,"MEASURED");
 assert.equal(s.processing_summary.attempts.length,3);
 assert.equal(rows.master.status,"APPLIED");
});


test("source-indexed geometry experience keeps real rejected preview, checksum, owner and immutable feedback",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const root="tropicana-park/editorial-jobs/"+job.job_id+"/";
 const proof=await (await h.r2.get(root+"technical/qa.json")).json();
 const image=Uint8Array.from([255,216,255,217]);
 const digest=[...new Uint8Array(await crypto.subtle.digest("SHA-256",image))].map(x=>x.toString(16).padStart(2,"0")).join("");
 const artifact={sha256:digest,bytes:image.length,width:640,height:480,native_width:640,native_height:480,source_sha256:job.source_sha256,kind:"ACTUAL_SOLVER_OUTPUT_PREVIEW"};
 const qa={...proof,geometry_experience:{policy:"GEOMETRY_EXPERIENCE_V1",source_sha256:job.source_sha256,coordinate_basis:"POST_OPTICS_PRE_WARP",native_dimensions:[640,480],optics_proof_sha256:"d".repeat(64),reference:{...artifact,kind:"POST_OPTICS_REFERENCE_PREVIEW"}},
  adaptive_geometry_review:{policy:"ADAPTIVE_GEOMETRY_V2",status:"UNCONFIRMED",selected_attempt:1,attempts:[
   {attempt_number:1,profile:"STANDARD",rendered_candidate:false,selected_for_output:true},
   {attempt_number:2,profile:"SHADOW_DETAIL",rendered_candidate:true,selection:"PRIMARY_TRACK_QA_UNCONFIRMED",artifact}]}};
 const preview=async()=>new Response(image,{headers:{"content-type":"image/jpeg","content-length":String(image.length)}});
 assert.equal(await persistGeometryExperience(h.env,job.job_id,job,qa,preview),true);
 assert.equal(await persistGeometryExperience(h.env,job.job_id,job,qa,()=>{throw Error("must not overwrite")}),true);
 const uri="/api/editorial/job/geometry-experience?job="+job.job_id;
 assert.equal((await h.call(uri,"GET",undefined,false)).status,404);
 const history=await(await h.call(uri)).json();
 assert.equal(history.current.reference.available,true);
 assert.equal(history.current.attempts[0].artifact_available,false);
 assert.equal(history.current.attempts[1].artifact_available,true);
 assert.equal(history.current.trust,"UNVERIFIED_PROCESSOR_MEASUREMENTS");
 const view="/api/editorial/job/geometry-experience-preview?job="+job.job_id+"&attempt=2";
 assert.equal((await h.call(view,"GET",undefined,false)).status,404);
 assert.deepEqual(new Uint8Array(await(await h.call(view)).arrayBuffer()),image);
 assert.equal((await h.call(view.replace("attempt=2","attempt=1"))).status,404);
 const feedback="/api/editorial/job/geometry-experience-feedback?job="+job.job_id;
 const assessment={attempt_number:2,preview_sha256:digest,assessment:"REFERENCE_GOOD",note:"Вертикали выглядят лучше"};
 assert.equal((await h.call(feedback,"POST",assessment,false)).status,404);
 assert.equal((await h.call(feedback,"POST",{...assessment,preview_sha256:"f".repeat(64)})).status,422);
 assert.equal((await h.call(feedback,"POST",assessment)).status,201);
 assert.equal((await h.call(feedback,"POST",{...assessment,assessment:"UNCERTAIN",note:"Проверить перила"})).status,201);
 assert.equal((await(await h.call(uri)).json()).feedback.length,2);
 assert.equal(await h.r2.get(root+"technical/decision.json"),null);
 assert.equal(await geometryHistoryHint(h.env,await intake(h)),null);
 const other=await createEditorialIntakeJob(h.env,{id:"another-owner"},{filename:"same.jpg",mime:"image/jpeg",source_key:job.source_key,source_sha256:job.source_sha256,bytes:job.source_bytes});
 assert.equal(await geometryExperienceStatus(h.env,other),null);
 const saved=h.r2.map.get(root+"diagnostics/geometry-attempt-2.jpg");
 saved.checksums={sha256:new Uint8Array(32).buffer};
 assert.equal((await h.call(view)).status,404);
 assert.equal((await h.call(feedback,"POST",assessment)).status,422);
});

test("only owner-approved same-source verified technical experience prioritizes a detector",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const root="tropicana-park/editorial-jobs/"+job.job_id+"/";
 const proof=await(await h.r2.get(root+"technical/qa.json")).json();
 proof.generative_processing=false;
 await h.r2.put(root+"technical/qa.json",JSON.stringify(proof));
 const image=Uint8Array.from([255,216,255,217]);
 const digest=[...new Uint8Array(await crypto.subtle.digest("SHA-256",image))].map(x=>x.toString(16).padStart(2,"0")).join("");
 const artifact={sha256:digest,bytes:4,width:640,height:480,source_sha256:job.source_sha256,kind:"ACTUAL_SOLVER_OUTPUT_PREVIEW"};
 const qa={...proof,geometry_experience:{policy:"GEOMETRY_EXPERIENCE_V1",source_sha256:job.source_sha256,coordinate_basis:"POST_OPTICS_PRE_WARP",native_dimensions:[640,480],optics_proof_sha256:"d".repeat(64)},
 adaptive_geometry_review:{status:"APPLIED",selected_attempt:2,attempts:[{attempt_number:1,profile:"STANDARD",rendered_candidate:false},
 {attempt_number:2,profile:"LONG_STRUCTURAL_LINES",rendered_candidate:true,artifact}]}};
 await persistGeometryExperience(h.env,job.job_id,job,qa,async()=>new Response(image,{headers:{"content-type":"image/jpeg","content-length":"4"}}));
 const next=await intake(h);
 assert.equal(await geometryHistoryHint(h.env,next),null);
 // Use the ordinary authenticated final-decision endpoint and existing gates.
 assert.equal((await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS})).status,200);
 const hint=await geometryHistoryHint(h.env,next);
 assert.equal(hint.profile,"LONG_STRUCTURAL_LINES");
 assert.equal(hint.source_sha256,job.source_sha256);
 assert.equal(hint.optics_proof_sha256,"d".repeat(64));
 assert.equal(hint.homography,undefined);
 const prev=await geometryExperienceStatus(h.env,next);
 assert.equal(prev.previous[0].decision,"APPROVED");
});


test("operator accepts a rejected rendered candidate and can rework it without changing prior decisions",async()=>{
 const h=harness(),job=await intake(h);
 const root="tropicana-park/editorial-jobs/"+job.job_id+"/";
 const raw=new Uint8Array(job.source_bytes);
 await h.r2.put(job.source_key,raw,{customMetadata:{sha256:job.source_sha256}});
 const image=Uint8Array.from([255,216,255,217]);
 const digest=[...new Uint8Array(await crypto.subtle.digest("SHA-256",image))].map(x=>x.toString(16).padStart(2,"0")).join("");
 const artifact={sha256:digest,bytes:image.length,width:640,height:480,source_sha256:job.source_sha256,kind:"ACTUAL_SOLVER_OUTPUT_PREVIEW"};
 const qa={job_id:job.job_id,source_sha256:job.source_sha256,geometry_experience:{policy:"GEOMETRY_EXPERIENCE_V1",source_sha256:job.source_sha256,reference:{...artifact,kind:"POST_OPTICS_REFERENCE_PREVIEW"}},
  adaptive_geometry_review:{status:"UNCONFIRMED",selected_attempt:0,attempts:[{attempt_number:1,profile:"FIXED_GUIDES",rendered_candidate:true,selected_for_output:false,artifact}]}};
 await persistGeometryExperience(h.env,job.job_id,job,qa,async()=>new Response(image,{headers:{"content-type":"image/jpeg","content-length":"4"}}));
 const accept="/api/editorial/job/geometry-candidate-accept?job="+job.job_id;
 const rework="/api/editorial/job/accepted-rework?job="+job.job_id;
 const data={attempt_number:1,preview_sha256:digest,note:""};
 assert.equal((await h.call(rework,"POST",data)).status,409);
 assert.equal((await h.call(accept,"POST",data,false)).status,404);
 assert.equal((await h.call(accept,"POST",{...data,preview_sha256:"f".repeat(64)})).status,422);
 const a=await h.call(accept,"POST",data);assert.equal(a.status,201);
 const event=(await a.json()).event;assert.equal(event.decision,"ACCEPTED");
 assert.equal(event.effect,"GEOMETRY_PREVIEW_ACCEPTED_NOT_TIFF_APPROVAL");
 assert.deepEqual((await(await h.call(accept,"POST",data)).json()).event,event);
 assert.equal(await h.r2.get(root+"technical/decision.json"),null);
 assert.equal((await(await h.call("/api/editorial/job/geometry-experience?job="+job.job_id)).json()).candidate_reviews.length,1);
 let dispatched=[];h.env.TROPICANA_TECH_WORKFLOW={create:async x=>{dispatched.push(x)}};
 const res=await h.call(rework,"POST",{...data,note:"Проверить вертикали"});assert.equal(res.status,201);
 const child=await res.json();assert.equal(child.workflow_started,true);
 assert.equal(dispatched.length,1);
 const record=await(await h.r2.get("tropicana-park/editorial-jobs/"+child.job_id+"/job.json")).json();
 assert.equal(record.source_sha256,job.source_sha256);
 assert.equal(record.accepted_review_context.preview_sha256,digest);
 assert.equal(record.accepted_review_context.note,"Проверить вертикали");
 assert.equal(await h.r2.get(root+"technical/decision.json"),null);
 assert.equal((await h.call(rework,"POST",data)).status,409);
});

test("approved master can start new rework without revoking previous approval",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 await h.r2.put(job.source_key,new Uint8Array(job.source_bytes),{customMetadata:{sha256:job.source_sha256}});
 const base="/api/editorial/job/";
 const root="tropicana-park/editorial-jobs/"+job.job_id+"/";
 assert.equal((await h.call(base+"decision?job="+job.job_id,"POST",{decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS})).status,200);
 const previous=await(await h.r2.get(root+"technical/decision.json")).json();
 h.env.TROPICANA_TECH_WORKFLOW={create:async()=>{}};
 assert.equal((await(await h.call(base+"status?job="+job.job_id)).json()).can_rework_accepted_master,true);
 const r=await h.call(base+"accepted-rework?job="+job.job_id,"POST",{master_sha256:sha});
 assert.equal(r.status,201);
 assert.deepEqual(await(await h.r2.get(root+"technical/decision.json")).json(),previous);
 assert.equal((await(await h.call(base+"status?job="+job.job_id)).json()).can_rework_accepted_master,false);
});


test("interrupted processing exposes verified stage pixels and permits acceptance and redo from saved original",async()=>{
 const h=harness(),job=await intake(h),root="tropicana-park/editorial-jobs/"+job.job_id+"/";
 const raw=new Uint8Array(job.source_bytes);
 await h.r2.put(job.source_key,raw,{customMetadata:{sha256:job.source_sha256}});
 await h.r2.put(root+"processing-state.json",JSON.stringify({status:"FAILED",stage:"technical_failed",error:"test_failure"}));
 const jpg=Uint8Array.from([255,216,255,217]),digest=await crypto.subtle.digest("SHA-256",jpg);
 const sha=[...new Uint8Array(digest)].map(x=>x.toString(16).padStart(2,"0")).join("");
 for(const stage of ["optics","geometry"]){
  await h.r2.put(root+"diagnostics/stage-"+stage+".jpg",jpg,{sha256:digest,httpMetadata:{contentType:"image/jpeg"},
   customMetadata:{kind:"TECH_STAGE_PREVIEW",job_id:job.job_id,source_sha256:job.source_sha256,stage,sha256:sha,operation_status:"APPLIED"}});
 }
 const base="/api/editorial/job/",tail="?job="+job.job_id;
 const status=async()=>await(await h.call(base+"status"+tail)).json();
 const before=await status();assert.equal(before.can_retry_failed,true);
 assert.deepEqual(before.stage_previews.map(x=>x.stage),["optics","geometry"]);
 assert.equal((await h.call(base+"stage-preview"+tail+"&stage=geometry","GET",undefined,false)).status,404);
 assert.deepEqual(new Uint8Array(await(await h.call(base+"stage-preview"+tail+"&stage=geometry")).arrayBuffer()),jpg);
 assert.equal((await h.call(base+"stage-accept"+tail,"POST",{stage:"geometry",preview_sha256:"f".repeat(64)})).status,422);
 assert.equal((await h.call(base+"stage-accept"+tail,"POST",{stage:"geometry",preview_sha256:sha})).status,201);
 assert.equal((await status()).stage_previews.at(-1).accepted,true);
 assert.equal(await h.r2.get(root+"technical/decision.json"),null);
 assert.equal((await status()).can_handoff,false);
 h.env.TROPICANA_TECH_WORKFLOW={create:async()=>{}};
 const redo=await h.call(base+"accepted-rework"+tail,"POST",{stage:"geometry",preview_sha256:sha});
 assert.equal(redo.status,201);const child=await redo.json();
 assert.equal(child.source_unchanged,true);assert.equal(child.workflow_started,true);
 assert.equal((await status()).can_retry_failed,false);
});
test("failed job with no rendered checkpoint can retry immutable original without pretending a result exists",async()=>{
 const h=harness(),job=await intake(h),root="tropicana-park/editorial-jobs/"+job.job_id+"/",tail="?job="+job.job_id;
 await h.r2.put(job.source_key,new Uint8Array(job.source_bytes),{customMetadata:{sha256:job.source_sha256}});
 await h.r2.put(root+"processing-state.json",JSON.stringify({status:"HOLD"}));
 const base="/api/editorial/job/",s=await(await h.call(base+"status"+tail)).json();
 assert.deepEqual(s.stage_previews,[]);assert.equal(s.can_retry_failed,true);
 assert.equal((await h.call(base+"stage-accept"+tail,"POST",{stage:"optics",preview_sha256:"a".repeat(64)})).status,422);
 h.env.TROPICANA_TECH_WORKFLOW={create:async()=>{}};
 assert.equal((await h.call(base+"accepted-rework"+tail,"POST",{retry_failed:true})).status,201);
});


test("live stage redo uses exact saved checkpoint and creates independent revision without approval",async()=>{
 const h=harness(),job=await intake(h),root="tropicana-park/editorial-jobs/"+job.job_id+"/",tail="?job="+job.job_id;
 await h.r2.put(job.source_key,new Uint8Array(job.source_bytes),{customMetadata:{sha256:job.source_sha256}});
 await h.r2.put(root+"processing-state.json",JSON.stringify({status:"PROCESSING",stage:"geometry_analysis",progress:45}));
 const jpg=Uint8Array.from([255,216,255,217]),digest=await crypto.subtle.digest("SHA-256",jpg);
 const sha=[...new Uint8Array(digest)].map(x=>x.toString(16).padStart(2,"0")).join("");
 await h.r2.put(root+"diagnostics/stage-optics.jpg",jpg,{sha256:digest,httpMetadata:{contentType:"image/jpeg"},
 customMetadata:{kind:"TECH_STAGE_PREVIEW",job_id:job.job_id,source_sha256:job.source_sha256,stage:"optics",sha256:sha,operation_status:"APPLIED"}});
 const base="/api/editorial/job/",status=async()=>await(await h.call(base+"status"+tail)).json();
 assert.equal((await status()).can_rework_stage,true);
 assert.equal((await status()).can_retry_failed,false);
 h.env.TROPICANA_TECH_WORKFLOW={create:async()=>{}};
 assert.equal((await h.call(base+"accepted-rework"+tail,"POST",{stage:"optics",preview_sha256:"f".repeat(64)})).status,409);
 const r=await h.call(base+"accepted-rework"+tail,"POST",{stage:"optics",preview_sha256:sha});
 assert.equal(r.status,201);const child=await r.json();assert.equal(child.workflow_started,true);
 assert.equal((await status()).can_rework_stage,false);
 assert.equal(await h.r2.get(root+"technical/decision.json"),null);
 assert.equal((await(await h.r2.get(root+"processing-state.json")).json()).status,"PROCESSING");
});
test("verified but unapproved master can redo without marking it approved",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 await h.r2.put(job.source_key,new Uint8Array(job.source_bytes),{customMetadata:{sha256:job.source_sha256}});
 h.env.TROPICANA_TECH_WORKFLOW={create:async()=>{}};
 const tail="?job="+job.job_id,base="/api/editorial/job/";
 assert.equal((await h.call(base+"accepted-rework"+tail,"POST",{master_sha256:"f".repeat(64)})).status,409);
 assert.equal((await h.call(base+"accepted-rework"+tail,"POST",{master_sha256:sha})).status,201);
 assert.equal(await h.r2.get("tropicana-park/editorial-jobs/"+job.job_id+"/technical/decision.json"),null);
});

test("explicit visual approval of verified TIFF unlocks canvas but retains automatic geometry HOLD",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const root="tropicana-park/editorial-jobs/"+job.job_id+"/",k=root+"technical/qa.json";
 const q=await (await h.r2.get(k)).json();
 q.auto_geometry_analysis={status:"OBSERVATION_ONLY",scene:{intent:"ANGLE"},verticals:{status:"HOLD",median_tilt_deg:2.3602}};
 q.geometry="AUTO_VERTICAL_PERSPECTIVE_CORRECTION";
 q.qa_checks.GEOMETRY_UNCHANGED="NOT_APPLICABLE";q.qa_checks.GEOMETRY_TRANSFORM_EVIDENCED="PASS";q.qa_checks.AUTO_VERTICAL_PERSPECTIVE_CORRECTED="PASS";
 q.auto_vertical_perspective_correction={...q.auto_vertical_perspective_correction,status:"APPLIED",geometry_transform:"AUTO_VERTICAL_PERSPECTIVE_CORRECTION",
   homography:[[.8,.1,10],[0,.8,20],[0,0,1]],crop_area_fraction:0,invalid_border_fraction:.2,max_corner_drift_fraction:.11,vertical_residual_after_deg:.05,changed_mean_absolute_fraction:.09,
   operations:[{op:"AUTO_VERTICAL_PERSPECTIVE"}],canvas_policy_version:3,canvas_review:{status:"BACKGROUND_FILLED",source_extent_preserved:true,source_crop_fraction:0,valid_mask_sha256:"d".repeat(64),blank_pixels_excluded_from_geometry_QA:true,generative_fill:false,background_fraction:.2,background_rgb16:[32768,32768,32768],projected_source_corners_norm:[[.01,.01],[.99,.1],[.85,.99],[.05,.9]]}};

 q.auto_geometry_analysis.semantic_advice={mode:"MAIN_PLANE"};
 await h.r2.put(k,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});
 const ep=x=>"/api/editorial/job/"+x+"?job="+job.job_id;

 let st=await (await h.call(ep("status"))).json();
 assert.equal(st.geometry_hold,true);
 assert.equal(st.can_operator_approve,true);
 const input={decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS};
 assert.equal((await h.call(ep("decision"),"POST",input)).status,409);
 assert.equal((await h.call(ep("decision"),"POST",{...input,operator_geometry_override:true,preview_sha256:"f".repeat(64)})).status,409);
 const approval={...input,operator_geometry_override:true,preview_sha256:q.preview_sha256};
 assert.equal((await h.call(ep("decision"),"POST",approval,false)).status,404);
 assert.equal((await h.call(ep("decision"),"POST",approval)).status,200);
 st=await (await h.call(ep("status"))).json();
 assert.equal(st.geometry_hold,true);
 assert.equal(st.approval.decision,"APPROVED");
 assert.equal(st.can_canvas_fill,true);
 assert.equal(st.can_handoff,false);
 const d=await (await h.r2.get(root+"technical/decision.json")).json();
 assert.equal(d.operator_geometry_override.automatic_verdict,"HOLD");
 assert.equal(d.operator_geometry_override.preview_sha256,q.preview_sha256);
 assert.equal((await h.call(ep("canvas-fill"),"POST",{master_sha256:sha,paid_confirmed:false})).status,422);
 h.env.TROPICANA_TECH_WORKFLOW={create:async()=>({})};h.env.OPENROUTER_API_KEY="test";
 assert.equal((await h.call(ep("canvas-fill"),"POST",{master_sha256:sha,paid_confirmed:true})).status,202);
});


test("timeout recovery resumes the same job once and preserves accepted photometry",async()=>{
 const h=harness(),job=await intake(h),root="tropicana-park/editorial-jobs/"+job.job_id+"/",tail="?job="+job.job_id,base="/api/editorial/job/";
 await h.r2.put(job.source_key,new Uint8Array(job.source_bytes),{customMetadata:{sha256:job.source_sha256}});
 await h.r2.put(root+"processing-state.json",JSON.stringify({status:"FAILED",error:"technical_processing_timeout"}));
 const jpg=Uint8Array.from([255,216,255,217]),digest=await crypto.subtle.digest("SHA-256",jpg);
 const sha=[...new Uint8Array(digest)].map(x=>x.toString(16).padStart(2,"0")).join("");
 await h.r2.put(root+"diagnostics/stage-photometry.jpg",jpg,{sha256:digest,httpMetadata:{contentType:"image/jpeg"},
 customMetadata:{kind:"TECH_STAGE_PREVIEW",job_id:job.job_id,source_sha256:job.source_sha256,stage:"photometry",sha256:sha}});
 assert.equal((await h.call(base+"stage-accept"+tail,"POST",{stage:"photometry",preview_sha256:sha})).status,201);
 const accepted=await(await h.r2.get(root+"diagnostics/stage-review-photometry.json")).json();
 const calls=[];h.env.TROPICANA_TECH_WORKFLOW={create:async x=>calls.push(x)};
 assert.equal((await(await h.call(base+"status"+tail)).json()).can_resume_processing,true);
 assert.equal((await h.call(base+"resume"+tail,"POST",{},false)).status,404);
 const response=await h.call(base+"resume"+tail,"POST",{});
 assert.equal(response.status,202);const r=await response.json();assert.equal(r.job_id,job.job_id);assert.equal(r.revision_num,1);
 assert.equal(calls.length,1);assert.equal(calls[0].params.job_id,job.job_id);assert.equal(calls[0].params.recover_timeout,true);
 assert.notEqual(calls[0].id,job.job_id);
 assert.equal((await h.call(base+"resume"+tail,"POST",{})).status,409);
 assert.deepEqual(await(await h.r2.get(root+"diagnostics/stage-review-photometry.json")).json(),accepted);
 assert.equal(await h.r2.get(root+"technical/decision.json"),null);
 assert.equal(await h.r2.get(root+"rework/revision.json"),null);
});


test("geometry acceptance dispatches exactly one authorized canvas job without a second action",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const root="tropicana-park/editorial-jobs/"+job.job_id+"/",k=root+"technical/qa.json";
 const q=await (await h.r2.get(k)).json();
 q.auto_geometry_analysis={status:"OBSERVATION_ONLY",scene:{intent:"ANGLE"},verticals:{status:"HOLD",median_tilt_deg:2.3602}};
 q.geometry="AUTO_VERTICAL_PERSPECTIVE_CORRECTION";
 q.qa_checks.GEOMETRY_UNCHANGED="NOT_APPLICABLE";q.qa_checks.GEOMETRY_TRANSFORM_EVIDENCED="PASS";q.qa_checks.AUTO_VERTICAL_PERSPECTIVE_CORRECTED="PASS";
 q.auto_vertical_perspective_correction={...q.auto_vertical_perspective_correction,status:"APPLIED",geometry_transform:"AUTO_VERTICAL_PERSPECTIVE_CORRECTION",
   homography:[[.8,.1,10],[0,.8,20],[0,0,1]],crop_area_fraction:0,invalid_border_fraction:.2,max_corner_drift_fraction:.11,vertical_residual_after_deg:.05,changed_mean_absolute_fraction:.09,
   operations:[{op:"AUTO_VERTICAL_PERSPECTIVE"}],canvas_policy_version:3,canvas_review:{status:"BACKGROUND_FILLED",source_extent_preserved:true,source_crop_fraction:0,valid_mask_sha256:"d".repeat(64),blank_pixels_excluded_from_geometry_QA:true,generative_fill:false,background_fraction:.2,background_rgb16:[32768,32768,32768],projected_source_corners_norm:[[.01,.01],[.99,.1],[.85,.99],[.05,.9]]}};
 await h.r2.put(k,JSON.stringify(q),{httpMetadata:{contentType:"application/json"}});
 const launches=[];h.env.TROPICANA_TECH_WORKFLOW={async create(x){launches.push(x)}};h.env.OPENROUTER_API_KEY="test-key-never-used";

 const ep="/api/editorial/job/decision?job="+job.job_id;
 const body={decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS,auto_canvas_paid_confirmed:true};
 const approved=await h.call(ep,"POST",body);assert.equal(approved.status,200);
 const result=await approved.json();assert.equal(result.canvas_start.status,"QUEUED");
 assert.equal(launches.length,1);assert.equal(launches[0].params.canvas_fill_run_id,result.canvas_start.run_id);
 assert.equal((await h.call(ep,"POST",body)).status,200);
 const st=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(st.canvas_fill.status,"QUEUED");assert.equal(launches.length,1);
});


test("geometry acceptance without a canvas does not invoke generation",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const launches=[];h.env.TROPICANA_TECH_WORKFLOW={async create(x){launches.push(x)}};h.env.OPENROUTER_API_KEY="test-key-never-used";
 const response=await h.call("/api/editorial/job/decision?job="+job.job_id,"POST",{decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS,auto_canvas_paid_confirmed:true});
 assert.equal(response.status,200);assert.equal(launches.length,0);
});


test("final accepted TIFF is automatically saved in immutable project results",async()=>{
 const h=harness(),job=await intake(h),sha=await tech(h,job);
 const ep="/api/editorial/job/decision?job="+job.job_id;
 const res=await h.call(ep,"POST",{decision:"APPROVED",master_sha256:sha,checks:QA_CHECKS});
 assert.equal(res.status,200);const result=await res.json();
 assert.equal(result.project_save.ok,true);
 const path="tropicana-park/results/"+job.job_id+"/"+sha+".tif";
 assert.equal(result.project_save.key,path);
 assert.ok(await h.r2.head(path));
 const status=await (await h.call("/api/editorial/job/status?job="+job.job_id)).json();
 assert.equal(status.project_saved,true);assert.equal(status.can_save_project,false);
 assert.equal((await h.call("/api/editorial/job/project-save?job="+job.job_id,"POST",{master_sha256:sha})).status,200);
});

