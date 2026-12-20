import test from 'node:test';
import assert from 'node:assert/strict';
import {fileSha256} from '../site/spatial/review-contract.mjs';
import {buildLocalStagingBundle} from '../site/spatial/staging-bundle.mjs';

const a='a'.repeat(64),b='b'.repeat(64);
const named=(body,name,type)=>{const x=new Blob([body],{type});Object.defineProperty(x,'name',{value:name});return x};
test('local bundle binds exact reviewed files but grants no upload or handoff authority',async()=>{
 const scene=named('{"scene":true}','scene.json','application/json'),protection=named('{"proof":true}','proof.json','application/json'),risk=named(Uint8Array.of(0,255,0,255),'risk.bin','application/octet-stream');
 const [sceneSha,protectionSha,riskSha]=await Promise.all([fileSha256(scene,1000),fileSha256(protection,1000),fileSha256(risk,4)]);
 const context={jobId:'one',revision:3,sourceSha:a,masterSha:b},binding={kind:'TECH_MASTER',masterApproved:true};
 const frame={sceneSha,masterMaskReceiptSha:protectionSha,uncertaintySha:riskSha,meta:{status:'REVIEW_ONLY'}};
 const poseReceipt={schema:'mg4k-spatial-review-receipt-v2',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,
  jobId:'one',revision:3,jobSourceSha:a,contextMasterSha:b,sceneSourceKind:'TECH_MASTER',sceneSha,
  contextMasterApproved:true,pixelCounts:{unknown:2}};
 const bundle=await buildLocalStagingBundle({context,binding,frame,poseReceipt,sceneFile:scene,protectionReceiptFile:protection,uncertaintyFile:risk});
 assert.equal(bundle.status,'LOCAL_ONLY_NOT_UPLOADED');assert.equal(bundle.uploadAuthorized,false);assert.equal(bundle.handoffEligible,false);
 assert.equal(bundle.registrationRequest.scene.sha256,sceneSha);assert.equal(bundle.registrationRequest.unknownPixels,2);
 assert.match(bundle.registrationRequest.poseReceipt.sha256,/^[a-f0-9]{64}$/);
 assert.ok(bundle.registrationRequest.scene.key.startsWith('tropicana-park/editorial-jobs/one/spatial/artifacts/'));
});

test('stale pose or changed artifact fails closed',async()=>{
 const scene=named('scene','scene.json','application/json'),proof=named('proof','proof.json','application/json'),risk=named(Uint8Array.of(255),'risk.bin','application/octet-stream');
 const sceneSha=await fileSha256(scene,10),proofSha=await fileSha256(proof,10),riskSha=await fileSha256(risk,1);
 const base={context:{jobId:'one',revision:1,sourceSha:a,masterSha:b},binding:{kind:'TECH_MASTER',masterApproved:true},
  frame:{sceneSha,masterMaskReceiptSha:proofSha,uncertaintySha:riskSha,meta:{status:'REVIEW_ONLY'}},
  poseReceipt:{schema:'mg4k-spatial-review-receipt-v2',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,jobId:'one',revision:1,jobSourceSha:a,contextMasterSha:b,sceneSourceKind:'TECH_MASTER',sceneSha,contextMasterApproved:true,pixelCounts:{unknown:1}},
  sceneFile:scene,protectionReceiptFile:proof,uncertaintyFile:risk};
 await assert.rejects(buildLocalStagingBundle({...base,poseReceipt:{...base.poseReceipt,revision:2}}),/LINEAGE_HOLD/);
 await assert.rejects(buildLocalStagingBundle({...base,sceneFile:named('changed','scene.json','application/json')}),/ARTIFACT_HOLD/);
});
