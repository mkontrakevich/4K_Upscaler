import unittest
import itertools
from dataclasses import replace
import numpy as np
from mg_anthro_engine import reconstruct
from mg_surface_engine import build_surface
from mg_view_engine import surface_digest
from mg_expression_engine import build_expression_rig, pose_expression, neutral_coefficients
import test_mg_anthro_engine as fixtures

LANDMARKS = dict(brow_outer_L=(25,23), brow_inner_L=(41,23),
    brow_inner_R=(56,24), brow_outer_R=(72,24), mouth_L=(37,60),
    mouth_R=(59,60), eye_L=(32,33), eye_R=(65,34), nasion=(48,31),
    nose_tip=(49,45), lip_center=(48,60), chin=(48,80))

class ExpressionTest(unittest.TestCase):
    def setUp(self):
        f=fixtures.AnthroTest(); f.setUp()
        field=reconstruct(f.points,f.mask)
        y,x=np.indices(field.z.shape)
        self.s=build_surface(field,np.stack((x,y,(x+y)%256),axis=-1).astype(np.uint8))
        self.rig=build_expression_rig(self.s,LANDMARKS)

    def test_exact_neutral_and_fixed(self):
        q,proof=pose_expression(self.s,self.rig,neutral_coefficients())
        self.assertEqual(surface_digest(q),surface_digest(self.s))
        coeff=dict.fromkeys(neutral_coefficients(),1.)
        q,proof=pose_expression(self.s,self.rig,coeff)
        np.testing.assert_array_equal(q.vertices[self.rig.protected],self.s.vertices[self.rig.protected])
        for attr in ("colors","triangles","uv","source_xy","uncertainty"):
            np.testing.assert_array_equal(getattr(q,attr),getattr(self.s,attr))
        self.assertEqual(surface_digest(self.s),self.rig.master_sha256)
        self.assertFalse(proof["identity_verified"])

    def test_independent_action_centers(self):
        from mg_expression_engine import CONTROLS
        for action,(name,dx,dy) in CONTROLS.items():
            c=neutral_coefficients(); c[action]=1
            q,_=pose_expression(self.s,self.rig,c)
            delta=q.vertices-self.s.vertices
            np.testing.assert_allclose(delta[self.rig.landmark_indices[name]],(dx,dy,0),atol=1e-12)
            for other,(other_name,*_) in CONTROLS.items():
                if action!=other:
                    np.testing.assert_array_equal(delta[self.rig.landmark_indices[other_name]],0)

    def test_all_binary_combinations(self):
        keys=list(neutral_coefficients())
        for values in itertools.product((0.,1.), repeat=len(keys)):
            q,_=pose_expression(self.s,self.rig,dict(zip(keys,values)))
            np.testing.assert_array_equal(q.vertices[self.rig.protected],self.s.vertices[self.rig.protected])
        self.assertEqual(surface_digest(self.s),self.rig.master_sha256)

    def test_invalid_registration(self):
        for bad in (dict(LANDMARKS,eye_R=(1,1)),dict(LANDMARKS,mouth_R=(37,60)),
                    dict(LANDMARKS,brow_inner_L=(41,33)),dict(LANDMARKS,brow_inner_L=(41.1,23)),
                    dict(LANDMARKS,mouth_R=(59,43))):
            with self.assertRaises(ValueError):
                build_expression_rig(self.s,bad)
        c=neutral_coefficients(); c["AU1_L"]=1
        q,_=pose_expression(self.s,self.rig,c)
        with self.assertRaises(ValueError):
            build_expression_rig(q,LANDMARKS)
        with self.assertRaises(ValueError):
            pose_expression(q,self.rig,c)

    def test_readonly_and_invalid_command(self):
        with self.assertRaises(ValueError): self.rig.controls["AU1_L"][0]=1
        with self.assertRaises(TypeError): self.rig.controls["bad"]=None
        with self.assertRaises(ValueError): pose_expression(self.s,self.rig,{"AU1_L":1})
        c=neutral_coefficients(); c["AU12_R"]=1.1
        with self.assertRaises(ValueError): pose_expression(self.s,self.rig,c)

if __name__=="__main__":
    unittest.main()
