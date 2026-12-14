"""Adaptive geometry: retries change evidence, never the source or safety gates."""
from __future__ import annotations
import cv2
import numpy as np

POLICY="ADAPTIVE_GEOMETRY_V2"
PROFILES=("STANDARD","SHADOW_DETAIL","LONG_STRUCTURAL_LINES")


def _matched_verticals(analysis, matrix, width, height):
    """Check independent primary tracks against a proposed pixel homography."""
    lines=[]; signatures=[]
    # Prefer the same distinct population used for the reported vertical count.
    # Legacy test/analysis records can still use their explicitly supplied pool.
    population=analysis.get("primary_vertical_tracks",analysis.get("vertical_candidate_lines") or [])
    for item in population[:60]:
        p=np.asarray(item.get("xyxy_norm",[]),float)
        if p.shape!=(4,) or not np.all(np.isfinite(p)):
            continue
        x,y,u,v=p
        if abs(v-y)<.10:continue
        slope=(u-x)/(v-y);center=x+slope*(.5-y)
        if any(abs(center-a)<.012 and abs(slope-b)<.025 for a,b in signatures):
            continue
        signatures.append((center,slope));lines.append(p.reshape(2,2))
    if len(lines)<6:
        return {"passed":False,"reason":"PRIMARY_TRACKS_INSUFFICIENT","tracks":len(lines)}
    p=np.asarray(lines)*[width,height]
    midpoint=p.mean(axis=1)/[width,height]
    if np.ptp(midpoint[:,0])<.30 or len(set(np.minimum(4,(midpoint[:,0]*5).astype(int))))<3:
        return {"passed":False,"reason":"PRIMARY_TRACKS_NOT_DISTRIBUTED","tracks":len(lines)}
    m=np.asarray(matrix,float)
    if m.shape!=(3,3) or not np.all(np.isfinite(m)):
        return {"passed":False,"reason":"INVALID_CANDIDATE_MATRIX"}
    mapped=cv2.perspectiveTransform(p.reshape(-1,1,2),m).reshape(-1,2,2)
    if not np.all(np.isfinite(mapped)):
        return {"passed":False,"reason":"INVALID_PROJECTED_TRACKS"}
    def angles(points):
        d=points[:,1]-points[:,0]
        return np.degrees(np.arctan2(np.abs(d[:,0]),np.abs(d[:,1])))
    before,after=angles(p),angles(mapped)
    b,a=float(np.median(before)),float(np.median(after))
    b90,a90=float(np.quantile(before,.9)),float(np.quantile(after,.9))
    return {"passed":bool(b>=.55 and a<=.65 and a<=b*.70 and a90<=b90+.15),
            "population":"PRIMARY_DISTINCT_TRACKS" if "primary_vertical_tracks" in analysis else "LEGACY_CANDIDATE_POOL",
            "track_endpoints_norm":[x.tolist() for x in lines],
            "tracks":len(lines),"median_before_deg":b,"median_after_deg":a,
            "p90_before_deg":b90,"p90_after_deg":a90}


def run(rgb16, primary, semantic_advice=None, report=lambda *_:None, archive=None, preferred_profile=None):
    """At most three analyses. Solve every candidate on the same input pixels.

    First safe result is retained; secondary profiles are not independent
    physical measurements and may never loosen the existing solver QA.
    """
    from editorial_auto_perspective_analysis import analyze
    from editorial_auto_vertical_perspective import apply as perspective
    from editorial_auto_roll_correction import apply as roll, _evidence
    attempts=[]
    def retain(detail,image,p,r,n,analysis):
        transform=p if p.get("status")=="APPLIED" else r if r.get("status")=="APPLIED" else None
        detail["attempt_number"]=n
        detail["rendered_candidate"]=transform is not None
        if transform is None:
            detail["archive_status"]="NO_TRANSFORMED_OUTPUT"
            return
        detail["transform"]={k:transform.get(k) for k in ("engine","geometry_transform","homography","canvas_review","operations","vertical_residual_after_deg","crop_area_fraction","invalid_border_fraction")}
        detail["detector_evidence"]={k:analysis.get(k) for k in ("analysis_proxy","analysis_dimensions","primary_vertical_tracks","verticals","scene")}
        if archive is None:
            detail["archive_status"]="NOT_CONFIGURED"
            return
        try:
            detail["artifact"]=archive(n,image,transform)
            detail["archive_status"]="SAVED"
        except Exception as error:
            detail["archive_status"]="ARCHIVE_FAILED_"+type(error).__name__

    semantic=semantic_advice or {}
    protected=semantic.get("mode")=="PRESERVE_DEPTH" and semantic.get("type") in (
        "PORTRAIT","REPORTAGE","PANORAMA","LANDSCAPE","STAGE")
    def solve(analysis,advice):
        image,p=perspective(rgb16,analysis,semantic_advice=advice)
        r=_evidence("HOLD","SINGLE_SPATIAL_WARP_POLICY",analysis)
        if not protected and p.get("status")!="APPLIED" and (p.get("frontality_review") or {}).get("status")!="HOLD":
            image,r=roll(rgb16,analysis)
        return image,p,r
    def describe(profile,analysis,p,r):
        v=analysis.get("verticals") or {}
        s=analysis.get("scene") or {}
        return {"profile":profile,"scene":s.get("intent","UNKNOWN"),
                "confidence":s.get("confidence"),"vertical_tracks":analysis.get("vertical_track_count"),
                "measured_tilt_deg":v.get("median_tilt_deg"),
                "perspective_status":p.get("status"),"perspective_reason":p.get("reason"),
                "roll_status":r.get("status"),"roll_reason":r.get("reason"),
                "frontality_status":(p.get("frontality_review") or {}).get("status"),
                "residual_deg":p.get("vertical_residual_after_deg") if p.get("status")=="APPLIED" else r.get("vertical_residual_after_deg")}
    try:
        best,p,r=solve(primary,semantic_advice)
        attempts.append(describe("STANDARD",primary,p,r))
        retain(attempts[-1],best,p,r,1,primary)
    except Exception as error:
        best=rgb16
        p={"schema":1,"engine":"AUTO_VERTICAL_PERSPECTIVE_V1","status":"HOLD",
           "reason":"PERSPECTIVE_ENGINE_FAILED_"+type(error).__name__,
           "geometry_transform":"IDENTITY","operations":[],"HDR_applied":False,
           "generative_processing":False,"human_visual_QA":"PENDING"}
        r=_evidence("HOLD","PRIMARY_GEOMETRY_ENGINE_FAILED",primary)
        attempts.append(describe("STANDARD",primary,p,r))
        retain(attempts[-1],best,p,r,1,primary)
    selected=1
    applied=p.get("status")=="APPLIED" or r.get("status")=="APPLIED"
    front_hold=(p.get("frontality_review") or {}).get("status")=="HOLD"
    uncertain=(primary.get("scene") or {}).get("intent")=="UNKNOWN" or ((primary.get("scene") or {}).get("confidence") or 0)<.8
    needed=not protected and (front_hold or (not applied and (p.get("status")=="HOLD" or r.get("status")=="HOLD" or uncertain)))
    if needed:
        # Unclassified or deliberately angular views may receive vertical
        # correction only. A new detector must not promote them to FRONT.
        advice=semantic_advice
        if advice is None and (primary.get("scene") or {}).get("intent")!="FRONT_CANDIDATE":
            advice={"mode":"PRESERVE_DEPTH","type":"UNKNOWN","reason":"ADAPTIVE_UNCONFIRMED_SCENE"}
        h,w=rgb16.shape[:2]
        retry_profiles=list(PROFILES[1:])
        if preferred_profile in retry_profiles:
            retry_profiles.remove(preferred_profile);retry_profiles.insert(0,preferred_profile)
        for n,profile in enumerate(retry_profiles,2):
            report("geometry_retry_"+str(n-1),55+(n-1)*5)
            try:
                obs=analyze(rgb16,profile=profile)
                candidate,cp,cr=solve(obs,advice)
                detail=describe(profile,obs,cp,cr)
                attempts.append(detail)
                retain(detail,candidate,cp,cr,n,obs)
                transform=cp if cp.get("status")=="APPLIED" else cr if cr.get("status")=="APPLIED" else None
                if transform is None:
                    detail["selection"]="NO_SAFE_TRANSFORM"
                    continue
                check=_matched_verticals(primary,transform.get("homography"),w,h)
                detail["independent_primary_track_QA"]=check
                if not check["passed"]:
                    detail["selection"]="PRIMARY_TRACK_QA_UNCONFIRMED"
                    del candidate
                    continue
                # A partial frontal result must not be replaced by another
                # partial result or a vertical-only transform.
                if applied and front_hold and (cp.get("frontality_review") or {}).get("status")!="APPLIED":
                    detail["selection"]="PRESERVE_PREVIOUS_PARTIAL_RESULT"
                    del candidate
                    continue
                if applied and front_hold:
                    current=_matched_verticals(primary,p.get("homography"),w,h)
                    if current.get("median_after_deg") is not None and check["median_after_deg"]>current["median_after_deg"]+.15:
                        detail["selection"]="PREVIOUS_VERTICAL_QA_BETTER"
                        del candidate
                        continue
                best,p,r=candidate,cp,cr
                selected=n
                detail["selection"]="SAFE_CANDIDATE"
                break
            except Exception as error:
                if len(attempts)<n:attempts.append({"profile":profile,"attempt_number":n,"rendered_candidate":False,"archive_status":"NO_TRANSFORMED_OUTPUT"})
                attempts[-1]["selection"]="ANALYSIS_FAILED_"+type(error).__name__
    applied=p.get("status")=="APPLIED" or r.get("status")=="APPLIED"
    front_hold=(p.get("frontality_review") or {}).get("status")=="HOLD"
    level=p.get("status")=="NO_CHANGE_NEEDED" and (r.get("status")=="NO_CHANGE_NEEDED" or p.get("reason")=="VERTICALS_ALREADY_EFFECTIVELY_PARALLEL")
    status=("PROTECTED" if protected and not applied else "PARTIAL" if applied and front_hold else
            "APPLIED" if applied else "NO_CHANGE_NEEDED" if level and not front_hold else "UNCONFIRMED")
    for i,detail in enumerate(attempts,1):
        detail["selected_for_output"]=i==selected
    return best,p,r,{"policy":POLICY,"historical_preferred_profile":preferred_profile,"max_attempts":3,"attempt_count":len(attempts),
                     "selected_attempt":selected,"status":status,"attempts":attempts,
                     "selection_rule":"FIRST_CANDIDATE_PASSING_EXISTING_AND_PRIMARY_TRACK_QA",
                     "source_pixels_modified_by_analysis":False,"HDR_applied":False,
                     "generative_processing":False,"human_visual_QA":"PENDING"}
