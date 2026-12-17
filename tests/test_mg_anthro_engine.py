import unittest
import numpy as np
from mg_anthro_engine import reconstruct, evaluate_held_out_profile


class AnthroTest(unittest.TestCase):
    def setUp(self):
        self.points = dict(forehead=(48,14), nasion=(48,31),
            nose_tip=(49,45), subnasale=(48,52), lip_center=(48,60),
            chin=(48,80), left_cheek=(18,44), right_cheek=(78,44),
            left_eye=(32,33), right_eye=(65,34),
            left_jaw=(25,66), right_jaw=(72,66))
        y,x = np.indices((96,96))
        self.mask = ((x-48)/36)**2+((y-46)/43)**2 <= 1

    def test_field_and_coordinates(self):
        f = reconstruct(self.points,self.mask)
        self.assertEqual(f.z.shape,(96,96))
        self.assertEqual(f.xyz().shape,(96,96,3))
        self.assertEqual(f.face_width_px,60)
        self.assertTrue(np.isnan(f.z[~self.mask]).all())
        self.assertTrue(np.isnan(f.uncertainty[~self.mask]).all())
        self.assertTrue(np.isfinite(f.z[self.mask]).all())
        self.assertGreater(f.z[45,49],f.z[44,18])
        self.assertAlmostEqual(float(f.z[45,49]),.23,places=5)
        self.assertEqual(f.anchors["nose_tip"]["evidence"],"heuristic_prior")

    def test_profile_update(self):
        a = reconstruct(self.points,self.mask)
        b = reconstruct(self.points,self.mask,{"nose_tip":(.32,.02)})
        self.assertGreater(b.z[45,49],a.z[45,49])
        self.assertAlmostEqual(float(b.z[45,49]),.3182,places=3)
        self.assertLess(b.uncertainty[45,49],a.uncertainty[45,49])
        self.assertEqual(b.anchors["nose_tip"]["evidence"],"registered_profile_plus_prior")

    def test_holdout(self):
        a = reconstruct(self.points,self.mask)
        q = evaluate_held_out_profile(a,{"nose_tip":.30})
        self.assertAlmostEqual(q["relative_depth_rmse"],.07)
        self.assertFalse(q["identity_verified"])
        b = reconstruct(self.points,self.mask,{"nose_tip":(.30,.02)})
        with self.assertRaises(ValueError):
            evaluate_held_out_profile(b,{"nose_tip":.30})

    def test_missing_and_invalid_geometry(self):
        for p in (dict(self.points,nose_tip=(400,45)),
                  dict(self.points,nose_tip=(49,60)),
                  dict(self.points,right_cheek=(12,44))):
            with self.assertRaises(ValueError):
                reconstruct(p,self.mask)
        p = self.points.copy(); del p["nasion"]
        with self.assertRaises(ValueError):
            reconstruct(p,self.mask)

    def test_bad_profile_and_mask(self):
        for p in ({"nose_tip":(.3,0)},{"nose_tip":(float("nan"),.02)},
                  {"left_eye":(.1,.02)}):
            with self.assertRaises(ValueError):
                reconstruct(self.points,self.mask,p)
        with self.assertRaises(ValueError):
            reconstruct(self.points,self.mask.astype(np.uint8))

    def test_determinism(self):
        a = reconstruct(self.points,self.mask)
        b = reconstruct(self.points,self.mask)
        np.testing.assert_array_equal(a.z,b.z)
        np.testing.assert_array_equal(a.uncertainty,b.uncertainty)


if __name__ == "__main__":
    unittest.main()
