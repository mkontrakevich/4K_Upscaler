// Offline CLI: node spatial/render-preview.mjs scene.json prefix '{"yaw":5,...}'
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {renderGaussianScene} from '../src/gaussian_renderer.mjs';
const [sceneFile,prefix,options='{}']=process.argv.slice(2);
if(!sceneFile||!prefix)throw Error('EXPECTED_SCENE_AND_OUTPUT_PREFIX');
const bytes=readFileSync(sceneFile),start=performance.now(),scene=JSON.parse(bytes);
const params=JSON.parse(options),protection=params.sourceProtection;
let protectionMaskSha=null;
if(protection){
 const mask=readFileSync(protection.path);
 protectionMaskSha=createHash('sha256').update(mask).digest('hex');
 if(protectionMaskSha!==protection.maskSha)throw Error('PROTECTION_MASK_HASH_MISMATCH');
 params.sourceProtection={sourceSha:protection.sourceSha,width:protection.width,height:protection.height,pixels:new Uint8Array(mask)};
}
const result=renderGaussianScene(scene,params);
const {rgba,unknownMask,riskCause,unverifiedMask,projectedProtection,...meta}=result;
for(const [suffix,buf] of [['rgba',rgba],['unknown',unknownMask],['risk-cause',riskCause],['unverified',unverifiedMask]])writeFileSync(prefix+'.'+suffix,buf,{flag:'wx'});
if(projectedProtection)writeFileSync(prefix+'.protected',projectedProtection,{flag:'wx'});
writeFileSync(prefix+'.json',JSON.stringify({...meta,protectionMaskSha,sceneSha:createHash('sha256').update(bytes).digest('hex'),splats:scene.splats.length,elapsedMs:Math.round(performance.now()-start)},null,2),{flag:'wx'});
