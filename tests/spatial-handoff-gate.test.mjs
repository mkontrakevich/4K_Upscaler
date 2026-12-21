import test from 'node:test';
import assert from 'node:assert/strict';
import {spatialHandoffGate} from '../src/spatial_handoff_gate.mjs';

const a='a'.repeat(64),b='b'.repeat(64),c='c'.repeat(64),d='d'.repeat(64),e='e'.repeat(64),f='f'.repeat(64),g='2'.repeat(64),h='3'.repeat(64);
const job={job_id:'one',revision_num:3,source_sha256:a};
const tech={master_sha256:b};
const decision={decision:'APPROVED',source_sha256:a,master_sha256:b};
const output={master_sha256:b};
const candidate={schema:'mg4k-spatial-candidate-v1',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,
 jobId:'one',revision:3,sourceSha:a,techMasterSha:b,masterSha:b,sceneSha:c,poseReceiptSha:d,protectionReceiptSha:e,
 unknownMaskSha:h,protectionMaskSha:g,uncertaintySha:f,hiddenGeometryVerified:false,metricScaleVerified:false,opticsVerified:false};
const approval={schema:'mg4k-spatial-server-approval-v1',status:'APPROVED',handoffEligible:true,identityVerified:true,
 candidateSha:'1'.repeat(64),
 jobId:'one',revision:3,sourceSha:a,techMasterSha:b,masterSha:b,sceneSha:c,poseReceiptSha:d,unknownMaskSha:h,protectionMaskSha:g,protectionReceiptSha:e,uncertaintySha:f,
 semanticProtectionVerified:true,visibleContourCoverageVerified:true,backgroundExclusionVerified:true,
 unknownPixelsPolicy:'RETAIN_UNVERIFIED',hiddenGeometryVerified:false,unknownPixels:7,approvedAt:'2026-12-20T12:00:00.000Z'};

test('ordinary non-spatial TECH handoff remains governed by existing gates',()=>{
 assert.deepEqual(spatialHandoffGate({job,tech,decision,output,candidate:null,approval:null}),{required:false,allowed:true,code:null});
});

test('local review receipt or missing independent approval cannot authorize handoff',()=>{
 assert.equal(spatialHandoffGate({job,tech,decision,output,candidate,candidateRecordSha:'1'.repeat(64),approval:null}).code,'SPATIAL_MANUAL_APPROVAL_HOLD');
 assert.equal(spatialHandoffGate({job,tech,decision,output,candidate,candidateRecordSha:'1'.repeat(64),approval:{...approval,schema:'mg4k-spatial-review-receipt-v2',handoffEligible:false}}).allowed,false);
});

test('every job, revision, source, master, scene, pose, mask and uncertainty binding is exact',()=>{
 for(const [where,key] of [['candidate','revision'],['candidate','sourceSha'],['candidate','masterSha'],['candidate','sceneSha'],['candidate','poseReceiptSha'],['candidate','unknownMaskSha'],['candidate','protectionMaskSha'],['candidate','protectionReceiptSha'],['candidate','uncertaintySha'],['approval','sceneSha'],['approval','poseReceiptSha'],['approval','unknownMaskSha'],['approval','protectionMaskSha'],['approval','protectionReceiptSha'],['approval','uncertaintySha']]){
  const value=key==='revision'?4:'9'.repeat(64);
  const args={job,tech,decision,output,candidate:{...candidate},candidateRecordSha:'1'.repeat(64),approval:{...approval}};args[where][key]=value;
  assert.equal(spatialHandoffGate(args).allowed,false,where+'.'+key);
 }
});

test('approval preserves unknown pixels and never certifies hidden geometry',()=>{
 assert.equal(spatialHandoffGate({job,tech,decision,output,candidate,candidateRecordSha:'1'.repeat(64),approval}).allowed,true);
 for(const forged of [{...approval,unknownPixelsPolicy:'FILLED'}, {...approval,hiddenGeometryVerified:true},
   {...approval,semanticProtectionVerified:false},{...approval,visibleContourCoverageVerified:false},
   {...approval,backgroundExclusionVerified:false},{...approval,identityVerified:false}])
  assert.equal(spatialHandoffGate({job,tech,decision,output,candidate,candidateRecordSha:'1'.repeat(64),approval:forged}).allowed,false);
});
