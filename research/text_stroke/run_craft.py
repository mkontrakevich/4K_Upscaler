"""Independent text/character evidence, not a production glyph mask.

CRAFT maps approximate character regions and connections. Affinity is
useful for finding words, but neither map is an exact letter silhouette.
Only the research comparison may use the character map to guide segmentation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import time

import cv2
import numpy as np
from PIL import Image

MODEL_REVISION = "290e4d5e3abcaf319e20289816ae75532b4556a6"
MODEL_REPOSITORY = "inference4j/craft-mlt-25k"
MAX_PIXELS = 8_000_000
MEAN = np.array([.485,.456,.406], dtype=np.float32)
STD = np.array([.229,.224,.225], dtype=np.float32)
HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def sha(path):
    with open(path,"rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def starts(n, patch=640, stride=448):
    end=max(0,n-patch)
    return sorted(set(range(0,end+1,stride))|{end})


def preprocess(rgb, target):
    h,w=rgb.shape[:2]
    scale=target/max(h,w)
    rh,rw=max(1,round(h*scale)),max(1,round(w*scale))
    dh,dw=(rh+31)//32*32,(rw+31)//32*32
    resized=cv2.resize(rgb,(rw,rh),interpolation=cv2.INTER_LINEAR)
    canvas=np.zeros((dh,dw,3),np.float32)
    canvas[:rh,:rw]=resized.astype(np.float32)/255
    canvas=(canvas-MEAN)/STD
    return np.ascontiguousarray(canvas.transpose(2,0,1)[None]),(h,w,rh,rw,dh,dw)


def restore_scores(raw, geometry):
    h,w,rh,rw,dh,dw=geometry
    a=np.asarray(raw)
    if a.shape!=(1,dh//2,dw//2,2) or not np.isfinite(a).all():
        raise ValueError(f"unexpected_score_map_shape:{a.shape}")
    # Upscale to the padded inference raster, remove padding before mapping.
    maps=[]
    for channel in range(2):
        full=cv2.resize(a[0,:,:,channel],(dw,dh),interpolation=cv2.INTER_LINEAR)
        maps.append(np.clip(cv2.resize(full[:rh,:rw],(w,h),interpolation=cv2.INTER_LINEAR),0,1))
    return maps


class Craft:
    def __init__(self, path, expected_sha=None):
        import onnxruntime as ort
        path=Path(path)
        if not 0<path.stat().st_size<=120_000_000:
            raise ValueError("model_file_size_invalid")
        self.digest=sha(path)
        if expected_sha and self.digest.lower()!=expected_sha.lower():
            raise ValueError("model_sha256_mismatch")
        opt=ort.SessionOptions()
        opt.intra_op_num_threads=2
        opt.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(path),sess_options=opt,providers=["CPUExecutionProvider"])
        inputs=self.session.get_inputs()
        outputs=self.session.get_outputs()
        if len(inputs)!=1 or inputs[0].type!="tensor(float)":
            raise ValueError("unexpected_model_input")
        self.input=inputs[0].name
        scores=[x.name for x in outputs if len(x.shape)==4 and x.shape[-1]==2]
        if len(scores)!=1:
            raise ValueError("ambiguous_score_output")
        self.output=scores[0]
    def infer(self,rgb,target=960):
        tensor,geometry=preprocess(rgb,target)
        result=self.session.run([self.output],{self.input:tensor})[0]
        return restore_scores(result,geometry)


def detect(engine,image):
    h,w=image.shape[:2]
    # Two independent scales, plus overlapping high-detail tiles; no manual
    # sign windows are supplied to this detector.
    region,affinity=engine.infer(image,1280)
    for y in starts(h):
        for x in starts(w):
            crop=np.ascontiguousarray(image[y:y+640,x:x+640])
            r,a=engine.infer(crop,960)
            ch,cw=r.shape
            np.maximum(region[y:y+ch,x:x+cw],r,out=region[y:y+ch,x:x+cw])
            np.maximum(affinity[y:y+ch,x:x+cw],a,out=affinity[y:y+ch,x:x+cw])
    return region,affinity


def detail_detect(engine,image,region,affinity,review_windows=()):
    """Bounded multiscale discovery, independent of hard-coded building areas."""
    h,w=region.shape
    count,labels,stats,_=cv2.connectedComponentsWithStats(
        ((region>.085)|(affinity>.12)).astype(np.uint8),connectivity=4)
    weak=[]
    for i in range(1,count):
        x,y,bw,bh,ar=map(int,stats[i])
        if float(region[labels==i].max(initial=0))<.17 or ar<4 or bh>48 or bw<3 or bh<2 or bw>400:
            continue
        cw=min(w,max(144,min(384,bw+80)));ch=min(h,max(96,min(192,bh+64)))
        x0=max(0,min(w-cw,x+bw//2-cw//2));y0=max(0,min(h-ch,y+bh//2-ch//2))
        if not any(abs(x0-q[0])<45 and abs(y0-q[1])<35 for q in weak):
            weak.append([x0,y0,x0+cw,y0+ch])
    if len(weak)>48:
        raise ValueError("weak_candidate_budget_exceeded")
    def merge(box,enhanced,target):
        x,y,x1,y1=map(int,box)
        if not (0<=x<x1<=w and 0<=y<y1<=h):
            raise ValueError("detail_window_outside_source")
        tile=image[y:y1,x:x1]
        r,a=engine.infer(tile,target)
        if enhanced:
            lab=cv2.cvtColor(tile,cv2.COLOR_RGB2LAB)
            lab[:,:,0]=cv2.createCLAHE(clipLimit=1.6,tileGridSize=(4,4)).apply(lab[:,:,0])
            r2,a2=engine.infer(cv2.cvtColor(lab,cv2.COLOR_LAB2RGB),target)
            r=np.maximum(r,r2*.96);a=np.maximum(a,a2*.96)
        np.maximum(region[y:y1,x:x1],r,out=region[y:y1,x:x1])
        np.maximum(affinity[y:y1,x:x1],a,out=affinity[y:y1,x:x1])
    for box in weak:
        merge(box,True,768)
    dense=[(x,y,min(w,x+384),min(h,y+192))
           for y in starts(h,192,144) for x in starts(w,384,288)]
    if len(dense)>160:
        raise ValueError("dense_candidate_budget_exceeded")
    for box in dense:
        merge(box,False,768)
    if len(review_windows)>16:
        raise ValueError("review_window_budget_exceeded")
    for box in review_windows:
        x,y,x1,y1=box
        merge(box,True,min(1280,4*max(x1-x,y1-y)))
    return region,affinity,{"weak_tiles":len(weak),"dense_tiles":len(dense),
        "review_windows":len(review_windows)}


def character_support(region):
    # A heat map is a soft character-location prior, never the final mask.
    binary=(region>=.30).astype(np.uint8)
    return cv2.dilate(binary,np.ones((3,3),np.uint8))


def detection_boxes(region, affinity):
    combined=((region>=.40)|(affinity>=.40)).astype(np.uint8)
    count,labels,stats,_=cv2.connectedComponentsWithStats(combined,connectivity=4)
    boxes=[]
    for i in range(1,count):
        x,y,w,h,area=map(int,stats[i])
        if area<8 or float(region[labels==i].max(initial=0))<.65:
            continue
        boxes.append([x,y,x+w,y+h])
    return boxes


def guided_mask(image,region,boxes):
    # Run the actual v205 raster segmentation over CRAFT-supported regions.
    # Structural and background rejection is evaluated independently, and
    # this remains a hybrid baseline, not a trained stroke segmenter.
    h,w=image.shape[:2]
    support=character_support(region)
    full=np.zeros((h,w),np.uint8)
    with tempfile.TemporaryDirectory() as td:
        td=Path(td)
        for x0,y0,x1,y1 in boxes:
            x0,y0,x1,y1=max(0,x0-12),max(0,y0-12),min(w,x1+12),min(h,y1+12)
            if min(x1-x0,y1-y0)<6:
                continue
            crop=image[y0:y1,x0:x1]
            mask=support[y0:y1,x0:x1]
            if not mask.any():
                continue
            rgba=np.dstack((crop,np.full(crop.shape[:2],255,np.uint8)))
            rgba.tofile(td/"rgba.raw")
            mask.tofile(td/"support.raw")
            subprocess.run(["node",str(HERE/"baseline.mjs"),str(REPO/"site/index.html"),
                            str(td/"rgba.raw"),str(td/"support.raw"),str(crop.shape[1]),
                            str(crop.shape[0]),str(td/"mask.raw")],check=True)
            out=np.fromfile(td/"mask.raw",np.uint8).reshape(crop.shape[:2])
            np.maximum(full[y0:y1,x0:x1],out,out=full[y0:y1,x0:x1])
    return full


def run(args):
    engine=Craft(args.model,args.sha256)
    args.output.mkdir(parents=True,exist_ok=True)
    records=json.loads(args.manifest.read_text(encoding="utf-8"))["records"] if args.manifest else [
        dict(id="photo",source=str(args.image.resolve()),source_sha256=sha(args.image))]
    root=args.manifest.parent if args.manifest else Path("/")
    result=[]
    for rec in records:
        source=root/rec["source"]
        if sha(source)!=rec["source_sha256"]:
            raise ValueError("source_hash_mismatch")
        with Image.open(source) as im:
            if im.width*im.height>MAX_PIXELS: raise ValueError("research_resource_limit")
            if "width" in rec and im.size!=(rec["width"],rec["height"]): raise ValueError("source_geometry_mismatch")
            image=np.asarray(im.convert("RGB"))
        started=time.monotonic()
        region,affinity=detect(engine,image)
        details=None
        if args.detail:
            windows=json.loads(args.review_windows.read_text()) if args.review_windows else []
            region,affinity,details=detail_detect(engine,image,region,affinity,windows)
        from refine_strokes import refine
        mask,refined=refine(image,region,affinity)
        boxes=[row["box_px"] for row in refined]
        rid=rec["id"]
        Image.fromarray(mask).save(args.output/(rid+".png"))
        Image.fromarray(np.round(region*255).astype(np.uint8)).save(args.output/(rid+".character.png"))
        Image.fromarray(np.round(affinity*255).astype(np.uint8)).save(args.output/(rid+".affinity.png"))
        row=dict(id=rid,source_sha256=rec["source_sha256"],boxes_px=boxes,
                 seconds=round(time.monotonic()-started,3),mask_pixels=int(np.count_nonzero(mask)),detail=details,regions=refined)
        print(json.dumps(row),flush=True)
        result.append(row)
    report=dict(model=MODEL_REPOSITORY,revision=MODEL_REVISION,sha256=engine.digest,
                vendor_hash_verified=bool(args.sha256),role="character-guided source-pixel refinement; semantic validation still required",
                records=result)
    (args.output/"model_run.json").write_text(json.dumps(report,indent=2),encoding="utf-8")


def selftest():
    im=np.zeros((41,95,3),np.uint8)
    t,g=preprocess(im,160)
    assert t.shape==(1,3,96,160)
    h,w,rh,rw,dh,dw=g
    raw=np.zeros((1,dh//2,dw//2,2),np.float32)
    raw[0,:,:,0]=.8
    r,a=restore_scores(raw,g)
    assert r.shape==a.shape==(41,95)
    assert np.allclose(r,.8) and not a.any()
    assert starts(1041)==[0,401] and starts(2048)==[0,448,896,1344,1408]
    region=np.zeros((100,200),np.float32);link=region.copy()
    region[10:20,10:20]=.9;region[10:20,30:40]=.9;link[12:18,19:31]=.9
    assert detection_boxes(region,link)==[[10,10,40,20]]
    assert character_support(region)[15,25]==0
    try: restore_scores(raw[:,:,:,:1],g)
    except ValueError: pass
    else: raise AssertionError("output shape validation")
    print("CRAFT_GEOMETRY_SELFTEST_OK",flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--selftest",action="store_true")
    p.add_argument("--model",type=Path)
    p.add_argument("--sha256")
    src=p.add_mutually_exclusive_group()
    src.add_argument("--manifest",type=Path)
    src.add_argument("--image",type=Path)
    p.add_argument("--output",type=Path)
    p.add_argument("--detail",action="store_true")
    p.add_argument("--review-windows",type=Path,help="Explicit independent semantic-review search hints; not masks")
    args=p.parse_args()
    if args.selftest: selftest()
    else:
        if not args.model or not args.output or not (args.manifest or args.image): p.error("model, image/manifest and output required")
        run(args)
