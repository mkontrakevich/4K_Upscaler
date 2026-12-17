import unittest
import numpy as np
from mg_anthro_calibration import (I,PAIRS,distance_matrix,reconstruct_landmarks,
                                   frontal_features,evaluate_population)

def synthetic(t=0.):
    return np.array([[0,0,.1],[-.5,0,0],[.5,0,0],
                     [.015,.33,.32+t],[-.15-t/2,.38,.16],[.15+t/2,.38,.16],
                     [0,.45,.12],[0,.53,.11],[0,.61,.09],[0,.57,.10],
                     [-.22,.57,.03],[.22,.57,.03]])

def distances(p):
    return np.linalg.norm(p[:,None]-p[None,:],axis=-1)

class CalibrationTest(unittest.TestCase):
    def test_distance_roundtrip(self):
        d = distances(synthetic())
        packed = {(a,b):d[I[a],I[b]] for a,b in PAIRS}
        np.testing.assert_allclose(distance_matrix(packed),d)
        q,e = reconstruct_landmarks(d)
        np.testing.assert_allclose(distances(q),d,atol=1e-10)
        self.assertLess(e,1e-10)
        self.assertGreater(q[I["prn"],2],q[I["se"],2])

    def test_invariant_scale_rotation_reflection(self):
        p = synthetic()
        q,_ = reconstruct_landmarks(distances(p))
        r,_ = reconstruct_landmarks(distances(p[:,[2,0,1]]*3.2+[4,2,7]))
        np.testing.assert_allclose(q,r,atol=1e-10)

    def test_reject_invalid(self):
        d = distances(synthetic())
        d[0,1] = -1
        with self.assertRaises(ValueError):
            reconstruct_landmarks(d)
        with self.assertRaises(ValueError):
            distance_matrix({})
        with self.assertRaises(ValueError):
            frontal_features(np.zeros((12,2)))
        flat = synthetic(); flat[:,2]=0
        with self.assertRaises(ValueError):
            reconstruct_landmarks(distances(flat))

    def test_frontal_invariance(self):
        p = synthetic()[:,:2]
        theta=.3
        R=np.array([[np.cos(theta),-np.sin(theta)],[np.sin(theta),np.cos(theta)]])
        np.testing.assert_allclose(frontal_features(p),frontal_features(p@R*200+33),atol=1e-10)

    def test_subject_split_and_aggregate(self):
        subjects=[(str(i),distances(synthetic(t))) for i,t in enumerate(np.linspace(-.08,.08,100))]
        r=evaluate_population(subjects)
        self.assertEqual((r["train_n"],r["calibration_n"],r["test_n"]),(60,20,20))
        self.assertLess(r["rmse"],r["baseline_rmse"])
        self.assertFalse(r["identity_verified"])
        self.assertEqual(r,evaluate_population(list(reversed(subjects))))
        with self.assertRaises(ValueError):
            evaluate_population(subjects+[subjects[0]])

if __name__ == "__main__":
    unittest.main()
