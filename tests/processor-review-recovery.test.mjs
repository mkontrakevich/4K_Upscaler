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
  const uncertain=dispatchFailureDiagnostic("container_dispatch_confirmation_http_503",true);
  assert.equal(uncertain.retryable,false);assert.equal(uncertain.code,"CONTAINER_DISPATCH_UNCERTAIN");
  assert.equal(uncertain.httpStatus,503);assert.equal(uncertain.evidence,"DISPATCH_INTENT_RECORDED");
});
test("classifies prestart phases with safe nonempty evidence and no raw detail",()=>{
  const cases=[
    ["Timed out waiting for ports on secret-host","PROCESSOR_PORT_READY_TIMEOUT","PORT_READY_TIMEOUT"],
    ["healthz fetch failed: token=secret","PROCESSOR_HEALTH_UNAVAILABLE","HEALTH_REQUEST_FAILED"],
    ["container_build_mismatch:expected=x:actual=y","PROCESSOR_HEALTH_MISMATCH","BUILD_OR_CAPABILITY_MISMATCH"],
    ["Maximum number of running container instances exceeded","PROCESSOR_CAPACITY_HOLD","CONTAINER_CAPACITY_EXHAUSTED"],
    ["PROCESSOR_SHARED_SECRET is not configured.","PROCESSOR_CONFIGURATION_HOLD","REQUIRED_BINDING_MISSING"],
    ["source_integrity_mismatch","PROCESSOR_SOURCE_UNAVAILABLE","SOURCE_READ_OR_DIGEST_FAILED"],
    ["vendor failure secret=never-expose","PROCESSOR_PRESTART_FAILED","PRESTART_UNCLASSIFIED"],
  ];
  for(const [raw,code,evidence] of cases){
    const d=dispatchFailureDiagnostic(raw,false);
    assert.equal(d.code,code);assert.equal(d.evidence,evidence);
    assert.ok(d.summary&&d.action&&d.route);
    assert.ok(!JSON.stringify(d).includes("never-expose")&&!JSON.stringify(d).includes("secret-host")&&!JSON.stringify(d).includes("token=secret"));
  }
});

