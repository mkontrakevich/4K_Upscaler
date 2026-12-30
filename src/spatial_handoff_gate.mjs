const SHA=/^[0-9a-f]{64}$/;
const same=(a,b)=>typeof a==="string"&&a===b&&SHA.test(a);

// Browser review receipts are deliberately non-authoritative.  This gate only
// accepts a separate, durable server approval which is bound to the exact
// TECH revision and to the reviewed scene/pose/protection artifacts.
export function spatialHandoffGate({job,tech,decision,output,candidate,candidateRecordSha,approval}){
 if(!candidate)return {required:false,allowed:true,code:null};
 const hold=code=>({required:true,allowed:false,code});
 if(candidate.schema!=="mg4k-spatial-candidate-v1"||candidate.status!=="REVIEW_ONLY_UNVERIFIED"||
   candidate.handoffEligible!==false||candidate.jobId!==job?.job_id||candidate.revision!==job?.revision_num||
   !same(candidate.sourceSha,job?.source_sha256)||!same(candidate.techMasterSha,tech?.master_sha256)||
   !same(candidate.masterSha,output?.master_sha256)||!SHA.test(String(candidate.sceneSha||""))||
   !SHA.test(String(candidate.poseReceiptSha||""))||!SHA.test(String(candidate.unknownMaskSha||""))||!SHA.test(String(candidate.protectionReceiptSha||""))||
   !SHA.test(String(candidate.protectionMaskSha||""))||
   !SHA.test(String(candidate.uncertaintySha||""))||candidate.hiddenGeometryVerified!==false||
   candidate.metricScaleVerified!==false||candidate.opticsVerified!==false)
  return hold("SPATIAL_CANDIDATE_LINEAGE_HOLD");
 if(decision?.decision!=="APPROVED"||!same(decision.source_sha256,job.source_sha256)||
   !same(decision.master_sha256,output.master_sha256))return hold("SPATIAL_TECH_APPROVAL_HOLD");
 if(!SHA.test(String(candidateRecordSha||""))||approval?.candidateSha!==candidateRecordSha||
   approval?.schema!=="mg4k-spatial-server-approval-v1"||approval.status!=="APPROVED"||
   approval.handoffEligible!==true||approval.identityVerified!==true||approval.jobId!==job.job_id||
   approval.revision!==job.revision_num||!same(approval.sourceSha,candidate.sourceSha)||
   !same(approval.techMasterSha,candidate.techMasterSha)||!same(approval.masterSha,candidate.masterSha)||!same(approval.sceneSha,candidate.sceneSha)||
   !same(approval.poseReceiptSha,candidate.poseReceiptSha)||
   !same(approval.unknownMaskSha,candidate.unknownMaskSha)||
   !same(approval.protectionMaskSha,candidate.protectionMaskSha)||
   !same(approval.protectionReceiptSha,candidate.protectionReceiptSha)||
   !same(approval.uncertaintySha,candidate.uncertaintySha)||
   approval.semanticProtectionVerified!==true||approval.visibleContourCoverageVerified!==true||
   approval.backgroundExclusionVerified!==true||approval.unknownPixelsPolicy!=="RETAIN_UNVERIFIED"||
   approval.hiddenGeometryVerified!==false||typeof approval.approvedAt!=="string"||
   !Number.isSafeInteger(approval.unknownPixels)||approval.unknownPixels<0)
  return hold("SPATIAL_MANUAL_APPROVAL_HOLD");
 return {required:true,allowed:true,code:null,approval};
}
