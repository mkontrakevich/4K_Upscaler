import io,sys,unittest,uuid
from pathlib import Path
import numpy as np,tifffile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.master_mask_direct import direct_mask,sha
from spatial.sign_mask import transport_raster

def fixture():
    # Simulates a rendered MASTER after RAW, optics or tone changes. No
    # assumption about the dimensions or pixel values of the camera source.
    a=np.full((96,128,3),60000,np.uint16)
    a[30:34,25:90]=[10000,16000,22000]
    a[50:54,25:90]=[52000,52000,52000]
    stream=io.BytesIO();tifffile.imwrite(stream,a,photometric='rgb')
    raw=stream.getvalue();job=str(uuid.uuid4());source='a'*64
    q={'job_id':job,'source_sha256':source,'master_sha256':sha(raw),'master_bytes':len(raw),
       'technical_status':'TECHNICAL_QA_PASS','master_bit_depth':16,'width':128,'height':96,
       'HDR_applied':False,'generative_processing':False,'source_kind':'CAMERA_RAW',
       'geometry':'CHAINED_TRANSFORMS'}
    ctx={'job_id':job,'source_sha256':source,'revision_num':3,'technical_master_ready':True,'technical_qa':q}
    guide={'schema':'mg4k-master-sign-guide-v1','masterSha':sha(raw),'jobId':job,
       'revision':3,'size':[128,96],'regions':[{'polarity':'dark','contrast':40,'radius':7,
       'include':[[[15,20],[105,20],[105,65],[15,65]]]}]}
    return raw,ctx,guide

class DirectMaster(unittest.TestCase):
    def test_native_candidate_and_independent_uncertainty(self):
        a,c,g=fixture()
        m,u,r,e,p=direct_mask(a,c,g)
        self.assertTrue((m[30:34,25:90]==255).all())
        self.assertTrue((u[50:54,25:90]==255).all())
        self.assertFalse((m.astype(bool)&u.astype(bool)).any())
        self.assertTrue(np.array_equal(m,transport_raster(e,r,(128,96))))
        self.assertEqual(p['maskSha'],sha(m.tobytes()))
        self.assertEqual(p['uncertaintySha'],sha(u.tobytes()))
        self.assertEqual(p['revision'],3)
        self.assertFalse(p['handoffEligible'])
        self.assertFalse(p['fullRasterExactReplay'])
    def test_reject_stale_revision_and_guide_source(self):
        for k,v in [('revision',2),('jobId','stale'),('masterSha','b'*64),('size',[96,128])]:
            a,c,g=fixture();g[k]=v
            with self.assertRaisesRegex(ValueError,'GUIDE_CONTEXT'):direct_mask(a,c,g)
    def test_reject_mutated_master_and_qa(self):
        a,c,g=fixture()
        with self.assertRaisesRegex(ValueError,'LINEAGE'):direct_mask(a+b'0',c,g)
        for k,v in [('generative_processing',True),('HDR_applied',True),('master_bit_depth',8),('technical_status','HOLD'),('source_sha256','b'*64)]:
            a,c,g=fixture();c['technical_qa'][k]=v
            with self.assertRaisesRegex(ValueError,'LINEAGE'):direct_mask(a,c,g)
    def test_reject_invalid_qa_grid_and_context(self):
        a,c,g=fixture()
        c['technical_qa']['width']+=1
        with self.assertRaisesRegex(ValueError,'GRID'):direct_mask(a,c,g)
        c['technical_qa']=[]
        with self.assertRaisesRegex(ValueError,'LINEAGE'):direct_mask(a,c,g)
        with self.assertRaisesRegex(ValueError,'CONTEXT'):direct_mask(a,None,g)
    def test_explicit_native_edits_preserve_unedited_samples_and_transport(self):
        from spatial.source_raster import native_tiff
        a,c,g=fixture();m,u,*_=direct_mask(a,c,g);rgb=native_tiff(a)
        row=lambda id,kind,x,y:dict(id=id,kind=kind,split='EDIT',x=x,y=y,rgb16=rgb[y,x].tolist())
        g['pixelEdits']=dict(schema='mg4k-sign-pixel-edits-v1',baseMaskSha=sha(m.tobytes()),baseUncertaintySha=sha(u.tobytes()),
            points=[row('letter','letter',40,51),row('wire','wire',40,31)])
        out,unc,r,e,q=direct_mask(a,c,g)
        expected=m.copy();expected[51,40]=255;expected[31,40]=0
        self.assertTrue(np.array_equal(out,expected))
        self.assertTrue(np.array_equal(out,transport_raster(e,r,(128,96))))
        self.assertEqual(q['explicitPixelEdits']['addedForeground'],1)
        self.assertEqual(q['explicitPixelEdits']['removedForeground'],1)
        self.assertFalse(q['handoffEligible'])
    def test_reject_unrepresentable_empty_mask(self):
        a,c,g=fixture();g['regions'][0]['include']=[[[1,1],[9,1],[9,9],[1,9]]]
        with self.assertRaisesRegex(ValueError,'TILE_COUNT'):direct_mask(a,c,g)

if __name__=='__main__':unittest.main()
