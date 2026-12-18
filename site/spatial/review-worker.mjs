import {renderGaussianScene} from "./gaussian_renderer.mjs";
import {validateSceneSource,validateProtection,fileSha256,MAX_SOURCE_BYTES,MAX_SCENE_BYTES,initialPose} from "./review-contract.mjs";
let scene=null,protection=null,sourceSha=null,sceneSha=null,protectionSha=null,session=null;
const render=(pose)=>renderGaussianScene(scene,{...pose,sourceProtection:protection});
function emit(type,id,r,extra={}){
 const {rgba,unknownMask,unverifiedMask,projectedProtection,...meta}=r;
 const transfer=[rgba.buffer,unknownMask.buffer,unverifiedMask.buffer,...(projectedProtection?[projectedProtection.buffer]:[])];
 self.postMessage({type,id,session,rgba,unknownMask,unverifiedMask,projectedProtection,meta,...extra},transfer);
}
self.onmessage=async({data:d})=>{
 try{
  if(d.type==="load"){
   session=d.session;scene=null;protection=null;
   sourceSha=await fileSha256(d.source,MAX_SOURCE_BYTES);
   sceneSha=await fileSha256(d.scene,MAX_SCENE_BYTES);
   const candidate=JSON.parse(await d.scene.text());
   const binding=validateSceneSource(candidate,sourceSha,d.context);
   if(d.mask||d.manifest){
    if(!d.mask||!d.manifest||d.manifest.size>16384)throw Error("PROTECTION_PAIR_REQUIRED");
    protectionSha=await fileSha256(d.mask,50_000_000);
    protection=validateProtection(JSON.parse(await d.manifest.text()),new Uint8Array(await d.mask.arrayBuffer()),protectionSha,sourceSha,candidate.sourceSize);
   }else protectionSha=null;
   scene=candidate;
   const requestedPose=initialPose(),r=render(requestedPose);
   emit("loaded",d.id,r,{binding,sceneSha,protectionSha,requestedPose,splatCount:scene.splats.length});
  }else if(d.type==="render"){
   if(d.session!==session||!scene)throw Error("SCENE_NOT_LOADED");
   emit("rendered",d.id,render(d.pose),{sceneSha,protectionSha,requestedPose:d.pose});
  }
 }catch(e){self.postMessage({type:"error",id:d.id,session:d.session,error:String(e?.message||e).slice(0,160)});}
};
