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
            "reconstructionLineage": {"schema": "mg4k-reconstruction-lineage-v1", "receiptSha": "b" * 64,
                                      "originalSha": "c" * 64, "technicalMasterSha": "d" * 64},
            "splats": [
                {"sourcePixel": [0, 0], "depthEdge": False},
                {"sourcePixel": [1, 0], "depthEdge": True},
                {"sourcePixel": [0, 1], "depthEdge": True},
                {"sourcePixel": [1, 1], "depthEdge": False},
            ],
        }

    def context(self):
        return {"job_id": "local-review", "revision_num": 3, "source_sha256": "c" * 64,
                "technical_master_ready": True,
                "technical_qa": {"job_id": "local-review", "source_sha256": "c" * 64,
                                 "master_sha256": "d" * 64, "master_bit_depth": 16,
                                 "technical_status": "TECHNICAL_QA_PASS", "HDR_applied": False,
                                 "generative_processing": False, "width": 5, "height": 3}}

    def test_exact_native_center_expansion_and_receipt(self):
        raw = json.dumps(self.scene(), separators=(",", ":")).encode()
        mask, receipt = build_uncertainty(raw, self.context())
        expected = np.array([[0, 0, 255, 255, 255], [255, 255, 0, 0, 0], [255, 255, 0, 0, 0]], dtype=np.uint8)
        np.testing.assert_array_equal(mask, expected)
        self.assertEqual(receipt["uncertainPixels"], 7)
        self.assertEqual(receipt["sceneSha"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(receipt["uncertaintySha"], hashlib.sha256(mask.tobytes()).hexdigest())
        self.assertFalse(receipt["handoffEligible"])
        self.assertFalse(receipt["semanticProtectionVerified"])
        self.assertEqual(receipt["jobId"], "local-review")
        self.assertEqual(receipt["revision"], 3)
        self.assertEqual(receipt["contextSourceSha"], "c" * 64)
        self.assertEqual(receipt["contextMasterSha"], "d" * 64)

    def test_forged_or_unbound_scene_fails_closed(self):
        for change in (
            {"handoffEligible": True},
            {"reconstructionLineage": None},
            {"sourceSize": [50000001, 1]},
            {"splats": self.scene()["splats"][:-1]},
        ):
            scene = {**self.scene(), **change}
            with self.assertRaises(ValueError):
                build_uncertainty(json.dumps(scene).encode(), self.context())
        scene = self.scene(); scene["splats"][1]["sourcePixel"] = [0, 0]
        with self.assertRaises(ValueError):
            build_uncertainty(json.dumps(scene).encode(), self.context())

    def test_stale_or_mismatched_context_fails_closed(self):
        raw = json.dumps(self.scene()).encode()
        for change in ({"revision_num": 0}, {"source_sha256": "e" * 64},
                       {"technical_master_ready": False}):
            with self.assertRaisesRegex(ValueError, "CONTEXT_HOLD"):
                build_uncertainty(raw, {**self.context(), **change})
        bad = self.context(); bad["technical_qa"] = {**bad["technical_qa"], "width": 4}
        with self.assertRaisesRegex(ValueError, "CONTEXT_HOLD"):
            build_uncertainty(raw, bad)


if __name__ == "__main__":
    unittest.main()

