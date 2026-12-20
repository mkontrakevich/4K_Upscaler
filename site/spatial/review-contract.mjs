// Local diagnostic session. Never a source of approval, billing or handoff.
const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
export function spatialContext(data){
 if(!data||typeof data.job_id!=="string"||!data.job_id||!sha(data.source_sha256))return null;
 const revision=Number(data.revision_num||1);if(!Number.isInteger(revision)||revision<1)return null;
 const q=data.technical_qa;
 const masterSha=data.technical_master_ready===true&&sha(q?.master_sha256)?q.master_sha256:null;
 // These fields are published read-only from verifiedTech. Local copies are
 // lineage checks, never independent server attestations.
 const masterMetadata=masterSha&&q.job_id===data.job_id&&q.source_sha256===data.source_sha256&&
  q.master_bit_depth===16&&q.technical_status==="TECHNICAL_QA_PASS"&&q.HDR_applied===false&&q.generative_processing===false&&
  [q.width,q.height,q.master_bytes].every(n=>Number.isSafeInteger(n)&&n>0)&&q.width*q.height<=50_000_000&&q.master_bytes<=MAX_MASTER_BYTES
  ?{width:q.width,height:q.height,bytes:q.master_bytes}:null;
 // Keep verified dimensions and byte count for a source-bound display even
 // when the RGB16 TECH file itself is too large to load into the browser.
 // Pixel masks still require masterGrid and therefore retain the lower cap.
 const masterGrid=masterMetadata&&masterMetadata.bytes<=MAX_SOURCE_BYTES?masterMetadata:null;
 return {jobId:data.job_id,revision,sourceSha:data.source_sha256,masterSha,masterMetadata,masterGrid,
  masterApproved:!!masterSha&&data.approval?.decision==="APPROVED"};
}
export const contextKey=c=>c?JSON.stringify([c.jobId,c.revision,c.sourceSha,c.masterSha,c.masterMetadata,c.masterGrid,c.masterApproved]):"";
export const MAX_SOURCE_BYTES=128*1024*1024,MAX_MASTER_BYTES=256*1024*1024,MAX_SCENE_BYTES=96*1024*1024;
export async function fileSha256(file,max){
 if(!file||!Number.isInteger(file.size)||file.size<1||file.size>max)throw Error("FILE_SIZE_HOLD");
 return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",await file.arrayBuffer())),b=>b.toString(16).padStart(2,"0")).join("");
}
export function validateSceneSource(scene,sourceSha,context){
 if(!context||!sha(sourceSha)||scene?.sourceSha!==sourceSha)throw Error("SCENE_SOURCE_MISMATCH");
 let kind=sourceSha===context.masterSha?"TECH_MASTER":sourceSha===context.sourceSha?"ORIGINAL":null;
 const lineage=scene?.reconstructionLineage;
 if(!kind&&lineage){
  const size=scene.sourceSize,g=context.masterMetadata,approval=lineage.manualDisplayApproval;
  if(lineage.schema!=="mg4k-reconstruction-lineage-v1"||!sha(lineage.receiptSha)||lineage.originalSha!==context.sourceSha||
    lineage.technicalMasterSha!==context.masterSha||lineage.displaySha!==sourceSha||
    !["MANUAL_SOURCE_BOUND_DISPLAY_V1","GLOBAL_DISPLAY_GAMMA_V1"].includes(lineage.displayPolicy)||
    !Array.isArray(size)||size.length!==2||!size.every(Number.isSafeInteger)||!g||
    size[0]!==g.width||size[1]!==g.height||!Array.isArray(lineage.technicalMasterSize)||
    lineage.technicalMasterSize[0]!==g.width||lineage.technicalMasterSize[1]!==g.height||
    !["PENDING","APPROVED"].includes(approval)||scene.inputApproval!==approval||scene.handoffEligible!==false||
    lineage.approvalIdentityVerified!==false||
    (approval==="PENDING"?lineage.approvalArtifactSha!==null:!sha(lineage.approvalArtifactSha)))
    throw Error("SCENE_RECONSTRUCTION_LINEAGE_HOLD");
  kind="BOUND_DISPLAY";
 }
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
 if(kind==="BOUND_DISPLAY")return {kind,status:"REVIEW_ONLY_UNVERIFIED",masterApproved:context.masterApproved,
  sceneSourceSha:sourceSha,reconstructionLineageSha:lineage.receiptSha,inputApproval:lineage.manualDisplayApproval};
 return {kind,status:"REVIEW_ONLY_UNVERIFIED",masterApproved:kind==="TECH_MASTER"&&context.masterApproved};
}
export function validateProtection(manifest,bytes,actualSha,sourceSha,sourceSize){
 if(manifest?.schema!=="mg4k-source-protection-v1"||manifest.status!=="REVIEW_ONLY_UNVERIFIED"||
   manifest.coordinateSpace!=="exif-oriented-source-pixels"||manifest.foreground!==255||!sha(manifest.transportSha)||
   !Array.isArray(sourceSize)||sourceSize.length!==2||sourceSize[0]!==manifest.width||sourceSize[1]!==manifest.height||
   manifest.sourceSha!==sourceSha||!sha(actualSha)||manifest.maskSha!==actualSha||
   ![manifest.width,manifest.height].every(x=>Number.isInteger(x)&&x>0)||!(bytes instanceof Uint8Array)||manifest.width*manifest.height!==bytes.length||
   bytes.length>50_000_000||!bytes.every(x=>x===0||x===255))throw Error("PROTECTION_LINEAGE_HOLD");
 return {sourceSha,width:manifest.width,height:manifest.height,pixels:bytes};
}
// Manual pixel edits are review-only. Check the claimed count/hash contract,
// never treat the optional local proof as independent authorisation.
function validPixelEditProof(p,maskSha,riskSha){
 const n=p?.points,a=p?.addedForeground,r=p?.removedForeground,u=p?.clearedUncertainty;
 return p?.schema==="mg4k-sign-pixel-edit-proof-v1"&&p.status==="REVIEW_ONLY_UNVERIFIED"&&p.handoffEligible===false&&
  p.scope==="EXPLICIT_NATIVE_PIXELS_ONLY"&&[p.patchSha,p.baseMaskSha,p.baseUncertaintySha].every(sha)&&
  [n,a,r,u].every(v=>Number.isSafeInteger(v)&&v>=0)&&n>=1&&n<=4096&&a+r<=n&&u<=n&&
  (p.baseMaskSha!==maskSha)===(a+r>0)&&(p.baseUncertaintySha!==riskSha)===(u>0);
}
function validContourProof(p,maskSha,riskSha,fg,risk,pixels){
 const keys=["regionCount","scopePixels","baseForegroundPixels","baseUncertaintyPixels","addedForeground","removedForeground","addedUncertainty","clearedUncertainty"];
 if(!p||!keys.every(k=>Number.isSafeInteger(p[k])&&p[k]>=0))return false;
 const [n,s,bf,bu,a,r,ua,ur]=keys.map(k=>p[k]);
 if(!Array.isArray(p.regions)||p.regions.length!==n)return false;
 const fields=["envelopePixels","foregroundPixels","uncertaintyPixels","explicitNegativeInside","positiveSeedCount","negativeSeedCount"];
 let count=0,regionFg=0,regionRisk=0;const ids=new Set();
 for(const row of p.regions){
  if(!row||typeof row.id!=="string"||row.id.length<1||row.id.length>80||ids.has(row.id)||!["letter","wave","star"].includes(row.kind)||!fields.every(k=>Number.isSafeInteger(row[k])&&row[k]>=0))return false;
  const [en,f,u,z,ps,ns]=fields.map(k=>row[k]);
  if(en<8||f+u+z!==en||ps<3||ps>64||ns<3||ns>64||f<ps||z>ns)return false;
  ids.add(row.id);count+=en;regionFg+=f;regionRisk+=u;
 }
 return p.schema==="mg4k-sign-contour-proof-v1"&&p.status==="REVIEW_ONLY_UNVERIFIED"&&p.handoffEligible===false&&p.scope==="SOURCE_RGB16_SEEDED_CONTOUR_ONLY"&&
  [p.patchSha,p.baseMaskSha,p.baseUncertaintySha].every(sha)&&p.maskSha===maskSha&&p.uncertaintySha===riskSha&&n>=1&&n<=16&&s>=8&&s<=131072&&count===s&&
  Number.isSafeInteger(pixels)&&s<=pixels&&bf+bu<=pixels&&fg+risk<=pixels&&regionFg<=fg&&regionRisk<=risk&&
  a+r<=s&&ua+ur<=s&&r<=bf&&ur<=bu&&bf+a-r===fg&&bu+ua-ur===risk&&
  (p.baseMaskSha!==maskSha)===(a+r>0)&&(p.baseUncertaintySha!==riskSha)===(ua+ur>0);
}
// TIFF mask bundles are revision-bound and include an independent risk map.
// Both producers emit local diagnostic receipts; neither is an approval.
export function validateMasterProtection(receipt,context,manifest,protection,uncertainty,uncertaintySha,sourceBytes){
 const g=context?.masterGrid,w=protection?.width,h=protection?.height;
 const direct=receipt?.schema==="mg4k-master-direct-mask-v1";
 const replay=receipt?.schema==="mg4k-master-mask-replay-v1";
 const contourPresent=receipt!=null&&Object.hasOwn(receipt,"nativeContourPatch");
 const contour=receipt?.nativeContourPatch;
 const contourOk=!contourPresent||validContourProof(contour,manifest?.maskSha,uncertaintySha,receipt?.foregroundPixels,receipt?.uncertainPixels,w*h);
 if(!g||sourceBytes!==g.bytes||w!==g.width||h!==g.height||!direct&&!replay||
  receipt.status!=="REVIEW_ONLY_UNVERIFIED"||receipt.handoffEligible!==false||
  receipt.jobId!==context.jobId||receipt.revision!==context.revision||
  receipt.masterSha!==context.masterSha||protection.sourceSha!==context.masterSha||
  (direct?receipt.jobSourceSha:receipt.sourceSha)!==context.sourceSha||
  receipt.width!==w||receipt.height!==h||(direct?receipt.maskSha:receipt.masterMaskSha)!==manifest.maskSha||
  !sha(uncertaintySha)||receipt.uncertaintySha!==uncertaintySha||
  !(uncertainty instanceof Uint8Array)||uncertainty.length!==w*h||
  (direct&&(receipt.method!=="DIRECT_GUIDED_MASTER_GRID"||receipt.fullRasterExactReplay!==false||
   !sha(receipt.guideSha)||receipt.transportSha!==manifest.transportSha||
   !contourOk||(Object.hasOwn(receipt,"explicitPixelEdits")&&!validPixelEditProof(receipt.explicitPixelEdits,contourPresent&&contourOk?contour.baseMaskSha:manifest.maskSha,contourPresent&&contourOk?contour.baseUncertaintySha:uncertaintySha))))||
  (replay&&(contourPresent||Object.hasOwn(receipt,"explicitPixelEdits")||receipt.fullRasterExactReplay!==true||!sha(receipt.sourceMaskSha)||!sha(receipt.validSha))))
  throw Error("MASTER_MASK_RECEIPT_LINEAGE_HOLD");
 let foreground=0,risk=0,overlap=0;
 for(let i=0;i<uncertainty.length;i++){
  const u=uncertainty[i],m=protection.pixels[i];
  if(u!==0&&u!==255)throw Error("MASTER_MASK_UNCERTAINTY_BINARY_HOLD");
  foreground+=m===255;risk+=u===255;overlap+=m===255&&u===255;
 }
 if(foreground!==receipt.foregroundPixels||risk!==receipt.uncertainPixels||
  (direct&&overlap!==0)||(replay&&overlap!==receipt.protectedUncertaintyOverlap))
  throw Error("MASTER_MASK_RECEIPT_COUNTS_HOLD");
 return {map:{sourceSha:context.masterSha,width:w,height:h,pixels:uncertainty},
  kind:direct?"DIRECT_CONTOUR":"TECH_REPLAY_MIXED_OR_PADDING"};
}

export function validateReconstructionUncertainty(receipt,context,binding,scene,bytes,actualSha,sceneSha){
 const size=scene?.sourceSize,w=size?.[0],h=size?.[1],lineage=scene?.reconstructionLineage;
 if(binding?.kind!=="BOUND_DISPLAY"||receipt?.schema!=="mg4k-reconstruction-uncertainty-v1"||
  receipt.status!=="REVIEW_ONLY_UNVERIFIED"||receipt.handoffEligible!==false||
  receipt.semanticProtectionVerified!==false||receipt.hiddenGeometryVerified!==false||
  receipt.method!=="NEAREST_SOURCE_CELL_DEPTH_EDGE_V1"||receipt.sceneSha!==sceneSha||
  receipt.jobId!==context.jobId||receipt.revision!==context.revision||
  receipt.contextSourceSha!==context.sourceSha||receipt.contextMasterSha!==context.masterSha||
  receipt.sourceSha!==binding.sceneSourceSha||receipt.sourceSha!==scene?.sourceSha||
  receipt.reconstructionLineageSha!==binding.reconstructionLineageSha||
  receipt.reconstructionLineageSha!==lineage?.receiptSha||receipt.inputApproval!==binding.inputApproval||
  !sha(actualSha)||receipt.uncertaintySha!==actualSha||
  ![w,h,receipt.width,receipt.height,receipt.gridWidth,receipt.gridHeight,receipt.uncertainPixels].every(Number.isSafeInteger)||
  w<1||h<1||w*h>50_000_000||receipt.width!==w||receipt.height!==h||
  receipt.gridWidth!==scene.width||receipt.gridHeight!==scene.height||
  !(bytes instanceof Uint8Array)||bytes.length!==w*h)
  throw Error("RECONSTRUCTION_UNCERTAINTY_LINEAGE_HOLD");
 let uncertain=0;
 for(const value of bytes){
  if(value!==0&&value!==255)throw Error("RECONSTRUCTION_UNCERTAINTY_BINARY_HOLD");
  uncertain+=value===255;
 }
 if(uncertain!==receipt.uncertainPixels)throw Error("RECONSTRUCTION_UNCERTAINTY_COUNTS_HOLD");
 return {map:{sourceSha:binding.sceneSourceSha,width:w,height:h,pixels:bytes},kind:"RECONSTRUCTION_DEPTH_EDGE"};
}

export const initialPose=()=>({yaw:0,pitch:0,roll:0,pivot:[0,0,0],translation:[0,0,0],shift:[0,0],focalScale:1});

// A replayable local QA receipt. It documents the rendered pose, not technical
// approval. Hashes refer to the raw four/eight-bit buffers before display tint.
export async function makeSpatialReceipt(context,binding,frame){
 const m=frame?.meta;
 if(!context||frame?.reviewContextKey!==contextKey(context)||binding?.status!=="REVIEW_ONLY_UNVERIFIED"||!sha(frame?.sceneSha)||
   m?.status!=="REVIEW_ONLY"||m.sourceSha!==(binding.sceneSourceSha??(binding.kind==="TECH_MASTER"?context.masterSha:context.sourceSha))||
   !["ORIGINAL","TECH_MASTER","BOUND_DISPLAY"].includes(binding.kind)||!sha(m.sourceSha)||
   (binding.kind==="BOUND_DISPLAY"&&(!sha(binding.reconstructionLineageSha)||!["PENDING","APPROVED"].includes(binding.inputApproval)))||
   (frame.protectionSha!==null&&!sha(frame.protectionSha))||
   (frame.uncertaintySha!==null&&!sha(frame.uncertaintySha))||
   (frame.masterMaskReceiptSha!==null&&!sha(frame.masterMaskReceiptSha))||
   (!!frame.uncertaintySha!==!!frame.masterMaskReceiptSha)||
   (frame.uncertaintySha&&(
      binding.kind==="TECH_MASTER"?(!frame.protectionSha||!["DIRECT_CONTOUR","TECH_REPLAY_MIXED_OR_PADDING"].includes(frame.uncertaintyKind)):
      binding.kind==="BOUND_DISPLAY"?(frame.protectionSha||frame.uncertaintyKind!=="RECONSTRUCTION_DEPTH_EDGE"):true))||
   (binding.kind==="TECH_MASTER"&&frame.protectionSha&&!frame.uncertaintySha))throw Error("SPATIAL_RECEIPT_LINEAGE_HOLD");
 const n=m.width*m.height;
 if(![m.width,m.height].every(v=>Number.isInteger(v)&&v>0&&v<=1024)||
   !(frame.rgba instanceof Uint8ClampedArray)||frame.rgba.length!==4*n||
   !(frame.unknownMask instanceof Uint8Array)||frame.unknownMask.length!==n||
   !(frame.unverifiedMask instanceof Uint8Array)||frame.unverifiedMask.length!==n||!frame.unverifiedMask.every(v=>v===255)||
   !frame.unknownMask.every(v=>v===0||v===255)||
   (!!frame.projectedUncertainty!==(frame.uncertaintySha!==null))||
   (frame.projectedUncertainty&&(!(frame.projectedUncertainty instanceof Uint8Array)||frame.projectedUncertainty.length!==n||!frame.projectedUncertainty.every(v=>v===0||v===255)))||
   (!!frame.projectedProtection!==(frame.protectionSha!==null))||
   (frame.projectedProtection&&(!(frame.projectedProtection instanceof Uint8Array)||frame.projectedProtection.length!==n||!frame.projectedProtection.every(v=>v===0||v===255))))
   throw Error("SPATIAL_RECEIPT_BUFFER_HOLD");
 const p=frame.requestedPose,vec=(a,k)=>Array.isArray(a)&&a.length===k&&a.every(Number.isFinite);
 if(!p||![p.yaw,p.pitch,p.roll,p.focalScale].every(Number.isFinite)||p.focalScale<=0||
   !vec(p.pivot,3)||!vec(p.translation,3)||!vec(p.shift,2)||
   !vec(m.pose?.center,3)||!Array.isArray(m.pose?.rotation)||m.pose.rotation.length!==3||!m.pose.rotation.every(row=>vec(row,3))||
   ![m.intrinsics?.fx,m.intrinsics?.fy,m.intrinsics?.cx,m.intrinsics?.cy].every(Number.isFinite))
   throw Error("SPATIAL_RECEIPT_POSE_HOLD");
 const causes=summarizeRisk(frame);
 const depths=m.depthSensitivity;
 const ownership=m.nativeOwnership,framing=m.nativeFraming;
 if(frame.protectionSha){
  const valid=v=>Number.isSafeInteger(v)&&v>=0;
  const parts=["outside","behind","unresolved","inFrame"].map(key=>framing?.[key]);
  if(!parts.every(valid)||!valid(framing?.total)||parts.reduce((a,b)=>a+b,0)!==framing.total)
   throw Error("SPATIAL_FRAMING_HOLD");
  if(ownership?.status==="REVIEW_ONLY_UNVERIFIED"){
   const {retained,contested,collisionLoss}=ownership;
   if(![retained,contested,collisionLoss].every(valid)||contested>retained||
       retained+collisionLoss!==framing.inFrame||framing.unresolved!==0)
    throw Error("SPATIAL_OWNERSHIP_HOLD");
  }else if(!["SIZE_HOLD","DEPTH_HOLD","FRAMING_HOLD"].includes(ownership?.status)||
           Object.keys(ownership).length!==1)throw Error("SPATIAL_OWNERSHIP_HOLD");
 }else if(ownership!=null||framing!=null)throw Error("SPATIAL_OWNERSHIP_HOLD");
 if(frame.protectionSha){
  const values=["noJump","underOne","oneOrMore","unresolved"].map(k=>depths?.[k]);
  if(!values.every(v=>Number.isSafeInteger(v)&&v>=0)||values.reduce((a,b)=>a+b,0)!==m.nativeFraming?.total)
   throw Error("SPATIAL_DEPTH_COUNTS_HOLD");
 }else if(depths!==null)throw Error("SPATIAL_DEPTH_COUNTS_HOLD");
 let unknown=0,protection=0,overlap=0,contour=0,contourProtection=0,contourUnknown=0;
 for(let i=0;i<n;i++){
  const u=frame.unknownMask[i]===255,q=frame.projectedProtection?.[i]===255,t=frame.projectedUncertainty?.[i]===255;
  unknown+=u;protection+=q;overlap+=u&&q;contour+=t;contourProtection+=t&&q;contourUnknown+=t&&u;
 }
 const digest=b=>fileSha256(new Blob([b]),4*1024*1024);
 const [rgbaSha,unknownSha,unverifiedSha,projectedSha,projectedUncertaintySha]=await Promise.all([
  digest(frame.rgba),digest(frame.unknownMask),digest(frame.unverifiedMask),frame.projectedProtection?digest(frame.projectedProtection):null,frame.projectedUncertainty?digest(frame.projectedUncertainty):null]);
 return {schema:"mg4k-spatial-review-receipt-v2",status:"REVIEW_ONLY_UNVERIFIED",handoffEligible:false,metricScaleVerified:false,opticsVerified:false,
  jobId:context.jobId,revision:context.revision,jobSourceSha:context.sourceSha,contextMasterSha:context.masterSha,
  sceneSourceKind:binding.kind,sceneSourceSha:m.sourceSha,sceneSha:frame.sceneSha,sourceProtectionSha:frame.protectionSha,
  sourceUncertaintySha:frame.uncertaintySha,masterMaskReceiptSha:frame.masterMaskReceiptSha,
  uncertaintyKind:frame.uncertaintyKind,contextMasterApproved:binding.masterApproved===true,
  reconstructionLineageSha:binding.reconstructionLineageSha??null,inputApproval:binding.inputApproval??"UNAVAILABLE",
  width:m.width,height:m.height,requestedPose:p,cameraPose:m.pose,intrinsics:m.intrinsics,
  nativeFraming:framing,nativeOwnership:ownership??null,
  riskBreakdown:causes,nativeDepthSensitivity:depths,
  pixelCounts:{total:n,unknown,unverified:n,projectedProtection:frame.projectedProtection?protection:null,protectionRiskOverlap:frame.projectedProtection?overlap:null,
   projectedUncertainty:frame.projectedUncertainty?contour:null,uncertaintyProtectionOverlap:frame.projectedUncertainty?contourProtection:null,
   uncertaintyUnknownOverlap:frame.projectedUncertainty?contourUnknown:null},
  bufferSha:{riskCause:await digest(frame.riskCause),rgba:rgbaSha,unknown:unknownSha,unverified:unverifiedSha,projectedProtection:projectedSha,projectedUncertainty:projectedUncertaintySha},
  limitation:"Local diagnostic receipt; no attestation of model output, protected contour completeness, hidden geometry, technical approval or billing."};
}

// Disjoint destination-pixel counts. A protected contribution is not proof
// of source visibility. No counts here can clear an unknown pixel.
export function summarizeRisk({riskCause,unknownMask,projectedProtection}){
 if(!(riskCause instanceof Uint8Array)||riskCause.length!==unknownMask.length)
  throw Error("SPATIAL_RISK_CAUSE_HOLD");
 const all=[0,0,0,0],protectedPixels=[0,0,0,0];
 for(let i=0;i<riskCause.length;i++){
  const code=riskCause[i];
  if(code>3||unknownMask[i]!== (code?255:0))throw Error("SPATIAL_RISK_CAUSE_HOLD");
  all[code]++;
  if(projectedProtection?.[i]===255)protectedPixels[code]++;
 }
 const groups=([unflagged,coverageOnly,depthEdgeOnly,both])=>({unflagged,coverageOnly,depthEdgeOnly,both});
 return {all:groups(all),projectedProtection:projectedProtection?groups(protectedPixels):null};
}


