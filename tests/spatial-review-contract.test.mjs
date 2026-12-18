import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {spatialContext,contextKey,validateSceneSource,validateProtection,fileSha256,initialPose,makeSpatialReceipt} from '../site/spatial/review-contract.mjs';
import {renderGaussianScene} from '../src/gaussian_renderer.mjs';
const a='a'.repeat(64),b='b'.repeat(64);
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
 assert.doesNotMatch(panel+worker,/\bfetch\s*\(|XMLHttpRequest|sendBeacon|\/job\//);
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
 }finally{await worker.terminate();}
});
