const SHA=/^[0-9a-f]{64}$/;
const safeInt=(n,min,max)=>Number.isSafeInteger(n)&&n>=min&&n<=max;
const DESCRIPTORS=Object.freeze({
 scene:{field:"scene",contentType:"application/json",max:128*1024*1024},
 pose:{field:"poseReceipt",contentType:"application/json",max:2*1024*1024},
 unknownMask:{field:"unknownMask",contentType:"application/octet-stream",max:512*512},
 protectionMask:{field:"protectionMask",contentType:"application/octet-stream",max:50_000_000},
 protection:{field:"protectionReceipt",contentType:"application/json",max:2*1024*1024},
 uncertainty:{field:"uncertainty",contentType:"application/octet-stream",max:50_000_000}
});
const plainObject=x=>!!x&&typeof x==="object"&&!Array.isArray(x);
const falseOrAbsent=(x,k)=>x[k]===undefined||x[k]===false;
const boundedCount=(n,max)=>safeInt(n,0,max);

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

// Registration is not allowed to trust transport metadata alone. These two
// small JSON receipts are parsed server-side and must describe the exact
// staged scene, native TECH master protection and uncertainty bytes. The
// Gaussian scene itself can be 128 MiB and is deliberately never buffered by
// this transaction; its content hash is bound through the pose receipt.
export function validateSpatialReceiptSemantics(input,receipts,context){
 const pose=receipts?.pose,protection=receipts?.protection,max=context?.width*context?.height;
 if(!plainObject(pose)||!plainObject(protection)||!safeInt(max,1,10_000_000_000)||
   pose.schema!=="mg4k-spatial-review-receipt-v2"||pose.status!=="REVIEW_ONLY_UNVERIFIED"||
   pose.handoffEligible!==false||pose.metricScaleVerified!==false||pose.opticsVerified!==false||
   !falseOrAbsent(pose,"hiddenGeometryVerified")||pose.jobId!==context.jobId||pose.revision!==context.revision||
   pose.jobSourceSha!==context.sourceSha||pose.contextMasterSha!==context.masterSha||
   pose.sceneSourceKind!=="TECH_MASTER"||pose.sceneSourceSha!==context.masterSha||
   pose.contextMasterApproved!==true||pose.sceneSha!==input.scene.sha256||
   !safeInt(pose.width,1,512)||!safeInt(pose.height,1,512)||pose.pixelCounts?.total!==pose.width*pose.height||
   input.unknownMask.bytes!==pose.width*pose.height||pose.bufferSha?.unknown!==input.unknownMask.sha256||
   pose.sourceProtectionSha!==input.protectionMask.sha256||
   pose.masterMaskReceiptSha!==input.protectionReceipt.sha256||
   pose.sourceUncertaintySha!==input.uncertainty.sha256||
   !boundedCount(pose.pixelCounts?.unknown,max)||pose.pixelCounts.unknown!==input.unknownPixels)
  return false;
 const common=protection.status==="REVIEW_ONLY_UNVERIFIED"&&protection.handoffEligible===false&&
   protection.jobId===context.jobId&&protection.revision===context.revision&&
   protection.masterSha===context.masterSha&&protection.width===context.width&&protection.height===context.height&&
   protection.uncertaintySha===input.uncertainty.sha256&&falseOrAbsent(protection,"hiddenGeometryVerified")&&
   falseOrAbsent(protection,"metricScaleVerified")&&falseOrAbsent(protection,"opticsVerified")&&
   boundedCount(protection.foregroundPixels,max)&&boundedCount(protection.uncertainPixels,max);
 if(!common)return false;
 if(protection.schema==="mg4k-master-direct-mask-v1"){
  return protection.jobSourceSha===context.sourceSha&&protection.maskSha===input.protectionMask.sha256&&protection.maskSha===pose.sourceProtectionSha&&
   SHA.test(String(protection.maskSha||""))&&pose.uncertaintyKind==="DIRECT_CONTOUR"&&
   protection.method==="DIRECT_GUIDED_MASTER_GRID"&&protection.fullRasterExactReplay===false;
 }
 if(protection.schema==="mg4k-master-mask-replay-v1"){
  return protection.sourceSha===context.sourceSha&&protection.masterMaskSha===input.protectionMask.sha256&&protection.masterMaskSha===pose.sourceProtectionSha&&
   SHA.test(String(protection.masterMaskSha||""))&&pose.uncertaintyKind==="TECH_REPLAY_MIXED_OR_PADDING"&&
   protection.fullRasterExactReplay===true&&SHA.test(String(protection.sourceMaskSha||""))&&
   SHA.test(String(protection.validSha||""))&&boundedCount(protection.unknownPixels,max)&&
   boundedCount(protection.protectedUncertaintyOverlap,max);
 }
 return false;
}

// Validates the exact native TECH-grid mask without buffering it. Foreground
// polarity is canonical: 255 means protected, 0 means background. Counts are
// checked against the independently parsed receipt before registration.
async function validateNativeBinaryMaskStream(body,expected,claimed){
 if(!safeInt(expected,1,50_000_000)||!safeInt(claimed,0,expected)||!body?.getReader)return false;
 const reader=body.getReader();let total=0,foreground=0,valid=true;
 try{
  while(true){
   const {done,value}=await reader.read();if(done)break;
   const chunk=value instanceof Uint8Array?value:new Uint8Array(value||0);total+=chunk.byteLength;
   if(total>expected){valid=false;break}
   for(const byte of chunk){if(byte===255)foreground++;else if(byte!==0){valid=false;break}}
   if(!valid)break;
  }
 }catch{valid=false}
 if(!valid)try{await reader.cancel()}catch{}
 try{reader.releaseLock()}catch{}
 return valid&&total===expected&&foreground===claimed;
}

export const validateNativeProtectionMaskStream=(body,context,protection)=>
 validateNativeBinaryMaskStream(body,context?.width*context?.height,protection?.foregroundPixels);
export const validateNativeUncertaintyMaskStream=(body,context,protection)=>
 validateNativeBinaryMaskStream(body,context?.width*context?.height,protection?.uncertainPixels);
export const validatePoseUnknownMaskStream=(body,pose)=>
 validateNativeBinaryMaskStream(body,pose?.width*pose?.height,pose?.pixelCounts?.unknown);

export function buildSpatialCandidate(input,context,at){
 return {schema:"mg4k-spatial-candidate-v1",status:"REVIEW_ONLY_UNVERIFIED",handoffEligible:false,
  jobId:context.jobId,revision:context.revision,sourceSha:context.sourceSha,
  techMasterSha:context.techMasterSha,masterSha:context.masterSha,
  sceneSha:input.scene.sha256,poseReceiptSha:input.poseReceipt.sha256,unknownMaskSha:input.unknownMask.sha256,
  protectionMaskSha:input.protectionMask.sha256,protectionReceiptSha:input.protectionReceipt.sha256,uncertaintySha:input.uncertainty.sha256,
  artifacts:{scene:input.scene.key,poseReceipt:input.poseReceipt.key,unknownMask:input.unknownMask.key,
   protectionMask:input.protectionMask.key,protectionReceipt:input.protectionReceipt.key,uncertainty:input.uncertainty.key},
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
  poseReceiptSha:candidate.poseReceiptSha,unknownMaskSha:candidate.unknownMaskSha,protectionMaskSha:candidate.protectionMaskSha,protectionReceiptSha:candidate.protectionReceiptSha,
  uncertaintySha:candidate.uncertaintySha,semanticProtectionVerified:true,
  visibleContourCoverageVerified:true,backgroundExclusionVerified:true,
  unknownPixelsPolicy:"RETAIN_UNVERIFIED",unknownPixels:candidate.unknownPixels,
  hiddenGeometryVerified:false,approvedAt:at};
}
