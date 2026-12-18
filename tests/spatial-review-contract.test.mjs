import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {spatialContext,contextKey,validateSceneSource,validateProtection,fileSha256,initialPose} from '../site/spatial/review-contract.mjs';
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
 const pixels=Uint8Array.of(0,255,0,255),hash=await fileSha256(new Blob([pixels]),4),manifest={sourceSha:a,maskSha:hash,width:2,height:2};
 const p=validateProtection(manifest,pixels,hash,a); assert.equal(p.pixels[1],255);
 assert.throws(()=>validateProtection(manifest,pixels,hash,b),/LINEAGE_HOLD/);
 assert.throws(()=>validateProtection(manifest,pixels,b,a),/LINEAGE_HOLD/);
 assert.throws(()=>validateProtection(manifest,Uint8Array.of(0,1,0,1),hash,a),/LINEAGE_HOLD/);
 const r=renderGaussianScene(scene(),{...initialPose(),sourceProtection:p});
 assert.ok(r.projectedProtection.some(x=>x===255));assert.ok(r.unverifiedMask.every(x=>x===255));assert.equal(r.status,'REVIEW_ONLY');
});
test('TECH UI uses a local-only worker and cannot approve/submit from settings',()=>{
 const html=readFileSync(new URL('../site/editorial-photo.html',import.meta.url),'utf8'),panel=readFileSync(new URL('../site/spatial/review-panel.mjs',import.meta.url),'utf8'),worker=readFileSync(new URL('../site/spatial/review-worker.mjs',import.meta.url),'utf8');
 assert.match(html,/photo\.after\(e\("spatial-review"\)\)/);assert.match(html,/mg4k-spatial-context/);
 assert.match(html,/type="module" src="\/spatial\/review-panel\.mjs"/);
 assert.doesNotMatch(panel+worker,/\bfetch\s*\(|XMLHttpRequest|sendBeacon|\/job\//);
 assert.match(panel,/worker\?\.terminate\(\)/);assert.match(panel,/active!==session/);
});
