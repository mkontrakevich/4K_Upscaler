"""Masked canvas completion. The generated donor is never the technical master."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import cv2
import numpy as np
import tifffile

POLICY="MASKED_CANVAS_FILL_V1"
GRAY=32768
class FillHold(ValueError): pass
def require(ok,reason):
    if not ok: raise FillHold(reason)
def sha(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()
def mask_from_proof(rgb,plan):
    h,w=rgb.shape[:2]
    H=np.asarray(plan["homography"],np.float64)
    require(H.shape==(3,3) and np.all(np.isfinite(H)) and abs(np.linalg.det(H))>1e-8,"invalid_geometry_matrix")
    require((w,h)==(plan["width"],plan["height"]),"master_dimensions_changed")
    valid=cv2.warpPerspective(np.ones((h,w),np.uint8),H,(w,h),flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=0)
    missing=valid==0
    fraction=float(missing.mean())
    require(0<fraction<=.45 and abs(fraction-plan["background_fraction"])<.00000005,"canvas_mask_fraction_mismatch")
    for y in range(0,h,128):
        r=rgb[y:y+128];m=missing[y:y+128]
        require(not np.any(r[m]!=GRAY),"canvas_mask_intersects_original_pixels")
    if plan.get("mask_sha256"):
        require(hashlib.sha256(valid.tobytes()).hexdigest()==plan["mask_sha256"],"canvas_mask_sha_mismatch")
    return missing

def preflight(master,plan):
    require(sha(master)==plan["master_sha256"],"parent_master_sha_mismatch")
    with tifffile.TiffFile(master) as f:
        require(len(f.pages)==1 and f.pages[0].dtype==np.uint16 and f.pages[0].photometric.name=="RGB","invalid_master_TIFF")
        require(f.pages[0].shape==(plan["height"],plan["width"],3) and plan["width"]*plan["height"]<=50_000_000,"invalid_master_dimensions")
        rgb=f.pages[0].asarray()
    m=mask_from_proof(rgb,plan)
    return {"mask_verified":True,"background_fraction":float(m.mean())}

def proxy(image,max_edge=1600):
    h,w=image.shape[:2];s=min(1.,max_edge/max(h,w))
    return cv2.resize(image,(max(1,round(w*s)),max(1,round(h*s))),interpolation=cv2.INTER_AREA)

def display8(rgb,kind,white=None):
    if kind=="RASTER":return np.uint8(np.rint(rgb.astype(np.float32)/257))
    require(kind=="CAMERA_RAW" and isinstance(white,(int,float)) and 0<white<=1,"RAW_display_reference_missing")
    return np.uint8(np.rint(np.power(np.clip(rgb.astype(np.float32)/65535/white*.96,0,1),1/2.2)*255))
# Gemini 3 Pro Image nominal 4K native raster dimensions.
NATIVE_4K={"1:1":(4096,4096),"2:3":(3392,5056),"3:2":(5056,3392),
    "3:4":(3584,4800),"4:3":(4800,3584),"4:5":(3712,4608),
    "5:4":(4608,3712),"9:16":(3072,5504),"16:9":(5504,3072),"21:9":(6336,2688)}

def native_grid(w,h):
    ratio=min(NATIVE_4K,key=lambda k:abs(np.log((int(k.split(":")[0])/int(k.split(":")[1]))/(w/h))))
    a,b=map(int,ratio.split(":"))
    require(abs(np.log((a/b)/(w/h)))<=.012,"provider_native_aspect_ratio_not_supported")
    return ratio,NATIVE_4K[ratio]

ASPECT_POLICY="ASPECT_RATIO_LOCK_V2"

def fit_grid(w,h,gw,gh):
    # Pixel-edge coordinates: one scale for both axes, including fractional padding.
    scale=min(gw/w,gh/h)
    return scale,(gw-w*scale)/2.,(gh-h*scale)/2.

def prepare_reference(master,plan,out):
    """Prepare a separate, reversible model-grid reference, never resize the TECH master."""
    require(sha(master)==plan["master_sha256"],"parent_master_sha_mismatch")
    rgb=tifffile.imread(master)
    missing=mask_from_proof(rgb,plan)
    kind=plan["source_kind"];white=None
    if kind=="CAMERA_RAW":
        white=plan.get("raw_display_white")
        if white is None:
            # Compatibility for older masters whose preview used its own histogram.
            positive=rgb[np.any(rgb>0,axis=2)]
            white=max(float(np.percentile(positive,99.5))/65535,1/65535) if positive.size else 1.
            del positive
        require(isinstance(white,(int,float)) and 0<white<=1,"RAW_display_reference_invalid")
    ratio,(gw,gh)=native_grid(plan["width"],plan["height"])
    scale,px,py=fit_grid(rgb.shape[1],rgb.shape[0],gw,gh)
    transform=np.array([[scale,0.,px+(scale-1)/2],[0.,scale,py+(scale-1)/2]],np.float64)
    ref16=cv2.warpAffine(rgb,transform,(gw,gh),flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT,borderValue=(GRAY,GRAY,GRAY))
    del rgb
    ref=display8(ref16,kind,white)
    del ref16
    m=cv2.warpAffine(missing.astype(np.uint8),transform,(gw,gh),flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=1)>0
    if plan.get("seam_policy") in COLLAR_POLICIES:
        core,_,_=seed_transition(missing)
        m=cv2.warpAffine(core.astype(np.uint8),transform,(gw,gh),flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=1)>0
    ref[m]=128
    require(cv2.imwrite(str(out),ref[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,94]),"canvas_reference_encode_failed")
    return {"policy":ASPECT_POLICY,"aspect_ratio":ratio,"width":gw,"height":gh,"scale":scale,"padding_xy":[px,py],"bytes":out.stat().st_size,"sha256":sha(out)}


OBJECT_POLICY="OBJECT_AWARE_CANVAS_FILL_V1"
SEAM_OBJECT_V2="OBJECT_AWARE_SEAM_V2"
SEAM_LAYER_V3="SURFACE_LAYER_COMPOSITE_V3"
SEAM_LAYER_V4="INDEPENDENT_SURFACE_MATTES_V4"
LAYER_POLICIES=(SEAM_LAYER_V3,SEAM_LAYER_V4)
COLLAR_POLICIES=(SEAM_OBJECT_V2,*LAYER_POLICIES)

def seed_transition(base):
    """The original geometric boundary is not a protected object edge.
    Replace its interpolation-contaminated core and reserve a full feather."""
    h,w=base.shape
    feather=max(8,min(64,round(min(h,w)*.008)))
    core_width=max(4,round(min(h,w)*.003))
    distance=cv2.distanceTransform((~base).astype(np.uint8),cv2.DIST_L2,5)
    return distance<=core_width,distance<=core_width+2*feather,feather

def continuous_tone_field(source,donor,valid):
    """Match the accepted master across all reliable overlap, including
    object interiors. Use normalized convolution, never nearest-edge labels."""
    s=source.astype(np.float32);d=donor.astype(np.float32)
    delta=s-d
    g=cv2.cvtColor(s,cv2.COLOR_RGB2GRAY);dg=cv2.cvtColor(d,cv2.COLOR_RGB2GRAY)
    def gradient(x):
        return cv2.magnitude(cv2.Sobel(x,cv2.CV_32F,1,0),cv2.Sobel(x,cv2.CV_32F,0,1))
    weight=valid.astype(np.float32)/(1.+(gradient(g)+gradient(dg))/40.)
    require(np.any(valid),"CANVAS_TONE_CONTEXT_MISSING")
    anchor=np.clip(np.median(delta[valid],axis=0),-48.,48.).astype(np.float32)
    residual=np.clip(delta-anchor,-48.,48.)
    h,w=valid.shape
    size=(max(1,w//4),max(1,h//4))
    den0=cv2.resize(weight,size,interpolation=cv2.INTER_AREA)
    num0=cv2.resize(residual*weight[:,:,None],size,interpolation=cv2.INTER_AREA)
    result=np.broadcast_to(anchor,(size[1],size[0],3)).copy()
    for sigma in (max(3.,min(size)*.12),max(2.,min(size)*.035)):
        den=cv2.GaussianBlur(den0,(0,0),sigma)
        estimate=cv2.GaussianBlur(num0,(0,0),sigma)/np.maximum(den[:,:,None],1e-5)
        strength=den/(den+.06)
        result=result*(1-strength[:,:,None])+(anchor+estimate)*strength[:,:,None]
    return np.clip(cv2.resize(result,(w,h),interpolation=cv2.INTER_LINEAR),-64.,64.).astype(np.float32)

def extend_surface_ids(layers,seed):
    """Continue IDs into the missing canvas only; never label protected
    disconnected areas. The editable union remains independently verified."""
    result=layers.copy()
    if not np.any(layers):return result
    _,near=cv2.distanceTransformWithLabels((layers==0).astype(np.uint8),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
    table=np.zeros(int(near.max())+1,np.uint8)
    table[near[layers>0]]=layers[layers>0]
    result[seed]=table[near[seed]]
    return result

def guided_field(field,guide,radius=7):
    """Edge-aware smoothing of the *correction*, not of image content.
    On a homogeneous surface this removes coarse polygon outlines; real
    high-contrast boundaries are retained."""
    I=cv2.cvtColor(guide.astype(np.float32),cv2.COLOR_RGB2GRAY)/255.
    def mean(x):return cv2.boxFilter(x,-1,(2*radius+1,2*radius+1),normalize=True,borderType=cv2.BORDER_REPLICATE)
    m=mean(I);var=np.maximum(mean(I*I)-m*m,0)
    mp=mean(field);cov=mean(I[:,:,None]*field)-m[:,:,None]*mp
    a=cov/(var[:,:,None]+.0025)
    b=mp-a*m[:,:,None]
    return (mean(a)*I[:,:,None]+mean(b)).astype(np.float32)

def layered_tone_field(source,donor,valid,layers,seed,labels):
    """Each connected surface is calibrated using only its own overlap.
    Full-surface anchors avoid a fade to the wrong exposure at canvas edges.
    A smooth fallback is used only where there is no reliable surface sample."""
    h,w=valid.shape
    require(layers.shape==valid.shape,"CANVAS_SURFACE_LAYER_GRID")
    ids=extend_surface_ids(layers,seed)
    field=continuous_tone_field(source,donor,valid)
    # Fit low-frequency regional variations on a small grid. Hard assignment
    # is softened using actual image luminance, not polygon distance alone.
    size=(max(1,round(w*min(1.,420/max(w,h)))),max(1,round(h*min(1.,420/max(w,h)))))
    src=source.astype(np.float32);dn=donor.astype(np.float32)
    delta=src-dn
    lum=cv2.cvtColor(src,cv2.COLOR_RGB2GRAY)
    dlum=cv2.cvtColor(dn,cv2.COLOR_RGB2GRAY)
    def grad(g):return cv2.magnitude(cv2.Sobel(g,cv2.CV_32F,1,0),cv2.Sobel(g,cv2.CV_32F,0,1))
    reliability=1./(1.+(grad(lum)+grad(dlum))/32.)
    # Do not use clipped source highlights or near-black donor clipping
    # as reliable photometric measurements.
    reliability*=((np.max(src,axis=2)<251)&(np.max(dn,axis=2)<251))
    report=[]
    for index,name in enumerate(labels,1):
        region=ids==index
        samples=valid&(layers==index)&(reliability>.25)
        n=int(np.count_nonzero(samples))
        if n<24:
            report.append({"id":index,"label":name,"samples":n,"status":"FALLBACK"})
            continue
        anchor=np.clip(np.median(delta[samples],axis=0),-64.,64.).astype(np.float32)
        weights=reliability*samples
        den=cv2.resize(weights,size,interpolation=cv2.INTER_AREA)
        num=cv2.resize(np.clip(delta-anchor,-32,32)*weights[:,:,None],size,interpolation=cv2.INTER_AREA)
        sigma=max(2.,min(size)*.035)
        den=cv2.GaussianBlur(den,(0,0),sigma)
        num=cv2.GaussianBlur(num,(0,0),sigma)
        local=num/np.maximum(den[:,:,None],1e-5)
        local*=den[:,:,None]/(den[:,:,None]+.03)
        correction=anchor+cv2.resize(local,(w,h),interpolation=cv2.INTER_LINEAR)
        field[region]=correction[region]
        report.append({"id":index,"label":name,"samples":n,"status":"FIT","anchor_rgb":[float(x) for x in anchor]})
    return np.clip(guided_field(field,donor),-64.,64.),ids,report


def independent_surface_profiles(source,donor,valid,layers,edit,labels):
    """Estimate a separate transition profile for each connected material.
    A semantic mask assigns ownership, never grants write permission. The
    collar's unlabeled overlap gets the closest owning surface; unknown
    regions use a conservative profile. Measured texture drives the profile,
    not English/Russian label keywords or sky brightness."""
    ids=extend_surface_ids(layers,edit&(layers==0))
    lum=cv2.cvtColor(source.astype(np.float32),cv2.COLOR_RGB2GRAY)
    avg=cv2.GaussianBlur(lum,(0,0),2)
    texture=np.sqrt(np.maximum(0,cv2.GaussianBlur(lum*lum,(0,0),2)-avg*avg))
    dl=cv2.cvtColor(donor.astype(np.float32),cv2.COLOR_RGB2GRAY)
    dm=cv2.GaussianBlur(dl,(0,0),2)
    texture=np.maximum(texture,np.sqrt(np.maximum(0,cv2.GaussianBlur(dl*dl,(0,0),2)-dm*dm)))
    scale=np.ones((len(labels)+1,2),np.float32)
    rows=[]
    for index,name in enumerate(["unclassified collar",*labels]):
        region=ids==index
        samples=valid&region
        count=int(samples.sum())
        std=float(np.median(texture[samples])) if count>=24 else None
        # Smooth materials need a broad exposure transition. Textured
        # materials receive a longer master-detail retention transition.
        t=float(np.clip(((std if std is not None else 8.)-3.)/12.,0,1))
        scale[index]=[1.8-.8*t,1.8+.15*t]
        if np.any(region&edit):
            rows.append({"id":index,"label":name,"samples":count,
                         "texture_std":std,"tone_width_factor":float(scale[index,0]),
                         "detail_width_factor":float(scale[index,1]),
                         "profile":"SMOOTH" if t<.25 else "STRUCTURED" if t>.65 else "MIXED"})
    return ids,scale,rows

def surface_mattes(distance,ids,profiles,edit,core,feather):
    """Separate low/high spatial-frequency mattes for each surface, at
    native output resolution. Internal object boundaries are not treated
    as protected boundaries. All writes remain confined to edit."""
    widths=profiles[ids]*float(feather)
    a=np.clip(distance[:,:,None]/np.maximum(widths,1.),0.,1.)
    a=a*a*(3.-2.*a)
    a[~edit]=0.
    a[core]=1.
    return a[:,:,0],a[:,:,1]

def same_surface_detail(delta,ids,known):
    """Native-resolution local high-pass of donor-minus-master, never
    sampling gray seed or neighboring material. Four axial neighbors at
    each of two scales; bounded correction is applied only in overlap."""
    h,w=known.shape
    padded=np.pad(delta,((2,2),(2,2),(0,0)),mode="edge")
    owner=np.pad(ids,2,mode="edge")
    valid=np.pad(known,2,mode="edge")
    total=delta*4.;mass=np.full((h,w),4.,np.float32)
    for dy,dx,weight in ((1,0,2.),(-1,0,2.),(0,1,2.),(0,-1,2.),(2,0,1.),(-2,0,1.),(0,2,1.),(0,-2,1.)):
        ys=slice(2+dy,2+dy+h);xs=slice(2+dx,2+dx+w)
        accepted=(owner[ys,xs]==ids)&valid[ys,xs]&known
        a=accepted.astype(np.float32)*weight
        total+=padded[ys,xs]*a[:,:,None];mass+=a
    return delta-total/mass[:,:,None]

def compose_surface_strip(source,donor,ids,edit,core,distance,profiles,feather):
    """Two-band independent material composition in the native TIFF
    sample domain. Preserve actual master texture wherever the structure
    matte says so, while fitting the donor's low-frequency material tone."""
    tone,detail=surface_mattes(distance,ids,profiles,edit,core,feather)
    src=source.astype(np.float32)
    delta=donor.astype(np.float32)-src
    out=src+tone[:,:,None]*delta
    if np.any(np.abs(detail-tone)>.001):
        hi=same_surface_detail(delta,ids,~core)
        # Bound high-frequency compensation to avoid ringing or clipping
        # artifacts when the donor's texture is not perfectly registered.
        out+=((detail-tone)[:,:,None]*np.clip(hi,-2048.,2048.))
    out=np.uint16(np.rint(np.clip(out,0,65535)))
    out[~edit]=source[~edit]
    out[core]=donor[core]
    return out

def old_contour_surface_checks(output,donor,seed,ids,labels):
    """Check the obsolete geometry contour itself, not just the outer edit
    mask. In smooth donor neighborhoods a local jump should not appear
    on the seam. Natural contrast edges are not scored as tonal defects."""
    s=output.astype(np.float32);d=donor.astype(np.float32)
    pairs=[]
    for axis in (0,1):
        a=s[:-1] if axis==0 else s[:,:-1];b=s[1:] if axis==0 else s[:,1:]
        c=d[:-1] if axis==0 else d[:,:-1];e=d[1:] if axis==0 else d[:,1:]
        x=seed[:-1] if axis==0 else seed[:,:-1];y=seed[1:] if axis==0 else seed[:,1:]
        i=ids[:-1] if axis==0 else ids[:,:-1];j=ids[1:] if axis==0 else ids[:,1:]
        donor_jump=np.max(np.abs(c-e),axis=2)
        m=(x!=y)&(i==j)&(donor_jump<10.)
        pairs.append((i[m],np.maximum(0,np.max(np.abs(a-b),axis=2)[m]-donor_jump[m])))
    rows=[]
    for index,name in enumerate(["unclassified collar",*labels]):
        errors=[err[owner==index] for owner,err in pairs]
        values=np.concatenate(errors) if errors else np.zeros(0,np.float32)
        if values.size:
            med=float(np.median(values));p90=float(np.quantile(values,.9))
            rows.append({"id":index,"label":name,"crossings":int(values.size),
                         "median_excess_rgb":med,"p90_excess_rgb":p90,
                         "warning":bool(values.size>=12 and (med>5. or p90>12.))})
    return rows

def surface_overlap_qa(source,output,valid,edited,layers,labels):
    """Independent comparison with accepted master on existing smooth
    material, not the donor (which can itself carry a seam). Report each
    surface, including localized high-residual patches."""
    s=source.astype(np.float32);o=output.astype(np.float32)
    lum=cv2.cvtColor(s,cv2.COLOR_RGB2GRAY)
    mean=cv2.GaussianBlur(lum,(0,0),2)
    std=np.sqrt(np.maximum(0,cv2.GaussianBlur(lum*lum,(0,0),2)-mean*mean))
    err=np.mean(np.abs(o-s),axis=2)
    rows=[]
    for index,name in enumerate(labels,1):
        m=valid&edited&(layers==index)&(std<5)&(np.max(s,axis=2)<250)
        count=int(m.sum())
        if count<24:continue
        tile=[]
        # Retain bad local areas instead of hiding them in a frame median.
        for y in range(0,m.shape[0],32):
            for x in range(0,m.shape[1],32):
                a=m[y:y+32,x:x+32]
                if a.sum()>=24:tile.append(float(np.median(err[y:y+32,x:x+32][a])))
        med=float(np.median(err[m]));p90=float(np.quantile(err[m],.9))
        worst=max(tile,default=med)
        rows.append({"id":index,"label":name,"samples":count,"median_rgb":med,"p90_rgb":p90,"worst_tile_median_rgb":worst,"warning":bool(med>6 or worst>14)})
    return rows

def repair_seed_trace(display,seed,radius):
    """Suppress a narrow obsolete-contour imprint only with two-sided
    agreement. Natural edges crossing the contour must not be blurred."""
    if not seed.any() or seed.all():return display,0
    dist=cv2.distanceTransform(seed.astype(np.uint8),cv2.DIST_L2,5)-cv2.distanceTransform((~seed).astype(np.uint8),cv2.DIST_L2,5)
    band=np.abs(dist)<=max(2.,radius*.55)
    if not band.any():return display,0
    dy,dx=np.gradient(dist)
    mag=np.maximum(np.hypot(dx,dy),1e-4)
    yy,xx=np.nonzero(band)
    nx=dx[yy,xx]/mag[yy,xx];ny=dy[yy,xx]/mag[yy,xx]
    count=0
    for start in range(0,len(xx),16000):
        end=min(start+16000,len(xx));x=xx[start:end];y=yy[start:end]
        nxx=nx[start:end];nyy=ny[start:end];sd=dist[y,x]
        def side(sign):
            step=sign*radius-sd
            return cv2.remap(display,(x+nxx*step).astype(np.float32).reshape(-1,1),
                (y+nyy*step).astype(np.float32).reshape(-1,1),cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE).reshape(-1,3)
        left,right=side(-1),side(1)
        level=np.max(np.abs(left-right),axis=1)
        expected=left+(right-left)*np.clip((sd+radius)/(2*radius),0,1)[:,None]
        anomaly=np.max(np.abs(display[y,x]-expected),axis=1)
        strength=np.clip((12-level)/6,0,1)*np.clip((anomaly-4)/8,0,1)*np.clip(1-np.abs(sd)/(radius*.65),0,1)
        display[y,x]+=strength[:,None]*(expected-display[y,x]);count+=int(np.count_nonzero(strength>.25))
    return display,count

def connected_object_mask(base,manifest,grid,layer_map=None):
    """Rasterize semantic object contours, retaining only components adjoining seed.
    Contours are normalized native reference coordinates, not bounding boxes."""
    h,w=base.shape;gw,gh=grid
    scale,px,py=fit_grid(w,h,gw,gh)
    require(manifest.get("policy")==OBJECT_POLICY and manifest.get("confidence",0)>=.75,"CANVAS_OBJECT_ANALYSIS_UNCERTAIN")
    items=manifest.get("objects")
    require(isinstance(items,list) and len(items)<=40,"CANVAS_OBJECT_SCHEMA")
    union=base.copy();labels=[]
    # Smaller foreground objects take priority over broad overlapping surfaces.
    layer_sizes=np.full(base.shape,np.iinfo(np.int32).max,np.int32) if layer_map is not None else None
    # Adjacency tolerance is for quantization only; it is not the edit mask.
    radius=max(2,round(max(w,h)*.0015))
    near=cv2.dilate(base.astype(np.uint8),cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*radius+1,2*radius+1)))>0
    for item in items:
        require(isinstance(item,dict) and isinstance(item.get("label"),str) and item.get("confidence",0)>=.70,"CANVAS_OBJECT_CONTOUR_UNCERTAIN")
        poly=np.asarray(item.get("polygon"),np.float64)
        require(poly.ndim==2 and poly.shape[1]==2 and 3<=len(poly)<=160 and np.all(np.isfinite(poly)) and np.min(poly)>=0 and np.max(poly)<=1,"CANVAS_OBJECT_CONTOUR_INVALID")
        poly=np.rint((poly*np.array([gw,gh])-np.array([px,py]))/scale-.5).astype(np.int32)
        m=np.zeros((h,w),np.uint8);cv2.fillPoly(m,[poly],1)
        require(np.any(m),"CANVAS_OBJECT_CONTOUR_EMPTY")
        m=(m>0)&(~base)
        if not np.any(m&near):continue
        n,components,stats,_=cv2.connectedComponentsWithStats(m.astype(np.uint8),connectivity=8)
        ids=np.unique(components[m&near]);ids=ids[ids!=0]
        if not ids.size:continue
        selected=np.isin(components,ids)
        union|=selected
        labels.append(item["label"][:100])
        if layer_map is not None:
            area=int(np.count_nonzero(selected))
            take=selected&(layer_sizes>area)
            layer_map[take]=len(labels);layer_sizes[take]=area
    require(float(union.mean())<=.90,"CANVAS_OBJECT_PROTECTED_CONTEXT_INSUFFICIENT")
    require(not items or labels,"CANVAS_OBJECT_CONTACT_NOT_CONFIRMED")
    require(items or manifest.get("no_crossing_objects") is True,"CANVAS_OBJECT_ANALYSIS_INCOMPLETE")
    return union,labels

def prepare_object_mask(master,plan,manifest,folder):
    require(sha(master)==plan["master_sha256"] and manifest.get("master_sha256")==plan["master_sha256"],"CANVAS_OBJECT_MASTER_MISMATCH")
    rgb=tifffile.imread(master);base=mask_from_proof(rgb,plan);del rgb
    h,w=base.shape;_,(gw,gh)=native_grid(w,h)
    seam=plan.get("seam_policy")
    layers=np.zeros(base.shape,np.uint8) if seam in LAYER_POLICIES else None
    edit,labels=connected_object_mask(base,manifest,(gw,gh),layers)
    layer_receipt={}
    if seam in LAYER_POLICIES:
        # Keep a compact, separately verified surface map. IDs correspond to
        # labels, not to the geometric seed; it is not an edit permission mask.
        lp=cv2.resize(layers,(max(1,round(w*min(1.,1600/max(w,h)))),max(1,round(h*min(1.,1600/max(w,h))))),interpolation=cv2.INTER_NEAREST)
        path=folder/"surface-layers.png"
        require(cv2.imwrite(str(path),lp),"CANVAS_SURFACE_LAYER_ENCODE")
        layer_receipt={"layer_sha256":sha(path),"layer_count":len(labels)}
        del layers
    if seam in COLLAR_POLICIES:
        _,collar,feather=seed_transition(base)
        edit|=collar
        require(float(edit.mean())<=.90,"CANVAS_OBJECT_PROTECTED_CONTEXT_INSUFFICIENT")
    target=folder/"object-mask.png"
    require(cv2.imwrite(str(target),edit.astype(np.uint8)*255),"CANVAS_OBJECT_MASK_ENCODE")
    scale,px,py=fit_grid(w,h,gw,gh)
    T=np.array([[scale,0.,px+(scale-1)/2],[0.,scale,py+(scale-1)/2]],np.float64)
    native=cv2.warpAffine(edit.astype(np.uint8)*255,T,(gw,gh),flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=255)
    ref=folder/"object-mask-reference.png"
    require(cv2.imwrite(str(ref),native),"CANVAS_OBJECT_REFERENCE_ENCODE")
    return {"policy":OBJECT_POLICY,**({"seam_policy":seam,"seed_collar":True,"feather_px":feather} if seam in COLLAR_POLICIES else {}),**layer_receipt,"mask_sha256":sha(target),"reference_sha256":sha(ref),"reference_bytes":ref.stat().st_size,"base_fraction":float(base.mean()),"edit_fraction":float(edit.mean()),"labels":labels,"width":w,"height":h}

def verify_alignment(source,donor,missing):
    # Compare real architectural texture only, not the gray boundary or invented fill.
    h,w=source.shape[:2]
    valid=cv2.erode((~missing).astype(np.uint8)*255,np.ones((13,13),np.uint8))
    a=cv2.cvtColor(source,cv2.COLOR_RGB2GRAY);b=cv2.cvtColor(donor,cv2.COLOR_RGB2GRAY)
    sift=cv2.SIFT_create(nfeatures=3500)
    ka,da=sift.detectAndCompute(a,valid);kb,db=sift.detectAndCompute(b,valid)
    require(da is not None and db is not None and len(da)>=20 and len(db)>=20,"donor_alignment_evidence_missing")
    matches=cv2.BFMatcher().knnMatch(da,db,k=2)
    pairs=[m for pair in matches if len(pair)==2 for m,n in [pair] if m.distance<.72*n.distance]
    require(len(pairs)>=20,"donor_alignment_insufficient_matches")
    p=np.float32([ka[m.queryIdx].pt for m in pairs]);q=np.float32([kb[m.trainIdx].pt for m in pairs])
    H,inliers=cv2.findHomography(q,p,cv2.RANSAC,2.5)
    require(H is not None and inliers is not None and np.isfinite(H).all(),"donor_alignment_failed")
    support=inliers.ravel()>0;pts=p[support]
    require(len(pts)>=20 and support.mean()>=.60 and np.ptp(pts[:,0])>=.30*w and np.ptp(pts[:,1])>=.20*h,"donor_alignment_not_distributed")
    # Estimate a bounded similarity in the shared grid; only donor pixels are sampled.
    # Large reframing is still rejected, independently of registration.
    displacement=np.linalg.norm(p[support]-q[support],axis=1)
    diag=np.hypot(w,h)
    p90=float(np.quantile(displacement,.90))
    require(p90<=.012*diag,"donor_changed_framing")
    A,ok=cv2.estimateAffinePartial2D(p[support],q[support],method=cv2.RANSAC,ransacReprojThreshold=2.)
    require(A is not None and ok is not None and np.isfinite(A).all(),"donor_similarity_evidence_missing")
    scale=float(np.hypot(A[0,0],A[1,0]));angle=float(np.degrees(np.arctan2(A[1,0],A[0,0])))
    require(abs(scale-1)<=.012 and abs(angle)<=.5,"donor_similarity_out_of_bounds")
    fitted=p[support]@A[:,:2].T+A[:,2]
    post=float(np.quantile(np.linalg.norm(fitted-q[support],axis=1),.90))
    require(post<=max(2.5,.003*diag),"canvas_seam_registration_residual_hold")
    applied=p90>.45 and post+.2<p90
    if not applied:A=np.array([[1.,0.,0.],[0.,1.,0.]])
    return {"matched_features":int(len(pts)),"match_support":float(support.mean()),"alignment_p90_fraction":p90/diag,
        "registered_p90_proxy_px":post if applied else p90,"donor_similarity_applied":bool(applied),
        "donor_similarity_scale":scale,"donor_similarity_angle_deg":angle,"donor_sampling_matrix":A.tolist()}

def donor_sampling_maps(mx,my,A,pw,ph,dw,dh,w=None,h=None,policy=None,local=None):
    # Pixel-center convention and one direct interpolation from native donor.
    # Fade displacement only at the outer canvas boundary to avoid invalid pixels.
    dx=(A[0,0]-1)*mx+A[0,1]*my+A[0,2]
    dy=A[1,0]*mx+(A[1,1]-1)*my+A[1,2]
    edge=np.clip(np.minimum(np.minimum(mx+.5,pw-.5-mx),np.minimum(my+.5,ph-.5-my))/16.,0.,1.)
    if local is not None:
        dx=dx+local[:,:,0]
        dy=dy+local[:,:,1]
    xx=mx+dx*edge+.5
    yy=my+dy*edge+.5
    if policy==ASPECT_POLICY:
        _,(gw,gh)=native_grid(w,h)
        require(abs(np.log((dw/dh)/(gw/gh)))<=.002,"canvas_donor_native_grid_mismatch")
        scale,px,py=fit_grid(w,h,gw,gh)
        # Exact inverse of the reference grid; remove letterbox without integer crop.
        sx=(xx*w/pw*scale+px)*dw/gw-.5
        sy=(yy*h/ph*scale+py)*dh/gh-.5
    else:
        # Legacy donors were generated from a stretched reference. Do not invent padding.
        sx=xx*dw/pw-.5
        sy=yy*dh/ph-.5
    return sx.astype(np.float32),sy.astype(np.float32)

def seam_overlap_qa(source,donor,missing,measure_only=False):
    """Measure residual displacements close to the mask, not just global alignment."""
    a=cv2.cvtColor(source,cv2.COLOR_RGB2GRAY)
    b=cv2.cvtColor(donor,cv2.COLOR_RGB2GRAY)
    h,w=a.shape
    inner=cv2.distanceTransform((~missing).astype(np.uint8),cv2.DIST_L2,5)
    shifts=[];evidence=0;points=[]
    radius,search=7,6
    for y in range(16,h-16,16):
        for x in range(16,w-16,16):
            if not 14<=inner[y,x]<=55:continue
            t=a[y-radius:y+radius+1,x-radius:x+radius+1]
            if float(t.std())<8:continue
            r=b[y-radius-search:y+radius+search+1,x-radius-search:x+radius+search+1]
            corr=cv2.matchTemplate(r,t,cv2.TM_CCOEFF_NORMED)
            base=float(corr[search,search])
            _,peak,_,pos=cv2.minMaxLoc(corr)
            if not np.isfinite(peak) or peak<.88:continue
            evidence+=1
            if base>=.92 or peak-base<.07:shifts.append(0.);points.append((x,y,0.,0.));continue
            dx,dy=pos[0]-search,pos[1]-search
            shifts.append(float(np.hypot(dx,dy)));points.append((x,y,float(dx),float(dy)))
    bad=sum(x>3. for x in shifts)
    # A few repetitive textures can have ambiguous peaks; require several agreeing defects.
    if measure_only:return points
    require(bad<3 or bad/max(1,evidence)<=.12,"canvas_seam_local_residual_hold")
    return {"policy":"SEAM_OVERLAP_QA_V1","evidence_patches":evidence,"offset_p90_proxy_px":float(np.quantile(shifts,.90)) if shifts else None,"unresolved_patches":bad}

def local_seam_field(source,donor,missing):
    # Smooth bounded correction inferred only from real overlap, never from gray pixels.
    points=seam_overlap_qa(source,donor,missing,measure_only=True)
    ph,pw=missing.shape
    field=np.zeros((ph,pw,2),np.float32)
    if sum(np.hypot(dx,dy)>1. for _,_,dx,dy in points)<3:return field
    count=np.zeros((ph,pw),np.float32)
    for x,y,dx,dy in points:
        field[y,x]=[dx,dy];count[y,x]=1.
    weight=cv2.GaussianBlur(count,(0,0),24)
    for i in range(2):
        field[:,:,i]=cv2.GaussianBlur(field[:,:,i],(0,0),24)/np.maximum(weight,1e-5)
    field*=np.minimum(weight*400.,1.)[:,:,None]
    return np.clip(field,-5.,5.)

def refine_generated_boundary(source8, generated8, missing, radius=12):
    """Match the donor to real edge samples, on the generated side only.
    Preserve donor gradients; taper the local residual to zero. A bounded
    correction cannot disguise a grossly misregistered donor.
    """
    if not np.any(missing) or np.all(missing):
        return generated8,0.
    distance,labels=cv2.distanceTransformWithLabels(missing.astype(np.uint8),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
    valid=~missing
    delta=source8.astype(np.float32)-generated8
    table=np.zeros((int(labels.max())+1,3),np.float32)
    table[labels[valid]]=np.clip(delta[valid],-16.,16.)
    weight=np.clip(1.-(distance-1.)/max(1.,radius),0.,1.)
    weight=weight*weight*(3.-2.*weight)
    ring=missing&(distance<=radius)
    correction=table[labels[ring]]*weight[ring,None]
    generated8[ring]=np.clip(generated8[ring]+correction,0.,255.)
    return generated8,float(np.max(np.abs(correction))) if correction.size else 0.

SEAM_POLICY_V3="GENERATED_SIDE_SEAM_BLEND_V3"
SEAM_POLICY_SMOOTH="ASPECT_LOCK_SMOOTH_OVERLAP_V4"
_SEAM_CROSS=np.array([[0,1,0],[1,0,1],[0,1,0]],np.float32)

def compose_generated_boundary_v3(source8, donor8, missing, near=18, far=48):
    """Screened gradient-domain correction on missing pixels only.
    Solve for an additive donor residual, with measured source Dirichlet
    boundary, donor gradients as guidance, and zero residual at the far band.
    The master is not used as a blending layer and never resampled.
    """
    if not np.any(missing) or np.all(missing):
        return donor8,0.
    valid=~missing
    dist,labels=cv2.distanceTransformWithLabels(missing.astype(np.uint8),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
    delta=source8.astype(np.float32)-donor8
    # Match the actual adjacent source samples. Bound the correction so a
    # geometrically wrong or dramatically different donor cannot be hidden.
    np.clip(delta,-32.,32.,out=delta)
    delta[missing]=0.
    count=cv2.filter2D(valid.astype(np.float32),-1,_SEAM_CROSS,borderType=cv2.BORDER_CONSTANT)
    anchors=missing&(count>0)
    anchor_values=cv2.filter2D(delta,-1,_SEAM_CROSS,borderType=cv2.BORDER_CONSTANT)/np.maximum(count[:,:,None],1.)
    # Smooth low-frequency continuation of measured color residual.
    table=np.zeros((int(labels.max())+1,3),np.float32)
    table[labels[valid]]=delta[valid]
    taper=np.clip(1.-(dist-1.)/max(1.,far-1.),0.,1.)
    taper=taper*taper*(3.-2.*taper)
    target=table[labels]*taper[:,:,None]
    target[valid]=0.
    target[anchors]=anchor_values[anchors]
    correction=target.copy()
    # Discrete screened Poisson solve in the near band, with fixed measured
    # interface and fixed smooth far-band continuation. Jacobi is local and
    # bounded; the processing halo covers its entire dependency radius.
    active=missing&(~anchors)&(dist<=near)
    for _ in range(20):
        neighbors=cv2.filter2D(correction,-1,_SEAM_CROSS,borderType=cv2.BORDER_REPLICATE)
        update=(neighbors+.35*target)/4.35
        correction[active]=update[active]
    band=missing&(dist<=far)
    donor8[band]=np.clip(donor8[band]+correction[band],0.,255.)
    return donor8,float(np.max(np.abs(correction[band]))) if np.any(band) else 0.

def boundary_gradient_errors(source8, donor8, composed8, missing, start, end):
    """Residual of donor-guided gradient across real/generated neighbors.
    Count each crossing once, assigning it to the missing pixel in the core.
    """
    before=[];after=[]
    for axis in (0,1):
        a,b=(np.s_[:-1,:],np.s_[1:,:]) if axis==0 else (np.s_[:,:-1],np.s_[:,1:])
        m1,m2=missing[a],missing[b]
        rows=np.arange(m1.shape[0])[:,None]
        for direction in (0,1):
            if direction==0:
                x,y=a,b;cross=m1&(~m2);owner=rows
            else:
                x,y=b,a;cross=m2&(~m1);owner=rows+(1 if axis==0 else 0)
            cross=cross&(owner>=start)&(owner<end)
            if not np.any(cross):continue
            expected=donor8[x][cross]-donor8[y][cross]
            source=source8[y][cross].astype(np.float32)
            before.append(np.mean(np.abs(donor8[x][cross]-source-expected),axis=1))
            after.append(np.mean(np.abs(composed8[x][cross]-source-expected),axis=1))
    return before,after

def complete(master,donor,plan,out,progress=None):
    report=progress if callable(progress) else lambda stage,value:None
    report("masked_composition",66)
    out.mkdir(parents=True,exist_ok=True)
    require(sha(master)==plan["master_sha256"],"parent_master_sha_mismatch")
    with tifffile.TiffFile(master) as f:
        require(len(f.pages)==1 and f.pages[0].dtype==np.uint16 and f.pages[0].photometric.name=="RGB","invalid_master_TIFF")
        require(f.pages[0].shape==(plan["height"],plan["width"],3) and plan["width"]*plan["height"]<=50_000_000,"invalid_master_dimensions")
        rgb=f.pages[0].asarray()
    h,w=rgb.shape[:2];base=mask_from_proof(rgb,plan);missing=base
    receipt=None
    if plan.get("object_policy")==OBJECT_POLICY:
        receipt=plan.get("object_mask_receipt")
        mask_path=Path(plan.get("object_mask_path",""))
        require(isinstance(receipt,dict) and receipt.get("policy")==OBJECT_POLICY and mask_path.is_file() and sha(mask_path)==receipt.get("mask_sha256"),"CANVAS_OBJECT_MASK_INTEGRITY")
        mask=cv2.imread(str(mask_path),cv2.IMREAD_GRAYSCALE)
        require(mask is not None and mask.shape==(h,w) and np.all((mask==0)|(mask==255)),"CANVAS_OBJECT_MASK_INVALID")
        missing=mask>0;del mask
        require(np.all(missing[base]) and abs(float(missing.mean())-receipt["edit_fraction"])<1e-8 and float(missing.mean())<=.90,"CANVAS_OBJECT_MASK_COVERAGE")
    seam_policy=plan.get("seam_policy")
    object_v2=bool(receipt and seam_policy in COLLAR_POLICIES)
    layered=bool(receipt and seam_policy in LAYER_POLICIES)
    independent=bool(receipt and seam_policy==SEAM_LAYER_V4)
    core=base
    if object_v2:
        core,collar,feather=seed_transition(base)
        require(receipt.get("seam_policy")==seam_policy and receipt.get("seed_collar") is True and np.all(missing[collar]),"CANVAS_SEED_COLLAR_MISSING")
        del collar
    donor_hash=sha(donor)
    d=cv2.imread(str(donor),cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
    require(d is not None and d.ndim==3 and min(d.shape[:2])>=512 and max(d.shape[:2])<=6400 and d.shape[0]*d.shape[1]<=18_000_000,"invalid_generated_donor")
    # The paid bytes remain immutable; create a lossless, decoded PNG for the compositor.
    normalized=out/"donor.png"
    require(cv2.imwrite(str(normalized),d),"donor_png_normalization_failed")
    dh,dw=d.shape[:2]
    _,(gw,gh)=native_grid(w,h)
    require(min(abs((dw/dh)/(w/h)-1),abs((dw/dh)/(gw/gh)-1))<.012,"donor_aspect_ratio_mismatch")
    d=cv2.cvtColor(d,cv2.COLOR_BGR2RGB)
    kind=plan["source_kind"];white=None
    if kind=="CAMERA_RAW":
        # Exactly reproduce the existing technical preview display mapping.
        white=plan.get("raw_display_white")
        if white is None:
            # Compatibility for older masters whose preview used its own histogram.
            positive=rgb[np.any(rgb>0,axis=2)]
            white=max(float(np.percentile(positive,99.5))/65535,1/65535) if positive.size else 1.
            del positive
        require(isinstance(white,(int,float)) and 0<white<=1,"RAW_display_reference_invalid")
    s=proxy(display8(rgb,kind,white));ph,pw=s.shape[:2]
    if layered:
        layer_path=mask_path.parent/"surface-layers.png"
        require(layer_path.is_file() and sha(layer_path)==receipt.get("layer_sha256"),"CANVAS_SURFACE_LAYER_INTEGRITY")
        layer_map=cv2.imread(str(layer_path),cv2.IMREAD_GRAYSCALE)
        require(layer_map is not None and layer_map.shape==(ph,pw) and len(receipt["labels"])==receipt.get("layer_count") and int(layer_map.max())<=len(receipt["labels"]),"CANVAS_SURFACE_LAYER_GRID")
    policy=plan.get("donor_grid_policy","LEGACY_STRETCH")
    require(policy in (ASPECT_POLICY,"LEGACY_STRETCH"),"canvas_donor_grid_policy_unknown")
    gx,gy=np.meshgrid(np.arange(pw,dtype=np.float32),np.arange(ph,dtype=np.float32))
    I=np.array([[1.,0.,0.],[0.,1.,0.]],np.float32)
    sx,sy=donor_sampling_maps(gx,gy,I,pw,ph,dw,dh,w,h,policy)
    dp=cv2.remap(d,sx,sy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE) if policy==ASPECT_POLICY else cv2.resize(d,(pw,ph),interpolation=cv2.INTER_AREA)
    mp=cv2.resize(missing.astype(np.uint8),(pw,ph),interpolation=cv2.INTER_NEAREST)>0
    alignment=verify_alignment(s,dp,mp)
    A=np.asarray(alignment["donor_sampling_matrix"],np.float32)
    if alignment["donor_similarity_applied"]:
        sx,sy=donor_sampling_maps(gx,gy,A,pw,ph,dw,dh,w,h,policy)
        dp=cv2.remap(d,sx,sy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    local=local_seam_field(s,dp,mp)
    local_applied=bool(np.max(np.abs(local))>.15)
    if local_applied:
        sx,sy=donor_sampling_maps(gx,gy,A,pw,ph,dw,dh,w,h,policy,local)
        corrected=cv2.remap(d,sx,sy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
        # The independent gate below evaluates the actual corrected sampling.
        dp=corrected
    seam_qa=seam_overlap_qa(s,dp,mp)
    seam_qa["local_registration_applied"]=local_applied
    seam_qa["local_max_proxy_px"]=float(np.max(np.abs(local)))
    # Local, smoothly decaying color adaptation on the generated side ONLY.
    # Compare source and donor in a narrow strip just inside real image.
    inner=cv2.distanceTransform((~mp).astype(np.uint8),cv2.DIST_L2,5)
    band=((inner>=3)&(inner<=22)&(~mp)).astype(np.float32)
    delta=s.astype(np.float32)-dp.astype(np.float32)
    # Estimate low-frequency tone from the nearest reliable source pixels,
    # weighting down high-contrast architecture so displaced edges do not create halos.
    g=cv2.cvtColor(s,cv2.COLOR_RGB2GRAY).astype(np.float32)
    grad=cv2.magnitude(cv2.Sobel(g,cv2.CV_32F,1,0),cv2.Sobel(g,cv2.CV_32F,0,1))
    weight=band*np.exp(-inner/10.)/(1.+grad/60.)
    denom=cv2.GaussianBlur(weight,(0,0),9)
    residual=np.stack([cv2.GaussianBlur(delta[:,:,i]*weight,(0,0),9)/np.maximum(denom,1e-5) for i in range(3)],axis=2)
    # Propagate the nearest valid boundary correction, decaying outwards.
    dist,labels=cv2.distanceTransformWithLabels(mp.astype(np.uint8),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
    table=np.zeros((int(labels.max())+1,3),np.float32)
    table[labels[~mp]]=np.clip(residual[~mp],-35,35)
    # A short fade works for textured objects, but leaves a visible coloured strip
    # when the entire missing wedge belongs to one flat area (typically sky).
    # Propagate a longer fade for smooth surfaces at any luminance, including night sky.
    intensity_s=cv2.cvtColor(s,cv2.COLOR_RGB2GRAY).astype(np.float32)
    intensity_d=cv2.cvtColor(dp,cv2.COLOR_RGB2GRAY).astype(np.float32)
    def local_std(gray):
        mean=cv2.GaussianBlur(gray,(0,0),3)
        return np.sqrt(np.maximum(0,cv2.GaussianBlur(gray*gray,(0,0),3)-mean*mean))
    smooth=(local_std(intensity_s)<5)&(local_std(intensity_d)<7)
    support=cv2.GaussianBlur(weight*smooth,(0,0),9)/np.maximum(denom,1e-5)
    confidence=np.zeros(table.shape[0],np.float32)
    confidence[labels[~mp]]=np.clip((support[~mp]-.55)/.35,0,1)
    tone_confidence=confidence[labels]*np.clip((9-local_std(intensity_d))/5,0,1)
    fade_near=np.exp(-dist/32.)
    fade_flat=np.exp(-dist/max(128.,min(pw,ph)*.34))
    offsets=table[labels]*(fade_near+tone_confidence*(fade_flat-fade_near))[:,:,None]
    seam_qa["flat_tone_extended_fade"]=bool(np.any((tone_confidence>.6)&mp))
    # Reject donors with major mismatches near the overlap seam.
    before=float(np.median(np.mean(np.abs(delta[band>0]),axis=1))) if np.any(band) else 255.
    require(before<=38,"donor_boundary_color_or_structure_mismatch")
    # Historical Aspect Ratio Lock uses smooth overlap correction, not full-resolution edge anchors.
    offsets=cv2.GaussianBlur(offsets,(0,0),1.25,borderType=cv2.BORDER_REPLICATE)
    if object_v2:
        safe=cv2.resize((~core).astype(np.uint8),(pw,ph),interpolation=cv2.INTER_AREA)>0
        safe=cv2.erode(safe.astype(np.uint8),np.ones((7,7),np.uint8))>0
        if layered:
            seed_proxy=cv2.resize(base.astype(np.uint8),(pw,ph),interpolation=cv2.INTER_NEAREST)>0
            offsets,layer_ids,surface_report=layered_tone_field(s,dp,safe,layer_map,mp if independent else seed_proxy,receipt["labels"])
            if independent:
                layer_ids,profiles,matte_report=independent_surface_profiles(s,dp,safe,layer_map,mp,receipt["labels"])
        else:offsets=continuous_tone_field(s,dp,safe)
    # Full-resolution output: exact original TIFF sample values outside mask.
    result=rgb.copy()
    # Only a one-pixel halo is needed for measured crossing pairs.
    feather=feather if object_v2 else max(3,min(12,round(max(w,h)/600))) if receipt else 0
    trace_radius=max(6,min(18,round(min(w,h)*.003))) if object_v2 else 0
    halo=max(3,2*feather+3 if independent else feather+2,trace_radius*3)
    repaired_pixels=0
    max_edge_adjustment=float(np.max(np.abs(offsets)))
    seam_before=[];seam_after=[]
    for y in range(0,h,128):
        end=min(h,y+128)
        m=missing[y:end]
        if not np.any(m):continue
        lo=max(0,y-halo);hi=min(h,end+halo)
        mask_halo=missing[lo:hi]
        mx=np.tile((np.arange(w,dtype=np.float32)+.5)*pw/w-.5,(hi-lo,1))
        my=np.broadcast_to(((np.arange(lo,hi,dtype=np.float32)+.5)*ph/h-.5)[:,None],mx.shape).copy()
        adjust=cv2.remap(offsets,mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
        local_strip=cv2.remap(local,mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE) if local_applied else None
        sx,sy=donor_sampling_maps(mx,my,A,pw,ph,dw,dh,w,h,policy,local_strip)
        samples=cv2.remap(d,sx,sy,cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE)
        baseline=samples.astype(np.float32)
        display=np.clip(baseline+adjust,0,255)
        if object_v2:
            display,count=repair_seed_trace(display,base[lo:hi],trace_radius)
            repaired_pixels+=count
        source_display=display8(rgb[lo:hi],kind,white)
        pix=display[y-lo:end-lo]/255.
        if kind=="CAMERA_RAW":pix=np.clip(pix**2.2*white/.96,0,1)
        vals=np.uint16(np.rint(pix*65535))
        if independent:
            donor_linear=display/255.
            if kind=="CAMERA_RAW":donor_linear=np.clip(donor_linear**2.2*white/.96,0,1)
            donor16=np.uint16(np.rint(donor_linear*65535))
            owners=cv2.remap(layer_ids,mx,my,cv2.INTER_NEAREST,borderMode=cv2.BORDER_REPLICATE)
            dist_edit=cv2.distanceTransform(mask_halo.astype(np.uint8),cv2.DIST_L2,5)
            blended=compose_surface_strip(rgb[lo:hi],donor16,owners,mask_halo,core[lo:hi],dist_edit,profiles,feather)
            result[y:end]=blended[y-lo:end-lo]
        elif receipt and feather:
            # Feather only inside the semantic edit region, in linear TIFF values.
            # The geometric seed is always fully generated, never blended with gray.
            dist_edit=cv2.distanceTransform(mask_halo.astype(np.uint8),cv2.DIST_L2,5)[y-lo:end-lo]
            alpha=np.clip(dist_edit/feather,0,1)
            alpha=alpha*alpha*(3-2*alpha)
            alpha[core[y:end]]=1.
            a=alpha[m,None]
            result[y:end][m]=np.uint16(np.rint(vals[m].astype(np.float32)*a+rgb[y:end][m].astype(np.float32)*(1-a)))
        else:
            result[y:end][m]=vals[m]
        # Evaluate the quantized output that is actually stored, rather than
        # only the floating-point compositor. Halo pairs are counted once.
        display[y-lo:end-lo]=display8(result[y:end],kind,white).astype(np.float32)
        eb,ea=boundary_gradient_errors(source_display,baseline,display,mask_halo,y-lo,end-lo)
        seam_before.extend(eb);seam_after.extend(ea)
        report("masked_composition",min(87,66+int(21*end/h)))
    report("seam_verification",88)
    b_errors=np.concatenate(seam_before) if seam_before else np.zeros(0,np.float32)
    a_errors=np.concatenate(seam_after) if seam_after else np.zeros(0,np.float32)
    require(a_errors.size>0,"CANVAS_SEAM_QA_EVIDENCE_MISSING")
    median_before=float(np.median(b_errors));median_after=float(np.median(a_errors))
    p90_after=float(np.quantile(a_errors,.90))
    # Reject a systematic residual contour. Texture crossings may carry real
    # gradients, so compare against donor guidance, not flat RGB continuity.
    visible_hold=median_after>8. or (p90_after>24. and median_after>4.)
    seam_qa.update(boundary_tone_policy=seam_policy if object_v2 else SEAM_POLICY_SMOOTH,full_resolution_edge_anchor_applied=False,
        **({"seed_collar":True,"feather_px":feather,"obsolete_contour_repair_samples":repaired_pixels,"tone_field":"CONTINUOUS_ALL_OVERLAP"} if object_v2 else {}),
        boundary_max_adjustment_display_levels=max_edge_adjustment,boundary_crossings=int(a_errors.size),
        boundary_delta_before=median_before,boundary_delta_after=median_after,
        boundary_delta_p90_after=p90_after,seam_visible_hold=bool(visible_hold))
    # Semi-automatic workflow: seam appearance is a human visual decision.
    # This warning never bypasses mask, alignment, coverage, or exact
    # protected-pixel read-back checks below. Keep the candidate reviewable.
    seam_qa["visual_review_required"]=True
    seam_qa["visual_quality_status"]="REVIEW_REQUIRED" if visible_hold else "NO_RESIDUAL_WARNING"
    protected_hash=hashlib.sha256();result_hash=hashlib.sha256();remaining=0;changed=0
    for y in range(0,h,128):
        m=missing[y:y+128];a=rgb[y:y+128];b=result[y:y+128]
        protected_hash.update(a[~m].tobytes());result_hash.update(b[~m].tobytes())
        seed=base[y:y+128]
        changed+=int(np.count_nonzero(np.any(a[seed]!=b[seed],axis=1)))
        remaining+=int(np.count_nonzero(np.all(b[seed]==GRAY,axis=1)))
    require(protected_hash.digest()==result_hash.digest(),"protected_pixels_changed")
    require(changed>=.995*np.count_nonzero(base) and remaining<=.005*np.count_nonzero(base),"unfilled_canvas_remaining")
    report("output_encoding",90)
    target=out/"filled16.tif"
    tifffile.imwrite(target,result,photometric="rgb",bigtiff=True,metadata={"description":"AI canvas restoration; original TIFF unchanged; pixels outside verified edit mask unchanged"})
    # Read-back protected samples from the actual written TIFF.
    with tifffile.TiffFile(target) as f:
        actual=f.pages[0].asarray()
    check=hashlib.sha256()
    for y in range(0,h,128):check.update(actual[y:y+128][~missing[y:y+128]].tobytes())
    require(check.digest()==protected_hash.digest(),"TIFF_readback_protected_pixels_changed")
    del actual,rgb
    view=display8(result,kind,white)
    if layered:
        surface_checks=surface_overlap_qa(s,proxy(view),safe,mp,layer_map,receipt["labels"])
        surface_warning=any(x["warning"] for x in surface_checks)
        if independent:
            old_checks=old_contour_surface_checks(proxy(view),np.clip(dp.astype(np.float32)+offsets,0,255),seed_proxy,layer_ids,receipt["labels"])
            surface_warning=surface_warning or any(x["warning"] for x in old_checks)
            seam_qa.update(matte_policy="INDEPENDENT_TONE_DETAIL_MATTES",surface_mattes=matte_report,old_contour_checks=old_checks)
        seam_qa.update(tone_field="SURFACE_LAYER_MATCH",surface_fits=surface_report,surface_checks=surface_checks,
            surface_warning=surface_warning,layer_sha256=receipt["layer_sha256"])
        if surface_warning:
            seam_qa["seam_visible_hold"]=True
            seam_qa["visual_quality_status"]="REVIEW_REQUIRED"
    require(cv2.imwrite(str(out/"preview.jpg"),view[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,94]),"preview_encode_failed")
    proof={"schema":1,"policy":POLICY,"status":"AWAITING_HUMAN_QA","master_sha256":plan["master_sha256"],
        "donor_sha256":donor_hash,"normalized_donor_sha256":sha(normalized),"original_source_sha256":plan["original_source_sha256"],
        "width":w,"height":h,"bit_depth":16,"generated_fraction":float(missing.mean()),
        "protected_pixels_unchanged":True,"protected_sha256":protected_hash.hexdigest(),
        "geometry_transform":"IDENTITY","HDR_applied":False,"generation_scope":"OBJECT_AWARE_CANVAS" if receipt else "MISSING_CANVAS_ONLY",
        **({"object_policy":OBJECT_POLICY,"object_mask_sha256":receipt["mask_sha256"],"base_fraction":float(base.mean()),"edited_fraction":float(missing.mean()),"object_labels":receipt["labels"],"base_coverage":True} if receipt else {}),
        **({"seam_policy":seam_policy} if object_v2 else {}),
        **({"layer_sha256":receipt["layer_sha256"],"layer_count":receipt["layer_count"]} if layered else {}),
        "alignment":alignment,"seam_overlap_qa":seam_qa,"boundary_overlap_median_rgb_difference":before,
        "resolution_policy":ASPECT_POLICY,"donor_grid_policy":policy,"reference_grid_fit":list(fit_grid(w,h,gw,gh)),"expected_provider_grid":list(native_grid(w,h)[1]),"generated_signal_native_dimensions":[dw,dh],"generated_signal_resampled":(dw,dh)!=(w,h),
        "output_sha256":sha(target),"output_bytes":target.stat().st_size,
        "preview_sha256":sha(out/"preview.jpg"),"preview_bytes":(out/"preview.jpg").stat().st_size}
    (out/"proof.json").write_text(json.dumps(proof,ensure_ascii=False),encoding="utf-8")
    return proof

