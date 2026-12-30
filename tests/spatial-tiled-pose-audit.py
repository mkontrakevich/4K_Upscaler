import json,sys,tempfile,unittest
from pathlib import Path
import numpy as np,tifffile
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from spatial.tiled_pose_audit import (project,audit_reduced,native_mmap,
    reduced_reference,gamma_reference,file_sha,FORMATS,MASK_FORMATS)
from spatial.native_pose_audit import native_projection,EMPTY
from spatial.reconstruct import scene_from_depth,MODEL_FILES

def pose(**kw):
    return dict(yaw=0,pitch=0,roll=0,pivot=[0,0,0],translation=[0,0,0],shift=[0,0],focalScale=1)|kw

class TiledAudit(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.rgb=np.arange(24*32*3,dtype=np.uint16).reshape(24,32,3)*27
        self.depth=np.tile(np.linspace(1,4,8),(6,1))
        self.edges=np.zeros_like(self.depth,bool);self.edges[:,3]=True
        self.k=dict(fx=8.,fy=8.,cx=3.5,cy=2.5)
        self.m=np.zeros((24,32),np.uint8);self.m[1:12,4:15]=255
        self.u=np.zeros_like(self.m);self.u[12:20,4:15]=255
    def parity(self,p,block):
        o,c,_,_=native_projection(self.rgb,self.m.ravel(),self.u.ravel(),self.depth,self.edges,self.k,p)
        path=self.root/f'result-{block}'
        counts,hashes=project(self.rgb,self.depth,self.edges,self.k,p,path,self.m,self.u,block=block)
        self.assertEqual(c,counts)
        for key,(dtype,n) in (FORMATS|MASK_FORMATS).items():
            actual=np.fromfile(path/key,dtype=dtype).reshape(o[key].shape)
            np.testing.assert_array_equal(actual,o[key])
            self.assertEqual(hashes[key],file_sha(path/key))
        self.assertFalse(any(path.glob('.*.tmp')))
    def test_identity_across_blocks(self):
        self.parity(pose(),19)
    def test_pose_occlusions_across_blocks_independent_parity(self):
        p=pose(yaw=8,pitch=-4,roll=2,pivot=[0,0,2],translation=[.05,.05,.05],shift=[1,0],focalScale=.55)
        self.parity(p,7);self.parity(p,127)
    def test_mask_absence_is_not_empty_mask(self):
        path=self.root/'without'
        stats,hashes=project(self.rgb,self.depth,self.edges,self.k,pose(),path,block=17)
        self.assertNotIn('sourceForeground',stats);self.assertNotIn('foreground.bin',hashes)
        self.assertFalse((path/'foreground.bin').exists())
        self.assertEqual(stats['selected'],self.rgb.shape[0]*self.rgb.shape[1])
    def test_invalid_mask_and_existing_output_rejected(self):
        with self.assertRaisesRegex(ValueError,'TILED_MASK_PAIR_HOLD'):
            project(self.rgb,self.depth,self.edges,self.k,pose(),self.root/'bad',self.m)
        self.m[0,0]=1
        with self.assertRaisesRegex(ValueError,'TILED_MASK_BINARY_HOLD'):
            project(self.rgb,self.depth,self.edges,self.k,pose(),self.root/'bad',self.m,self.u)
        with self.assertRaises(FileExistsError):
            project(self.rgb,self.depth,self.edges,self.k,pose(),self.root)
    def fixture(self):
        f=self.root/'native.tif';tifffile.imwrite(f,self.rgb,photometric='rgb')
        ref=self.root/'reference.png';im=reduced_reference(self.rgb,16);im.save(ref)
        g=im.copy();g.thumbnail((8,8),Image.Resampling.LANCZOS)
        scene=scene_from_depth(np.asarray(g),np.tile(np.arange(8),(6,1)),self.k,file_sha(ref),MODEL_FILES['model.safetensors'])
        scene['sourceSize']=list(im.size)
        s=self.root/'scene.json';s.write_text(json.dumps(scene))
        return f,ref,s
    def test_reduced_reference_exact_and_distinct_hashes(self):
        f,ref,s=self.fixture()
        q=audit_reduced(f,ref,s,pose(),self.root/'audit')
        self.assertTrue(q['exactReducedReference']);self.assertFalse(q['handoffEligible'])
        self.assertEqual(q['sceneSourceSha'],q['referenceSha']);self.assertNotEqual(q['nativeSha'],q['referenceSha'])
        self.assertEqual(q['protectionStatus'],'UNAVAILABLE_NO_MASK')
        self.assertEqual(q['pixelCounts']['holes'],0)
        self.assertEqual(q['pixelCounts']['unverified'],24*32)
    def test_wrong_reference_or_rehashed_wrong_scene_rgb_holds(self):
        f,ref,s=self.fixture();a=np.array(Image.open(ref));a[0,0,0]^=1;Image.fromarray(a).save(ref)
        with self.assertRaisesRegex(ValueError,'TILED_REFERENCE_PIXEL_MISMATCH'):
            audit_reduced(f,ref,s,pose(),self.root/'hold')
        f,ref,s=self.fixture();j=json.loads(s.read_text());j['splats'][0]['rgb'][0]^=1;s.write_text(json.dumps(j))
        with self.assertRaisesRegex(ValueError,'AUDIT_SCENE_SOURCE_SAMPLE_HOLD'):
            audit_reduced(f,ref,s,pose(),self.root/'hold')
    def test_technical_lineage_holds_without_matching_original_and_qa(self):
        f,ref,s=self.fixture();original=self.root/'source.arw';original.write_bytes(b'fixture only')
        qa=self.root/'qa.json'
        q=dict(job_id='11111111-2222-4333-8444-555555555555',source_sha256=file_sha(original),
            master_sha256=file_sha(f),master_bytes=f.stat().st_size,width=32,height=24,
            technical_status='TECHNICAL_QA_PASS',master_bit_depth=16,HDR_applied=False,
            virtual_exposures=False,local_HDR=False,generative_processing=False,
            human_visual_QA='PENDING',geometry_visual_review='PENDING',geometry='IDENTITY_NO_CORRECTION',
            qa_checks=dict(SOURCE_SHA256='PASS',TIFF_READBACK='PASS',HDR_ABSENT='PASS'))
        qa.write_text(json.dumps(q));r=audit_reduced(f,ref,s,pose(),self.root/'with-qa',original,qa)
        self.assertEqual(r['technicalLineage']['sourceSha'],file_sha(original))
        self.assertFalse(r['masterApproved']);self.assertFalse(r['handoffEligible'])
        # A neutral display preview is explicitly tied to the QA display white,
        # not treated as a tone-corrected RGB16 master.
        q['raw_display_white']=.5;qa.write_text(json.dumps(q))
        im=gamma_reference(self.rgb,16,.5);im.save(ref)
        g=im.copy();g.thumbnail((8,8),Image.Resampling.LANCZOS)
        scene=scene_from_depth(np.asarray(g),np.tile(np.arange(8),(6,1)),self.k,file_sha(ref),MODEL_FILES['model.safetensors'])
        scene['sourceSize']=list(im.size);s.write_text(json.dumps(scene))
        r=audit_reduced(f,ref,s,pose(),self.root/'gamma',original,qa,.5)
        self.assertEqual(r['referencePolicy'],'GLOBAL_DISPLAY_GAMMA_V1')
        with self.assertRaisesRegex(ValueError,'TILED_DISPLAY_QA_WHITE_HOLD'):
            audit_reduced(f,ref,s,pose(),self.root/'bad-white',original,qa,.6)
        q['source_sha256']='a'*64;qa.write_text(json.dumps(q))
        with self.assertRaisesRegex(ValueError,'TILED_TECH_LINEAGE_HOLD'):
            audit_reduced(f,ref,s,pose(),self.root/'bad-qa',original,qa)
        with self.assertRaisesRegex(ValueError,'TILED_TECH_PAIR_HOLD'):
            audit_reduced(f,ref,s,pose(),self.root/'bad-qa',original)
    def test_compressed_or_wrong_orientation_tiff_holds(self):
        f=self.root/'compressed.tif';tifffile.imwrite(f,self.rgb,photometric='rgb',compression='deflate')
        with self.assertRaisesRegex(ValueError,'TILED_NATIVE_RGB16_HOLD'):native_mmap(f)
        f=self.root/'rotated.tif';tifffile.imwrite(f,self.rgb,photometric='rgb',extratags=[(274,'H',1,3,False)])
        with self.assertRaisesRegex(ValueError,'TILED_NATIVE_RGB16_HOLD'):native_mmap(f)
if __name__=='__main__':unittest.main()
