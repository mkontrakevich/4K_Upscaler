"""Post-optics fixed guide ledger and physical vertical-camera solver.

All source evidence is retained. A geometric consensus is not semantic
classification. Reject unsupported geometry rather than forcing furniture,
reflections or depth lines to be upright.
"""
from __future__ import annotations
import hashlib
import json
import math
import cv2
import numpy as np

POLICY="FIXED_GEOMETRY_GUIDES_V1"
PROFILES=("STANDARD","SHADOW_DETAIL","LONG_STRUCTURAL_LINES")
TARGET=90.
SUPPORT_TOLERANCE=.85
MAX_MEDIAN=.45
MAX_P90=1.05
MAX_RESIDUAL=1.2


def _metrics(values):
    a=np.asarray(values,float)
    if not len(a):return None
    return {"count":len(a),"median_deg":float(np.median(a)),"p90_deg":float(np.quantile(a,.9)),
            "max_deg":float(np.max(a))}


def _project(p,H):
    p=np.asarray(p,dtype=np.float64)
    return cv2.perspectiveTransform(p.reshape(-1,1,2),np.asarray(H,float)).reshape(p.shape)


def _angles(p):
    d=np.asarray(p)[:,1]-np.asarray(p)[:,0]
    return np.degrees(np.arctan2(np.abs(d[:,0]),np.abs(d[:,1])))


def _band(p,w):
    return min(4,max(0,int(5*float(p[:,0].mean())/w)))


def _signature(p,w,h):
    d=p[1]-p[0]
    slope=d[0]/d[1]
    return (p[0,0]+slope*(.5*h-p[0,1]))/w,float(slope)


def _same_edge(p,q,w,h):
    # Overlap plus offset and orientation: don't collapse unrelated parallel
    # physical edges or count repeated observations as independent guides.
    a,b=_signature(p,w,h);c,d=_signature(q,w,h)
    overlap=max(0.,min(p[1,1],q[1,1])-max(p[0,1],q[0,1]))
    return abs(a-c)<.006 and abs(b-d)<.016 and overlap>=.35*min(p[1,1]-p[0,1],q[1,1]-q[0,1])


def _source_edge_strength(rgb16,guides,w,h):
    """Measure edge contrast on the unchanged optical raster, not on a fit."""
    scale=min(1.,1800/max(w,h))
    ww,hh=round(w*scale),round(h*scale)
    small=cv2.resize(rgb16,(ww,hh),interpolation=cv2.INTER_AREA)
    gray=cv2.cvtColor(small,cv2.COLOR_RGB2GRAY).astype(np.float32)
    white=max(float(np.percentile(gray,99.5)),1.)
    gray=np.sqrt(np.clip(gray/white,0,1))
    for guide in guides:
        p=np.asarray(guide["xyxy_norm"],float).reshape(2,2)*[ww,hh]
        d=p[1]-p[0];u=d/max(np.linalg.norm(d),1e-9);normal=np.array([-u[1],u[0]])
        samples=p[0]+np.linspace(.08,.92,32)[:,None]*d
        a=samples-2*normal;b=samples+2*normal
        def values(v):
            return cv2.remap(gray,v[:,0].astype(np.float32).reshape(1,-1),
                v[:,1].astype(np.float32).reshape(1,-1),cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REPLICATE).ravel()
        strength=np.abs(values(a)-values(b))
        guide["source_edge_contrast"]=round(float(np.median(strength)),6)


def build_registry(observations,w,h,rgb16=None):
    """Freeze the source-only population before selecting any transform."""
    candidates=[]
    for profile in PROFILES:
        obs=observations.get(profile) or {}
        direct=obs.get("direct_vertical_tracks")
        # Old synthetic/explicit input is kept compatible, but live analysis
        # never promotes an extrapolated rescue segment to a measured guide.
        pool=(direct+list(obs.get("local_direct_vertical_tracks") or [])) if direct is not None else (obs.get("primary_vertical_tracks") or obs.get("vertical_candidate_lines") or [])
        for item in pool:
            p=np.asarray(item.get("xyxy_norm",[]),float)
            if p.shape!=(4,) or not np.all(np.isfinite(p)) or np.any(p<0) or np.any(p>1):continue
            p=p.reshape(2,2)*[w,h]
            if p[1,1]<p[0,1]:p=p[::-1]
            d=p[1]-p[0]
            # Short local pixel segments are evidence proposals, not automatic
            # approval. Cross-profile corroboration and every existing angular,
            # spatial and output QA gate remain mandatory.
            minimum=.065 if item.get("detector")=="LOCAL_DIRECT_LSD" else .10
            if d[1]<minimum*h or abs(d[0])>math.tan(math.radians(18))*d[1]:continue
            if np.min(p[:,0])<.008*w or np.max(p[:,0])>.992*w or p[0,1]<.004*h or p[1,1]>.996*h:continue
            candidates.append((profile,p))
    candidates.sort(key=lambda t:(-round(float(t[1][1,1]-t[1][0,1]),5),t[0],*t[1].ravel()))
    groups=[]
    for profile,p in candidates:
        matches=[g for g in groups if _same_edge(g["p"],p,w,h)]
        if matches:
            g=matches[0];g["observations"].append((profile,p))
        else:
            groups.append({"p":p,"observations":[(profile,p)]})
    guides=[]
    for g in groups:
        p=g["p"]
        profiles=sorted(set(pr for pr,_ in g["observations"]))
        normalized=np.round(p/[w,h],7).ravel().tolist()
        # The selection of corroborated, long guides is source-only and
        # independent of the residual of any fitted transformation.
        corroborated=len(profiles)>=2
        guides.append({"id":hashlib.sha256(json.dumps(normalized,separators=(",",":")).encode()).hexdigest()[:16],
            "xyxy_norm":normalized,"profiles":profiles,"observations":len(g["observations"]),
            "band":_band(p,w),"length_fraction":float((p[1,1]-p[0,1])/h),
            "classification":"CORROBORATED_VERTICAL_CANDIDATE" if corroborated else "UNCLASSIFIED",
            "semantic_verified":False,"before_deg":float(_angles(p[None])[0])})
    guides.sort(key=lambda g:(g["band"],g["xyxy_norm"],g["id"]))
    # Preserve the non-direct proposals in a separate ledger. They may help
    # diagnose missed structure, but are not independent measured line segments.
    proposals=[{"profile":profile,"xyxy_norm":item.get("xyxy_norm"),
                "classification":"UNVERIFIED_RESCUE_OR_CANDIDATE"}
               for profile in PROFILES if "direct_vertical_tracks" in (observations.get(profile) or {})
               for item in (observations.get(profile) or {}).get("vertical_candidate_lines",[])]
    if rgb16 is not None:_source_edge_strength(rgb16,guides,w,h)
    canonical=json.dumps(guides,sort_keys=True,separators=(",",":"))
    return {"policy":POLICY,"coordinate_basis":"POST_OPTICS_PRE_WARP","target_orientation_deg":TARGET,
        "native_dimensions":[w,h],"registry_sha256":hashlib.sha256(canonical.encode()).hexdigest(),
        "guides":guides,"source_only":True,"semantic_classification":"UNVERIFIED",
        "profiles":list(PROFILES),"count":len(guides),"unverified_proposals":proposals,
        "selection_policy":"DIRECT_LSD_INTERIOR_SEGMENTS_GLOBAL_AND_LOCAL_SPATIALLY_STRATIFIED",
        "foreground_semantic_policy":"CLEAR_STRUCTURAL_VERTICALS_DEPTH_INDEPENDENT_UNVERIFIED",
        "pair_policy":"SOURCE_CLARITY_LENGTH_REPEATABILITY_AND_SEPARATION_V1"}


def _camera_matrix(w,h,focal):
    f=math.hypot(w,h)*focal/math.hypot(36,24)
    return np.array([[f,0,(w-1)/2],[0,f,(h-1)/2],[0,0,1.]],float)


def _rotation(g,K):
    if g[1]<0:g=-g
    pitch=math.atan2(-g[2],g[1])
    roll=math.atan2(g[0],math.hypot(g[1],g[2]))
    if abs(math.degrees(pitch))>12 or abs(math.degrees(roll))>6:return None
    cp,sp=math.cos(pitch),math.sin(pitch);cr,sr=math.cos(roll),math.sin(roll)
    R=np.array([[cr,-sr,0],[sr,cr,0],[0,0,1.]])@np.array([[1.,0,0],[0,cp,-sp],[0,sp,cp]])
    return K@R@np.linalg.inv(K),[math.degrees(pitch),math.degrees(roll)]


def _normals(p,K):
    rays=np.concatenate([p,np.ones(p.shape[:2]+(1,))],axis=2)@np.linalg.inv(K).T
    n=np.cross(rays[:,0],rays[:,1])
    return n/np.maximum(np.linalg.norm(n,axis=1)[:,None],1e-12)


def _fit(p,bands,K):
    """Deterministic pair hypotheses, robust fit of one gravity direction."""
    n=_normals(p,K)
    best=None
    for i in range(len(p)):
        for j in range(i+1,len(p)):
            if bands[i]==bands[j]:continue
            g=np.cross(n[i],n[j]);mag=np.linalg.norm(g)
            if mag<1e-9:continue
            trial=_rotation(g/mag,K)
            if trial is None:continue
            H,_=trial
            error=_angles(_project(p,H));keep=error<=SUPPORT_TOLERANCE
            bins=len(set(bands[keep]))
            if int(keep.sum())<6 or bins<3:continue
            score=(bins,int(keep.sum()),-float(np.median(error[keep])),-float(np.quantile(error[keep],.9)))
            if best is None or score>best[0]:best=(score,keep,trial)
    if best is None:return None
    _,keep,trial=best
    # Equal weight per physical guide, after duplicate consolidation.
    _,_,vt=np.linalg.svd(n[keep],full_matrices=False)
    refined=_rotation(vt[-1],K)
    if refined is not None:
        old=_angles(_project(p,trial[0]));new=_angles(_project(p,refined[0]))
        if np.sum(new<=SUPPORT_TOLERANCE)>=np.sum(old<=SUPPORT_TOLERANCE) and np.median(new)<=np.median(old)+.05:
            trial=refined
    return trial


def _primary_pair(p,guides,eligible,K,w,h):
    """Select two distinct, well-separated measured edges using source evidence.

    No residual or downstream approval is used to rank pairs. Two guides
    estimate a camera direction; other guides independently check it.
    """
    normals=_normals(p,K)
    quality=[]
    for guide in guides:
        # Contrast is measured when the actual raster is available.
        contrast=guide.get("source_edge_contrast")
        clarity=1. if contrast is None else .25+.75*min(1.,max(0.,float(contrast))/.12)
        quality.append(float(guide["length_fraction"])*clarity*(1+.2*(len(guide["profiles"])-1)))
    best=None
    for i in range(len(p)):
        if not eligible[i]:continue
        for j in range(i+1,len(p)):
            if not eligible[j]:continue
            # Different x locations, not repeated fragments of one edge.
            baseline=abs(_signature(p[i],w,h)[0]-_signature(p[j],w,h)[0])
            if baseline<.15 or _same_edge(p[i],p[j],w,h):continue
            gravity=np.cross(normals[i],normals[j]);mag=np.linalg.norm(gravity)
            if mag<1e-9:continue
            gravity/=mag
            if gravity[1]<0:gravity=-gravity
            trial=_rotation(gravity,K)
            if trial is None:continue
            # Prefer two individually strong edges and good lateral separation.
            score=(min(quality[i],quality[j])*min(baseline/.35,1.),
                   quality[i]+quality[j],baseline,-i,-j)
            if best is None or score>best[0]:best=(score,i,j,gravity,trial)
    if best is None:return None,None
    _,i,j,gravity,trial=best
    vp=K@gravity
    direction="PARALLEL_ROLL" if abs(gravity[2])<1e-6 else "FINITE_VERTICAL_VANISHING_POINT"
    pair={"ids":[guides[i]["id"],guides[j]["id"]],"indices":[i,j],
        "source_quality":[quality[i],quality[j]],"direction":direction,
        "vanishing_point_norm":(vp[:2]/vp[2]/[w,h]).tolist() if abs(vp[2])>1e-6 else None,
        "vanishing_direction_homogeneous":(vp/np.linalg.norm(vp)).tolist(),
        "selection_policy":"SOURCE_CLARITY_LENGTH_REPEATABILITY_AND_SEPARATION_V1",
        "target_orientation_deg":TARGET}
    return trial,pair


def solve_registry(registry,focal_35mm):
    w,h=registry["native_dimensions"]
    evidence={"policy":POLICY,"status":"HOLD","registry_sha256":registry["registry_sha256"],
        "target_orientation_deg":TARGET,"calibration":"APPROXIMATE_EXIF_35MM_EQUIVALENT_DIAGONAL",
        "semantic_classification":"UNVERIFIED","guide_count":registry["count"]}
    if not isinstance(focal_35mm,(float,int)) or not 10<=focal_35mm<=100:
        return None,{**evidence,"reason":"FOCAL_LENGTH_UNAVAILABLE"}
    guides=registry["guides"]
    p=np.asarray([g["xyxy_norm"] for g in guides],float).reshape(-1,2,2)*[w,h]
    bands=np.asarray([g["band"] for g in guides])
    reliable=np.asarray([g["classification"]=="CORROBORATED_VERTICAL_CANDIDATE" for g in guides],bool)
    evidence["corroborated_count"]=int(reliable.sum())
    distributed=bool(reliable.sum()>=8 and len(set(bands[reliable]))>=3
        and np.ptp(p[reliable].mean(axis=1)[:,0])>=.35*w)
    K=_camera_matrix(w,h,focal_35mm)
    trial,pair=_primary_pair(p,guides,reliable,K,w,h)
    fit_basis="CORROBORATED"
    if trial is None:
        # Two measured but uncorroborated edges may propose a diagnostic only.
        fit_basis="ALL_DIRECT_DIAGNOSTIC"
        trial,pair=_primary_pair(p,guides,np.ones(len(p),bool),K,w,h)
    if trial is None:return None,{**evidence,"reason":"NO_DISTINCT_RELIABLE_PRIMARY_PAIR"}
    evidence["fit_basis"]=fit_basis
    evidence["primary_pair"]=pair
    evidence["distributed_corroboration"]=distributed
    H,rotation=trial
    before=_angles(p);after=_angles(_project(p,H))
    # Fit without one width band, then measure that held-out band.
    # This is not a semantic oracle, but guards against fitting only one side.
    held=[]
    for b in sorted(set(bands[reliable])):
        train=reliable&(bands!=b);test=reliable&(bands==b)
        holdout=_fit(p[train],bands[train],K) if train.sum()>=6 and len(set(bands[train]))>=3 else None
        m=_metrics(_angles(_project(p[test],holdout[0]))) if holdout is not None else None
        held.append({"band":int(b),"count":int(test.sum()),"metrics":m,"status":"PASS" if m and m["max_deg"]<=MAX_RESIDUAL and m["p90_deg"]<=MAX_P90 else "UNVERIFIED" if m is None else "HOLD"})
    support=reliable.copy();support[pair["indices"]]=False
    support_metrics=_metrics(after[support])
    strong=_metrics(after[reliable]);all_before=_metrics(before);all_after=_metrics(after)
    evidence.update({"status":"MODEL_PROPOSED","focal_35mm":float(focal_35mm),
        "rotation_pitch_roll_deg":rotation,"intrinsics":K.tolist(),"model_homography":H.tolist(),
        "source_metrics":all_before,"projected_metrics":all_after,
        "corroborated_projected_metrics":strong,"holdout_bands":held,
        "independent_support_metrics":support_metrics,
        "independent_support_ids":[guides[i]["id"] for i in np.flatnonzero(support)],
        "projected_guides":[{"id":g["id"],"residual_deg":float(e),"model_agreement":bool(e<=SUPPORT_TOLERANCE)} for g,e in zip(guides,after)]})
    # No classification by outcome: all corroborated guides remain mandatory;
    # every unclassified guide stays in the all-population tail check.
    passed=(fit_basis=="CORROBORATED" and distributed and support_metrics is not None and support_metrics["count"]>=6
        and support_metrics["median_deg"]<=MAX_MEDIAN and support_metrics["p90_deg"]<=MAX_P90 and support_metrics["max_deg"]<=MAX_RESIDUAL
        and strong is not None and strong["median_deg"]<=MAX_MEDIAN and strong["p90_deg"]<=MAX_P90 and strong["max_deg"]<=MAX_RESIDUAL
        and all_after["p90_deg"]<=all_before["p90_deg"]+.15 and all_after["median_deg"]<=all_before["median_deg"]*.70
        and sum(v["status"]=="PASS" for v in held)>=3 and not any(v["status"]=="HOLD" for v in held))
    evidence["model_gate"]="PASS" if passed else "HOLD"
    return H,evidence


def _canvas(H,w,h):
    corners=np.array([[[0.,0.],[w-1.,0.],[w-1.,h-1.],[0.,h-1.]]],float)
    den=corners[0]@H[2,:2]+H[2,2]
    if np.min(np.abs(den))<1e-6 or np.min(den)*np.max(den)<=0:return None
    q=_project(corners,H)[0];lo=q.min(0);hi=q.max(0);span=hi-lo
    if not np.all(np.isfinite(q)) or np.any(span<=0):return None
    s=min((w-5)/span[0],(h-5)/span[1],1.)
    if s<.65:return None
    shift=(np.array([w-1,h-1])-(lo+hi)*s)/2
    M=np.array([[s,0,shift[0]],[0,s,shift[1]],[0,0,1.]])@H
    q=_project(corners,M)[0]
    drift=float(np.max(np.linalg.norm(q-corners[0],axis=1))/math.hypot(w,h))
    if drift>.19 or np.any(q<0) or np.any(q>=[w,h]):return None
    return M,q,drift,float(s)


def measure_output(image,mask,registry,H,white=None):
    """Redetect real output lines, match by overlap without targeting 90°."""
    h,w=image.shape[:2];s=min(1.,1800/max(w,h));ww,hh=round(w*s),round(h*s)
    small=cv2.resize(image,(ww,hh),interpolation=cv2.INTER_AREA)
    valid=cv2.resize(mask,(ww,hh),interpolation=cv2.INTER_AREA)
    valid=cv2.erode((valid==1).astype(np.uint8),np.ones((7,7),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0)
    if white is None:
        values=small[valid>0];white=max(float(np.percentile(values,99.5)) if values.size else 1.,1.)
    display=np.uint8(np.rint(np.clip(small.astype(np.float32)/white*.96,0,1)**(1/2.2)*255))
    gray=cv2.cvtColor(display,cv2.COLOR_RGB2GRAY)
    proxies=[cv2.createCLAHE(clipLimit=2.,tileGridSize=(8,8)).apply(gray),
             cv2.createCLAHE(clipLimit=3.,tileGridSize=(12,12)).apply(gray)]
    found=[]
    for proxy in proxies:
        raw=cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(proxy)[0]
        if raw is not None:
            for v in raw.reshape(-1,2,2).astype(float):
                if v[1,1]<v[0,1]:v=v[::-1]
                if v[1,1]-v[0,1]<.035*hh:continue
                samples=np.rint(np.linspace(v[0],v[1],17)).astype(int)
                if np.any(samples<0) or np.any(samples>=[ww,hh]) or not np.all(valid[samples[:,1],samples[:,0]]):continue
                if any(_same_edge(v,q,ww,hh) for q in found):continue
                found.append(v)
    used=set();results=[]
    # Give the frozen, corroborated guides priority when claiming a unique
    # redetected edge. Noncorroborated candidates cannot steal their matches.
    for g in sorted(registry["guides"],key=lambda x:(x["classification"]!="CORROBORATED_VERTICAL_CANDIDATE",x["id"])):
        p=np.asarray(g["xyxy_norm"],float).reshape(2,2)*[w,h]
        q=_project(p[None],H)[0]*[ww/w,hh/h]
        d=q[1]-q[0];length=np.linalg.norm(d)
        if length<1e-9:continue
        u=d/length;normal=np.array([-u[1],u[0]])
        options=[]
        for i,v in enumerate(found):
            if i in used:continue
            z=v-q[0];along=z@u;offset=np.abs(z@normal)
            overlap=max(0.,min(along.max(),length)-max(along.min(),0.))
            if overlap<.45*length or offset.max()>4:continue
            options.append((float(offset.mean()+.8*(1-min(overlap/length,1))),i,v))
        record={"id":g["id"],"band":g["band"],"before_deg":g["before_deg"],
                "classification":g["classification"],"target_deg":TARGET,"redetected":False}
        if options:
            _,i,v=min(options,key=lambda o:(o[0],o[1]));used.add(i)
            record.update(redetected=True,residual_deg=float(_angles(v[None])[0]),
                          xyxy_norm=(v/[ww,hh]).ravel().tolist())
        results.append(record)
    strong=[r for r in results if r["classification"]=="CORROBORATED_VERTICAL_CANDIDATE"]
    measured=[r for r in results if r["redetected"]];strong_measured=[r for r in strong if r["redetected"]]
    all_before=_metrics([r["before_deg"] for r in measured]);all_after=_metrics([r["residual_deg"] for r in measured])
    strong_after=_metrics([r["residual_deg"] for r in strong_measured])
    bands=[]
    for b in sorted(set(r["band"] for r in strong)):
        group=[r for r in strong if r["band"]==b];m=[r["residual_deg"] for r in group if r["redetected"]]
        metric=_metrics(m)
        bands.append({"band":b,"count":len(group),"measured_count":len(m),"metrics":metric,
            "status":"PASS" if len(m)==len(group) and metric["max_deg"]<=MAX_RESIDUAL and metric["median_deg"]<=MAX_MEDIAN else "HOLD"})
    passed=bool(strong_after and len(strong_measured)==len(strong) and len(strong)>=8 and len(bands)>=3
        and all(b["status"]=="PASS" for b in bands) and strong_after["median_deg"]<=MAX_MEDIAN
        and strong_after["p90_deg"]<=MAX_P90 and strong_after["max_deg"]<=MAX_RESIDUAL
        and len(measured)>=.80*len(results) and all_before and all_after
        and all_after["p90_deg"]<=all_before["p90_deg"]+.15 and all_after["median_deg"]<=all_before["median_deg"]*.70)
    return {"status":"PASS" if passed else "HOLD","method":"INDEPENDENT_OUTPUT_LSD_SPATIAL_MATCH",
        "source_registry_sha256":registry["registry_sha256"],"measurements":results,
        "all_before":all_before,"all_after":all_after,"corroborated_after":strong_after,"bands":bands,
        "redetected_count":len(measured),"missing_ids":[r["id"] for r in results if not r["redetected"]]}


def apply(rgb16,registry,focal_35mm):
    """One full-resolution warp from post-optics pixels; return diagnostic on HOLD."""
    h,w=rgb16.shape[:2]
    H,fit=solve_registry(registry,focal_35mm)
    proof={"schema":1,"engine":"GUIDE_CAMERA_ROTATION_V1","status":"HOLD",
        "geometry_transform":"IDENTITY","operations":[],"HDR_applied":False,"generative_processing":False,
        "horizontal_depth_preserved_by_design":True,"facade_frontality_changed":False,
        "human_visual_QA":"PENDING","guide_policy":POLICY,"guide_registry_sha256":registry["registry_sha256"],
        "guide_fit":fit,"reason":fit.get("reason")}
    if H is None:return None,proof
    canvas=_canvas(H,w,h)
    if canvas is None:return None,{**proof,"reason":"GUIDE_FULL_EXTENT_CANVAS_LIMIT"}
    M,q,drift,scale=canvas
    mask=cv2.warpPerspective(np.ones((h,w),np.uint8),M,(w,h),flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=0)
    blank=round(1-float(mask.mean()),8)
    if blank>.45:return None,{**proof,"reason":"GUIDE_FULL_EXTENT_BACKGROUND_LIMIT"}
    candidate=cv2.warpPerspective(rgb16,M,(w,h),flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT,borderValue=(32768,32768,32768))
    candidate[mask==0]=32768
    source_small=cv2.resize(rgb16,(max(1,round(w*min(1.,1800/max(w,h)))),max(1,round(h*min(1.,1800/max(w,h))))),interpolation=cv2.INTER_AREA)
    white=max(float(np.percentile(source_small,99.5)),1.)
    qa=measure_output(candidate,mask,registry,M,white=white)
    changed=sum(float(np.abs(candidate[y:y+128].astype(np.int32)-rgb16[y:y+128].astype(np.int32)).sum(dtype=np.float64)) for y in range(0,h,128))/(rgb16.size*65535.)
    accepted=fit["model_gate"]=="PASS" and qa["status"]=="PASS" and changed>=.002
    proof.update(status="APPLIED" if accepted else "HOLD",reason=None if accepted else "GUIDE_QA_UNCONFIRMED",
        geometry_transform="AUTO_VERTICAL_PERSPECTIVE_CORRECTION",homography=M.tolist(),
        crop_zoom=1.,crop_area_fraction=0.,canvas_fit_scale=scale,invalid_border_fraction=blank,
        max_corner_drift_fraction=drift,vertical_residual_after_deg=qa["corroborated_after"]["median_deg"] if qa["corroborated_after"] else None,
        vertical_lines_after=qa["redetected_count"],changed_mean_absolute_fraction=changed,
        canvas_policy_version=3,canvas_review={"status":"BACKGROUND_FILLED","source_extent_preserved":True,
            "blank_pixels_excluded_from_geometry_QA":True,"generative_fill":False,"background_fraction":blank,
            "source_crop_fraction":0.,"background_rgb16":[32768,32768,32768],
            "projected_source_corners_norm":(q/[w-1,h-1]).tolist(),
            "valid_mask_sha256":hashlib.sha256(mask.tobytes()).hexdigest()},
        frontality_review={"status":"NOT_APPLICABLE","intent":"UNKNOWN","reason":"VERTICAL_ONLY_PRESERVE_DEPTH"},
        operations=[{"op":"GUIDE_CAMERA_ROTATION","target_orientation_deg":TARGET,"interpolation":"LINEAR"}],
        guide_output_qa=qa,diagnostic_candidate=True)
    return candidate,proof


def run_guided(rgb16,primary,focal,report,archive):
    """Same gate for every guide-based candidate, no fall-through on HOLD."""
    from editorial_auto_perspective_analysis import analyze
    from editorial_auto_roll_correction import _evidence
    h,w=rgb16.shape[:2]
    report("geometry_guides",50)
    observations={profile:analyze(rgb16,profile=profile,include_local_guides=True) for profile in PROFILES}
    registry=build_registry(observations,w,h,rgb16=rgb16)
    report("geometry_correction",55)
    candidate,proof=apply(rgb16,registry,focal)
    accepted=proof["status"]=="APPLIED"
    detail={"profile":"FIXED_GUIDES","attempt_number":1,
        "scene":(primary.get("scene") or {}).get("intent","UNKNOWN"),
        "measured_tilt_deg":(primary.get("verticals") or {}).get("median_tilt_deg"),
        "vertical_tracks":registry["count"],
        "perspective_status":proof["status"],"perspective_reason":proof.get("reason"),
        "residual_deg":proof.get("vertical_residual_after_deg"),
        "rendered_candidate":candidate is not None,"selected_for_output":accepted,
        "selection":"SAFE_CANDIDATE" if accepted else "GUIDE_QA_UNCONFIRMED",
        "guide_registry":registry,"guide_fit":proof.get("guide_fit"),
        "guide_output_qa":proof.get("guide_output_qa"),
        "archive_status":"NO_TRANSFORMED_OUTPUT" if candidate is None else "NOT_CONFIGURED"}
    if candidate is not None:
        detail["transform"]={k:proof.get(k) for k in ("engine","geometry_transform","homography","canvas_review","operations","vertical_residual_after_deg","crop_area_fraction","invalid_border_fraction")}
        if archive is not None:
            try:
                detail["artifact"]=archive(1,candidate,proof)
                detail["archive_status"]="SAVED"
            except Exception as error:
                detail["archive_status"]="ARCHIVE_FAILED_"+type(error).__name__
    if not accepted:
        # Keep rejected raster solely in diagnostic archive, never as master.
        proof={k:v for k,v in proof.items() if k not in ("homography","canvas_review","canvas_policy_version")}
        proof.update(geometry_transform="IDENTITY",operations=[],crop_area_fraction=0.,
            invalid_border_fraction=0.,vertical_residual_after_deg=None)
    roll=_evidence("HOLD","SINGLE_SPATIAL_WARP_POLICY",primary)
    return candidate if accepted else rgb16,proof,roll,{"policy":POLICY,
        "status":"APPLIED" if accepted else "UNCONFIRMED","attempt_count":1,"max_attempts":1,
        "selected_attempt":1 if accepted else 0,"attempts":[detail],
        "selection_rule":"TWO_CLEAR_SOURCE_GUIDES_INDEPENDENT_SUPPORT_AND_OUTPUT_QA",
        "source_pixels_modified_by_analysis":False,"HDR_applied":False,
        "generative_processing":False,"human_visual_QA":"PENDING"}
