"""Experimental MG Identity Engine: source references and deterministic pixel guard.

Face detection is a proposal, not proof of completeness. No identity recognition,
persistent biometric templates, extra provider calls or learned face reconstruction.
"""
from __future__ import annotations

import base64
import io
import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

IDENTITY_PROMPT = (
    "MG FACE LOCK / HARD: Preserve every person's exact facial identity, facial geometry, "
    "natural asymmetry, age, expression, gaze, eye shape, nose, lips, jawline, hairline "
    "and distinguishing details. Never swap, beautify, rejuvenate, reshape, reconstruct "
    "or invent faces. Restore only details supported by the source. Preserve the number "
    "and positions of people. Identity takes priority over all enhancement requests. "
    "The first image is the only composition and camera reference; subsequent face crops "
    "are identity detail references for the specified locations, not additional people."
)
MAX_FACES = 4
MAX_PIXELS = 50_000_000


def face_lock_requested(profile_json: str) -> bool:
    try:
        profile = json.loads(profile_json or "{}")
    except (TypeError, ValueError):
        return False
    return isinstance(profile, dict) and str(profile.get("faces_identity", "")).lower() == "hard"


def load_source(path: Path) -> Image.Image:
    with Image.open(path) as raw:
        if raw.width * raw.height > MAX_PIXELS or getattr(raw, "n_frames", 1) != 1:
            raise ValueError("IDENTITY_SOURCE_UNSUPPORTED")
        return ImageOps.exif_transpose(raw).convert("RGB")


def validate_boxes(boxes, size):
    width, height = size
    normalized = []
    for box in boxes:
        x, y, w, h = (int(v) for v in box)
        if min(w, h) < 24 or min(x, y) < 0 or x+w > width or y+h > height:
            raise ValueError("IDENTITY_FACE_BOX_INVALID")
        normalized.append((x, y, w, h))
    if not normalized:
        raise ValueError("IDENTITY_NO_CONFIRMED_FACE")
    if len(normalized) > MAX_FACES:
        raise ValueError("IDENTITY_REFERENCE_LIMIT")
    return sorted(normalized, key=lambda b: (b[0], b[1]))


def detect_face_proposals(image: Image.Image):
    """Frontal Haar proposals only; profile/occluded/tiny faces require stronger detector."""
    gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)
    path = str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
    detector = cv2.CascadeClassifier(path)
    if detector.empty():
        raise RuntimeError("IDENTITY_DETECTOR_UNAVAILABLE")
    boxes = detector.detectMultiScale(cv2.equalizeHist(gray), scaleFactor=1.08,
                                     minNeighbors=6, minSize=(24, 24))
    return validate_boxes(boxes, image.size)


def append_identity_prompt(prompt: str) -> str:
    return prompt.rstrip() + "\n\n" + IDENTITY_PROMPT


def reference_payload(image: Image.Image, boxes):
    """In-memory only; stable left-to-right IDs, normalized coordinates, no crop upscaling."""
    boxes = validate_boxes(boxes, image.size)
    width, height = image.size
    references, locations = [], []
    for i, (x, y, w, h) in enumerate(boxes, 1):
        pad = math.ceil(max(w, h) * .35)
        crop = image.crop((max(0, x-pad), max(0, y-pad),
                           min(width, x+w+pad), min(height, y+h+pad)))
        crop.thumbnail((768, 768), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        crop.save(buffer, "JPEG", quality=96, subsampling=0)
        url = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
        references.append({"type": "image_url", "image_url": {"url": url}})
        locations.append(f"Image {i+1}: face ID {i}, center x={(x+w/2)/width:.4f}, "
                         f"y={(y+h/2)/height:.4f} in image 1 (top-left origin).")
    return references, "\n".join(locations)


def protect_source_cores(source: Image.Image, candidate: Image.Image, boxes):
    """Restore exact bicubic source pixels in the face boxes, feather the exterior.
    Caller must independently establish same camera and canvas alignment first.
    This proves protected core provenance, not detector completeness or face identity.
    """
    boxes = validate_boxes(boxes, source.size)
    sw, sh = source.size
    tw, th = candidate.size
    if tw*th > MAX_PIXELS or abs(th - sh * tw/sw) > 1:
        raise ValueError("IDENTITY_CANVAS_MISMATCH")
    base = np.asarray(source.convert("RGB").resize((tw, th), Image.Resampling.BICUBIC))
    output = np.array(candidate.convert("RGB"))
    sx, sy = tw/sw, th/sh
    mask = np.zeros((th, tw), np.uint8)
    for x, y, w, h in boxes:
        x0, y0 = max(0, math.floor((x-w*.12)*sx)), max(0, math.floor((y-h*.12)*sy))
        x1, y1 = min(tw, math.ceil((x+w*1.12)*sx)), min(th, math.ceil((y+h*1.12)*sy))
        mask[y0:y1, x0:x1] = 1
    # Distance outside core; original pixels are exact at every core location.
    dist = cv2.distanceTransform(1-mask, cv2.DIST_L2, 5)
    feather = max(2, round(min(tw, th)*.008))
    a = np.clip(1-dist/feather, 0, 1)
    a = a*a*(3-2*a)
    blend = np.rint(base*a[...,None]+output*(1-a[...,None])).astype(np.uint8)
    core = mask.astype(bool)
    blend[core] = base[core]
    if not np.array_equal(blend[core], base[core]):
        raise RuntimeError("IDENTITY_SOURCE_CORE_MISMATCH")
    return Image.fromarray(blend), {"version":1,"method":"source_core_bicubic_feather",
        "face_proposals":len(boxes),"source_core_exact":True,
        "human_visual_qa_required":True,"detector_completeness_verified":False}


def _face_iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    intersection = max(0, min(ax+aw, bx+bw)-max(ax, bx)) * max(0, min(ay+ah, by+bh)-max(ay, by))
    return intersection / max(1, aw*ah+bw*bh-intersection)


def check_face_layout(source: Image.Image, candidate: Image.Image, source_boxes, candidate_boxes):
    """Conservative spatial consistency test. Does not recognize or identify a person."""
    source_boxes = validate_boxes(source_boxes, source.size)
    candidate_boxes = validate_boxes(candidate_boxes, candidate.size)
    if len(source_boxes) != len(candidate_boxes):
        raise ValueError("IDENTITY_FACE_COUNT_MISMATCH")
    sx, sy = candidate.width/source.width, candidate.height/source.height
    remaining = list(candidate_boxes)
    scores = []
    for x, y, w, h in source_boxes:
        expected = (x*sx, y*sy, w*sx, h*sy)
        ranked = sorted(((_face_iou(expected, b), i) for i, b in enumerate(remaining)), reverse=True)
        score, index = ranked[0]
        if score < .65 or (len(ranked) > 1 and ranked[1][0] > .25):
            raise ValueError("IDENTITY_FACE_LAYOUT_HOLD")
        remaining.pop(index)
        scores.append(score)
    return {"matched_face_proposals":len(scores), "min_box_iou":round(min(scores),4),
            "layout_check":"position_only_not_biometric", "threshold_experimental":True}


def recover_review_candidate(source_path: Path, candidate_path: Path, destination: Path, validation: dict):
    """Isolated trial: scene QA + face layout + exact-source protected cores.
    No extra provider request. Unknown coverage is explicit and human review is mandatory.
    """
    if (not isinstance(validation, dict) or validation.get("passed") is not True
            or validation.get("failed_checks") or validation.get("mandatory_failures")
            or str(validation.get("decision","")).upper().startswith("REJECTED")
            or validation.get("camera_view_lock", {}).get("passed") is not True):
        raise ValueError("IDENTITY_SCENE_QA_HOLD")
    source = load_source(source_path)
    candidate = load_source(candidate_path)
    if abs(candidate.height-source.height*candidate.width/source.width) > 1:
        raise ValueError("IDENTITY_CANVAS_MISMATCH")
    boxes = detect_face_proposals(source)
    result_boxes = detect_face_proposals(candidate)
    layout = check_face_layout(source, candidate, boxes, result_boxes)
    restored, proof = protect_source_cores(source, candidate, boxes)
    import hashlib
    def sha(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".partial.png")
    try:
        restored.save(temporary, format="PNG")
        with Image.open(temporary) as decoded:
            if decoded.mode != "RGB" or decoded.size != restored.size or not np.array_equal(np.asarray(decoded), np.asarray(restored)):
                raise RuntimeError("IDENTITY_PNG_ROUNDTRIP_MISMATCH")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return {**proof, **layout, "source_sha256":sha(source_path),
            "result_sha256":sha(destination), "donor_sha256":sha(candidate_path),
            "lossless_png_verified":True, "scene_camera_check_passed":True,
            "face_identity_independently_verified":False,
            "automatic_acceptance_allowed":False}
