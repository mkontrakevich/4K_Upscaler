// Offline CLI: node spatial/render-preview.mjs scene.json prefix '{"yaw":5,...}'
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {renderGaussianScene} from '../src/gaussian_renderer.mjs';
const [sceneFile,prefix,options='{}']=process.argv.slice(2);
if(!sceneFile||!prefix)throw Error('EXPECTED_SCENE_AND_OUTPUT_PREFIX');
const bytes=readFileSync(sceneFile),start=performance.now(),scene=JSON.parse(bytes);
const params=JSON.parse(options);
function nativeMap(name,label){
 const spec=params[name];if(!spec)return null;
 const mask=readFileSync(spec.path),digest=createHash('sha256').update(mask).digest('hex');
 if(digest!==spec.maskSha)throw Error(label+'_MASK_HASH_MISMATCH');
 params[name]={sourceSha:spec.sourceSha,width:spec.width,height:spec.height,pixels:new Uint8Array(mask)};
 return digest;
}
const protectionMaskSha=nativeMap('sourceProtection','PROTECTION');
const uncertaintyMaskSha=nativeMap('sourceUncertainty','UNCERTAINTY');
const result=renderGaussianScene(scene,params);
const {rgba,unknownMask,riskCause,unverifiedMask,projectedProtection,projectedUncertainty,...meta}=result;
for(const [suffix,buf] of [['rgba',rgba],['unknown',unknownMask],['risk-cause',riskCause],['unverified',unverifiedMask]])writeFileSync(prefix+'.'+suffix,buf,{flag:'wx'});
if(projectedProtection)writeFileSync(prefix+'.protected',projectedProtection,{flag:'wx'});
if(projectedUncertainty)writeFileSync(prefix+'.uncertainty',projectedUncertainty,{flag:'wx'});
writeFileSync(prefix+'.json',JSON.stringify({...meta,protectionMaskSha,uncertaintyMaskSha,sceneSha:createHash('sha256').update(bytes).digest('hex'),splats:scene.splats.length,elapsedMs:Math.round(performance.now()-start)},null,2),{flag:'wx'});

