// Node executes the actual production segmentation function, not a rewrite.
// Inputs and outputs are raw files passed by the Python research runner.
import fs from "node:fs";
const args=process.argv.slice(2);
if(args.length!==6)throw Error("usage: baseline.mjs html rgba support width height output");
const [html,rgbaFile,supportFile,width,height,output]=args;
const w=Number(width),h=Number(height),s=fs.readFileSync(html,"utf8");
const a=s.indexOf("function segmentTextPixels("),b=s.indexOf("async function encodeTextMasks(",a);
if(a<0||b<=a)throw Error("production_segmentation_not_found");
const segment=new Function(s.slice(a,b)+";return segmentTextPixels")();
const rgba=new Uint8ClampedArray(fs.readFileSync(rgbaFile)),support=new Uint8Array(fs.readFileSync(supportFile));
if(rgba.length!==4*w*h||support.length!==w*h)throw Error("invalid_geometry");
const result=segment(rgba,w,h,"mixed",support);
const mask=new Uint8Array(w*h);
if(result)for(let k=0;k<mask.length;k++)if(result.bits[k>>3]&(128>>(k&7)))mask[k]=255;
fs.writeFileSync(output,mask);
