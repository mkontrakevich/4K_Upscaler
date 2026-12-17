"""MG ANTHRO ENGINE v0.1: original deterministic 2.5D reconstruction.

Inputs are registered, explicitly supplied landmarks and a visible-face mask.
No face detector, biometric matcher, external weights or anthropometric dataset.
Depth priors below are authored engineering hypotheses, NOT population statistics.
Depth is relative to the cheek reference plane, in units of observed face width.
Never use this prototype to verify identity, infer skull anatomy, or claim a scan.
"""
from dataclasses import dataclass
import numpy as np

VERSION = "mg-anthro-0.1"
# (relative depth, heuristic uncertainty scale); not calibrated probabilities.
PRIORS = {
    "forehead": (.025, .10), "nasion": (.045, .12),
    "nose_tip": (.23, .14), "subnasale": (.11, .13),
    "lip_center": (.10, .12), "chin": (.045, .13),
    "left_cheek": (0., .09), "right_cheek": (0., .09),
    "left_eye": (-.035, .12), "right_eye": (-.035, .12),
    "left_jaw": (-.045, .15), "right_jaw": (-.045, .15),
}
# Image-left/right, not anatomical left/right.
PROFILE_KEYS = frozenset(("forehead", "nasion", "nose_tip", "subnasale",
                          "lip_center", "chin"))
MAX_PIXELS = 4_194_304


@dataclass(frozen=True)
class HeightField:
    z: np.ndarray
    uncertainty: np.ndarray
    visible_mask: np.ndarray
    anchors: dict
    face_width_px: float
    origin_xy: tuple
    # No metric scale, independently verified depth, or biometric proof.
    version: str = VERSION

    def xyz(self):
        y, x = np.indices(self.z.shape, dtype=np.float32)
        ox, oy = self.origin_xy
        return np.stack(((x-ox)/self.face_width_px,
                         (y-oy)/self.face_width_px, self.z), axis=-1)


def reconstruct(landmarks, visible_mask, profile_depth=None):
    """Estimate visible surface from pixel-space frontal landmarks.

    profile_depth: optional {midline_name: (relative_z, uncertainty_scale)}.
    The caller MUST establish same scale, camera pose and cheek-plane datum.
    These are already registered external constraints, not raw profile pixels.
    No unobserved surface is synthesized. Invalid pixels are NaN.
    """
    mask = np.asarray(visible_mask)
    if mask.ndim != 2 or mask.dtype != np.bool_ or not mask.any() or mask.size > MAX_PIXELS:
        raise ValueError("nonempty bounded 2D boolean visible mask required")
    h, w = mask.shape
    if set(landmarks) != set(PRIORS):
        raise ValueError("all named frontal anchors required")
    points = {}
    for key in PRIORS:
        p = np.asarray(landmarks[key], dtype=float)
        if p.shape != (2,) or not np.isfinite(p).all():
            raise ValueError("finite xy required")
        x, y = p
        if not (0 <= x <= w-1 and 0 <= y <= h-1 and mask[round(y), round(x)]):
            raise ValueError("anchor outside visible face")
        points[key] = p
    if len({tuple(p) for p in points.values()}) != len(points):
        raise ValueError("duplicate anchors")
    left, right = points["left_cheek"], points["right_cheek"]
    width = float(right[0]-left[0])
    if width < 24 or abs(right[1]-left[1]) > .12*width:
        raise ValueError("frontal registration required")
    origin = (left+right)/2
    for part in ("eye", "jaw"):
        if points["left_"+part][0] >= points["right_"+part][0]:
            raise ValueError("left/right ordering")
    if any(abs(points[k][0]-origin[0]) > .30*width for k in PROFILE_KEYS):
        raise ValueError("midline registration required")
    midline = ("forehead", "nasion", "nose_tip", "subnasale", "lip_center", "chin")
    if not all(points[a][1] < points[b][1] for a,b in zip(midline, midline[1:])):
        raise ValueError("invalid vertical anatomy order")
    profile = profile_depth or {}
    if not set(profile) <= PROFILE_KEYS:
        raise ValueError("only registered midline profile constraints supported")
    anchors = {}
    for key, (mu, scale) in PRIORS.items():
        evidence = "heuristic_prior"
        if key in profile:
            p = np.asarray(profile[key], dtype=float)
            if p.shape != (2,) or not np.isfinite(p).all():
                raise ValueError("invalid profile constraint")
            z, s = p
            if not (-.5 <= z <= .7 and .005 <= s <= .5):
                raise ValueError("profile depth or uncertainty outside prototype bounds")
            if abs(z-mu) > 4*np.hypot(s,scale):
                raise ValueError("profile and prior inconsistent: review registration")
            precision = 1/scale**2 + 1/s**2
            mu = (mu/scale**2 + z/s**2)/precision
            scale = precision**-.5
            evidence = "registered_profile_plus_prior"
        anchors[key] = {"xy": points[key].tolist(), "relative_z": float(mu),
                        "uncertainty_scale": float(scale), "evidence": evidence}
    # Interpolate anchor values; smooth local blending, exact at anchor pixels.
    # Uncertainty combines heuristic anchor spread and distance from evidence.
    yy, xx = np.indices(mask.shape, dtype=np.float64)
    denom = np.zeros(mask.shape)
    total = np.zeros(mask.shape)
    second = np.zeros(mask.shape)
    nearest = np.full(mask.shape, np.inf)
    for a in anchors.values():
        x,y = a["xy"]
        d2 = ((xx-x)**2+(yy-y)**2)/width**2
        weight = 1/(d2+1e-10)
        mu,s = a["relative_z"],a["uncertainty_scale"]
        denom += weight
        total += weight*mu
        second += weight*(s*s+mu*mu)
        nearest = np.minimum(nearest, d2)
    depth = total/denom
    uncertainty = np.sqrt(np.maximum(0, second/denom-depth**2)+.16*nearest)
    depth = np.where(mask,depth,np.nan).astype(np.float32)
    uncertainty = np.where(mask,uncertainty,np.nan).astype(np.float32)
    return HeightField(depth, uncertainty, mask.copy(), anchors, width, tuple(origin))


def evaluate_held_out_profile(field, independent_depth):
    """Score only external depth constraints not used to fit this field.

    Caller is responsible for independently acquired, aligned reference data.
    RMSE uses relative face width units, not millimeters or identity accuracy.
    """
    if not independent_depth or not set(independent_depth) <= PROFILE_KEYS:
        raise ValueError("nonempty independent midline reference required")
    errors = {}
    for name,value in independent_depth.items():
        anchor = field.anchors[name]
        if anchor["evidence"] != "heuristic_prior":
            raise ValueError("cannot score a fitted profile anchor as holdout")
        z = float(value)
        if not np.isfinite(z):
            raise ValueError("finite reference required")
        errors[name] = anchor["relative_z"]-z
    return {"count":len(errors), "relative_depth_rmse":float(np.sqrt(np.mean(np.square(list(errors.values()))))),
            "signed_errors":errors, "identity_verified":False}
