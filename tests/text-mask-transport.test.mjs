import test from 'node:test';
import assert from 'node:assert/strict';
import {deflateSync} from 'node:zlib';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {validateTextMask,frameTextMask,validMaskEncoding,MAX_MASK_CHARS} from '../src/text_mask_transport.mjs';
function encode(w=1024,h=256){const raw=Buffer.alloc(Math.ceil(w*h/8));let x=12345;for(let i=0;i<raw.length;i++){x=(Math.imul(x,1664525)+1013904223)|0;raw[i]=x>>>24;}return deflateSync(JSON.stringify([{w,h,b:raw.toString('base64')}])).toString('base64');}
const sha=b=>createHash('sha256').update(b).digest('hex');
test('large bit mask accepted losslessly and source body prefix binds both hashes',async()=>{
 const mask=encode(),source=Uint8Array.of(1,2,3,4);assert.ok(mask.length>6000);
 await validateTextMask(mask,[[0,0,10000,10000]]);
 const f=frameTextMask(source,mask,sha(source),sha(mask)),bytes=Buffer.from(await f.body.arrayBuffer());
 assert.equal(f.headers['x-mg4k-mask-size'],String(mask.length));assert.equal(bytes.subarray(0,mask.length).toString(),mask);
 assert.deepEqual([...bytes.subarray(mask.length)],[...source]);assert.equal(f.headers['x-mg4k-source-sha256'],sha(source));assert.equal(f.headers['x-mg4k-mask-sha256'],sha(mask));
 assert.equal(validMaskEncoding("A".repeat(MAX_MASK_CHARS+4)),false);
});
test('reject invalid dimension, invalid payload and zero density before dispatch',async()=>{
 await assert.rejects(validateTextMask(encode(1025,256),[[0,0,10000,10000]]),/DIMENSIONS/);
 await assert.rejects(validateTextMask(encode(1024,259),[[0,0,10000,10000]]),/DIMENSIONS/);
 await assert.rejects(validateTextMask('AAAA',[[0,0,10000,10000]]));
 const zero=deflateSync(JSON.stringify([{w:8,h:8,b:Buffer.alloc(8).toString('base64')}])).toString('base64');
 await assert.rejects(validateTextMask(zero,[[0,0,10000,10000]]),/COVERAGE/);
});
test('polarity picks true dark ink on light paper and light ink on dark paper',()=>{
 const html=readFileSync('site/index.html','utf8'),s=html.slice(html.indexOf('function segmentTextPixels('),html.indexOf('async function encodeTextMasks('));const segment=Function(s+';return segmentTextPixels')();
 const w=100,h=36,n=w*h,support=new Uint8Array(n),rgba=new Uint8ClampedArray(n*4);
 for(let y=4;y<h-4;y++)for(let x=5;x<w-5;x++)support[y*w+x]=1;
 for(const dark of [true,false]){
  const truth=new Uint8Array(n);for(let y=8;y<28;y++)for(let x=14;x<84;x++)if(x%20<4||(y===17&&x%20<12))truth[y*w+x]=1;
  for(let i=0;i<n;i++){const c=truth[i]?(dark?55:225):(dark?225:55);rgba.set([c,c,c,255],i*4);}
  const m=segment(rgba,w,h,'mixed',support);assert.ok(m);assert.equal(m.polarity,dark?'dark':'light');
  let hit=0,fp=0,total=truth.reduce((a,b)=>a+b,0);for(let i=0;i<n;i++)if(m.bits[i>>3]&(128>>(i&7)))truth[i]?hit++:fp++;
  assert.ok(hit/total>.9);assert.ok(fp/(hit+fp)<.1);
 }
});
