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


def apply(rgb16, source_kind: str, scene=None, valid_mask=None):
    if not isinstance(rgb16, np.ndarray) or rgb16.dtype != np.uint16 or rgb16.ndim != 3 or rgb16.shape[2] != 3:
        raise ValueError("invalid_source_uint16_rgb")
    if source_kind not in ("RASTER", "CAMERA_RAW"):
        raise ValueError("unknown_source_photometric_encoding")
    h,w=rgb16.shape[:2]
    step=max(1,math.ceil(math.sqrt(h*w/320000)))
    sample_grid=rgb16[::step,::step,:].astype(np.float32)/65535.0
    valid=np.ones(sample_grid.shape[:2],bool) if valid_mask is None else valid_mask[::step,::step].astype(bool)
    if np.count_nonzero(valid)<128:raise ValueError("insufficient_photometric_samples")
    sample=sample_grid[valid]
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
    # Virtual exposure probes are statistics only; never merged or exported.
    # Their range is limited to already recorded values, especially for JPEG.
    probes=[]
    for ev in (-2,0,2):
        probe=np.clip(linear*(2.0**ev),0,1)
        pl=probe@np.array([.2126,.7152,.0722],dtype=np.float32)
        probes.append({"ev":ev,"dark_fraction":round(float(np.mean(pl<.01)),7),
                       "bright_fraction":round(float(np.mean(pl>.90)),7),
                       "clipped_fraction":round(float(np.mean(np.any(probe>=1,axis=1))),7)})
    exposure_analysis={"status":"MEASURED","method":"VIRTUAL_EXPOSURE_PROBES_STATISTICS_ONLY",
                       "probes":probes,"fusion":False,"recovers_missing_detail":False,
                       "source_clipped_fraction":round(saturated,7)}
    # These are observations only. Clipping is irreversible in a rendered
    # file, and reducing the value of a clipped pixel cannot recover detail.
    # No validated exposure reference or neutral target is supplied by the
    # current intake contract. Preserve, rather than guess scene intent.
    result={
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
                    "exposure_analysis":exposure_analysis,
                    "valid_sample_fraction":round(float(valid.mean()),7),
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

    # A scene prior plus conservative, measurable headroom is a heuristic,
    # not a calibrated exposure target. Preserve low-key, mixed light, skin,
    # high-key and ambiguous scenes. Only use scene advice tied to the source.
    kind=(scene or {}).get("type")
    trusted=kind in ("FRONTAL","PSEUDO_FRONTAL","ANGLE") and (scene or {}).get("reason")!="SEMANTIC_UNCERTAIN"
    if not trusted:return rgb16,result
    # Extremely dark but not low-key scenes: require broad midtone underfill
    # and headroom. No automatic darkening of white architecture or snow.
    p50,p95,p99=(percentiles[k] for k in ("p50","p95","p99"))
    ev=0.
    if .10<p50<.36 and p95<.72 and p99<.85 and saturated<.001 and p95-p50>.12:
        ev=min(.50,max(0.,math.log2(.18/max(float(np.median(lum)),.001))))
        ev=round(ev,3) if ev>=.15 else 0.
    # Near-neutral pixels from distributed areas can suggest a small cast,
    # not prove a neutral target. Require stable direction across >=6 tiles.
    grid_linear=sample_grid if source_kind=="CAMERA_RAW" else np.where(
        sample_grid<=.04045,sample_grid/12.92,((sample_grid+.055)/1.055)**2.4)
    gains=np.ones(3,dtype=np.float32); votes=[]
    for rows in np.array_split(np.arange(valid.shape[0]),3):
        for cols in np.array_split(np.arange(valid.shape[1]),3):
            if not len(rows) or not len(cols):continue
            s=sample_grid[np.ix_(rows,cols)]; l=grid_linear[np.ix_(rows,cols)]
            mean=s.mean(axis=2); chroma=(s.max(axis=2)-s.min(axis=2))/np.maximum(s.max(axis=2),.04)
            select=valid[np.ix_(rows,cols)]&(mean>.24)&(mean<.78)&(chroma<.065)
            if np.count_nonzero(select)<max(32,.12*select.size):continue
            colors=l[select]; ratios=colors/np.maximum(colors.mean(axis=1,keepdims=True),.001)
            votes.append(np.median(ratios,axis=0))
    if len(votes)>=6:
        votes=np.asarray(votes)
        median=np.median(votes,axis=0)
        if float(np.max(np.abs(votes-median)))<.025 and .022<float(np.max(np.abs(median-1)))<.12:
            gains=np.clip(1/median,.97,1.03).astype(np.float32)
            gains=np.round(gains,5)
    if not ev and np.all(gains==1):return rgb16,result
    # Evaluate clipping on all real pixels, not merely the analysis sample.
    # Use a tiled global linear gain; preserve neutral canvas and existing
    # clipped pixels as recorded. No local tone mapping or exposure fusion.
    out=rgb16.copy(); changed=0.; new_clipped=0; count=0
    for start in range(0,h,128):
        end=min(h,start+128); original=rgb16[start:end]
        active=np.ones(original.shape[:2],bool) if valid_mask is None else valid_mask[start:end].astype(bool)
        x=original.astype(np.float32)/65535
        lin=x if source_kind=="CAMERA_RAW" else np.where(x<=.04045,x/12.92,((x+.055)/1.055)**2.4)
        y=lin*(2.0**ev)*gains
        new_clipped+=int(np.count_nonzero(active & np.any(y>1,axis=2) & ~np.any(x>=1,axis=2)))
        y=np.clip(y,0,1)
        if source_kind=="RASTER":y=np.where(y<=.0031308,12.92*y,1.055*y**(1/2.4)-.055)
        dst=np.rint(np.clip(y,0,1)*65535).astype(np.uint16)
        # A clipped source sample cannot be recovered; leave its recorded RGB.
        active=active & ~np.any(original==65535,axis=2)
        out[start:end][active]=dst[active]
        changed+=float(np.abs(dst[active].astype(np.float32)-original[active].astype(np.float32)).sum())
        count+=int(np.count_nonzero(active))
    changed=changed/max(1,count*3*65535)
    clip=new_clipped/max(1,count)
    if clip>.001 or changed<.0015:return rgb16,result
    ops=[]
    if ev:ops.append({"op":"GLOBAL_LINEAR_EXPOSURE","ev":ev})
    if np.any(gains!=1):ops.append({"op":"GLOBAL_BOUNDED_RGB_GAIN","gain_rgb":[round(float(x),5) for x in gains]})
    gain=[round(float(x),5) for x in gains]
    result.update(policy_version=3,policy="BOUNDED_SCENE_PHOTOMETRY_V3",status="APPLIED",
        reason="BOUNDED_SCENE_HEURISTIC_WITH_PIXEL_QA",exposure_status="APPLIED" if ev else "HOLD",
        exposure_reason="SCENE_PRIOR_AND_HEADROOM" if ev else result["exposure_reason"],
        color_status="APPLIED" if np.any(gains!=1) else "HOLD",
        color_reason="DISTRIBUTED_NEAR_NEUTRAL_HEURISTIC" if np.any(gains!=1) else result["color_reason"],
        exposure_ev=ev,gain_rgb=gain,changed_mean_absolute_fraction=changed,
        clipped_pixel_fraction=clip,operations=ops,decision="BOUNDED_CORRECTION_PENDING_VISUAL_QA")
    result["evidence"].update(assessment="BOUNDED_HEURISTIC_NOT_CALIBRATED",scene_type=kind,
        applied_exposure_ev=ev,applied_gain_rgb=gain,neutral_vote_tiles=len(votes),new_clipped_fraction=clip)
    return out,result
