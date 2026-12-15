"""MARINS AUTO PERSPECTIVE LOCK — observational geometry engine, stage S3.

Automatic line / vanishing-direction diagnostics from original pixels.
This module NEVER changes pixels, crops a photograph, invents a lens profile,
or claims a complete perspective correction. Safe candidates require an
independent follow-up solver and spatially protected QA before transformation.
"""
from __future__ import annotations

import math
import cv2
import numpy as np

VERSION = "AUTO_SCENE_GEOMETRY_ANALYSIS_V1"
MAX_EDGE = 1600
MAX_DIAGNOSTIC_LINES = 60


def _weighted_median(values, weights):
    order = np.argsort(values)
    v = np.asarray(values)[order]
    w = np.asarray(weights)[order]
    return float(v[np.searchsorted(np.cumsum(w), 0.5 * np.sum(w))])


def _span(points):
    if not points:
        return 0.0
    return float(max(points) - min(points))


def _line_features(gray, minimum_fraction=.035):
    h, w = gray.shape
    lsd = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD)
    raw = lsd.detect(gray)[0]
    if raw is None:
        return []
    found = []
    min_length = max(30.0, math.hypot(w, h) * minimum_fraction)
    for x1, y1, x2, y2 in raw.reshape(-1, 4):
        dx, dy = float(x2-x1), float(y2-y1)
        length = math.hypot(dx, dy)
        if length < min_length:
            continue
        # Modulo 180: all line orientation measurements are independent
        # of endpoint order.
        if dy < 0:
            x1, x2 = x2, x1
            y1, y2 = y2, y1
            dx, dy = -dx, -dy
        orientation = math.degrees(math.atan2(dy, dx))
        if orientation < 0:
            orientation += 180
        vertical_tilt = math.degrees(math.atan2(dx, dy)) if dy >= 0 else None
        found.append({
            "p": [float(x1/w), float(y1/h), float(x2/w), float(y2/h)],
            "angle_deg": float(orientation),
            "vertical_tilt_deg": float(vertical_tilt),
            "length": length,
            "mid_x": float((x1+x2)/(2*w)),
            "mid_y": float((y1+y2)/(2*h)),
        })
    return found


def _local_direct_verticals(gray, valid=None):
    """Additional pixel-measured LSD segments in overlapping width bands.

    Keep the global analysis unchanged. This pass only supplements the
    guide registry, with no inference of physical depth or semantic class.
    """
    h,w=gray.shape
    found=[]
    for band in range(5):
        lo=max(0,int((band/5-.06)*w))
        hi=min(w,int(((band+1)/5+.06)*w))
        tile=gray[:,lo:hi].copy()
        local=_line_features(tile,.045)
        for item in local:
            x,y,u,v=item["p"]
            x=(x*(hi-lo)+lo)/w;u=(u*(hi-lo)+lo)/w
            dx=(u-x)*w;dy=(v-y)*h
            if dy<.065*h or abs(dx)>math.tan(math.radians(12))*dy:continue
            if min(x,u)<.008 or max(x,u)>.992 or min(y,v)<.004 or max(y,v)>.996:continue
            mid=(x+u)/2
            if min(4,max(0,int(mid*5)))!=band:continue
            # Tile borders can also create false segments.
            if min(x,u)*w<lo+4 or max(x,u)*w>hi-4:continue
            if valid is not None:
                t=np.linspace(0,1,33)
                xx=np.clip(np.rint((x+t*(u-x))*w).astype(int),0,w-1)
                yy=np.clip(np.rint((y+t*(v-y))*h).astype(int),0,h-1)
                if not np.all(valid[yy,xx]):continue
            found.append({"p":[x,y,u,v],"angle_deg":math.degrees(math.atan2(dy,dx))%180,
                "vertical_tilt_deg":math.degrees(math.atan2(dx,dy)),
                "length":math.hypot(dx,dy),"mid_x":mid,"mid_y":(y+v)/2,
                "detector":"LOCAL_DIRECT_LSD"})
    return found


def _intersection(a, b):
    p, q = a["p"], b["p"]
    l1 = np.cross([p[0], p[1], 1.0], [p[2], p[3], 1.0])
    l2 = np.cross([q[0], q[1], 1.0], [q[2], q[3], 1.0])
    cross = np.cross(l1, l2)
    if abs(float(cross[2])) < 1e-6:
        return None
    x, y = float(cross[0]/cross[2]), float(cross[1]/cross[2])
    if not (math.isfinite(x) and math.isfinite(y)) or max(abs(x), abs(y)) > 100:
        return None
    return [round(x, 5), round(y, 5)]


def _vanishing_direction(lines):
    """Evidence only; do not return an arbitrary single-line 'vanishing point'."""
    if len(lines) < 4:
        return {"status": "INSUFFICIENT_LINES", "point": None, "support": 0}
    ordered = sorted(lines, key=lambda x: x["length"], reverse=True)[:18]
    candidates = []
    for i, a in enumerate(ordered):
        for b in ordered[i+1:]:
            delta = abs(a["angle_deg"] - b["angle_deg"])
            if min(delta, 180-delta) < 2.5:
                continue
            point = _intersection(a, b)
            if point is None:
                continue
            candidates.append(point)
    if not candidates:
        return {"status": "PARALLEL_OR_UNSTABLE", "point": None, "support": 0}
    xy = np.asarray(candidates)
    # Robust median of intersection hypotheses, but no geometric correction
    # without later physical camera-model verification.
    med = np.median(xy, axis=0)
    residual = np.linalg.norm(xy-med, axis=1)
    support = int(np.count_nonzero(residual < .16))
    ratio = support/max(1, len(xy))
    if support < 3 or ratio < .25:
        return {"status": "UNSTABLE", "point": None, "support": support}
    return {"status": "CANDIDATE", "point": [round(float(z), 5) for z in med],
            "support": support, "support_ratio": round(float(ratio), 4)}


def _vertical_tracks(items):
    # Consolidate repeated detections of the same physical edge across
    # exposure/scale/detector passes. Never count duplicates as new evidence.
    chosen=[]
    for item in sorted(items,key=lambda v:v["length"],reverse=True):
        x,y,u,v=item["p"]
        if abs(item["vertical_tilt_deg"])>18 or v-y<.10:continue
        slope=(u-x)/(v-y)
        center=x+slope*(.5-y)
        if any(abs(center-a)<.012 and abs(slope-b)<.025 for a,b,_ in chosen):continue
        chosen.append((center,slope,item))
    return [v for _,_,v in chosen]

def _rescue_verticals(rgb8,gray,initial,valid=None):
    h,w=gray.shape
    gray0=cv2.cvtColor(rgb8,cv2.COLOR_RGB2GRAY)
    # Exposure variations exist only in the analysis proxy. They help in
    # theatres, high contrast interiors, night streets and low-key scenes.
    dark=cv2.LUT(gray0,np.uint8(np.rint(255*(np.arange(256)/255.)**.48)))
    bright=cv2.LUT(gray0,np.uint8(np.rint(255*(np.arange(256)/255.)**1.65)))
    proxies=[gray,cv2.createCLAHE(clipLimit=3.,tileGridSize=(12,12)).apply(dark),bright]
    pool=list(initial)
    counts=[]
    for proxy in proxies:
        features=_line_features(proxy,.025)
        edges=cv2.Canny(proxy,35,100)
        if valid is not None:edges[valid==0]=0
        raw=cv2.HoughLinesP(edges,1,np.pi/1800,threshold=55,
            minLineLength=max(40,int(h*.12)),maxLineGap=max(6,int(h*.025)))
        if raw is not None:
            for x,y,u,v in raw.reshape(-1,4):
                if v<y:x,y,u,v=u,v,x,y
                dx,dy=float(u-x),float(v-y)
                if dy<h*.1:continue
                angle=math.degrees(math.atan2(dy,dx))%180
                if abs(angle-90)>18:continue
                features.append({"p":[float(x/w),float(y/h),float(u/w),float(v/h)],
                    "angle_deg":angle,"vertical_tilt_deg":math.degrees(math.atan2(dx,dy)),
                    "length":math.hypot(dx,dy),"mid_x":float((x+u)/(2*w)),"mid_y":float((y+v)/(2*h))})
        counts.append(len(features))
        pool.extend(features)
    if valid is not None:
        def inside(item):
            x,y,u,v=item["p"];t=np.linspace(0,1,33)
            xx=np.clip(np.rint((x+t*(u-x))*w).astype(int),0,w-1)
            yy=np.clip(np.rint((y+t*(v-y))*h).astype(int),0,h-1)
            return bool(np.all(valid[yy,xx]))
        pool=[item for item in pool if inside(item)]
    tracks=_vertical_tracks(pool)
    # Measure only distinct long tracks; require broad spatial agreement.
    if not tracks:return [],{"passes":3,"pass_line_counts":counts,"distinct_tracks":0,"accepted":False}
    weights=[min(v["length"],h*.7) for v in tracks]
    tilt=_weighted_median([v["vertical_tilt_deg"] for v in tracks],weights)
    agree=[v for v in tracks if abs(v["vertical_tilt_deg"]-tilt)<=1.1]
    span=_span([v["mid_x"] for v in agree])
    coverage=_span([y for v in agree for y in (v["p"][1],v["p"][3])])
    bins=len({min(4,int(v["mid_x"]*5)) for v in agree})
    support=len(agree)/len(tracks)
    accepted=len(agree)>=6 and span>=.30 and coverage>=.40 and bins>=3 and support>=.75
    return (agree if accepted else tracks),{"passes":3,"pass_line_counts":counts,
        "distinct_tracks":len(tracks),"consensus_tracks":len(agree),"consensus_ratio":round(support,4),
        "spatial_bins":bins,"candidate_tilt_deg":round(tilt,4),"accepted":bool(accepted)}

def analyze(rgb16, valid_mask=None, profile="STANDARD", include_local_guides=False):
    if profile not in ("STANDARD", "SHADOW_DETAIL", "LONG_STRUCTURAL_LINES"):
        raise ValueError("unsupported_geometry_analysis_profile")
    if not isinstance(rgb16, np.ndarray) or rgb16.ndim != 3 or rgb16.shape[2] != 3:
        raise ValueError("invalid_geometry_analysis_rgb")
    if rgb16.dtype not in (np.uint16, np.uint8):
        raise ValueError("unsupported_geometry_analysis_bit_depth")
    h, w = rgb16.shape[:2]
    if min(h, w) < 320 or h*w > 50_000_000:
        raise ValueError("invalid_geometry_analysis_dimensions")

    edge_limit = 2000 if profile == "LONG_STRUCTURAL_LINES" else MAX_EDGE
    scale = min(1., edge_limit / max(h, w))
    dst = cv2.resize(rgb16, (max(1, round(w*scale)), max(1, round(h*scale))),
                     interpolation=cv2.INTER_AREA) if scale < 1 else rgb16

    # Computer-vision proxy only: linear RAW can be visually almost black when
    # naively divided by 257. Build one deterministic global display transform
    # for line detection. It NEVER changes the source/TECH pixels.
    proxy_white = None
    white_percentile = 97.5 if profile == "SHADOW_DETAIL" else 99.5
    gamma = 1.0/2.2
    if dst.dtype == np.uint16:
        linear = np.clip(dst.astype(np.float32) / 65535.0, 0.0, 1.0)
        luminance = np.sum(linear * np.array([.2126,.7152,.0722],dtype=np.float32), axis=2)
        positive = luminance[luminance > 1.0/65535.0]
        proxy_white = float(np.percentile(positive, white_percentile)) if positive.size else 1.0
        proxy_white = max(proxy_white, 1.0/65535.0)
        display = np.clip(linear / proxy_white * .96, 0.0, 1.0)
        display = np.power(display, gamma)
        rgb8 = np.uint8(np.rint(display * 255.0))
    else:
        rgb8 = dst
    gray = cv2.cvtColor(rgb8, cv2.COLOR_RGB2GRAY)
    # Contrast normalization is analysis-only and keeps geometric positions fixed.
    if profile == "SHADOW_DETAIL":
        # Analysis proxy only: emphasize recorded low luminance detail.
        gray=cv2.LUT(gray,np.uint8(np.rint(255*(np.arange(256)/255.)**.65)))
        gray=cv2.createCLAHE(clipLimit=3.,tileGridSize=(12,12)).apply(gray)
        detected=_line_features(gray,.025)
    elif profile == "LONG_STRUCTURAL_LINES":
        # Reject short, noisy edges; use larger structural support and light
        # smoothing without changing any coordinates or master pixels.
        gray=cv2.GaussianBlur(gray,(3,3),.65)
        gray=cv2.createCLAHE(clipLimit=1.5,tileGridSize=(6,6)).apply(gray)
        detected=_line_features(gray,.055)
    else:
        gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8,8)).apply(gray)
        detected = _line_features(gray)
    mask=None
    if valid_mask is not None:
        if valid_mask.shape!=(h,w):
            raise ValueError("geometry_valid_mask_size_mismatch")
        # Exclude artificial canvas boundaries and lines crossing blank areas.
        mask=cv2.resize(valid_mask.astype(np.uint8),(gray.shape[1],gray.shape[0]),interpolation=cv2.INTER_AREA)
        mask=cv2.erode((mask>=1).astype(np.uint8),np.ones((9,9),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0)
        def original_line(item):
            x,y,u,v=item["p"]
            t=np.linspace(0,1,33)
            xx=np.clip(np.rint((x+t*(u-x))*gray.shape[1]).astype(int),0,gray.shape[1]-1)
            yy=np.clip(np.rint((y+t*(v-y))*gray.shape[0]).astype(int),0,gray.shape[0]-1)
            return bool(np.all(mask[yy,xx]))
        detected=[item for item in detected if original_line(item)]
        # LSD can fragment long facade courses at window/column intersections
        # after a full-extent down-fit. Recover independently measured long
        # near-horizontal edges from the valid image interior, never padding.
        usable=[v for v in detected if min(v["angle_deg"],180-v["angle_deg"])<=3.0 and abs(v["p"][2]-v["p"][0])>=.075]
        if len(usable)<8:
            edges=cv2.Canny(gray,50,130)
            edges[mask==0]=0
            raw=cv2.HoughLinesP(edges,1,np.pi/1800,threshold=55,
                minLineLength=max(40,int(gray.shape[1]*.09)),maxLineGap=max(8,int(gray.shape[1]*.018)))
            if raw is not None:
                hh,ww=gray.shape
                for x,y,u,v in raw.reshape(-1,4):
                    if v<y:x,y,u,v=u,v,x,y
                    dx,dy=float(u-x),float(v-y)
                    angle=math.degrees(math.atan2(dy,dx))%180
                    if min(angle,180-angle)>3.:continue
                    item={"p":[float(x/ww),float(y/hh),float(u/ww),float(v/hh)],
                          "angle_deg":angle,"vertical_tilt_deg":math.degrees(math.atan2(dx,dy)),
                          "length":math.hypot(dx,dy),"mid_x":float((x+u)/(2*ww)),"mid_y":float((y+v)/(2*hh))}
                    if original_line(item):detected.append(item)
    # Spatially distributed verticals, never a single facade/window edge.
    verts = [v for v in detected if abs(v["vertical_tilt_deg"]) <= 12 and
             abs(v["p"][3]-v["p"][1]) >= .045]
    horizontal = [v for v in detected if
                  min(abs(v["angle_deg"]), abs(180-v["angle_deg"])) <= 38 and
                  abs(v["p"][2]-v["p"][0]) >= .035]
    direct_tracks=_vertical_tracks(verts)
    primary_tracks=direct_tracks
    local_direct=_local_direct_verticals(gray,mask) if include_local_guides else []
    primary_weights=[v["length"] for v in verts]
    primary_tilt=_weighted_median([v["vertical_tilt_deg"] for v in verts],primary_weights) if verts else None
    primary_mad=_weighted_median([abs(v["vertical_tilt_deg"]-primary_tilt) for v in verts],primary_weights) if verts else None
    primary_span=_span([v["mid_x"] for v in verts])
    primary_yspan=_span([y for v in verts for y in (v["p"][1],v["p"][3])])
    primary_reliable=len(verts)>=6 and primary_mad is not None and primary_mad<=1.1 and primary_span>=.22 and primary_yspan>=.13
    ensemble={"policy":"MULTI_EXPOSURE_DISTINCT_TRACKS_V1","primary_tracks":len(primary_tracks),
        "used":False,"accepted":False,"passes":0}
    rescue=[]
    # Preserve the established detector on well-supported architectural grids.
    # Otherwise collect extra evidence, without assuming the scene is a facade.
    if profile != "LONG_STRUCTURAL_LINES" and (len(primary_tracks)<6 or primary_span<.30 or primary_mad is None or primary_mad>1.1):
        rescue,extra=_rescue_verticals(rgb8,gray,detected,mask)
        ensemble.update(extra)
        if extra.get("accepted") and not primary_reliable:
            verts=rescue
            ensemble["used"]=True
    vertical_len = [v["length"] for v in verts]
    tilt = _weighted_median([v["vertical_tilt_deg"] for v in verts], vertical_len) if verts else None
    mad = _weighted_median([abs(v["vertical_tilt_deg"]-tilt) for v in verts], vertical_len) if verts else None
    xspan = _span([v["mid_x"] for v in verts])
    # Full-length architectural columns share the same midpoint: use vertical
    # endpoint *coverage*, not midpoint spread, to avoid a false HOLD.
    yspan = _span([y for v in verts for y in (v["p"][1],v["p"][3])])

    # Plausible global roll (not camera pitch or per-facade projective warp).
    reliable = bool(len(verts) >= 6 and mad <= 1.1 and xspan >= .22 and yspan >= .13)
    roll_candidate = (-tilt if reliable and .55 <= abs(tilt) <= 5.0 else None)
    if reliable and abs(tilt) < .55:
        vertical_status = "NO_CHANGE_NEEDED"
    elif roll_candidate is not None:
        vertical_status = "CANDIDATE_FOR_VALIDATION"
    else:
        vertical_status = "HOLD"

    left = [x for x in horizontal if 6 < x["angle_deg"] < 38]
    right = [x for x in horizontal if 142 < x["angle_deg"] < 174]
    flat = [x for x in horizontal if x not in left and x not in right]
    # Conservative intent classification; no model is allowed to force FRONT.
    if reliable and len(left) >= 4 and len(right) >= 4:
        intent = "ANGLE"
        intent_reason = "two_horizontal_line_families"
    elif reliable and len(flat) >= 4 and len(horizontal) >= 6:
        intent = "FRONT_CANDIDATE"
        intent_reason = "dominant_horizontal_lines"
    else:
        intent = "UNKNOWN"
        intent_reason = "insufficient_multiplane_evidence"

    if ensemble['used']:
        intent='UNKNOWN'
        intent_reason='vertical_consensus_only_preserve_depth'
    confidence = 0.
    if verts:
        density = min(1., len(verts)/12)
        spread = min(1., xspan/.4)*min(1., yspan/.22)
        coherence = max(0., 1-min(1., (mad or 0)/2.))
        confidence = float(round(.40*density+.30*spread+.30*coherence, 4))
    if ensemble['used'] and reliable:
        confidence=max(confidence,.90)
    if not reliable:
        confidence = min(confidence, .69)

    sorted_lines = sorted(detected, key=lambda v: v["length"], reverse=True)
    # Keep both families independently: long horizontal lines must never crowd out vertical evidence.
    def diagnostic(items):
        return [{"xyxy_norm":[round(float(x),5) for x in item["p"]],
                 "orientation_deg":round(item["angle_deg"],3)} for item in sorted(items,key=lambda v:v["length"],reverse=True)[:60]]
    # Direct pixel segments, separated from Hough/rescue extrapolations.
    # Retain short, measured vertical sections across the width, not just
    # longest detections concentrated on one edge of the frame.
    def direct_diagnostic(items):
        bins=[[] for _ in range(5)]
        for item in sorted(items,key=lambda v:(-v["length"],v["p"])):
            x,y,u,v=item["p"]
            if min(x,u)<.008 or max(x,u)>.992 or min(y,v)<.004 or max(y,v)>.996:
                continue
            bins[min(4,max(0,int(item["mid_x"]*5)))].append(item)
        chosen=[group[i] for i in range(24) for group in bins if len(group)>i]
        return [{"xyxy_norm":[round(float(x),7) for x in item["p"]],
                 "orientation_deg":round(item["angle_deg"],3),
                 "detector":item.get("detector","DIRECT_LSD")} for item in chosen]
    # Keep a separate spatially stratified near-horizontal family for frontal
    # QA. The 60 longest lines can concentrate on a single portion of a grid.
    # Limit duplicates within each cell before the global evidence cap.
    def frontal_diagnostic(items):
        cells={}
        for item in sorted(items,key=lambda v:v["length"],reverse=True):
            if min(item["angle_deg"],180-item["angle_deg"])>3.0:
                continue
            if abs(item["p"][2]-item["p"][0])<.075:
                continue
            cell=(min(7,int(item["mid_x"]*8)),min(7,int(item["mid_y"]*8)))
            group=cells.setdefault(cell,[])
            if len(group)<3:group.append(item)
        chosen=[group[i] for i in range(3) for group in cells.values() if len(group)>i][:120]
        return [{"xyxy_norm":[round(float(x),5) for x in item["p"]],
                 "orientation_deg":round(item["angle_deg"],3)} for item in chosen]
    frontal_h=[v for v in horizontal if min(v["angle_deg"],180-v["angle_deg"])<=6]
    htilts=[v["angle_deg"] if v["angle_deg"]<=90 else v["angle_deg"]-180 for v in frontal_h]
    ht=_weighted_median(htilts,[v["length"] for v in frontal_h]) if frontal_h else None
    hmad=_weighted_median([abs(v-ht) for v in htilts],[v["length"] for v in frontal_h]) if frontal_h else None
    vp = _vanishing_direction(horizontal)
    return {
      "schema": 1, "engine": VERSION,
      "status": "OBSERVATION_ONLY",
      "pixels_corrected": False, "automatic_correction_applied": False,
      "source_dimensions": [w, h],
      "analysis_dimensions": [gray.shape[1], gray.shape[0]],
      "analysis_proxy": {
        "type": "GLOBAL_PERCENTILE_GAMMA_CLAHE_GEOMETRY_ONLY" if rgb16.dtype == np.uint16 else "CLAHE_GEOMETRY_ONLY",
        "source_pixels_modified": False,
        "profile":profile,
        "white_percentile": white_percentile if rgb16.dtype == np.uint16 else None,
        "white_linear_value": round(proxy_white, 7) if proxy_white is not None else None,
        "gamma": round(1.0/2.2, 7) if rgb16.dtype == np.uint16 else None,
      },
      "evidence_ensemble":ensemble,
      "vertical_track_count":len(_vertical_tracks(verts)),
      "primary_vertical_tracks":diagnostic(_vertical_tracks(verts)),
      "direct_vertical_tracks":direct_diagnostic(direct_tracks),
      "local_direct_vertical_tracks":direct_diagnostic(local_direct),
      "local_direct_vertical_track_count":len(local_direct),
      "direct_vertical_track_count":len(direct_tracks),
      "vertical_p90_abs_deg":round(float(np.percentile([abs(v["vertical_tilt_deg"]) for v in verts],90)),4) if verts else None,
      "vertical_candidate_lines":diagnostic(_vertical_tracks(verts+rescue)),
      "detected_line_count": len(detected),
      "vertical_inlier_count": len(verts),
      "horizontal_line_count": len(horizontal),
      "verticals": {
        "status": vertical_status,
        "median_tilt_deg": round(float(tilt), 4) if tilt is not None else None,
        "weighted_mad_deg": round(float(mad), 4) if mad is not None else None,
        "spatial_x_span": round(xspan, 4),
        "spatial_y_span": round(yspan, 4),
        "candidate_roll_correction_deg": round(float(roll_candidate), 4) if roll_candidate is not None else None,
      },
      "scene": {"intent": intent, "reason": intent_reason,
                "confidence": confidence, "not_approved_for_transform": True},
      "vanishing_point": vp,
      "axis_diagnostic_lines":{"vertical":diagnostic(verts),"horizontal":diagnostic(horizontal)},
      "frontal_horizontal_lines":frontal_diagnostic(horizontal),
      "horizontals":{"median_tilt_deg":round(ht,4) if ht is not None else None,"weighted_mad_deg":round(hmad,4) if hmad is not None else None,"line_count":len(frontal_h),"spatial_y_span":round(_span([v["mid_y"] for v in frontal_h]),4),"spatial_x_span":round(_span([x for v in frontal_h for x in (v["p"][0],v["p"][2])]),4)},
      "diagnostic_lines": [
        {"xyxy_norm": [round(float(x), 5) for x in v["p"]],
         "orientation_deg": round(v["angle_deg"], 3)}
        for v in sorted_lines[:MAX_DIAGNOSTIC_LINES]
      ],
      "lens_status": "UNCALIBRATED",
      "crop_status": "NOT_PERFORMED",
      "HDR_applied": False,
      "human_visual_QA": "PENDING",
      "hold_reason": None if reliable else "INSUFFICIENT_RELIABLE_DISTRIBUTED_VERTICALS",
      "next_stage": "CAMERA_GEOMETRY_SOLVER_PENDING",
    }
