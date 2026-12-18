// Lossless bounded mask transfer, without placing the payload in HTTP headers.
export const MAX_MASK_CHARS=3_000_000;
export const MAX_MASK_JSON_BYTES=2_200_000;
export const MASK_TRANSPORT="source-prefix-v1";
export const validMaskEncoding=(s)=>typeof s==="string"&&s.length>0&&s.length<=MAX_MASK_CHARS&&s.length%4===0&&/^[A-Za-z0-9+/]+={0,2}$/.test(s);
export async function validateTextMask(encoded,regions){
 if(!validMaskEncoding(encoded)||!Array.isArray(regions)||regions.length<1||regions.length>48)throw Error("TEXT_MASK_INVALID");
 const packed=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0));
 const reader=new Blob([packed]).stream().pipeThrough(new DecompressionStream("deflate")).getReader();
 const chunks=[];let total=0;
 try{while(true){const {done,value}=await reader.read();if(done)break;total+=value.byteLength;if(total>MAX_MASK_JSON_BYTES)throw Error("TEXT_MASK_SIZE");chunks.push(value);}}
 finally{await reader.cancel().catch(()=>{});}
 const items=JSON.parse(await new Blob(chunks).text());
 if(!Array.isArray(items)||items.length!==regions.length)throw Error("TEXT_MASK_COUNT");
 for(const {w,h,b} of items){
  if(!Number.isInteger(w)||!Number.isInteger(h)||w<6||h<6||w>1024||h>1024||w*h>263169||typeof b!=="string")throw Error("TEXT_MASK_DIMENSIONS");
  const bits=atob(b);if(bits.length!==Math.ceil(w*h/8))throw Error("TEXT_MASK_LENGTH");
  let count=0;for(let i=0;i<w*h;i++)count+=(bits.charCodeAt(i>>3)>>(7-(i&7)))&1;
  if(count<8||count/(w*h)<.006||count/(w*h)>.65)throw Error("TEXT_MASK_COVERAGE_HOLD");
 }
}
export function frameTextMask(sourceBytes,encoded,sourceSha,maskSha){
 if(!validMaskEncoding(encoded)||![/^[a-f0-9]{64}$/.test(sourceSha),/^[a-f0-9]{64}$/.test(maskSha)].every(Boolean))throw Error("TEXT_MASK_LINEAGE");
 const prefix=new TextEncoder().encode(encoded);
 return {body:new Blob([prefix,sourceBytes]),headers:{"x-mg4k-mask-transport":MASK_TRANSPORT,"x-mg4k-mask-size":String(prefix.byteLength),"x-mg4k-mask-sha256":maskSha,"x-mg4k-source-sha256":sourceSha}};
}
