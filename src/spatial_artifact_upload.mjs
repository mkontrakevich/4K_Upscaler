const SHA=/^[0-9a-f]{64}$/;
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const safeInt=(n,min,max)=>Number.isSafeInteger(n)&&n>=min&&n<=max;

export const SPATIAL_UPLOAD_POLICY="EXPLICIT_OPERATOR_ONLY_V1";
export const SPATIAL_UPLOAD_TTL_MS=15*60*1000;
export const SPATIAL_UPLOAD_ARTIFACTS=Object.freeze({
  scene:{field:"scene",contentType:"application/json",max:128*1024*1024,ext:"json"},
  pose:{field:"poseReceipt",contentType:"application/json",max:2*1024*1024,ext:"json"},
  unknownMask:{field:"unknownMask",contentType:"application/octet-stream",max:512*512,ext:"bin"},
  protectionMask:{field:"protectionMask",contentType:"application/octet-stream",max:50_000_000,ext:"bin"},
  protection:{field:"protectionReceipt",contentType:"application/json",max:2*1024*1024,ext:"json"},
  uncertainty:{field:"uncertainty",contentType:"application/octet-stream",max:50_000_000,ext:"bin"}
});

const exactDescriptor=(value,kind,context)=>{
  const spec=SPATIAL_UPLOAD_ARTIFACTS[kind];
  if(!value||!SHA.test(String(value.sha256||""))||!safeInt(value.bytes,1,spec.max)||
    value.contentType!==spec.contentType)return false;
  return value.key===`${context.artifactPrefix}${kind}-${value.sha256}.${spec.ext}`;
};

export function validateSpatialUploadIntentRequest(input,context){
  const bundle=input?.bundle,registration=bundle?.registrationRequest;
  if(input?.schema!=="mg4k-spatial-upload-intent-request-v1"||
    input.explicitPrivateArtifactUploadAuthorized!==true||
    input.scope!=="REVIEW_ARTIFACTS_ONLY"||input.policy!==SPATIAL_UPLOAD_POLICY||
    bundle?.schema!=="mg4k-spatial-local-staging-v1"||bundle.status!=="LOCAL_ONLY_NOT_UPLOADED"||
    bundle.uploadAuthorized!==false||bundle.approvalRequested!==false||bundle.handoffEligible!==false||
    registration?.schema!=="mg4k-spatial-registration-request-v1"||
    bundle.jobId!==context?.jobId||bundle.revision!==context?.revision||
    bundle.sourceSha!==context?.sourceSha||bundle.techMasterSha!==context?.techMasterSha||
    bundle.masterSha!==context?.masterSha||!safeInt(registration?.unknownPixels,0,context?.width*context?.height))return false;
  return Object.keys(SPATIAL_UPLOAD_ARTIFACTS).every(kind=>
    exactDescriptor(registration[SPATIAL_UPLOAD_ARTIFACTS[kind].field],kind,context));
}

export function buildSpatialUploadIntent(input,context,{intentId,tokenSha,createdAt,expiresAt}){
  if(!validateSpatialUploadIntentRequest(input,context)||!UUID.test(String(intentId||""))||
    !SHA.test(String(tokenSha||""))||!Number.isFinite(Date.parse(createdAt))||
    !Number.isFinite(Date.parse(expiresAt))||Date.parse(expiresAt)<=Date.parse(createdAt)||
    Date.parse(expiresAt)-Date.parse(createdAt)>SPATIAL_UPLOAD_TTL_MS)return null;
  const registration=input.bundle.registrationRequest;
  return {schema:"mg4k-spatial-upload-intent-v1",status:"AUTHORIZED_NOT_UPLOADED",
    policy:SPATIAL_UPLOAD_POLICY,scope:"REVIEW_ARTIFACTS_ONLY",uploadAuthorized:true,
    approvalAuthorized:false,handoffAuthorized:false,jobId:context.jobId,revision:context.revision,
    sourceSha:context.sourceSha,techMasterSha:context.techMasterSha,masterSha:context.masterSha,
    intentId,tokenSha,createdAt,expiresAt,registrationRequest:registration};
}

export function spatialUploadDescriptor(intent,kind,context,now){
  const spec=SPATIAL_UPLOAD_ARTIFACTS[kind],registration=intent?.registrationRequest;
  if(!spec||intent?.schema!=="mg4k-spatial-upload-intent-v1"||intent.status!=="AUTHORIZED_NOT_UPLOADED"||
    intent.policy!==SPATIAL_UPLOAD_POLICY||intent.scope!=="REVIEW_ARTIFACTS_ONLY"||
    intent.uploadAuthorized!==true||intent.approvalAuthorized!==false||intent.handoffAuthorized!==false||
    intent.jobId!==context?.jobId||intent.revision!==context?.revision||intent.sourceSha!==context?.sourceSha||
    intent.techMasterSha!==context?.techMasterSha||intent.masterSha!==context?.masterSha||
    !UUID.test(String(intent.intentId||""))||!SHA.test(String(intent.tokenSha||""))||
    !Number.isFinite(Date.parse(intent.expiresAt))||Date.parse(now)>Date.parse(intent.expiresAt))return null;
  const descriptor=registration?.[spec.field];
  return exactDescriptor(descriptor,kind,context)?descriptor:null;
}

export function constantTimeHexEqual(a,b){
  if(!SHA.test(String(a||""))||!SHA.test(String(b||"")))return false;
  let diff=0;for(let i=0;i<64;i++)diff|=a.charCodeAt(i)^b.charCodeAt(i);
  return diff===0;
}
