"""Explicit, bounded photometric adjustment of the verified parent master.

User-selected values and a reason are required. Histogram or low-chroma
statistics alone never authorize an exposure or white-balance adjustment.
"""
from __future__ import annotations
import math
import numpy as np

SUPPORTED=frozenset(("exposure","color"))

class CorrectionHold(ValueError):
    def __init__(self,reason):
        super().__init__("CORRECTION_HOLD:"+str(reason))
        self.reason=str(reason)

def _number(x,lo,hi):
    return not isinstance(x,bool) and isinstance(x,(int,float)) and math.isfinite(x) and lo<=x<=hi

def validate(plan):
    if not isinstance(plan,dict) or plan.get("schema")!=1 or plan.get("type")!="DETERMINISTIC_TECH_REWORK":
        raise CorrectionHold("invalid_signed_correction_plan")
    cats=plan.get("categories")
    if not isinstance(cats,list) or not cats or len(cats)>2 or len(set(cats))!=len(cats):
        raise CorrectionHold("invalid_categories")
    if any(c not in SUPPORTED for c in cats):
        raise CorrectionHold("unverified_geometry_materials_or_detail_require_control_points_and_human_review")
    for k,n in (("parent_job_id",36),("parent_master_sha256",64),("remarks_sha256",64)):
        if not isinstance(plan.get(k),str) or len(plan[k])!=n:
            raise CorrectionHold("missing_parent_lineage")
    if plan.get("HDR_allowed") is not False or plan.get("geometry_transform")!="IDENTITY":
        raise CorrectionHold("unauthorized_Hdr_or_geometry_transform")
    params=plan.get("photometric_parameters")
    if plan.get("photometric_policy")!="EXPLICIT_PARENT_MASTER_V2" or not isinstance(params,dict):
        raise CorrectionHold("explicit_photometric_parameters_required")
    if set(params)!=set(cats):
        raise CorrectionHold("photometric_parameters_must_match_categories")
    if "exposure" in cats and (not _number(params["exposure"],-.65,.65) or abs(params["exposure"])<.05):
        raise CorrectionHold("exposure_ev_outside_bounds_or_zero")
    if "color" in cats:
        gains=params["color"]
        if not isinstance(gains,list) or len(gains)!=3 or not all(_number(x,.92,1.08) for x in gains) or max(abs(x-1) for x in gains)<.01:
            raise CorrectionHold("color_gains_outside_bounds_or_zero")
    return cats

def correct(rgb16,plan):
    cats=validate(plan)
    if not isinstance(rgb16,np.ndarray) or rgb16.dtype!=np.uint16 or rgb16.ndim!=3 or rgb16.shape[2]!=3:
        raise CorrectionHold("expected_real_uint16_rgb")
    h,w=rgb16.shape[:2]
    if min(h,w)<320:
        raise CorrectionHold("source_too_small")
    params=plan["photometric_parameters"]
    kind=plan.get("parent_context",{}).get("source_kind")
    if kind not in ("RASTER","CAMERA_RAW"):
        raise CorrectionHold("parent_color_encoding_not_verified")
    ev=float(params.get("exposure",0))
    gains=np.asarray(params.get("color",[1,1,1]),dtype=np.float32)
    result=np.empty_like(rgb16)
    changed=0.0;new_clip=0;old_clip=0;new_black=0
    before_lum=0.;after_lum=0.
    weights=np.array([.2126,.7152,.0722],np.float32)
    # Stream row blocks to bound memory. EV and gains act in linear light.
    for y in range(0,h,128):
        orig=rgb16[y:y+128]
        x=orig.astype(np.float32)/65535.0
        linear=x if kind=="CAMERA_RAW" else np.where(x<=.04045,x/12.92,((x+.055)/1.055)**2.4)
        before_lum+=float(np.sum(linear@weights,dtype=np.float64))
        adjusted=linear*np.float32(2**ev)*gains
        new_clip+=int(np.count_nonzero(np.any((adjusted>1)&(orig<65535),axis=2)))
        old_clip+=int(np.count_nonzero(np.any(orig==65535,axis=2)))
        adjusted=np.clip(adjusted,0,1)
        after_lum+=float(np.sum(adjusted@weights,dtype=np.float64))
        encoded=adjusted if kind=="CAMERA_RAW" else np.where(adjusted<=.0031308,12.92*adjusted,1.055*adjusted**(1/2.4)-.055)
        dst=np.uint16(np.rint(np.clip(encoded,0,1)*65535.0))
        result[y:y+128]=dst
        new_black+=int(np.count_nonzero(np.all(dst==0,axis=2)&np.any(orig>0,axis=2)))
        changed+=float(np.abs(dst.astype(np.int32)-orig.astype(np.int32)).sum(dtype=np.float64))
    fraction=new_clip/(h*w);black_fraction=new_black/(h*w)
    if fraction>.001 or black_fraction>.001:
        raise CorrectionHold("new_clipping_exceeds_safe_limit")
    changed/=rgb16.size*65535.0
    if changed<.003:
        raise CorrectionHold("change_below_objective_significance")
    ops=[]
    if "exposure" in cats:ops.append({"op":"GLOBAL_EXPOSURE","ev":ev,"basis":"EXPLICIT_USER_PARAMETER","bound_ev":.65})
    if "color" in cats:ops.append({"op":"LINEAR_RGB_GAIN","gain_rgb":params["color"],"basis":"EXPLICIT_USER_PARAMETER","bound_gain":[.92,1.08]})
    return result,{
      "schema":1,"correction_status":"APPLIED","correction_class":"DETERMINISTIC_GLOBAL_PHOTOMETRY",
      "photometric_policy":"EXPLICIT_PARENT_MASTER_V2","photometric_parameters":params,
      "parent_job_id":plan["parent_job_id"],"parent_master_sha256":plan["parent_master_sha256"],
      "remarks_sha256":plan["remarks_sha256"],"categories":cats,
      "operations":ops,"changed_mean_absolute_fraction":round(changed,7),
      "clipped_pixel_fraction":round(fraction,7),"new_black_fraction":round(black_fraction,7),
      "source_saturated_fraction":round(old_clip/(h*w),7),
      "linear_mean_luminance_before":round(before_lum/(h*w),7),
      "linear_mean_luminance_after":round(after_lum/(h*w),7),
      "geometry_transform":"IDENTITY","geometry_reference":"VERIFIED_PARENT_MASTER",
      "lens_profile_applied":False,"perspective_corrected":False,
      "HDR_applied":False,"generative_processing":False,
      "human_visual_QA":"PENDING","source_signal_detail_added":False
    }
