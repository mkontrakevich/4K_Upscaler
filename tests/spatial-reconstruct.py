import sys
import hashlib
import tempfile
import unittest
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.reconstruct import bind_reconstruction_lineage, scene_from_depth
from spatial.source_raster import read_bytes, preview_information, require_informative_preview, review_preview, review_raster

class SceneTests(unittest.TestCase):
    def build(self, d):
        return scene_from_depth(np.full((3,4,3),123,dtype=np.uint8),d,dict(fx=10,fy=10,cx=1.5,cy=1),'a'*64,'b'*64)
    def test_backprojection_lineage_and_edges(self):
        scene=self.build(np.tile([.1,.1,.9,.9],(3,1)))
        self.assertEqual(scene['status'],'REVIEW_ONLY')
        self.assertFalse(scene['metricScaleVerified'])
        self.assertFalse(scene['opticsVerified'])
        self.assertEqual(scene['sourceSha'],'a'*64)
        self.assertEqual(len(scene['splats']),12)
        for splat in scene['splats']:
            x,y,z=splat['mean']; u,v=splat['sourcePixel']
            self.assertAlmostEqual(10*x/z+1.5,u)
            self.assertAlmostEqual(10*y/z+1,v)
            self.assertGreater(np.linalg.det(splat['covariance']),0)
        self.assertGreater(scene['splats'][0]['mean'][2],scene['splats'][3]['mean'][2])
        self.assertTrue(scene['splats'][1]['depthEdge'])
    def test_reject_flat_and_nonfinite_depth(self):
        for bad in (np.ones((3,4)),np.full((3,4),np.nan)):
            with self.assertRaises(ValueError): self.build(bad)
    def test_dsc09818_size_class_uses_bounded_preview_and_full_lineage(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'synthetic-7028x4688.jpg'
            image=Image.new('RGB',(7028,4688),(17,31,47))
            image.save(path,'JPEG',quality=82)
            image.close()
            preview,size,source_sha=review_preview(path,64)
            self.assertEqual(size,(7028,4688))
            self.assertEqual(preview.size,(64,43))
            with path.open('rb') as stream:
                self.assertEqual(source_sha,hashlib.file_digest(stream,'sha256').hexdigest())
            self.assertLessEqual(preview.width*preview.height,64*64)
    def test_existing_small_raster_preview_is_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'existing.jpg'
            pixels=np.arange(320*240*3,dtype=np.uint8).reshape(240,320,3)
            Image.fromarray(pixels).save(path,'JPEG',quality=91)
            expected=review_raster(read_bytes(path))
            expected.thumbnail((96,96),Image.Resampling.LANCZOS)
            actual,size,_=review_preview(path,96)
            self.assertEqual(size,(320,240))
            self.assertEqual(actual.tobytes(),expected.tobytes())
    def test_nearly_black_display_codes_fail_closed_without_auto_exposure(self):
        low=Image.fromarray(np.zeros((64,96,3),dtype=np.uint8))
        evidence=preview_information(low)
        self.assertEqual(evidence,{'blackFraction':1.0,'p50':0.0,'p99':0.0})
        with self.assertRaisesRegex(ValueError,'RECON_PREVIEW_INFORMATION_HOLD'):
            require_informative_preview(low)
        visible=Image.fromarray(np.full((64,96,3),(17,31,47),dtype=np.uint8))
        self.assertEqual(require_informative_preview(visible)['blackFraction'],0.0)
    def test_source_bound_display_lineage_stays_review_only(self):
        import json
        import tifffile
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);display=root/'display.png';original=root/'source.arw';tech=root/'tech.tif';receipt=root/'lineage.json'
            Image.new('RGB',(12,8),(20,30,40)).save(display)
            original.write_bytes(b'local raw fixture')
            tifffile.imwrite(tech,np.full((8,12,3),1024,dtype=np.uint16),photometric='rgb',compression=None)
            def sha(path):
                with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
            data={'schema':'mg4k-reconstruction-lineage-v1','originalSha':sha(original),'technicalMasterSha':sha(tech),
                'displaySha':sha(display),'displaySize':[12,8],'technicalMasterSize':[12,8],
                'displayPolicy':'MANUAL_SOURCE_BOUND_DISPLAY_V1','approval':{'decision':'PENDING','scope':'RECONSTRUCTION_DISPLAY_ONLY','artifactSha':None,'approvedBy':None,'approvedAt':None}}
            receipt.write_text(json.dumps(data))
            scene={'sourceSha':sha(display),'sourceSize':[12,8]}
            bound=bind_reconstruction_lineage(scene,display,original,tech,receipt)
            self.assertEqual(bound['inputApproval'],'PENDING');self.assertFalse(bound['handoffEligible'])
            self.assertFalse(bound['reconstructionLineage']['approvalIdentityVerified'])
            data['approval']={'decision':'APPROVED','scope':'RECONSTRUCTION_DISPLAY_ONLY','artifactSha':'b'*64,
                'approvedBy':'manual-review-fixture','approvedAt':'2026-12-20T00:00:00Z'};receipt.write_text(json.dumps(data))
            approved=bind_reconstruction_lineage({'sourceSha':sha(display),'sourceSize':[12,8]},display,original,tech,receipt)
            self.assertEqual(approved['inputApproval'],'APPROVED');self.assertFalse(approved['handoffEligible'])
            data['approval']['approvedAt']='2026-19-39T99:00:00Z';receipt.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,'RECON_LINEAGE_MISMATCH_HOLD'):
                bind_reconstruction_lineage({'sourceSha':sha(display),'sourceSize':[12,8]},display,original,tech,receipt)
            data['approval']={'decision':'PENDING','scope':'RECONSTRUCTION_DISPLAY_ONLY','artifactSha':None,'approvedBy':None,'approvedAt':None}
            data['displaySha']='a'*64;receipt.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,'RECON_LINEAGE_MISMATCH_HOLD'):
                bind_reconstruction_lineage({'sourceSha':sha(display),'sourceSize':[12,8]},display,original,tech,receipt)
            with self.assertRaisesRegex(ValueError,'RECON_LINEAGE_TRIPLET_REQUIRED'):
                bind_reconstruction_lineage({},display,original,None,receipt)

if __name__=='__main__': unittest.main()


