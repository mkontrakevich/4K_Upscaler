import copy,sys,unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.sign_witness_audit import (apply_explicit_edits,audit_witnesses,canonical_sha,sha,valid_edit_proof,EMPTY)
from spatial.native_pose_audit import native_projection

class WitnessAudit(unittest.TestCase):
    def setUp(self):
        self.rgb=np.arange(12*16*3,dtype=np.uint16).reshape(12,16,3)*113
        self.m=np.zeros((12,16),np.uint8);self.m[2:6,3:8]=255
        self.u=np.zeros_like(self.m);self.u[6,4]=255
        self.ms='a'*64;self.job='11111111-2222-4333-8444-555555555555';self.rev=3
        def p(id,kind,split,x,y):return dict(id=id,kind=kind,split=split,x=x,y=y,rgb16=self.rgb[y,x].tolist())
        self.rows=[p('letter-a','letter','EDIT',4,6),p('wire-a','wire','EDIT',5,4),
            p('wave-a','wave','HOLDOUT',6,5),p('star-a','star','HOLDOUT',9,4),
            p('sky-a','background','HOLDOUT',11,4)]
        self.ledger=dict(schema='mg4k-sign-witness-v1',status='REVIEW_ONLY_UNVERIFIED',scope='SPARSE_MANUAL_VISUAL_WITNESSES',
            masterSha=self.ms,jobId=self.job,revision=self.rev,size=[16,12],points=self.rows)
        self.patch=dict(schema='mg4k-sign-pixel-edits-v1',baseMaskSha=sha(self.m.tobytes()),
            baseUncertaintySha=sha(self.u.tobytes()),points=self.rows[:2])
    def test_explicit_native_edits_never_modify_holdout_or_source(self):
        rgb=self.rgb.copy();m,u,p=apply_explicit_edits(self.rgb,self.m,self.u,self.patch)
        self.assertEqual(p['addedForeground'],1);self.assertEqual(p['removedForeground'],1);self.assertEqual(p['clearedUncertainty'],1)
        self.assertTrue(valid_edit_proof(p,sha(m.tobytes()),sha(u.tobytes())))
        np.testing.assert_array_equal(rgb,self.rgb)
        expected=self.m.copy();expected[6,4]=255;expected[4,5]=0;np.testing.assert_array_equal(m,expected)
        before=audit_witnesses(self.rgb,self.m,self.u,self.ledger,self.ms,self.job,self.rev)
        after=audit_witnesses(self.rgb,m,u,self.ledger,self.ms,self.job,self.rev)
        self.assertEqual(before['sourceWitnessGate'],'HOLD');self.assertEqual(after['sourceWitnessGate'],'HOLD')
        self.assertEqual([x for x in before['results'] if x['split']=='HOLDOUT'],[x for x in after['results'] if x['split']=='HOLDOUT'])
        self.assertFalse(after['semanticCompletenessVerified']);self.assertFalse(after['handoffEligible'])
    def test_holdout_and_stale_base_rejected(self):
        for key,v,err in [('points',self.rows,'WITNESS_LABEL_HOLD'),('baseMaskSha','b'*64,'WITNESS_EDIT_BASE_HOLD')]:
            p=copy.deepcopy(self.patch);p[key]=v
            with self.assertRaisesRegex(ValueError,err):apply_explicit_edits(self.rgb,self.m,self.u,p)
    def test_duplicate_bad_rgb_and_stale_ledger_rejected(self):
        for mutate,err in [(lambda p:p[0]['rgb16'].__setitem__(0,0),'WITNESS_SOURCE_PIXEL_HOLD'),
            (lambda p:p[1].update(x=p[0]['x'],y=p[0]['y']),'WITNESS_COORDINATE_HOLD')]:
            q=copy.deepcopy(self.ledger);mutate(q['points'])
            with self.assertRaisesRegex(ValueError,err):audit_witnesses(self.rgb,self.m,self.u,q,self.ms,self.job,self.rev)
        with self.assertRaisesRegex(ValueError,'WITNESS_LINEAGE_HOLD'):
            audit_witnesses(self.rgb,self.m,self.u,self.ledger,self.ms,self.job,4)
    def native(self,scale):
        p=dict(yaw=0,pitch=0,roll=0,pivot=[0,0,0],translation=[0,0,0],shift=[0,0],focalScale=scale)
        d=np.tile(np.linspace(1.,4.,8),(6,1));e=np.zeros_like(d,bool)
        o,c,_,_=native_projection(self.rgb,self.m.ravel(),self.u.ravel(),d,e,dict(fx=8.,fy=8.,cx=3.5,cy=2.5),p)
        q=dict(schema='mg4k-native-pose-correspondence-v1',status='REVIEW_ONLY_UNVERIFIED',handoffEligible=False,masterSha=self.ms,
            jobId=self.job,revision=self.rev,width=16,height=12,sourceProtectionSha=sha(self.m.tobytes()),sourceUncertaintySha=sha(self.u.tobytes()),
            sourceSampleExact=True,ownerEmptyValue=int(EMPTY),bufferSha={k:sha(v.tobytes()) for k,v in o.items()})
        return o,q
    def test_pose_owner_and_geometry_risk(self):
        o,q=self.native(1)
        r=audit_witnesses(self.rgb,self.m,self.u,self.ledger,self.ms,self.job,self.rev,o,q)
        for x,p in zip(r['results'],self.rows):self.assertEqual(x['destination'],[p['x'],p['y']])
        o,q=self.native(.5)
        r=audit_witnesses(self.rgb,self.m,self.u,self.ledger,self.ms,self.job,self.rev,o,q)
        self.assertTrue(any(x['poseSeen'] is False or x['poseRisk'] for x in r['results']))
        self.assertEqual(r['poseWitnessGate'],'HOLD')
    def test_tampered_even_rehashed_owner_is_rejected(self):
        o,q=self.native(1);o['owner.u32le'][1]=o['owner.u32le'][0]
        with self.assertRaisesRegex(ValueError,'WITNESS_POSE_HASH_HOLD'):
            audit_witnesses(self.rgb,self.m,self.u,self.ledger,self.ms,self.job,self.rev,o,q)
        q['bufferSha']['owner.u32le']=sha(o['owner.u32le'].tobytes())
        with self.assertRaisesRegex(ValueError,'WITNESS_POSE_OWNER_HOLD'):
            audit_witnesses(self.rgb,self.m,self.u,self.ledger,self.ms,self.job,self.rev,o,q)
    def test_proof_shape_counts_hashes(self):
        m,u,p=apply_explicit_edits(self.rgb,self.m,self.u,self.patch)
        for k,v in [('points',0),('addedForeground',99),('baseMaskSha',sha(m.tobytes())),('handoffEligible',True)]:
            x=copy.deepcopy(p);x[k]=v;self.assertFalse(valid_edit_proof(x,sha(m.tobytes()),sha(u.tobytes())))
if __name__=='__main__':unittest.main()
