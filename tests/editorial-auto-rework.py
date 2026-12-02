#!/usr/bin/env python3
"""Explicit parent-master photometry: no guesses or spatial changes."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path
import cv2
import numpy as np
import tifffile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from editorial_deterministic_correction import correct,CorrectionHold
from editorial_raster_technical_master import prepare

JOB="123e4567-e89b-42d3-a456-426614174069"
PARENT="123e4567-e89b-42d3-a456-426614174068"
PLAN={"schema":1,"type":"DETERMINISTIC_TECH_REWORK",
      "parent_job_id":PARENT,"parent_master_sha256":"a"*64,"remarks_sha256":"b"*64,
      "categories":["exposure"],"HDR_allowed":False,"geometry_transform":"IDENTITY",
      "photometric_policy":"EXPLICIT_PARENT_MASTER_V2","photometric_parameters":{"exposure":.30},
      "parent_context":{"source_kind":"RASTER"}}
def held(rgb,p,reason):
    try:
        correct(rgb,p)
    except CorrectionHold as e:
        assert reason in str(e),(reason,e)
    else:
        raise AssertionError("MUST_HOLD:"+reason)

w,h=520,400
rng=np.random.default_rng(17)
dark=np.clip(rng.normal(.30,.009,(h,w,3)),.07,.42)
rgb16=np.uint16(np.rint(dark*65535))
out,evidence=correct(rgb16,PLAN)
assert out.shape==rgb16.shape and out.dtype==rgb16.dtype
assert np.mean(out)>np.mean(rgb16)
assert evidence["operations"][0]["ev"]==.30
assert evidence["geometry_transform"]=="IDENTITY"
assert evidence["geometry_reference"]=="VERIFIED_PARENT_MASTER"
assert evidence["clipped_pixel_fraction"]==0
held(rgb16,{**PLAN,"photometric_parameters":{}}, "photometric_parameters_must_match_categories")
held(rgb16,{**PLAN,"photometric_parameters":{"exposure":0}}, "exposure_ev_outside_bounds_or_zero")
held(rgb16,{**PLAN,"photometric_parameters":{"exposure":1}}, "exposure_ev_outside_bounds_or_zero")
held(rgb16,{**PLAN,"categories":["geometry"]},"unverified_geometry")
held(rgb16,{**PLAN,"HDR_allowed":True},"unauthorized_Hdr")
held(rgb16,{**PLAN,"geometry_transform":"HOMOGRAPHY"},"unauthorized_Hdr")
bright=np.full((h,w,3),65000,np.uint16)
held(bright,PLAN,"new_clipping_exceeds_safe_limit")
cast=np.zeros((h,w,3),np.uint16)
cast[:,:,0]=np.uint16(.46*65535)
cast[:,:,1]=np.uint16(.425*65535)
cast[:,:,2]=np.uint16(.40*65535)
balance={**PLAN,"categories":["color"],"photometric_parameters":{"color":[.92,1,1.08]}}
fixed,colorProof=correct(cast,balance)
assert fixed.shape==cast.shape and colorProof["operations"][0]["op"]=="LINEAR_RGB_GAIN"
assert np.ptp(fixed.astype(np.float64).mean(axis=(0,1)))<np.ptp(cast.astype(np.float64).mean(axis=(0,1)))
with tempfile.TemporaryDirectory() as temp:
    root=Path(temp)
    src=root/"source.png"
    pixels=np.uint8(np.rint(dark*255))
    assert cv2.imwrite(str(src),pixels[:,:,::-1])
    source_hash=hashlib.sha256(src.read_bytes()).hexdigest()
    # Deliberately use a spatially altered parent TIFF, distinct from source.
    parent=root/"parent.tif"
    transformed=np.roll(rgb16,13,axis=1)
    tifffile.imwrite(parent,transformed,photometric="rgb",bigtiff=True)
    phash=hashlib.sha256(parent.read_bytes()).hexdigest()
    plan={**PLAN,"parent_master_sha256":phash,"original_source_sha256":source_hash,
          "parent_master_bytes":parent.stat().st_size,"parent_context":{
            "source_kind":"RASTER","source_signal_bits":8,"width":w,"height":h,
            "geometry":"AUTO_VERTICAL_PERSPECTIVE_CORRECTION"}}
    pf=root/"plan.json";pf.write_text(json.dumps(plan),encoding="utf-8")
    qa=prepare(parent,root/"corrected",JOB,source_hash,pf)
    assert hashlib.sha256(src.read_bytes()).hexdigest()==source_hash
    assert hashlib.sha256(parent.read_bytes()).hexdigest()==phash
    assert qa["source_sha256"]==source_hash and qa["parent_input_sha256"]==phash
    assert qa["geometry"]=="AUTO_VERTICAL_PERSPECTIVE_CORRECTION"
    assert qa["qa_checks"]["GEOMETRY_UNCHANGED"]=="NOT_APPLICABLE"
    assert qa["qa_checks"]["PARENT_GEOMETRY_PRESERVED"]=="PASS"
    assert qa["correction"]["geometry_transform"]=="IDENTITY"
    expected,_=correct(transformed,plan)
    actual=tifffile.imread(root/"corrected"/"master16.tif")
    assert np.array_equal(actual,expected)
    assert qa["master_sha256"]!=phash and qa["HDR_applied"] is False
    # A different input cannot masquerade as the verified parent.
    try:
        prepare(src,root/"wrong",JOB,source_hash,pf)
    except CorrectionHold as e:
        assert "parent_master_integrity_mismatch" in str(e)
    else: raise AssertionError("Wrong parent input accepted")
print("EXPLICIT_PARENT_MASTER_PHOTOMETRY_PASS")
