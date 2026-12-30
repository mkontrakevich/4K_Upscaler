import {fileSha256} from './review-contract.mjs';

const SHA=/^[0-9a-f]{64}$/;
const limits={scene:128*1024*1024,poseReceipt:2*1024*1024,unknownMask:512*512,protectionMask:50_000_000,protectionReceipt:2*1024*1024,uncertainty:50_000_000};
const safeName=(file,fallback)=>String(file?.name||fallback).replace(/[^a-zA-Z0-9._-]/g,'_').slice(0,160);
const descriptor=(prefix,kind,sha,bytes,contentType,ext)=>({key:`${prefix}${kind}-${sha}.${ext}`,sha256:sha,bytes,contentType});

// Produces metadata only. It never uploads, approves or mutates a job.
export async function buildLocalStagingBundle({context,binding,frame,poseReceipt,sceneFile,protectionMaskFile,protectionReceiptFile,uncertaintyFile}){
 const native=context?.masterGrid||context,nativePixels=native?.width*native?.height;
 if(!context||binding?.kind!=='TECH_MASTER'||binding.masterApproved!==true||
   frame?.meta?.status!=='REVIEW_ONLY'||frame.sceneSha!==poseReceipt?.sceneSha||
   poseReceipt?.schema!=='mg4k-spatial-review-receipt-v2'||poseReceipt.status!=='REVIEW_ONLY_UNVERIFIED'||
   poseReceipt.handoffEligible!==false||poseReceipt.jobId!==context.jobId||poseReceipt.revision!==context.revision||
   poseReceipt.jobSourceSha!==context.sourceSha||poseReceipt.contextMasterSha!==context.masterSha||
   poseReceipt.sceneSourceKind!=='TECH_MASTER'||poseReceipt.contextMasterApproved!==true||
   !SHA.test(String(frame.sceneSha||''))||!SHA.test(String(frame.masterMaskReceiptSha||''))||
   !SHA.test(String(frame.uncertaintySha||''))||!sceneFile||!protectionMaskFile||!protectionReceiptFile||!uncertaintyFile||
   !Number.isSafeInteger(nativePixels)||nativePixels<1||nativePixels>limits.protectionMask||protectionMaskFile.size!==nativePixels||
   !(frame.unknownMask instanceof Uint8Array)||!Number.isSafeInteger(poseReceipt.width)||!Number.isSafeInteger(poseReceipt.height)||
   poseReceipt.width<1||poseReceipt.height<1||poseReceipt.width*poseReceipt.height!==frame.unknownMask.length||frame.unknownMask.length>limits.unknownMask||
   !Number.isSafeInteger(poseReceipt.pixelCounts?.unknown)||poseReceipt.pixelCounts.unknown<0)
  throw Error('SPATIAL_STAGING_LINEAGE_HOLD');
 const poseBytes=new TextEncoder().encode(JSON.stringify(poseReceipt));
 if(poseBytes.length<1||poseBytes.length>limits.poseReceipt)throw Error('SPATIAL_STAGING_SIZE_HOLD');
 let unknownCount=0;for(const byte of frame.unknownMask){if(byte===255)unknownCount++;else if(byte!==0)throw Error('SPATIAL_STAGING_UNKNOWN_POLARITY_HOLD')}
 if(unknownCount!==poseReceipt.pixelCounts.unknown)throw Error('SPATIAL_STAGING_UNKNOWN_COUNT_HOLD');
 const [sceneSha,unknownMaskSha,protectionMaskSha,protectionSha,uncertaintySha,poseSha]=await Promise.all([
  fileSha256(sceneFile,limits.scene),fileSha256(new Blob([frame.unknownMask]),limits.unknownMask),
  fileSha256(protectionMaskFile,limits.protectionMask),fileSha256(protectionReceiptFile,limits.protectionReceipt),
  fileSha256(uncertaintyFile,limits.uncertainty),fileSha256(new Blob([poseBytes]),limits.poseReceipt)
 ]);
 if(sceneSha!==frame.sceneSha||unknownMaskSha!==poseReceipt.bufferSha?.unknown||protectionMaskSha!==frame.protectionSha||protectionMaskSha!==poseReceipt.sourceProtectionSha||
   protectionSha!==frame.masterMaskReceiptSha||uncertaintySha!==frame.uncertaintySha)
  throw Error('SPATIAL_STAGING_ARTIFACT_HOLD');
 let protectionReceipt;try{protectionReceipt=JSON.parse(await protectionReceiptFile.text())}catch{throw Error('SPATIAL_STAGING_PROTECTION_HOLD')}
 const direct=protectionReceipt?.schema==='mg4k-master-direct-mask-v1',replay=protectionReceipt?.schema==='mg4k-master-mask-replay-v1';
 const maskField=direct?'maskSha':replay?'masterMaskSha':null;
 if(!maskField||protectionReceipt.status!=='REVIEW_ONLY_UNVERIFIED'||protectionReceipt.handoffEligible!==false||
   protectionReceipt.jobId!==context.jobId||protectionReceipt.revision!==context.revision||protectionReceipt.masterSha!==context.masterSha||
   protectionReceipt[maskField]!==protectionMaskSha||protectionReceipt.uncertaintySha!==uncertaintySha||
   protectionReceipt.width!==native.width||protectionReceipt.height!==native.height||
   !Number.isSafeInteger(protectionReceipt.foregroundPixels)||protectionReceipt.foregroundPixels<0||protectionReceipt.foregroundPixels>nativePixels)
  throw Error('SPATIAL_STAGING_PROTECTION_HOLD');
 if(!Number.isSafeInteger(protectionReceipt.uncertainPixels)||protectionReceipt.uncertainPixels<0||protectionReceipt.uncertainPixels>nativePixels)
  throw Error('SPATIAL_STAGING_PROTECTION_HOLD');
 const [maskBytes,uncertaintyBytes]=await Promise.all([
  protectionMaskFile.arrayBuffer().then(x=>new Uint8Array(x)),uncertaintyFile.arrayBuffer().then(x=>new Uint8Array(x))]);
 if(uncertaintyBytes.length!==nativePixels)throw Error('SPATIAL_STAGING_PROTECTION_HOLD');
 let foreground=0,uncertain=0;
 for(const byte of maskBytes){if(byte===255)foreground++;else if(byte!==0)throw Error('SPATIAL_STAGING_POLARITY_HOLD')}
 for(const byte of uncertaintyBytes){if(byte===255)uncertain++;else if(byte!==0)throw Error('SPATIAL_STAGING_POLARITY_HOLD')}
 if(foreground!==protectionReceipt.foregroundPixels||uncertain!==protectionReceipt.uncertainPixels)
  throw Error('SPATIAL_STAGING_PROTECTION_HOLD');
 const prefix=`tropicana-park/editorial-jobs/${context.jobId}/spatial/artifacts/`;
 const scene=descriptor(prefix,'scene',sceneSha,sceneFile.size,'application/json','json');
 const pose=descriptor(prefix,'pose',poseSha,poseBytes.length,'application/json','json');
 const unknownMask=descriptor(prefix,'unknownMask',unknownMaskSha,frame.unknownMask.length,'application/octet-stream','bin');
 const protectionMask=descriptor(prefix,'protectionMask',protectionMaskSha,protectionMaskFile.size,'application/octet-stream','bin');
 const protection=descriptor(prefix,'protection',protectionSha,protectionReceiptFile.size,'application/json','json');
 const uncertainty=descriptor(prefix,'uncertainty',uncertaintySha,uncertaintyFile.size,'application/octet-stream','bin');
 return {schema:'mg4k-spatial-local-staging-v1',status:'LOCAL_ONLY_NOT_UPLOADED',uploadAuthorized:false,
  approvalRequested:false,handoffEligible:false,jobId:context.jobId,revision:context.revision,
  sourceSha:context.sourceSha,techMasterSha:context.masterSha,masterSha:context.masterSha,
  localFiles:{scene:safeName(sceneFile,'scene.json'),protectionMask:safeName(protectionMaskFile,'protection.bin'),protectionReceipt:safeName(protectionReceiptFile,'protection.json'),
   uncertainty:safeName(uncertaintyFile,'uncertainty.bin'),generatedPoseReceipt:'pose-receipt.generated.json',generatedUnknownMask:'unknown-mask.generated.bin'},
  generated:{poseReceipt,unknownMask:{sha256:unknownMaskSha,bytes:frame.unknownMask.length}},registrationRequest:{schema:'mg4k-spatial-registration-request-v1',scene,
   poseReceipt:pose,unknownMask,protectionMask,protectionReceipt:protection,uncertainty,unknownPixels:poseReceipt.pixelCounts.unknown},
  limitation:'Metadata package only. No bytes uploaded, no approval recorded, no handoff authority.'};
}
