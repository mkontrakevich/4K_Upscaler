"""Native wire crossings must remain unknown, including dark-on-dark overlap."""
import copy
from pathlib import Path
import sys
import unittest
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.sign_contour_patch import apply_contour_patch,valid_contour_proof,sha,_seed_connected

class Wire(unittest.TestCase):
    def setUp(self):
        self.rgb=np.full((24,32,3),60000,np.uint16)
        self.rgb[4:20,4:28]=12000
        self.mask=np.zeros((24,32),np.uint8)
        self.mask[4:20,4:28]=255
        self.risk=np.zeros_like(self.mask)
        def seed(x,y):return dict(x=x,y=y,rgb16=self.rgb[y,x].tolist())
        self.reg=dict(id='crossing',kind='star',sampleBox=[1,1,31,23],
            sampleSha=sha(self.rgb[1:23,1:31].astype('<u2').tobytes()),
            envelope=[[4,4],[27,4],[27,19],[4,19]],
            positiveSeeds=[seed(7,6),seed(8,7),seed(12,16)],
            negativeSeeds=[seed(2,2),seed(3,3),seed(29,20)],
            wirePaths=[dict(points=[[2,10],[15,10],[29,14]],radius=1)])
        self.patch=dict(schema='mg4k-sign-contour-patch-v1',status='REVIEW_ONLY_UNVERIFIED',
            masterSha='a'*64,jobId='fixture',revision=1,size=[32,24],
            baseMaskSha=sha(self.mask.tobytes()),baseUncertaintySha=sha(self.risk.tobytes()),regions=[self.reg])
    def run_patch(self):
        return apply_contour_patch(self.rgb,self.mask,self.risk,self.patch,'a'*64,'fixture',1)
    def test_equal_colour_and_bend(self):
        m,u,p=self.run_patch()
        for x,y in [(5,10),(15,10),(22,12),(27,13)]:
            self.assertEqual((m[y,x],u[y,x]),(0,255))
        self.assertEqual((m[10,2],u[10,2]),(0,0))
        self.assertEqual((m[6,7],m[16,12]),(255,255))
        self.assertTrue(np.array_equal(m|u,self.mask))
        self.assertFalse(p['handoffEligible'])
        self.assertTrue(valid_contour_proof(p,sha(m.tobytes()),sha(u.tobytes()),
            int(np.count_nonzero(m)),int(np.count_nonzero(u)),m.size))
        self.reg['wirePaths'][0]['radius']=2
        self.assertNotEqual(p['patchSha'],self.run_patch()[2]['patchSha'])
    def test_invalid_guides(self):
        for points,radius in [([[3,2],[9,2]],1),([[2,10],[2,10]],1),
            ([[0,10],[8,10]],2),([[2,10],[8,10]],True),([[2,10],[8,10]],9),
            ([[2,10],[8,10]],0),([[2,10]],1),([[2,10],[8,10.5]],2)]:
            self.reg['wirePaths']=[dict(points=points,radius=radius)]
            with self.assertRaisesRegex(ValueError,'CONTOUR_WIRE'):self.run_patch()
    def test_neither_seed_can_override_wire(self):
        for polarity in ['positiveSeeds','negativeSeeds']:
            before=copy.deepcopy(self.reg[polarity])
            self.reg[polarity].append(dict(x=10,y=10,rgb16=[12000]*3))
            with self.assertRaisesRegex(ValueError,'SEED_SCOPE|WIRE_NEGATIVE'):self.run_patch()
            self.reg[polarity]=before
    def tip(self,x,y):
        self.reg['sampleSha']=sha(self.rgb[1:23,1:31].astype('<u2').tobytes())
        self.reg['tipSamples']=[dict(x=x,y=y,rgb16=self.rgb[y,x].tolist())]
    def test_local_sample_keeps_wire_and_distance_limits(self):
        self.rgb[7,10:21]=20000
        self.tip(11,7)
        m,u,p=self.run_patch()
        self.assertEqual((m[7,15],m[7,16],u[7,16]),(255,0,255))
        self.assertEqual((m[10,11],u[10,11]),(0,255))
        self.assertFalse(p['handoffEligible'])
        self.reg['tipSamples'][0]['rgb16'][0]+=1
        with self.assertRaisesRegex(ValueError,'SEED_SOURCE'):self.run_patch()
    def test_tip_must_reach_core(self):
        self.rgb[5:9,19:23]=60000
        self.rgb[6,20]=20000
        self.tip(20,6)
        with self.assertRaisesRegex(ValueError,'TIP_DISCONNECTED'):self.run_patch()
    def test_tip_exclusions(self):
        self.tip(12,10)
        with self.assertRaisesRegex(ValueError,'TIP_SCOPE'):self.run_patch()
        self.tip(7,6)
        with self.assertRaisesRegex(ValueError,'TIP_DUPLICATE'):self.run_patch()
        self.rgb[7,11]=40000
        self.tip(11,7)
        with self.assertRaisesRegex(ValueError,'TIP_SCOPE'):self.run_patch()
        self.reg['kind']='wave'
        with self.assertRaisesRegex(ValueError,'TIP_KIND'):self.run_patch()
    def test_tip_cannot_promote_background_nearer_than_core(self):
        self.rgb[7,11:13]=[35000,35000,35000]
        self.rgb[7,12]=38000
        self.tip(11,7)
        m,u,_=self.run_patch()
        self.assertEqual((m[7,11],m[7,12],u[7,12]),(255,0,255))
    def test_no_diagonal_bridge(self):
        a=np.eye(10,dtype=bool)
        self.assertEqual(_seed_connected(a,[(2,2)]).sum(),1)
    def test_four_connected_equivalence(self):
        try:import cv2
        except ImportError:self.skipTest('OpenCV comparison runs in Editorial CI')
        rng=np.random.default_rng(42)
        for threshold in (.15,.45,.75):
            a=rng.random((64,96))>threshold
            seeds=[(2,3),(50,20),(90,55)]
            for x,y in seeds:a[y,x]=True
            _,labels=cv2.connectedComponents(a.astype(np.uint8),connectivity=4)
            self.assertTrue(np.array_equal(_seed_connected(a,seeds),
                np.isin(labels,[labels[y,x] for x,y in seeds])))
if __name__=='__main__':unittest.main()
