// Local diagnostic session. Never a source of approval, billing or handoff.
const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
export function spatialContext(data){
 if(!data||typeof data.job_id!=="string"||!data.job_id||!sha(data.source_sha256))return null;
 const revision=Number(data.revision_num||1);if(!Number.isInteger(revision)||revision<1)return null;
 const masterSha=data.technical_master_ready===true&&sha(data.technical_qa?.master_sha256)?data.technical_qa.master_sha256:null;
 return {jobId:data.job_id,revision,sourceSha:data.source_sha256,masterSha,
  masterApproved:!!masterSha&&data.approval?.decision==="APPROVED"};
}
export const contextKey=c=>c?JSON.stringify([c.jobId,c.revision,c.sourceSha,c.masterSha,c.masterApproved]):"";
export const MAX_SOURCE_BYTES=128*1024*1024,MAX_SCENE_BYTES=96*1024*1024;
export async function fileSha256(file,max){
 if(!file||!Number.isInteger(file.size)||file.size<1||file.size>max)throw Error("FILE_SIZE_HOLD");
 return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",await file.arrayBuffer())),b=>b.toString(16).padStart(2,"0")).join("");
}
export function validateSceneSource(scene,sourceSha,context){
 if(!context||!sha(sourceSha)||scene?.sourceSha!==sourceSha)throw Error("SCENE_SOURCE_MISMATCH");
 const kind=sourceSha===context.masterSha?"TECH_MASTER":sourceSha===context.sourceSha?"ORIGINAL":null;
 if(!kind)throw Error("ACTIVE_REVISION_SOURCE_MISMATCH");
 if(scene.schema!=="mg4k-gaussian-visible-v1"||scene.status!=="REVIEW_ONLY"||scene.metricScaleVerified!==false||scene.opticsVerified!==false||
  scene.model?.id!=="depth-anything/Depth-Anything-V2-Small-hf"||scene.model?.revision!=="5426e4f0f36572d16453bbda7a8389317b1bef99"||
  scene.model?.weightsSha!=="3152477ce0d8d6978d76b995120de97cb5b928701fd0f817769f59e249a16b70"||scene.model?.license!=="Apache-2.0")throw Error("SCENE_SCHEMA_OR_MODEL_HOLD");
 const {width:w,height:h,intrinsics:k,splats}=scene;
 if(![w,h].every(x=>Number.isInteger(x)&&x>=2&&x<=512)||!Array.isArray(splats)||splats.length!==w*h||
  ![k?.fx,k?.fy,k?.cx,k?.cy].every(Number.isFinite)||k.fx<=0||k.fy<=0)throw Error("SCENE_GRID_HOLD");
 // The offline producer emits one visible Gaussian per actual grid sample.
 // Verify bijective source mapping and reprojection; metadata is not model attestation.
 const occupied=new Uint8Array(w*h);
 for(const g of splats){
  const [x,y]=g.sourcePixel||[],[X,Y,Z]=g.mean||[];
  if(![x,y].every(Number.isInteger)||x<0||x>=w||y<0||y>=h||occupied[y*w+x]||![X,Y,Z].every(Number.isFinite)||Z<=0||
     Math.abs(k.fx*X/Z+k.cx-x)>1e-4||Math.abs(k.fy*Y/Z+k.cy-y)>1e-4)throw Error("SCENE_SOURCE_SAMPLE_HOLD");
  occupied[y*w+x]=1;
 }
 return {kind,status:"REVIEW_ONLY_UNVERIFIED",masterApproved:kind==="TECH_MASTER"&&context.masterApproved};
}
export function validateProtection(manifest,bytes,actualSha,sourceSha,sourceSize){
 if(manifest?.schema!=="mg4k-source-protection-v1"||manifest.status!=="REVIEW_ONLY_UNVERIFIED"||
   manifest.coordinateSpace!=="exif-oriented-source-pixels"||manifest.foreground!==255||!sha(manifest.transportSha)||
   !Array.isArray(sourceSize)||sourceSize.length!==2||sourceSize[0]!==manifest.width||sourceSize[1]!==manifest.height||
   manifest.sourceSha!==sourceSha||!sha(actualSha)||manifest.maskSha!==actualSha||
   ![manifest.width,manifest.height].every(x=>Number.isInteger(x)&&x>0)||manifest.width*manifest.height!==bytes.length||
   bytes.length>50_000_000||!(bytes instanceof Uint8Array)||!bytes.every(x=>x===0||x===255))throw Error("PROTECTION_LINEAGE_HOLD");
 return {sourceSha,width:manifest.width,height:manifest.height,pixels:bytes};
}
export const initialPose=()=>({yaw:0,pitch:0,roll:0,pivot:[0,0,0],translation:[0,0,0],shift:[0,0],focalScale:1});

// A replayable local QA receipt. It documents the rendered pose, not technical
// approval. Hashes refer to the raw four/eight-bit buffers before display tint.
export async function makeSpatialReceipt(context,binding,frame){
 const m=frame?.meta;
 if(!context||binding?.status!=="REVIEW_ONLY_UNVERIFIED"||!sha(frame?.sceneSha)||
   m?.status!=="REVIEW_ONLY"||m.sourceSha!==(binding.kind==="TECH_MASTER"?context.masterSha:context.sourceSha)||
   !["ORIGINAL","TECH_MASTER"].includes(binding.kind)||!sha(m.sourceSha)||
   (frame.protectionSha!==null&&!sha(frame.protectionSha)))throw Error("SPATIAL_RECEIPT_LINEAGE_HOLD");
 const n=m.width*m.height;
 if(![m.width,m.height].every(v=>Number.isInteger(v)&&v>0&&v<=1024)||
   !(frame.rgba instanceof Uint8ClampedArray)||frame.rgba.length!==4*n||
   !(frame.unknownMask instanceof Uint8Array)||frame.unknownMask.length!==n||
   !(frame.unverifiedMask instanceof Uint8Array)||frame.unverifiedMask.length!==n||!frame.unverifiedMask.every(v=>v===255)||
   !frame.unknownMask.every(v=>v===0||v===255)||
   (!!frame.projectedProtection!==(frame.protectionSha!==null))||
   (frame.projectedProtection&&(!(frame.projectedProtection instanceof Uint8Array)||frame.projectedProtection.length!==n||!frame.projectedProtection.every(v=>v===0||v===255))))
   throw Error("SPATIAL_RECEIPT_BUFFER_HOLD");
 const p=frame.requestedPose,vec=(a,k)=>Array.isArray(a)&&a.length===k&&a.every(Number.isFinite);
 if(!p||![p.yaw,p.pitch,p.roll,p.focalScale].every(Number.isFinite)||p.focalScale<=0||
   !vec(p.pivot,3)||!vec(p.translation,3)||!vec(p.shift,2)||
   !vec(m.pose?.center,3)||!Array.isArray(m.pose?.rotation)||m.pose.rotation.length!==3||!m.pose.rotation.every(row=>vec(row,3))||
   ![m.intrinsics?.fx,m.intrinsics?.fy,m.intrinsics?.cx,m.intrinsics?.cy].every(Number.isFinite))
   throw Error("SPATIAL_RECEIPT_POSE_HOLD");
 let unknown=0,protection=0,overlap=0;
 for(let i=0;i<n;i++){const u=frame.unknownMask[i]===255,q=frame.projectedProtection?.[i]===255;unknown+=u;protection+=q;overlap+=u&&q;}
 const digest=b=>fileSha256(new Blob([b]),4*1024*1024);
 const [rgbaSha,unknownSha,unverifiedSha,projectedSha]=await Promise.all([
  digest(frame.rgba),digest(frame.unknownMask),digest(frame.unverifiedMask),frame.projectedProtection?digest(frame.projectedProtection):null]);
 return {schema:"mg4k-spatial-review-receipt-v1",status:"REVIEW_ONLY_UNVERIFIED",handoffEligible:false,metricScaleVerified:false,opticsVerified:false,
  jobId:context.jobId,revision:context.revision,jobSourceSha:context.sourceSha,contextMasterSha:context.masterSha,
  sceneSourceKind:binding.kind,sceneSourceSha:m.sourceSha,sceneSha:frame.sceneSha,sourceProtectionSha:frame.protectionSha,
  width:m.width,height:m.height,requestedPose:p,cameraPose:m.pose,intrinsics:m.intrinsics,
  pixelCounts:{total:n,unknown,unverified:n,projectedProtection:frame.projectedProtection?protection:null,protectionRiskOverlap:frame.projectedProtection?overlap:null},
  bufferSha:{rgba:rgbaSha,unknown:unknownSha,unverified:unverifiedSha,projectedProtection:projectedSha},
  limitation:"Local diagnostic receipt; no attestation of model output, protected contour completeness, hidden geometry, technical approval or billing."};
}
