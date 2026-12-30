import test from 'node:test';
import assert from 'node:assert/strict';
import {fileSha256} from '../site/spatial/review-contract.mjs';
import {buildLocalStagingBundle} from '../site/spatial/staging-bundle.mjs';
import {buildLocalStagingArchive} from '../site/spatial/staging-archive.mjs';

const a='a'.repeat(64),b='b'.repeat(64);
const named=(body,name,type)=>{const x=new Blob([body],{type});Object.defineProperty(x,'name',{value:name});return x};
test('local bundle binds exact reviewed files but grants no upload or handoff authority',async()=>{
 const scene=named('{"scene":true}','scene.json','application/json'),mask=named(Uint8Array.of(255,0,255,0),'mask.bin','application/octet-stream'),risk=named(Uint8Array.of(0,255,0,255),'risk.bin','application/octet-stream'),unknown=Uint8Array.of(255,0,255,0);
 const [sceneSha,maskSha,riskSha,unknownSha]=await Promise.all([fileSha256(scene,1000),fileSha256(mask,4),fileSha256(risk,4),fileSha256(new Blob([unknown]),4)]);
 const protection=named(JSON.stringify({schema:'mg4k-master-direct-mask-v1',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,jobId:'one',revision:3,masterSha:b,width:2,height:2,maskSha,uncertaintySha:riskSha,foregroundPixels:2,uncertainPixels:2}),'proof.json','application/json');
 const protectionSha=await fileSha256(protection,1000);
 const context={jobId:'one',revision:3,sourceSha:a,masterSha:b,width:2,height:2},binding={kind:'TECH_MASTER',masterApproved:true};
 const frame={sceneSha,protectionSha:maskSha,masterMaskReceiptSha:protectionSha,uncertaintySha:riskSha,unknownMask:unknown,meta:{status:'REVIEW_ONLY'}};
 const poseReceipt={schema:'mg4k-spatial-review-receipt-v2',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,
  jobId:'one',revision:3,jobSourceSha:a,contextMasterSha:b,sceneSourceKind:'TECH_MASTER',sceneSha,sourceProtectionSha:maskSha,
  contextMasterApproved:true,width:2,height:2,bufferSha:{unknown:unknownSha},pixelCounts:{total:4,unknown:2}};
 const bundle=await buildLocalStagingBundle({context,binding,frame,poseReceipt,sceneFile:scene,protectionMaskFile:mask,protectionReceiptFile:protection,uncertaintyFile:risk});
 assert.equal(bundle.status,'LOCAL_ONLY_NOT_UPLOADED');assert.equal(bundle.uploadAuthorized,false);assert.equal(bundle.handoffEligible,false);
 assert.equal(bundle.registrationRequest.scene.sha256,sceneSha);assert.equal(bundle.registrationRequest.unknownPixels,2);
 assert.equal(bundle.registrationRequest.protectionMask.sha256,maskSha);
 assert.equal(bundle.registrationRequest.unknownMask.sha256,unknownSha);
 assert.match(bundle.registrationRequest.poseReceipt.sha256,/^[a-f0-9]{64}$/);
 assert.ok(bundle.registrationRequest.scene.key.startsWith('tropicana-park/editorial-jobs/one/spatial/artifacts/'));
 const archive=await buildLocalStagingArchive(bundle,unknown);
 assert.equal(archive.type,'application/zip');assert.ok(archive.size>unknown.byteLength);
});

test('stale pose or changed artifact fails closed',async()=>{
 const scene=named('scene','scene.json','application/json'),mask=named(Uint8Array.of(255),'mask.bin','application/octet-stream'),risk=named(Uint8Array.of(255),'risk.bin','application/octet-stream'),unknown=Uint8Array.of(255);
 const sceneSha=await fileSha256(scene,10),maskSha=await fileSha256(mask,1),riskSha=await fileSha256(risk,1),unknownSha=await fileSha256(new Blob([unknown]),1);
 const proof=named(JSON.stringify({schema:'mg4k-master-direct-mask-v1',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,jobId:'one',revision:1,masterSha:b,width:1,height:1,maskSha,uncertaintySha:riskSha,foregroundPixels:1,uncertainPixels:1}),'proof.json','application/json');
 const proofSha=await fileSha256(proof,1000);
 const base={context:{jobId:'one',revision:1,sourceSha:a,masterSha:b,width:1,height:1},binding:{kind:'TECH_MASTER',masterApproved:true},
  frame:{sceneSha,protectionSha:maskSha,masterMaskReceiptSha:proofSha,uncertaintySha:riskSha,unknownMask:unknown,meta:{status:'REVIEW_ONLY'}},
  poseReceipt:{schema:'mg4k-spatial-review-receipt-v2',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,jobId:'one',revision:1,jobSourceSha:a,contextMasterSha:b,sceneSourceKind:'TECH_MASTER',sceneSha,sourceProtectionSha:maskSha,contextMasterApproved:true,width:1,height:1,bufferSha:{unknown:unknownSha},pixelCounts:{total:1,unknown:1}},
  sceneFile:scene,protectionMaskFile:mask,protectionReceiptFile:proof,uncertaintyFile:risk};
 await assert.rejects(buildLocalStagingBundle({...base,poseReceipt:{...base.poseReceipt,revision:2}}),/LINEAGE_HOLD/);
 await assert.rejects(buildLocalStagingBundle({...base,sceneFile:named('changed','scene.json','application/json')}),/ARTIFACT_HOLD/);
 await assert.rejects(buildLocalStagingBundle({...base,protectionMaskFile:named(Uint8Array.of(0),'mask.bin','application/octet-stream')}),/ARTIFACT_HOLD/);
 await assert.rejects(buildLocalStagingBundle({...base,frame:{...base.frame,unknownMask:Uint8Array.of(1)}}),/UNKNOWN_POLARITY_HOLD/);
});
