import unittest
import numpy as np
from mg_anthro_camera import project, benchmark_camera, ACTIVE
from test_mg_anthro_calibration import synthetic, distances

class CameraTest(unittest.TestCase):
    def test_orthographic(self):
        p=synthetic()
        np.testing.assert_array_equal(project(p),p[:,:2])

    def test_perspective(self):
        p=synthetic()
        np.testing.assert_allclose(project(p,5),p[:,:2]*5/(5-p[:,2,None]))
        self.assertGreater(np.linalg.norm(project(p,5)-p[:,:2]),0)

    def test_rotation_and_noise(self):
        p=synthetic()
        self.assertFalse(np.allclose(project(p,10,5),project(p,10,-5)))
        np.testing.assert_array_equal(project(p,10,noise=.01,rng=np.random.default_rng(42)),
                                      project(p,10,noise=.01,rng=np.random.default_rng(42)))
        with self.assertRaises(ValueError):
            project(p,10,noise=.01)
        with self.assertRaises(ValueError):
            project(p,.01)

    def test_benchmark(self):
        subjects=[(str(i),distances(synthetic(t))) for i,t in enumerate(np.linspace(-.08,.08,100))]
        r=benchmark_camera(subjects)
        self.assertEqual(len(ACTIVE),10)
        self.assertEqual((r["train_n"],r["calibration_n"],r["test_n"]),(60,20,20))
        self.assertEqual(len(r["scenarios"]),7)
        self.assertFalse(r["identity_verified"])
        self.assertLess(r["scenarios"]["orthographic"]["clean_model"]["rmse"],r["baseline_rmse"])
        for scenario in r["scenarios"].values():
            for m in scenario.values():
                self.assertEqual(len(m["per_landmark_mae"]),10)
                self.assertTrue(np.isfinite(m["rmse"]))
                self.assertTrue(0<=m["marginal_coverage"]<=1)
        with self.assertRaises(ValueError):
            benchmark_camera(subjects+[subjects[0]])

if __name__=="__main__":
    unittest.main()
