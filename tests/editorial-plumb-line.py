#!/usr/bin/env python3
"""Independent optical line QA, no paid operations."""
import sys
from pathlib import Path
import cv2
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from editorial_plumb_line_guard import audit,radial,choose_profile,review_image,correct_residual,extract,_radial_inverse

# Known physical line geometry, with perspective preserved: use horizontal
# and vertical lines away from optical center, all independently distributed.
lines=[]
for offset in [-.58,-.43,-.29,.29,.43,.58]:
    t=np.linspace(-.68,.68,33)
    lines.append(np.column_stack([t,np.full_like(t,offset)]))
    lines.append(np.column_stack([np.full_like(t,offset),t]))
a=audit(lines)
assert a["status"]=="STRAIGHT_WITHIN_MEASURED_TOLERANCE",a
strength,proof=choose_profile(lines,lambda p,s:radial(p,-.06*s))
assert strength==0 and proof["status"]=="IDENTITY_PRESERVED",proof
for k in [-.065,.065]:
    curved=[radial(p,k) for p in lines]
    bad=audit(curved)
    assert bad["status"]=="RESIDUAL_CURVATURE_DETECTED",bad
    assert np.sign(bad["candidate_radial_coefficient"])==-np.sign(k)
    # Exact inverse of the injected distortion provides a calibrated candidate.
    def inverse(p,s):
        r=np.linalg.norm(p,axis=1,keepdims=True)
        z=r.copy()
        for _ in range(10):z-=(z+k*z**3-r)/(1+3*k*z*z)
        exact=p*np.divide(z,r,out=np.ones_like(z),where=r>1e-8)
        return p+s*(exact-p)
    strength,proof=choose_profile(curved,inverse)
    assert strength==1 and proof["validation_improvement"]>.95,proof
    assert audit([inverse(p,strength) for p in curved])["status"]=="STRAIGHT_WITHIN_MEASURED_TOLERANCE"

# Pixel-level test with independent contour extraction, not mocked line input.
w,h=1200,900
grid=np.full((h,w,3),9000,np.uint16)
# Disconnected long edges on both axes with wide spatial coverage.
for y in [65,135,205,695,765,835]:cv2.line(grid,(35,y),(610,y),(51000,51000,51000),5)
for x in [665,745,825,905,985,1065,1145]:cv2.line(grid,(x,35),(x,865),(51000,51000,51000),5)
clean=review_image(grid)
assert clean["status"]=="STRAIGHT_WITHIN_MEASURED_TOLERANCE",clean
# Build distorted image by known radial inverse remap. A constant border is
# deliberately excluded by edge tracing and distributed line requirements.
mx,my,_=_radial_inverse(w,h,-.055,1.,0,h)
warped=cv2.remap(grid,mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
observed=review_image(warped)
assert observed["status"]=="RESIDUAL_CURVATURE_DETECTED",observed
corrected,proof=correct_residual(warped)
assert proof["status"]=="APPLIED",proof
assert review_image(corrected)["status"]=="STRAIGHT_WITHIN_MEASURED_TOLERANCE"
assert not np.array_equal(corrected,warped)
assert corrected.shape==warped.shape and corrected.dtype==np.uint16
print("PLUMB_LINE_RADIAL_CORRECTION_PASS",observed,proof["after"])
