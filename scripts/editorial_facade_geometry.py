"""Controlled 4-corner facade rectification, not AI geometry inference.

A human marks TL, TR, BR, BL corners of a single planar rectangular facade.
The global homography straightens that ONE plane. Out-of-plane parts (streets,
cars, adjacent buildings) can distort and must be reviewed by a human at 100%.
If the warp would be too destructive, return HOLD instead of fabricating pixels.
"""
from __future__ import annotations

import math
import hashlib
import cv2
import numpy as np

class GeometryHold(ValueError):
    def __init__(self, reason):
        super().__init__("CORRECTION_HOLD:" + reason)
        self.reason = reason

def _hold(reason):
    raise GeometryHold(reason)

def validate(plan):
    if not isinstance(plan, dict) or plan.get("schema") != 1 or plan.get("type") != "GEOMETRY_FACADE_QUAD_V1":
        _hold("invalid_geometry_plan")
    if plan.get("geometry_transform") != "CONTROLLED_PROJECTIVE_WARP" or plan.get("HDR_allowed") is not False:
        _hold("unapproved_geometry_or_hdr_mode")
    if plan.get("categories") != ["geometry"]:
        _hold("geometry_plan_must_be_scoped_to_one_category")
    for k in ("parent_job_id", "parent_master_sha256", "remarks_sha256"):
        v = plan.get(k)
        if not isinstance(v, str) or (len(v) != (36 if k == "parent_job_id" else 64)):
            _hold("missing_geometry_lineage_" + k)
    if plan.get("anchor_mode") == "AUTO_FRONT":
        if plan.get("frontality_requested") is not True or not isinstance(plan.get("automatic_anchor_evidence"), dict):
            _hold("automatic_frontality_evidence_required")
    elif plan.get("facade_assumption_confirmed") is not True:
        _hold("human_must_confirm_rectangular_planar_facade")
    quad = plan.get("source_quad_norm")
    if not isinstance(quad, list) or len(quad) != 4:
        _hold("four_façade_corners_required")
    if any(not isinstance(p, list) or len(p) != 2 or
           any(isinstance(x, bool) or not isinstance(x, (int, float)) or
               not math.isfinite(x) or x < .015 or x > .985 for x in p) for p in quad):
        _hold("normalized_points_invalid_or_outside_safe_frame")
    q = np.asarray(quad, dtype=np.float64)
    tl, tr, br, bl = q
    if not (tl[0] < tr[0] and bl[0] < br[0] and tl[1] < bl[1] and tr[1] < br[1]):
        _hold("corner_order_invalid_TL_TR_BR_BL")
    cross = []
    for i in range(4):
        a, b, c = q[i], q[(i+1) % 4], q[(i+2) % 4]
        ab=b-a
        bc=c-b
        cross.append(float(ab[0]*bc[1]-ab[1]*bc[0]))
    if min(cross) <= .0025:
        _hold("nonconvex_or_degenerate_facade")
    area = abs(float(cv2.contourArea(q.astype(np.float32))))
    if area < .035 or area > .78:
        _hold("facade_area_outside_safe_range")
    lx = (tl[0] + bl[0])/2
    rx = (tr[0] + br[0])/2
    top = (tl[1] + tr[1])/2
    bottom = (bl[1] + br[1])/2
    if rx-lx < .22 or bottom-top < .18:
        _hold("facade_width_or_height_too_small")
    if (max(abs(tl[0]-bl[0]), abs(tr[0]-br[0])) > .17 or
        max(abs(tl[1]-tr[1]), abs(bl[1]-br[1])) > .17):
        _hold("unusually_large_perspective_change_needs_manual_review")
    return q, np.array([[lx,top],[rx,top],[rx,bottom],[lx,bottom]], dtype=np.float64)

def _fit_axis(raw, horizontal, aspect, balance_height=False):
    """Find a distributed pencil of lines, rejecting competing directions.
    Coordinates normalized; slopes converted to physical pixel angle for QA.
    """
    rows = []
    for item in raw:
        p = item.get("xyxy_norm")
        if not isinstance(p, list) or len(p) != 4:
            continue
        x1,y1,x2,y2 = map(float,p)
        if not all(math.isfinite(v) for v in (x1,y1,x2,y2)):
            continue
        u1,v1,u2,v2 = (x1,y1,x2,y2) if horizontal else (y1,x1,y2,x2)
        if abs(u2-u1) < .065:
            continue
        slope=(v2-v1)/(u2-u1)
        pixel_factor=1/aspect if horizontal else aspect
        if abs(slope*pixel_factor) > .35:
            continue
        offset=(v1+v2)/2-slope*((u1+u2)/2-.5)
        if not .025 < offset < .975:
            continue
        rows.append((offset,slope,p))
    if len(rows)<7:
        _hold("insufficient_distributed_facade_lines")
    off=np.asarray([r[0] for r in rows]); sl=np.asarray([r[1] for r in rows])
    X=np.column_stack([np.ones(len(off)),off-.5])
    tol=.014/pixel_factor
    lower_bound, upper_bound = np.quantile(off, [.30, .70])
    best=None
    for i in range(len(rows)):
        for j in range(i+1,len(rows)):
            if abs(off[i]-off[j])<.12:
                continue
            b=(sl[i]-sl[j])/(off[i]-off[j])
            a=sl[i]-b*(off[i]-.5)
            err=np.abs(sl-(a+b*(off-.5)))
            mask=err<=tol
            bins=len(set(np.floor(off[mask]/.055).astype(int)))
            if not np.any(mask):
                continue
            if balance_height:
                occupied = np.floor(off[mask]/.055).astype(int)
                upper_levels = len(set(occupied[off[mask] <= lower_bound]))
                lower_levels = len(set(occupied[off[mask] >= upper_bound]))
                # Prefer support at both heights, not repeated lines on a single floor.
                score=(min(upper_levels,lower_levels),bins,int(mask.sum()),-float(np.median(err[mask])))
            else:
                score=(bins,int(mask.sum()),-float(np.median(err[mask])))
            if best is None or score>best[0]:
                best=(score,mask)
    if best is None:
        _hold("facade_line_consensus_missing")
    mask=best[1]
    # Weight distinct levels equally so repeated fragments of one window edge
    # cannot dominate the estimated vanishing direction.
    bins=np.floor(off[mask]/.055).astype(int)
    bx=[]; by=[]
    for k in sorted(set(bins)):
        bx.append(float(np.median(off[mask][bins==k])))
        by.append(float(np.median(sl[mask][bins==k])))
    if len(bx)<5 or max(bx)-min(bx)<.38 or float(mask.mean())<.78:
        _hold("facade_direction_ambiguous_or_not_spatially_distributed")
    coef=np.linalg.lstsq(np.column_stack([np.ones(len(bx)),np.asarray(bx)-.5]),by,rcond=None)[0]
    residual=np.abs(sl-X@coef)*pixel_factor
    final=residual<=.014
    if float(final.mean())<.78 or float(np.median(residual))>.009:
        _hold("unstable_facade_direction")
    if abs(float(coef[1]))>.30 or abs(float(coef[0])*pixel_factor)>.10:
        _hold("frontality_transform_too_strong")
    return coef, np.asarray([r[2] for i,r in enumerate(rows) if final[i]]), {
        "line_count":len(rows),"support_ratio":round(float(final.mean()),5),
        "distinct_levels":len(bx),"spatial_span":round(max(bx)-min(bx),5),
        "median_residual_deg":round(math.degrees(math.atan(float(np.median(residual)))),5),
        "slope_at_center":round(float(coef[0]),7),"slope_gradient":round(float(coef[1]),7),
        "reference_levels":[float(np.quantile(bx,.10)),float(np.quantile(bx,.90))]
    }

def infer_front_quad(analysis, width, height, dominant_facade_confirmed=False, balance_height=False):
    if analysis.get("status")!="OBSERVATION_ONLY":
        _hold("facade_analysis_unavailable")
    if (analysis.get("scene") or {}).get("intent")=="ANGLE" and not dominant_facade_confirmed:
        _hold("multiple_architectural_directions_detected")
    raw=analysis.get("diagnostic_lines") or []
    axes=analysis.get("axis_diagnostic_lines") or {}
    aspect=width/height
    hc,hl,he=_fit_axis(axes.get("horizontal") or raw,True,aspect,balance_height=balance_height)
    vc,vl,ve=_fit_axis(axes.get("vertical") or raw,False,aspect)
    # Intersect two representative levels of each fitted line family.
    # These are inferred reference-grid intersections, not semantic corners.
    def cross(x,y):
        m=float(hc[0]+hc[1]*(y-.5))
        n=float(vc[0]+vc[1]*(x-.5))
        A=np.array([[1.,-n],[-m,1.]])
        b=np.array([x-.5*n,y-.5*m])
        return np.linalg.solve(A,b).tolist()
    l,r=ve["reference_levels"]; t,b=he["reference_levels"]
    q=[cross(l,t),cross(r,t),cross(r,b),cross(l,b)]
    return q,hl,vl,{"horizontal":he,"vertical":ve,"reference_kind":"INFERRED_LINE_GRID"}

def _review_horizontal_bands(lines, before, after):
    """Review well-supported top and bottom of the fitted plane independently."""
    levels = (lines[:, 1] + lines[:, 3]) * .5
    lo, hi = np.quantile(levels, [.1, .9])
    if hi - lo < .16:
        _hold("horizontal_band_coverage_insufficient")
    band = lo + (hi - lo) * .32, hi - (hi - lo) * .32
    result = {}
    for name, mask in (("upper", levels <= band[0]), ("lower", levels >= band[1])):
        if np.count_nonzero(mask) < 3 or np.ptp(levels[mask]) < .02:
            _hold("horizontal_band_support_insufficient")
        baseline = float(np.quantile(before[mask], .9))
        residual = float(np.quantile(after[mask], .9))
        # Never trade a clean lower facade for a straighter roof, or vice versa.
        if residual > min(.70, max(.35, baseline + .15)):
            _hold("horizontal_band_residual_QA_failed_" + name)
        result[name] = {"before_p90_deg": baseline, "after_p90_deg": residual,
                        "support": int(np.count_nonzero(mask))}
    return result

def correct(rgb16, plan):
    auto=plan.get("anchor_mode")=="AUTO_FRONT"
    if auto:
        if plan.get("frontality_requested") is not True:
            _hold("explicit_frontality_request_required")
        from editorial_auto_perspective_analysis import analyze
        h,w=rgb16.shape[:2]
        q,hl,vl,evidence=infer_front_quad(analyze(rgb16),w,h,plan.get("dominant_facade_confirmed") is True,
            balance_height=True)
        plan={**plan,"source_quad_norm":q,"automatic_anchor_evidence":evidence}
    src_quad, target_quad = validate(plan)
    if not isinstance(rgb16, np.ndarray) or rgb16.ndim != 3 or rgb16.shape[2] != 3 or rgb16.dtype != np.uint16:
        _hold("expected_original_uint16_RGB")
    h,w = rgb16.shape[:2]
    if min(w,h) < 320 or w*h > 50_000_000:
        _hold("invalid_image_dimensions")
    scale_xy = np.array([w-1,h-1], dtype=np.float64)
    src = np.float32(src_quad*scale_xy)
    dst = np.float32(target_quad*scale_xy)
    mat = cv2.getPerspectiveTransform(src,dst)
    if not np.all(np.isfinite(mat)) or abs(np.linalg.det(mat)) < .00001:
        _hold("singular_projective_transform")
    # Full transformed source extent in the original aspect ratio, without crop.
    corners=np.float64([[[0,0]],[[w-1,0]],[[w-1,h-1]],[[0,h-1]]])
    flat=corners.reshape(-1,2)
    denominator=flat@mat[2,:2]+mat[2,2]
    if np.min(np.abs(denominator))<1e-6 or np.min(denominator)*np.max(denominator)<=0:
        _hold("projective_horizon_crosses_frame")
    moved=cv2.perspectiveTransform(corners,mat).reshape(-1,2)
    if not np.all(np.isfinite(moved)):
        _hold("invalid_projected_source_extent")
    lo=moved.min(axis=0);hi=moved.max(axis=0);span=hi-lo
    if np.any(span<=0):_hold("invalid_projected_source_extent")
    zoom=min((w-5)/span[0],(h-5)/span[1],1.)
    if zoom<.65:_hold("full_extent_scale_limit")
    center=(lo+hi)*.5
    fit=np.array([[zoom,0,(w-1)*.5-zoom*center[0]],
                  [0,zoom,(h-1)*.5-zoom*center[1]],[0,0,1]],float)
    matrix=fit@mat
    projected=cv2.perspectiveTransform(corners,matrix).reshape(-1,2)
    if np.any(projected<1) or np.any(projected>np.array([w-2,h-2])):
        _hold("full_extent_outside_canvas")
    valid=cv2.warpPerspective(np.ones((h,w),np.uint8),matrix,(w,h),
                             flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=0)
    missing_fraction=1-float(np.mean(valid))
    if missing_fraction>.45:_hold("full_extent_background_limit")
    # Bound displacement over the entire frame, including off-plane objects.
    grid=np.array([[[i*(w-1)/8,j*(h-1)/8] for i in range(9)]
                   for j in range(9)],np.float64).reshape(-1,1,2)
    mapped=cv2.perspectiveTransform(grid,matrix)
    distance=np.linalg.norm(mapped-grid,axis=2).reshape(-1)/math.hypot(w,h)
    max_shift=float(np.max(distance))
    if max_shift>.18:
        _hold("projective_displacement_exceeds_safe_bound")
    if max_shift<.0025:
        _hold("no_meaningful_geometric_correction")
    corrected=cv2.warpPerspective(rgb16,matrix,(w,h),flags=cv2.INTER_CUBIC,
                                  borderMode=cv2.BORDER_REPLICATE)
    corrected[valid==0]=32768
    changed=sum(float(np.abs(corrected[y:y+128].astype(np.int32)-rgb16[y:y+128].astype(np.int32)).sum()) for y in range(0,h,128))/(rgb16.size*65535.0)
    if changed<.003:
        _hold("geometry_pixel_change_below_evidence_threshold")
    target=cv2.perspectiveTransform(src.reshape(1,4,2).astype(np.float64),
                                     matrix).reshape(4,2)/scale_xy
    upright_delta=float(max(abs(target[0,0]-target[3,0]),abs(target[1,0]-target[2,0]),
                            abs(target[0,1]-target[1,1]),abs(target[3,1]-target[2,1])))
    if upright_delta>.0002:
        _hold("facade_rectification_validation_failed")
    if auto:
        # Independent residual measurement on all supporting segments, not only
        # the four synthesized grid intersections.
        def slopes(lines, horizontal, transform=None):
            points=lines.reshape(-1,2,2)*scale_xy
            if transform is not None:
                points=cv2.perspectiveTransform(points.reshape(-1,1,2),transform).reshape(-1,2,2)
            d=points[:,1]-points[:,0]
            return np.degrees(np.arctan2(np.abs(d[:,1] if horizontal else d[:,0]),
                                         np.abs(d[:,0] if horizontal else d[:,1])))
        before_h=slopes(hl,True); after_h=slopes(hl,True,matrix)
        before_v=slopes(vl,False); after_v=slopes(vl,False,matrix)
        if (np.quantile(after_h,.9)>1.2 or np.quantile(after_v,.9)>1.2 or
            (np.median(before_h)>.45 and np.median(after_h)>=np.median(before_h)*.75) or
            (np.median(before_v)>.45 and np.median(after_v)>=np.median(before_v)*.75) or
            np.quantile(after_h,.9)>max(.65,np.quantile(before_h,.9)+.20) or
            np.quantile(after_v,.9)>max(.65,np.quantile(before_v,.9)+.20)):
            _hold("automatic_frontality_residual_QA_failed")
        evidence["residual_QA"]={"horizontal_before_p90_deg":float(np.quantile(before_h,.9)),
            "horizontal_after_p90_deg":float(np.quantile(after_h,.9)),
            "vertical_before_p90_deg":float(np.quantile(before_v,.9)),
            "vertical_after_p90_deg":float(np.quantile(after_v,.9))}
        if plan.get("frontal_review_focus") == "UPPER_AND_LOWER_HORIZONTALS":
            evidence["residual_QA"]["horizontal_bands"] = _review_horizontal_bands(hl, before_h, after_h)
    proof={
        "schema":1,"correction_status":"APPLIED","correction_class":"AUTO_INFERRED_PROJECTIVE" if auto else "HUMAN_ANCHORED_PROJECTIVE",
        "parent_job_id":plan["parent_job_id"],"parent_master_sha256":plan["parent_master_sha256"],
        "remarks_sha256":plan["remarks_sha256"],"categories":["geometry"],
        "geometry_transform":"CONTROLLED_PROJECTIVE_WARP",
        "source_quad_norm":plan["source_quad_norm"],
        "corrected_quad_norm":[[round(float(v),7) for v in row] for row in target],
        "homography_matrix":[[round(float(v),10) for v in row] for row in matrix/matrix[2,2]],
        "crop_zoom":1.0,
        "canvas_fit_scale":round(float(zoom),8),
        "crop_area_fraction":0.0,
        "canvas_policy_version":3,
        "canvas_review":{"status":"BACKGROUND_FILLED","reason":"FULL_EXTENT_NO_CROP","source_crop_fraction":0.0,
            "background_fraction":round(missing_fraction,8),"background_rgb16":[32768,32768,32768],
            "source_extent_preserved":True,"blank_pixels_excluded_from_geometry_QA":True,"generative_fill":False,
            "valid_mask_sha256":hashlib.sha256(valid.tobytes()).hexdigest(),
            "projected_source_corners_norm":(projected/scale_xy).tolist()},
        "invalid_border_fraction":round(missing_fraction,8),
        "homography":matrix.tolist(),
        "max_normalized_displacement":round(max_shift,7),
        "facade_upright_residual_norm":round(upright_delta,7),
        "changed_mean_absolute_fraction":round(changed,7),
        "anchor_mode":"AUTO_FRONT" if auto else "HUMAN",
        "automatic_anchor_evidence":evidence if auto else None,
        "operations":[{"op":"AUTO_PROJECTIVE_RECTIFY_LINE_GRID" if auto else "PROJECTIVE_RECTIFY_MARKED_FACADE",
                       "point_count":4,"interpolation":"CUBIC","zoom":round(float(zoom),5)}],
        "lens_profile_applied":False,"perspective_corrected":True,
        "off_plane_geometry_review_required":True,
        "HDR_applied":False,"generative_processing":False,
        "human_visual_QA":"PENDING","source_signal_detail_added":False
    }
    return corrected,proof


# FRONTAL LOCK V2: independently measured final-pixel diagnostics.
# This is not a metric reconstruction. A homography can straighten a plane
# without determining its real-world aspect ratio.
def review_frontal_bands(analysis, width, height, output_quad=None):
    """Measure separate facade-height zones, not a pooled line score.

    Broad horizontal evidence is included so residual tilted roof lines
    excluded by the near-horizontal fitting family can still be noticed.
    Unknown plane assignment is reported, not assumed to be metric evidence.
    """
    poly=None
    if output_quad is not None:
        p=np.asarray(output_quad,dtype=np.float32)
        if p.shape==(4,2) and np.all(np.isfinite(p)):
            poly=p
    rows=[]
    seen=set()
    axes=analysis.get("axis_diagnostic_lines") or {}
    for item in (analysis.get("frontal_horizontal_lines") or [])+(axes.get("horizontal") or []):
        p=item.get("xyxy_norm")
        if not isinstance(p,list) or len(p)!=4 or not all(isinstance(z,(int,float)) and math.isfinite(z) and 0<=z<=1 for z in p):
            continue
        x,y,u,v=p
        if abs(u-x)<.075:
            continue
        if poly is not None and not all(cv2.pointPolygonTest(poly,tuple(map(float,q)),False)>=0 for q in ((x,y),(u,v),((x+u)/2,(y+v)/2))):
            continue
        angle=abs(math.degrees(math.atan2((v-y)*height,abs(u-x)*width)))
        if angle>15:
            continue
        level=(y+v)/2-(v-y)/(u-x)*((x+u)/2-.5)
        if not 0<=level<=1:
            continue
        # Deduplicate the same segment returned by two diagnostic families.
        key=tuple(round(z,3) for z in (x,y,u,v) if math.isfinite(z))
        reverse=key[2:]+key[:2]
        if key in seen or reverse in seen:
            continue
        seen.add(key)
        rows.append((level,angle))
    lo,hi=(float(poly[:,1].min()),float(poly[:,1].max())) if poly is not None else (float(np.quantile([r[0] for r in rows],.05)),float(np.quantile([r[0] for r in rows],.95))) if rows else (0.,0.)
    bands={}
    for i,name in enumerate(("upper","middle","lower")):
        start=lo+(hi-lo)*i/3
        end=lo+(hi-lo)*(i+1)/3
        selected=[(y,a) for y,a in rows if start<=y<=end]
        levels={}
        for y,a in selected:
            levels.setdefault(int(y/.012),[]).append(a)
        # Repeated windows on one course do not outvote other floors.
        angles=[max(v) for v in levels.values()]
        support=len(levels)
        p90=float(np.quantile(angles,.9)) if angles else None
        status=("UNVERIFIED" if hi-lo<.16 or support<2 else
                "WARNING" if p90>.70 else "WITHIN_TOLERANCE")
        bands[name]={"status":status,"distinct_levels":support,
                     "segment_count":len(selected),"p90_deg":round(p90,5) if p90 is not None else None}
    status=("WARNING" if any(v["status"]=="WARNING" for v in bands.values()) else
            "UNVERIFIED" if any(v["status"]=="UNVERIFIED" for v in bands.values()) else "WITHIN_TOLERANCE")
    return {"status":status,"scope":"PROJECTED_MAIN_PLANE" if poly is not None else "DETECTED_HORIZONTAL_FAMILY_UNSCOPED",
            "method":"FINAL_PIXEL_INDEPENDENT_THREE_BANDS","tolerance_deg":.70,
            "vertical_span":round(hi-lo,5),"bands":bands}


def review_projective_deformation(matrix, width, height, source_quad=None):
    """Measure pixel-space local anisotropy, not physical facade dimensions.

    Singular-value ratio of the actual local Jacobian is invariant under
    uniform canvas fit. Perspective rectification can legitimately introduce
    anisotropy; these are review thresholds, never a metric calibration.
    """
    m=np.asarray(matrix,dtype=float)
    if m.shape!=(3,3) or not np.all(np.isfinite(m)):
        raise ValueError("invalid_homography_for_deformation_review")
    poly=None
    if source_quad is not None:
        p=np.asarray(source_quad,dtype=np.float32)
        if p.shape==(4,2) and np.all(np.isfinite(p)):
            poly=p
    main=[]; outside=[]; all_values=[]
    for y in np.linspace(.025,.975,13):
        for x in np.linspace(.025,.975,13):
            px,py=x*(width-1),y*(height-1)
            den=m[2,0]*px+m[2,1]*py+m[2,2]
            if abs(den)<1e-10:
                raise ValueError("projective_horizon_in_review_grid")
            u=(m[0,0]*px+m[0,1]*py+m[0,2])/den
            v=(m[1,0]*px+m[1,1]*py+m[1,2])/den
            jac=(m[:2,:2]-np.outer([u,v],m[2,:2]))/den
            sv=np.linalg.svd(jac,compute_uv=False)
            if sv[-1]<=1e-10:
                raise ValueError("singular_local_projective_jacobian")
            ratio=float(sv[0]/sv[-1])
            all_values.append(ratio)
            if poly is not None:
                (main if cv2.pointPolygonTest(poly,(float(x),float(y)),False)>=0 else outside).append(ratio)
    def report(values):
        if not values:
            return {"status":"UNVERIFIED","samples":0,"p90_axis_ratio":None,"max_axis_ratio":None}
        p90=float(np.quantile(values,.9));peak=max(values)
        return {"status":"WARNING" if p90>1.25 or peak>1.5 else "WITHIN_HEURISTIC_LIMIT",
                "samples":len(values),"p90_axis_ratio":round(p90,5),"max_axis_ratio":round(peak,5)}
    return {"method":"HOMOGRAPHY_LOCAL_JACOBIAN_SVD_PIXEL_SPACE",
            "physical_proportions":"UNVERIFIED","physical_reference":None,
            "p90_review_threshold":1.25,"max_review_threshold":1.5,
            "whole_frame":report(all_values),"main_plane":report(main),"outside_main_plane":report(outside),
            "off_plane_geometry_review_required":True}


def final_frontal_lock(rgb16, source_analysis, correction, auto_perspective, auto_roll, valid_mask=None):
    """Observation-only QA, independent of successful TIFF encoding.

    Do not promote an uncalibrated result to verified metric geometry.
    Preserve the best available candidate for visual review.
    """
    correction=correction or {}
    perspective=auto_perspective or {}
    roll=auto_roll or {}
    front=perspective.get("frontality_review") or {}
    semantic=source_analysis.get("semantic_advice") or {}
    explicit=correction.get("geometry_transform")=="CONTROLLED_PROJECTIVE_WARP"
    is_front=explicit or front.get("intent")=="FRONT_CANDIDATE" or semantic.get("mode")=="MAIN_PLANE" or ((source_analysis.get("scene") or {}).get("intent")=="FRONT_CANDIDATE" and semantic.get("mode")!="PRESERVE_DEPTH" and front.get("intent")!="ANGLE")
    if not is_front:
        return {"policy":"FRONTAL_LOCK_V2","status":"NOT_APPLICABLE","physical_proportions":"UNVERIFIED"}
    height,width=rgb16.shape[:2]
    spatial=next((x for x in (correction,perspective,roll) if x.get("homography") is not None and (x.get("correction_status")=="APPLIED" or x.get("status")=="APPLIED")),{})
    matrix=np.asarray(spatial.get("homography",np.eye(3)),dtype=float)
    source_quad=correction.get("source_quad_norm") if explicit else None
    if source_quad is None and semantic.get("mode")=="MAIN_PLANE" and not semantic.get("roi_unmapped"):
        x,y,u,v=semantic["roi"]
        source_quad=[[x,y],[u,y],[u,v],[x,v]]
    output_quad=None
    if source_quad is not None:
        q=np.asarray(source_quad,dtype=float).reshape(-1,1,2)*[width-1,height-1]
        output_quad=(cv2.perspectiveTransform(q,matrix).reshape(4,2)/[width-1,height-1]).tolist()
    from editorial_auto_perspective_analysis import analyze
    analysis=analyze(rgb16,valid_mask)
    # An inferred line-grid quad is not a verified full facade boundary.
    # Do not silently exclude roof/base evidence outside that grid.
    bands_quad=None if explicit and correction.get("anchor_mode")=="AUTO_FRONT" else output_quad
    axes=review_frontal_bands(analysis,width,height,bands_quad)
    distortion=review_projective_deformation(matrix,width,height,source_quad)
    warnings=[]
    if axes["status"]=="WARNING":warnings.append("REGIONAL_HORIZONTAL_RESIDUAL")
    if axes["status"]=="UNVERIFIED":warnings.append("REGIONAL_HORIZONTAL_EVIDENCE_INSUFFICIENT")
    if any(distortion[k]["status"]=="WARNING" for k in ("whole_frame","main_plane","outside_main_plane")):
        warnings.append("LOCAL_PROJECTIVE_ANISOTROPY")
    return {"policy":"FRONTAL_LOCK_V2","status":"WARNING" if warnings else "OBSERVED_WITHIN_HEURISTIC_LIMITS",
            "physical_proportions":"UNVERIFIED","horizontal_regions":axes,"deformation":distortion,
            "warnings":warnings,"human_visual_QA":"PENDING","geometry_changed_by_review":False}
