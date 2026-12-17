import unittest
from dataclasses import replace
import numpy as np
from mg_anthro_engine import reconstruct
from mg_surface_engine import build_surface
from mg_view_engine import render, reference_sequence, surface_digest, rotation
import test_mg_anthro_engine as fixtures

class ViewTest(unittest.TestCase):
    def setUp(self):
        fixture=fixtures.AnthroTest(); fixture.setUp()
        self.field=reconstruct(fixture.points,fixture.mask)
        y,x=np.indices(self.field.z.shape)
        self.rgb=np.stack((x,y,(x+y)%256),axis=-1).astype(np.uint8)
        self.s=build_surface(self.field,self.rgb)
        self.camera=dict(size=self.s.source_size,pixels_per_unit=self.field.face_width_px,
                         center_xy=self.field.origin_xy)

    def test_exact_frontal_texture(self):
        v=render(self.s,**self.camera)
        visible=v.rgba[:,:,3]>0
        x,y=self.s.source_xy.T
        self.assertTrue(visible[y,x].all())
        self.assertEqual(int(visible.sum()),len(x))
        np.testing.assert_array_equal(v.rgba[visible,:3],self.rgb[visible])
        np.testing.assert_allclose(v.depth[visible],self.field.z[visible],atol=1e-6)
        self.assertTrue(np.isnan(v.depth[~visible]).all())
        self.assertTrue(np.isnan(v.uncertainty[~visible]).all())
        self.assertTrue((v.triangle_index[~visible]==-1).all())

    def test_rotation_and_backface(self):
        before=surface_digest(self.s)
        a=render(self.s,**self.camera,yaw=15)
        b=render(self.s,**self.camera,yaw=-15)
        self.assertFalse(np.array_equal(a.rgba,b.rgba))
        self.assertGreater(int(np.count_nonzero(a.rgba[:,:,3])),0)
        # A flat reference plane is not visible from behind.
        f=replace(self.field,z=np.where(self.field.visible_mask,0.,np.nan).astype(np.float32))
        plane=build_surface(f,self.rgb)
        self.assertFalse(render(plane,**self.camera,yaw=180).rgba[:,:,3].any())
        self.assertEqual(surface_digest(self.s),before)
        np.testing.assert_allclose(rotation(20,10,5).T@rotation(20,10,5),np.eye(3),atol=1e-12)

    def test_mask_hole(self):
        f=self.field
        m=f.visible_mask.copy(); m[39:45,39:45]=False
        f=replace(f,visible_mask=m,z=np.where(m,f.z,np.nan),uncertainty=np.where(m,f.uncertainty,np.nan))
        s=build_surface(f,self.rgb)
        v=render(s,**self.camera)
        self.assertFalse(v.rgba[39:45,39:45,3].any())

    def test_occlusion(self):
        # Two coincident projected triangles; front red wins over rear blue.
        from mg_surface_engine import Surface
        v=np.array([[0,0,0],[1,0,0],[0,1,0],[0,0,1],[1,0,1],[0,1,1]],dtype=np.float32)
        s=Surface(v,np.array([[3,4,5],[0,1,2]]),np.tile([0,0,1.],(6,1)),
            np.array([[0,0,255]]*3+[[255,0,0]]*3,dtype=np.uint8),
            np.zeros((6,2)),np.zeros((6,2),dtype=int),np.full(6,.1),(10,10))
        result=render(s,size=(10,10),pixels_per_unit=4,center_xy=(2,6))
        np.testing.assert_array_equal(result.rgba[5,3],[255,0,0,255])
        self.assertAlmostEqual(float(result.depth[5,3]),1)
        self.assertEqual(int(result.triangle_index[5,3]),0)

    def test_sequence_and_mutation_gate(self):
        seq=reference_sequence(self.s,**self.camera,poses=[(0,0,0),(10,0,0),(0,0,0)])
        a,ma=next(seq); b,mb=next(seq); c,mc=next(seq)
        self.assertEqual(ma["surface_sha256"],mb["surface_sha256"])
        self.assertEqual(mb["surface_sha256"],mc["surface_sha256"])
        np.testing.assert_array_equal(a.rgba,c.rgba)
        self.assertFalse(mc["identity_verified"])
        seq=reference_sequence(self.s,**self.camera,poses=[(0,0,0),(10,0,0)])
        next(seq); self.s.colors[0,0]^=1
        with self.assertRaises(ValueError): next(seq)

    def test_bad_camera_and_mesh(self):
        for bad in (dict(self.camera,pixels_per_unit=0),dict(self.camera,size=(10000,10000)),dict(self.camera,yaw=float("nan"))):
            with self.assertRaises(ValueError): render(self.s,**bad)
        f=self.s.triangles.copy(); f[0,0]=len(self.s.vertices)
        with self.assertRaises(ValueError): render(replace(self.s,triangles=f),**self.camera)

if __name__=="__main__":
    unittest.main()
