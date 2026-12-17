import unittest
from dataclasses import replace
import numpy as np
from mg_anthro_engine import reconstruct, evaluate_held_out_profile
from mg_surface_engine import build_surface, validate_surface, refine_registered_depth
import test_mg_anthro_engine as fixtures

class SurfaceTest(unittest.TestCase):
    def setUp(self):
        fixture=fixtures.AnthroTest()
        fixture.setUp()
        self.field=reconstruct(fixture.points,fixture.mask)
        y,x=np.indices(self.field.z.shape)
        self.rgb=np.stack((x,y,(x+y)%256),axis=-1).astype(np.uint8)

    def test_exact_source_geometry_and_color(self):
        f=self.field
        s=build_surface(f,self.rgb)
        q=validate_surface(s,f,self.rgb)
        self.assertTrue(q["source_color_exact"])
        self.assertFalse(q["identity_verified"])
        self.assertGreater(q["triangles"],100)
        x,y=s.source_xy.T
        np.testing.assert_array_equal(s.colors,self.rgb[y,x])
        np.testing.assert_array_equal(s.vertices[:,2],f.z[y,x])
        np.testing.assert_allclose(s.vertices[:,0],(x-f.origin_xy[0])/f.face_width_px,atol=1e-7)
        np.testing.assert_allclose(s.vertices[:,1],(f.origin_xy[1]-y)/f.face_width_px,atol=1e-7)
        np.testing.assert_allclose(np.linalg.norm(s.normals,axis=1),1,atol=1e-6)
        self.assertTrue(np.all(s.normals[:,2]>0))

    def test_no_bridge_over_mask_holes(self):
        f=self.field
        m=f.visible_mask.copy(); m[39:45,39:45]=False
        f=replace(f,visible_mask=m,z=np.where(m,f.z,np.nan),uncertainty=np.where(m,f.uncertainty,np.nan))
        s=build_surface(f,self.rgb)
        x,y=s.source_xy.T
        self.assertTrue(m[y,x].all())
        cells=s.source_xy[s.triangles]
        self.assertTrue(np.all(np.ptp(cells,axis=1)<=1))
        self.assertTrue(validate_surface(s,f,self.rgb)["source_color_exact"])

    def test_tampered_result_and_bad_input(self):
        f=self.field
        s=build_surface(f,self.rgb)
        c=s.colors.copy(); c[0,0]^=1
        with self.assertRaises(ValueError):
            validate_surface(replace(s,colors=c),f,self.rgb)
        with self.assertRaises(ValueError):
            build_surface(f,self.rgb.astype(float))
        bad=f.z.copy(); bad[~f.visible_mask]=0
        with self.assertRaises(ValueError):
            build_surface(replace(f,z=bad),self.rgb)

    def test_registered_refinement(self):
        f=self.field
        r={"units":"face_width","datum":"cheek_plane","source":"registered_population_prediction",
           "face_width_px":f.face_width_px,"origin_xy":f.origin_xy}
        a={"prn":{"xy":[49,45],"z":.29,"uncertainty_scale":.10}}
        g=refine_registered_depth(f,a,registration=r)
        self.assertAlmostEqual(float(g.z[45,49]),.29,places=6)
        self.assertTrue(np.all(g.uncertainty[f.visible_mask]>=f.uncertainty[f.visible_mask]))
        self.assertTrue(np.isnan(g.z[~f.visible_mask]).all())
        self.assertEqual(g.anchors["registered:prn"]["evidence"],"registered_population_prediction")
        self.assertTrue(validate_surface(build_surface(g,self.rgb),g,self.rgb)["source_color_exact"])
        with self.assertRaises(ValueError):
            evaluate_held_out_profile(g,{"nose_tip":.30})
        for bad in (dict(r,units="outer_eye_span"),dict(r,datum="eye_plane"),dict(r,face_width_px=10)):
            with self.assertRaises(ValueError):
                refine_registered_depth(f,a,registration=bad)

if __name__=="__main__":
    unittest.main()
