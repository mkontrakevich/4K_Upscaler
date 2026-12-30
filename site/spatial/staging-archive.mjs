const encoder=new TextEncoder();
const table=(()=>{const t=new Uint32Array(256);for(let n=0;n<256;n++){let c=n;for(let k=0;k<8;k++)c=(c&1)?0xedb88320^(c>>>1):c>>>1;t[n]=c>>>0}return t})();
const crc32=bytes=>{let c=0xffffffff;for(const b of bytes)c=table[(c^b)&255]^(c>>>8);return (c^0xffffffff)>>>0};
const put16=(v,o,n)=>{v.setUint16(o,n,true)};
const put32=(v,o,n)=>{v.setUint32(o,n>>>0,true)};
const bytes=x=>x instanceof Uint8Array?x:encoder.encode(String(x));

// Small deterministic ZIP (stored, no compression) for the two generated
// artifacts plus the operator-readable staging manifest. No source pixels or
// selected local inputs are copied into this archive.
export function buildLocalStagingArchive(bundle,unknownMask){
 if(bundle?.schema!=='mg4k-spatial-local-staging-v1'||!(unknownMask instanceof Uint8Array)||
   bundle.generated?.unknownMask?.bytes!==unknownMask.length)throw Error('SPATIAL_ARCHIVE_INPUT_HOLD');
 const files=[
  ['mg4k-spatial-local-staging-bundle.json',bytes(JSON.stringify(bundle,null,2))],
  ['pose-receipt.generated.json',bytes(JSON.stringify(bundle.generated.poseReceipt,null,2))],
  ['unknown-mask.generated.bin',unknownMask]
 ];
 const local=[],central=[];let offset=0;
 for(const [name,data] of files){
  const n=encoder.encode(name),crc=crc32(data),h=new Uint8Array(30+n.length),v=new DataView(h.buffer);
  put32(v,0,0x04034b50);put16(v,4,20);put16(v,6,0);put16(v,8,0);put16(v,10,0);put16(v,12,0x21);
  put32(v,14,crc);put32(v,18,data.length);put32(v,22,data.length);put16(v,26,n.length);put16(v,28,0);h.set(n,30);
  local.push(h,data);
  const c=new Uint8Array(46+n.length),q=new DataView(c.buffer);put32(q,0,0x02014b50);put16(q,4,20);put16(q,6,20);
  put16(q,8,0);put16(q,10,0);put16(q,12,0);put16(q,14,0x21);put32(q,16,crc);put32(q,20,data.length);put32(q,24,data.length);
  put16(q,28,n.length);put16(q,30,0);put16(q,32,0);put16(q,34,0);put16(q,36,0);put32(q,38,0);put32(q,42,offset);c.set(n,46);
  central.push(c);offset+=h.length+data.length;
 }
 const centralSize=central.reduce((n,x)=>n+x.length,0),end=new Uint8Array(22),e=new DataView(end.buffer);
 put32(e,0,0x06054b50);put16(e,4,0);put16(e,6,0);put16(e,8,files.length);put16(e,10,files.length);
 put32(e,12,centralSize);put32(e,16,offset);put16(e,20,0);
 return new Blob([...local,...central,end],{type:'application/zip'});
}
