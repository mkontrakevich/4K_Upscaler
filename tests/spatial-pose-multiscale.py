import copy,json,sys,unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.pose_multiscale_review import compare,FATES,sha

def j(x):return json.dumps(x).encode()
class Multiscale(unittest.TestCase):
    def setUp(self):
        self.master=b'native fixture';self.m=bytes([255,255,255,255,0,0]);self.u=bytes([0,0,0,0,255,0]);self.f=[bytes([7,5,2,7,5,7]),bytes([5,7,7,2,5,7])]
        self.q=[]
        for i,f in enumerate(self.f):
            c={}
            for k,s in [('all',np.ones(6,bool)),('protected',np.frombuffer(self.m,np.uint8)==255),('uncertain',np.frombuffer(self.u,np.uint8)==255)]:
                c[k]=dict(zip(FATES,map(int,np.bincount(np.frombuffer(f,np.uint8)[s],minlength=8))))|{'total':int(s.sum())}
            g=2*(i+1);k=dict(fx=10,fy=10,cx=.5,cy=.5)
            self.q.append(dict(schema='mg4k-native-pose-loss-v1',status='REVIEW_ONLY_UNVERIFIED',handoffEligible=False,metricScaleVerified=False,opticsVerified=False,jobId='fixture',revision=1,width=3,height=2,unverifiedPixels=6,masterSha=sha(self.master),sourceProtectionSha=sha(self.m),sourceUncertaintySha=sha(self.u),sceneSha=sha(bytes([i])),spatialReceiptSha='a'*64,fateSha=sha(f),fateEncoding=dict(zip(map(str,range(8)),FATES)),gridSize=[g,g],nativeSourceIntrinsics=k,nativeTargetIntrinsics=copy.deepcopy(k),requestedPose=dict(yaw=0,pitch=0,roll=0,focalScale=1,pivot=[0,0,0],translation=[0,0,0],shift=[g/2,0]),counts=c))
    def runcompare(self,**kw):return compare(list(map(j,self.q)),self.f,self.m,self.u,self.master,**kw)
    def test_union_never_relaxes_either_grid(self):
        b,r=self.runcompare();self.assertEqual(b['riskEither'],bytes([255]*5+[0]));self.assertEqual(b['lostEither'],bytes([0,0,255,255,0,0]));self.assertEqual(r['counts']['protected']['riskEither'],4);self.assertEqual(r['counts']['protected']['riskDisagreement'],4);self.assertEqual(r['unverifiedPixels'],6);self.assertFalse(r['handoffEligible'])
    def test_stale_bad_counts_and_pose(self):
        for k,v,reason in [('masterSha','b'*64,'LINEAGE'),('fateSha','b'*64,'FATE'),('counts',{},'COUNT'),('gridSize',[2,2],'POSE_OR_GRID')]:
            old=self.q[1][k];self.q[1][k]=v
            with self.assertRaisesRegex(ValueError,reason):self.runcompare()
            self.q[1][k]=old
        self.q[1]['nativeTargetIntrinsics']['fx']=11
        with self.assertRaisesRegex(ValueError,'INTRINSICS_MISMATCH'):self.runcompare()
    def test_legacy_is_explicit_and_never_certified(self):
        for q in self.q:
            for k in ('gridSize','nativeSourceIntrinsics','nativeTargetIntrinsics'):q.pop(k)
        with self.assertRaisesRegex(ValueError,'GRID_HOLD'):self.runcompare()
        _,r=self.runcompare(legacy_grids=[[2,2],[4,4]])
        self.assertEqual(r['intrinsicsEvidence'],'UNAVAILABLE_LEGACY');self.assertFalse(r['geometryVerified'])
if __name__=='__main__':unittest.main()
