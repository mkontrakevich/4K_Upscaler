"""Conservative automatic vertical-perspective correction for TECH MASTER.

Rectifies global camera pitch/vertical keystone only when distributed vertical
lines agree on a stable vertical vanishing point. It never frontally rectifies
a facade or removes intentional horizontal depth perspective.
"""
from __future__ import annotations

import math
import hashlib
import cv2
import numpy as np

ENGINE = "AUTO_VERTICAL_PERSPECTIVE_V1"
MAX_CROP_FRACTION = 0.30
MAX_ZOOM = 1.20
MAX_CORNER_DRIFT = 0.19
MAX_BACKGROUND_FRACTION = .45
BACKGROUND_RGB16 = (32768,32768,32768)
CANVAS_POLICY_VERSION = 3


def _line_coeff(p):
    x1, y1, x2, y2 = p
    l = np.cross(np.array([x1, y1, 1.0], dtype=np.float64),
                 np.array([x2, y2, 1.0], dtype=np.float64))
    n = math.hypot(float(l[0]), float(l[1]))
    return l / max(n, 1e-12)


def _intersection(a, b):
    p = np.cross(a, b)
    if abs(float(p[2])) < 1e-8:
        return None
    x, y = float(p[0] / p[2]), float(p[1] / p[2])
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    if max(abs(x), abs(y)) > 40:
        return None
    return np.array([x, y], dtype=np.float64)


def _vertical_vp(analysis):
    raw = (analysis.get("axis_diagnostic_lines") or {}).get("vertical") or analysis.get("diagnostic_lines") or []
    lines = []
    for item in raw:
        p = item.get("xyxy_norm")
        angle = item.get("orientation_deg")
        if not isinstance(p, list) or len(p) != 4 or not isinstance(angle, (int, float)):
            continue
        if 72.0 <= float(angle) <= 108.0 and abs(float(p[3]) - float(p[1])) >= 0.075:
            lines.append((_line_coeff([float(x) for x in p]), [float(x) for x in p], float(angle)))
    if len(lines) < 7:
        return None, {"reason": "VERTICAL_VP_INSUFFICIENT_LINES", "line_count": len(lines)}

    pts = []
    for i, (a, _, aa) in enumerate(lines[:24]):
        for b, _, ab in lines[i + 1:24]:
            delta = abs(aa - ab)
            if delta < 0.45:
                continue
            p = _intersection(a, b)
            if p is not None:
                pts.append(p)
    if len(pts) < 8:
        return None, {"reason": "VERTICAL_VP_INSUFFICIENT_INTERSECTIONS", "line_count": len(lines)}

    arr = np.asarray(pts)
    med = np.median(arr, axis=0)
    vx, vy = float(med[0]), float(med[1])

    # Evaluate the candidate against all vertical lines by angular agreement.
    errors = []
    for _, p, _ in lines:
        x1, y1, x2, y2 = p
        mx, my = (x1 + x2) * 0.5, (y1 + y2) * 0.5
        dx, dy = x2 - x1, y2 - y1
        vxline, vyline = vx - mx, vy - my
        denom = max(1e-9, math.hypot(dx, dy) * math.hypot(vxline, vyline))
        s = max(-1.0, min(1.0, abs(dx * vyline - dy * vxline) / denom))
        errors.append(math.degrees(math.asin(s)))
    support = [e for e in errors if e <= 1.25]
    ratio = len(support) / max(1, len(errors))
    med_error = float(np.median(errors)) if errors else 999.0

    evidence = {
        "line_count": len(lines),
        "intersection_count": len(pts),
        "vanishing_point_norm": [round(vx, 6), round(vy, 6)],
        "angular_support_ratio": round(ratio, 5),
        "median_angular_error_deg": round(med_error, 5),
    }
    # Distributed architectural lines can include windows/railings from
    # several depth planes. 0.62 support remains conservative when the median
    # angular residual is <=1.10° and at least 8 lines independently agree.
    if len(support) < 8 or ratio < 0.62 or med_error > 1.10:
        evidence["reason"] = "VERTICAL_VP_UNSTABLE"
        return None, evidence
    return (vx, vy), evidence


def _robust_vertical_vp(analysis):
    raw=analysis.get("vertical_candidate_lines") or []
    w,h=analysis.get("analysis_dimensions") or (1,1)
    tracks=[]
    for item in raw[:60]:
        p=np.asarray(item["xyxy_norm"],float)
        x,y,u,v=p
        if v-y<.10:continue
        slope=(u-x)/(v-y);center=x+slope*(.5-y)
        if any(abs(center-a)<.012 and abs(slope-b)<.025 for a,b,*_ in tracks):continue
        tracks.append((center,slope,p,_line_coeff(p)))
    if len(tracks)<8:return None,{"reason":"ROBUST_VP_INSUFFICIENT_TRACKS"}
    points=[]
    for i,(_,_,p,a) in enumerate(tracks):
        for _,_,q,b in tracks[i+1:]:
            if abs((p[0]+p[2]-q[0]-q[2])*.5)<.10:continue
            candidate=_intersection(a,b)
            if candidate is not None and 1.1<abs(candidate[1]-.5)<=9 and abs(candidate[0]-.5)<=.28:
                points.append(candidate)
    if not points:return None,{"reason":"ROBUST_VP_NO_SAFE_CANDIDATE"}
    p=np.asarray([t[2] for t in tracks]);mid=(p[:,:2]+p[:,2:])*.5
    scale=np.array([w,h]);direction=(p[:,2:]-p[:,:2])*scale
    norm=np.linalg.norm(direction,axis=1)
    best=None
    for candidate in points:
        ray=(candidate-mid)*scale
        residual=np.degrees(np.arcsin(np.clip(np.abs(direction[:,0]*ray[:,1]-direction[:,1]*ray[:,0])/
            np.maximum(norm*np.linalg.norm(ray,axis=1),1e-9),0,1)))
        keep=residual<=.85
        n=int(keep.sum())
        if n<8 or n/len(tracks)<.75:continue
        mx=mid[keep,0]
        if np.ptp(mx)<.35 or len(set(np.minimum(4,(mx*5).astype(int))))<3:continue
        score=(n,-float(np.median(residual[keep])))
        if best is None or score>best[0]:best=(score,candidate,keep,residual)
    if best is None:return None,{"reason":"ROBUST_VP_NO_DISTRIBUTED_CONSENSUS"}
    _,candidate,keep,errors=best
    return tuple(map(float,candidate)),{"method":"DISTRIBUTED_TRACK_CONSENSUS_V1","line_count":len(tracks),
        "angular_support_ratio":float(np.mean(keep)),"median_angular_error_deg":float(np.median(errors)),
        "vanishing_point_norm":list(map(float,candidate))}

def _pixel_homography(w, h, vp):
    # Work in centered pixel coordinates so x/y share physical pixel units.
    # Projective P sends the measured vertical VP to infinity. R then rotates
    # that infinite direction exactly onto the image vertical axis.
    vx, vy = vp
    xvp = (vx - 0.5) * w
    yvp = (vy - 0.5) * h
    if abs(yvp) < 1.1 * h:
        return None, "VERTICAL_VP_TOO_CLOSE_FOR_SAFE_RECTIFICATION"
    if abs(xvp) > 0.28 * w:
        return None, "VERTICAL_VP_OFF_AXIS_ROLL_OR_MULTIPLANE_RISK"
    g = -1.0 / yvp
    if abs(g * h) > 0.62:
        return None, "VERTICAL_PERSPECTIVE_STRENGTH_TOO_HIGH"

    theta = math.atan2(xvp, yvp)
    # A vanishing direction is unoriented: up and down describe the same
    # architectural vertical. Fold the angle to the nearest vertical axis.
    if theta > math.pi / 2:
        theta -= math.pi
    elif theta < -math.pi / 2:
        theta += math.pi
    if abs(math.degrees(theta)) > 4.0:
        return None, "VERTICAL_DIRECTION_ROLL_TOO_HIGH"

    cx, cy = (w - 1) * 0.5, (h - 1) * 0.5
    C = np.array([[1, 0, -cx], [0, 1, -cy], [0, 0, 1]], dtype=np.float64)
    Ci = np.array([[1, 0, cx], [0, 1, cy], [0, 0, 1]], dtype=np.float64)
    P = np.array([[1, 0, 0], [0, 1, 0], [0, g, 1]], dtype=np.float64)
    ct, st = math.cos(theta), math.sin(theta)
    R = np.array([[ct, -st, 0], [st, ct, 0], [0, 0, 1]], dtype=np.float64)
    H = Ci @ R @ P @ C
    return H, None


def _front_horizontal_model(analysis, w, h):
    """Fit the dominant near-frontal horizontal pencil, in pixel angles.
    Vertical geometry must already be reliable. Do not straighten angle views.
    Reject mixed planes, short features and poorly distributed evidence.
    """
    scene = analysis.get("scene") or {}
    vertical = analysis.get("verticals") or {}
    ev = {"intent":scene.get("intent","UNKNOWN"),"status":"NOT_APPLICABLE"}
    if scene.get("intent") != "FRONT_CANDIDATE":
        return None, ev
    if (analysis.get("vertical_inlier_count",0)<10 or
        abs(vertical.get("median_tilt_deg") or 0)>.45 or
        vertical.get("weighted_mad_deg",999)>.65):
        ev.update(status="HOLD",reason="VERTICAL_GEOMETRY_NOT_CONFIRMED")
        return None, ev
    rows=[];row_lines=[]
    for item in (analysis.get("frontal_horizontal_lines") or (analysis.get("axis_diagnostic_lines") or {}).get("horizontal",[])):
        p=item.get("xyxy_norm")
        if not isinstance(p,list) or len(p)!=4 or not all(isinstance(z,(int,float)) and math.isfinite(z) and 0<=z<=1 for z in p):
            continue
        x,y,u,v=p
        if abs(u-x)<.075:
            continue
        slope=(v-y)/(u-x)
        deg=math.degrees(math.atan(slope*h/w))
        if abs(deg)>3.0:
            continue
        offset=(y+v)/2-.5-slope*((x+u)/2-.5)
        rows.append((offset,slope,min(abs(u-x),.25),min(x,u),max(x,u)))
        row_lines.append(p)
    if len(rows)<8:
        ev.update(status="HOLD",reason="HORIZONTAL_SUPPORT_INSUFFICIENT",line_count=len(rows))
        return None,ev
    data=np.asarray(rows)
    off,sl,weight=data[:,:3].T
    X=np.column_stack([np.ones(len(off)),off])
    tol=math.tan(math.radians(.38))*w/h
    best=None
    for i in range(len(off)):
        for j in range(i+1,len(off)):
            if abs(off[i]-off[j])<.12:continue
            g=(sl[i]-sl[j])/(off[i]-off[j]);a=sl[i]-g*off[i]
            mask=np.abs(sl-a-g*off)<=tol
            bins=len(set(np.floor((off[mask]+.5)/.055).astype(int)))
            score=(bins,float(weight[mask].sum()),int(mask.sum()))
            if best is None or score>best[0]:best=(score,mask)
    if best is None:
        ev.update(status="HOLD",reason="HORIZONTAL_PENCIL_UNAVAILABLE")
        return None,ev
    mask=best[1]
    bins=np.floor((off[mask]+.5)/.055).astype(int)
    bx=[];by=[]
    for k in sorted(set(bins)):
        bx.append(float(np.median(off[mask][bins==k])))
        by.append(float(np.median(sl[mask][bins==k])))
    ratio=float(weight[mask].sum()/weight.sum())
    span=float(max(bx)-min(bx)) if bx else 0
    xspan=float(data[mask,4].max()-data[mask,3].min()) if mask.any() else 0
    ev.update(line_count=len(rows),levels=len(bx),support_ratio=ratio,vertical_span=span,horizontal_span=xspan)
    if len(bx)<4 or span<.18 or ratio<.75 or xspan<.55:
        ev.update(status="HOLD",reason="MIXED_OR_UNDISTRIBUTED_HORIZONTAL_PLANES")
        return None,ev
    a,g=np.linalg.lstsq(np.column_stack([np.ones(len(bx)),bx]),by,rcond=None)[0]
    residual=np.degrees(np.arctan(np.abs(sl[mask]-X[mask]@np.array([a,g]))*h/w))
    angles=np.degrees(np.arctan(np.asarray(by)*h/w))
    ev.update(center_tilt_deg=float(math.degrees(math.atan(a*h/w))),
              slope_gradient=float(g),p90_deg=float(np.quantile(np.abs(angles),.9)),
              fit_p90_deg=float(np.quantile(residual,.9)))
    if ev["fit_p90_deg"]>.38 or abs(g)>.065 or abs(ev["center_tilt_deg"])>1.8:
        ev.update(status="HOLD",reason="HORIZONTAL_TRANSFORM_UNSAFE")
        return None,ev
    if ev["p90_deg"]<=.30:
        ev.update(status="NO_CHANGE_NEEDED",reason="HORIZONTAL_LEVEL_WITHIN_TOLERANCE")
        return None,ev
    # In centered normalized coordinates, y=s*x+b becomes horizontal
    # under y'=(y-a*x)/(1+g*x), x'=x/(1+g*x) if s=a+g*b.
    N=np.array([[1/(w-1),0,-.5],[0,1/(h-1),-.5],[0,0,1]],float)
    M=np.linalg.inv(N)@np.array([[1,0,0],[-a,1,0],[g,0,1]],float)@N
    ev.update(status="CANDIDATE",reason=None)
    ev["_fit_lines"]=[p for p,keep in zip(row_lines,mask) if keep]
    return M,ev


def apply(rgb16, analysis, semantic_advice=None):
    if not isinstance(rgb16, np.ndarray) or rgb16.dtype != np.uint16 or rgb16.ndim != 3 or rgb16.shape[2] != 3:
        raise ValueError("invalid_source_uint16_rgb")
    h, w = rgb16.shape[:2]
    base = {
        "schema": 1, "engine": ENGINE, "status": "HOLD", "reason": None,
        "geometry_transform": "IDENTITY", "operations": [],
        "crop_zoom": 1.0, "crop_area_fraction": 0.0,
        "invalid_border_fraction": 0.0, "max_corner_drift_fraction": 0.0,
        "changed_mean_absolute_fraction": 0.0,
        "HDR_applied": False, "generative_processing": False,
        "facade_frontality_changed": False, "horizontal_depth_preserved_by_design": True,
        "human_visual_QA": "PENDING",
    }
    if not isinstance(analysis, dict) or analysis.get("status") != "OBSERVATION_ONLY":
        base["reason"] = "GEOMETRY_ANALYSIS_UNAVAILABLE"
        return rgb16, base

    from editorial_scene_intelligence import constrain_front_evidence
    def front_model(observation, matrix=None):
        if semantic_advice and semantic_advice.get("roi_unmapped"):
            return None,{"status":"HOLD","intent":"FRONT_CANDIDATE","reason":"MAIN_PLANE_ROI_AFTER_OPTICS_UNMAPPED"}
        scoped=constrain_front_evidence(observation,semantic_advice,w,h,matrix)
        if semantic_advice and semantic_advice.get("mode")=="MAIN_PLANE" and not scoped.get("semantic_plane_evidence",{}).get("sufficient"):
            return None,{"status":"HOLD","intent":"FRONT_CANDIDATE","reason":"MAIN_PLANE_LINE_EVIDENCE_INSUFFICIENT","semantic_plane_evidence":scoped.get("semantic_plane_evidence")}
        mat,ev=_front_horizontal_model(scoped,w,h)
        if ev.get("intent")=="FRONT_CANDIDATE":
            from editorial_facade_geometry import review_frontal_bands
            ev["regional_QA"]=review_frontal_bands(scoped,w,h)
        if semantic_advice and semantic_advice.get("mode")=="MAIN_PLANE":
            ev["semantic_plane_evidence"]=scoped.get("semantic_plane_evidence")
        else:ev.pop("_fit_lines",None)
        return mat,ev
    if semantic_advice and semantic_advice.get("mode")=="PRESERVE_DEPTH" and semantic_advice.get("type") in ("PORTRAIT","REPORTAGE","PANORAMA"):
        base["reason"]="SEMANTIC_PROTECT_COMPOSITION"
        base["frontality_review"]={"status":"NOT_APPLICABLE","intent":"UNKNOWN","reason":"SEMANTIC_PROTECT_COMPOSITION"}
        return rgb16,base
    before = analysis.get("verticals") or {}
    upright=(before.get("status")=="NO_CHANGE_NEEDED" and abs(before.get("median_tilt_deg") or 0)<=.45 and before.get("weighted_mad_deg",999)<=.65)
    vp, evidence = _vertical_vp(analysis)
    if vp is None and not upright:
        alternative,robust=_robust_vertical_vp(analysis)
        if alternative is not None:vp,evidence=alternative,robust
        else:evidence={**evidence,"robust_fallback":robust}
    base["evidence"] = evidence
    if vp is None and not upright:
        base["reason"] = evidence.get("reason", "VERTICAL_VP_UNAVAILABLE")
        return rgb16, base
    if vp is None:vp=(.5,20.)

    # A distant VP means weak convergence, NOT an upright camera. Use the
    # actual measured pixel-space tilt and spread before accepting identity.
    vx, vy = vp
    before = analysis.get("verticals") or {}
    tilt = before.get("median_tilt_deg")
    mad = before.get("weighted_mad_deg")
    remote = abs(vy - 0.5) > 9.0
    base["evidence"]["remote_vp"] = remote
    base["evidence"]["measured_tilt_deg"] = tilt
    base["evidence"]["measured_mad_deg"] = mad
    horizontal_only=upright and remote
    if horizontal_only:
        _,front=front_model(analysis)
        front.pop("_fit_lines",None)
        base["frontality_review"]=front
        if front.get("status") in ("NOT_APPLICABLE","NO_CHANGE_NEEDED"):
            base.update(status="NO_CHANGE_NEEDED",reason="VERTICALS_ALREADY_EFFECTIVELY_PARALLEL")
            return rgb16,base
        if front.get("status")=="HOLD":
            base.update(reason="FRONT_HORIZONTAL_EVIDENCE_HOLD")
            return rgb16,base
    # Raw tilt dispersion may itself be evidence of perspective, so an
    # independently supported VP can rescue a roll-only HOLD. Require
    # spatial support and stronger VP agreement rather than relaxing roll QA.
    strong_vp = (evidence.get("line_count",0)>=10 and
        evidence.get("angular_support_ratio",0)>=.80 and
        evidence.get("median_angular_error_deg",999)<=.65 and
        before.get("spatial_x_span",0)>=.30 and before.get("spatial_y_span",0)>=.25)
    if remote and ((before.get("status") not in ("NO_CHANGE_NEEDED","CANDIDATE_FOR_VALIDATION") and not strong_vp) or not isinstance(tilt,(int,float)) or not isinstance(mad,(int,float)) or not math.isfinite(tilt) or not math.isfinite(mad)):
        base["reason"] = "REMOTE_VP_VERTICAL_MEASUREMENTS_UNCERTAIN"
        return rgb16, base

    hbase, reason = (np.eye(3),None) if horizontal_only else _pixel_homography(w, h, vp)
    if hbase is None:
        base["reason"] = reason
        return rgb16, base

    diag = math.hypot(w, h)
    corners = np.float32([[[0, 0]], [[w - 1, 0]], [[w - 1, h - 1]], [[0, h - 1]]])

    def fit_canvas(base_h):
        # Preserve the entire transformed quadrilateral within the original
        # output dimensions. Uniform fit/translation never changes angles.
        # No content synthesis, reflection or artificial extension of edges.
        flat=corners.reshape(-1,2).astype(np.float64)
        den=flat@base_h[2,:2]+base_h[2,2]
        if np.min(np.abs(den))<1e-6 or np.min(den)*np.max(den)<=0:return None
        moved=cv2.perspectiveTransform(corners,base_h).reshape(-1,2).astype(np.float64)
        if not np.all(np.isfinite(moved)):
            return None
        lo=moved.min(axis=0);hi=moved.max(axis=0);span=hi-lo
        if np.any(span<=0):return None
        scale=min((w-5)/span[0],(h-5)/span[1],1.0)
        if scale<.65:return None
        center=(lo+hi)*.5
        fit=np.array([[scale,0,(w-1)*.5-scale*center[0]],
                      [0,scale,(h-1)*.5-scale*center[1]],[0,0,1]],float)
        H=fit@base_h
        quad=cv2.perspectiveTransform(corners,H).reshape(-1,2)
        if np.any(quad<1) or np.any(quad>np.array([w-2,h-2])):return None
        # Validity mask is computed from actual original pixels.
        mask=cv2.warpPerspective(np.ones((h,w),np.uint8),H,(w,h),
            flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=0)
        blank=1-float(mask.mean())
        drift=float(np.max(np.linalg.norm(quad-corners.reshape(-1,2),axis=1))/diag)
        if blank>MAX_BACKGROUND_FRACTION or drift>MAX_CORNER_DRIFT:return None
        return H,float(scale),blank,drift,0.0

    def render(candidate):
        matrix,_,blank,_,_=candidate
        padded=blank>.00002
        # Explicit gray padding is not original scene content.
        image=cv2.warpPerspective(rgb16,matrix,(w,h),flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE)
        mask=None
        if padded:
            mask=cv2.warpPerspective(np.ones((h,w),np.uint8),matrix,(w,h),
                flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=0)
            image[mask==0]=BACKGROUND_RGB16
        return image,mask

    chosen=fit_canvas(hbase)
    if chosen is None:
        base["reason"]="VERTICAL_PERSPECTIVE_FULL_EXTENT_CANVAS_LIMIT"
        base["canvas_review"]={"status":"HOLD","reason":"FULL_EXTENT_FIT_FAILED"}
        return rgb16,base

    H, zoom, invalid, drift, crop = chosen
    corrected,valid_mask=render(chosen)

    from editorial_auto_perspective_analysis import analyze
    after = analyze(corrected,valid_mask)
    v = after.get("verticals") or {}
    residual = v.get("median_tilt_deg")
    refinements = []

    # One measured residual pass is allowed. This is not a heuristic "beauty"
    # rotation: the angle comes only from post-warp architectural verticals,
    # then the whole candidate is rebuilt and revalidated from SOURCE pixels.
    if (isinstance(residual, (int, float)) and math.isfinite(float(residual)) and
        0.45 < abs(float(residual)) <= 1.50 and
        (after.get("vertical_inlier_count") or 0) >= 10):
        residual_before_refine = float(residual)
        shear = math.tan(math.radians(residual_before_refine))
        cx2, cy2 = (w - 1) * 0.5, (h - 1) * 0.5
        C2 = np.array([[1, 0, -cx2], [0, 1, -cy2], [0, 0, 1]], dtype=np.float64)
        C2i = np.array([[1, 0, cx2], [0, 1, cy2], [0, 0, 1]], dtype=np.float64)
        # x' = x - tan(residual)*y makes measured dx/dy -> 0 while
        # preserving y and avoiding the extra crop of a second rotation.
        Sh = np.array([[1, -shear, 0], [0, 1, 0], [0, 0, 1]], dtype=np.float64)
        A = C2i @ Sh @ C2
        refined = fit_canvas(A@hbase)
        if refined is not None:
            H2, zoom2, invalid2, drift2, crop2 = refined
            corrected2,mask2=render(refined)
            after2 = analyze(corrected2,mask2)
            v2 = after2.get("verticals") or {}
            residual2 = v2.get("median_tilt_deg")
            if (isinstance(residual2, (int, float)) and math.isfinite(float(residual2)) and
                abs(float(residual2)) < abs(residual_before_refine)):
                H, zoom, invalid, drift, crop = H2, zoom2, invalid2, drift2, crop2
                corrected, after, v, residual = corrected2, after2, v2, float(residual2)
                valid_mask=mask2
                refinements.append({
                    "op": "POST_QA_VERTICAL_RESIDUAL_SHEAR",
                    "measured_residual_before_deg": round(residual_before_refine, 5),
                    "horizontal_shear": round(float(-shear), 8),
                    "measured_residual_after_deg": round(float(residual), 5),
                })

    if (not isinstance(residual, (int, float)) or not math.isfinite(float(residual)) or abs(float(residual)) > 0.45 or
        int(after.get("vertical_inlier_count") or 0) < 6 or
        (remote and abs(float(tilt)) > .45 and abs(float(residual)) >= abs(float(tilt)) * .65)):

        base["reason"] = "VERTICAL_PERSPECTIVE_POST_QA_FAILED"
        base["candidate_crop_zoom"] = round(zoom, 6)
        base["candidate_crop_area_fraction"] = round(crop, 7)
        base["candidate_max_corner_drift_fraction"] = round(drift, 7)
        base["post_qa"] = {
            "vertical_residual_after_deg": round(float(residual), 5) if isinstance(residual,(int,float)) and math.isfinite(float(residual)) else None,
            "vertical_lines_after": int(after.get("vertical_inlier_count") or 0),
            "detected_lines_after": int(after.get("detected_line_count") or 0),
            "vertical_status_after": v.get("status"),
            "analysis_confidence_after": (after.get("scene") or {}).get("confidence"),
            "refinements": refinements,
        }
        return rgb16, base

    # Reclassify AFTER vertical rectification; initial UNKNOWN can become
    # FRONT_CANDIDATE once converging columns are upright. Compose the extra
    # transform back to source pixels, never resample the existing candidate.
    front_matrix,front_before=front_model(after,H)
    if (analysis.get('evidence_ensemble') or {}).get('used') or evidence.get('method')=='DISTRIBUTED_TRACK_CONSENSUS_V1':
        front_matrix=None
        if semantic_advice and semantic_advice.get("mode")=="MAIN_PLANE":
            front_before={**front_before,"status":"HOLD","intent":"FRONT_CANDIDATE","reason":"FRONT_REQUIRES_INDEPENDENT_PRIMARY_VERTICAL_EVIDENCE"}
        else:
            front_before={'status':'NOT_APPLICABLE','intent':'UNKNOWN','reason':'VERTICAL_ONLY_PRESERVE_DEPTH'}
    fit_lines=front_before.pop("_fit_lines",[])
    front_review={**front_before,"before":front_before,"after":None}
    frontal_applied=False
    if front_matrix is not None:
        chosen_front=fit_canvas(front_matrix@H)
        if chosen_front is None:
            front_review.update(status="HOLD",reason="FRONT_CROP_OR_DRIFT_LIMIT")
        else:
            Hf,zf,ivf,df,cf=chosen_front
            trial,trial_mask=render(chosen_front)
            trial_analysis=analyze(trial,trial_mask)
            _,post=front_model(trial_analysis,Hf)
            post.pop("_fit_lines",None)
            matched_ok=True
            if semantic_advice and semantic_advice.get("mode")=="MAIN_PLANE":
                old_angles=[];new_angles=[]
                relative=Hf@np.linalg.inv(H)
                for p in fit_lines:
                    p=np.asarray(p,float).reshape(2,2)*[w,h]
                    projected=cv2.perspectiveTransform(p.reshape(-1,1,2),relative).reshape(2,2)
                    dx,dy=p[1]-p[0];u,v=projected[1]-projected[0]
                    old_angles.append(abs(math.degrees(math.atan2(dy,abs(dx)))))
                    new_angles.append(abs(math.degrees(math.atan2(v,abs(u)))))
                p90b=float(np.percentile(old_angles,90)) if old_angles else None
                p90a=float(np.percentile(new_angles,90)) if new_angles else None
                matched_ok=len(old_angles)>=8 and p90a is not None and p90a<=.38 and p90a<p90b*.75
                front_review["matched_plane_line_qa"]={"count":len(old_angles),"p90_before_deg":p90b,"p90_after_deg":p90a,"passed":bool(matched_ok)}
            vr=(trial_analysis.get("verticals") or {}).get("median_tilt_deg")
            front_review["after"]=post
            # A global improvement must not hide a regression in a distinct
            # height band. Missing support stays unverified, not a rejection.
            old_bands=(front_before.get("regional_QA") or {}).get("bands") or {}
            new_bands=(post.get("regional_QA") or {}).get("bands") or {}
            regressions=[]
            for name in ("upper","middle","lower"):
                b=old_bands.get(name,{})
                a=new_bands.get(name,{})
                if b.get("status")!="UNVERIFIED" and a.get("status")=="WARNING":
                    if b.get("p90_deg") is not None and a["p90_deg"]>b["p90_deg"]+.15:
                        regressions.append(name)
            front_review["regional_regressions"]=regressions
            if (matched_ok and not regressions and post.get("status")=="NO_CHANGE_NEEDED" and isinstance(vr,(int,float))
                and abs(vr)<=.45 and post["p90_deg"]<front_before["p90_deg"]*.75):
                H,zoom,invalid,drift,crop=Hf,zf,ivf,df,cf
                corrected,after,residual=trial,trial_analysis,vr
                valid_mask=trial_mask
                frontal_applied=True
                front_review.update(status="APPLIED",reason=None)
                refinements.append({"op":"POST_VERTICAL_FRONT_ALIGNMENT",
                    "horizontal_p90_before_deg":front_before["p90_deg"],
                    "horizontal_p90_after_deg":post["p90_deg"],
                    "vertical_after_deg":float(vr),
                    "additional_crop_zoom":float(zf/chosen[1])})
            else:
                front_review.update(status="HOLD",reason="FRONT_RESIDUAL_QA_FAILED")
    base["frontality_review"]=front_review
    if evidence.get("method")=="DISTRIBUTED_TRACK_CONSENSUS_V1":
        # Verify the same physical lines used for the camera model, not just
        # a different set of lines detected after warping.
        source_scale=np.array([w,h],float)
        same_before=[];same_after=[]
        for item in analysis.get("vertical_candidate_lines",[]):
            p=np.asarray(item["xyxy_norm"],float).reshape(2,2)
            line=(p[1]-p[0])*source_scale
            ray=(np.array(vp)-p.mean(axis=0))*source_scale
            deviation=math.degrees(math.asin(min(1.,abs(line[0]*ray[1]-line[1]*ray[0])/max(1e-9,np.linalg.norm(line)*np.linalg.norm(ray)))))
            if deviation>.85:continue
            pp=cv2.perspectiveTransform((p*source_scale).reshape(-1,1,2),H).reshape(2,2)
            dx,dy=pp[1]-pp[0]
            same_before.append(abs(math.degrees(math.atan2(line[0],line[1]))))
            same_after.append(abs(math.degrees(math.atan2(dx,dy))))
        if len(same_after)<8:
            base["reason"]="ROBUST_TRACK_QA_INSUFFICIENT"
            return rgb16,base
        p90_before=float(np.percentile(same_before,90));p90_after=float(np.percentile(same_after,90))
        base["matched_track_qa"]={"count":len(same_after),"p90_before_deg":p90_before,"p90_after_deg":p90_after}
        if p90_after>1.0 or p90_after>=p90_before*.70:
            base["reason"]="ROBUST_TRACK_QA_RESIDUAL_HOLD"
            return rgb16,base
    if horizontal_only and not frontal_applied:
        base["reason"]="FRONT_RESIDUAL_QA_FAILED"
        return rgb16,base
    padded=invalid>.00002
    base["canvas_policy_version"]=CANVAS_POLICY_VERSION
    base["canvas_review"]={
        "status":"BACKGROUND_FILLED" if padded else "CROP_WITHIN_LIMIT",
        "reason":"FULL_EXTENT_NO_CROP" if padded else None,
        "source_crop_fraction":0.0,
        "background_fraction":round(invalid,8) if padded else 0.0,
        "background_rgb16":list(BACKGROUND_RGB16) if padded else None,
        "source_extent_preserved":True,
        "blank_pixels_excluded_from_geometry_QA":padded,
        "generative_fill":False,
        "valid_mask_sha256":hashlib.sha256(valid_mask.tobytes()).hexdigest() if padded and valid_mask is not None else None,
        "projected_source_corners_norm":[[round(float(x)/(w-1),8),round(float(y)/(h-1),8)] for x,y in cv2.perspectiveTransform(corners,H).reshape(-1,2)] if padded else None
    }
    base["facade_frontality_changed"]=frontal_applied
    base["horizontal_depth_preserved_by_design"]=not frontal_applied
    # Bound temporary allocations even on >16 MP originals.
    changed = sum(float(np.abs(corrected[y:y+128].astype(np.int32) - rgb16[y:y+128].astype(np.int32)).sum(dtype=np.float64)) for y in range(0,h,128))/(rgb16.size*65535.0)
    if changed < 0.002:
        base.update({"status": "HOLD" if isinstance(tilt,(int,float)) and abs(tilt)>.45 else "NO_CHANGE_NEEDED", "reason": "VERTICAL_PERSPECTIVE_CHANGE_BELOW_SIGNIFICANCE"})
        return rgb16, base

    base.update({
        "status": "APPLIED", "reason": None,
        "geometry_transform": "AUTO_VERTICAL_PERSPECTIVE_CORRECTION",
        "homography": H.tolist(),
        "crop_zoom": 1.0 if padded else round(zoom, 6),
        "canvas_fit_scale":round(zoom,6) if padded else None,
        "crop_area_fraction": round(crop, 7),
        "invalid_border_fraction": round(invalid, 8),
        "max_corner_drift_fraction": round(drift, 7),
        "vertical_residual_after_deg": round(float(residual), 5),
        "vertical_lines_after": int(after.get("vertical_inlier_count") or 0),
        "changed_mean_absolute_fraction": round(changed, 7),
        "strong_crop_review_required": bool(crop > 0.20),
        "operations": [{
            "op": "AUTO_VERTICAL_PERSPECTIVE",
            "vanishing_point_norm": [round(float(vx), 6), round(float(vy), 6)],
            "crop_zoom": 1.0 if padded else round(zoom, 6),
            "canvas_mode":"FULL_EXTENT_NEUTRAL_BACKGROUND" if padded else "SAFE_CROP",
            "interpolation": "LINEAR",
        }] + refinements,
    })
    return corrected, base


def retry_geometry(rgb16, analysis, perspective, roll, semantic_advice=None, on_retry=None):
    """Retry once on the same unwarped input, never relax the pixel QA gates.

    New proxy resolution/contrast is used only to detect lines. A new
    candidate is selected only when an existing solver proves an applied
    correction. An unknown scene cannot become a forced frontal warp
    solely on the strength of the retry proxy.
    """
    from editorial_auto_perspective_analysis import analyze
    from editorial_auto_roll_correction import apply as apply_roll
    from editorial_auto_roll_correction import _evidence as roll_evidence
    perspective=perspective or {}
    roll=roll or {}
    scene=analysis.get("scene") or {}
    advice=semantic_advice or {}
    proof={"policy":"AUTO_GEOMETRY_RETRY_V1","attempts":0,
           "status":"NOT_REQUIRED","selected_pass":"PRIMARY",
           "primary":{"perspective_status":perspective.get("status"),"perspective_reason":perspective.get("reason"),
                      "roll_status":roll.get("status"),"roll_reason":roll.get("reason"),
                      "scene":scene,"verticals":analysis.get("verticals")}}
    if "APPLIED" in (perspective.get("status"),roll.get("status")):
        return rgb16,analysis,perspective,roll,proof
    if advice.get("mode")=="PRESERVE_DEPTH" and advice.get("type") in ("PORTRAIT","REPORTAGE","PANORAMA"):
        proof["status"]="PROTECTED_SCENE"
        return rgb16,analysis,perspective,roll,proof
    vertical=analysis.get("verticals") or {}
    uncertain=(perspective.get("status")=="HOLD" or roll.get("status")=="HOLD")
    weak=(scene.get("intent")=="UNKNOWN" or (scene.get("confidence") or 0)<.80 or vertical.get("status")=="HOLD")
    if not (uncertain and weak or (perspective.get("frontality_review") or {}).get("status")=="HOLD"):
        return rgb16,analysis,perspective,roll,proof
    proof.update(attempts=1,status="NO_SAFE_CORRECTION",method="EXTENDED_RESOLUTION_CONTRAST_DISTINCT_TRACKS")
    try:
        if on_retry is not None:on_retry()
        extra=analyze(rgb16,retry=True)
        for key in ("semantic_advice","semantic_input_sha256","semantic_policy"):
            if key in analysis:extra[key]=analysis[key]
        retry_advice=semantic_advice
        if not retry_advice and scene.get("intent")!="FRONT_CANDIDATE":
            retry_advice={"mode":"PRESERVE_DEPTH","type":"UNKNOWN","reason":"SEMANTIC_UNCERTAIN"}
        candidate,p=apply(rgb16,extra,semantic_advice=retry_advice)
        r=roll_evidence("HOLD","SINGLE_SPATIAL_WARP_POLICY",extra)
        if p.get("status")!="APPLIED" and (p.get("frontality_review") or {}).get("status")!="HOLD":
            candidate,r=apply_roll(rgb16,extra)
        proof["retry"]={"scene":extra.get("scene"),"verticals":extra.get("verticals"),
                         "distinct_tracks":extra.get("vertical_track_count"),"analysis_dimensions":extra.get("analysis_dimensions"),
                         "perspective_status":p.get("status"),"perspective_reason":p.get("reason"),
                         "roll_status":r.get("status"),"roll_reason":r.get("reason"),
                         "depth_preservation_requested":bool(retry_advice and retry_advice.get("mode")=="PRESERVE_DEPTH")}
        if "APPLIED" in (p.get("status"),r.get("status")):
            # Unknown or perspective views cannot receive a new frontal
            # transform just because the alternate detector found flat lines.
            if retry_advice and retry_advice.get("mode")=="PRESERVE_DEPTH" and p.get("facade_frontality_changed"):
                proof["status"]="REJECTED_DEPTH_CHANGE"
            else:
                proof.update(status="APPLIED",selected_pass="RETRY")
                # Do not advertise newly inferred frontal scene when the
                # candidate was intentionally restricted to vertical geometry.
                if retry_advice and retry_advice.get("mode")=="PRESERVE_DEPTH":
                    extra["scene"]={**extra.get("scene",{}),"intent":scene.get("intent","UNKNOWN"),
                                    "reason":"RETRY_VERTICAL_ONLY_PRESERVE_DEPTH"}
                return candidate,extra,p,r,proof
    except Exception as error:
        proof.update(status="RETRY_FAILED",reason=type(error).__name__)
    return rgb16,analysis,perspective,roll,proof
