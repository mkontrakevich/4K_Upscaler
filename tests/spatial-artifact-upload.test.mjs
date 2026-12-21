import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {SPATIAL_UPLOAD_POLICY,validateSpatialUploadIntentRequest,buildSpatialUploadIntent,spatialUploadDescriptor,constantTimeHexEqual} from '../src/spatial_artifact_upload.mjs';

const a='a'.repeat(64),b='b'.repeat(64),c='c'.repeat(64),d='d'.repeat(64),e='e'.repeat(64),f='f'.repeat(64),g='1'.repeat(64);
const id='123e4567-e89b-42d3-a456-426614174000';
const context={jobId:id,revision:3,sourceSha:a,techMasterSha:b,masterSha:c,width:200,height:100,
 artifactPrefix:`tropicana-park/editorial-jobs/${id}/spatial/artifacts/`};
const artifact=(kind,sha,bytes,type,ext)=>({key:`${context.artifactPrefix}${kind}-${sha}.${ext}`,sha256:sha,bytes,contentType:type});
const registration={schema:'mg4k-spatial-registration-request-v1',scene:artifact('scene',d,1000,'application/json','json'),
 poseReceipt:artifact('pose',e,500,'application/json','json'),protectionReceipt:artifact('protection',f,600,'application/json','json'),
 unknownMask:artifact('unknownMask',g,20000,'application/octet-stream','bin'),
 protectionMask:artifact('protectionMask',b,20000,'application/octet-stream','bin'),
 uncertainty:artifact('uncertainty',a,20000,'application/octet-stream','bin'),unknownPixels:700};
const bundle={schema:'mg4k-spatial-local-staging-v1',status:'LOCAL_ONLY_NOT_UPLOADED',uploadAuthorized:false,
 approvalRequested:false,handoffEligible:false,jobId:id,revision:3,sourceSha:a,techMasterSha:b,masterSha:c,registrationRequest:registration};
const request={schema:'mg4k-spatial-upload-intent-request-v1',policy:SPATIAL_UPLOAD_POLICY,scope:'REVIEW_ARTIFACTS_ONLY',
 explicitPrivateArtifactUploadAuthorized:true,bundle};

test('explicit intent binds the unchanged local-only bundle and grants upload only',()=>{
 assert.equal(validateSpatialUploadIntentRequest(request,context),true);
 const intent=buildSpatialUploadIntent(request,context,{intentId:id,tokenSha:f,createdAt:'2026-12-20T20:00:00.000Z',expiresAt:'2026-12-20T20:15:00.000Z'});
 assert.equal(intent.status,'AUTHORIZED_NOT_UPLOADED');assert.equal(intent.uploadAuthorized,true);
 assert.equal(intent.approvalAuthorized,false);assert.equal(intent.handoffAuthorized,false);
 assert.deepEqual(spatialUploadDescriptor(intent,'scene',context,'2026-12-20T20:10:00.000Z'),registration.scene);
 assert.equal(spatialUploadDescriptor(intent,'scene',context,'2026-12-20T20:15:00.001Z'),null);
});

test('implicit, stale or rewritten upload authority fails closed',()=>{
 for(const bad of [
  {...request,explicitPrivateArtifactUploadAuthorized:false},
  {...request,bundle:{...bundle,uploadAuthorized:true}},
  {...request,bundle:{...bundle,masterSha:d}},
  {...request,bundle:{...bundle,registrationRequest:{...registration,scene:{...registration.scene,key:registration.scene.key+'x'}}}}
 ])assert.equal(validateSpatialUploadIntentRequest(bad,context),false);
 const intent=buildSpatialUploadIntent(request,context,{intentId:id,tokenSha:f,createdAt:'2026-12-20T20:00:00.000Z',expiresAt:'2026-12-20T20:15:00.000Z'});
 assert.equal(spatialUploadDescriptor({...intent,approvalAuthorized:true},'scene',context,'2026-12-20T20:01:00.000Z'),null);
 assert.equal(spatialUploadDescriptor(intent,'scene',{...context,revision:4},'2026-12-20T20:01:00.000Z'),null);
});

test('fixed-size token digest comparison rejects malformed and changed values',()=>{
 assert.equal(constantTimeHexEqual(a,a),true);assert.equal(constantTimeHexEqual(a,b),false);
 assert.equal(constantTimeHexEqual(a,'short'),false);
});

test('Worker route remains feature-disabled, session-bound and streams directly to private R2',()=>{
 const source=readFileSync(new URL('../src/editorial_jobs.js',import.meta.url),'utf8');
 const intent=source.indexOf('path==="/api/editorial/job/spatial-upload-intent"');
 const upload=source.indexOf('path==="/api/editorial/job/spatial-artifact"');
 const register=source.indexOf('path==="/api/editorial/job/spatial-candidate"');
 assert.ok(intent>0&&upload>intent&&register>upload);
 const section=source.slice(intent,register);
 assert.match(section,/env\.SPATIAL_UPLOAD_POLICY!==SPATIAL_UPLOAD_POLICY/);
 assert.match(section,/owner\.auth_mode!=="SESSION"/);
 assert.match(section,/validateSpatialUploadIntentRequest\(input,context\)/);
 assert.match(section,/TROPICANA_EDITORIAL_R2\.put\(descriptor\.key,request\.body/);
 assert.doesNotMatch(section,/request\.(arrayBuffer|blob|text)\s*\(/);
 assert.match(section,/approval_authorized:false,handoff_authorized:false/);
});
