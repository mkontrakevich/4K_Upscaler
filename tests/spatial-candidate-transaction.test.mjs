import test from 'node:test';
import assert from 'node:assert/strict';
import {validateSpatialArtifactHeads,buildSpatialCandidate,buildSpatialApproval} from '../src/spatial_candidate_transaction.mjs';

const a='a'.repeat(64),b='b'.repeat(64),c='c'.repeat(64),d='d'.repeat(64),e='e'.repeat(64),f='f'.repeat(64),g='1'.repeat(64);
const context={jobId:'one',revision:3,sourceSha:a,techMasterSha:'2'.repeat(64),masterSha:b,width:200,height:100,artifactPrefix:'tropicana-park/editorial-jobs/one/spatial/artifacts/'};
const artifact=(name,sha,bytes,type)=>({key:context.artifactPrefix+name,sha256:sha,bytes,contentType:type});
const input={schema:'mg4k-spatial-registration-request-v1',scene:artifact('scene.json',c,1000,'application/json'),poseReceipt:artifact('pose.json',d,500,'application/json'),protectionReceipt:artifact('protection.json',e,600,'application/json'),uncertainty:artifact('uncertainty.bin',f,20000,'application/octet-stream'),unknownPixels:700};
const head=x=>({size:x.bytes,nativeSha256:x.sha256,httpMetadata:{contentType:x.contentType},customMetadata:{sha256:x.sha256,job_id:'one',revision:'3',source_sha256:a,tech_master_sha256:'2'.repeat(64),master_sha256:b}});
const heads={scene:head(input.scene),pose:head(input.poseReceipt),protection:head(input.protectionReceipt),uncertainty:head(input.uncertainty)};

test('registration accepts only exact pre-staged R2 artifact lineage',()=>{
 assert.equal(validateSpatialArtifactHeads(input,heads,context),true);
 for(const bad of [{...input,unknownPixels:20001},{...input,scene:{...input.scene,key:'other/scene.json'}},{...input,uncertainty:{...input.uncertainty,bytes:19999}}])
  assert.equal(validateSpatialArtifactHeads(bad,heads,context),false);
 assert.equal(validateSpatialArtifactHeads(input,{...heads,pose:{...heads.pose,customMetadata:{...heads.pose.customMetadata,revision:'2'}}},context),false);
});

test('candidate is review-only and binds all four artifacts',()=>{
 const candidate=buildSpatialCandidate(input,context,'2026-12-20T15:00:00.000Z');
 assert.equal(candidate.handoffEligible,false);assert.equal(candidate.hiddenGeometryVerified,false);
 assert.deepEqual([candidate.sceneSha,candidate.poseReceiptSha,candidate.protectionReceiptSha,candidate.uncertaintySha],[c,d,e,f]);
});

test('manual approval is a separate exact candidate transaction',()=>{
 const candidate=buildSpatialCandidate(input,context,'2026-12-20T15:00:00.000Z');
 const approvalInput={schema:'mg4k-spatial-approval-request-v1',candidateSha:g,unknownPixels:700,checks:{semanticProtectionVerified:true,visibleContourCoverageVerified:true,backgroundExclusionVerified:true,unknownPixelsRetained:true,hiddenGeometryNotClaimed:true}};
 const approval=buildSpatialApproval(approvalInput,candidate,{...context,candidateSha:g,reviewerSessionSha:'9'.repeat(64)},'2026-12-20T15:05:00.000Z');
 assert.equal(approval.handoffEligible,true);assert.equal(approval.unknownPixelsPolicy,'RETAIN_UNVERIFIED');assert.equal(approval.hiddenGeometryVerified,false);
 for(const bad of [{...approvalInput,candidateSha:'8'.repeat(64)},{...approvalInput,unknownPixels:699},{...approvalInput,checks:{...approvalInput.checks,backgroundExclusionVerified:false}}])
  assert.equal(buildSpatialApproval(bad,candidate,{...context,candidateSha:g,reviewerSessionSha:'9'.repeat(64)},'x'),null);
});
