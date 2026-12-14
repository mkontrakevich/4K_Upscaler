#!/usr/bin/env python3
"""Synthetic first-stage AUTO PERSPECTIVE LOCK analysis, no invented correction."""
from pathlib import Path
import json
import sys
import tempfile
import hashlib

import cv2
import numpy as np
import tifffile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from editorial_auto_perspective_analysis import analyze
from editorial_raster_technical_master import prepare

w,h=1024,720
blank=np.full((h,w,3),135,np.uint8)
no_lines=analyze(blank)
assert no_lines["status"]=="OBSERVATION_ONLY"
assert no_lines["verticals"]["status"]=="HOLD"
assert no_lines["verticals"]["candidate_roll_correction_deg"] is None
assert no_lines["scene"]["intent"]=="UNKNOWN"
assert no_lines["automatic_correction_applied"] is False

facade=np.full((h,w,3),35,np.uint8)
# Bright architectural grid, broad spatial support: columns and horizontal courses.
for x in (95,185,275,365,455,545,635,725,815,905):
    cv2.line(facade,(x,68),(x,650),(215,215,215),3,cv2.LINE_AA)
for y in (100,195,290,385,480,575):
    cv2.line(facade,(72,y),(952,y),(180,180,180),3,cv2.LINE_AA)
upright=analyze(facade)
assert upright["vertical_inlier_count"]>=6,upright
assert upright["verticals"]["status"] in ("NO_CHANGE_NEEDED","CANDIDATE_FOR_VALIDATION")
assert upright["verticals"]["median_tilt_deg"] is not None
assert abs(upright["verticals"]["median_tilt_deg"])<.6,upright["verticals"]
assert upright["verticals"]["candidate_roll_correction_deg"] is None

rotation=cv2.getRotationMatrix2D(((w-1)/2,(h-1)/2),2.4,1)
tilted=cv2.warpAffine(facade,rotation,(w,h),flags=cv2.INTER_LINEAR,borderValue=(35,35,35))
scan=analyze(tilted)
assert scan["vertical_inlier_count"]>=6,scan
assert scan["verticals"]["status"]=="CANDIDATE_FOR_VALIDATION",scan["verticals"]
assert 1.6<abs(scan["verticals"]["median_tilt_deg"])<3.2,scan["verticals"]
assert scan["verticals"]["candidate_roll_correction_deg"] is not None
assert scan["scene"]["intent"] in ("FRONT_CANDIDATE","UNKNOWN"),scan["scene"]
assert scan["automatic_correction_applied"] is False
assert scan["pixels_corrected"] is False
assert len(scan["diagnostic_lines"])<=60
assert len(scan["axis_diagnostic_lines"]["vertical"])>=6
assert len(scan["axis_diagnostic_lines"]["horizontal"])>=6
assert scan["horizontals"]["line_count"]>=6
assert scan["lens_status"]=="UNCALIBRATED"
assert scan["crop_status"]=="NOT_PERFORMED"
assert scan["HDR_applied"] is False

# A real Tech Master still has no automatic geometry modification, only
# explicit evidence; QA cannot mistake detected lines for completed correction.
with tempfile.TemporaryDirectory() as directory:
    folder=Path(directory)
    source=folder/"facade.png"
    cv2.imwrite(str(source),cv2.cvtColor(tilted,cv2.COLOR_RGB2BGR))
    before=source.read_bytes()
    sha=hashlib.sha256(before).hexdigest()
    out=folder/"result"
    qa=prepare(source,out,"123e4567-e89b-42d3-a456-426614174065",sha)
    assert source.read_bytes()==before
    assert qa["auto_geometry_analysis_status"]=="OBSERVATION_ONLY"
    assert qa["auto_geometry_analysis"]["verticals"]["candidate_roll_correction_deg"] is not None
    assert qa["qa_checks"]["AUTO_GEOMETRY_ANALYZED"]=="PASS"
    assert qa["auto_geometry_correction"]["status"]=="APPLIED"
    assert qa["qa_checks"]["AUTO_GEOMETRY_CORRECTED"]=="PASS"
    assert qa["geometry"]=="AUTO_CAMERA_ROLL_CORRECTION"
    assert qa["technical_status"]=="TECHNICAL_QA_PASS"
    assert qa["human_visual_QA"]=="PENDING"
    assert qa["HDR_applied"] is False
    assert qa["generative_processing"] is False
    tiff=tifffile.imread(out/"master16.tif")
    assert tiff.shape==(h,w,3) and tiff.dtype==np.uint16
    assert not np.array_equal(tiff,np.uint16(tilted)*257)
    assert qa["auto_geometry_analysis"]["automatic_correction_applied"] is False
    assert qa["auto_geometry_correction"]["camera_roll_correction_deg"] is not None
    parsed=json.loads((out/"qa.json").read_text())
    assert parsed["auto_geometry_analysis"]==qa["auto_geometry_analysis"]

print("AUTO_SCENE_GEOMETRY_OBSERVATION_SYNTHETIC_PASS")


# Diverse deterministic scenes: a dark stage-like interior, sparse structural
# edges, non-architectural/no reliable line content, and mixed directions.
from editorial_auto_perspective_analysis import _vertical_tracks,_rescue_verticals
from editorial_auto_vertical_perspective import _robust_vertical_vp
dark=np.full((720,1024,3),9,np.uint8)
for x in (100,245,390,535,680,850,940):
    cv2.line(dark,(x,100),(x+18,650),(37,37,37),3,cv2.LINE_AA)
cv2.rectangle(dark,(460,470),(600,610),(245,245,245),-1)
original=dark.copy()
obs=analyze(dark)
assert np.array_equal(dark,original)
assert obs["evidence_ensemble"]["policy"]=="MULTI_EXPOSURE_DISTINCT_TRACKS_V1"
assert obs["vertical_track_count"]>=6,obs["evidence_ensemble"]
assert abs(obs["verticals"]["median_tilt_deg"]-1.875)<.7,obs["verticals"]
# Repeated exposure passes on one edge must not become distributed evidence.
edge={"p":[.3,.1,.32,.9],"vertical_tilt_deg":1.4,"angle_deg":88.6,"length":600,"mid_x":.31,"mid_y":.5}
assert len(_vertical_tracks([edge.copy() for _ in range(30)]))==1
for image in (blank,np.full((720,1024,3),12,np.uint8)):
    no=analyze(image)
    assert no["verticals"]["status"]=="HOLD"
    assert no["evidence_ensemble"]["accepted"] is False
    assert no["vertical_track_count"]==0

# A converging camera family with unrelated tilted lines. The robust solver
# must select distributed consensus, not an arbitrary median intersection.
vp=(.5,-3.)
tracks=[]
for x in np.linspace(.08,.92,12):
    xx=lambda y: vp[0]+(x-vp[0])*(y-vp[1])/(.94-vp[1])
    tracks.append({"xyxy_norm":[float(xx(.08)),.08,float(x),.94],"orientation_deg":90.})
tracks.extend([{"xyxy_norm":[.15,.12,.17,.81],"orientation_deg":89.},
               {"xyxy_norm":[.8,.14,.76,.9],"orientation_deg":92.}])
v,e=_robust_vertical_vp({"vertical_candidate_lines":tracks,"analysis_dimensions":[1024,720]})
assert v is not None and np.linalg.norm(np.asarray(v)-vp)<.06,(v,e)
assert e["angular_support_ratio"]>=.75
v,e=_robust_vertical_vp({"vertical_candidate_lines":[tracks[0]]*20,"analysis_dimensions":[1024,720]})
assert v is None
print("DIVERSE_SCENE_TRACK_CONSENSUS_PASS")


# Semantic classification can guide selection of a plane, but cannot supply
# the transform. Source-bound, measured support remains mandatory.
from editorial_scene_intelligence import scene_advice,constrain_front_evidence
from editorial_auto_vertical_perspective import apply as apply_vertical
record={"policy":"GEOMETRY_INTELLIGENCE_V2","status":"READY","source_sha256":"a"*64,
        "scene":{"type":"PSEUDO_FRONTAL","confidence":.95,"intent":"RECTIFY_MAIN_PLANE","roi":[.04,.04,.96,.96]}}
advice=scene_advice(record,"a"*64)
assert advice["mode"]=="MAIN_PLANE"
assert scene_advice(record,"b"*64) is None
scoped=constrain_front_evidence(upright,advice,w,h)
assert scoped["semantic_plane_evidence"]["sufficient"],scoped["semantic_plane_evidence"]
assert scoped["scene"]["intent"]=="FRONT_CANDIDATE"
empty=constrain_front_evidence(no_lines,advice,w,h)
assert empty["scene"]["intent"]=="UNKNOWN" and not empty["semantic_plane_evidence"]["sufficient"]
# The same semantic hypothesis cannot make a blank image rectifiable.
blank16=blank.astype(np.uint16)*257
same,proof=apply_vertical(blank16,no_lines,semantic_advice=advice)
assert proof["status"]!="APPLIED" and np.array_equal(same,blank16)
for kind in ("ANGLE","STAGE","AXIAL_INTERIOR","PERSPECTIVE_INTERIOR","PANORAMA","PORTRAIT","REPORTAGE","LANDSCAPE"):
    d=scene_advice({**record,"scene":{"type":kind,"confidence":.9,"intent":"PRESERVE_DEPTH"}},"a"*64)
    assert d["mode"]=="PRESERVE_DEPTH" and constrain_front_evidence(upright,d,w,h)["scene"]["intent"]!="FRONT_CANDIDATE"
uncertain=scene_advice({**record,"scene":{**record["scene"],"confidence":.3}},"a"*64)
assert uncertain["mode"]=="PRESERVE_DEPTH"
# Projective correction is explicitly held for protected portrait composition.
portrait={"mode":"PRESERVE_DEPTH","type":"PORTRAIT"}
same,proof=apply_vertical(facade.astype(np.uint16)*257,upright,semantic_advice=portrait)
assert proof["status"]=="HOLD" and proof["reason"]=="SEMANTIC_PROTECT_COMPOSITION"
# End-to-end processor contract, simulated Vision result; no network calls.
with tempfile.TemporaryDirectory() as directory:
    folder=Path(directory);source=folder/"facade.png"
    cv2.imwrite(str(source),cv2.cvtColor(facade,cv2.COLOR_RGB2BGR))
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    semantic=folder/"scene.json";semantic.write_text(json.dumps({**record,"source_sha256":digest}))
    q=prepare(source,folder/"out","11111111-1111-4111-8111-111111111111",digest,scene_intelligence=semantic)
    assert q["auto_geometry_analysis"]["semantic_input_sha256"]==digest
    assert q["auto_geometry_analysis"]["semantic_advice"]["mode"]=="MAIN_PLANE"
    assert q["HDR_applied"] is False
    assert hashlib.sha256(source.read_bytes()).hexdigest()==digest
print("SEMANTIC_MAIN_PLANE_AND_PROTECTED_COMPOSITION_PASS")


# Adaptive retry contract: profiles are analysis-only and bounded.
from editorial_adaptive_geometry import run as adaptive_run, _matched_verticals
from unittest.mock import patch
sample=tilted.astype(np.uint16)*257
snapshot=sample.copy()
for profile in ("SHADOW_DETAIL","LONG_STRUCTURAL_LINES"):
    observed=analyze(sample,profile=profile)
    assert observed["analysis_proxy"]["profile"]==profile
    assert observed["analysis_proxy"]["source_pixels_modified"] is False
    assert np.array_equal(sample,snapshot)

# Known projective shear: independent primary tracks must improve, not just
# the newly detected subset. Mock solver only to exercise orchestration.
tracks=[]
for x in np.linspace(.10,.85,9):
    tracks.append({"xyxy_norm":[float(x),.1,float(x+.04),.9]})
primary={"status":"OBSERVATION_ONLY","scene":{"intent":"UNKNOWN","confidence":.69},
         "vertical_candidate_lines":tracks,"vertical_track_count":9,
         "verticals":{"status":"HOLD","median_tilt_deg":3.0}}
matrix=np.array([[1.,-.05*w/h,0.],[0.,1.,0.],[0.,0.,1.]])
assert _matched_verticals(primary,matrix,w,h)["passed"]
assert not _matched_verticals(primary,np.eye(3),w,h)["passed"]
hold={"status":"HOLD","reason":"VERTICAL_VP_UNSTABLE"}
accepted={"status":"APPLIED","homography":matrix.tolist(),"vertical_residual_after_deg":.1}
stages=[]
def solve_for_retry(im,obs,semantic_advice=None):
    if obs is primary:return im,hold
    assert semantic_advice["mode"]=="PRESERVE_DEPTH"
    return im.copy(),accepted
with patch("editorial_auto_vertical_perspective.apply",side_effect=solve_for_retry),patch("editorial_auto_roll_correction.apply",return_value=(sample,hold)),patch("editorial_auto_perspective_analysis.analyze",return_value=primary.copy()):
    out,p,r,log=adaptive_run(sample,primary,report=lambda stage,percent:stages.append((stage,percent)))
assert log["attempt_count"]==2 and log["selected_attempt"]==2 and log["status"]=="APPLIED",log
assert stages==[("geometry_retry_1",60)]
assert log["attempts"][1]["independent_primary_track_QA"]["passed"]
with patch("editorial_auto_vertical_perspective.apply",return_value=(sample,hold)),patch("editorial_auto_roll_correction.apply",return_value=(sample,hold)),patch("editorial_auto_perspective_analysis.analyze",return_value=primary.copy()):
    out,p,r,log=adaptive_run(sample,primary)
assert log["attempt_count"]==3 and log["status"]=="UNCONFIRMED" and log["selected_attempt"]==1
assert np.array_equal(out,snapshot) and np.array_equal(sample,snapshot)
with patch("editorial_auto_vertical_perspective.apply",return_value=(sample,hold)):
    out,p,r,log=adaptive_run(sample,primary,{"mode":"PRESERVE_DEPTH","type":"PORTRAIT"})
assert log["attempt_count"]==1 and log["status"]=="PROTECTED"
print("ADAPTIVE_GEOMETRY_PROFILES_RETRY_AND_PRIMARY_QA_PASS")


# Regression GEO-001 population discrepancy: the broader candidate pool may
# include other directional families. Verify the explicitly reported tracks.
from editorial_geometry_experience import make_archive
import math
contaminated=tracks+[{"xyxy_norm":[float(x),.1,float(x-.18),.9]} for x in np.linspace(.22,.96,20)]
measured={**primary,"primary_vertical_tracks":tracks,"vertical_candidate_lines":contaminated}
matched=_matched_verticals(measured,matrix,w,h)
assert matched["passed"] and matched["tracks"]==len(tracks),matched
assert matched["population"]=="PRIMARY_DISTINCT_TRACKS"
assert len(matched["track_endpoints_norm"])==len(tracks)
assert not _matched_verticals({**measured,"primary_vertical_tracks":[]},matrix,w,h)["passed"]
# Save real raster even when subsequent QA rejects it; rejected evidence is
# a diagnostic, not a master. All previews use the reference display curve.
with tempfile.TemporaryDirectory() as directory:
    folder=Path(directory)
    save,manifest=make_archive(folder,sample,"RASTER","a"*64,{"profile_id":"test"})
    assert manifest["reference"]["sha256"]==hashlib.sha256((folder/"geometry-attempt-0.jpg").read_bytes()).hexdigest()
    bad={**accepted,"homography":np.eye(3).tolist()}
    with patch("editorial_auto_vertical_perspective.apply",side_effect=lambda im,obs,semantic_advice=None:(im,hold) if obs is measured else (im.copy(),bad)),patch("editorial_auto_roll_correction.apply",return_value=(sample,hold)),patch("editorial_auto_perspective_analysis.analyze",return_value=measured.copy()):
        out,p,r,log=adaptive_run(sample,measured,archive=save,preferred_profile="LONG_STRUCTURAL_LINES")
    assert log["status"]=="UNCONFIRMED"
    assert log["attempts"][1]["profile"]=="LONG_STRUCTURAL_LINES"
    assert log["attempts"][2]["profile"]=="SHADOW_DETAIL"
    for n,a in enumerate(log["attempts"],1):
        if n==1:
            assert not a["rendered_candidate"]
            continue
        assert a["rendered_candidate"] and a["archive_status"]=="SAVED"
        assert a["selection"]=="PRIMARY_TRACK_QA_UNCONFIRMED"
        assert a["artifact"]["sha256"]==hashlib.sha256((folder/f"geometry-attempt-{n}.jpg").read_bytes()).hexdigest()
        assert a["artifact"]["validity_mask_evidence"]["valid_fraction"]==1.
        assert not a["selected_for_output"]
    assert np.array_equal(out,snapshot) and np.array_equal(sample,snapshot)
print("GEOMETRY_EXPERIENCE_REJECTED_ARCHIVE_AND_CONSISTENT_TRACKS_PASS")
