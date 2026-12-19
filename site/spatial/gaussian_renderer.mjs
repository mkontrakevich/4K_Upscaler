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
    if(protectedSample){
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
  return {riskCause,nativeFraming:depths?measureFraming(sourceProtection,depths,scene,pose,k,width,height):null,width,height,rgba,unknownMask,unverifiedMask,unseenFraction:unknown/n,projectedProtection,projectedUncertainty,protectionStatus:projectedProtection?"REVIEW_ONLY_UNVERIFIED":null,status:'REVIEW_ONLY',sourceSha:scene.sourceSha,pose,intrinsics:k};
}

// Same pixel-center rays and near plane as native_projection. Only bounds
// are measured here. No visibility, occlusion or contour acceptance.
function measureFraming({pixels,width:w,height:h},depths,scene,{rotation:r,center:c},k,width,height){
  const src=scene.intrinsics;
  const counts={total:0,outside:0,behind:0,unresolved:0,inFrame:0};
  for(let i=0;i<pixels.length;i++){
    if(!pixels[i])continue;
    counts.total++;
    const x=(2*(i%w)+1)*scene.width/(2*w),y=(2*Math.floor(i/w)+1)*scene.height/(2*h);
    const z=depths[Math.floor(y)*scene.width+Math.floor(x)];
    if(!(z>0)){counts.unresolved++;continue;}
    const X=(x-.5-src.cx)*z/src.fx-c[0],Y=(y-.5-src.cy)*z/src.fy-c[1],Z=z-c[2];
    const d=X*r[0][2]+Y*r[1][2]+Z*r[2][2];
    if(!Number.isFinite(d)){counts.unresolved++;continue;}
    if(d<=1e-4){counts.behind++;continue;}
    const u=k.fx*(X*r[0][0]+Y*r[1][0]+Z*r[2][0])/d+k.cx;
    const v=k.fy*(X*r[0][1]+Y*r[1][1]+Z*r[2][1])/d+k.cy;
    if(!Number.isFinite(u)||!Number.isFinite(v))counts.unresolved++;
    else if(u<-.5||u>=width-.5||v<-.5||v>=height-.5)counts.outside++;
    else counts.inFrame++;
  }
  return counts;
}
