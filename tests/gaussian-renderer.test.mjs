import test from 'node:test';
import assert from 'node:assert/strict';
import {renderGaussianScene} from '../src/gaussian_renderer.mjs';
const s=(x,z,rgb,depthEdge=false)=>({mean:[x,0,z],covariance:[[.01,0,0],[0,.01,0],[0,0,.001]],rgb,opacity:1,depthEdge});
const scene=(splats)=>({schema:'mg4k-gaussian-visible-v1',status:'REVIEW_ONLY',sourceSha:'a'.repeat(64),width:31,height:21,intrinsics:{fx:20,fy:20,cx:15,cy:10},splats});
const pixel=(r,x,y)=>Array.from(r.rgba.slice(4*(y*r.width+x),4*(y*r.width+x)+4));
test('near Gaussian occludes far Gaussian independent of input order',()=>{let r=renderGaussianScene(scene([s(0,2,[0,0,255]),s(0,1,[255,0,0])]));assert.deepEqual(pixel(r,15,10),[255,0,0,255]);assert.equal(r.unknownMask[0],255);assert.equal(r.unverifiedMask[10*31+15],255);});
test('translation makes near and far 3D splats move different distances',()=>{let r=renderGaussianScene(scene([s(0,1,[255,0,0]),s(0,2,[0,0,255])]),{translation:[.4,0,0]});assert.equal(pixel(r,7,10)[0],255);assert.ok(pixel(r,11,10)[2]>200);});
test('shift and focal length independently affect projection',()=>{const r=renderGaussianScene(scene([s(.25,1,[255,0,0])]),{focalScale:2,shift:[-3,1]});assert.equal(pixel(r,22,11)[0],255);assert.equal(pixel(r,22,11)[3],255);});
test('depth-edge splats remain unknown even if opaque',()=>{const r=renderGaussianScene(scene([s(0,1,[255,0,0],true)]));assert.equal(r.unknownMask[10*31+15],255);assert.equal(r.status,'REVIEW_ONLY');});
test('reject malformed scene and overly costly controls',()=>{assert.throws(()=>renderGaussianScene({...scene([]),sourceSha:'bad'}),/INVALID_SCENE/);assert.throws(()=>renderGaussianScene(scene([]),{focalScale:0}),/INVALID_RENDER/);});
test('source-bound protection splats follow pose, never become approved pixels',()=>{
 const g={...s(0,1,[255,0,0]),sourcePixel:[15,10]},sc=scene([g]);const pixels=new Uint8Array(31*21);pixels[10*31+15]=255;
 const sourceProtection={sourceSha:sc.sourceSha,width:31,height:21,pixels};
 const a=renderGaussianScene(sc,{sourceProtection}),b=renderGaussianScene(sc,{sourceProtection,translation:[.4,0,0]});
 assert.equal(a.projectedProtection[10*31+15],255);assert.equal(b.projectedProtection[10*31+7],255);
 assert.equal(b.projectedProtection[10*31+15],0);assert.equal(b.unverifiedMask[10*31+7],255);
 assert.equal(b.protectionStatus,'REVIEW_ONLY_UNVERIFIED');
 assert.throws(()=>renderGaussianScene(sc,{sourceProtection:{...sourceProtection,sourceSha:'b'.repeat(64)}}),/PROTECTION_SOURCE_MISMATCH/);
});
test('separate native uncertainty follows depth, cannot remove geometric risk, and is occluded',()=>{
 const near={...s(0,1,[255,0,0]),sourcePixel:[15,10]},far={...s(-.4,2,[0,0,255]),sourcePixel:[11,10]};
 const sc={...scene([far,near]),sourceSize:[62,42]},a=new Uint8Array(62*42),b=new Uint8Array(a.length);
 // Single native pixels, deliberately smaller than a preview cell.
 a[20*62+30]=255;b[20*62+22]=255;
 const map=pixels=>({sourceSha:sc.sourceSha,width:62,height:42,pixels});
 const first=renderGaussianScene(sc,{sourceProtection:map(a),sourceUncertainty:map(b)});
 assert.equal(first.projectedProtection[10*31+15],255);assert.equal(first.projectedUncertainty[10*31+11],255);
 const shifted=renderGaussianScene(sc,{translation:[.4,0,0],sourceProtection:map(a),sourceUncertainty:map(b)});
 assert.equal(shifted.projectedProtection[10*31+7],255);assert.equal(shifted.projectedUncertainty[10*31+7],0);
 const bare=renderGaussianScene(sc,{translation:[.4,0,0]});
 assert.deepEqual(shifted.rgba,bare.rgba);assert.deepEqual(shifted.unknownMask,bare.unknownMask);
 assert.ok(shifted.unverifiedMask.every(v=>v===255));
 b[0]=1;assert.throws(()=>renderGaussianScene(sc,{sourceUncertainty:map(b)}),/UNCERTAINTY_NOT_BINARY/);
 assert.throws(()=>renderGaussianScene(sc,{sourceUncertainty:{...map(b),sourceSha:'b'.repeat(64)}}),/UNCERTAINTY_SOURCE_MISMATCH/);
});
test('noninteger grid ratios assign thin strokes by pixel center on both axes',()=>{
 const sc={...scene([]),sourceSize:[47,32]};
 for(const [x,y] of [[0,0],[1,1],[3,2],[2,3],[23,16],[46,31]]){
  const gx=Math.floor((x+.5)*31/47),gy=Math.floor((y+.5)*21/32);
  sc.splats=[{...s(0,1,[1,2,3]),sourcePixel:[gx,gy]}];
  const pixels=new Uint8Array(47*32);pixels[y*47+x]=255;
  const map={pixels,width:47,height:32,sourceSha:sc.sourceSha};
  const r=renderGaussianScene(sc,{sourceProtection:map,sourceUncertainty:map});
  assert.equal(r.projectedProtection[325],255);assert.equal(r.projectedUncertainty[325],255);
  if(x===3&&y===2){
   sc.splats[0].sourcePixel=[1,1];
   assert.ok(renderGaussianScene(sc,{sourceProtection:map}).projectedProtection.every(v=>v===0));
  }
 }
});
test('native framing distinguishes two strokes in one splat, missing and ambiguous depth',()=>{
 const g={...s(0,1,[1,2,3]),sourcePixel:[15,10]},pixels=new Uint8Array(62*42);
 pixels[20*62+30]=pixels[20*62+31]=pixels[0]=255;
 const sourceProtection={sourceSha:scene([]).sourceSha,width:62,height:42,pixels};
 const probe=(splats,options={})=>renderGaussianScene(scene(splats),{sourceProtection,...options}).nativeFraming;
 assert.deepEqual(probe([g],{shift:[15.25,0]}),{total:3,inFrame:1,outside:1,behind:0,unresolved:1});
 assert.equal(probe([g],{shift:[-15.25,0]}).inFrame,2);
 assert.equal(probe([g,g]).unresolved,3);
 assert.equal(probe([g],{translation:[0,0,1]}).behind,2);
 assert.equal(probe([g],{width:62,height:42,shift:[30.5,0]}).outside,1);
});
test('native framing uses source depth and orbit center for parallax',()=>{
 const pixels=new Uint8Array(31*21);pixels[325]=255;
 const sourceProtection={sourceSha:scene([]).sourceSha,width:31,height:21,pixels};
 const probe=(z,pivot)=>renderGaussianScene(scene([{...s(0,z,[1,2,3]),sourcePixel:[15,10]}]),
  {sourceProtection,pivot,yaw:45}).nativeFraming;
 assert.equal(probe(1,[0,0,0]).outside,1);
 assert.equal(probe(1,[0,0,1]).inFrame,1);
 assert.equal(probe(4,[0,0,1]).inFrame,1);
 assert.equal(probe(.25,[0,0,1]).outside,1);
});
test('coverage and depth flags stay independent before byte alpha rounding',()=>{
 const center=10*31+15;
 for(const [opacity,edge,expected] of [[1,false,0],[.8499,false,1],[1,true,2],[.6,true,3],[.049,true,1]]){
  const r=renderGaussianScene(scene([{...s(0,1,[1,2,3],edge),opacity}]));
  assert.equal(r.riskCause[center],expected);
  assert.equal(r.riskCause[0],1);
  assert.ok(r.unknownMask.every((v,i)=>v===(r.riskCause[i]?255:0)));
  assert.ok(r.unverifiedMask.every(v=>v===255));
 }
});
test('same-ray depth sensitivity uses native units and ignores principal point shift',()=>{
 const pixels=new Uint8Array(62*42);pixels[20*62+30]=255;
 const sourceProtection={sourceSha:scene([]).sourceSha,width:62,height:42,pixels};
 const splats=[[15,10,1],[14,10,1],[16,10,2],[15,9,1],[15,11,1]].map(([x,y,z])=>
  ({...s((x-15)*z/20,z,[30,60,90]),mean:[(x-15)*z/20,(y-10)*z/20,z],sourcePixel:[x,y]}));
 const probe=(opts={},gs=splats)=>renderGaussianScene(scene(gs),{sourceProtection,...opts}).depthSensitivity;
 assert.equal(probe({yaw:8,roll:2,shift:[5,0]}).underOne,1);
 assert.equal(probe({translation:[.06,0,0]}).oneOrMore,1);
 assert.equal(probe({translation:[.06,0,0],width:62,height:42,shift:[-4,9]}).oneOrMore,1);
 assert.equal(probe({translation:[.06,0,0],focalScale:.5}).underOne,1);
 assert.equal(probe({yaw:8,pivot:[0,0,2]}).oneOrMore,1);
 assert.equal(probe({translation:[0,0,1.1]}).unresolved,1);
 assert.equal(probe({},splats.slice(0,4)).unresolved,1);
 assert.equal(probe({},[...splats,splats[2]]).unresolved,1);
});
test('depth neighbourhood never wraps between rows',()=>{
 const pixels=new Uint8Array(31*21);pixels[31]=255;
 const splats=[[0,1,1],[0,0,1],[0,2,1],[1,1,1],[30,0,3]].map(([x,y,z])=>
   ({...s(0,z,[1,2,3]),sourcePixel:[x,y]}));
 const sourceProtection={sourceSha:scene([]).sourceSha,width:31,height:21,pixels};
 assert.deepEqual(renderGaussianScene(scene(splats),{sourceProtection}).depthSensitivity,
   {noJump:1,underOne:0,oneOrMore:0,unresolved:0});
});
test('framing hint uses absolute slider coordinates and withholds infeasible fits',()=>{
 const pixels=new Uint8Array(31*21);pixels[325]=255;
 const sourceProtection={sourceSha:scene([]).sourceSha,width:31,height:21,pixels};
 const g={...s(0,1,[1,2,3]),sourcePixel:[15,10]};
 const probe=(opts,gs=[g])=>renderGaussianScene(scene(gs),{sourceProtection,...opts});
 const r=probe({shift:[25,-19]});
 assert.deepEqual(r.framingShift,[15,-10]);
 assert.equal(probe({shift:r.framingShift}).nativeFraming.outside,0);
 assert.equal(probe({translation:[4,0,0]}).framingShift,null);
 assert.equal(probe({translation:[0,0,2]}).framingShift,null);
 pixels[0]=255;
 assert.equal(probe({shift:[25,0]}).framingShift,null);
});
function ownershipProbe(mask,options={},depth=[1,1,1,1],reverse=false){
 const sc={...scene([]),width:2,height:2,intrinsics:{fx:1,fy:1,cx:0,cy:0}};
 sc.splats=depth.flatMap((z,i)=>z?[{...s(0,z,[50,50,50]),sourcePixel:[i%2,i>>1],mean:[(i%2)*z,(i>>1)*z,z]}]:[]);
 if(reverse)sc.splats.reverse();
 const sourceProtection={sourceSha:sc.sourceSha,width:2,height:2,pixels:Uint8Array.from(mask)};
 return renderGaussianScene(sc,{sourceProtection,...options});
}
test('native ownership counts unprotected occluders and contested protected winners',()=>{
 const pose={translation:[2,0,0],shift:[1,0]},depth=[2,1,2,1];
 for(const reverse of [false,true]){
  const far=ownershipProbe([255,0,255,0],pose,depth,reverse);
  assert.equal(far.nativeFraming.inFrame,2);
  assert.deepEqual(far.nativeOwnership,{status:'REVIEW_ONLY_UNVERIFIED',retained:0,contested:0,collisionLoss:2});
  const near=ownershipProbe([0,255,0,255],pose,depth,reverse);
  assert.deepEqual(near.nativeOwnership,{status:'REVIEW_ONLY_UNVERIFIED',retained:2,contested:2,collisionLoss:0});
  assert.ok(near.unverifiedMask.every(v=>v===255));
 }
});
test('ties retain lowest source index, while clipped samples count only in framing',()=>{
 const tie=ownershipProbe([255,255,255,255],{focalScale:.25});
 assert.deepEqual(tie.nativeOwnership,{status:'REVIEW_ONLY_UNVERIFIED',retained:1,contested:1,collisionLoss:3});
 assert.equal(ownershipProbe([0,255,0,0],{focalScale:.25}).nativeOwnership.retained,0);
 const moved=ownershipProbe([255,255,255,255],{shift:[1,0]});
 assert.equal(moved.nativeFraming.outside,2);
 assert.equal(moved.nativeOwnership.retained,2);
 assert.equal(moved.nativeOwnership.collisionLoss,0);
});
test('missing depth outside the protected mask cannot imply zero losses',()=>{
 const r=ownershipProbe([255,0,0,0],{},[1,1,1,null]);
 assert.equal(r.nativeFraming.inFrame,1);
 assert.deepEqual(r.nativeOwnership,{status:'DEPTH_HOLD'});
});
function largeOwnership(pixels,options={},depth=[1,1,1,1]){
 const sc={...scene([]),width:2,height:2,intrinsics:{fx:2,fy:2,cx:.5,cy:.5}};
 sc.splats=depth.flatMap((z,i)=>z?[{...s(0,z,[50,50,50]),sourcePixel:[i%2,i>>1],
  mean:[((i%2)-.5)*z/2,((i>>1)-.5)*z/2,z]}]:[]);
 return renderGaussianScene(sc,{sourceProtection:{sourceSha:sc.sourceSha,width:3000,height:3000,pixels},...options});
}
test('9 MP sparse destination ranks handle bit 31, word boundaries and last pixel',()=>{
 const pixels=new Uint8Array(9_000_000);
 for(const i of [0,1,30,31,32,63,64,8_999_999])pixels[i]=255;
 assert.deepEqual(largeOwnership(pixels).nativeOwnership,
   {status:'REVIEW_ONLY_UNVERIFIED',retained:8,contested:0,collisionLoss:0});
 assert.deepEqual(largeOwnership(pixels,{},[1,1,1,null]).nativeOwnership,{status:'DEPTH_HOLD'});
});
test('large sparse mask sees unmarked competitors and fully clipped selections',()=>{
 const pixels=new Uint8Array(9_000_000);pixels[1125]=pixels[1500+3000]=255;
 const r=largeOwnership(pixels,{translation:[-.25,0,0]},[1,2,1,2]);
 assert.deepEqual(r.nativeOwnership,{status:'REVIEW_ONLY_UNVERIFIED',retained:1,contested:1,collisionLoss:1});
 const off=largeOwnership(pixels,{shift:[4,0]});
 assert.equal(off.nativeFraming.outside,2);
 assert.deepEqual(off.nativeOwnership,{status:'REVIEW_ONLY_UNVERIFIED',retained:0,contested:0,collisionLoss:0});
});
test('dense 9 MP map reuses bounded buffers without dropping a second batch',()=>{
 const pixels=new Uint8Array(9_000_000).fill(255);
 assert.deepEqual(largeOwnership(pixels).nativeOwnership,
   {status:'REVIEW_ONLY_UNVERIFIED',retained:pixels.length,contested:0,collisionLoss:0});
});
