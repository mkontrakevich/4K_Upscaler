import test from "node:test";
import assert from "node:assert/strict";
import {cameraPose,projectGaussian,spatialReviewGate} from "../src/gaussian_camera.mjs";
const K={fx:100,fy:100,cx:50,cy:40};
const gaussian=(mean)=>({mean,covariance:[[.01,0,0],[0,.01,0],[0,0,.01]]});
const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-8,`${a} != ${b}`);
test("source pose projects known center and anisotropic covariance",()=>{
  const r=projectGaussian(gaussian([0,0,2]),cameraPose(),K);
  assert.deepEqual(r.pixel,[50,40]);near(r.covariance[0][0],25.25);
});
test("translated camera causes depth-dependent parallax",()=>{
  const c=cameraPose({translation:[.1,0,0]});
  near(projectGaussian(gaussian([0,0,1]),c,K).pixel[0],40);
  near(projectGaussian(gaussian([0,0,2]),c,K).pixel[0],45);
});
test("orbit preserves anchor projection and changes actual camera center",()=>{
  const pivot=[0,0,3],c=cameraPose({pivot,yaw:25,pitch:10});
  assert.notDeepEqual(c.center,[0,0,0]);
  const r=projectGaussian(gaussian(pivot),c,K);near(r.pixel[0],50);near(r.pixel[1],40);
});
test("roll rotates the camera coordinate basis",()=>{
  const r=projectGaussian(gaussian([1,0,2]),cameraPose({roll:90}),K);
  near(r.pixel[0],50);near(r.pixel[1],-10);
});
test("invalid inputs and behind-camera splats are rejected",()=>{
  assert.throws(()=>cameraPose({yaw:NaN}),/INVALID_CAMERA_POSE/);
  assert.equal(projectGaussian(gaussian([0,0,-1]),cameraPose(),K),null);
  assert.throws(()=>projectGaussian({...gaussian([0,0,2]),covariance:[[1,2,0],[2,1,0],[0,0,1]]},cameraPose(),K),/INVALID_COVARIANCE/);
});
test("uncertain geometry cannot masquerade as approved master",()=>{
  const h="a".repeat(64),base={sourceSha:h,sceneSourceSha:h,unseenFraction:0,protectedOverlap:0};
  assert.equal(spatialReviewGate(base).reason,"METRIC_SCALE_UNVERIFIED");
  assert.equal(spatialReviewGate({...base,calibrationVerified:true}).status,"REVIEW");
  assert.equal(spatialReviewGate({...base,unseenFraction:.1}).reason,"UNSEEN_CONTENT");
  assert.equal(spatialReviewGate({...base,protectedOverlap:.01}).status,"HOLD");
  assert.equal(spatialReviewGate({...base,sceneSourceSha:"b".repeat(64)}).status,"HOLD");
});
