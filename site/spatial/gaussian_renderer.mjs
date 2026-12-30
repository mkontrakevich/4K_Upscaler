import {cameraPose, projectGaussian} from './gaussian_camera.mjs';
// CPU reference rasterizer, front-to-back alpha composition of projected 3D covariance.
// Output is a diagnostic only; alpha is coverage, NOT a proof of known geometry.
export function renderGaussianScene(scene,{yaw=0,pitch=0,roll=0,pivot=[0,0,0],translation=[0,0,0],focalScale=1,shift=[0,0],width=scene.width,height=scene.height,sourceProtection=null,sourceUncertainty=null}={}) {
  const sha=/^[a-f0-9]{64}$/;
  if(scene.schema!=='mg4k-gaussian-visible-v1'||!sha.test(scene.sourceSha)||scene.status!=='REVIEW_ONLY'||!Array.isArray(scene.splats)||scene.splats.length>262144)throw Error('INVALID_SCENE');
  if(![scene.width,scene.height,width,height].every(x=>Number.isInteger(x)&&x>0&&x<=1024)||!Number.isFinite(focalScale)||focalScale<.25||focalScale>4||!Array.isArray(shift)||shift.length!==2||!shift.every(Number.isFinite))throw Error('INVALID_RENDER');
  const pose=cameraPose({yaw,pitch,roll,pivot,translation}),sx=width/scene.width,sy=height/scene.height;
  const k={fx:scene.intrinsics.fx*sx*focalScale,fy:scene.intrinsics.fy*sy*focalScale,cx:(scene.intrinsics.cx+.5)*sx-.5+shift[0],cy:(scene.intrinsics.cy+.5)*sy-.5+shift[1]};
  // A diagnostic protection map samples the *same* source raster and travels
  // with visible 3D splats, not a homography on the old 2D mask.
  function poolNative(map,label){
    if(!map)return null;
    const {sourceSha,width:mw,height:mh,pixels}=map;
    if(sourceSha!==scene.sourceSha||!Number.isInteger(mw)||!Number.isInteger(mh)||mw<1||mh<1||mw*mh>50_000_000||
       !(pixels instanceof Uint8Array)||pixels.length!==mw*mh)throw Error(label+'_SOURCE_MISMATCH');
    if(scene.sourceSize&&(!Array.isArray(scene.sourceSize)||scene.sourceSize.length!==2||scene.sourceSize[0]!==mw||scene.sourceSize[1]!==mh))throw Error(label+'_NATIVE_SIZE_MISMATCH');
    if(Math.abs(mw/mh-scene.width/scene.height)>Math.max(.02,2/scene.height))throw Error(label+'_ASPECT_MISMATCH');
    const grid=new Uint8Array(scene.width*scene.height);
    // Conservative pooling ensures even sub-grid strokes mark the sampled
    // cell. Such a preview cannot constitute a pixel-exact approval.
    for(let y=0;y<mh;y++)for(let x=0;x<mw;x++){
      const v=pixels[y*mw+x];if(v!==0&&v!==255)throw Error(label+'_NOT_BINARY');
      // Match native_projection: assign each sample by its pixel center.
      if(v)grid[Math.floor((2*y+1)*scene.height/(2*mh))*scene.width+Math.floor((2*x+1)*scene.width/(2*mw))]=1;
    }
    return grid;
  }
  const protectionGrid=poolNative(sourceProtection,'PROTECTION'),uncertaintyGrid=poolNative(sourceUncertainty,'UNCERTAINTY');
  // Keep the source depth even when the posed splat is culled. A visible
  // Gaussian tail cannot prove that a native stroke center stayed in frame.
  const depths=protectionGrid?new Float64Array(scene.width*scene.height):null;
  const items=[];
  for(const g of scene.splats){
    if(!Array.isArray(g.rgb)||g.rgb.length!==3||!g.rgb.every(x=>Number.isInteger(x)&&x>=0&&x<=255)||!Number.isFinite(g.opacity)||g.opacity<=0||g.opacity>1||typeof g.depthEdge!=='boolean')throw Error('INVALID_SPLAT_COLOR');
    let protectedSample=false, uncertainSample=false;
    if(protectionGrid||uncertaintyGrid){
      const xy=g.sourcePixel;
      if(!Array.isArray(xy)||xy.length!==2||!xy.every(Number.isInteger)||xy[0]<0||xy[0]>=scene.width||xy[1]<0||xy[1]>=scene.height)throw Error('PROTECTION_SPLAT_SOURCE_MISSING');
      const idx=xy[1]*scene.width+xy[0];
      protectedSample=!!protectionGrid?.[idx];uncertainSample=!!uncertaintyGrid?.[idx];
    }
    const p=projectGaussian(g,pose,k,{minVariance:.04});
    if(depths){
      const i=g.sourcePixel[1]*scene.width+g.sourcePixel[0];
      depths[i]=depths[i]===0&&g.mean[2]>0?g.mean[2]:NaN;
    }
    if(p)items.push({g,protectedSample,uncertainSample,...p});
  }
  items.sort((a,b)=>a.depth-b.depth);
  const n=width*height,alpha=new Float32Array(n),color=new Float32Array(n*3),risk=new Float32Array(n),protectedWeight=protectionGrid?new Float32Array(n):null,uncertainWeight=uncertaintyGrid?new Float32Array(n):null;
  let work=0;
  for(const {g,protectedSample,uncertainSample,pixel:[x,y],covariance:c} of items){
    const a=c[0][0],b=c[0][1],d=c[1][1],det=a*d-b*b;
    if(!Number.isFinite(det)||det<=0)throw Error('INVALID_PROJECTED_COVARIANCE');
    const xmin=Math.max(0,Math.ceil(x-3*Math.sqrt(a))),xmax=Math.min(width-1,Math.floor(x+3*Math.sqrt(a)));
    const ymin=Math.max(0,Math.ceil(y-3*Math.sqrt(d))),ymax=Math.min(height-1,Math.floor(y+3*Math.sqrt(d)));
    work+=Math.max(0,xmax-xmin+1)*Math.max(0,ymax-ymin+1);if(work>80_000_000)throw Error('RENDER_BUDGET_EXCEEDED');
    for(let py=ymin;py<=ymax;py++)for(let px=xmin;px<=xmax;px++){
      const idx=py*width+px;if(alpha[idx]>.999)continue;
      const u=px-x,v=py-y,q=(d*u*u-2*b*u*v+a*v*v)/det;if(q>9)continue;
      const weight=(1-alpha[idx])*g.opacity*Math.exp(-.5*q);alpha[idx]+=weight;
      for(let j=0;j<3;j++)color[idx*3+j]+=g.rgb[j]*weight;
      if(g.depthEdge)risk[idx]+=weight;
      if(protectedSample)protectedWeight[idx]+=weight;
      if(uncertainSample)uncertainWeight[idx]+=weight;
    }
  }
  const rgba=new Uint8ClampedArray(n*4),unknownMask=new Uint8Array(n),unverifiedMask=new Uint8Array(n).fill(255);
  const projectedProtection=protectionGrid?new Uint8Array(n):null,projectedUncertainty=uncertaintyGrid?new Uint8Array(n):null;
  // Bit 0: low optical coverage. Bit 1: depth-edge contribution.
  // Compute before alpha quantization. Both flags preserve the original HOLD.
  const riskCause=new Uint8Array(n);
  let unknown=0;
  for(let i=0;i<n;i++){
    const a=alpha[i];for(let j=0;j<3;j++)rgba[i*4+j]=a>0?color[i*3+j]/a:0;rgba[i*4+3]=255*a;
    // Low coverage and depth-edge contributions may hide disocclusion; never inpaint.
    riskCause[i]=(a<.85?1:0)|(risk[i]>.05?2:0);
    if(riskCause[i]){unknownMask[i]=255;unknown++;}
    if(projectedProtection&&protectedWeight[i]>.001)projectedProtection[i]=255;
    // Visible contributions only. Never collapse contour uncertainty into
    // geometric disocclusion or clear unknown/unverified pixels based on it.
    if(projectedUncertainty&&uncertainWeight[i]>.001)projectedUncertainty[i]=255;
  }
  const metrics=depths?measureFraming(sourceProtection,depths,scene,pose,k,width,height,shift):{nativeFraming:null,depthSensitivity:null};
  return {riskCause,...metrics,width,height,rgba,unknownMask,unverifiedMask,unseenFraction:unknown/n,projectedProtection,projectedUncertainty,protectionStatus:projectedProtection?"REVIEW_ONLY_UNVERIFIED":null,status:'REVIEW_ONLY',sourceSha:scene.sourceSha,pose,intrinsics:k};
}

// Compare the SAME native ray at both ends of a local depth discontinuity.
// This is a sensitivity probe, not a depth correction or visibility test.
// Match the four-neighbour log-depth criterion in spatial/reconstruct.py.
function depthInterval(depths,index,width){
  const z=depths[index],x=index%width;
  let lo=z,hi=z;
  for(const j of [x?index-1:-1,x+1<width?index+1:-1,index-width,index+width]){
    if(j<0||j>=depths.length)continue;
    const other=depths[j];
    if(!(other>0))return null;
    if(Math.abs(Math.log(z)-Math.log(other))>.10){
      lo=Math.min(lo,other);hi=Math.max(hi,other);
    }
  }
  return [lo,hi];
}

function measureFraming({pixels,width:w,height:h},depths,scene,{rotation:r,center:c},k,width,height,shift){
  const src=scene.intrinsics;
  const sensitivity={noJump:0,underOne:0,oneOrMore:0,unresolved:0};
  const ranges=new Map();
  // Camera center in the rotated basis. Principal point cancels out of
  // differences, so optical shift cannot masquerade as parallax.
  const C=[0,1,2].map(j=>c[0]*r[0][j]+c[1]*r[1][j]+c[2]*r[2][j]);
  function probe(index,x,y){
    if(!ranges.has(index))ranges.set(index,depthInterval(depths,index,scene.width));
    const range=ranges.get(index);
    if(!range)return "unresolved";
    const [lo,hi]=range;
    if(lo===hi)return "noJump";
    const rx=(x-.5-src.cx)/src.fx,ry=(y-.5-src.cy)/src.fy;
    const dx=rx*r[0][0]+ry*r[1][0]+r[2][0];
    const dy=rx*r[0][1]+ry*r[1][1]+r[2][1];
    const dz=rx*r[0][2]+ry*r[1][2]+r[2][2];
    const a=lo*dz-C[2],b=hi*dz-C[2];
    if(a<=1e-4||b<=1e-4)return "unresolved";
    const du=k.fx*w/width*((lo*dx-C[0])/a-(hi*dx-C[0])/b);
    const dv=k.fy*h/height*((lo*dy-C[1])/a-(hi*dy-C[1])/b);
    const distance=Math.hypot(du,dv);
    return !Number.isFinite(distance)?"unresolved":distance>=1?"oneOrMore":"underOne";
  }
  let minU=Infinity,minV=Infinity,maxU=-Infinity,maxV=-Infinity;
  const counts={total:0,outside:0,behind:0,unresolved:0,inFrame:0};
  for(let i=0;i<pixels.length;i++){
    if(!pixels[i])continue;
    counts.total++;
    const x=(2*(i%w)+1)*scene.width/(2*w),y=(2*Math.floor(i/w)+1)*scene.height/(2*h);
    const index=Math.floor(y)*scene.width+Math.floor(x),z=depths[index];
    sensitivity[z>0?probe(index,x,y):"unresolved"]++;
    if(!(z>0)){counts.unresolved++;continue;}
    const X=(x-.5-src.cx)*z/src.fx-c[0],Y=(y-.5-src.cy)*z/src.fy-c[1],Z=z-c[2];
    const d=X*r[0][2]+Y*r[1][2]+Z*r[2][2];
    if(!Number.isFinite(d)){counts.unresolved++;continue;}
    if(d<=1e-4){counts.behind++;continue;}
    const u=k.fx*(X*r[0][0]+Y*r[1][0]+Z*r[2][0])/d+k.cx;
    const v=k.fy*(X*r[0][1]+Y*r[1][1]+Z*r[2][1])/d+k.cy;
    if(!Number.isFinite(u)||!Number.isFinite(v)){counts.unresolved++;continue;}
    minU=Math.min(minU,u);maxU=Math.max(maxU,u);
    minV=Math.min(minV,v);maxV=Math.max(maxV,v);
    if(u<-.5||u>=width-.5||v<-.5||v>=height-.5)counts.outside++;
    else counts.inFrame++;
  }
  // Absolute integer slider positions, with half a preview pixel of margin.
  // Never apply them automatically or infer visibility from framing alone.
  function fit(min,max,size,current){
    const lower=Math.max(-40,Math.ceil(current-min));
    const upper=Math.min(40,Math.floor(current+size-1-max));
    return lower<=upper?Math.max(lower,Math.min(upper,Math.round(current))):null;
  }
  let framingShift=null;
  if(counts.outside&&!counts.unresolved&&!counts.behind){
    const sx=fit(minU,maxU,width,shift[0]),sy=fit(minV,maxV,height,shift[1]);
    if(sx!==null&&sy!==null)framingShift=[sx,sy];
  }
  const nativeOwnership=measureOwnership(pixels,w,h,depths,scene,r,c,k,width,height,counts);
  return {nativeFraming:counts,depthSensitivity:sensitivity,framingShift,nativeOwnership};
}

// Independent integer sample ownership, not Gaussian alpha compositing.
// Project ALL sources so even unprotected surfaces can displace sign samples.
// Above 8 MP, index only destinations reached by protected samples.
// Bitmap + rank table use 8 bytes per 32 native destinations.
function popcount32(x){
  x-= (x>>>1)&0x55555555;
  x=(x&0x33333333)+((x>>>2)&0x33333333);
  return Math.imul((x+(x>>>4))&0x0f0f0f0f,0x01010101)>>>24;
}
function measureOwnership(mask,w,h,depths,scene,r,c,k,width,height,framing){
  const n=w*h;

  if(!depths.every(z=>Number.isFinite(z)&&z>0))return {status:"DEPTH_HOLD"};
  const gw=scene.width,gh=scene.height;
  const lift=(a,sx,sy)=>({fx:a.fx*sx,fy:a.fy*sy,cx:(a.cx+.5)*sx-.5,cy:(a.cy+.5)*sy-.5});
  const src=lift(scene.intrinsics,w/gw,h/gh),dst=lift(k,w/width,h/height);
  const sparse=n>8_000_000;
  const bits=sparse?new Uint32Array(Math.ceil(n/32)):null;
  const rank=sparse?new Uint32Array(bits.length):null;
  const col=new Uint32Array(w);
  for(let x=0;x<w;x++)col[x]=Math.floor((2*x+1)*gw/(2*w));
  let nearest,flags;
  function scan(indexOnly,start,end){
    let projected=0;
    for(let y=0;y<h;y++){
      const row=Math.floor((2*y+1)*gh/(2*h))*gw;
      for(let x=0;x<w;x++){
        const protectedBit=mask[y*w+x]===255?1:0;
        if(indexOnly&&!protectedBit)continue;
        const z=depths[row+col[x]];
        const X=(x-src.cx)*z/src.fx-c[0],Y=(y-src.cy)*z/src.fy-c[1],Z=z-c[2];
        const d=X*r[0][2]+Y*r[1][2]+Z*r[2][2];
        if(!Number.isFinite(d))return {status:"DEPTH_HOLD"};
        if(d<=1e-4)continue;
        const u=dst.fx*(X*r[0][0]+Y*r[1][0]+Z*r[2][0])/d+dst.cx;
        const v=dst.fy*(X*r[0][1]+Y*r[1][1]+Z*r[2][1])/d+dst.cy;
        if(!Number.isFinite(u)||!Number.isFinite(v))return {status:"DEPTH_HOLD"};
        if(u<-.5||u>=w-.5||v<-.5||v>=h-.5)continue;
        let j=Math.floor(v+.5)*w+Math.floor(u+.5);
        if(sparse){
          const word=j>>>5,bit=1<<(j&31);
          if(indexOnly){bits[word]|=bit;projected++;continue;}
          if(!(bits[word]&bit))continue;
          j=rank[word]+popcount32(bits[word]&(bit-1));
          if(j<start||j>=end)continue;
          j-=start;
        }
        projected+=protectedBit;
        // Bit 0 marks a protected winner, bit 1 multiple contributors.
        // Source scan order preserves lowest native index on exact depth ties.
        if(nearest[j]===0||d<nearest[j]){
          flags[j]=(nearest[j]===0?0:2)|protectedBit;
          nearest[j]=d;
        }else flags[j]|=2;
      }
    }
    return projected;
  }
  let slots=n;
  if(sparse){
    const indexed=scan(true,0,0);
    if(typeof indexed!=="number")return indexed;
    if(indexed!==framing.inFrame)return {status:"FRAMING_HOLD"};
    slots=0;
    for(let i=0;i<bits.length;i++){
      rank[i]=slots;
      slots+=popcount32(bits[i]);
    }
  }
  // 6M winners + rank index at 50 MP fit within the old 72 MB buffer budget.
  // Dense protection may need several scans. Never truncate competitors.
  const capacity=sparse?Math.min(slots,6_000_000):slots;
  nearest=new Float64Array(capacity);
  flags=new Uint8Array(capacity);
  let retained=0,contested=0,projected=0;
  for(let start=0;start<slots;start+=capacity){
    const end=Math.min(slots,start+capacity);
    if(start){nearest.fill(0);flags.fill(0);}
    const count=scan(false,start,end);
    if(typeof count!=="number")return count;
    projected+=count;
    for(let j=0;j<end-start;j++){
      retained+=flags[j]&1;
      if(flags[j]===3)contested++;
    }
  }
  if(projected!==framing.inFrame)return {status:"FRAMING_HOLD"};
  return {status:"REVIEW_ONLY_UNVERIFIED",retained,contested,collisionLoss:projected-retained};
}
