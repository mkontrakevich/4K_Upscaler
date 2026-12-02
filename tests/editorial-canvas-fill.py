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
from editorial_canvas_fill import complete,preflight,sha,FillHold,mask_from_proof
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
    assert abs(proof["generated_fraction"]-float(missing.mean()))<1e-8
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
    shifted=np.roll(donor,60,axis=1)
    assert cv2.imwrite(str(image),shifted[:,:,::-1])
    try:complete(master,image,plan,root/"shifted")
    except FillHold:pass
    else:raise AssertionError("shifted donor accepted")
print("MASKED_CANVAS_FILL_EXACT_PROTECTED_PIXELS_PASS")
