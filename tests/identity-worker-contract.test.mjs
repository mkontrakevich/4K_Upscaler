import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const worker=readFileSync(new URL('../src/worker.js',import.meta.url),'utf8');
const service=readFileSync(new URL('../cloud_processor_service.py',import.meta.url),'utf8');
const start=worker.indexOf('function identityTrialProofValid(');
const end=worker.indexOf('\n}',start)+2;
assert.ok(start>=0&&end>start);
const proofValid=Function(worker.slice(start,end)+';return identityTrialProofValid;')();
const source='a'.repeat(64),result='b'.repeat(64);
const proof={version:1,method:'source_core_bicubic_feather',source_core_exact:true,lossless_png_verified:true,scene_camera_check_passed:true,human_visual_qa_required:true,automatic_acceptance_allowed:false,detector_completeness_verified:false,face_identity_independently_verified:false,face_proposals:2,matched_face_proposals:2,min_box_iou:.8,source_sha256:source,result_sha256:result};
const validation={passed:true,decision:'IDENTITY_SOURCE_CORE_REVIEW',identity_lock:proof};
test('proof rejects changed bytes, missing or misleading evidence',()=>{
 assert.equal(proofValid(validation,source,result),true);
 assert.equal(proofValid(validation,source,'c'.repeat(64)),false);
 for(const override of [{source_core_exact:false},{automatic_acceptance_allowed:true},{detector_completeness_verified:true},{face_proposals:5},{matched_face_proposals:1},{min_box_iou:.5},{face_identity_independently_verified:true}]){
  assert.equal(proofValid({...validation,identity_lock:{...proof,...override}},source,result),false);
 }
});
test('intake and persistence retain explicit trial guard',()=>{
 for(const token of ['delete locks.identity_engine_trial','identity_engine_trial_disabled','identity_engine_trial_incompatible_mode','identity_result_requires_verified_push','identity_explicit_approval_required','identity_review_proof_required']) assert.ok(worker.includes(token),token);
 for(const token of ['env.pop("MG4K_IDENTITY_ENGINE_EXPERIMENTAL", None)','recover_review_candidate(source_path,candidate,protected,validation)','or identity_trial:','env["MG4K_SINGLE_PAID_ATTEMPT"] = "1"']) assert.ok(service.includes(token),token);
});
