"""Plumb-line guard: compare curvature of the SAME measured edge samples.

A projective transform maps straight lines to straight lines; radial optical
distortion bends them. EXIF identifies a lens, but does not establish whether
a rendered JPEG still needs that lens's correction.

Coordinates are normalized by half the image diagonal. Measurements are
dimensionless (reported as fraction of full image diagonal). Curvature is
evaluated on spatially distributed long, almost straight contour arcs. This
is not semantic recognition of a building or a proof that every line is straight.
"""
from __future__ import annotations
import math
import cv2
import numpy as np

POLICY="PLUMB_LINE_GUARD_V1"
TOLERANCE=.00065
MAX_EDGE=1400

def _fit(points):
    center=points.mean(axis=0)
    _,_,v=np.linalg.svd(points-center,full_matrices=False)
    axis=v[0]
    along=(points-center)@axis
    orth=(points-center)@np.array([-axis[1],axis[0]])
    span=float(np.ptp(along))
    return span,along,orth

def _metric(points):
    if not np.all(np.isfinite(points)):return float("inf")
    span,t,d=_fit(points)
    if span<.10:return float("inf")
    return float(np.quantile(np.abs(d),.90))/2

def extract(rgb,valid_mask=None):
    """Trace real connected contours, not straight LSD segment proxies."""
    h,w=rgb.shape[:2];scale=min(1.,MAX_EDGE/max(h,w))
    sw,sh=max(1,round(w*scale)),max(1,round(h*scale))
    small=cv2.resize(rgb,(sw,sh),interpolation=cv2.INTER_AREA)
    if small.dtype==np.uint16:
        lum=cv2.cvtColor(small,cv2.COLOR_RGB2GRAY).astype(np.float32)
        top=max(float(np.quantile(lum,.98)),1)
        gray=np.uint8(np.rint(np.clip(lum/top,0,1)**.65*255))
    else:gray=cv2.cvtColor(small,cv2.COLOR_RGB2GRAY)
    gray=cv2.GaussianBlur(gray,(3,3),.65)
    edges=cv2.Canny(gray,35,100,L2gradient=True)
    mask=None
    if valid_mask is not None:
        mask=cv2.resize(valid_mask.astype(np.uint8),(sw,sh),interpolation=cv2.INTER_NEAREST)
        mask=cv2.erode((mask>0).astype(np.uint8),np.ones((13,13),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0)
        edges[mask==0]=0
    # Ignore artificial frame/replicated boundary lines.
    edges[:6]=0;edges[-6:]=0;edges[:,:6]=0;edges[:,-6:]=0
    contours,_=cv2.findContours(edges,cv2.RETR_LIST,cv2.CHAIN_APPROX_NONE)
    diag=math.hypot(sw,sh);unit=diag/2;center=np.array([(sw-1)/2,(sh-1)/2])
    candidates=[]
    for contour in sorted(contours,key=len,reverse=True)[:350]:
        xy=contour.reshape(-1,2)
        if len(xy)<.13*diag:continue
        approx=cv2.approxPolyDP(contour,.008*diag,True).reshape(-1,2)
        if not 2<=len(approx)<=60:continue
        # Retain curved samples between polygon corner anchors.
        indices=sorted(set(int(np.argmin(np.sum((xy.astype(float)-a)**2,axis=1))) for a in approx))
        if len(indices)<2:continue
        for start,end in zip(indices,indices[1:]+[indices[0]+len(xy)]):
            seg=xy[np.arange(start,end+1)%len(xy)]
            if len(seg)<20:continue
            p=(seg.astype(float)-center)/unit
            span,t,d=_fit(p)
            if span<.26 or np.ptp(d)>min(.065,.065*span):continue
            # Reject loops, switchbacks, and hard corners, then sample uniformly
            # along the chord to avoid overweighting pixel staircases.
            chord=np.linalg.norm(p[-1]-p[0])
            if chord<.85*span:continue
            order=np.argsort(t);ts=t[order];pp=p[order]
            targets=np.linspace(ts[0],ts[-1],33)
            q=np.stack([np.interp(targets,ts,pp[:,i]) for i in range(2)],axis=1)
            _,_,delta=_fit(q)
            if np.quantile(np.abs(np.diff(delta,n=2)),.9)>.008:continue
            mid=q.mean(axis=0);direction=q[-1]-q[0]
            orient="H" if abs(direction[0])>=abs(direction[1]) else "V"
            # Radial curvature is near zero for lines through the optical center.
            normal=np.array([-direction[1],direction[0]])/np.linalg.norm(direction)
            if abs(mid@normal)<.12:continue
            # Deduplicate paired Canny edges and multiple overlapping contour runs.
            cell=(orient,int(np.floor(mid[0]/.17)),int(np.floor(mid[1]/.17)))
            candidates.append((span,cell,q))
    picked={}
    for span,cell,q in sorted(candidates,key=lambda x:x[0],reverse=True):
        if cell not in picked:picked[cell]=q
    return list(picked.values())[:64]

def radial(points,k):
    return points*(1+k*np.sum(points*points,axis=1,keepdims=True))

def _sensitive(lines):
    # Short segments can appear straight even on a severely curved facade.
    # Require the chord to have enough radial leverage to measure distortion
    # at this proxy resolution, rather than count numerous tiny fragments.
    selected=[]
    for p in lines:
        chord=np.linspace(p[0],p[-1],33)
        if _metric(radial(chord,.10))>=.00085:
            selected.append(p)
    return selected

def _distributed(lines):
    if len(lines)<8:return False
    centers=np.asarray([p.mean(axis=0) for p in lines])
    directions=np.asarray([p[-1]-p[0] for p in lines])
    horizontal=np.abs(directions[:,0])>=np.abs(directions[:,1])
    return bool(np.sum(horizontal)>=3 and np.sum(~horizontal)>=3 and np.ptp(centers[:,0])>=.55 and np.ptp(centers[:,1])>=.40)

def _stats(lines,transform):
    return np.asarray([_metric(transform(p)) for p in lines])

def _partition(lines):
    # Both orientations distributed between training and independent validation.
    groups=[[],[]]
    for p in lines:
        d=p[-1]-p[0];groups[int(abs(d[1])>abs(d[0]))].append(p)
    train=[];hold=[]
    for g in groups:
        g.sort(key=lambda p:tuple(p.mean(axis=0)))
        train.extend(g[::2]);hold.extend(g[1::2])
    return train,hold

def audit(lines):
    """Detect coherent signed curvature using a bounded radial hypothesis.
    The fit is evidence only; it is not applied in this function."""
    detected_count=len(lines)
    lines=_sensitive(lines)
    ev={"policy":POLICY,"line_count":len(lines),"detected_line_count":detected_count,"tolerance_fraction":TOLERANCE}
    if not _distributed(lines):
        return {**ev,"status":"UNVERIFIED","reason":"INSUFFICIENT_DISTRIBUTED_CURVED_LINE_EVIDENCE"}
    train,hold=_partition(lines)
    if len(hold)<4:return {**ev,"status":"UNVERIFIED","reason":"INSUFFICIENT_INDEPENDENT_LINES"}
    base=_stats(lines,lambda x:x);base_t=_stats(train,lambda x:x);base_h=_stats(hold,lambda x:x)
    ev.update(median_deviation_fraction=float(np.median(base)),p90_deviation_fraction=float(np.quantile(base,.9)),
              validation_line_count=len(hold))
    if np.quantile(base,.75)<=TOLERANCE:
        return {**ev,"status":"STRAIGHT_WITHIN_MEASURED_TOLERANCE"}
    ks=np.linspace(-.10,.10,81)
    score=lambda k:float(np.median(_stats(train,lambda x:radial(x,k))))
    k=float(min(ks,key=score))
    ct=_stats(train,lambda x:radial(x,k));ch=_stats(hold,lambda x:radial(x,k))
    improvement=float(1-np.median(ch)/max(np.median(base_h),1e-9))
    ratio=float(np.mean(ch<base_h*.85))
    ev.update(candidate_radial_coefficient=k,validation_improvement=improvement,
              validation_support=ratio,validation_before=float(np.median(base_h)),validation_after=float(np.median(ch)))
    if abs(k)>=.0075 and improvement>=.30 and ratio>=.65 and np.median(ct)<=.75*np.median(base_t) and np.median(base_h)>TOLERANCE:
        return {**ev,"status":"RESIDUAL_CURVATURE_DETECTED","reason":"COHERENT_RADIAL_BEND_ON_INDEPENDENT_LINES"}
    return {**ev,"status":"UNVERIFIED","reason":"CURVATURE_NOT_SEPARABLE_FROM_SCENE_STRUCTURE"}

def choose_profile(lines,forward):
    """Choose zero or bounded calibrated strength by same-line validation.
    forward(points, strength) maps source samples to candidate output samples."""
    initial=audit(lines)
    lines=_sensitive(lines)
    proof={"policy":POLICY,"before":initial,"selected_strength":0.0}
    if not _distributed(lines):
        return 0.,{**proof,"status":"UNVERIFIED","reason":"JPEG_CORRECTION_NOT_JUSTIFIED"}
    train,hold=_partition(lines)
    base_t=_stats(train,lambda p:p);base_h=_stats(hold,lambda p:p)
    if initial["status"]=="STRAIGHT_WITHIN_MEASURED_TOLERANCE":
        return 0.,{**proof,"status":"IDENTITY_PRESERVED","reason":"SOURCE_LINES_ALREADY_STRAIGHT"}
    strengths=np.arange(0.,1.001,.125)
    score=lambda s:float(np.median(_stats(train,lambda p:forward(p,s))))
    selected=float(min(strengths,key=score))
    if selected==0:return 0.,{**proof,"status":"IDENTITY_PRESERVED","reason":"PROFILE_DOES_NOT_IMPROVE_LINE_STRAIGHTNESS"}
    ct=_stats(train,lambda p:forward(p,selected));ch=_stats(hold,lambda p:forward(p,selected))
    imp=float(1-np.median(ch)/max(np.median(base_h),1e-9))
    support=float(np.mean(ch<=base_h*.90))
    if not np.all(np.isfinite(ch)) or not np.all(np.isfinite(ct)):
        return 0.,{**proof,"status":"IDENTITY_PRESERVED","reason":"PROFILE_INVERSION_NOT_VERIFIED"}
    proof.update(validation_before=float(np.median(base_h)),validation_after=float(np.median(ch)),
                 validation_improvement=imp,validation_support=support,validation_line_count=len(hold))
    if not (np.all(np.isfinite(ch)) and imp>=.20 and support>=.60 and np.median(ct)<=.80*np.median(base_t) and
            np.quantile(ch,.9)<=np.quantile(base_h,.9)*1.05):
        return 0.,{**proof,"status":"IDENTITY_PRESERVED","reason":"PROFILE_REJECTED_BY_INDEPENDENT_LINE_QA"}
    proof.update(status="PROFILE_VALIDATED",selected_strength=selected)
    return selected,proof

def profile_forward_mapper(coords,w,h):
    """Invert the sampled inverse Lensfun remap for sparse source edge samples.
    Bilinear grid interpolation and fixed point inversion; verify residual.
    The output used for raster application is the same scaled inverse map."""
    grid=np.asarray(coords,np.float32)
    gh,gw=grid.shape[:2]
    xx,yy=np.meshgrid(np.linspace(0,w-1,gw,dtype=np.float32),np.linspace(0,h-1,gh,dtype=np.float32))
    displacement=grid-np.stack([xx,yy],axis=2)
    unit=math.hypot(w,h)/2;center=np.array([(w-1)/2,(h-1)/2])
    def forward(points,strength):
        source=points*unit+center
        estimate=source.copy()
        def delta(q):
            x=np.float32(q[:,0]*(gw-1)/(w-1)).reshape(1,-1)
            y=np.float32(q[:,1]*(gh-1)/(h-1)).reshape(1,-1)
            return cv2.remap(displacement,x,y,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE).reshape(-1,2)
        for _ in range(16):
            estimate=source-strength*delta(estimate)
        if np.max(np.linalg.norm(estimate+strength*delta(estimate)-source,axis=1))>max(.7,.0002*unit):
            return np.full_like(points,np.nan)
        return (estimate-center)/unit
    return forward

def review_image(rgb,valid_mask=None):
    return audit(extract(rgb,valid_mask))


def _radial_inverse(w,h,k,zoom,y0,y1):
    cx,cy=(w-1)/2,(h-1)/2;unit=math.hypot(w,h)/2
    yy,xx=np.mgrid[y0:y1,0:w].astype(np.float32)
    u=(xx-cx)/(unit*zoom);v=(yy-cy)/(unit*zoom)
    r=np.sqrt(u*u+v*v)
    z=r.copy()
    for _ in range(10):
        z-=(z+k*z*z*z-r)/(1+3*k*z*z)
    factor=np.divide(z,r,out=np.ones_like(z),where=r>1e-8)
    mx=u*factor*unit+cx;my=v*factor*unit+cy
    valid=np.isfinite(mx)&np.isfinite(my)&(mx>=-1e-4)&(my>=-1e-4)&(mx<=w-1+1e-4)&(my<=h-1+1e-4)
    return mx,my,valid

def correct_residual(rgb,previous_crop=0.):
    """Correct a measured radial residual only on independently validated evidence.
    If no safe no-hole remap exists, leave pixels unchanged and declare HOLD.
    """
    lines=extract(rgb);before=audit(lines)
    proof={"policy":POLICY,"before":before,"status":"NOT_APPLIED","crop_area_fraction":0.0}
    if before["status"]!="RESIDUAL_CURVATURE_DETECTED":
        return rgb,proof
    h,w=rgb.shape[:2];k=float(before["candidate_radial_coefficient"])
    zoom=None
    for z in np.linspace(1.,1.115,24):
        # Analytic inverse mapping sampled along the entire four borders.
        f=min(1.,256/max(w,h));sw,sh=max(2,round(w*f)),max(2,round(h*f))
        _,_,valid=_radial_inverse(sw,sh,k,float(z),0,sh)
        if valid.all() and 1-(1-previous_crop)/(z*z)<=.20:
            zoom=float(z);break
    if zoom is None:
        return rgb,{**proof,"status":"HOLD","reason":"RADIAL_CROP_LIMIT"}
    out=np.empty_like(rgb)
    for y in range(0,h,192):
        end=min(y+192,h);mx,my,valid=_radial_inverse(w,h,k,zoom,y,end)
        if not valid.all():return rgb,{**proof,"status":"HOLD","reason":"RADIAL_REMAP_REQUIRES_CANVAS"}
        out[y:end]=cv2.remap(rgb,np.clip(mx,0,w-1),np.clip(my,0,h-1),cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    # Independent re-detection on the actual output, not merely transformed
    # input points, must corroborate the mathematical fit.
    after=review_image(out)
    proof.update(after=after,radial_coefficient=k,zoom=zoom)
    if after["status"]!="STRAIGHT_WITHIN_MEASURED_TOLERANCE":
        return rgb,{**proof,"status":"HOLD","reason":"RESIDUAL_LINE_REDETECTION_NOT_CONFIRMED"}
    if after["median_deviation_fraction"]>=before["median_deviation_fraction"]*.75:
        return rgb,{**proof,"status":"HOLD","reason":"RESIDUAL_LINE_IMPROVEMENT_NOT_CONFIRMED"}
    proof.update(status="APPLIED",crop_area_fraction=1-1/zoom**2,
                 geometry_transform="RADIAL_PLUMB_LINE_CORRECTION",HDR_applied=False,generative_processing=False)
    return out,proof
