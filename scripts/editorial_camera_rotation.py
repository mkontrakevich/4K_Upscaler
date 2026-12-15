"""Experimental physical camera rotation; diagnostic only, never automatic approval."""
from __future__ import annotations
import math
import cv2
import numpy as np

POLICY="CAMERA_ROTATION_DIAGNOSTIC_V1"

def detect(image, white):
    rgb=np.uint8(np.rint(np.clip(image.astype(np.float32)/white*.96,0,1)**(1/2.2)*255))
    gray=cv2.createCLAHE(clipLimit=2.,tileGridSize=(8,8)).apply(cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY))
    found=cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(gray)[0]
    h,w=gray.shape
    lines=[]
    for p in ([] if found is None else found.reshape(-1,2,2)):
        p=np.asarray(p,float)
        if p[1,1]<p[0,1]:p=p[::-1]
        d=p[1]-p[0]
        if d[1]>=.065*h and abs(d[0])<=.23*d[1]:lines.append(p)
    # Retain global evidence, then search overlapping native-pixel width bands.
    # Shorter segments are additional hypotheses, never semantic exclusions.
    global_lines=sorted(lines,key=lambda p:p[1,1]-p[0,1],reverse=True)[:120]
    local=[]
    for band in range(5):
        lo=max(0,int((band/5-.06)*w));hi=min(w,int(((band+1)/5+.06)*w))
        tile=gray[:,lo:hi].copy()
        raw=cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(tile)[0]
        candidates=[]
        for p in ([] if raw is None else raw.reshape(-1,2,2)):
            p=np.asarray(p,float)+[lo,0]
            if p[1,1]<p[0,1]:p=p[::-1]
            d=p[1]-p[0]
            if d[1]<.035*h or abs(d[0])>.23*d[1]:continue
            if min(4,max(0,int(5*p[:,0].mean()/w)))!=band:continue
            candidates.append(p)
        local.extend(distinct_tracks(candidates,w,h)[:24])
    # Independent edge-based proposals: recover fragmented low-contrast structures.
    # Preserve all existing hypotheses; never classify a Hough line as architectural.
    edges=cv2.Canny(gray,35,105,L2gradient=True)
    extra=[]
    for band in range(5):
        lo=max(0,int((band/5-.06)*w));hi=min(w,int(((band+1)/5+.06)*w))
        raw=cv2.HoughLinesP(edges[:,lo:hi].copy(),1,np.pi/720,threshold=25,
                            minLineLength=max(20,int(.035*h)),maxLineGap=max(3,int(.012*h)))
        candidates=[]
        for p in ([] if raw is None else raw.reshape(-1,2,2)):
            p=np.asarray(p,float)+[lo,0]
            if p[1,1]<p[0,1]:p=p[::-1]
            d=p[1]-p[0]
            if d[1]<.035*h or abs(d[0])>.23*d[1]:continue
            if min(4,max(0,int(5*p[:,0].mean()/w)))!=band:continue
            candidates.append(p)
        extra.extend(distinct_tracks(candidates,w,h)[:12])
    return np.array(global_lines+local+extra,float).reshape(-1,2,2)

def distinct_tracks(lines,w,h):
    tracks=[]
    for p in sorted(lines,key=lambda p:p[1,1]-p[0,1],reverse=True):
        dx,dy=p[1]-p[0]
        if dy<=0:continue
        slope=dx/dy;x=p[0,0]+slope*(.5*h-p[0,1])
        if any(abs(x-a)<.012*w and abs(slope-b)<.025 for a,b,_ in tracks):continue
        tracks.append((x,slope,p))
    return np.array([p for _,_,p in tracks],float).reshape(-1,2,2)

def angles(lines):
    d=lines[:,1]-lines[:,0]
    return np.degrees(np.arctan2(np.abs(d[:,0]),np.abs(d[:,1])))

def model(gravity,K):
    if gravity[1]<0:gravity=-gravity
    pitch=math.atan2(-gravity[2],gravity[1])
    roll=math.atan2(gravity[0],math.hypot(gravity[1],gravity[2]))
    if abs(math.degrees(pitch))>12 or abs(math.degrees(roll))>6:return None
    cp,sp=math.cos(pitch),math.sin(pitch);cr,sr=math.cos(roll),math.sin(roll)
    R=np.array([[cr,-sr,0],[sr,cr,0],[0,0,1.]])@np.array([[1.,0,0],[0,cp,-sp],[0,sp,cp]])
    return K@R@np.linalg.inv(K),[math.degrees(pitch),math.degrees(roll)]

def project(lines,H):
    return cv2.perspectiveTransform(lines.reshape(-1,1,2),H).reshape(lines.shape)

def metrics(errors):
    return {"count":len(errors),"median_deg":float(np.median(errors)),"p90_deg":float(np.quantile(errors,.9)),"max_deg":float(np.max(errors))} if len(errors) else None

def fit(lines,w,h,focal_35mm):
    # Approximate diagonal field of view, not a measured camera calibration.
    if not isinstance(focal_35mm,(float,int)) or not 10<=focal_35mm<=100:return None,{"reason":"FOCAL_LENGTH_UNAVAILABLE"}
    p=distinct_tracks(lines,w,h)
    if len(p)<8:return None,{"reason":"INSUFFICIENT_DISTINCT_TRACKS","tracks":len(p)}
    f=math.hypot(w,h)*focal_35mm/math.hypot(36,24)
    K=np.array([[f,0,(w-1)/2],[0,f,(h-1)/2],[0,0,1.]])
    rays=np.concatenate([p,np.ones(p.shape[:2]+(1,))],axis=2)@np.linalg.inv(K).T
    normals=np.cross(rays[:,0],rays[:,1]);normals/=np.maximum(np.linalg.norm(normals,axis=1)[:,None],1e-12)
    mid=p.mean(axis=1);bins=np.minimum(4,(mid[:,0]/w*5).astype(int));best=None
    for i in range(len(p)):
        for j in range(i+1,len(p)):
            if abs(mid[i,0]-mid[j,0])<.15*w:continue
            g=np.cross(normals[i],normals[j]);norm=np.linalg.norm(g)
            if norm<1e-9:continue
            trial=model(g/norm,K)
            if trial is None:continue
            H,rot=trial;err=angles(project(p,H));keep=err<=1.2
            if int(keep.sum())<6:continue
            groups=len(set(bins[keep]));span=float(np.ptp(mid[keep,0])/w)
            if groups<3 or span<.35:continue
            score=(groups,int(sum(min(3,np.sum(keep&(bins==b))) for b in range(5))),int(keep.sum()),-float(np.median(err[keep])))
            if best is None or score>best[0]:best=(score,H,rot,keep,(i,j))
    if best is None:return None,{"reason":"NO_DISTRIBUTED_CAMERA_ROTATION","tracks":len(p)}
    _,H,rot,keep,seeds=best
    before=angles(p);after=angles(project(p,H));nonseed=np.ones(len(p),bool);nonseed[list(seeds)]=False
    ev={"policy":POLICY,"status":"DIAGNOSTIC_ONLY","calibration":"APPROXIMATE_EXIF_35MM_EQUIVALENT_DIAGONAL",
        "focal_35mm":float(focal_35mm),"focal_px":f,"pitch_roll_deg":rot,"detected_segments":len(lines),
        "distinct_tracks":len(p),"consensus_tracks":int(keep.sum()),"consensus_threshold_deg":1.2,
        "source_metrics":metrics(before),"projected_all_metrics":metrics(after),"projected_consensus_metrics":metrics(after[keep]),
        "nonseed_metrics":metrics(after[nonseed]),"seed_indices":list(seeds),"consensus_x_bins":sorted(set(map(int,bins[keep]))),
        "consensus_x_span":float(np.ptp(mid[keep,0])/w),
        "tracks":[{"index":i,"xyxy_norm":(v/[w,h]).ravel().tolist(),"before_deg":float(b),"projected_deg":float(a),"consensus":bool(k)} for i,(v,b,a,k) in enumerate(zip(p,before,after,keep))],
        "warning":"Consensus is not semantic evidence; nonseed tracks are not independent validation; no automatic approval."}
    return H,ev

def preview(rgb16,focal_35mm):
    if rgb16.ndim!=3 or rgb16.shape[2]!=3 or rgb16.dtype!=np.uint16:raise ValueError("invalid_diagnostic_rgb16")
    h,w=rgb16.shape[:2];s=min(1.,1504/max(w,h));size=(round(w*s),round(h*s))
    small=cv2.resize(rgb16,size,interpolation=cv2.INTER_AREA);hh,ww=small.shape[:2]
    white=max(float(np.percentile(small[small>0],99.5)) if np.any(small>0) else 1.,1.)
    H,ev=fit(detect(small,white),ww,hh,focal_35mm)
    if H is None:return None,ev
    corners=np.array([[[0.,0.],[ww-1.,0.],[ww-1.,hh-1.],[0.,hh-1.]]]);den=corners.reshape(-1,2)@H[2,:2]+H[2,2]
    if np.min(np.abs(den))<1e-6 or np.min(den)*np.max(den)<=0:return None,{**ev,"reason":"INVALID_PROJECTIVE_DOMAIN"}
    q=cv2.perspectiveTransform(corners,H)[0];lo=q.min(0);hi=q.max(0);scale=min((ww-5)/(hi[0]-lo[0]),(hh-5)/(hi[1]-lo[1]),1.)
    if scale<.65:return None,{**ev,"reason":"FULL_EXTENT_FIT_LIMIT"}
    shift=(np.array([ww-1,hh-1])-(hi+lo)*scale)/2
    H=np.array([[scale,0,shift[0]],[0,scale,shift[1]],[0,0,1.]])@H
    mask=cv2.warpPerspective(np.ones((hh,ww),np.uint8),H,(ww,hh),flags=cv2.INTER_NEAREST)
    blank=1-float(mask.mean())
    if blank>.45:return None,{**ev,"reason":"FULL_EXTENT_BACKGROUND_LIMIT"}
    view, before, after = render_and_measure(small,white,H,mask,ev["tracks"])
    ev["spatial_qa"]=spatial_qa(ev["tracks"])
    ev["structural_evidence"]=structural_evidence(small,white,ev["tracks"])
    ev.update({"preview_dimensions":[ww,hh],"preview_homography":H.tolist(),"source_dimensions":[w,h],"blank_fraction":blank,
        "crop_fraction":0.,"redetected_before":metrics(before),"redetected_after":metrics(after),"redetection_count":len(after),
        "HDR_applied":False,"generative_processing":False,"human_visual_QA":"PENDING"})
    return view,ev


def render_and_measure(small,white,H,mask,tracks):
    """Same spatial matching and display for both competing camera models."""
    hh,ww=small.shape[:2]
    warped=cv2.warpPerspective(small,H,(ww,hh),flags=cv2.INTER_LINEAR)
    view=np.uint8(np.rint(np.clip(warped.astype(np.float32)/white*.96,0,1)**(1/2.2)*255));view[mask==0]=36
    gray=cv2.createCLAHE(clipLimit=2.,tileGridSize=(8,8)).apply(cv2.cvtColor(view,cv2.COLOR_RGB2GRAY))
    detected=cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(gray)[0]
    lsd=np.empty((0,2,2)) if detected is None else detected.reshape(-1,2,2).astype(float)
    # Detect independently on rendered pixels, never on projected source segments.
    edges=cv2.Canny(gray,35,105,L2gradient=True)
    hough=[]
    for band in range(5):
        lo=max(0,int((band/5-.06)*ww));hi=min(ww,int(((band+1)/5+.06)*ww))
        raw=cv2.HoughLinesP(edges[:,lo:hi].copy(),1,np.pi/720,threshold=25,
                            minLineLength=max(20,int(.035*hh)),maxLineGap=max(3,int(.012*hh)))
        for p in ([] if raw is None else raw.reshape(-1,2,2)):
            p=np.asarray(p,float)+[lo,0]
            if min(4,max(0,int(5*p[:,0].mean()/ww)))==band:hough.append(p)
    found=np.concatenate([lsd,np.asarray(hough,float).reshape(-1,2,2)])
    methods=["LSD"]*len(lsd)+["HOUGH"]*len(hough)
    used=set();after=[];before=[]
    # Spatial overlap, not target angle, chooses matches on the output pixels.
    for t in tracks:
        for key in ("redetected_deg","redetected_xyxy_norm","redetected_method"):t.pop(key,None)
        p=np.array(t["xyxy_norm"]).reshape(2,2)*[ww,hh];q=project(p[None],H)[0]
        d=q[1]-q[0];L=np.linalg.norm(d);u=d/max(L,1e-9);normal=np.array([-u[1],u[0]]);local=[]
        for j,v in enumerate(found):
            if j in used:continue
            if v[1,1]<v[0,1]:v=v[::-1]
            z=v-q[0];along=z@u;perp=np.abs(z@normal);overlap=max(0,min(along.max(),L)-max(along.min(),0))
            if overlap<.45*L or perp.max()>4:continue
            xy=np.rint(v).astype(int)
            if np.any(xy<0) or np.any(xy>=[ww,hh]):continue
            samples=np.rint(np.linspace(v[0],v[1],17)).astype(int)
            if not np.all(mask[samples[:,1],samples[:,0]]):continue
            local.append((float(perp.mean()+.8*(1-min(overlap/L,1))),j,v))
        if local:
            _,j,v=min(local,key=lambda item:item[0]);used.add(j);t["redetected_deg"]=float(angles(v[None])[0])
            t["redetected_method"]=methods[j]
            t["redetected_xyxy_norm"]=(v/[ww,hh]).ravel().tolist();before.append(t["before_deg"]);after.append(t["redetected_deg"])
    return view,before,after


def spatial_qa(tracks):
    """Report all detected tracks by source-width band; no residual-based exclusion."""
    bands=[]
    for i in range(5):
        group=[t for t in tracks if min(4,max(0,int(5*(t["xyxy_norm"][0]+t["xyxy_norm"][2])/2)))==i]
        measured=[t["redetected_deg"] for t in group if "redetected_deg" in t]
        m=metrics(measured)
        bands.append({"band":i,"source_count":len(group),"measured_count":len(measured),
            "missing_indices":[t["index"] for t in group if "redetected_deg" not in t],
            "metrics":m,"status":"UNVERIFIED" if len(measured)<2 or len(measured)!=len(group)
            else ("HOLD" if m["max_deg"]>1.2 or m["p90_deg"]>1.05 or m["median_deg"]>0.2 else "MEASURED_WITHIN_TARGET")})
    return {"policy":"ALL_TRACKS_FIVE_WIDTH_BANDS_V1","bands":bands,
        "status":"HOLD" if any(b["status"]!="MEASURED_WITHIN_TARGET" for b in bands) else "MEASURED_WITHIN_TARGET",
        "semantic_classification":"UNVERIFIED","approval":"NOT_GRANTED"}


def structural_evidence(image,white,tracks):
    """Source-only junction evidence; never infer semantic class from fit residual."""
    h,w=image.shape[:2]
    rgb=np.uint8(np.rint(np.clip(image.astype(np.float32)/white*.96,0,1)**(1/2.2)*255))
    gray=cv2.createCLAHE(clipLimit=2.,tileGridSize=(8,8)).apply(cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY))
    raw=cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(gray)[0]
    segments=[] if raw is None else raw.reshape(-1,2,2).astype(float)
    results=[]
    for t in tracks:
        p=np.array(t["xyxy_norm"]).reshape(2,2)*[w,h]
        d=p[1]-p[0];L=np.linalg.norm(d);u=d/max(L,1e-9)
        junctions=[]
        for v in segments:
            e=v[1]-v[0];length=np.linalg.norm(e)
            if length<.025*w or abs(np.dot(u,e)/max(length,1e-9))>.65:continue
            A=np.column_stack((d,-e))
            if abs(np.linalg.det(A))<1e-8:continue
            a,b=np.linalg.solve(A,v[0]-p[0])
            if not -.04<=a<=1.04 or not -.04<=b<=1.04:continue
            if any(abs(a-j)<.08 for j in junctions):continue
            junctions.append(float(a))
        results.append({"index":t["index"],"length_fraction":float(L/h),
            "cross_junction_count":len(junctions),"junction_positions":sorted(junctions),
            "classification":"STRUCTURAL_CANDIDATE" if len(junctions)>=2 and L>=.10*h else "UNKNOWN",
            "semantic_verified":False})
    return {"policy":"SOURCE_JUNCTION_EVIDENCE_V1","tracks":results,
        "exclusion_allowed":False,"warning":"Junctions can also occur on furniture or reflections; no semantic approval."}
