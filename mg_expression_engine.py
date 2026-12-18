"""MG Expression Engine v0.8 — landmark-driven local expression basis.

Inspired by public action-unit descriptions, NOT a calibrated FACS rig.
All labels L/R mean left/right of the registered image, not anatomical sides.
Only small in-plane motion of the *observed* surface; no occlusion synthesis.
"""
from dataclasses import dataclass
from types import MappingProxyType
import numpy as np
from mg_motion_engine import local_control, deform
from mg_view_engine import surface_digest, MAX_VERTICES

# AU1/2: medial/lateral frontalis; AU12: zygomaticus major.
# Source: https://doi.org/10.3389/fpsyg.2020.00920
# Radii and gains below are authored engineering hypotheses, not study measurements.
CONTROLS = {
    "AU1_L": ("brow_inner_L", 0., .012),
    "AU1_R": ("brow_inner_R", 0., .012),
    "AU2_L": ("brow_outer_L", 0., .012),
    "AU2_R": ("brow_outer_R", 0., .012),
    "AU12_L": ("mouth_L", -.010, .015),
    "AU12_R": ("mouth_R", .010, .015),
}
FIXED = ("eye_L", "eye_R", "nasion", "nose_tip", "chin", "lip_center")
REQUIRED = tuple(item[0] for item in CONTROLS.values()) + FIXED

@dataclass(frozen=True)
class ExpressionRig:
    master_sha256: str
    controls: object
    protected: np.ndarray
    landmark_indices: object
    support_radii_px: object

def build_expression_rig(surface, landmarks):
    """Require explicit neutral frontal, integer-pixel, visible registrations.

    Build one smooth compact support per named action. Protect fixed landmark
    neighborhoods and all vertices outside the union of supports. No landmark
    detector or muscle parameter estimation is implied.
    """
    if set(landmarks) != set(REQUIRED):
        raise ValueError("all twelve registered expression landmarks required")
    xy = np.asarray(surface.source_xy)
    v = np.asarray(surface.vertices)
    if (xy.ndim != 2 or xy.shape[1] != 2 or xy.dtype.kind not in "iu"
            or v.shape != (len(xy), 3) or not 3 <= len(xy) <= MAX_VERTICES
            or not np.isfinite(v).all()):
        raise ValueError("invalid or oversized source geometry")
    lookup = {tuple(p): i for i, p in enumerate(xy)}
    if len(lookup) != len(xy):
        raise ValueError("duplicate source vertices")
    pts, indices = {}, {}
    for name in REQUIRED:
        point = np.asarray(landmarks[name], dtype=float)
        if (point.shape != (2,) or not np.isfinite(point).all()
                or np.any(point != np.floor(point)) or tuple(point) not in lookup):
            raise ValueError("landmark not on a visible registered vertex: " + name)
        pts[name] = point
        indices[name] = lookup[tuple(point)]
    if len(set(indices.values())) != len(REQUIRED):
        raise ValueError("duplicate registered landmark")
    left, right = pts["eye_L"], pts["eye_R"]
    span = right[0] - left[0]
    if span < 20 or abs(right[1]-left[1]) > .12*span:
        raise ValueError("neutral frontal registration required; eye span >=20 px")
    # Verify geometry scale against the source pixel mapping, not a new inferred scan.
    a,b = v[indices["eye_L"]], v[indices["eye_R"]]
    if b[0] <= a[0]:
        raise ValueError("invalid source coordinate frame")
    scale = span/(b[0]-a[0])
    offset = v[0,:2] - xy[0]*[1/scale,-1/scale]
    if not np.allclose(v[:,:2], xy*[1/scale,-1/scale]+offset, atol=1e-8, rtol=0):
        raise ValueError("requires original registered neutral surface")
    cx = (left[0]+right[0])/2
    if not (pts["brow_outer_L"][0] < pts["brow_inner_L"][0] < cx
            < pts["brow_inner_R"][0] < pts["brow_outer_R"][0]
            and pts["mouth_L"][0] < pts["lip_center"][0] < pts["mouth_R"][0]
            and pts["nasion"][1] < pts["nose_tip"][1] < pts["lip_center"][1] < pts["chin"][1]
            and max(left[1],right[1]) < pts["nose_tip"][1]
            and all(pts[n][1] > pts["nose_tip"][1] for n in ("mouth_L","mouth_R"))
            and all(pts[n][1] < pts["chin"][1] for n in ("mouth_L","mouth_R"))
            and all(0.06*span <= pts["eye_"+n[-1]][1]-pts[n][1] <= .60*span
                    for n in REQUIRED if n.startswith("brow_"))):
        raise ValueError("inconsistent frontal expression landmark order")
    # Smooth masks: every action's support ends before protected discs and
    # every other action center. Avoid abruptly clipping nonzero vectors.
    fixed_radius = .09*span
    fixed = np.zeros(len(xy), dtype=bool)
    for name in FIXED:
        fixed |= np.linalg.norm(xy-pts[name], axis=1) <= fixed_radius
    centers = [item[0] for item in CONTROLS.values()]
    controls, radii = {}, {}
    for action,(name,dx,dy) in CONTROLS.items():
        p = pts[name]
        d_fixed = min(np.linalg.norm(p-pts[n])-fixed_radius for n in FIXED)
        d_other = min(np.linalg.norm(p-pts[n]) for n in centers if n != name)
        radius = min(.40*span, .99*d_fixed, .95*d_other)
        if radius < max(4., .12*span):
            raise ValueError("insufficient isolated support for " + action)
        d = local_control(surface, center_xy=p, radius_px=radius,
                          displacement=(dx,dy,0.), protected=fixed)
        if not np.any(d) or not np.isfinite(d).all():
            raise ValueError("empty action support")
        d.setflags(write=False)
        controls[action] = d
        radii[action] = float(radius)
    protected = ~np.any(np.logical_or.reduce([d!=0 for d in controls.values()]),axis=1)
    if not protected[[indices[n] for n in FIXED]].all():
        raise ValueError("fixed landmark affected")
    protected.setflags(write=False)
    return ExpressionRig(surface_digest(surface), MappingProxyType(controls), protected,
                         MappingProxyType(indices), MappingProxyType(radii))

def pose_expression(surface, rig, coefficients):
    """Exact neutral reference at zero; all six explicit coefficients required."""
    return deform(surface, rig.controls, coefficients, protected=rig.protected,
                  expected_digest=rig.master_sha256)

def neutral_coefficients():
    return dict.fromkeys(CONTROLS, 0.)
