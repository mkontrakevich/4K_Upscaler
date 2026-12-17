"""Deterministic tests; real face coverage and identity QA require separate acceptance."""
import base64
import io
import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mg_identity_engine import (
    face_lock_requested, append_identity_prompt, reference_payload,
    protect_source_cores, validate_boxes, detect_face_proposals,
)


class IdentityEngineTests(unittest.TestCase):
    def setUp(self):
        self.source = Image.fromarray(np.random.default_rng(42).integers(
            0, 256, (120, 160, 3), dtype=np.uint8))
        self.boxes = [(100, 30, 30, 32), (20, 40, 35, 40)]

    def test_hard_lock_policy(self):
        self.assertTrue(face_lock_requested('{"faces_identity":"hard"}'))
        for p in ['{}', 'null', '[]', 'invalid', '{"faces_identity":"soft"}']:
            self.assertFalse(face_lock_requested(p))
        self.assertIn("MG FACE LOCK / HARD", append_identity_prompt("Enhance"))

    def test_reference_order_and_valid_images(self):
        refs, positions = reference_payload(self.source, self.boxes)
        self.assertEqual(len(refs), 2)
        self.assertIn("Image 2: face ID 1, center x=0.2344", positions)
        self.assertIn("Image 3: face ID 2, center x=0.7188", positions)
        for ref in refs:
            encoded = ref["image_url"]["url"].split(",", 1)[1]
            with Image.open(io.BytesIO(base64.b64decode(encoded))) as im:
                self.assertEqual(im.format, "JPEG")
                self.assertLessEqual(max(im.size), 768)

    def test_exact_core_and_unchanged_background(self):
        donor = Image.new("RGB", (320, 240), (4, 8, 12))
        restored, proof = protect_source_cores(self.source, donor, self.boxes)
        expected = np.asarray(self.source.resize(donor.size, Image.Resampling.BICUBIC))
        actual = np.asarray(restored)
        for x, y, w, h in self.boxes:
            np.testing.assert_array_equal(actual[y*2:(y+h)*2,x*2:(x+w)*2],
                                          expected[y*2:(y+h)*2,x*2:(x+w)*2])
        np.testing.assert_array_equal(actual[0, 0], np.array([4,8,12]))
        self.assertTrue(proof["source_core_exact"])
        self.assertFalse(proof["detector_completeness_verified"])

    def test_fail_closed_inputs(self):
        for boxes in [[], [(0,0,20,20)], [(-1,0,30,30)], [(150,0,30,30)], self.boxes*3]:
            with self.assertRaises(ValueError):
                validate_boxes(boxes, self.source.size)
        with self.assertRaisesRegex(ValueError, "CANVAS_MISMATCH"):
            protect_source_cores(self.source, Image.new("RGB", (320,320)), self.boxes)

    def test_blank_image_never_claims_confirmed_face(self):
        with self.assertRaisesRegex(ValueError, "NO_CONFIRMED_FACE"):
            detect_face_proposals(Image.new("RGB", (320,240), "gray"))


if __name__ == "__main__":
    unittest.main()
