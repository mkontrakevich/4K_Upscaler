import {cameraPose, projectGaussian} from './gaussian_camera.mjs';
// CPU reference rasterizer, front-to-back alpha composition of projected 3D covariance.
// Output is a diagnostic only; alpha is coverage, NOT a proof of known geometry.
export function renderGaussianScene(scene,{yaw=0,pitch=0,roll=0,pivot=[0,0,0],translation=[0,0,0],focalScale=1,shift=[0,0],width=scene.width,height=scene.height}={}) {
  const sha=/^[a-f0-9]{64}$/;
  if(scene.schema!=='mg4k-gaussian-visible-v1'||!sha.test(scene.sourceSha)||scene.status!=='REVIEW_ONLY'||!Array.isArray(scene.splats)||scene.splats.length>262144)throw Error('INVALID_SCENE');
  if(![scene.width,scene.height,width,height].every(x=>Number.isInteger(x)&&x>0&&x<=1024)||!Number.isFinite(focalScale)||focalScale<.25||focalScale>4||!Array.isArray(shift)||shift.length!==2||!shift.every(Number.isFinite))throw Error('INVALID_RENDER');
  const pose=cameraPose({yaw,pitch,roll,pivot,translation}),sx=width/scene.width,sy=height/scene.height;
  const k={fx:scene.intrinsics.fx*sx*focalScale,fy:scene.intrinsics.fy*sy*focalScale,cx:(scene.intrinsics.cx+.5)*sx-.5+shift[0],cy:(scene.intrinsics.cy+.5)*sy-.5+shift[1]};
  const items=[];
  for(const g of scene.splats){
    if(!Array.isArray(g.rgb)||g.rgb.length!==3||!g.rgb.every(x=>Number.isInteger(x)&&x>=0&&x<=255)||!Number.isFinite(g.opacity)||g.opacity<=0||g.opacity>1||typeof g.depthEdge!=='boolean')throw Error('INVALID_SPLAT_COLOR');
    const p=projectGaussian(g,pose,k,{minVariance:.04}); if(p)items.push({g,...p});
  }
  items.sort((a,b)=>a.depth-b.depth);
  const n=width*height,alpha=new Float32Array(n),color=new Float32Array(n*3),risk=new Float32Array(n);
  let work=0;
  for(const {g,pixel:[x,y],covariance:c} of items){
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
    }
  }
  const rgba=new Uint8ClampedArray(n*4),unknownMask=new Uint8Array(n),unverifiedMask=new Uint8Array(n).fill(255);
  let unknown=0;
  for(let i=0;i<n;i++){
    const a=alpha[i];for(let j=0;j<3;j++)rgba[i*4+j]=a>0?color[i*3+j]/a:0;rgba[i*4+3]=255*a;
    // Low coverage and depth-edge contributions may hide disocclusion; never inpaint.
    if(a<.85||risk[i]>.05){unknownMask[i]=255;unknown++;}
  }
  return {width,height,rgba,unknownMask,unverifiedMask,unseenFraction:unknown/n,status:'REVIEW_ONLY',sourceSha:scene.sourceSha,pose,intrinsics:k};
}
