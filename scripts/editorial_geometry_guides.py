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


HORIZON_POLICY="INDEPENDENT_HORIZONTAL_VANISHING_FAMILIES_V1"


def _horizon_segments(observations,w,h):
    """Horizontal-world edge hypotheses, not horizontal screen-line targets."""
    candidates=[]
    for profile in PROFILES:
        obs=observations.get(profile) or {}
        for item in (obs.get("axis_diagnostic_lines") or {}).get("horizontal",[]):
            p=np.asarray(item.get("xyxy_norm",[]),float)
            if p.shape!=(4,) or not np.all(np.isfinite(p)) or np.any(p<.004) or np.any(p>.996):continue
            p=p.reshape(2,2)*[w,h]
            if p[1,0]<p[0,0]:p=p[::-1]
            d=p[1]-p[0];L=np.linalg.norm(d)
            if L<.055*w or abs(d[0])<.035*w or abs(d[1])>math.tan(math.radians(38))*abs(d[0]):continue
            candidates.append(p)
    candidates.sort(key=lambda p:(-float(np.linalg.norm(p[1]-p[0])),*p.ravel()))
    distinct=[]
    for p in candidates:
        d=p[1]-p[0];L=np.linalg.norm(d);u=d/L;normal=np.array([-u[1],u[0]])
        duplicate=False
        for q in distinct:
            z=q-p[0];along=z@u
            overlap=max(0.,min(float(along.max()),L)-max(float(along.min()),0.))
            if overlap>=.35*min(L,np.linalg.norm(q[1]-q[0])) and np.max(np.abs(z@normal))<=.004*min(w,h):
                duplicate=True;break
        if not duplicate:distinct.append(p)
    # Bound hypothesis count while keeping spatially distributed evidence.
    cells={}
    for p in distinct:
        x,y=p.mean(axis=0)/[w,h]
        cells.setdefault((min(4,int(x*5)),min(4,int(y*5))),[]).append(p)
    return np.asarray([a[i] for i in range(4) for a in cells.values() if len(a)>i][:80],float).reshape(-1,2,2)


def _vp_errors(p,direction,K):
    """Angular residual between measured edge and its predicted VP ray."""
    vp=K@direction
    rays=vp[:2]-p.mean(axis=1)*vp[2]
    edges=p[:,1]-p[:,0]
    cross=edges[:,0]*rays[:,1]-edges[:,1]*rays[:,0]
    dot=np.sum(edges*rays,axis=1)
    return np.degrees(np.arctan2(np.abs(cross),np.abs(dot)))


def _horizontal_family(p,K,w,h):
    if len(p)<4:return None
    n=_normals(p,K);mid=p.mean(axis=1)
    best=None
    for i in range(len(p)):
        for j in range(i+1,len(p)):
            if np.linalg.norm((mid[i]-mid[j])/[w,h])<.10:continue
            d=np.cross(n[i],n[j]);mag=np.linalg.norm(d)
            if mag<1e-8:continue
            d/=mag
            if abs(d[1])>.35:continue
            err=_vp_errors(p,d,K);keep=err<=.85
            if keep.sum()<4 or np.ptp(mid[keep,1])<.10*h:continue
            score=(int(keep.sum()),float(np.ptp(mid[keep,1])/h),-float(np.median(err[keep])))
            if best is None or score>best[0]:best=(score,d,keep)
    if best is None:return None
    _,d,keep=best
    _,_,vt=np.linalg.svd(n[keep],full_matrices=False)
    refined=vt[-1];errors=_vp_errors(p,refined,K)
    if abs(refined[1])<=.35 and np.max(errors[keep])<=.85:
        d=refined
    return d,keep


def estimate_horizon(p,K,w,h):
    """Independent horizon hypothesis from two distinct measured VP families.

    The hypothesis is geometric, not semantic proof of an actual sea/sky
    boundary. No individual receding edge is required to be horizontal.
    """
    base={"policy":HORIZON_POLICY,"status":"UNVERIFIED","line_count":len(p),
          "semantic_verified":False}
    first=_horizontal_family(p,K,w,h)
    if first is None:return {**base,"reason":"FIRST_HORIZONTAL_FAMILY_UNCONFIRMED"}
    a,ka=first;remaining=np.flatnonzero(~ka)
    second=_horizontal_family(p[remaining],K,w,h)
    if second is None:return {**base,"reason":"SECOND_HORIZONTAL_FAMILY_UNCONFIRMED"}
    b,kb=second
    separation=math.degrees(math.acos(float(np.clip(abs(np.dot(a,b)),0,1))))
    # Distinct, substantially separated directions are essential to a stable horizon.
    # No assumption that the building's horizontal axes are perpendicular.
    if separation<45:return {**base,"reason":"HORIZONTAL_FAMILIES_TOO_CLOSE","separation_deg":separation}
    normal=np.cross(a,b);normal/=max(np.linalg.norm(normal),1e-12)
    if normal[1]<0:normal=-normal
    if _rotation(normal,K) is None:return {**base,"reason":"HORIZON_OUTSIDE_CAMERA_ROTATION_LIMITS"}
    families=[]
    for direction,indices in ((a,np.flatnonzero(ka)),(b,remaining[np.flatnonzero(kb)])):
        vp=K@direction
        families.append({"line_count":len(indices),"direction":direction.tolist(),
            "vanishing_point_homogeneous":(vp/np.linalg.norm(vp)).tolist(),
            "residuals":_metrics(_vp_errors(p[indices],direction,K)),
            "source_lines_norm":(p[indices]/[w,h]).reshape(-1,4).tolist()})
    return {**base,"status":"HYPOTHESIS","normal":normal.tolist(),
        "separation_deg":separation,"families":families}


def measure_matched_horizon(output,source_families,H,K,w,h,image=None,mask=None):
    """Independently measured output edges, matched by position to frozen source families.

    Predicted segments are correspondence hints only; vanishing directions are
    refitted from redetected pixels. Never substitute projected source angles.
    """
    base={"policy":"SOURCE_MATCHED_HORIZON_V1","status":"UNVERIFIED",
          "line_count":len(output),"semantic_verified":False}
    if len(source_families)!=2:return {**base,"reason":"SOURCE_FAMILIES_MISSING"}
    # Pixel-space distances normalized to the diagnostic preview resolution.
    scale=min(1.,1800/max(w,h))
    out=list(np.asarray(output,float).reshape(-1,2,2))
    ww,hh=round(w*scale),round(h*scale)
    local_ids=set()
    proposals=[]
    groups=[]
    for f,family in enumerate(source_families):
        source=np.asarray(family["source_lines_norm"],float).reshape(-1,2,2)*[w,h]
        predicted=_project(source,H)*scale
        groups.append([])
        for j,q in enumerate(predicted):
            d=q[1]-q[0];L=np.linalg.norm(d)
            if L<1e-9:continue
            u=d/L;normal=np.array([-u[1],u[0]])
            def match(v):
                z=v-q[0];along=z@u
                overlap=max(0.,min(float(along.max()),L)-max(float(along.min()),0.))
                offset=float(np.max(np.abs(z@normal)))
                if overlap<.45*min(L,np.linalg.norm(v[1]-v[0])) or offset>4. or overlap<.25*L:return None
                return offset,-overlap
            existing=[]
            for i,v in enumerate(out):
                score=match(v*scale)
                if score is not None:existing.append((*score,f,j,i))
            if not existing and image is not None and mask is not None:
                for v in _local_output_segments(image,mask,q*[ww/(w*scale),hh/(h*scale)],(ww,hh),axis="horizontal"):
                    full=v*[w/ww,h/hh]
                    score=match(full*scale)
                    if score is None:continue
                    i=len(out);out.append(full);local_ids.add(i)
                    existing.append((*score,f,j,i))
            proposals.extend(existing)
    out=np.asarray(out,float).reshape(-1,2,2)
    used_out=set();used_source=set()
    def same_edge(i,k):
        p,q=out[i]*scale,out[k]*scale
        d=p[1]-p[0];L=np.linalg.norm(d)
        if L<1e-9:return False
        u=d/L;normal=np.array([-u[1],u[0]])
        z=q-p[0];along=z@u
        overlap=max(0.,min(float(along.max()),L)-max(float(along.min()),0.))
        return overlap>=.35*min(L,np.linalg.norm(q[1]-q[0])) and float(np.max(np.abs(z@normal)))<=2.
    for _,__,f,j,i in sorted(proposals):
        if i in used_out or (f,j) in used_source or any(same_edge(i,k) for k in used_out):continue
        used_out.add(i);used_source.add((f,j));groups[f].append(i)
    # Global proposals can compete for one physical edge. A source line may
    # therefore have proposals but still remain unmatched after assignment.
    # Retry those lines at native resolution, with the original match gates
    # and physical-edge uniqueness; do not lower family support thresholds.
    base["post_assignment_recovery_count"]=0
    if image is not None and mask is not None:
        for f,family in enumerate(source_families):
            source=np.asarray(family["source_lines_norm"],float).reshape(-1,2,2)*[w,h]
            for j,q in enumerate(_project(source,H)*scale):
                if (f,j) in used_source:continue
                d=q[1]-q[0];L=np.linalg.norm(d)
                if L<1e-9:continue
                u=d/L;normal=np.array([-u[1],u[0]])
                candidates=[]
                for v in _local_output_segments(image,mask,q*[ww/(w*scale),hh/(h*scale)],(ww,hh),axis="horizontal"):
                    full=v*[w/ww,h/hh]
                    z=full*scale-q[0];along=z@u
                    overlap=max(0.,min(float(along.max()),L)-max(float(along.min()),0.))
                    offset=float(np.max(np.abs(z@normal)))
                    if overlap<.45*min(L,np.linalg.norm(full[1]-full[0])*scale) or offset>4. or overlap<.25*L:continue
                    i=len(out);out=np.concatenate([out,full[None]],axis=0)
                    if any(same_edge(i,k) for k in used_out):continue
                    candidates.append((offset,-overlap,i))
                if not candidates:continue
                _,__,i=min(candidates)
                used_out.add(i);used_source.add((f,j));groups[f].append(i);local_ids.add(i)
                base["post_assignment_recovery_count"]+=1
    base["local_recovery_count"]=len(used_out&local_ids)
    fits=[];evidence=[]
    for family,indices in zip(source_families,groups):
        p=out[indices]
        fitted=_horizontal_family(p,K,w,h)
        item={"source_count":len(family["source_lines_norm"]),"matched_count":len(indices)}
        if fitted is None:
            evidence.append(item)
            fits.append(None)
            continue
        d,keep=fitted
        item.update(direction=d.tolist(),inlier_count=int(keep.sum()),
                    residuals=_metrics(_vp_errors(p[keep],d,K)),
                    output_lines_norm=(p[keep]/[w,h]).reshape(-1,4).tolist())
        evidence.append(item);fits.append(d)
    if any(v is None for v in fits):return {**base,"reason":"MATCHED_FAMILY_INSUFFICIENT","families":evidence}
    a,b=fits
    separation=math.degrees(math.acos(float(np.clip(abs(np.dot(a,b)),0,1))))
    if separation<45:return {**base,"reason":"MATCHED_FAMILIES_TOO_CLOSE","separation_deg":separation,"families":evidence}
    normal=np.cross(a,b);normal/=max(np.linalg.norm(normal),1e-12)
    if normal[1]<0:normal=-normal
    if _rotation(normal,K) is None:return {**base,"reason":"MATCHED_HORIZON_OUTSIDE_CAMERA_LIMITS","families":evidence}
    return {**base,"status":"HYPOTHESIS","normal":normal.tolist(),
            "separation_deg":separation,"families":evidence}


def _horizon_line(normal,K):
    l=np.linalg.solve(K.T,np.asarray(normal,float))
    return l/max(np.linalg.norm(l[:2]),1e-12)


def _horizon_geometry(line,w,h):
    a,b,c=np.asarray(line,float)
    if abs(b)<1e-10:return {"tilt_deg":90.,"line_norm":None}
    tilt=math.degrees(math.atan2(-a,b))
    tilt=(tilt+90)%180-90
    return {"tilt_deg":float(tilt),"line_norm":[0.,float(-c/b/h),1.,float(-(a*w+c)/b/h)],
        "center_y_norm":float(-(a*w*.5+c)/b/h)}


def horizon_constraint(pair,K,w,h,segments=None):
    """Lock the primary vertical VP; independently verify horizon consistency."""
    vp=np.asarray(pair["vanishing_direction_homogeneous"],float)
    g=np.linalg.solve(K,vp);g/=np.linalg.norm(g)
    if g[1]<0:g=-g
    inferred=_horizon_line(g,K)
    result={"policy":HORIZON_POLICY,"status":"INFERRED_ONLY",
        "target_tilt_deg":0.,"source":"VERTICAL_VP_AND_CALIBRATION",
        "rotation_authority":"PRIMARY_VERTICAL_VP_EXACT_LOCK_V1",
        "source_line":_horizon_geometry(inferred,w,h),
        "other_perspective_lines_horizontalized":False}
    trial=_rotation(g,K)
    if segments is not None:
        measured=estimate_horizon(segments,K,w,h)
        result["independent_source"]=measured
        if measured["status"]=="HYPOTHESIS":
            ng=np.asarray(measured["normal"],float)
            diff=math.degrees(math.acos(float(np.clip(np.dot(g,ng),-1,1))))
            line=_horizon_line(ng,K)
            result.update(source="INDEPENDENT_HORIZONTAL_VP_FAMILIES",normal_difference_deg=diff,
                source_line=_horizon_geometry(line,w,h),status="HOLD")
            # Lock gravity to the two measured primary verticals: averaging
            # normals would deliberately introduce residual anchor tilt.
            # The independent horizon is a constraint/check, not permission
            # to sacrifice either anchor. Incompatibility remains HOLD.
            projected=np.linalg.solve(trial[0].T,line)
            result["projected_line"]=_horizon_geometry(projected,w,h)
            if diff<=1.2 and abs(result["projected_line"]["tilt_deg"])<=.45:
                result["status"]="AGREES"
            return trial,result
    result["projected_line"]=_horizon_geometry(np.linalg.solve(trial[0].T,inferred),w,h)
    return trial,result


ANGLE_POLICY="SOURCE_VERTICAL_ANGLE_ENVELOPE_V1"
ANGLE_MARGIN_DEG=1.5
ANGLE_INCOMPATIBILITY_DEG=3.0


def source_angle_filter(p,guides,pair,K):
    """Classify before warping, using signed angles and the frozen VP.

    A long, slanted line can be repeated across detectors without being a
    physical vertical. Exclude only the clearly larger-angle family; keep
    ambiguous or low-angle inconsistencies in the existing QA population.
    This is geometric classification, not proof of structural semantics.
    """
    if not len(p):return {"policy":ANGLE_POLICY,"excluded_ids":[],"records":[]}
    d=p[:,1]-p[:,0]
    signed=np.degrees(np.arctan2(d[:,0],d[:,1]))
    vp=np.asarray(pair["vanishing_direction_homogeneous"],float)
    ray=vp[:2]-p.mean(axis=1)*vp[2]
    # The sign of a homogeneous VP is arbitrary; orient all rays downward.
    ray=np.where(ray[:,1:2]<0,-ray,ray)
    expected=np.degrees(np.arctan2(ray[:,0],ray[:,1]))
    diff=np.abs((signed-expected+90)%180-90)
    base=float(np.max(np.abs(signed[pair["indices"]])))
    records=[];excluded=[]
    for i,guide in enumerate(guides):
        limit=max(base,abs(float(expected[i])))+ANGLE_MARGIN_DEG
        # Both tests are needed: strong perspective can make true verticals
        # steep, but they still point toward the same vertical vanishing point.
        reject=bool(i not in pair["indices"] and abs(signed[i])>limit
                    and diff[i]>ANGLE_INCOMPATIBILITY_DEG)
        if reject:excluded.append(guide["id"])
        records.append({"id":guide["id"],"signed_angle_deg":float(signed[i]),
            "expected_vertical_angle_deg":float(expected[i]),"angle_limit_deg":float(limit),
            "deviation_from_vp_deg":float(diff[i]),
            "role":"INCLINED_PLANE_HYPOTHESIS" if reject else "VERTICAL_CANDIDATE"})
    return {"policy":ANGLE_POLICY,"stage":"POST_OPTICS_PRE_WARP","pair_ids":pair["ids"],
        "anchor_absolute_max_deg":base,"margin_deg":ANGLE_MARGIN_DEG,
        "incompatibility_deg":ANGLE_INCOMPATIBILITY_DEG,
        "excluded_ids":excluded,"records":records,"semantic_verified":False}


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
    angle_filter=source_angle_filter(p,guides,pair,K)
    evidence["source_angle_filter"]=angle_filter
    excluded=set(angle_filter["excluded_ids"])
    active=np.asarray([g["id"] not in excluded for g in guides],bool)
    reliable=reliable&active
    distributed=bool(reliable.sum()>=8 and len(set(bands[reliable]))>=3
        and np.ptp(p[reliable].mean(axis=1)[:,0])>=.35*w)
    evidence["vertical_corroborated_count"]=int(reliable.sum())
    evidence["distributed_corroboration"]=distributed
    segments=registry.get("horizon_segments_norm")
    segments=None if segments is None else np.asarray(segments,float).reshape(-1,2,2)*[w,h]
    trial,horizon=horizon_constraint(pair,K,w,h,segments)
    evidence["horizon"]=horizon
    H,rotation=trial
    # The transform authority is frozen before touching source pixels. Excluded
    # oblique tracks are diagnostic-only, never an angle target or fit input.
    evidence["transform_authority"]={"stage":"POST_OPTICS_PRE_WARP",
        "vertical_anchor_ids":list(pair["ids"]),"excluded_inclined_ids":sorted(excluded),
        "horizontal_authority":horizon["source"],"horizon_status":horizon["status"],
        "individual_oblique_angles_used":False,"target_vertical_deg":90.,"target_horizon_deg":0.}
    before=_angles(p);after=_angles(_project(p,H))
    anchor_errors=after[pair["indices"]]
    anchor_lock=bool(np.all(np.isfinite(anchor_errors)) and np.max(anchor_errors)<=1e-6)
    evidence["primary_zero_lock"]={"status":"PASS" if anchor_lock else "HOLD",
        "target_deviation_deg":0.,"numerical_tolerance_deg":1e-6,
        "projected_residual_deg":[float(v) for v in anchor_errors],
        "ids":list(pair["ids"]),"measurement_basis":"MODEL_PROJECTION_NOT_PIXEL_QA"}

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
    strong=_metrics(after[reliable]);all_before=_metrics(before[active]);all_after=_metrics(after[active])
    evidence.update({"status":"MODEL_PROPOSED","focal_35mm":float(focal_35mm),
        "rotation_pitch_roll_deg":rotation,"intrinsics":K.tolist(),"model_homography":H.tolist(),
        "source_metrics":all_before,"projected_metrics":all_after,
        "corroborated_projected_metrics":strong,"holdout_bands":held,
        "independent_support_metrics":support_metrics,
        "independent_support_ids":[guides[i]["id"] for i in np.flatnonzero(support)],
        "projected_guides":[{"id":g["id"],"residual_deg":float(e),"model_agreement":bool(e<=SUPPORT_TOLERANCE),
            "vertical_qa":g["id"] not in excluded} for g,e in zip(guides,after)]})
    # The source angle ledger is frozen before rendering. All remaining
    # corroborated and ambiguous candidates retain their existing QA limits.
    passed=(fit_basis=="CORROBORATED" and distributed and support_metrics is not None and support_metrics["count"]>=6
        and support_metrics["median_deg"]<=MAX_MEDIAN and support_metrics["p90_deg"]<=MAX_P90 and support_metrics["max_deg"]<=MAX_RESIDUAL
        and strong is not None and strong["median_deg"]<=MAX_MEDIAN and strong["p90_deg"]<=MAX_P90 and strong["max_deg"]<=MAX_RESIDUAL
        and all_after["p90_deg"]<=all_before["p90_deg"]+.15 and all_after["median_deg"]<=all_before["median_deg"]*.70
        and sum(v["status"]=="PASS" for v in held)>=3 and not any(v["status"]=="HOLD" for v in held))
    # Independent disagreement is a hard stop, not an instruction to flatten all edges.
    passed=bool(passed and anchor_lock and horizon["status"]!="HOLD")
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


def _gradient_output_segments(proxy,valid):
    """Independent gradient/Hough proposals with measured edge support.

    No expected orientation is supplied. Every proposed segment must be
    supported along its length by actual Canny pixels inside valid content.
    """
    segments=[]
    for low,high in ((24,72),(48,144)):
        edges=cv2.Canny(proxy,low,high,L2gradient=True)
        edges[valid==0]=0
        if not np.any(edges):continue
        distance=cv2.distanceTransform((edges==0).astype(np.uint8),cv2.DIST_L2,5)
        raw=cv2.HoughLinesP(edges,1,np.pi/720,threshold=24,minLineLength=24,maxLineGap=4)
        if raw is None:continue
        for p in raw.reshape(-1,2,2).astype(float):
            length=float(np.linalg.norm(p[1]-p[0]))
            if length<24:continue
            samples=np.rint(np.linspace(p[0],p[1],max(33,int(np.ceil(length))+1))).astype(int)
            if np.any(samples<0) or np.any(samples>=[proxy.shape[1],proxy.shape[0]]):continue
            x,y=samples[:,0],samples[:,1]
            if not np.all(valid[y,x]):continue
            supported=distance[y,x]<=1.5
            if float(supported.mean())<.85:continue
            # Reject large unsupported gaps even when the average is high.
            gaps=np.diff(np.flatnonzero(np.r_[True,supported,True]))-1
            if gaps.max(initial=0)>max(4,int(.08*len(samples))):continue
            segments.append(p)
    return segments


def _local_output_segments(image,mask,predicted,preview_size,axis="vertical"):
    """Native-pixel ROI redetection, using expected position only, never angle.

    Return measured endpoints in the same preview coordinates as global LSD.
    No rotation, artificial line, projected endpoint substitution or fill.
    """
    h,w=image.shape[:2];ww,hh=preview_size
    q=np.asarray(predicted,float)*[w/ww,h/hh]
    if q.shape!=(2,2) or not np.all(np.isfinite(q)):return []
    margin=max(24,int(round(18*max(w/ww,h/hh))))
    lo=np.maximum(0,np.floor(q.min(axis=0)).astype(int)-margin)
    hi=np.minimum([w,h],np.ceil(q.max(axis=0)).astype(int)+margin+1)
    x,y=lo;u,v=hi
    if u-x<12 or v-y<12:return []
    crop=image[y:v,x:u];m=mask[y:v,x:u]
    # Analyze only valid content, with local contrast suited to dark railings.
    scale=min(1.,1400/max(crop.shape[:2]))
    rw,rh=max(2,round((u-x)*scale)),max(2,round((v-y)*scale))
    gray=cv2.cvtColor(crop,cv2.COLOR_RGB2GRAY)
    gray=cv2.resize(gray,(rw,rh),interpolation=cv2.INTER_AREA)
    valid=cv2.resize(m,(rw,rh),interpolation=cv2.INTER_AREA)
    valid=cv2.erode((valid==1).astype(np.uint8),np.ones((7,7),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0)
    values=gray[valid>0]
    if values.size<50:return []
    low,high=np.percentile(values,[2.,99.])
    # Sparse real edges may be below the 99th percentile.
    if high-low<16:
        low,high=float(values.min()),float(values.max())
    if high-low<16:return []
    proxy=np.uint8(np.rint(255*np.sqrt(np.clip((gray.astype(np.float32)-low)/(high-low),0,1))))
    proxies=[proxy,cv2.createCLAHE(clipLimit=2.5,tileGridSize=(4,8)).apply(proxy)]
    segments=[]
    def retain(raw_segments):
        for p in raw_segments:
            if p[1,1]<p[0,1]:p=p[::-1]
            samples=np.rint(np.linspace(p[0],p[1],33)).astype(int)
            if np.any(samples<0) or np.any(samples>=[rw,rh]) or not np.all(valid[samples[:,1],samples[:,0]]):continue
            pp=(p*[float(u-x)/rw,float(v-y)/rh]+[x,y])*[ww/w,hh/h]
            if axis=="horizontal":
                if abs(pp[1,0]-pp[0,0])<.035*ww:continue
                if pp[1,0]<pp[0,0]:pp=pp[::-1]
            elif pp[1,1]-pp[0,1]<.035*hh:continue
            segments.append(pp)
    for im in proxies:
        raw=cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(im)[0]
        if raw is not None:retain(raw.reshape(-1,2,2).astype(float))
    # Fallback only when native LSD produced no eligible segments. Global
    # correspondence, uniqueness, model and angular gates remain unchanged.
    if not segments:
        for im in proxies:retain(_gradient_output_segments(im,valid))
    return segments


def _combine_measured_fragments(predicted, fragments):
    """Fit a real measured edge from disjoint collinear pixel segments.

    Expected endpoints only constrain spatial correspondence; the fitted
    angle comes from the actual independently detected fragment endpoints.
    Do not count overlapping duplicate observations as new coverage.
    """
    q=np.asarray(predicted,float);d=q[1]-q[0];L=np.linalg.norm(d)
    if L<1e-9:return None
    u=d/L;normal=np.array([-u[1],u[0]])
    pool=[]
    for i,p in fragments:
        p=np.asarray(p,float)
        if p.shape!=(2,2) or not np.all(np.isfinite(p)):continue
        z=p-q[0];along=z@u
        lo=max(0.,float(along.min()));hi=min(L,float(along.max()))
        if hi-lo<max(5.,.08*L) or np.max(np.abs(z@normal))>4.:continue
        pool.append((i,p,lo,hi))
    best=None
    for _,seed,__,___ in pool:
        v=seed[1]-seed[0];n=np.linalg.norm(v)
        if n<1e-9:continue
        v/=n;perp=np.array([-v[1],v[0]])
        compatible=[item for item in pool if np.max(np.abs((item[1]-seed[0])@perp))<=1.5]
        chosen=[];end=-1.;coverage=0.
        for item in sorted(compatible,key=lambda item:(item[2],-item[3],item[0])):
            lo,hi=item[2:]
            added=max(0.,hi-max(lo,end))
            if added<max(3.,.05*L):continue
            coverage+=added;end=max(end,hi);chosen.append(item)
        if len(chosen)<2 or coverage<.45*L:continue
        points=np.concatenate([p for _,p,__,___ in chosen],axis=0)
        center=points.mean(axis=0)
        _,__,vt=np.linalg.svd(points-center,full_matrices=False)
        axis=vt[0]
        if np.dot(axis,u)<0:axis=-axis
        residual=np.abs((points-center)@np.array([-axis[1],axis[0]]))
        if residual.max()>1.5:continue
        t=(points-center)@axis
        measured=np.array([center+t.min()*axis,center+t.max()*axis])
        if np.max(np.abs((measured-q[0])@normal))>4.:continue
        score=(coverage,-float(residual.mean()))
        if best is None or score>best[0]:
            best=(score,measured,chosen,coverage,float(residual.max()))
    if best is None:return None
    _,measured,chosen,coverage,residual=best
    return {"line":measured,"indices":[i for i,*_ in chosen],
            "segments":[p for _,p,__,___ in chosen],
            "coverage_fraction":float(coverage/L),"max_fit_error_px":residual}


def measure_output(image,mask,registry,H,white=None,excluded_ids=(),primary_ids=()):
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
    used=set();native_ids=set();results=[];excluded=set(excluded_ids);primary=set(primary_ids)
    # Give the frozen, corroborated guides priority when claiming a unique
    # redetected edge. Noncorroborated candidates cannot steal their matches.
    for g in sorted(registry["guides"],key=lambda x:(x["id"] in excluded,x["id"] not in primary,x["classification"]!="CORROBORATED_VERTICAL_CANDIDATE",x["id"])):
        p=np.asarray(g["xyxy_norm"],float).reshape(2,2)*[w,h]
        q=_project(p[None],H)[0]*[ww/w,hh/h]
        d=q[1]-q[0];length=np.linalg.norm(d)
        if length<1e-9:continue
        u=d/length;normal=np.array([-u[1],u[0]])
        options=[];near=[];search={"global_near":0,"local_segments":0,"local_near":0,"duplicate_rejected":0,
            "local_evidence":[],"local_rejections":{},"projected_query_norm":(q/[ww,hh]).ravel().tolist()}
        def inspect(i,v,local=False):
            z=v-q[0];along=z@u;offset=np.abs(z@normal)
            overlap=max(0.,min(along.max(),length)-max(along.min(),0.))
            # Record measured candidates independently of selection. The query
            # is only a spatial hint, never a measured output segment.
            owners=[j for j in sorted(used) if j==i or _same_edge(v,found[j],ww,hh)]
            reason=("DUPLICATE" if owners else "INSUFFICIENT_OVERLAP" if overlap<max(5.,.08*length)
                else "SPATIAL_OFFSET" if offset.max()>4 else "FRAGMENT_ONLY" if overlap<.45*length else "MATCH_ELIGIBLE")
            if local:
                counts=search["local_rejections"];counts[reason]=counts.get(reason,0)+1
                if len(search["local_evidence"])<64:
                    search["local_evidence"].append({"xyxy_norm":(v/[ww,hh]).ravel().tolist(),
                        "reason":reason,"max_offset_preview_px":float(offset.max()),
                        "overlap_fraction":float(overlap/length),
                        "duplicate_owner_indices":owners,
                        "measured_angle_deg":float(_angles(v[None])[0])})
            if owners:
                search["duplicate_rejected"]+=1;return
            if overlap<max(5.,.08*length) or offset.max()>4:return
            near.append((i,v));search["local_near" if local else "global_near"]+=1
            if overlap>=.45*length:
                options.append((float(offset.mean()+.8*(1-min(overlap/length,1))),i,v))
        for i,v in enumerate(found):inspect(i,v,i in native_ids)
        if not options:
            local_segments=_local_output_segments(image,mask,q,(ww,hh))
            search["local_segments"]=len(local_segments)
            for v in local_segments:
                i=len(found);found.append(v);native_ids.add(i);inspect(i,v,True)
        record={"id":g["id"],"band":g["band"],"before_deg":g["before_deg"],
                "classification":g["classification"],"target_deg":None if g["id"] in excluded else TARGET,
                "vertical_qa":g["id"] not in excluded,"redetected":False,"search":search}
        if options:
            _,i,v=min(options,key=lambda o:(o[0],o[1]));used.add(i)
            record.update(redetected=True,residual_deg=float(_angles(v[None])[0]),
                          xyxy_norm=(v/[ww,hh]).ravel().tolist(),
                          detector="NATIVE_ROI_PIXEL_LSD_OR_GRADIENT" if i in native_ids else "GLOBAL_LSD")
        else:
            combined=_combine_measured_fragments(q,near)
            if combined is not None:
                v=combined["line"];used.update(combined["indices"])
                record.update(redetected=True,residual_deg=float(_angles(v[None])[0]),
                    xyxy_norm=(v/[ww,hh]).ravel().tolist(),detector="MEASURED_FRAGMENT_FIT",
                    measured_fragments_norm=[(p/[ww,hh]).ravel().tolist() for p in combined["segments"]],
                    measured_coverage_fraction=combined["coverage_fraction"],
                    max_fit_error_px=combined["max_fit_error_px"])
            else:
                record["search"]["reason"]="NO_UNIQUE_MEASURED_EDGE_WITH_SUFFICIENT_COVERAGE"
        results.append(record)
    active=[r for r in results if r["vertical_qa"]]
    strong=[r for r in active if r["classification"]=="CORROBORATED_VERTICAL_CANDIDATE"]
    measured=[r for r in active if r["redetected"]];strong_measured=[r for r in strong if r["redetected"]]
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
        and len(measured)>=.80*len(active) and all_before and all_after
        and all_after["p90_deg"]<=all_before["p90_deg"]+.15 and all_after["median_deg"]<=all_before["median_deg"]*.70)
    return {"status":"PASS" if passed else "HOLD","method":"INDEPENDENT_OUTPUT_LSD_SPATIAL_MATCH",
        "native_detector_policy":"LSD_WITH_GRADIENT_HOUGH_FALLBACK_V1",
        "local_recovery_count":sum(r.get("detector")=="NATIVE_ROI_PIXEL_LSD_OR_GRADIENT" for r in results),
        "fragment_recovery_count":sum(r.get("detector")=="MEASURED_FRAGMENT_FIT" for r in results),
        "source_registry_sha256":registry["registry_sha256"],"measurements":results,
        "all_before":all_before,"all_after":all_after,"corroborated_after":strong_after,"bands":bands,
        "redetected_count":len(measured),"excluded_ids":sorted(excluded),
        "excluded_redetected_count":sum(r["redetected"] for r in results if not r["vertical_qa"]),
        "missing_ids":[r["id"] for r in active if not r["redetected"]]}


AUTO_ACCEPTANCE_POLICY="GEO001_VISUAL_STANDARD_V1"


def evaluate_visual_standard(fit,qa):
    """Owner-approved geometry quality envelope; never alter raw QA evidence."""
    def finite_le(v,limit):
        return isinstance(v,(int,float)) and math.isfinite(v) and 0<=v<=limit
    def metrics(v,med,p90,maximum):
        return bool(v and finite_le(v.get("median_deg"),med) and finite_le(v.get("p90_deg"),p90) and finite_le(v.get("max_deg"),maximum))
    anchors=(fit.get("primary_pair") or {}).get("ids",[])
    rows=qa.get("measurements") or []
    active=[r for r in rows if r.get("vertical_qa") is True]
    measured=[r for r in active if r.get("redetected") is True]
    strong=[r for r in active if r.get("classification")=="CORROBORATED_VERTICAL_CANDIDATE"]
    strong_measured=[r for r in strong if r.get("redetected") is True]
    by_id={r.get("id"):r for r in measured}
    projected={r.get("id"):r for r in fit.get("projected_guides",[])}
    h=fit.get("horizon") or {};hq=qa.get("horizon") or {};ind=hq.get("independent_output") or {}
    before=qa.get("all_before") or {};after=qa.get("all_after") or {}
    # Unclassified edges are not confirmed structural verticals. Keep every
    # measurement and reject worsening or unexplained diagnostic outliers.
    weak_outliers=[r for r in measured if isinstance(r.get("residual_deg"),(int,float)) and r["residual_deg"]>1.55]
    diagnostic_ok=bool(weak_outliers and metrics(after,.45,1.65,2.25)
        and all(r.get("classification")=="UNCLASSIFIED"
            and finite_le(r.get("residual_deg"),2.25)
            and finite_le(r.get("residual_deg"),r.get("before_deg",-1))
            and finite_le((projected.get(r["id"]) or {}).get("residual_deg"),2.25)
            and abs(r["residual_deg"]-projected[r["id"]]["residual_deg"])<=.6
            for r in weak_outliers)
        and len(weak_outliers)<=.15*len(measured)
        and abs(max(r["residual_deg"] for r in weak_outliers)-after["max_deg"])<1e-6
        and (fit.get("primary_zero_lock") or {}).get("status")=="PASS")
    checks={
        "corroborated_anchors":fit.get("fit_basis")=="CORROBORATED" and len(anchors)==2 and len(set(anchors))==2 and all(
            i in by_id and by_id[i].get("classification")=="CORROBORATED_VERTICAL_CANDIDATE"
            and finite_le(by_id[i].get("residual_deg"),.45) and finite_le((projected.get(i) or {}).get("residual_deg"),.15) for i in anchors),
        "independent_support":len(set(fit.get("independent_support_ids",[]))-set(anchors))>=6
            and metrics(fit.get("independent_support_metrics"),.45,1.25,1.55)
            and metrics(fit.get("corroborated_projected_metrics"),.45,1.25,1.55),
        "measured_coverage":len(active)>=8 and len(strong_measured)>=8 and len(measured)>=.75*len(active)
            and len(strong_measured)>=.75*len(strong) and len({r.get("band") for r in strong_measured})>=2,
        "measured_angles":(metrics(after,.45,1.25,1.55) or diagnostic_ok) and metrics(qa.get("corroborated_after"),.45,1.25,1.55)
            and isinstance(before.get("median_deg"),(int,float)) and before["median_deg"]>0
            and after["median_deg"]<=.20*before["median_deg"],
        "horizon":h.get("status")=="AGREES" and isinstance(h.get("projected_line",{}).get("tilt_deg"),(float,int))
            and finite_le(abs(h["projected_line"]["tilt_deg"]),.45)
            and (hq.get("status")=="PASS" or (hq.get("status")=="HOLD" and ind.get("status")=="UNVERIFIED"
                and ind.get("reason")=="MATCHED_FAMILY_INSUFFICIENT")),
        "frozen_exclusions":set(qa.get("excluded_ids",[]))==set((fit.get("source_angle_filter") or {}).get("excluded_ids",[]))
            and not (set(anchors)&set(qa.get("excluded_ids",[]))) and len({r.get("id") for r in rows})==len(rows),
    }
    return {"policy":AUTO_ACCEPTANCE_POLICY,"status":"PASS" if all(checks.values()) else "HOLD",
            "checks":{k:bool(v) for k,v in checks.items()},
            "output_horizon_independently_verified":hq.get("status")=="PASS",
            "diagnostic_outlier_policy":"BOUNDED_UNCLASSIFIED_V1" if diagnostic_ok else "STANDARD",
            "diagnostic_outlier_ids":[r["id"] for r in weak_outliers],
            "measurement_coverage":{"active":len(active),"measured":len(measured),"corroborated":len(strong),"corroborated_measured":len(strong_measured)}}


def apply(rgb16,registry,focal_35mm,report=lambda *_:None):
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
    # Announce transformation only after the source guides and excluded angles
    # have been locked and the full-extent matrix has passed the canvas checks.
    report("geometry_correction",55)
    candidate=cv2.warpPerspective(rgb16,M,(w,h),flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT,borderValue=(32768,32768,32768))
    candidate[mask==0]=32768
    source_small=cv2.resize(rgb16,(max(1,round(w*min(1.,1800/max(w,h)))),max(1,round(h*min(1.,1800/max(w,h))))),interpolation=cv2.INTER_AREA)
    white=max(float(np.percentile(source_small,99.5)),1.)
    qa=measure_output(candidate,mask,registry,M,white=white,
        excluded_ids=fit["source_angle_filter"]["excluded_ids"],primary_ids=fit["primary_pair"]["ids"])
    changed=sum(float(np.abs(candidate[y:y+128].astype(np.int32)-rgb16[y:y+128].astype(np.int32)).sum(dtype=np.float64)) for y in range(0,h,128))/(rgb16.size*65535.)
    # Re-detect the horizon independently on actual output pixels, excluding fill.
    horizon=fit.get("horizon") or {}
    horizon_qa={"status":"UNVERIFIED","policy":HORIZON_POLICY,
        "reason":"NO_INDEPENDENT_SOURCE_HORIZON"}
    if horizon.get("status")=="AGREES":
        from editorial_auto_perspective_analysis import analyze
        observed={profile:analyze(candidate,valid_mask=mask,profile=profile) for profile in PROFILES[:2]}
        K=np.asarray(fit["intrinsics"],float)
        camera_out=(M@np.linalg.inv(np.asarray(fit["model_homography"],float)))@K
        output_segments=_horizon_segments(observed,w,h)
        independent_global=estimate_horizon(output_segments,camera_out,w,h)
        independently=measure_matched_horizon(output_segments,horizon["independent_source"]["families"],M,camera_out,w,h,image=candidate,mask=mask)
        horizon_qa={"policy":HORIZON_POLICY,"status":"HOLD","independent_output":independently,
                    "global_output_observation":independent_global}
        if independently["status"]=="HYPOTHESIS":
            normal=np.asarray(independently["normal"],float)
            line=_horizon_geometry(_horizon_line(normal,camera_out),w,h)
            pitch=math.degrees(math.atan2(abs(normal[2]),normal[1]))
            horizon_qa.update(output_line=line,residual_pitch_deg=pitch)
            if abs(line["tilt_deg"])<=.45 and pitch<=1.05:horizon_qa["status"]="PASS"
    elif horizon.get("status")=="HOLD":
        horizon_qa={"policy":HORIZON_POLICY,"status":"HOLD","reason":"SOURCE_HORIZON_CONFLICT"}
    qa["horizon"]=horizon_qa
    visual_standard=evaluate_visual_standard(fit,qa)
    strict=fit["model_gate"]=="PASS" and qa["status"]=="PASS" and horizon_qa["status"]!="HOLD"
    accepted=(strict or visual_standard["status"]=="PASS") and changed>=.002
    proof["geometry_acceptance"]={**visual_standard,"decision":"AUTO_ACCEPTED" if accepted else "HOLD",
        "basis":"STRICT_MEASURED_QA" if strict else AUTO_ACCEPTANCE_POLICY}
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
    registry["horizon_segments_norm"]=(_horizon_segments(observations,w,h)/[w,h]).reshape(-1,4).tolist()
    candidate,proof=apply(rgb16,registry,focal,report=report)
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
        "geometry_acceptance":proof.get("geometry_acceptance"),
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
        "selection_rule":"TWO_CLEAR_VERTICAL_GUIDES_AND_HORIZON_INDEPENDENT_QA",
        "source_pixels_modified_by_analysis":False,"HDR_applied":False,
        "generative_processing":False,"human_visual_QA":"PENDING"}
