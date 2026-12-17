import unittest
import numpy as np
from mg_anthro_engine import reconstruct
from mg_surface_engine import build_surface
from mg_view_engine import surface_digest
from mg_motion_engine import local_control, deform, motion_sequence
import test_mg_anthro_engine as fixtures

class MotionTest(unittest.TestCase):
    def setUp(self):
        fixture=fixtures.AnthroTest(); fixture.setUp()
        f=reconstruct(fixture.points,fixture.mask)
        y,x=np.indices(f.z.shape)
        self.s=build_surface(f,np.stack((x,y,(x+y)%256),axis=-1).astype(np.uint8))
        self.protected=self.s.source_xy[:,1]<48
        self.digest=surface_digest(self.s)
        self.controls={"smile":local_control(self.s,center_xy=(37,60),radius_px=12,
            displacement=(0,.018,0),protected=self.protected)}
        self.camera=dict(size=self.s.source_size,pixels_per_unit=f.face_width_px,
                         center_xy=f.origin_xy)

    def test_zero_and_protected(self):
        a,proof=deform(self.s,self.controls,{"smile":0},protected=self.protected,expected_digest=self.digest)
        self.assertEqual(surface_digest(a),self.digest)
        b,proof=deform(self.s,self.controls,{"smile":1},protected=self.protected,expected_digest=self.digest)
        self.assertGreater(proof["moved_vertices"],0)
        np.testing.assert_array_equal(b.vertices[self.protected],self.s.vertices[self.protected])
        for key in ("colors","triangles","uv","source_xy","uncertainty"):
            np.testing.assert_array_equal(getattr(b,key),getattr(self.s,key))
        self.assertEqual(surface_digest(self.s),self.digest)
        self.assertFalse(proof["identity_verified"])

    def test_local_support_and_independent_result(self):
        d=self.controls["smile"]
        p=self.s.source_xy
        np.testing.assert_array_equal(d[np.linalg.norm(p-[37,60],axis=1)>=12],0)
        b,_=deform(self.s,self.controls,{"smile":1},protected=self.protected,expected_digest=self.digest)
        b.colors[0,0]^=1
        self.assertEqual(surface_digest(self.s),self.digest)

    def test_invalid_controls(self):
        for c in (-1,1.1,float("nan")):
            with self.assertRaises(ValueError):
                deform(self.s,self.controls,{"smile":c},protected=self.protected,expected_digest=self.digest)
        d=self.controls["smile"].copy(); d[self.protected,0]=.01
        with self.assertRaises(ValueError):
            deform(self.s,{"smile":d},{"smile":1},protected=self.protected,expected_digest=self.digest)
        with self.assertRaises(ValueError):
            deform(self.s,self.controls,{"smile":1},protected=self.protected,expected_digest="wrong")

    def test_foldover(self):
        d=np.zeros_like(self.s.vertices)
        j=np.flatnonzero(~self.protected)[100]
        d[j,0]=.04
        with self.assertRaises(ValueError):
            deform(self.s,{"bad":d},{"bad":1},protected=self.protected,expected_digest=self.digest)

    def test_motion_return_to_source(self):
        states=[{"pose":(0,0,0),"coefficients":{"smile":0}},
                {"pose":(12,0,0),"coefficients":{"smile":1}},
                {"pose":(0,0,0),"coefficients":{"smile":0}}]
        results=list(motion_sequence(self.s,self.controls,protected=self.protected,states=states,camera=self.camera))
        self.assertEqual(len(results),3)
        self.assertTrue(all(p["master_sha256"]==self.digest for _,p in results))
        np.testing.assert_array_equal(results[0][0].rgba,results[-1][0].rgba)
        self.assertNotEqual(results[1][1]["posed_sha256"],self.digest)
        self.assertEqual(results[-1][1]["posed_sha256"],self.digest)

if __name__=="__main__":
    unittest.main()
