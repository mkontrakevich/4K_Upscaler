"""Masked canvas completion. The generated donor is never the technical master."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import cv2
import numpy as np
import tifffile
from PIL import Image

POLICY="MASKED_CANVAS_FILL_V1"
FORMAT_POLICY="CONTENT_SIGNATURE_PNG_JPEG_WEBP_V2"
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
    # Do not shift/warp the donor: that may expose new empty borders.
    # A model that changed framing must be rejected, not blended deceptively.
    displacement=np.linalg.norm(p[support]-q[support],axis=1)
    diag=np.hypot(w,h)
    p90=float(np.quantile(displacement,.90))
    require(p90<=.012*diag,"donor_changed_framing")
    return {"matched_features":int(len(pts)),"match_support":float(support.mean()),"alignment_p90_fraction":p90/diag}

def decode_donor(path):
    # Pillow reads the container and its dimensions before allocating the raster.
    # No extension assumptions, no auto-orientation, and no animated images.
    try:
        with Image.open(path) as im:
            fmt=im.format
            require(fmt in ("PNG","JPEG","WEBP"),"CANVAS_PROVIDER_UNSUPPORTED_IMAGE_FORMAT")
            require(min(im.size)>=512 and max(im.size)<=6144 and im.width*im.height<=30_000_000,"CANVAS_PROVIDER_IMAGE_DIMENSIONS_INVALID")
            require(getattr(im,"n_frames",1)==1,"CANVAS_PROVIDER_ANIMATED_IMAGE_UNSUPPORTED")
            require(im.getexif().get(274,1) in (None,1),"CANVAS_PROVIDER_IMAGE_ORIENTATION_UNSUPPORTED")
            im.verify()
    except FillHold:raise
    except Exception as e:raise FillHold("CANVAS_PROVIDER_IMAGE_DECODE_FAILED") from e
    d=cv2.imread(str(path),cv2.IMREAD_COLOR|cv2.IMREAD_IGNORE_ORIENTATION)
    require(d is not None and d.ndim==3 and d.shape[2]==3,"CANVAS_PROVIDER_IMAGE_DECODE_FAILED")
    return d,fmt

def complete(master,donor,plan,out):
    out.mkdir(parents=True,exist_ok=True)
    require(sha(master)==plan["master_sha256"],"parent_master_sha_mismatch")
    with tifffile.TiffFile(master) as f:
        require(len(f.pages)==1 and f.pages[0].dtype==np.uint16 and f.pages[0].photometric.name=="RGB","invalid_master_TIFF")
        require(f.pages[0].shape==(plan["height"],plan["width"],3) and plan["width"]*plan["height"]<=50_000_000,"invalid_master_dimensions")
        rgb=f.pages[0].asarray()
    h,w=rgb.shape[:2];missing=mask_from_proof(rgb,plan)
    donor_hash=sha(donor)
    d,donor_format=decode_donor(donor)
    dh,dw=d.shape[:2]
    require(abs((dw/dh)/(w/h)-1)<.012,"donor_aspect_ratio_mismatch")
    d=cv2.cvtColor(d,cv2.COLOR_BGR2RGB)
    kind=plan["source_kind"];white=None
    if kind=="CAMERA_RAW":
        # Exactly reproduce the existing technical preview display mapping.
        positive=rgb[np.any(rgb>0,axis=2)]
        white=max(float(np.percentile(positive,99.5))/65535,1/65535) if positive.size else 1.
        del positive
    s=proxy(display8(rgb,kind,white));ph,pw=s.shape[:2]
    dp=cv2.resize(d,(pw,ph),interpolation=cv2.INTER_AREA)
    mp=cv2.resize(missing.astype(np.uint8),(pw,ph),interpolation=cv2.INTER_NEAREST)>0
    alignment=verify_alignment(s,dp,mp)
    # Local, smoothly decaying color adaptation on the generated side ONLY.
    # Compare source and donor in a narrow strip just inside real image.
    inner=cv2.distanceTransform((~mp).astype(np.uint8),cv2.DIST_L2,5)
    band=((inner>=3)&(inner<=22)&(~mp)).astype(np.float32)
    delta=s.astype(np.float32)-dp.astype(np.float32)
    denom=cv2.GaussianBlur(band,(0,0),12)
    residual=np.stack([cv2.GaussianBlur(delta[:,:,i]*band,(0,0),12)/np.maximum(denom,1e-5) for i in range(3)],axis=2)
    # Propagate the nearest valid boundary correction, decaying outwards.
    dist,labels=cv2.distanceTransformWithLabels(mp.astype(np.uint8),cv2.DIST_L2,5,labelType=cv2.DIST_LABEL_PIXEL)
    table=np.zeros((int(labels.max())+1,3),np.float32)
    table[labels[~mp]]=np.clip(residual[~mp],-35,35)
    offsets=table[labels]*np.exp(-dist[:,:,None]/20.)
    # Reject donors with major mismatches near the overlap seam.
    before=float(np.median(np.mean(np.abs(delta[band>0]),axis=1))) if np.any(band) else 255.
    require(before<=38,"donor_boundary_color_or_structure_mismatch")
    # Full-resolution output: exact original TIFF sample values outside mask.
    resized=cv2.resize(d,(w,h),interpolation=cv2.INTER_CUBIC)
    result=rgb.copy()
    for y in range(0,h,128):
        m=missing[y:y+128]
        # Remap only this strip of the low-resolution correction field.
        mx=np.tile((np.arange(w,dtype=np.float32)+.5)*pw/w-.5,(m.shape[0],1))
        my=np.broadcast_to(((np.arange(y,y+m.shape[0],dtype=np.float32)+.5)*ph/h-.5)[:,None],mx.shape).copy()
        adjust=cv2.remap(offsets,mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
        pix=np.clip(resized[y:y+128].astype(np.float32)+adjust,0,255)/255.
        if kind=="CAMERA_RAW":pix=np.clip(pix**2.2*white/.96,0,1)
        vals=np.uint16(np.rint(pix*65535))
        result[y:y+128][m]=vals[m]
    del resized
    protected_hash=hashlib.sha256();result_hash=hashlib.sha256();remaining=0;changed=0
    for y in range(0,h,128):
        m=missing[y:y+128];a=rgb[y:y+128];b=result[y:y+128]
        protected_hash.update(a[~m].tobytes());result_hash.update(b[~m].tobytes())
        changed+=int(np.count_nonzero(np.any(a[m]!=b[m],axis=1)))
        remaining+=int(np.count_nonzero(np.all(b[m]==GRAY,axis=1)))
    require(protected_hash.digest()==result_hash.digest(),"protected_pixels_changed")
    require(changed>=.995*np.count_nonzero(missing) and remaining<=.005*np.count_nonzero(missing),"unfilled_canvas_remaining")
    target=out/"filled16.tif"
    tifffile.imwrite(target,result,photometric="rgb",bigtiff=True,metadata={"description":"AI-generated missing canvas only; technical master pixels unchanged"})
    # Read-back protected samples from the actual written TIFF.
    with tifffile.TiffFile(target) as f:
        actual=f.pages[0].asarray()
    check=hashlib.sha256()
    for y in range(0,h,128):check.update(actual[y:y+128][~missing[y:y+128]].tobytes())
    require(check.digest()==protected_hash.digest(),"TIFF_readback_protected_pixels_changed")
    del actual,rgb
    view=display8(result,kind,white)
    require(cv2.imwrite(str(out/"preview.jpg"),view[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,94]),"preview_encode_failed")
    proof={"schema":1,"policy":POLICY,"status":"AWAITING_HUMAN_QA","master_sha256":plan["master_sha256"],
        "donor_sha256":donor_hash,"donor_format":donor_format,"original_source_sha256":plan["original_source_sha256"],
        "width":w,"height":h,"bit_depth":16,"generated_fraction":float(missing.mean()),
        "protected_pixels_unchanged":True,"protected_sha256":protected_hash.hexdigest(),
        "geometry_transform":"IDENTITY","HDR_applied":False,"generation_scope":"MISSING_CANVAS_ONLY",
        "alignment":alignment,"boundary_overlap_median_rgb_difference":before,
        "generated_signal_native_dimensions":[dw,dh],"generated_signal_resampled":(dw,dh)!=(w,h),
        "output_sha256":sha(target),"output_bytes":target.stat().st_size,
        "preview_sha256":sha(out/"preview.jpg"),"preview_bytes":(out/"preview.jpg").stat().st_size}
    (out/"proof.json").write_text(json.dumps(proof,ensure_ascii=False),encoding="utf-8")
    return proof
