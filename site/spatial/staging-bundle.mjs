import {fileSha256} from './review-contract.mjs';

const SHA=/^[0-9a-f]{64}$/;
const limits={scene:128*1024*1024,poseReceipt:2*1024*1024,protectionReceipt:2*1024*1024,uncertainty:50_000_000};
const safeName=(file,fallback)=>String(file?.name||fallback).replace(/[^a-zA-Z0-9._-]/g,'_').slice(0,160);
const descriptor=(prefix,kind,sha,bytes,contentType,ext)=>({key:`${prefix}${kind}-${sha}.${ext}`,sha256:sha,bytes,contentType});

// Produces metadata only. It never uploads, approves or mutates a job.
export async function buildLocalStagingBundle({context,binding,frame,poseReceipt,sceneFile,protectionReceiptFile,uncertaintyFile}){
 if(!context||binding?.kind!=='TECH_MASTER'||binding.masterApproved!==true||
   frame?.meta?.status!=='REVIEW_ONLY'||frame.sceneSha!==poseReceipt?.sceneSha||
   poseReceipt?.schema!=='mg4k-spatial-review-receipt-v2'||poseReceipt.status!=='REVIEW_ONLY_UNVERIFIED'||
   poseReceipt.handoffEligible!==false||poseReceipt.jobId!==context.jobId||poseReceipt.revision!==context.revision||
   poseReceipt.jobSourceSha!==context.sourceSha||poseReceipt.contextMasterSha!==context.masterSha||
   poseReceipt.sceneSourceKind!=='TECH_MASTER'||poseReceipt.contextMasterApproved!==true||
   !SHA.test(String(frame.sceneSha||''))||!SHA.test(String(frame.masterMaskReceiptSha||''))||
   !SHA.test(String(frame.uncertaintySha||''))||!sceneFile||!protectionReceiptFile||!uncertaintyFile||
   !Number.isSafeInteger(poseReceipt.pixelCounts?.unknown)||poseReceipt.pixelCounts.unknown<0)
  throw Error('SPATIAL_STAGING_LINEAGE_HOLD');
 const poseBytes=new TextEncoder().encode(JSON.stringify(poseReceipt));
 if(poseBytes.length<1||poseBytes.length>limits.poseReceipt)throw Error('SPATIAL_STAGING_SIZE_HOLD');
 const [sceneSha,protectionSha,uncertaintySha,poseSha]=await Promise.all([
  fileSha256(sceneFile,limits.scene),fileSha256(protectionReceiptFile,limits.protectionReceipt),
  fileSha256(uncertaintyFile,limits.uncertainty),fileSha256(new Blob([poseBytes]),limits.poseReceipt)
 ]);
 if(sceneSha!==frame.sceneSha||protectionSha!==frame.masterMaskReceiptSha||uncertaintySha!==frame.uncertaintySha)
  throw Error('SPATIAL_STAGING_ARTIFACT_HOLD');
 const prefix=`tropicana-park/editorial-jobs/${context.jobId}/spatial/artifacts/`;
 const scene=descriptor(prefix,'scene',sceneSha,sceneFile.size,'application/json','json');
 const pose=descriptor(prefix,'pose',poseSha,poseBytes.length,'application/json','json');
 const protection=descriptor(prefix,'protection',protectionSha,protectionReceiptFile.size,'application/json','json');
 const uncertainty=descriptor(prefix,'uncertainty',uncertaintySha,uncertaintyFile.size,'application/octet-stream','bin');
 return {schema:'mg4k-spatial-local-staging-v1',status:'LOCAL_ONLY_NOT_UPLOADED',uploadAuthorized:false,
  approvalRequested:false,handoffEligible:false,jobId:context.jobId,revision:context.revision,
  sourceSha:context.sourceSha,techMasterSha:context.masterSha,masterSha:context.masterSha,
  localFiles:{scene:safeName(sceneFile,'scene.json'),protectionReceipt:safeName(protectionReceiptFile,'protection.json'),
   uncertainty:safeName(uncertaintyFile,'uncertainty.bin'),generatedPoseReceipt:'pose-receipt.generated.json'},
  generated:{poseReceipt},registrationRequest:{schema:'mg4k-spatial-registration-request-v1',scene,
   poseReceipt:pose,protectionReceipt:protection,uncertainty,unknownPixels:poseReceipt.pixelCounts.unknown},
  limitation:'Metadata package only. No bytes uploaded, no approval recorded, no handoff authority.'};
}
