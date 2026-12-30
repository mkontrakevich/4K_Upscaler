import importlib.util
import sys
import unittest
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
spec=importlib.util.spec_from_file_location('fixture',ROOT/'tests/spatial-native-pose-audit.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
from spatial.pose_loss_diagnostic import diagnose,explain,FATES
from spatial.native_pose_audit import native_projection

class LossDiagnostic(unittest.TestCase):
    def test_identity_edge_is_risk_not_lost(self):
        args,*_=module.fixture();f,q=diagnose(*args)
        self.assertEqual(q['counts']['all']['total'],192)
        self.assertGreater(q['counts']['protected']['RETAINED_EDGE_ONLY'],0)
        self.assertEqual(sum(q['counts']['all'][k] for k in FATES[:4]),0)
        self.assertFalse(q['handoffEligible'])
        self.assertEqual(q['unverifiedPixels'],192)
    def test_pose_complete_accounting(self):
        p=dict(yaw=8,pitch=-3,roll=4,pivot=[0,0,2],translation=[.05,.05,.05],shift=[1,0],focalScale=1.12)
        args,*_=module.fixture(p);f,q=diagnose(*args)
        a=q['counts']['all']
        self.assertEqual(sum(a[k] for k in FATES),192)
        self.assertGreater(a['OUTSIDE_FRAME'],0)
    def test_collision_nearer_and_equal_depth(self):
        rgb=np.arange(24,dtype=np.uint16).reshape(2,4,3);m=np.full(8,255,np.uint8);u=np.zeros_like(m)
        d=np.array([[1.,2.],[1.,2.]]);e=np.zeros_like(d,bool)
        k=dict(fx=2.,fy=2.,cx=.5,cy=.5)
        p=dict(yaw=0,pitch=0,roll=0,pivot=[0,0,0],translation=[0,0,0],shift=[.25,0],focalScale=.25)
        o,q,*_=native_projection(rgb,m,u,d,e,k,p)
        f,s=explain(d,e,k,p,o['owner.u32le'],o['georisk.bin'],m,u,4,2)
        self.assertGreater(s['all']['COLLISION_LOST_NEARER'],0)
        self.assertGreater(s['all']['COLLISION_LOST_TIE'],0)
        with self.assertRaisesRegex(ValueError,'LOSS_OWNER_MISMATCH_HOLD'):
            explain(d,e,k,p,np.roll(o['owner.u32le'],1),o['georisk.bin'],m,u,4,2)
        bad=o['georisk.bin'].copy();bad[0]=1
        with self.assertRaisesRegex(ValueError,'LOSS_BINARY_HOLD'):
            explain(d,e,k,p,o['owner.u32le'],bad,m,u,4,2)
        with self.assertRaisesRegex(ValueError,'LOSS_RISK_MISMATCH_HOLD'):
            explain(d,e,k,p,o['owner.u32le'],255-o['georisk.bin'],m,u,4,2)
    def test_behind_near_plane(self):
        rgb=np.zeros((2,4,3),np.uint16);m=np.full(8,255,np.uint8);u=np.zeros_like(m)
        d=np.ones((2,2));e=np.zeros_like(d,bool);k=dict(fx=2.,fy=2.,cx=.5,cy=.5)
        p=dict(yaw=0,pitch=0,roll=0,pivot=[0,0,0],translation=[0,0,2],shift=[0,0],focalScale=1)
        o,q,*_=native_projection(rgb,m,u,d,e,k,p)
        _,s=explain(d,e,k,p,o['owner.u32le'],o['georisk.bin'],m,u,4,2)
        self.assertEqual(s['all']['BEHIND_NEAR_PLANE'],8)
if __name__=='__main__':unittest.main()
