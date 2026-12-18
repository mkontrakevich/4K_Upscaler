#!/usr/bin/env python3
"""Offline synthetic test. No paid provider, no real-image claim."""
import hashlib
import sys
import tempfile
from pathlib import Path
import cv2
import numpy as np
import tifffile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from editorial_canvas_fill import complete,preflight,sha,FillHold,mask_from_proof,prepare_reference,native_grid,fit_grid,donor_sampling_maps,ASPECT_POLICY,refine_generated_boundary,compose_generated_boundary_v3,boundary_gradient_errors,SEAM_POLICY_V3,SEAM_POLICY_SMOOTH,connected_object_mask,prepare_object_mask,OBJECT_POLICY,SEAM_OBJECT_V2,SEAM_LAYER_V3,seed_transition,continuous_tone_field,repair_seed_trace,layered_tone_field,surface_overlap_qa,SEAM_LAYER_V4,independent_surface_profiles,surface_mattes,compose_surface_strip,old_contour_surface_checks
rng=np.random.default_rng(42)
w,h=960,640
donor=np.full((h,w,3),[125,151,179],np.uint8)
for i in range(250):
    x,y=rng.integers([15,15],[w-15,h-15]);r=int(rng.integers(3,18))
    color=tuple(map(int,rng.integers(25,240,3)))
    cv2.rectangle(donor,(int(x-r),int(y-r)),(int(x+r),int(y+r)),color,-1)
for x in range(100,w,80):cv2.line(donor,(x,30),(x,h-30),(60,65,75),2)
for y in range(90,h,70):cv2.line(donor,(40,y),(w-40,y),(190,200,210),2)
M=np.array([[.80,.08,43],[.02,.82,35],[0,.00007,1]],np.float64)
valid=cv2.warpPerspective(np.ones((h,w),np.uint8),M,(w,h),flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=0)
missing=valid==0
rgb=donor.astype(np.uint16)*257;rgb[missing]=32768
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp);master=root/"master.tif";image=root/"donor.png"
    tifffile.imwrite(master,rgb,photometric="rgb",bigtiff=True)
    assert cv2.imwrite(str(image),donor[:,:,::-1])
    plan={"master_sha256":sha(master),"original_source_sha256":"a"*64,"width":w,"height":h,"source_kind":"RASTER","homography":M.tolist(),"background_fraction":float(missing.mean()),"mask_sha256":hashlib.sha256(valid.tobytes()).hexdigest()}
    assert preflight(master,plan)["mask_verified"]
    proof=complete(master,image,plan,root/"out")
    result=tifffile.imread(root/"out/filled16.tif")
    assert result.dtype==np.uint16 and result.shape==rgb.shape
    assert np.array_equal(result[~missing],rgb[~missing])
    assert np.array_equal(result[missing],donor.astype(np.uint16)[missing]*257)
    assert proof["protected_pixels_unchanged"] is True and proof["geometry_transform"]=="IDENTITY"
    assert proof["seam_overlap_qa"]["boundary_tone_policy"]==SEAM_POLICY_SMOOTH
    assert proof["seam_overlap_qa"]["full_resolution_edge_anchor_applied"] is False
    assert proof["seam_overlap_qa"]["seam_visible_hold"] is False
    assert proof["seam_overlap_qa"]["visual_review_required"] is True
    assert proof["seam_overlap_qa"]["visual_quality_status"]=="NO_RESIDUAL_WARNING"
    assert abs(proof["generated_fraction"]-float(missing.mean()))<1e-8
    assert sha(master)==plan["master_sha256"]
    # Full compositing regression with a semantic region crossing the upper seed boundary.
    objdir=root/"object-mask";objdir.mkdir()
    _,(gw,gh)=native_grid(w,h)
    scale,px,py=fit_grid(w,h,gw,gh)
    points=[[float(((x+.5)*scale+px)/gw),float(((y+.5)*scale+py)/gh)] for x,y in [(350,10),(580,10),(580,130),(350,130)]]
    manifest={"policy":OBJECT_POLICY,"master_sha256":plan["master_sha256"],"confidence":.95,"objects":[{"label":"crossing surface","confidence":.95,"polygon":points}]}
    receipt=prepare_object_mask(master,{**plan,"seam_policy":SEAM_LAYER_V4},manifest,objdir)
    edit=cv2.imread(str(objdir/"object-mask.png"),cv2.IMREAD_GRAYSCALE)>0
    core,collar,feather=seed_transition(missing)
    assert np.all(edit[collar]) and np.any(edit&~missing) and np.all(edit[core])
    modified=donor.copy()
    modified[70:100,430:500]=np.uint8(np.clip(modified[70:100,430:500].astype(np.int16)+8,0,255))
    object_donor=root/"object-donor.png";assert cv2.imwrite(str(object_donor),modified[:,:,::-1])
    object_proof=complete(master,object_donor,{**plan,"object_policy":OBJECT_POLICY,"seam_policy":SEAM_LAYER_V4,"object_mask_receipt":receipt,"object_mask_path":str(objdir/"object-mask.png")},root/"object-result")
    object_result=tifffile.imread(root/"object-result/filled16.tif")
    assert object_proof["generation_scope"]=="OBJECT_AWARE_CANVAS" and object_proof["base_coverage"]
    assert np.array_equal(object_result[~edit],rgb[~edit])
    assert np.any(object_result[edit&~missing]!=rgb[edit&~missing])
    assert object_proof["object_mask_sha256"]==receipt["mask_sha256"]
    assert object_proof["seam_policy"]==SEAM_LAYER_V4 and object_proof["seam_overlap_qa"]["seed_collar"]
    assert object_proof["seam_overlap_qa"]["matte_policy"]=="INDEPENDENT_TONE_DETAIL_MATTES"
    assert object_proof["seam_overlap_qa"]["surface_mattes"]
    assert isinstance(object_proof["seam_overlap_qa"]["old_contour_checks"],list)
    assert sha(master)==plan["master_sha256"]
    try:preflight(master,{**plan,"background_fraction":.01})
    except FillHold:pass
    else:raise AssertionError("incorrect mask accepted")
    corrupt=rgb.copy();corrupt[np.argwhere(missing)[0][0],np.argwhere(missing)[0][1]]=0
    try:mask_from_proof(corrupt,plan)
    except FillHold:pass
    else:raise AssertionError("non-gray original pixels in mask accepted")
    for extension,options in [(".jpg",[cv2.IMWRITE_JPEG_QUALITY,98]),(".webp",[cv2.IMWRITE_WEBP_QUALITY,100])]:
        alt=root/("donor"+extension)
        assert cv2.imwrite(str(alt),donor[:,:,::-1],options)
        target=root/("out"+extension)
        p=complete(master,alt,plan,target)
        result=tifffile.imread(target/"filled16.tif")
        assert np.array_equal(result[~missing],rgb[~missing])
        assert p["donor_sha256"]==sha(alt)
        assert p["normalized_donor_sha256"]==sha(target/"donor.png")
        assert (target/"donor.png").read_bytes()[:8]==b"\x89PNG\r\n\x1a\n"
        assert p["geometry_transform"]=="IDENTITY"
        assert sha(master)==plan["master_sha256"]
    # A model's 3:2 4K raster is 5056x3392, not the master raster.
    assert native_grid(w,h)==("3:2",(5056,3392))
    ref=root/"reference.jpg"
    grid=prepare_reference(master,plan,ref)
    assert grid["policy"]==ASPECT_POLICY
    assert grid["width"]==5056 and grid["height"]==3392 and grid["sha256"]==sha(ref)
    assert cv2.imread(str(ref)).shape[:2]==(3392,5056)
    # Different resolution and a small translation are corrected on donor only.
    high=cv2.resize(donor,(1440,960),interpolation=cv2.INTER_CUBIC)
    high=cv2.warpAffine(high,np.float32([[1,0,4],[0,1,-3]]),(1440,960),borderMode=cv2.BORDER_REPLICATE)
    assert cv2.imwrite(str(image),high[:,:,::-1])
    p=complete(master,image,plan,root/"different-resolution")
    assert p["generated_signal_native_dimensions"]==[1440,960]
    assert p["expected_provider_grid"]==[5056,3392]
    assert p["alignment"]["donor_similarity_applied"]
    assert p["alignment"]["registered_p90_proxy_px"]<p["alignment"]["alignment_p90_fraction"]*np.hypot(w,h)
    assert np.array_equal(tifffile.imread(root/"different-resolution/filled16.tif")[~missing],rgb[~missing])
    assert sha(master)==plan["master_sha256"]
    # Exact coordinate regression for user's 6000x4000 -> 5056x3392 case.
    scale,px,py=fit_grid(6000,4000,5056,3392)
    assert abs(scale-5056/6000)<1e-12 and px==0 and abs(py-10.6666666667)<1e-8
    I=np.float32([[1,0,0],[0,1,0]])
    gx=np.float32([[0,2999.5,5999]]);gy=np.float32([[0,1999.5,3999]])
    sx,sy=donor_sampling_maps(gx,gy,I,6000,4000,5056,3392,6000,4000,ASPECT_POLICY)
    assert np.allclose(sx,(gx+.5)*scale+px-.5,atol=.001)
    assert np.allclose(sy,(gy+.5)*scale+py-.5,atol=.001)
    # End-to-end padded donor with exact source pixels and same aspect as native output.
    scale,px,py=fit_grid(w,h,2528,1696)
    T=np.float64([[scale,0,px+(scale-1)/2],[0,scale,py+(scale-1)/2]])
    padded=cv2.warpAffine(donor,T,(2528,1696),flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    assert cv2.imwrite(str(image),padded[:,:,::-1])
    p=complete(master,image,{**plan,"donor_grid_policy":ASPECT_POLICY},root/"aspect-locked")
    assert p["resolution_policy"]==ASPECT_POLICY and p["donor_grid_policy"]==ASPECT_POLICY
    assert np.array_equal(tifffile.imread(root/"aspect-locked/filled16.tif")[~missing],rgb[~missing])
    assert sha(master)==plan["master_sha256"]
    shifted=np.roll(donor,60,axis=1)
    assert cv2.imwrite(str(image),shifted[:,:,::-1])
    try:complete(master,image,plan,root/"shifted")
    except FillHold:pass
    else:raise AssertionError("shifted donor accepted")
# A dark sky with a subtle donor tone shift must not retain a polygon outline.
# Only generated samples may change, and the correction must vanish away from the seam.
night=np.full((64,96,3),[12,15,20],np.uint8)
m=np.zeros((64,96),bool);m[:,48:]=True
generated=np.full((64,96,3),[20,23,28],np.float32)
before=generated.copy()
fixed,adjustment=refine_generated_boundary(night,generated,m)
assert np.array_equal(fixed[~m],before[~m])
assert np.max(np.abs(fixed[:,48]-night[:,47]))<.01
assert np.array_equal(fixed[:,70:],before[:,70:])
assert adjustment==8.
# Identical donor/source is a no-op, including the first missing column.
same=night.astype(np.float32)
fixed,adjustment=refine_generated_boundary(night,same.copy(),m)
assert np.array_equal(fixed,same) and adjustment==0.
# Gradient-domain seam regressions: dark sky, flat bright wall, and a
# high-contrast railing crossing the polygon boundary. No paid generation.
for name,source in [
    ("dark-sky",np.full((128,160,3),[12,15,20],np.uint8)),
    ("flat-wall",np.full((128,160,3),[170,180,185],np.uint8)),
    ("railing",np.repeat(np.where((np.indices((128,160))[0]//12)%2==0,30,200).astype(np.uint8)[:,:,None],3,axis=2))
]:
    m=np.zeros(source.shape[:2],bool);m[:,72:]=True
    donor=source.astype(np.float32)+8.
    fixed,amount=compose_generated_boundary_v3(source,donor.copy(),m)
    assert np.array_equal(fixed[~m],donor[~m]),name
    assert np.array_equal(fixed[:,72],source[:,72]),name
    assert np.array_equal(fixed[:,125:],donor[:,125:]),name
    before,after=boundary_gradient_errors(source,donor,fixed,m,0,len(m))
    assert np.median(np.concatenate(before))==8.,name
    assert np.max(np.concatenate(after))<.01,name
    unchanged,amount=compose_generated_boundary_v3(source,source.astype(np.float32),m)
    assert amount==0. and np.array_equal(unchanged,source),name
print("MASKED_CANVAS_FILL_EXACT_PROTECTED_PIXELS_PASS")

# Object-aware regression: a crossing object is included; detached object is protected.
base=np.zeros((100,100),bool);base[:,:15]=True
manifest={"policy":OBJECT_POLICY,"confidence":.95,"objects":[
 {"label":"crossing rail","confidence":.95,"polygon":[[.05,.40],[.64,.40],[.64,.51],[.05,.51]]},
 {"label":"detached object","confidence":.95,"polygon":[[.70,.70],[.85,.70],[.85,.85],[.70,.85]]}]}
edit,labels=connected_object_mask(base,manifest,(100,100))
assert np.all(edit[base]) and edit[45,50] and not edit[75,75] and labels==["crossing rail"]
try:connected_object_mask(base,{**manifest,"confidence":.1},(100,100))
except FillHold:pass
else:raise AssertionError("uncertain segmentation accepted")
print("OBJECT_AWARE_CANVAS_CONNECTED_CONTOURS_PASS")

# Large crossing surfaces must not be rejected by the former arbitrary 32% expansion ceiling.
large={"policy":OBJECT_POLICY,"confidence":.95,"objects":[{"label":"large connected surface","confidence":.95,"polygon":[[.05,.10],[.78,.10],[.78,.85],[.05,.85]]}]}
edit_large,_=connected_object_mask(base,large,(100,100))
assert float((edit_large&~base).mean())>.32 and float(edit_large.mean())<.90
assert np.all(edit_large[base]) and not edit_large[95,95]
print("OBJECT_AWARE_LARGE_CONNECTED_SURFACE_PASS")

# Old outline and tone discontinuity fixtures use the production functions.
sky=np.full((160,240,3),[12,15,20],np.float32)
seed=np.zeros(sky.shape[:2],bool);seed[:,:45]=True
core,collar,feather=seed_transition(seed)
assert np.all(collar[core]) and np.all(core[seed]) and feather>=8
trace=sky.copy();trace[:,44:46]+=30
fixed,n=repair_seed_trace(trace.copy(),seed,12)
assert n>0 and np.max(np.abs(fixed[:,44:46]-sky[:,44:46]))<8
assert np.array_equal(fixed[:,70:],sky[:,70:])
struct=sky.copy();struct[:,45:]+=100
fixed,n=repair_seed_trace(struct.copy(),seed,12)
assert np.array_equal(fixed,struct) and n==0
donor=sky+18
valid=~core
field=continuous_tone_field(sky,donor,valid)
assert np.max(np.abs(field+18))<.01
assert np.max(np.abs(np.diff(field,axis=1)))<.01
print("OBJECT_AWARE_SEAM_V2_CORE_TONE_TRACE_PASS")

# Hotel-style fixture: dark sky and bright wall require opposite corrections.
hh,ww=160,240
src=np.empty((hh,ww,3),np.float32);src[:80]=[16,22,30];src[80:]=[180,160,140]
don=src.copy();don[:80]+=20;don[80:]-=25
layers=np.ones((hh,ww),np.uint8);layers[80:]=2
seed=np.zeros((hh,ww),bool);seed[:,:45]=True
layers[seed]=0
valid=~seed
field,ids,reports=layered_tone_field(src,don,valid,layers,seed,["sky","wall"])
fixed=np.clip(don+field,0,255)
assert np.max(np.abs(fixed[12:65,:]-src[12:65,:]))<2
assert np.max(np.abs(fixed[95:148,:]-src[95:148,:]))<2
assert ids[30,10]==1 and ids[120,10]==2
assert all(x["status"]=="FIT" for x in reports)
checks=surface_overlap_qa(src,fixed,valid,valid,layers,["sky","wall"])
assert len(checks)==2 and not any(x["warning"] for x in checks)
bad=fixed.copy();bad[12:65,70:135]+=20
assert any(x["warning"] for x in surface_overlap_qa(src,bad,valid,valid,layers,["sky","wall"]))
print("SURFACE_LAYER_COMPOSITE_V3_OPPOSITE_TONES_PASS")


# V4: two surfaces with opposite tone and native texture. Prove distinct
# tone/detail mattes and exact immutability both outside edit and in seed.
hh,ww=96,160
yy,xx=np.indices((hh,ww))
src=np.empty((hh,ww,3),np.uint8)
src[:48]=[35,45,65]
pattern=np.uint8(np.where((xx+yy)%2==0,75,175))
src[48:]=pattern[48:,:,None]
don=src.copy()
don[:48]=[45,55,75]
don[48:]=145
lay=np.ones((hh,ww),np.uint8);lay[48:]=2
edit=xx<100;core=xx<20;valid=~core
lay[core]=0
ids,profiles,details=independent_surface_profiles(src,don,valid,lay,edit,["night sky","brickwork"])
assert profiles[1,0]>profiles[2,0]
assert profiles[2,1]>profiles[2,0]
dist=cv2.distanceTransform(edit.astype(np.uint8),cv2.DIST_L2,5)
tone,detail=surface_mattes(dist,ids,profiles,edit,core,12)
assert np.all(tone[core]==1) and np.all(detail[core]==1)
assert np.all(tone[~edit]==0) and np.all(detail[~edit]==0)
assert tone[70,91]>tone[20,91] and detail[70,91]<tone[70,91]
a=src.astype(np.uint16)*257;b=don.astype(np.uint16)*257
out=compose_surface_strip(a,b,ids,edit,core,dist,profiles,12)
assert np.array_equal(out[~edit],a[~edit])
assert np.array_equal(out[core],b[core])
# Texture retention in the overlap is greater than single-band blending.
single=a.astype(np.float32)+(b.astype(np.float32)-a)*tone[:,:,None]
assert np.mean(abs(out[65:75,90:92].astype(float)-a[65:75,90:92]))<np.mean(abs(single[65:75,90:92]-a[65:75,90:92]))
clean=old_contour_surface_checks(don,don,core,ids,["night sky","brickwork"])
assert clean and not any(x["warning"] for x in clean)
bad=don.copy();bad[:48,:20]=[70,80,100]
assert any(x["warning"] for x in old_contour_surface_checks(bad,don,core,ids,["night sky","brickwork"]))
print("INDEPENDENT_SURFACE_MATTES_V4_PROTECTION_TEXTURE_CONTOUR_PASS")
