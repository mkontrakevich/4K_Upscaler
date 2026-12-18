// MG4K spatial camera core. Input: measured/inferred Gaussian scene, never a flat image.
// Convention: source camera at origin, +X right, +Y down, +Z forward.
const finite = n => typeof n === "number" && Number.isFinite(n);
const vec = (v, n) => Array.isArray(v) && v.length === n && v.every(finite);
const dot = (a,b) => a.reduce((s,v,i)=>s+v*b[i],0);
const transpose = m => m[0].map((_,i)=>m.map(r=>r[i]));
const mul = (a,b) => a.map(r=>transpose(b).map(c=>dot(r,c)));
const mv = (m,v) => m.map(r=>dot(r,v));
const add = (a,b) => a.map((v,i)=>v+b[i]);
const sub = (a,b) => a.map((v,i)=>v-b[i]);
const radians = d => d*Math.PI/180;
const axis = (v,name) => {
  const c=Math.cos(radians(v)),s=Math.sin(radians(v));
  if(name==="x")return [[1,0,0],[0,c,-s],[0,s,c]];
  if(name==="y")return [[c,0,s],[0,1,0],[-s,0,c]];
  return [[c,-s,0],[s,c,0],[0,0,1]];
};
export function cameraPose({yaw=0,pitch=0,roll=0,pivot=[0,0,0],translation=[0,0,0]}={}) {
  if(![yaw,pitch,roll].every(finite)||!vec(pivot,3)||!vec(translation,3))throw Error("INVALID_CAMERA_POSE");
  const rotation=mul(mul(axis(yaw,"y"),axis(pitch,"x")),axis(roll,"z"));
  // Rotate camera center around scene anchor; optical-center rotation uses pivot=[0,0,0].
  const center=add(sub(pivot,mv(rotation,pivot)),translation);
  return {rotation,center};
}
export function projectGaussian(g,pose,k,{near=1e-4,minVariance=.25}={}) {
  if(!vec(g?.mean,3)||!Array.isArray(g.covariance)||g.covariance.length!==3||!g.covariance.every(r=>vec(r,3)))throw Error("INVALID_GAUSSIAN");
  const S=g.covariance;
  for(let i=0;i<3;i++)for(let j=0;j<3;j++)if(Math.abs(S[i][j]-S[j][i])>1e-9)throw Error("INVALID_COVARIANCE");
  const [a,b,c]=S[0],[,d,e]=S[1],[,,f]=S[2];
  if(!(a>0&&a*d-b*b>0&&a*(d*f-e*e)-b*(b*f-c*e)+c*(b*e-c*d)>0))throw Error("INVALID_COVARIANCE");
  if(![k?.fx,k?.fy,k?.cx,k?.cy,near,minVariance].every(finite)||k.fx<=0||k.fy<=0||near<=0||minVariance<0)throw Error("INVALID_INTRINSICS");
  const rt=transpose(pose.rotation),[x,y,z]=mv(rt,sub(g.mean,pose.center));
  if(z<=near)return null;
  const J=[[k.fx/z,0,-k.fx*x/(z*z)],[0,k.fy/z,-k.fy*y/(z*z)]];
  const viewCov=mul(mul(rt,S),pose.rotation);
  const cov=mul(mul(J,viewCov),transpose(J));
  cov[0][0]+=minVariance;cov[1][1]+=minVariance;
  return {pixel:[k.fx*x/z+k.cx,k.fy*y/z+k.cy],depth:z,covariance:cov};
}
// Conservative evidence gate for review only. Never grants technical approval.
export function spatialReviewGate({sourceSha,sceneSourceSha,unseenFraction,protectedOverlap,calibrationVerified=false}={}) {
  if(!/^[a-f0-9]{64}$/.test(sourceSha??"")||sourceSha!==sceneSourceSha)return {status:"HOLD",reason:"SOURCE_LINEAGE"};
  if(![unseenFraction,protectedOverlap].every(v=>finite(v)&&v>=0&&v<=1))return {status:"HOLD",reason:"MASK_EVIDENCE"};
  if(protectedOverlap>0)return {status:"HOLD",reason:"PROTECTED_REGION_OCCLUSION"};
  if(unseenFraction>0)return {status:"REVIEW",reason:"UNSEEN_CONTENT"};
  return {status:"REVIEW",reason:calibrationVerified?"HUMAN_REVIEW_REQUIRED":"METRIC_SCALE_UNVERIFIED"};
}

