import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {validateSpatialArtifactHeads,validateSpatialReceiptSemantics,validatePoseUnknownMaskStream,validateNativeProtectionMaskStream,validateNativeUncertaintyMaskStream,buildSpatialCandidate,buildSpatialApproval} from '../src/spatial_candidate_transaction.mjs';

const a='a'.repeat(64),b='b'.repeat(64),c='c'.repeat(64),d='d'.repeat(64),e='e'.repeat(64),f='f'.repeat(64),g='1'.repeat(64),h='3'.repeat(64);
const context={jobId:'one',revision:3,sourceSha:a,techMasterSha:'2'.repeat(64),masterSha:b,width:200,height:100,artifactPrefix:'tropicana-park/editorial-jobs/one/spatial/artifacts/'};
const artifact=(name,sha,bytes,type)=>({key:context.artifactPrefix+name,sha256:sha,bytes,contentType:type});
const input={schema:'mg4k-spatial-registration-request-v1',scene:artifact('scene.json',c,1000,'application/json'),poseReceipt:artifact('pose.json',d,500,'application/json'),unknownMask:artifact('unknown.bin',h,20000,'application/octet-stream'),protectionMask:artifact('mask.bin',g,20000,'application/octet-stream'),protectionReceipt:artifact('protection.json',e,600,'application/json'),uncertainty:artifact('uncertainty.bin',f,20000,'application/octet-stream'),unknownPixels:700};
const head=x=>({size:x.bytes,nativeSha256:x.sha256,httpMetadata:{contentType:x.contentType},customMetadata:{sha256:x.sha256,job_id:'one',revision:'3',source_sha256:a,tech_master_sha256:'2'.repeat(64),master_sha256:b}});
const heads={scene:head(input.scene),pose:head(input.poseReceipt),unknownMask:head(input.unknownMask),protectionMask:head(input.protectionMask),protection:head(input.protectionReceipt),uncertainty:head(input.uncertainty)};
const pose={schema:'mg4k-spatial-review-receipt-v2',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,
 metricScaleVerified:false,opticsVerified:false,jobId:'one',revision:3,jobSourceSha:a,contextMasterSha:b,
 sceneSourceKind:'TECH_MASTER',sceneSourceSha:b,sceneSha:c,sourceProtectionSha:g,sourceUncertaintySha:f,
 masterMaskReceiptSha:e,uncertaintyKind:'DIRECT_CONTOUR',contextMasterApproved:true,width:200,height:100,
 bufferSha:{unknown:h},pixelCounts:{total:20000,unknown:700}};
const direct={schema:'mg4k-master-direct-mask-v1',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,
 jobId:'one',revision:3,jobSourceSha:a,masterSha:b,width:200,height:100,maskSha:g,uncertaintySha:f,
 foregroundPixels:900,uncertainPixels:300,fullRasterExactReplay:false,method:'DIRECT_GUIDED_MASTER_GRID'};

test('registration accepts only exact pre-staged R2 artifact lineage',()=>{
 assert.equal(validateSpatialArtifactHeads(input,heads,context),true);
 for(const bad of [{...input,unknownPixels:20001},{...input,scene:{...input.scene,key:'other/scene.json'}},{...input,uncertainty:{...input.uncertainty,bytes:19999}}])
  assert.equal(validateSpatialArtifactHeads(bad,heads,context),false);
 assert.equal(validateSpatialArtifactHeads(input,{...heads,pose:{...heads.pose,customMetadata:{...heads.pose.customMetadata,revision:'2'}}},context),false);
});

test('registration parses exact semantic receipt lineage and rejects substituted claims',()=>{
 assert.equal(validateSpatialReceiptSemantics(input,{pose,protection:direct},context),true);
 const poseBad=[
  {...pose,jobId:'other'}, {...pose,revision:2}, {...pose,contextMasterSha:'3'.repeat(64)},
  {...pose,sceneSha:'4'.repeat(64)}, {...pose,sourceUncertaintySha:'5'.repeat(64)},
  {...pose,masterMaskReceiptSha:'6'.repeat(64)}, {...pose,bufferSha:{unknown:'7'.repeat(64)}},
  {...pose,pixelCounts:{total:20000,unknown:699}},
  {...pose,metricScaleVerified:true}, {...pose,opticsVerified:true}, {...pose,hiddenGeometryVerified:true}
 ];
 for(const bad of poseBad)assert.equal(validateSpatialReceiptSemantics(input,{pose:bad,protection:direct},context),false);
 for(const bad of [
  {...direct,jobSourceSha:'7'.repeat(64)}, {...direct,maskSha:'8'.repeat(64)},
  {...direct,uncertaintySha:'9'.repeat(64)}, {...direct,width:199},
  {...direct,fullRasterExactReplay:true}, {...direct,handoffEligible:true}
 ])assert.equal(validateSpatialReceiptSemantics(input,{pose,protection:bad},context),false);
});

test('exact replay receipt is accepted but cannot overclaim',()=>{
 const replayPose={...pose,uncertaintyKind:'TECH_REPLAY_MIXED_OR_PADDING'};
 const replay={schema:'mg4k-master-mask-replay-v1',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,
  jobId:'one',revision:3,sourceSha:a,masterSha:b,width:200,height:100,masterMaskSha:g,
  sourceMaskSha:'7'.repeat(64),validSha:'8'.repeat(64),uncertaintySha:f,foregroundPixels:900,
  uncertainPixels:300,unknownPixels:20,protectedUncertaintyOverlap:10,fullRasterExactReplay:true};
 assert.equal(validateSpatialReceiptSemantics(input,{pose:replayPose,protection:replay},context),true);
 assert.equal(validateSpatialReceiptSemantics(input,{pose:replayPose,protection:{...replay,opticsVerified:true}},context),false);
 assert.equal(validateSpatialReceiptSemantics(input,{pose:replayPose,protection:{...replay,protectedUncertaintyOverlap:20001}},context),false);
});

test('native protection bytes are streamed, binary, canonical 255 foreground and count-bound',async()=>{
 const unknown=new Uint8Array(20000);unknown.fill(255,0,700);
 assert.equal(await validatePoseUnknownMaskStream(new Blob([unknown]).stream(),pose),true);
 const badUnknown=unknown.slice();badUnknown[1000]=1;
 assert.equal(await validatePoseUnknownMaskStream(new Blob([badUnknown]).stream(),pose),false);
 assert.equal(await validatePoseUnknownMaskStream(new Blob([unknown.subarray(1)]).stream(),pose),false);
 const bytes=new Uint8Array(20000);bytes.set([255,0,255]);
 const proof={foregroundPixels:2};
 assert.equal(await validateNativeProtectionMaskStream(new Blob([bytes]).stream(),context,proof),true);
 const badPolarity=bytes.slice();badPolarity[10]=1;
 assert.equal(await validateNativeProtectionMaskStream(new Blob([badPolarity]).stream(),context,proof),false);
 assert.equal(await validateNativeProtectionMaskStream(new Blob([bytes.subarray(1)]).stream(),context,proof),false);
 assert.equal(await validateNativeProtectionMaskStream(new Blob([bytes]).stream(),context,{foregroundPixels:3}),false);
 const uncertainty=new Uint8Array(20000);uncertainty.set([255,255,255]);
 assert.equal(await validateNativeUncertaintyMaskStream(new Blob([uncertainty]).stream(),context,{uncertainPixels:3}),true);
 uncertainty[4]=127;
 assert.equal(await validateNativeUncertaintyMaskStream(new Blob([uncertainty]).stream(),context,{uncertainPixels:3}),false);
});

test('server buffers receipts only, never the Gaussian scene',()=>{
 const source=readFileSync(new URL('../src/editorial_jobs.js',import.meta.url),'utf8');
 const start=source.indexOf('path==="/api/editorial/job/spatial-candidate"');
 const end=source.indexOf('path==="/api/editorial/job/spatial-approval"');
 const route=source.slice(start,end);
 assert.match(route,/input\.poseReceipt,input\.protectionReceipt/);
 assert.match(route,/validateSpatialReceiptSemantics/);
 assert.match(route,/R2\.get\(input\.unknownMask\.key\)/);
 assert.match(route,/R2\.get\(input\.protectionMask\.key\)/);
 assert.match(route,/R2\.get\(input\.uncertainty\.key\)/);
 assert.doesNotMatch(route,/R2\.get\(input\.scene\.key\)/);
 assert.doesNotMatch(route,/(unknownMaskObject|protectionMaskObject|uncertaintyObject)\.arrayBuffer/);
});

test('candidate is review-only and binds all six artifacts',()=>{
 const candidate=buildSpatialCandidate(input,context,'2026-12-20T15:00:00.000Z');
 assert.equal(candidate.handoffEligible,false);assert.equal(candidate.hiddenGeometryVerified,false);
 assert.deepEqual([candidate.sceneSha,candidate.poseReceiptSha,candidate.unknownMaskSha,candidate.protectionMaskSha,candidate.protectionReceiptSha,candidate.uncertaintySha],[c,d,h,g,e,f]);
});

test('manual approval is a separate exact candidate transaction',()=>{
 const candidate=buildSpatialCandidate(input,context,'2026-12-20T15:00:00.000Z');
 const approvalInput={schema:'mg4k-spatial-approval-request-v1',candidateSha:g,unknownPixels:700,checks:{semanticProtectionVerified:true,visibleContourCoverageVerified:true,backgroundExclusionVerified:true,unknownPixelsRetained:true,hiddenGeometryNotClaimed:true}};
 const approval=buildSpatialApproval(approvalInput,candidate,{...context,candidateSha:g,reviewerSessionSha:'9'.repeat(64)},'2026-12-20T15:05:00.000Z');
 assert.equal(approval.handoffEligible,true);assert.equal(approval.unknownPixelsPolicy,'RETAIN_UNVERIFIED');assert.equal(approval.hiddenGeometryVerified,false);
 assert.equal(approval.unknownMaskSha,h);
 for(const bad of [{...approvalInput,candidateSha:'8'.repeat(64)},{...approvalInput,unknownPixels:699},{...approvalInput,checks:{...approvalInput.checks,backgroundExclusionVerified:false}}])
  assert.equal(buildSpatialApproval(bad,candidate,{...context,candidateSha:g,reviewerSessionSha:'9'.repeat(64)},'x'),null);
});
