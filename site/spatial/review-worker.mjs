import {renderGaussianScene} from "./gaussian_renderer.mjs";
import {validateSceneSource,validateProtection,validateMasterProtection,validateReconstructionUncertainty,fileSha256,contextKey,MAX_SOURCE_BYTES,MAX_SCENE_BYTES,initialPose} from "./review-contract.mjs";
let active=null,loadEpoch=0;
function render(state,pose){
 const {yaw,pitch,roll,pivot,translation,shift,focalScale}=pose;
 return renderGaussianScene(state.scene,{yaw,pitch,roll,pivot,translation,shift,focalScale,sourceProtection:state.protection,sourceUncertainty:state.uncertainty});
}
function emit(type,id,r,state,requestedPose){
 const {rgba,unknownMask,riskCause,unverifiedMask,projectedProtection,projectedUncertainty,...meta}=r;
 const transfer=[rgba.buffer,unknownMask.buffer,riskCause.buffer,unverifiedMask.buffer,...(projectedProtection?[projectedProtection.buffer]:[]),...(projectedUncertainty?[projectedUncertainty.buffer]:[])];
 const {session,binding,sceneSha,protectionSha,uncertaintySha,masterMaskReceiptSha,uncertaintyKind,reviewContextKey}=state;
 self.postMessage({type,id,session,rgba,unknownMask,riskCause,unverifiedMask,projectedProtection,projectedUncertainty,meta,
  binding,sceneSha,protectionSha,uncertaintySha,masterMaskReceiptSha,uncertaintyKind,reviewContextKey,requestedPose,splatCount:state.scene.splats.length},transfer);
}
self.onmessage=async({data:d})=>{
 try{
  if(d.type==="load"){
   const epoch=++loadEpoch;active=null;
   const sourceSha=await fileSha256(d.source,MAX_SOURCE_BYTES),sceneSha=await fileSha256(d.scene,MAX_SCENE_BYTES);
   const candidate=JSON.parse(await d.scene.text());
   const binding=validateSceneSource(candidate,sourceSha,d.context);
   let protection=null,uncertainty=null,protectionSha=null,uncertaintySha=null,masterMaskReceiptSha=null,uncertaintyKind=null;
   if(d.mask||d.manifest){
    if(!d.mask||!d.manifest||d.manifest.size>16384)throw Error("PROTECTION_PAIR_REQUIRED");
    protectionSha=await fileSha256(d.mask,50_000_000);
    const manifest=JSON.parse(await d.manifest.text());
    protection=validateProtection(manifest,new Uint8Array(await d.mask.arrayBuffer()),protectionSha,sourceSha,candidate.sourceSize);
    if(binding.kind==="TECH_MASTER"){
     if(!d.uncertainty||!d.masterReceipt||d.masterReceipt.size>16384)throw Error("MASTER_MASK_BUNDLE_REQUIRED");
     uncertaintySha=await fileSha256(d.uncertainty,50_000_000);
     masterMaskReceiptSha=await fileSha256(d.masterReceipt,16384);
     const validated=validateMasterProtection(JSON.parse(await d.masterReceipt.text()),d.context,manifest,protection,
      new Uint8Array(await d.uncertainty.arrayBuffer()),uncertaintySha,d.source.size);
     uncertainty=validated.map;uncertaintyKind=validated.kind;
    }else if(d.uncertainty||d.masterReceipt)throw Error("MASTER_MASK_ON_ORIGINAL_HOLD");
   }else if(d.uncertainty||d.masterReceipt){
    if(binding.kind!=="BOUND_DISPLAY"||!d.uncertainty||!d.masterReceipt||d.masterReceipt.size>16384)
     throw Error("RECONSTRUCTION_UNCERTAINTY_BUNDLE_HOLD");
    uncertaintySha=await fileSha256(d.uncertainty,50_000_000);
    masterMaskReceiptSha=await fileSha256(d.masterReceipt,16384);
    const validated=validateReconstructionUncertainty(JSON.parse(await d.masterReceipt.text()),d.context,binding,candidate,
     new Uint8Array(await d.uncertainty.arrayBuffer()),uncertaintySha,sceneSha);
    uncertainty=validated.map;uncertaintyKind=validated.kind;
   }
   const state={session:d.session,scene:candidate,binding,sceneSha,protection,uncertainty,protectionSha,uncertaintySha,
    masterMaskReceiptSha,uncertaintyKind,reviewContextKey:contextKey(d.context)};
   if(epoch!==loadEpoch)throw Error("STALE_SCENE_LOAD");
   const requestedPose=initialPose(),r=render(state,requestedPose);
   active=state;emit("loaded",d.id,r,state,requestedPose);
  }else if(d.type==="render"){
   if(d.session!==active?.session||!active)throw Error("SCENE_NOT_LOADED");
   // Camera messages cannot inject replacement masks or source artifacts.
   emit("rendered",d.id,render(active,d.pose),active,d.pose);
  }
 }catch(e){self.postMessage({type:"error",id:d.id,session:d.session,error:String(e?.message||e).slice(0,160)});}
};

