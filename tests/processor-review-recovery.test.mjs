import {test} from "node:test";
import assert from "node:assert/strict";
import {recoverReviewReceipt,dispatchFailureDiagnostic} from "../src/processor_review_recovery.mjs";
const job={id:"old",mode:"generative",access_hash:"owner-hash",status:"review",decision:null,container_dispatched:true,
  result_key:"sessions/s/jobs/old/result/result.png",result_bytes:20848514,result_persisted_at:null};
const key="archive/jobs/old/DONOR_RAW/2026-result.png";
const metadata={job_id:"old",job_access_hash:job.access_hash,kind:"DONOR_RAW",status:"review",original_name:"result.png",sha256:"a".repeat(64),archived_at:"2026-12-16T17:03:39Z"};
const h={size:job.result_bytes,customMetadata:metadata,httpMetadata:{contentType:"image/png"}};
const bucket=(heads={},truncated=false)=>({async list({prefix}){return {truncated,objects:Object.entries(heads).filter(([k])=>k.startsWith(prefix)).map(([key,v])=>({key,size:v.size}))}},async head(key){return heads[key]}});
test("restores receipt from archived donor, releases processor, preserves undecided review",async()=>{
  const r=await recoverReviewReceipt(bucket({[key]:h}),job,()=>false);
  assert.equal(r.result_persisted_at,metadata.archived_at);
  assert.equal(r.container_dispatched,false);
  assert.equal(r.status,"review");assert.equal(r.decision,null);
  assert.equal(r.result_checksum_sha256,metadata.sha256);assert.deepEqual(r.archive_donor_keys,[key]);
  assert.equal(r.result_key,null);assert.equal(job.container_dispatched,true);
});
test("does not detach if archive belongs to another job or owner, size/checksum mismatch or ambiguous",async()=>{
  assert.equal(await recoverReviewReceipt(bucket({[key]:{...h,customMetadata:{...metadata,job_access_hash:"not-owner"}}}),job,()=>true),null);
  assert.equal(await recoverReviewReceipt(bucket({[key]:{...h,size:h.size-1}}),job,()=>true),null);
  assert.equal(await recoverReviewReceipt(bucket({[key]:h}),{...job,result_checksum_sha256:"b".repeat(64)},()=>true),null);
  assert.equal(await recoverReviewReceipt(bucket({[key]:h,[key+"-duplicate"]:h}),job,()=>true),null);
  assert.equal(await recoverReviewReceipt(bucket({[key]:h},true),job,()=>true),null);
  assert.equal(await recoverReviewReceipt(bucket({}),job,()=>true),null);
});
test("protected source review requires original proof, no bypass",async()=>{
  const p={...job,mode:"portrait_lock"},k="archive/jobs/old/RESULT/result.png",head={...h,customMetadata:{...metadata,kind:"RESULT"}};
  assert.equal(await recoverReviewReceipt(bucket({[k]:head}),p,()=>false),null);
  assert.equal((await recoverReviewReceipt(bucket({[k]:head}),p,()=>true)).archive_result_key,k);
});
test("distinguishes confirmed prestart fault from ambiguous paid dispatch, no identifier leakage",()=>{
  const d=dispatchFailureDiagnostic("processor_recycle_waiting_for_inflight_job:other-id:review:health_mismatch",false);
  assert.equal(d.code,"PROCESSOR_ACTIVE_JOB_HOLD");
  assert.equal(d.retryable,true);assert.ok(!d.summary.includes("other-id"));
  assert.equal(dispatchFailureDiagnostic("network",true).retryable,false);
  assert.equal(dispatchFailureDiagnostic("network",true).code,"CONTAINER_DISPATCH_UNCERTAIN");
});
