"""TECH MASTER photometry: measure first, preserve unless independently justified.

A histogram measures recorded brightness, not scene intent or correct exposure.
Low chroma is not proof of a neutral surface. Do not invent a reference target.
Rendered files retain their tone and color; RAW retains camera WB and its
existing development. Explicit photometric rework is a separate QA operation.
"""
from __future__ import annotations

import math
import numpy as np

ENGINE = "AUTO_NEUTRAL_PHOTOMETRY_V1"
POLICY = "EVIDENCE_ONLY_V2"


def apply(rgb16, source_kind: str):
    if not isinstance(rgb16, np.ndarray) or rgb16.dtype != np.uint16 or rgb16.ndim != 3 or rgb16.shape[2] != 3:
        raise ValueError("invalid_source_uint16_rgb")
    if source_kind not in ("RASTER", "CAMERA_RAW"):
        raise ValueError("unknown_source_photometric_encoding")
    h,w=rgb16.shape[:2]
    step=max(1,math.ceil(math.sqrt(h*w/320000)))
    sample=rgb16[::step,::step,:].astype(np.float32)/65535.0
    # RAW is linear sRGB; rendered sources are evaluated in their stored
    # encoding. Do not apply a second display gamma to rendered RGB.
    linear=sample if source_kind=="CAMERA_RAW" else np.where(
        sample<=.04045,sample/12.92,((sample+.055)/1.055)**2.4)
    lum=linear@np.array([.2126,.7152,.0722],dtype=np.float32)
    display=np.where(lum<=.0031308,12.92*lum,1.055*np.maximum(lum,0)**(1/2.4)-.055)
    percentiles={f"p{q:02d}":round(float(v),5) for q,v in
                 zip((5,50,95,99),np.percentile(display,(5,50,95,99)))}
    saturated=float(np.mean(np.any(sample>=1.0,axis=2)))
    dark=float(np.mean(np.all(sample<=1/65535,axis=2)))
    mx=sample.max(axis=2); mn=sample.min(axis=2); light=sample.mean(axis=2)
    low_chroma=float(np.mean((light>.08)&(light<.78)&
                            ((mx-mn)/np.maximum(mx,.04)<.105)))
    # These are observations only. Clipping is irreversible in a rendered
    # file, and reducing the value of a clipped pixel cannot recover detail.
    # No validated exposure reference or neutral target is supplied by the
    # current intake contract. Preserve, rather than guess scene intent.
    return rgb16,{
        "schema":1,"engine":ENGINE,"policy_version":2,"policy":POLICY,
        "status":"HOLD","reason":"NO_VERIFIED_PHOTOMETRIC_REFERENCE",
        "exposure_status":"HOLD",
        "exposure_reason":"HISTOGRAM_DOES_NOT_ESTABLISH_EXPOSURE_ERROR",
        "color_status":"HOLD",
        "color_reason":"LOW_CHROMA_DOES_NOT_ESTABLISH_NEUTRAL_REFERENCE",
        "exposure_ev":0.0,"gain_rgb":[1.0,1.0,1.0],
        "neutral_fraction":None,"clipped_pixel_fraction":0.0,
        "changed_mean_absolute_fraction":0.0,"operations":[],
        "evidence":{"source_kind":source_kind,
                    "display_luminance_percentiles":percentiles,
                    "source_saturated_fraction":round(saturated,7),
                    "source_black_fraction":round(dark,7),
                    "low_chroma_candidate_fraction":round(low_chroma,7),
                    "exposure_reference_verified":False,
                    "neutral_reference_verified":False,
                    "rendered_encoding_assumption":"sRGB" if source_kind=="RASTER" else "linear_sRGB",
                    "assessment":"OBSERVATION_ONLY"},
        "decision":"PRESERVE_SOURCE_TONE_AND_COLOR",
        "camera_wb_retained":source_kind=="CAMERA_RAW",
        "HDR_applied":False,"local_tone_mapping":False,
        "generative_processing":False,"human_visual_QA":"PENDING"
    }
