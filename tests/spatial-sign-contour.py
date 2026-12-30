"""Synthetic source-bound contour proof and direct-master integration."""
import copy,io,sys,uuid,unittest
from pathlib import Path
import numpy as np,tifffile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.master_mask_direct import direct_mask,sha
from spatial.sign_contour_patch import apply_contour_patch,valid_contour_proof
from spatial.sign_mask import transport_raster
from spatial.sign_witness_audit import valid_edit_proof
def fixture():
    rgb=np.full((96,128,3),60000,np.uint16)
    rgb[30:49,30:49]=[10000,16000,22000]
    rgb[49:52,53:56]=[10000,16000,22000] # disconnected, same colour
    rgb[33:36,75:95]=[10000,16000,22000] # separate outside contour
    arr=io.BytesIO();tifffile.imwrite(arr,rgb,photometric='rgb');raw=arr.getvalue();ms=sha(raw);job=str(uuid.uuid4());source='a'*64
    ctx=dict(job_id=job,source_sha256=source,revision_num=1,technical_master_ready=True,technical_qa=dict(job_id=job,source_sha256=source,master_sha256=ms,master_bytes=len(raw),technical_status='TECHNICAL_QA_PASS',master_bit_depth=16,width=128,height=96,HDR_applied=False,generative_processing=False))
    g=dict(schema='mg4k-master-sign-guide-v1',masterSha=ms,jobId=job,revision=1,size=[128,96],regions=[dict(polarity='dark',contrast=30,radius=5,include=[[[20,20],[100,20],[100,60],[20,60]]])])
    m,u,*_=direct_mask(raw,ctx,g)
    # Existing explicit edit proof is chained before the contour patch.
    g['pixelEdits']=dict(schema='mg4k-sign-pixel-edits-v1',baseMaskSha=sha(m.tobytes()),baseUncertaintySha=sha(u.tobytes()),
        points=[dict(id='existing',kind='letter',split='EDIT',x=80,y=34,rgb16=rgb[34,80].tolist())])
    m,u,*_=direct_mask(raw,ctx,g)
    box=[20,20,65,65];l,t,r,b=box;seed=lambda x,y:dict(x=x,y=y,rgb16=rgb[y,x].tolist())
    region=dict(id='star-review',kind='star',sampleBox=box,sampleSha=sha(rgb[t:b,l:r].astype('<u2').tobytes()),
        envelope=[[27,27],[58,27],[58,55],[27,55]],ambiguous=[[[38,38],[40,38],[40,40],[38,40]]],
        positiveSeeds=[seed(32,32),seed(45,34),seed(34,45)],negativeSeeds=[seed(22,22),seed(60,40),seed(52,30)])
    patch=dict(schema='mg4k-sign-contour-patch-v1',status='REVIEW_ONLY_UNVERIFIED',masterSha=ms,jobId=job,revision=1,size=[128,96],baseMaskSha=sha(m.tobytes()),baseUncertaintySha=sha(u.tobytes()),regions=[region])
    return rgb,raw,ctx,g,m,u,patch
class Contour(unittest.TestCase):
    def test_native_interior_and_no_fill_or_scope_leak(self):
        rgb,raw,ctx,g,m,u,p=fixture();g['contourPatch']=p
        out,risk,regions,encoded,proof=direct_mask(raw,ctx,g);c=proof['nativeContourPatch']
        self.assertEqual(out[36,36],255) # thick flat interior
        self.assertEqual(out[39,39],0);self.assertEqual(risk[39,39],255) # explicit ambiguity
        self.assertEqual(out[50,54],0);self.assertEqual(risk[50,54],255) # disconnected colour
        self.assertEqual(out[30,52],0);self.assertEqual(risk[30,52],0) # exact negative seed
        self.assertTrue(np.array_equal(out[:,65:],m[:,65:]))
        self.assertTrue(np.array_equal(risk[:,65:],u[:,65:]))
        self.assertTrue(np.array_equal(out,transport_raster(encoded,regions,(128,96))))
        self.assertTrue(valid_contour_proof(c,proof['maskSha'],proof['uncertaintySha'],proof['foregroundPixels'],proof['uncertainPixels'],96*128))
        self.assertTrue(valid_edit_proof(proof['explicitPixelEdits'],c['baseMaskSha'],c['baseUncertaintySha']))
        self.assertFalse(proof['handoffEligible'])
    def test_stale_seed_scope_and_forged_counts_fail(self):
        rgb,raw,ctx,g,m,u,p=fixture()
        def apply(z):return apply_contour_patch(rgb,m,u,z,sha(raw),ctx['job_id'],1)
        for key,val in [('baseMaskSha','b'*64),('revision',2),('masterSha','c'*64)]:
            bad=copy.deepcopy(p);bad[key]=val
            with self.assertRaisesRegex(ValueError,'LINEAGE'):apply(bad)
        bad=copy.deepcopy(p);bad['regions'][0]['positiveSeeds'][0]['rgb16']=[1,2,3]
        with self.assertRaisesRegex(ValueError,'SEED_SOURCE'):apply(bad)
        bad=copy.deepcopy(p);bad['regions'][0]['sampleSha']='d'*64
        with self.assertRaisesRegex(ValueError,'SAMPLE_HASH'):apply(bad)
        bad=copy.deepcopy(p);bad['regions'][0]['ambiguous']=[[[31,31],[33,31],[33,33],[31,33]]]
        with self.assertRaisesRegex(ValueError,'SEED_SCOPE'):apply(bad)
        bad=copy.deepcopy(p);bad['regions'].append(dict(bad['regions'][0],id='overlap'))
        with self.assertRaisesRegex(ValueError,'SCOPE_OVERLAP'):apply(bad)
        out,risk,z=apply(p);args=(sha(out.tobytes()),sha(risk.tobytes()),int(np.count_nonzero(out)),int(np.count_nonzero(risk)),rgb.shape[0]*rgb.shape[1])
        for key,val in [('scopePixels',1),('addedForeground',9999),('handoffEligible',True),('baseMaskSha',args[0]),('regions',[])]:
            bad=copy.deepcopy(z);bad[key]=val;self.assertFalse(valid_contour_proof(bad,*args))
if __name__=='__main__':unittest.main()
