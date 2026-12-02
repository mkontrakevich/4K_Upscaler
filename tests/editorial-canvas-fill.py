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
from editorial_canvas_fill import complete,preflight,sha,FillHold,mask_from_proof,decode_donor
from PIL import Image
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
    # Provider may ignore requested output_format. Actual JPEG and WebP files,
    # even with a neutral .bin suffix, must reach the same masked compositor.
    for fmt in ("JPEG","WEBP"):
        actual=root/(fmt.lower()+".bin")
        Image.fromarray(donor).save(actual,format=fmt,quality=98)
        decoded,detected=decode_donor(actual)
        assert detected==fmt and decoded.shape==(h,w,3)
        output=root/fmt
        proof=complete(master,actual,plan,output)
        result=tifffile.imread(output/"filled16.tif")
        assert proof["donor_format"]==fmt and proof["donor_sha256"]==sha(actual)
        assert np.array_equal(result[~missing],rgb[~missing])
        assert sha(master)==plan["master_sha256"]
        print("CANVAS_PROVIDER_FORMAT_PASS",fmt)
    bad=root/"bad.bin";bad.write_bytes(b"\\xff\\xd8\\xff"+b"x"*1000)
    try:decode_donor(bad)
    except FillHold as e:assert str(e)=="CANVAS_PROVIDER_IMAGE_DECODE_FAILED"
    else:raise AssertionError("Corrupt donor accepted")
    shifted=np.roll(donor,60,axis=1)
    assert cv2.imwrite(str(image),shifted[:,:,::-1])
    try:complete(master,image,plan,root/"shifted")
    except FillHold:pass
    else:raise AssertionError("shifted donor accepted")
print("MASKED_CANVAS_FILL_EXACT_PROTECTED_PIXELS_PASS")
