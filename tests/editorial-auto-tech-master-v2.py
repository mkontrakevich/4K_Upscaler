#!/usr/bin/env python3
"""Acceptance tests for active TECH MASTER V2 correction stages."""
from pathlib import Path
import sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))

from editorial_auto_optics import (
    apply as apply_optics, _profile_for, _find_lensfun,
    _apply_vignetting, _apply_tca
)
from editorial_source_metadata import extract_source_metadata
from editorial_auto_photometry import apply as apply_photo
from editorial_auto_vertical_perspective import _vertical_vp, _pixel_homography

# Missing metadata is never guessed, regardless of file format.
raster=np.full((480,640,3),22000,np.uint16)
out,e=apply_optics(raster,Path("/tmp/not-used.jpg"),"RASTER",{
    "source_kind":"RASTER","make":None,"camera":None,"lens":None,
    "lens_make":None,"focal_mm":None,"aperture":None,"focus_distance_m":None,
    "optics_identity_complete":False,"vignetting_metadata_complete":False,
})
assert e["status"]=="HOLD"
assert e["distortion"]["status"]=="HOLD"
assert np.array_equal(out,raster)


# JPEG/TIFF-style rendered source can carry trustworthy EXIF. Metadata extraction
# is format-independent and therefore not tied to ARW.
from PIL import Image
import tempfile
with tempfile.TemporaryDirectory() as td:
    jpeg=Path(td)/"nikon.jpg"
    im=Image.new("RGB",(640,480),(80,90,100))
    ex=Image.Exif()
    ex[271]="NIKON CORPORATION"
    ex[272]="NIKON D3S"
    ex[42036]="Nikkor 28mm f/2.8D AF"
    ex[37386]=(28,1)
    ex[33437]=(40,10)
    im.save(jpeg,exif=ex)
    meta=extract_source_metadata(jpeg,"RASTER")
    assert meta["make"]=="NIKON CORPORATION",meta
    assert meta["camera"]=="NIKON D3S",meta
    assert "28mm" in meta["lens"],meta
    assert abs(meta["focal_mm"]-28.0)<.01,meta
    cam,lens,reason=_find_lensfun(meta)
    assert cam is not None and lens is not None,(meta,reason)
    rendered=np.full((480,640,3),22000,np.uint16)
    rendered_out,proof=apply_optics(rendered,jpeg,"RASTER",meta)
    assert proof["profile_verified"] is True,proof
    assert proof["engine"]=="AUTO_PROFILED_OPTICS_V2"
    assert proof["chromatic_aberration"]["status"]=="HOLD"
    assert proof["chromatic_aberration"]["reason"]=="NONLINEAR_RENDERED_SOURCE_UNSAFE_FOR_PROFILE_TCA"
    assert proof["vignetting"]["status"]=="HOLD"
    assert proof["vignetting"]["reason"]=="NONLINEAR_RENDERED_SOURCE_UNSAFE_FOR_PROFILE_VIGNETTING"
    assert proof["distortion"]["status"]=="HOLD",proof
    assert proof["distortion"]["profile_strength"]==0 and proof["distortion"]["plumb_line_guard"]["status"]=="UNVERIFIED",proof
    assert np.array_equal(rendered_out,rendered)

# Lensfun stages for linear RAW are independent. A profile with suitable
# calibration can correct vignetting/TCA even though the source extension is irrelevant.
raw_meta={
    "source_kind":"CAMERA_RAW",
    "make":"Canon","camera":"Canon EOS 5D Mark IV",
    "lens_make":"Sigma","lens":"Sigma 8mm f/3.5 EX DG circular fisheye",
    "focal_mm":8.0,"aperture":11.0,"focus_distance_m":10.0,
    "optics_identity_complete":True,"vignetting_metadata_complete":True,
}
cam2,lens2,reason2=_find_lensfun(raw_meta)
assert cam2 is not None and lens2 is not None,(raw_meta,reason2)
linear=np.zeros((360,540,3),np.uint16)
yy,xx=np.mgrid[0:360,0:540]
base=(.15+.55*(xx/539.0)).astype(np.float32)
for ch in range(3):
    linear[...,ch]=np.uint16(np.rint(np.clip(base*(1.0+.015*(ch-1)),0,1)*65535))
vig_out,vig=_apply_vignetting(linear,cam2,lens2,raw_meta)
tca_out,tca=_apply_tca(vig_out,cam2,lens2,raw_meta)
assert vig["status"] in ("APPLIED","NO_CHANGE_NEEDED","HOLD"),vig
assert tca["status"] in ("APPLIED","NO_CHANGE_NEEDED","HOLD"),tca
assert vig["HDR_applied"] is False and vig["generative_processing"] is False
assert tca["HDR_applied"] is False and tca["generative_processing"] is False
assert vig_out.shape==linear.shape and tca_out.shape==linear.shape

# The verified Sony 16 mm profile is discoverable by exact metadata only.
p=_profile_for({"make":"SONY","camera":"ILCE-7M4","lens":"FE 16-35mm F2.8 GM","focal_mm":16.0})
assert p and p["id"]=="SONY_FE1635F28GM_16MM_PTLENS_3RD_PARTY"
assert _profile_for({"make":"SONY","camera":"ILCE-7M4","lens":"UNKNOWN","focal_mm":16.0}) is None

# A histogram is observational evidence, not a calibrated exposure target.
# High-key architecture, snow, clipping, low-key and warm interiors remain
# unchanged unless a separate justified photometric correction is requested.
for label,values,kind in (
    ("white_facade",(.80,.80,.80),"RASTER"),
    ("snow",(.97,.98,1.0),"RASTER"),
    ("bright_interior",(.76,.72,.69),"RASTER"),
    ("low_key",(.06,.045,.03),"RASTER"),
    ("warm_material",(.300,.285,.280),"RASTER"),
    ("dark_linear_RAW",(.025,.025,.025),"CAMERA_RAW"),
    ("bright_linear_RAW",(.80,.80,.80),"CAMERA_RAW"),
):
    source=np.empty((520,760,3),np.uint16)
    source[:]=np.uint16(np.rint(np.asarray(values)*65535))
    output,proof=apply_photo(source,kind)
    assert np.array_equal(output,source),label
    assert proof["policy"]=="EVIDENCE_ONLY_V2",proof
    assert proof["exposure_ev"]==0 and proof["gain_rgb"]==[1,1,1],proof
    assert proof["operations"]==[] and proof["changed_mean_absolute_fraction"]==0,proof
    assert proof["status"]=="HOLD" and proof["exposure_status"]=="HOLD" and proof["color_status"]=="HOLD",proof
    assert proof["evidence"]["assessment"]=="OBSERVATION_ONLY",proof
    assert proof["HDR_applied"] is False and proof["generative_processing"] is False
    if label=="white_facade":
        assert abs(proof["evidence"]["display_luminance_percentiles"]["p50"]-.80)<.001,proof
    if label=="snow":
        assert proof["evidence"]["source_saturated_fraction"]==1.0,proof
    print("PHOTOMETRIC_PRESERVATION_PASS",label,proof["exposure_ev"])

# Synthetic distributed verticals converging at a stable off-frame VP produce
# a valid camera-level vertical perspective model, not facade frontalization.
vp=(.5,-2.0)
lines=[]
for xb in (.10,.20,.30,.40,.60,.70,.80,.90):
    # line through bottom point (xb,.92) and vp; sample two in-frame y values
    def x_at(y):
        t=(y-vp[1])/(.92-vp[1])
        return vp[0]+t*(xb-vp[0])
    p=[x_at(.12),.12,x_at(.92),.92]
    dx=p[2]-p[0];dy=p[3]-p[1]
    angle=np.degrees(np.arctan2(dy,dx))
    if angle<0: angle+=180
    lines.append({"xyxy_norm":[float(x) for x in p],"orientation_deg":float(angle)})
analysis={"status":"OBSERVATION_ONLY","diagnostic_lines":lines}
estimated,evidence=_vertical_vp(analysis)
assert estimated is not None,evidence
assert abs(estimated[0]-vp[0])<.03 and abs(estimated[1]-vp[1])<.20,(estimated,evidence)
H,reason=_pixel_homography(1200,800,estimated)
assert reason is None and H.shape==(3,3)

print("AUTO_TECH_MASTER_V2_COMPONENTS_PASS")

# Distant vertical VP with real tilted pixel lines: a remote VP is not proof
# of level camera. Fix weak convergence AND residual roll together.
import cv2
import editorial_auto_vertical_perspective as vp_module
from editorial_auto_perspective_analysis import analyze
w,h=1280,720
grid=np.full((h,w,3),9000,np.uint16)
for x in range(160,1121,96):
    cv2.line(grid,(x,100),(x,620),(54000,54000,54000),4)
for y in range(110,620,85):
    cv2.line(grid,(120,y),(1160,y),(41000,41000,41000),4)
known=(.68,-13.5)
H,reason=vp_module._pixel_homography(w,h,known)
assert H is not None,reason
tilted=cv2.warpPerspective(grid,np.linalg.inv(H),(w,h),flags=cv2.INTER_LINEAR,borderValue=(9000,9000,9000))
observation=analyze(tilted)
assert abs(observation["verticals"]["median_tilt_deg"])>.45,observation["verticals"]
# Isolate the regression in the correction policy using a calibrated synthetic
# VP; production still measures VP from line evidence. Post-warp QA is real.
original_vp=vp_module._vertical_vp
try:
    vp_module._vertical_vp=lambda _: (known,{"line_count":20,"angular_support_ratio":1.0,"median_angular_error_deg":0.0})
    result,proof=vp_module.apply(tilted,observation)
finally:
    vp_module._vertical_vp=original_vp
assert proof["status"]=="APPLIED",proof
assert proof["evidence"]["remote_vp"] is True
assert proof["facade_frontality_changed"] is False
assert proof["horizontal_depth_preserved_by_design"] is True
assert abs(proof["vertical_residual_after_deg"])<=.45
assert result.shape==tilted.shape and result.dtype==np.uint16
assert not np.array_equal(result,tilted)
print("REMOTE_VP_WITH_CAMERA_TILT_CORRECTION_PASS")


# FRONT ALIGN: real raster line detection, not a hand-entered desired angle.
# Simulate residual horizontal skew after a successful pitch correction.
from editorial_auto_vertical_perspective import _front_horizontal_model
w,h=1280,800
facade=np.full((h,w,3),10000,np.uint16)
for x in range(120,1161,104):
    cv2.line(facade,(x,100),(x,700),(49000,49000,49000),4)
for y in range(120,701,80):
    cv2.line(facade,(95,y),(1185,y),(47000,47000,47000),4)
N=np.array([[1/(w-1),0,-.5],[0,1/(h-1),-.5],[0,0,1]],float)
warp=np.linalg.inv(N)@np.array([[1,0,0],[.018,1,0],[.025,0,1]],float)@N
skewed=cv2.warpPerspective(facade,warp,(w,h),flags=cv2.INTER_LINEAR,borderValue=(10000,10000,10000))
obs=analyze(skewed)
M,pre=_front_horizontal_model(obs,w,h)
assert M is not None,pre
assert pre["status"]=="CANDIDATE" and pre["p90_deg"]>.30,pre
fixed=cv2.warpPerspective(skewed,M,(w,h),flags=cv2.INTER_LINEAR,borderValue=(10000,10000,10000))
_,post=_front_horizontal_model(analyze(fixed),w,h)
assert post["status"]=="NO_CHANGE_NEEDED",post
assert post["p90_deg"]<=.30 and post["p90_deg"]<pre["p90_deg"]*.75,(pre,post)
# An intentional angular shot cannot be frontally transformed.
assert _front_horizontal_model({**obs,"scene":{"intent":"ANGLE"}},w,h)[0] is None
# The full post-pitch solver composes a single warp against its input.
known=(.5,-8.0)
H,reason=vp_module._pixel_homography(w,h,known)
assert H is not None,reason
tilted=cv2.warpPerspective(skewed,np.linalg.inv(H),(w,h),flags=cv2.INTER_LINEAR,borderValue=(10000,10000,10000))
obs2=analyze(tilted)
before=tilted.copy()
original_vp=vp_module._vertical_vp
try:
    vp_module._vertical_vp=lambda _: (known,{"line_count":20,"angular_support_ratio":1.0,"median_angular_error_deg":0.0})
    result,proof=vp_module.apply(tilted,obs2)
finally:
    vp_module._vertical_vp=original_vp
assert np.array_equal(before,tilted)
assert proof["status"]=="APPLIED",proof
assert proof["frontality_review"]["status"]=="APPLIED",proof
assert proof["facade_frontality_changed"] is True,proof
assert proof["frontality_review"]["after"]["p90_deg"]<=.30,proof
assert abs(proof["vertical_residual_after_deg"])<=.45
assert 0<proof["invalid_border_fraction"]<=.45
assert proof["crop_area_fraction"]==0
assert proof["canvas_review"]["source_extent_preserved"] is True
assert proof["HDR_applied"] is False and proof["generative_processing"] is False
print("POST_VERTICAL_FRONT_ALIGNMENT_SYNTHETIC_PASS",pre,post)


# Forced framing-limit fallback uses the actual measured DSC03826 VP,
# on a synthetic raster with known geometry; not a claim of real-image QA.
w,h=1200,800
grid=np.full((h,w,3),12000,np.uint16)
for x in range(90,1120,85):cv2.line(grid,(x,40),(x,760),(52000,52000,52000),4)
for y in range(90,750,85):cv2.line(grid,(40,y),(1160,y),(47000,47000,47000),4)
vp=(.357751,-3.734883)
H,_=vp_module._pixel_homography(w,h,vp)
distorted=cv2.warpPerspective(grid,np.linalg.inv(H),(w,h),borderValue=(12000,12000,12000))
obs=analyze(distorted)
old_vp,old_zoom=vp_module._vertical_vp,vp_module.MAX_ZOOM
try:
    vp_module._vertical_vp=lambda _: (vp,{"line_count":51,"angular_support_ratio":.94118,"median_angular_error_deg":.25425})
    vp_module.MAX_ZOOM=1.0
    corrected,proof=vp_module.apply(distorted,obs)
finally:
    vp_module._vertical_vp=old_vp
    vp_module.MAX_ZOOM=old_zoom
assert proof["status"]=="APPLIED",proof
canvas=proof["canvas_review"]
assert canvas["status"]=="BACKGROUND_FILLED",proof
assert canvas["source_extent_preserved"] is True
assert canvas["blank_pixels_excluded_from_geometry_QA"] is True
assert 0<canvas["background_fraction"]<=.45
assert proof["crop_area_fraction"]==0 and proof["invalid_border_fraction"]==canvas["background_fraction"]
assert corrected.shape==distorted.shape
assert abs(proof["vertical_residual_after_deg"])<=.45
gray=np.all(corrected==32768,axis=2)
assert abs(float(gray.mean())-canvas["background_fraction"])<.002
assert all(0<=v<=1 for p in canvas["projected_source_corners_norm"] for v in p)
assert proof["generative_processing"] is False
print("FULL_EXTENT_CANVAS_FALLBACK_PASS",canvas["background_fraction"],proof["vertical_residual_after_deg"])


# Photometry V3: controlled synthetic exposure, not a claim about real scenes.
# Distributed detail in a dark but non-low-key architectural exposure.
ramp=np.tile(np.linspace(.11,.53,760,dtype=np.float32),(520,1))
cast=np.stack([ramp*1.025,ramp,ramp*.975],axis=2)
photo=np.rint(cast*65535).astype(np.uint16)
mask=np.ones(photo.shape[:2],np.uint8);mask[:40,:]=0
photo[:40,:]=32768
original=photo.copy()
fixed,report=apply_photo(photo,"RASTER",scene={"type":"PSEUDO_FRONTAL","mode":"MAIN_PLANE"},valid_mask=mask)
assert report["status"]=="APPLIED",report
assert report["policy"]=="BOUNDED_SCENE_PHOTOMETRY_V3",report
assert 0<report["exposure_ev"]<=.5 and report["clipped_pixel_fraction"]<=.001,report
assert np.array_equal(fixed[:40],photo[:40]) and np.array_equal(photo,original)
assert np.median(fixed[mask>0])>np.median(photo[mask>0])
assert report["evidence"]["exposure_analysis"]["fusion"] is False
assert [p["ev"] for p in report["evidence"]["exposure_analysis"]["probes"]]==[-2,0,2]
for typ in ("STAGE","PORTRAIT","REPORTAGE","UNKNOWN"):
    untouched,e=apply_photo(photo,"RASTER",scene={"type":typ},valid_mask=mask)
    assert np.array_equal(untouched,photo) and e["status"]=="HOLD"
    assert e["evidence"]["exposure_analysis"]["status"]=="MEASURED"
# Bright snow and clipped sources must never be treated as underexposed.
snow=np.full_like(photo,65535)
unchanged,e=apply_photo(snow,"RASTER",scene={"type":"FRONTAL"})
assert np.array_equal(snow,unchanged)
assert e["evidence"]["exposure_analysis"]["source_clipped_fraction"]==1.
print("SCENE_AWARE_PHOTOMETRY_AND_ANALYSIS_ONLY_PROBES_PASS")


# Night architecture: the source remains low-key, mixed light and padding
# remain protected, and an uncertain or portrait scene still holds.
night_ramp=np.tile(.018+.192*np.linspace(0,1,760,dtype=np.float32)**1.5,(520,1))
night=np.rint(np.stack([night_ramp*1.08,night_ramp,night_ramp*.90],axis=2)*65535).astype(np.uint16)
night[100:102,100:102]=65535
night[:40]=32768
night_original=night.copy()
g={"scene":{"intent":"FRONT_CANDIDATE","confidence":.956},"vertical_track_count":7,"horizontal_line_count":91}
fixed,proof=apply_photo(night,"RASTER",valid_mask=mask,geometry_evidence=g)
assert proof["status"]=="APPLIED",proof
assert proof["policy"]=="BOUNDED_SCENE_PHOTOMETRY_V3",proof
assert proof["evidence"]["lighting_profile"]=="LOW_KEY_ARCHITECTURE_CANDIDATE",proof
assert proof["evidence"]["scene_basis"]=="MEASURED_ARCHITECTURE_HYPOTHESIS",proof
assert 0<proof["exposure_ev"]<=.5 and proof["gain_rgb"]==[1,1,1],proof
assert proof["clipped_pixel_fraction"]<=.001 and proof["evidence"]["exposure_analysis"]["fusion"] is False
assert np.array_equal(fixed[:40],night[:40]) and np.array_equal(night,night_original)
assert np.array_equal(fixed[100:102,100:102],night[100:102,100:102])
assert np.median(fixed[mask>0])>np.median(night[mask>0])
assert np.median(fixed[mask>0])/65535<.20
for sc,geo in (({"type":"PORTRAIT"},g),({"type":"UNKNOWN","reason":"SEMANTIC_UNCERTAIN"},g),(None,{})):
    out,p=apply_photo(night,"RASTER",scene=sc,geometry_evidence=geo,valid_mask=mask)
    assert p["status"]=="HOLD" and np.array_equal(out,night),p
print("LOW_KEY_ARCHITECTURE_BOUNDED_READABILITY_PASS")

# Very dark linear RAW, with measured structure and no semantic label.
raw=np.tile(np.rint(np.linspace(.0003,.012,760)**1.0*65535).astype(np.uint16),(520,1))
raw=np.repeat(raw[:,:,None],3,axis=2)
geo={"scene":{"intent":"UNKNOWN","confidence":.69},"vertical_track_count":10,"horizontal_line_count":46}
# Narrower distribution of recorded shadows, with a bright architectural region.
raw[:450]=np.uint16(65);raw[450:]=np.uint16(800)
fixed,proof=apply_photo(raw,"CAMERA_RAW",geometry_evidence=geo)
assert proof["status"]=="APPLIED",proof
assert 0.5<proof["exposure_ev"]<=1.5 and proof["gain_rgb"]==[1,1,1],proof
assert proof["clipped_pixel_fraction"]<=.001 and np.median(fixed)>np.median(raw)
unchanged,proof=apply_photo(raw,"CAMERA_RAW",scene={"type":"PORTRAIT"},geometry_evidence=geo)
assert proof["status"]=="HOLD" and np.array_equal(unchanged,raw)
