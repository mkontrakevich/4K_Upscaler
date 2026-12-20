const SHA=/^[0-9a-f]{64}$/;
const safeInt=(n,min,max)=>Number.isSafeInteger(n)&&n>=min&&n<=max;
const DESCRIPTORS=Object.freeze({
 scene:{field:"scene",contentType:"application/json",max:128*1024*1024},
 pose:{field:"poseReceipt",contentType:"application/json",max:2*1024*1024},
 protection:{field:"protectionReceipt",contentType:"application/json",max:2*1024*1024},
 uncertainty:{field:"uncertainty",contentType:"application/octet-stream",max:50_000_000}
});

export function validateSpatialArtifactHeads(input,heads,context){
 if(input?.schema!=="mg4k-spatial-registration-request-v1"||!SHA.test(String(context?.sourceSha||""))||
   !SHA.test(String(context?.techMasterSha||""))||!SHA.test(String(context?.masterSha||""))||!safeInt(context?.revision,1,1_000_000)||
   !safeInt(context?.width,1,100_000)||!safeInt(context?.height,1,100_000)||
   !safeInt(input?.unknownPixels,0,context.width*context.height))return false;
 for(const [name,d] of Object.entries(DESCRIPTORS)){
  const wanted=input[d.field],head=heads?.[name];
  if(!wanted||!head||typeof wanted.key!=="string"||!wanted.key.startsWith(context.artifactPrefix)||
    wanted.key.includes("..")||!SHA.test(String(wanted.sha256||""))||
    !safeInt(wanted.bytes,1,d.max)||wanted.contentType!==d.contentType||head.size!==wanted.bytes||
    head.httpMetadata?.contentType!==d.contentType||head.nativeSha256!==wanted.sha256||head.customMetadata?.sha256!==wanted.sha256||
    head.customMetadata?.job_id!==context.jobId||Number(head.customMetadata?.revision)!==context.revision||
    head.customMetadata?.source_sha256!==context.sourceSha||head.customMetadata?.tech_master_sha256!==context.techMasterSha||
    head.customMetadata?.master_sha256!==context.masterSha)
   return false;
 }
 return true;
}

export function buildSpatialCandidate(input,context,at){
 return {schema:"mg4k-spatial-candidate-v1",status:"REVIEW_ONLY_UNVERIFIED",handoffEligible:false,
  jobId:context.jobId,revision:context.revision,sourceSha:context.sourceSha,
  techMasterSha:context.techMasterSha,masterSha:context.masterSha,
  sceneSha:input.scene.sha256,poseReceiptSha:input.poseReceipt.sha256,
  protectionReceiptSha:input.protectionReceipt.sha256,uncertaintySha:input.uncertainty.sha256,
  artifacts:{scene:input.scene.key,poseReceipt:input.poseReceipt.key,
   protectionReceipt:input.protectionReceipt.key,uncertainty:input.uncertainty.key},
  unknownPixels:input.unknownPixels,hiddenGeometryVerified:false,metricScaleVerified:false,
  opticsVerified:false,registeredAt:at};
}

export function buildSpatialApproval(input,candidate,context,at){
 const checks=input?.checks;
 if(input?.schema!=="mg4k-spatial-approval-request-v1"||!SHA.test(String(input?.candidateSha||""))||
   input.candidateSha!==context.candidateSha||candidate?.schema!=="mg4k-spatial-candidate-v1"||
   candidate.jobId!==context.jobId||candidate.revision!==context.revision||
   candidate.sourceSha!==context.sourceSha||candidate.techMasterSha!==context.techMasterSha||candidate.masterSha!==context.masterSha||
   input.unknownPixels!==candidate.unknownPixels||
   !["semanticProtectionVerified","visibleContourCoverageVerified","backgroundExclusionVerified",
     "unknownPixelsRetained","hiddenGeometryNotClaimed"].every(k=>checks?.[k]===true))return null;
 return {schema:"mg4k-spatial-server-approval-v1",status:"APPROVED",handoffEligible:true,
  identityVerified:true,identityMethod:"AUTHENTICATED_EDITORIAL_SESSION",reviewerSessionSha:context.reviewerSessionSha,
  candidateSha:context.candidateSha,jobId:context.jobId,revision:context.revision,
  sourceSha:context.sourceSha,techMasterSha:context.techMasterSha,masterSha:context.masterSha,sceneSha:candidate.sceneSha,
  poseReceiptSha:candidate.poseReceiptSha,protectionReceiptSha:candidate.protectionReceiptSha,
  uncertaintySha:candidate.uncertaintySha,semanticProtectionVerified:true,
  visibleContourCoverageVerified:true,backgroundExclusionVerified:true,
  unknownPixelsPolicy:"RETAIN_UNVERIFIED",unknownPixels:candidate.unknownPixels,
  hiddenGeometryVerified:false,approvedAt:at};
}
