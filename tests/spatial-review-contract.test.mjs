import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {spatialContext,contextKey,validateSceneSource,validateProtection,validateMasterProtection,validateReconstructionUncertainty,fileSha256,initialPose,makeSpatialReceipt,summarizeRisk} from '../site/spatial/review-contract.mjs';
import {renderGaussianScene} from '../src/gaussian_renderer.mjs';
const a='a'.repeat(64),b='b'.repeat(64),c='c'.repeat(64);
const data={job_id:'one',revision_num:1,source_sha256:a,technical_master_ready:true,technical_qa:{master_sha256:b},approval:{decision:'APPROVED'}};
const scene=(sourceSha=a)=>({schema:'mg4k-gaussian-visible-v1',status:'REVIEW_ONLY',sourceSha,metricScaleVerified:false,opticsVerified:false,
 model:{id:'depth-anything/Depth-Anything-V2-Small-hf',revision:'5426e4f0f36572d16453bbda7a8389317b1bef99',weightsSha:'3152477ce0d8d6978d76b995120de97cb5b928701fd0f817769f59e249a16b70',license:'Apache-2.0'},
 width:2,height:2,intrinsics:{fx:2,fy:2,cx:.5,cy:.5},
 splats:[0,1,2,3].map(i=>({sourcePixel:[i%2,i>>1],mean:[(i%2-.5)/2,(i/2|0)-.5,1].map((v,j)=>j===1?v/2:v),covariance:[[.02,0,0],[0,.02,0],[0,0,.001]],rgb:[0,100,200],opacity:.98,depthEdge:false}))});
test('job revision, source and master acceptance change the diagnostic session only',()=>{
 const ctx=spatialContext(data);assert.equal(ctx.masterApproved,true);
 assert.notEqual(contextKey(ctx),contextKey(spatialContext({...data,revision_num:2})));
 assert.notEqual(contextKey(ctx),contextKey(spatialContext({...data,approval:{decision:'REJECTED'}})));
 assert.equal(spatialContext(null),null);
 assert.deepEqual(validateSceneSource(scene(a),a,ctx),{kind:'ORIGINAL',status:'REVIEW_ONLY_UNVERIFIED',masterApproved:false});
 assert.deepEqual(validateSceneSource(scene(b),b,ctx),{kind:'TECH_MASTER',status:'REVIEW_ONLY_UNVERIFIED',masterApproved:true});
 assert.throws(()=>validateSceneSource(scene(b),b,spatialContext({...data,technical_master_ready:false})),/ACTIVE_REVISION/);
 assert.throws(()=>validateSceneSource(scene(a),b,ctx),/SCENE_SOURCE_MISMATCH/);
});
test('invalid model and missing or displaced source sample fail closed',()=>{
 const c=spatialContext(data),s=scene();
 assert.throws(()=>validateSceneSource({...s,model:{...s.model,license:'unknown'}},a,c),/MODEL_HOLD/);
 s.splats[1].sourcePixel=[0,0];assert.throws(()=>validateSceneSource(s,a,c),/SAMPLE_HOLD/);
 const t=scene();t.splats[0].mean[0]+=1;assert.throws(()=>validateSceneSource(t,a,c),/SAMPLE_HOLD/);
});
test('source-bound display inherits original and TECH lineage but never handoff authority',()=>{
 const q={job_id:'one',source_sha256:a,master_sha256:b,master_bit_depth:16,technical_status:'TECHNICAL_QA_PASS',HDR_applied:false,generative_processing:false,width:2,height:2,master_bytes:197_684_640};
 const ctx=spatialContext({...data,technical_qa:q});
 assert.deepEqual(ctx.masterMetadata,{width:2,height:2,bytes:197_684_640});assert.equal(ctx.masterGrid,null);
 const lineage={schema:'mg4k-reconstruction-lineage-v1',receiptSha:'d'.repeat(64),originalSha:a,technicalMasterSha:b,displaySha:c,
  displayPolicy:'MANUAL_SOURCE_BOUND_DISPLAY_V1',technicalMasterSize:[2,2],manualDisplayApproval:'PENDING',approvalArtifactSha:null,
  approvalIdentityVerified:false};
 const pending={...scene(c),sourceSize:[2,2],reconstructionLineage:lineage,inputApproval:'PENDING',handoffEligible:false};
 const binding=validateSceneSource(pending,c,ctx);
 assert.deepEqual(binding,{kind:'BOUND_DISPLAY',status:'REVIEW_ONLY_UNVERIFIED',masterApproved:true,sceneSourceSha:c,
  reconstructionLineageSha:'d'.repeat(64),inputApproval:'PENDING'});
 const approved={...pending,inputApproval:'APPROVED',reconstructionLineage:{...lineage,manualDisplayApproval:'APPROVED',approvalArtifactSha:'e'.repeat(64)}};
 assert.equal(validateSceneSource(approved,c,ctx).inputApproval,'APPROVED');assert.equal(approved.handoffEligible,false);
 for(const bad of [{...pending,handoffEligible:true},{...pending,reconstructionLineage:{...lineage,originalSha:b}},
  {...pending,reconstructionLineage:{...lineage,approvalArtifactSha:'e'.repeat(64)}},
  {...approved,reconstructionLineage:{...approved.reconstructionLineage,approvalIdentityVerified:true}}])
  assert.throws(()=>validateSceneSource(bad,c,ctx),/RECONSTRUCTION_LINEAGE_HOLD/);
 assert.throws(()=>validateSceneSource(pending,c,{...ctx,masterMetadata:null}),/RECONSTRUCTION_LINEAGE_HOLD/);
});
test('mask hashes, polarity and source binding checked; projected pixels remain unverified',async()=>{
 const pixels=Uint8Array.of(0,255,0,255),hash=await fileSha256(new Blob([pixels]),4),manifest={schema:'mg4k-source-protection-v1',status:'REVIEW_ONLY_UNVERIFIED',coordinateSpace:'exif-oriented-source-pixels',foreground:255,transportSha:b,sourceSha:a,maskSha:hash,width:2,height:2};
 const p=validateProtection(manifest,pixels,hash,a,[2,2]); assert.equal(p.pixels[1],255);
 assert.throws(()=>validateProtection(manifest,pixels,hash,b,[2,2]),/LINEAGE_HOLD/);
 assert.throws(()=>validateProtection(manifest,pixels,b,a,[2,2]),/LINEAGE_HOLD/);
 assert.throws(()=>validateProtection(manifest,Uint8Array.of(0,1,0,1),hash,a,[2,2]),/LINEAGE_HOLD/);
 assert.throws(()=>validateProtection(manifest,pixels,hash,a,[4,4]),/LINEAGE_HOLD/);
 assert.throws(()=>validateProtection({...manifest,foreground:0},pixels,hash,a,[2,2]),/LINEAGE_HOLD/);
 const r=renderGaussianScene({...scene(),sourceSize:[2,2]},{...initialPose(),sourceProtection:p});
 assert.throws(()=>renderGaussianScene({...scene(),sourceSize:[4,4]},{sourceProtection:p}),/NATIVE_SIZE_MISMATCH/);
 assert.ok(r.projectedProtection.some(x=>x===255));assert.ok(r.unverifiedMask.every(x=>x===255));assert.equal(r.status,'REVIEW_ONLY');
});
test('TECH UI uses a local-only worker and cannot approve/submit from settings',()=>{
 const html=readFileSync(new URL('../site/editorial-photo.html',import.meta.url),'utf8'),panel=readFileSync(new URL('../site/spatial/review-panel.mjs',import.meta.url),'utf8'),worker=readFileSync(new URL('../site/spatial/review-worker.mjs',import.meta.url),'utf8');
 assert.match(html,/photo\.after\(e\("spatial-review"\)\)/);assert.match(html,/mg4k-spatial-context/);
 assert.match(html,/type="module" src="\/spatial\/review-panel\.mjs"/);
 assert.match(html,/technical_qa:q\?\{master_sha256:q.master_sha256,master_bytes:q.master_bytes,job_id:q.job_id,source_sha256:q.source_sha256/);
 assert.match(html,/master_bit_depth:q.master_bit_depth,width:q.width,height:q.height,technical_status:q.technical_status/);
 assert.doesNotMatch(panel+worker,/\bfetch\s*\(|XMLHttpRequest|sendBeacon|\/job\//);
 assert.doesNotMatch(panel,/uncertainty&&!mask/);assert.match(panel,/RECONSTRUCTION_DEPTH_EDGE/);
 assert.match(panel,/source-bound display допустима отдельная reconstruction uncertainty/);
 assert.match(panel,/worker\?\.terminate\(\)/);assert.match(panel,/active!==session/);
});

test('actual review-worker load/render protocol transfers local masks and rejects stale geometry',async()=>{
 const {Worker}=await import('node:worker_threads');
 const workerUrl=new URL('../site/spatial/review-worker.mjs',import.meta.url).href;
 const bootstrap=`import {parentPort} from 'node:worker_threads';
 globalThis.self={postMessage:(data,transfer)=>parentPort.postMessage(data,transfer)};
 await import(${JSON.stringify(workerUrl)});
 parentPort.on('message',data=>globalThis.self.onmessage({data}));`;
 const worker=new Worker(new URL('data:text/javascript,'+encodeURIComponent(bootstrap)),{type:'module'});
 const request=(data)=>new Promise((resolve,reject)=>{
  const timeout=setTimeout(()=>reject(Error('worker timeout')),10000);
  worker.once('message',result=>{clearTimeout(timeout);resolve(result)});
  worker.postMessage(data);
 });
 try{
  const source=new Blob(['synthetic source bytes — no photo']);
  const sourceSha=await fileSha256(source,1024),pixels=Uint8Array.of(0,255,0,255),mask=new Blob([pixels]),maskSha=await fileSha256(mask,4);
  const manifest={schema:'mg4k-source-protection-v1',status:'REVIEW_ONLY_UNVERIFIED',coordinateSpace:'exif-oriented-source-pixels',foreground:255,transportSha:b,sourceSha,maskSha,width:2,height:2};
  const context=spatialContext({...data,source_sha256:sourceSha});
  const payload={type:'load',id:1,session:1,context,source,scene:new Blob([JSON.stringify({...scene(sourceSha),sourceSize:[2,2]})]),mask,manifest:new Blob([JSON.stringify(manifest)])};
  const loaded=await request(payload);
  assert.equal(loaded.type,'loaded');assert.equal(loaded.protectionSha,maskSha);assert.equal(loaded.binding.status,'REVIEW_ONLY_UNVERIFIED');
  assert.ok(loaded.projectedProtection.some(x=>x===255));assert.ok(loaded.unverifiedMask.every(x=>x===255));
  const rendered=await request({type:'render',id:2,session:1,pose:{...initialPose(),translation:[.1,0,0]}});
  assert.equal(rendered.type,'rendered');assert.equal(rendered.sceneSha,loaded.sceneSha);assert.notDeepEqual(rendered.rgba,loaded.rgba);
  const receipt=await makeSpatialReceipt(context,loaded.binding,rendered);
  assert.equal(receipt.status,'REVIEW_ONLY_UNVERIFIED');assert.equal(receipt.handoffEligible,false);
  assert.equal(receipt.sceneSourceSha,sourceSha);assert.equal(receipt.sourceProtectionSha,maskSha);
  assert.equal(receipt.pixelCounts.unverified,4);assert.deepEqual(receipt.requestedPose.translation,[.1,0,0]);
  assert.match(receipt.bufferSha.rgba,/^[a-f0-9]{64}$/);
  await assert.rejects(makeSpatialReceipt({...context,sourceSha:b},loaded.binding,rendered),/LINEAGE_HOLD/);
  await assert.rejects(makeSpatialReceipt(context,loaded.binding,{...rendered,unverifiedMask:new Uint8Array(4)}),/BUFFER_HOLD/);
  await assert.rejects(makeSpatialReceipt(context,loaded.binding,{...rendered,requestedPose:null}),/POSE_HOLD/);

  assert.equal((await request({type:'render',id:3,session:0,pose:initialPose()})).error,'SCENE_NOT_LOADED');
  const bad=await request({...payload,id:4,session:2,scene:new Blob([JSON.stringify({...scene(sourceSha),sourceSize:[4,4]})])});
  assert.equal(bad.type,'error');assert.equal(bad.error,'PROTECTION_LINEAGE_HOLD');
  assert.equal((await request({type:'render',id:5,session:2,pose:initialPose()})).error,'SCENE_NOT_LOADED');
  const q={job_id:'one',source_sha256:a,master_sha256:b,master_bit_depth:16,technical_status:'TECHNICAL_QA_PASS',HDR_applied:false,generative_processing:false,width:2,height:2,master_bytes:197_684_640};
  const boundContext=spatialContext({...data,technical_qa:q}),lineage={schema:'mg4k-reconstruction-lineage-v1',receiptSha:'d'.repeat(64),
   originalSha:a,technicalMasterSha:b,displaySha:sourceSha,displayPolicy:'MANUAL_SOURCE_BOUND_DISPLAY_V1',technicalMasterSize:[2,2],
   manualDisplayApproval:'PENDING',approvalArtifactSha:null,approvalIdentityVerified:false};
  const boundScene={...scene(sourceSha),sourceSize:[2,2],reconstructionLineage:lineage,inputApproval:'PENDING',handoffEligible:false};
  const boundSceneFile=new Blob([JSON.stringify(boundScene)]),boundSceneSha=await fileSha256(boundSceneFile,16384);
  const boundRisk=new Blob([Uint8Array.of(255,0,0,255)]),boundRiskSha=await fileSha256(boundRisk,4);
  const riskReceipt={schema:'mg4k-reconstruction-uncertainty-v1',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,
   semanticProtectionVerified:false,hiddenGeometryVerified:false,method:'NEAREST_SOURCE_CELL_DEPTH_EDGE_V1',sceneSha:boundSceneSha,
   jobId:'one',revision:1,contextSourceSha:a,contextMasterSha:b,
   sourceSha,reconstructionLineageSha:'d'.repeat(64),inputApproval:'PENDING',width:2,height:2,gridWidth:2,gridHeight:2,
   uncertaintySha:boundRiskSha,uncertainPixels:2};
  const bound=await request({type:'load',id:6,session:3,context:boundContext,source,scene:boundSceneFile,
   uncertainty:boundRisk,masterReceipt:new Blob([JSON.stringify(riskReceipt)])});
  assert.equal(bound.type,'loaded');assert.equal(bound.binding.kind,'BOUND_DISPLAY');assert.equal(bound.binding.inputApproval,'PENDING');
  assert.equal(boundContext.masterGrid,null);assert.equal(boundContext.masterMetadata.bytes,197_684_640);
  assert.equal(bound.uncertaintyKind,'RECONSTRUCTION_DEPTH_EDGE');assert.equal(bound.uncertaintySha,boundRiskSha);
  assert.ok(bound.projectedUncertainty.some(v=>v===255));assert.equal(bound.projectedProtection,null);
  const boundReceipt=await makeSpatialReceipt(boundContext,bound.binding,bound);
  assert.equal(boundReceipt.reconstructionLineageSha,'d'.repeat(64));assert.equal(boundReceipt.inputApproval,'PENDING');
  assert.equal(boundReceipt.sourceUncertaintySha,boundRiskSha);assert.equal(boundReceipt.uncertaintyKind,'RECONSTRUCTION_DEPTH_EDGE');
  assert.equal(boundReceipt.handoffEligible,false);
  const forged={...riskReceipt,semanticProtectionVerified:true};
  assert.throws(()=>validateReconstructionUncertainty(forged,boundContext,bound.binding,boundScene,
   new Uint8Array([255,0,0,255]),boundRiskSha,boundSceneSha),/LINEAGE_HOLD/);
  const invalid=await request({type:'load',id:7,session:4,context:boundContext,source,scene:boundSceneFile,
   uncertainty:new Blob([Uint8Array.of(255,1,0,255)]),masterReceipt:new Blob([JSON.stringify({...riskReceipt,uncertaintySha:await fileSha256(new Blob([Uint8Array.of(255,1,0,255)]),4)})])});
  assert.equal(invalid.error,'RECONSTRUCTION_UNCERTAINTY_BINARY_HOLD');
 }finally{await worker.terminate();}
});

test('actual worker requires complete revision-bound TIFF bundle, projects independent uncertainty, rejects stale or tampered proof',async()=>{
 const {Worker}=await import('node:worker_threads');
 const url=new URL('../site/spatial/review-worker.mjs',import.meta.url).href;
 const boot=`import {parentPort} from 'node:worker_threads';globalThis.self={postMessage:(data,transfer)=>parentPort.postMessage(data,transfer)};await import(${JSON.stringify(url)});parentPort.on('message',data=>globalThis.self.onmessage({data}));`;
 const worker=new Worker(new URL('data:text/javascript,'+encodeURIComponent(boot)),{type:'module'});
 let id=0,session=0;
 const ask=data=>new Promise((resolve,reject)=>{
  const timeout=setTimeout(()=>reject(Error('worker timeout')),10000);
  worker.once('message',r=>{clearTimeout(timeout);resolve(r)});worker.postMessage({...data,id:++id});
 });
 const json=v=>new Blob([JSON.stringify(v)]);
 try{
  const source=new Blob(['synthetic master bytes']);const masterSha=await fileSha256(source,1024);
  const mask=new Blob([Uint8Array.of(0,255,0,255)]),maskSha=await fileSha256(mask,4);
  const uncertainty=new Blob([Uint8Array.of(255,0,0,0)]),uncertaintySha=await fileSha256(uncertainty,4);
  const q={job_id:'one',source_sha256:a,master_sha256:masterSha,master_bit_depth:16,technical_status:'TECHNICAL_QA_PASS',HDR_applied:false,generative_processing:false,width:2,height:2,master_bytes:source.size};
  const ctx=spatialContext({...data,revision_num:3,technical_qa:q});
  const manifest={schema:'mg4k-source-protection-v1',status:'REVIEW_ONLY_UNVERIFIED',coordinateSpace:'exif-oriented-source-pixels',foreground:255,transportSha:b,sourceSha:masterSha,maskSha,width:2,height:2};
  const proof={schema:'mg4k-master-direct-mask-v1',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,jobId:'one',revision:3,jobSourceSha:a,masterSha,width:2,height:2,maskSha,uncertaintySha,guideSha:a,transportSha:b,foregroundPixels:2,uncertainPixels:1,fullRasterExactReplay:false,method:'DIRECT_GUIDED_MASTER_GRID'};
  const proofFile=json(proof),payload={type:'load',context:ctx,source,scene:json({...scene(masterSha),sourceSize:[2,2]}),mask,manifest:json(manifest),uncertainty,masterReceipt:proofFile};
  const load=(changes={})=>ask({...payload,...changes,session:++session});
  const loaded=await load();assert.equal(loaded.type,'loaded');assert.equal(loaded.binding.kind,'TECH_MASTER');assert.ok(loaded.binding.masterApproved);
  assert.equal(loaded.uncertaintyKind,'DIRECT_CONTOUR');assert.equal(loaded.uncertaintySha,uncertaintySha);
  assert.equal(loaded.masterMaskReceiptSha,await fileSha256(proofFile,16384));
  assert.ok(loaded.projectedUncertainty.some(v=>v===255));assert.ok(loaded.unverifiedMask.every(v=>v===255));
  const rendered=await ask({type:'render',session,pose:{...initialPose(),shift:[1,0]}});
  assert.equal(rendered.type,'rendered');assert.notDeepEqual(rendered.projectedUncertainty,loaded.projectedUncertainty);
  const receipt=await makeSpatialReceipt(ctx,loaded.binding,rendered);
  assert.equal(receipt.schema,'mg4k-spatial-review-receipt-v2');assert.equal(receipt.handoffEligible,false);
  assert.equal(receipt.sourceUncertaintySha,uncertaintySha);assert.equal(receipt.masterMaskReceiptSha,loaded.masterMaskReceiptSha);
  assert.match(receipt.bufferSha.riskCause,/^[a-f0-9]{64}$/);
  assert.equal(Object.values(receipt.nativeDepthSensitivity).reduce((x,y)=>x+y),2);
  assert.deepEqual(receipt.nativeOwnership,rendered.meta.nativeOwnership);
  for(const nativeOwnership of [null,{status:'SIZE_HOLD',collisionLoss:0},
    {...receipt.nativeOwnership,collisionLoss:42},{...receipt.nativeOwnership,contested:99}]){
    await assert.rejects(makeSpatialReceipt(ctx,loaded.binding,{...rendered,meta:{...rendered.meta,nativeOwnership}}),/OWNERSHIP_HOLD/);
  }
  const tampered={...rendered,meta:{...rendered.meta,depthSensitivity:{...rendered.meta.depthSensitivity,unresolved:999}}};
  await assert.rejects(makeSpatialReceipt(ctx,loaded.binding,tampered),/DEPTH_COUNTS_HOLD/);
  const group=receipt.riskBreakdown.projectedProtection;
  assert.equal(group.coverageOnly+group.depthEdgeOnly+group.both,receipt.pixelCounts.protectionRiskOverlap);
  const broken=rendered.riskCause.slice();broken[0]=broken[0]?0:1;
  await assert.rejects(makeSpatialReceipt(ctx,loaded.binding,{...rendered,riskCause:broken}),/RISK_CAUSE_HOLD/);
  assert.ok(receipt.bufferSha.projectedUncertainty);assert.equal(receipt.contextMasterApproved,true);
  await assert.rejects(makeSpatialReceipt({...ctx,revision:4},loaded.binding,rendered),/LINEAGE_HOLD/);
  await assert.rejects(makeSpatialReceipt(ctx,loaded.binding,{...rendered,projectedUncertainty:null}),/BUFFER_HOLD/);
  for(const [changes,error] of [
   [{masterReceipt:null},'MASTER_MASK_BUNDLE_REQUIRED'],
   [{uncertainty:null},'MASTER_MASK_BUNDLE_REQUIRED'],
   [{context:{...ctx,revision:4}},'MASTER_MASK_RECEIPT_LINEAGE_HOLD'],
   [{context:{...ctx,masterGrid:null}},'MASTER_MASK_RECEIPT_LINEAGE_HOLD'],
   [{context:{...ctx,masterGrid:{...ctx.masterGrid,bytes:source.size+1}}},'MASTER_MASK_RECEIPT_LINEAGE_HOLD'],
   [{uncertainty:new Blob([Uint8Array.of(0,0,255,0)])},'MASTER_MASK_RECEIPT_LINEAGE_HOLD'],
   [{masterReceipt:json({...proof,jobId:'other'})},'MASTER_MASK_RECEIPT_LINEAGE_HOLD'],
   [{masterReceipt:json({...proof,jobSourceSha:b})},'MASTER_MASK_RECEIPT_LINEAGE_HOLD'],
   [{masterReceipt:json({...proof,handoffEligible:true})},'MASTER_MASK_RECEIPT_LINEAGE_HOLD'],
   [{masterReceipt:json({...proof,uncertainPixels:3})},'MASTER_MASK_RECEIPT_COUNTS_HOLD']
  ]){
   assert.equal((await load(changes)).error,error);
   assert.equal((await ask({type:'render',session,pose:initialPose()})).error,'SCENE_NOT_LOADED');
  }
  const pixelEdit={schema:'mg4k-sign-pixel-edit-proof-v1',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,scope:'EXPLICIT_NATIVE_PIXELS_ONLY',patchSha:a,baseMaskSha:a,baseUncertaintySha:b,points:2,addedForeground:1,removedForeground:0,clearedUncertainty:1};
  const edited=await load({masterReceipt:json({...proof,explicitPixelEdits:pixelEdit})});
  assert.equal(edited.type,'loaded');assert.equal(edited.binding.status,'REVIEW_ONLY_UNVERIFIED');
  for(const forged of [null,{...pixelEdit,points:0},{...pixelEdit,addedForeground:3},{...pixelEdit,baseMaskSha:maskSha},{...pixelEdit,handoffEligible:true}]){
   assert.equal((await load({masterReceipt:json({...proof,explicitPixelEdits:forged})})).error,'MASTER_MASK_RECEIPT_LINEAGE_HOLD');
  }
  const badBits=new Blob([Uint8Array.of(1,0,0,0)]);
  assert.equal((await load({uncertainty:badBits,masterReceipt:json({...proof,uncertaintySha:await fileSha256(badBits,4)})})).error,'MASTER_MASK_UNCERTAINTY_BINARY_HOLD');
  const overlap=new Blob([Uint8Array.of(0,255,0,0)]),overlapSha=await fileSha256(overlap,4);
  assert.equal((await load({uncertainty:overlap,masterReceipt:json({...proof,uncertaintySha:overlapSha})})).error,'MASTER_MASK_RECEIPT_COUNTS_HOLD');
  const replay={schema:'mg4k-master-mask-replay-v1',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,jobId:'one',revision:3,sourceSha:a,masterSha,sourceMaskSha:a,masterMaskSha:maskSha,uncertaintySha:overlapSha,validSha:b,width:2,height:2,fullRasterExactReplay:true,foregroundPixels:2,uncertainPixels:1,protectedUncertaintyOverlap:1};
  const replayed=await load({uncertainty:overlap,masterReceipt:json(replay)});assert.equal(replayed.type,'loaded');assert.equal(replayed.uncertaintyKind,'TECH_REPLAY_MIXED_OR_PADDING');
  assert.equal((await load({context:spatialContext({...data,revision_num:3,source_sha256:masterSha,technical_master_ready:false})})).error,'MASTER_MASK_ON_ORIGINAL_HOLD');
 }finally{await worker.terminate();}
});

test('source-bound contour proof chains previous edits and fails forged scope/counts/replay',()=>{
 const c='c'.repeat(64),d='d'.repeat(64),e='e'.repeat(64),f='f'.repeat(64);
 const pixels=Uint8Array.from([255,255,255,0,0,0,0,0,0,0,0,0,0,0,0,0]);
 const uncertainty=Uint8Array.from([0,0,0,255,255,255,255,0,0,0,0,0,0,0,0,0]);
 const context={masterGrid:{bytes:100,width:4,height:4},masterSha:b,sourceSha:a,jobId:'one',revision:3};
 const manifest={maskSha:c,transportSha:d},protection={width:4,height:4,sourceSha:b,pixels};
 const edit={schema:'mg4k-sign-pixel-edit-proof-v1',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,scope:'EXPLICIT_NATIVE_PIXELS_ONLY',patchSha:a,baseMaskSha:b,baseUncertaintySha:b,points:2,addedForeground:1,removedForeground:0,clearedUncertainty:1};
 const patch={schema:'mg4k-sign-contour-proof-v1',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,scope:'SOURCE_RGB16_SEEDED_CONTOUR_ONLY',patchSha:a,baseMaskSha:e,baseUncertaintySha:f,maskSha:c,uncertaintySha:d,regionCount:1,scopePixels:8,baseForegroundPixels:2,baseUncertaintyPixels:2,addedForeground:1,removedForeground:0,addedUncertainty:2,clearedUncertainty:0,
  regions:[{id:'star',kind:'star',envelopePixels:8,foregroundPixels:3,uncertaintyPixels:4,explicitNegativeInside:1,positiveSeedCount:3,negativeSeedCount:3}]};
 const proof={schema:'mg4k-master-direct-mask-v1',status:'REVIEW_ONLY_UNVERIFIED',handoffEligible:false,jobId:'one',revision:3,jobSourceSha:a,masterSha:b,width:4,height:4,maskSha:c,uncertaintySha:d,guideSha:a,transportSha:d,foregroundPixels:3,uncertainPixels:4,fullRasterExactReplay:false,method:'DIRECT_GUIDED_MASTER_GRID',explicitPixelEdits:edit,nativeContourPatch:patch};
 const check=p=>validateMasterProtection(p,context,manifest,protection,uncertainty,d,100);
 assert.equal(check(proof).kind,'DIRECT_CONTOUR');
 for(const z of [null,{...patch,scopePixels:17},{...patch,addedForeground:2},{...patch,baseUncertaintySha:d},{...patch,handoffEligible:true},{...patch,regions:[{...patch.regions[0],foregroundPixels:4}]}]){
  assert.throws(()=>check({...proof,nativeContourPatch:z}),/LINEAGE_HOLD/);
 }
 assert.throws(()=>check({...proof,explicitPixelEdits:{...edit,baseMaskSha:e}}),/LINEAGE_HOLD/);
 assert.throws(()=>check({...proof,schema:'mg4k-master-mask-replay-v1',sourceSha:a,masterMaskSha:c,fullRasterExactReplay:true,sourceMaskSha:a,validSha:b,protectedUncertaintyOverlap:0}),/LINEAGE_HOLD/);
});

test('risk counts partition visible contributions and reject unknown codes',()=>{
 const frame={riskCause:Uint8Array.of(0,1,2,3),unknownMask:Uint8Array.of(0,255,255,255)};
 assert.equal(summarizeRisk(frame).projectedProtection,null);
 frame.projectedProtection=Uint8Array.of(255,0,255,255);
 assert.deepEqual(summarizeRisk(frame).projectedProtection,{unflagged:1,coverageOnly:0,depthEdgeOnly:1,both:1});
 frame.riskCause[3]=4;
 assert.throws(()=>summarizeRisk(frame),/RISK_CAUSE_HOLD/);
});


