import io,sys,unittest,uuid
from pathlib import Path
import cv2,numpy as np,tifffile
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.source_raster import native_tiff,review_raster
from spatial.master_mask_replay import replay,sha
from spatial.sign_mask import encode_native,transport_raster

def tiff(a,**kw):
    f=io.BytesIO();tifffile.imwrite(f,a,photometric='rgb',bigtiff=True,**kw);return f.getvalue()

def fixture(projective=False):
    a=np.random.default_rng(42).integers(0,256,(96,128,3),dtype=np.uint8)
    f=io.BytesIO();Image.fromarray(a).save(f,format='PNG');src=f.getvalue()
    mask=np.zeros(a.shape[:2],np.uint8);mask[20:32,25:80]=255;mask[60:70,65:100]=255
    rgb=a.astype(np.uint16)*257;h,w=mask.shape
    q={'job_id':str(uuid.uuid4()),'source_sha256':sha(src),'source_kind':'RASTER',
       'width':w,'height':h,'technical_status':'TECHNICAL_QA_PASS','master_bit_depth':16,
       'HDR_applied':False,'generative_processing':False,'geometry':'IDENTITY_NO_CORRECTION'}
    if projective:
        H=np.array([[1,.025,4],[.012,1,-2],[.0001,0,1]],np.float64)
        valid=cv2.warpPerspective(np.ones((h,w),np.uint8),H,(w,h),flags=cv2.INTER_NEAREST)
        rgb=cv2.warpPerspective(rgb,H,(w,h),flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
        rgb[valid==0]=32768
        q.update(geometry='AUTO_VERTICAL_PERSPECTIVE_CORRECTION',auto_vertical_perspective_correction={
            'status':'APPLIED','homography':H.tolist(),'canvas_review':{'status':'BACKGROUND_FILLED',
            'valid_mask_sha256':sha(valid.tobytes())}})
    master=tiff(rgb);q.update(master_sha256=sha(master),master_bytes=len(master))
    regions,encoded=encode_native(mask)
    manifest={'schema':'mg4k-source-protection-v1','coordinateSpace':'exif-oriented-source-pixels',
        'status':'REVIEW_ONLY_UNVERIFIED','foreground':255,'width':w,'height':h,'sourceSha':sha(src),
        'maskSha':sha(mask.tobytes()),'transportSha':sha(encoded.encode()),'regionCount':len(regions)}
    transport={'sourceSha':sha(src),'size':[w,h],'status':'REVIEW_ONLY_UNVERIFIED','regions':regions,'encoded':encoded}
    context={'job_id':q['job_id'],'source_sha256':sha(src),'revision_num':2,'technical_master_ready':True,
        'technical_qa':{'master_sha256':sha(master),'master_bytes':len(master)}}
    return [src,master,q,manifest,transport,mask.tobytes(),context]

class ReplayTest(unittest.TestCase):
    def test_identity_and_nontrivial_pose_of_technical_grid(self):
        for warp in (False,True):
            args=fixture(warp);m,u,r,e,proof=replay(*args)
            self.assertEqual(proof['revision'],2);self.assertTrue(proof['fullRasterExactReplay']);self.assertFalse(proof['handoffEligible'])
            self.assertTrue(np.array_equal(m,transport_raster(e,r,(128,96))))
            self.assertEqual(proof['masterMaskSha'],sha(m.tobytes()))
            if warp:
                self.assertGreater(proof['unknownPixels'],0)
                self.assertGreater(proof['protectedUncertaintyOverlap'],0)
                self.assertNotEqual(proof['sourceMaskSha'],proof['masterMaskSha'])
            else:
                self.assertEqual(proof['sourceMaskSha'],proof['masterMaskSha'])
                self.assertFalse(u.any())
    def test_same_size_and_rehashed_master_not_sufficient(self):
        args=fixture(True);a=native_tiff(args[1]);a[10,12,1]^=1
        args[1]=tiff(a);args[2].update(master_sha256=sha(args[1]),master_bytes=len(args[1]));args[6]['technical_qa'].update(master_sha256=sha(args[1]),master_bytes=len(args[1]))
        with self.assertRaisesRegex(ValueError,'PIXEL_MISMATCH'):replay(*args)
    def test_reject_wrong_mask_and_chain_and_validity(self):
        args=fixture(True);args[6]['job_id']=str(uuid.uuid4())
        with self.assertRaisesRegex(ValueError,'REVISION_CONTEXT'):replay(*args)
        args=fixture(True);args[3]['maskSha']='a'*64
        with self.assertRaisesRegex(ValueError,'MASK_LINEAGE'):replay(*args)
        args=fixture(True);args[2]['auto_geometry_correction']={'status':'APPLIED'}
        with self.assertRaisesRegex(ValueError,'CHAINED'):replay(*args)
        args=fixture(True);args[2]['auto_vertical_perspective_correction']['canvas_review']['valid_mask_sha256']='a'*64
        with self.assertRaisesRegex(ValueError,'VALID_MASK'):replay(*args)
        args=fixture();args[2]['auto_optics_correction']={'distortion':{'status':'APPLIED'}}
        with self.assertRaisesRegex(ValueError,'OPTICS'):replay(*args)
    def test_tiff_preview_deterministic_rgb_and_reject_orientation(self):
        a=np.array([[[0,32768,65535],[257,514,771]]],np.uint16)
        raw=tiff(a)
        self.assertTrue(np.array_equal(np.asarray(review_raster(raw)),[[[0,128,255],[1,2,3]]]))
        with self.assertRaisesRegex(ValueError,'RGB16_HOLD'):native_tiff(tiff(a,extratags=[(274,'H',1,3,False)]))
        with self.assertRaisesRegex(ValueError,'RGB16_HOLD'):native_tiff(tiff(a.astype(np.uint8)))

if __name__=='__main__':unittest.main()
