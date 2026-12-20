import hashlib
import json
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spatial.reconstruction_uncertainty import build_uncertainty


class ReconstructionUncertaintyTests(unittest.TestCase):
    def scene(self):
        return {
            "schema": "mg4k-gaussian-visible-v1", "status": "REVIEW_ONLY",
            "handoffEligible": False, "sourceSha": "a" * 64,
            "sourceSize": [5, 3], "width": 2, "height": 2,
            "inputApproval": "PENDING",
            "reconstructionLineage": {"schema": "mg4k-reconstruction-lineage-v1", "receiptSha": "b" * 64},
            "splats": [
                {"sourcePixel": [0, 0], "depthEdge": False},
                {"sourcePixel": [1, 0], "depthEdge": True},
                {"sourcePixel": [0, 1], "depthEdge": True},
                {"sourcePixel": [1, 1], "depthEdge": False},
            ],
        }

    def test_exact_native_center_expansion_and_receipt(self):
        raw = json.dumps(self.scene(), separators=(",", ":")).encode()
        mask, receipt = build_uncertainty(raw)
        expected = np.array([[0, 0, 255, 255, 255], [255, 255, 0, 0, 0], [255, 255, 0, 0, 0]], dtype=np.uint8)
        np.testing.assert_array_equal(mask, expected)
        self.assertEqual(receipt["uncertainPixels"], 7)
        self.assertEqual(receipt["sceneSha"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(receipt["uncertaintySha"], hashlib.sha256(mask.tobytes()).hexdigest())
        self.assertFalse(receipt["handoffEligible"])
        self.assertFalse(receipt["semanticProtectionVerified"])

    def test_forged_or_unbound_scene_fails_closed(self):
        for change in (
            {"handoffEligible": True},
            {"reconstructionLineage": None},
            {"sourceSize": [50000001, 1]},
            {"splats": self.scene()["splats"][:-1]},
        ):
            scene = {**self.scene(), **change}
            with self.assertRaises(ValueError):
                build_uncertainty(json.dumps(scene).encode())
        scene = self.scene(); scene["splats"][1]["sourcePixel"] = [0, 0]
        with self.assertRaises(ValueError):
            build_uncertainty(json.dumps(scene).encode())


if __name__ == "__main__":
    unittest.main()
