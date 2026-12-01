"""MARINS TEXT VISION v1: pixel-space text detection, not a glyph mask.

The detector runs before recognition; unreadable decorative letters are not
filtered by recognition confidence. No model/API credentials are needed.
Input is an already oriented raster crop from the same browser image used
for the protection preview; output coordinates refer to that exact raster.
"""
from __future__ import annotations

import hashlib
import io
import math
import time
from functools import lru_cache
from pathlib import Path
from importlib.util import find_spec

import cv2
import numpy as np
from PIL import Image

VERSION = 1
MAX_BYTES = 8 * 1024 * 1024
MAX_SIDE = 2200
MAX_PIXELS = 4_000_000
MAX_REGIONS = 96


@lru_cache(maxsize=1)
def _engine():
    from rapidocr import RapidOCR

    # The pinned wheel ships the default models; missing files are a build
    # error, not permission to download arbitrary weights at request time.
    root = Path(find_spec("rapidocr").origin).parent / "models"
    required = ("PP-OCRv6_det_small.onnx", "PP-OCRv6_rec_small.onnx", "ch_ppocr_mobile_v2.0_cls_mobile.onnx")
    if not all((root / name).is_file() for name in required):
        raise RuntimeError("ocr_bundled_models_missing")

    # These are config keys in the pinned 3.9.2 release. Model initialization
    # is verified during the image build, not deferred to an end-user download.
    return RapidOCR(params={
        "EngineConfig.onnxruntime.intra_op_num_threads": 1,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        "Global.max_side_len": 2200,
        "Global.use_cls": False,
        "Global.use_rec": False,
        "Det.limit_type": "max",
        "Det.limit_side_len": 1920,
        "Det.box_thresh": 0.45,
    })


def _decode(data: bytes):
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError("ocr_invalid_bytes")
    with Image.open(io.BytesIO(data)) as im:
        if im.format not in {"PNG", "JPEG", "WEBP"}:
            raise ValueError("ocr_unsupported_raster")
        w, h = im.size
        if min(w, h) < 16 or max(w, h) > MAX_SIDE or w * h > MAX_PIXELS:
            raise ValueError("ocr_invalid_dimensions")
        # Browser-generated raster: there must be no alternate EXIF orientation.
        if im.getexif().get(274, 1) != 1:
            raise ValueError("ocr_orientation_not_normalized")
        im.load()
        return cv2.cvtColor(np.asarray(im.convert("RGB")), cv2.COLOR_RGB2BGR)


def normalize_detection(boxes, scores, width: int, height: int):
    if boxes is None:
        return []
    if len(boxes) > MAX_REGIONS:
        raise ValueError("ocr_region_limit")
    regions = []
    for i, raw in enumerate(boxes):
        q = np.asarray(raw, dtype=float)
        if q.shape != (4, 2) or not np.isfinite(q).all():
            raise ValueError("ocr_invalid_polygon")
        # A wrong coordinate contract must never be silently rescaled.
        if (q[:, 0] < -1).any() or (q[:, 1] < -1).any() or (q[:, 0] > width + 1).any() or (q[:, 1] > height + 1).any():
            raise ValueError("ocr_polygon_outside_raster")
        q[:, 0] = np.clip(q[:, 0], 0, width - 1)
        q[:, 1] = np.clip(q[:, 1], 0, height - 1)
        left = max(0, math.floor(q[:, 0].min()))
        top = max(0, math.floor(q[:, 1].min()))
        right = min(width, math.ceil(q[:, 0].max()) + 1)
        bottom = min(height, math.ceil(q[:, 1].max()) + 1)
        if right <= left or bottom <= top or abs(cv2.contourArea(q.astype(np.float32))) < 4:
            raise ValueError("ocr_degenerate_polygon")
        score = None
        if scores is not None and i < len(scores):
            n = float(scores[i])
            if math.isfinite(n) and 0 <= n <= 1:
                score = round(n, 5)
        regions.append({
            "polygon_px": np.round(q, 3).tolist(),
            "box_px": [left, top, right, bottom],
            "det_score": score,
        })
    return regions


def detect_text(data: bytes, engine=None):
    started = time.monotonic()
    image = _decode(data)
    h, w = image.shape[:2]
    detector = _engine() if engine is None else engine
    result = detector(image, use_det=True, use_cls=False, use_rec=False)
    regions = normalize_detection(result.boxes, getattr(result, "scores", None), w, h)
    return {
        "ok": True,
        "text_vision_version": VERSION,
        "engine": "RapidOCR 3.9.2 / PP-OCRv6 / ONNX CPU",
        "coordinate_space": "current_raster_xy_pixels",
        "width": w,
        "height": h,
        "sha256": hashlib.sha256(data).hexdigest(),
        "regions": regions,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
    }


def smoke():
    # Build/CI must actually exercise inference, not just import the library.
    canvas = np.full((256, 960, 3), 255, np.uint8)
    cv2.putText(canvas, "MARINS PARK HOTEL", (36, 155), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (20, 20, 20), 4, cv2.LINE_AA)
    ok, encoded = cv2.imencode(".png", canvas)
    assert ok
    out = detect_text(encoded.tobytes())
    assert out["regions"], "RapidOCR failed to detect synthetic signage"
    assert out["width"] == 960 and out["height"] == 256
    assert any(r["box_px"][1] < 160 and r["box_px"][3] > 95 for r in out["regions"])
    print("MARINS_TEXT_VISION_SMOKE_OK", len(out["regions"]), out["elapsed_ms"])


if __name__ == "__main__":
    smoke()
