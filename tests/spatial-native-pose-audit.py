import copy,io,json,sys,unittest,subprocess
from pathlib import Path
import numpy as np,tifffile
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from spatial.native_pose_audit import audit,native_projection,pose_math,sha,EMPTY
from spatial.reconstruct import scene_from_depth,MODEL_FILES
from spatial.sign_mask import encode_native

def j(o):return json.dumps(o,separators=(',',':'),allow_nan=False).encode()
def fixture(pose=None):
    h,w=12,16;gh,gw=6,8
    rgb=np.arange(h*w*3,dtype=np.uint16).reshape(h,w,3)*113
    bio=io.BytesIO();tifffile.imwrite(bio,rgb,photometric='rgb');master=bio.getvalue();ms=sha(master)
    im=Image.fromarray(((rgb.astype(np.uint32)+128)//257).astype(np.uint8));im.thumbnail((gw,gw),Image.Resampling.LANCZOS)
    k=dict(fx=8.,fy=8.,cx=3.5,cy=2.5)
    d=np.tile(np.linspace(0,1,gw),(gh,1))
    scene=scene_from_depth(np.asarray(im),d,k,ms,MODEL_FILES['model.safetensors']);scene['sourceSize']=[w,h];scene_raw=j(scene)
    mask=np.zeros((h,w),np.uint8);mask[2:5,3:7]=255
    risk=np.zeros_like(mask);risk[5:7,3:7]=255
    r,e=encode_native(mask);transport=dict(sourceSha=ms,size=[w,h],status='REVIEW_ONLY_UNVERIFIED',regions=r,encoded=e)
    maskraw=mask.tobytes();riskraw=risk.tobytes();manifest=dict(schema='mg4k-source-protection-v1',status='REVIEW_ONLY_UNVERIFIED',coordinateSpace='exif-oriented-source-pixels',foreground=255,sourceSha=ms,maskSha=sha(maskraw),transportSha=sha(e.encode()),width=w,height=h,regionCount=len(r))
    job='11111111-2222-4333-8444-555555555555';source='a'*64
    q=dict(job_id=job,source_sha256=source,master_sha256=ms,master_bytes=len(master),width=w,height=h,master_bit_depth=16,technical_status='TECHNICAL_QA_PASS',HDR_applied=False,generative_processing=False)
    ctx=dict(job_id=job,source_sha256=source,revision_num=2,technical_master_ready=True,technical_qa=q)
    mr=dict(schema='mg4k-master-direct-mask-v1',status='REVIEW_ONLY_UNVERIFIED',handoffEligible=False,jobId=job,revision=2,jobSourceSha=source,masterSha=ms,width=w,height=h,maskSha=sha(maskraw),uncertaintySha=sha(riskraw),guideSha='b'*64,transportSha=manifest['transportSha'],foregroundPixels=int(np.count_nonzero(mask)),uncertainPixels=int(np.count_nonzero(risk)),fullRasterExactReplay=False,method='DIRECT_GUIDED_MASTER_GRID')
    pose=pose or dict(yaw=0,pitch=0,roll=0,pivot=[0,0,0],translation=[0,0,0],shift=[0,0],focalScale=1)
    # Independent reference, actual JS camera module used by the browser.
    script="""import {cameraPose} from './site/spatial/gaussian_camera.mjs';const {p,k}=JSON.parse(process.argv[1]);console.log(JSON.stringify({cameraPose:cameraPose(p),intrinsics:{fx:k.fx*p.focalScale,fy:k.fy*p.focalScale,cx:k.cx+p.shift[0],cy:k.cy+p.shift[1]}}));"""
    ref=json.loads(subprocess.check_output(['node','--input-type=module','-e',script,j(dict(p=pose,k=k)).decode()],cwd=ROOT))
    mr_raw=j(mr)
    pr=dict(schema='mg4k-spatial-review-receipt-v2',status='REVIEW_ONLY_UNVERIFIED',handoffEligible=False,metricScaleVerified=False,opticsVerified=False,jobId=job,revision=2,jobSourceSha=source,contextMasterSha=ms,sceneSourceKind='TECH_MASTER',sceneSourceSha=ms,sceneSha=sha(scene_raw),sourceProtectionSha=sha(maskraw),sourceUncertaintySha=sha(riskraw),masterMaskReceiptSha=sha(mr_raw),uncertaintyKind='DIRECT_CONTOUR',contextMasterApproved=False,width=gw,height=gh,requestedPose=pose,**ref)
    return [master,scene_raw,ctx,manifest,transport,maskraw,riskraw,mr_raw,j(pr)],rgb,mask,risk

class NativeAudit(unittest.TestCase):
    def test_identity_true_native_exact_and_all_unverified(self):
        args,rgb,mask,risk=fixture();outputs,q=audit(*args)
        np.testing.assert_array_equal(outputs['owner.u32le'],np.arange(mask.size,dtype=np.uint32))
        np.testing.assert_array_equal(outputs['rgb16le'].reshape(rgb.shape),rgb)
        np.testing.assert_array_equal(outputs['foreground.bin'].reshape(mask.shape),mask)
        np.testing.assert_array_equal(outputs['uncertain.bin'].reshape(risk.shape),risk)
        self.assertEqual(q['pixelCounts']['holes'],0);self.assertEqual(q['pixelCounts']['lostForeground'],0)
        self.assertEqual(q['pixelCounts']['unverified'],mask.size);self.assertFalse(q['handoffEligible'])
        self.assertTrue(np.all(outputs['unverified.bin']==255))
    def test_changed_pose_exact_owner_values_and_explicit_holes(self):
        p=dict(yaw=8,pitch=-3,roll=4,pivot=[0,0,2],translation=[.05,.05,.05],shift=[1,0],focalScale=1.12)
        args,rgb,mask,risk=fixture(p);o,q=audit(*args)
        owner=o['owner.u32le'];valid=owner!=EMPTY;idx=owner[valid]
        self.assertGreater(q['pixelCounts']['holes'],0)
        self.assertFalse(np.array_equal(owner,np.arange(mask.size)))
        np.testing.assert_array_equal(o['rgb16le'][valid],rgb.reshape(-1,3)[idx])
        np.testing.assert_array_equal(o['foreground.bin'][valid],mask.ravel()[idx])
        np.testing.assert_array_equal(o['uncertain.bin'][valid],risk.ravel()[idx])
        np.testing.assert_array_equal(o['unknown.bin']==255,~valid)
        self.assertTrue(np.all(o['georisk.bin'][~valid]==255));self.assertTrue(np.all(o['rgb16le'][~valid]==0))
        self.assertEqual(q['pixelCounts']['retainedForeground']+q['pixelCounts']['lostForeground'],q['pixelCounts']['sourceForeground'])
    def test_closer_spatial_sample_wins_not_input_order(self):
        # two coarse cells; translation causes multiple centers to meet. Verify
        # exact front owner vs independently enumerated target z values.
        rgb=np.arange(24,dtype=np.uint16).reshape(2,4,3);m=np.arange(8,dtype=np.uint8)%2*255;u=255-m
        depth=np.array([[1.,2.],[1.,2.]]);edges=np.zeros_like(depth,bool)
        k=dict(fx=2.,fy=2.,cx=.5,cy=.5)
        p=dict(yaw=0,pitch=0,roll=0,pivot=[0,0,0],translation=[1.,0,0],shift=[0,0],focalScale=1)
        o,q,_,_=native_projection(rgb,m,u,depth,edges,k,p)
        # use alternate compression pose with focal length <1 to force collision
        p['translation']=[0,0,0];p['focalScale']=.5
        o,q,_,_=native_projection(rgb,m,u,depth,edges,k,p)
        self.assertGreater(q['collisionTargets'],0)
        self.assertTrue(np.all(o['georisk.bin'][o['unknown.bin']==255]==255))
        self.assertEqual(q['selected']+q['holes'],8)
        self.assertEqual(q['projectedInputSamples'],8)
        # far samples must not win when a near one maps to the same target.
        ids=o['owner.u32le'];self.assertTrue(np.any(ids!=EMPTY));self.assertEqual(ids[1],0)
    def test_tampered_even_rehashed_scene_color_rejected(self):
        args,*_=fixture();s=json.loads(args[1]);s['splats'][0]['rgb'][0]^=1;args[1]=j(s)
        pr=json.loads(args[8]);pr['sceneSha']=sha(args[1]);args[8]=j(pr)
        with self.assertRaisesRegex(ValueError,'AUDIT_SCENE_SOURCE_SAMPLE_HOLD'):audit(*args)
    def test_revision_and_pose_math_fail_closed(self):
        args,*_=fixture();args[2]['revision_num']=3
        with self.assertRaisesRegex(ValueError,'AUDIT_MASK_RECEIPT_HOLD'):audit(*args)
        args,*_=fixture();p=json.loads(args[8]);p['cameraPose']['center']=[1,0,0];args[8]=j(p)
        with self.assertRaisesRegex(ValueError,'AUDIT_POSE_MATH_HOLD'):audit(*args)
    def test_mask_transport_and_uncertainty_mismatch(self):
        args,*_=fixture();args[6]=bytes([1])+args[6][1:]
        with self.assertRaisesRegex(ValueError,'AUDIT_MASK_BINARY_HOLD'):audit(*args)
        args,*_=fixture();args[4]['encoded']='invalid'
        with self.assertRaisesRegex(ValueError,'AUDIT_MASK_MANIFEST_HOLD'):audit(*args)
    def test_replay_schema_is_separate_and_overlap_checked(self):
        args,*_=fixture();m=json.loads(args[7]);p=json.loads(args[8])
        m.update(schema='mg4k-master-mask-replay-v1',sourceSha=m.pop('jobSourceSha'),masterMaskSha=m.pop('maskSha'),sourceMaskSha='c'*64,validSha='d'*64,fullRasterExactReplay=True,protectedUncertaintyOverlap=0)
        args[7]=j(m);p.update(masterMaskReceiptSha=sha(args[7]),uncertaintyKind='TECH_REPLAY_MIXED_OR_PADDING');args[8]=j(p)
        self.assertEqual(audit(*args)[1]['status'],'REVIEW_ONLY_UNVERIFIED')
        m['protectedUncertaintyOverlap']=1;args[7]=j(m)
        with self.assertRaisesRegex(ValueError,'AUDIT_MASK_RECEIPT_HOLD'):audit(*args)
if __name__=='__main__':unittest.main()
