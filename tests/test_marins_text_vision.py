import hashlib
import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from marins_text_vision import detect_text, normalize_detection


class TextVisionContract(unittest.TestCase):
    def make_png(self, w=400, h=200):
        f = io.BytesIO()
        Image.new("RGB", (w, h), "white").save(f, "PNG")
        return f.getvalue()

    def test_pixel_geometry_and_digest(self):
        data = self.make_png()
        def fake(image, **kwargs):
            self.assertEqual(image.shape, (200, 400, 3))
            self.assertEqual(kwargs, {"use_det": True, "use_cls": False, "use_rec": False})
            return SimpleNamespace(boxes=[[[10, 20], [119, 20], [119, 59], [10, 59]]], scores=[0.8])
        result = detect_text(data, engine=fake)
        self.assertEqual(result["coordinate_space"], "current_raster_xy_pixels")
        self.assertEqual(result["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(result["regions"][0]["box_px"], [10, 20, 120, 60])
        self.assertEqual(result["regions"][0]["det_score"], 0.8)

    def test_no_readability_filter(self):
        result = detect_text(self.make_png(), engine=lambda *_a, **_kw: SimpleNamespace(
            boxes=[[[5, 5], [100, 5], [100, 30], [5, 30]]], scores=None))
        self.assertEqual(len(result["regions"]), 1)

    def test_empty_detection(self):
        result = detect_text(self.make_png(), engine=lambda *_a, **_kw: SimpleNamespace(boxes=None))
        self.assertEqual(result["regions"], [])

    def test_bad_geometry_rejected(self):
        for bad in ([[[10, 20], [999, 20], [999, 60], [10, 60]]],
                    [[[10, 20], [10, 20], [10, 20], [10, 20]]],
                    [[[np.nan, 20], [100, 20], [100, 60], [10, 60]]]):
            with self.assertRaises(ValueError):
                normalize_detection(bad, None, 400, 200)

    def test_resource_limit(self):
        with self.assertRaisesRegex(ValueError, "ocr_invalid_dimensions"):
            detect_text(self.make_png(2201, 200), engine=lambda *_a, **_kw: self.fail("inference must not run"))


if __name__ == "__main__":
    unittest.main()
