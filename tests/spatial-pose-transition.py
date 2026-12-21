import copy,importlib.util,json,sys,unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.pose_transition_review import transition
from spatial.pose_multiscale_review import FATES,sha
spec=importlib.util.spec_from_file_location('ms',Path(__file__).with_name('spatial-pose-multiscale.py'))
ms=importlib.util.module_from_spec(spec);spec.loader.exec_module(ms)
class Transition(unittest.TestCase):
    def setUp(self):
        fixture=ms.Multiscale();fixture.setUp()
        self.master,self.m,self.u=fixture.master,fixture.m,fixture.u
        self.pose=fixture.q;self.f=fixture.f
        self.base=copy.deepcopy(self.pose)
        self.bf=[bytes([7,5,7,5,5,7]),bytes([5,7,7,7,5,7])]
        for q,f in zip(self.base,self.bf):
            q['requestedPose']['shift']=[0,0]
            q['fateSha']=sha(f)
            for k,s in [('all',np.ones(6,bool)),('protected',np.frombuffer(self.m,np.uint8)==255),('uncertain',np.frombuffer(self.u,np.uint8)==255)]:
                q['counts'][k]=dict(zip(FATES,map(int,np.bincount(np.frombuffer(f,np.uint8)[s],minlength=8))))|{'total':int(s.sum())}
    def runit(self):
        enc=lambda qs:[json.dumps(q).encode() for q in qs]
        return transition(enc(self.base),self.bf,enc(self.pose),self.f,self.m,self.u,self.master)
    def test_partition(self):
        b,r=self.runit();c=r['counts']['protected']
        self.assertEqual(c['persistentRisk'],3);self.assertEqual(c['newPoseRisk'],1)
        self.assertEqual(c['lostPreviouslyRisky'],1);self.assertEqual(c['lostPreviouslyUnflagged'],1)
        self.assertEqual(b['conservativeRisk'],bytes([255]*5+[0]));self.assertFalse(r['handoffEligible'])
    def test_nonidentity(self):
        for q in self.base:q['requestedPose']['yaw']=1
        with self.assertRaisesRegex(ValueError,'IDENTITY_HOLD'):self.runit()
    def test_wrong_revision(self):
        for q in self.pose:q['revision']=2
        with self.assertRaisesRegex(ValueError,'LINEAGE_HOLD'):self.runit()
    def test_wrong_scene(self):
        self.pose[0]['sceneSha']='f'*64
        with self.assertRaisesRegex(ValueError,'SCENE_GRID_HOLD'):self.runit()
    def test_disappearing_flag_remains_risk(self):
        self.f=[bytes([7,5,7,7,5,7]),bytes([5,7,7,7,5,7])]
        for q,f in zip(self.pose,self.f):
            q['fateSha']=sha(f)
            for k,s in [('all',np.ones(6,bool)),('protected',np.frombuffer(self.m,np.uint8)==255),('uncertain',np.frombuffer(self.u,np.uint8)==255)]:
                q['counts'][k]=dict(zip(FATES,map(int,np.bincount(np.frombuffer(f,np.uint8)[s],minlength=8))))|{'total':int(s.sum())}
        b,r=self.runit();self.assertEqual(r['counts']['protected']['disappearedRiskUnverified'],1)
        self.assertEqual(b['conservativeRisk'][3],255)
if __name__=='__main__':unittest.main()
