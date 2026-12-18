// Offline CLI: node spatial/render-preview.mjs scene.json prefix '{"yaw":5,...}'
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {renderGaussianScene} from '../src/gaussian_renderer.mjs';
const [sceneFile,prefix,options='{}']=process.argv.slice(2);
if(!sceneFile||!prefix)throw Error('EXPECTED_SCENE_AND_OUTPUT_PREFIX');
const bytes=readFileSync(sceneFile),start=performance.now(),scene=JSON.parse(bytes);
const result=renderGaussianScene(scene,JSON.parse(options));
const {rgba,unknownMask,unverifiedMask,...meta}=result;
for(const [suffix,buf] of [['rgba',rgba],['unknown',unknownMask],['unverified',unverifiedMask]])writeFileSync(prefix+'.'+suffix,buf,{flag:'wx'});
writeFileSync(prefix+'.json',JSON.stringify({...meta,sceneSha:createHash('sha256').update(bytes).digest('hex'),splats:scene.splats.length,elapsedMs:Math.round(performance.now()-start)},null,2),{flag:'wx'});
