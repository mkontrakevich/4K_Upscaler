"""Source-only, full-frame portrait restoration. No inference, face crops or warps."""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, ImageFilter

LONG_EDGE = 3840
MAX_PIXELS = 36_000_000
MAX_SOURCE_PIXELS = 50_000_000
MAX_DETAIL_DELTA = 3


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def portrait_master(source: Path, destination: Path) -> dict:
    """Only resample source pixels and bounded, spatially uniform local detail.
    Keep grayscale/ICC, original aspect and entire oriented canvas.
    A weak source stays weak: no guessed facial features or colorization.
    """
    with Image.open(source) as decoded:
        if decoded.width * decoded.height > MAX_SOURCE_PIXELS:
            raise ValueError("PORTRAIT_SOURCE_TOO_LARGE")
        if getattr(decoded, "n_frames", 1) != 1:
            raise ValueError("PORTRAIT_MULTIFRAME_UNSUPPORTED")
        icc = decoded.info.get("icc_profile")
        oriented = ImageOps.exif_transpose(decoded)
        if oriented.mode not in ("L", "RGB"):
            raise ValueError("PORTRAIT_UNSUPPORTED_PIXEL_MODE")
        image = oriented.copy()
    w, h = image.size
    if min(w,h)<2:
        raise ValueError("PORTRAIT_SOURCE_TOO_SMALL")
    factor = max(1.0, LONG_EDGE / max(w,h))
    tw, th = round(w*factor), round(h*factor)
    if tw*th > MAX_PIXELS:
        raise ValueError("PORTRAIT_OUTPUT_TOO_LARGE")
    base = image.resize((tw,th), Image.Resampling.BICUBIC) if (tw,th)!=(w,h) else image.copy()
    # The same bounded luminance-only detail delta is applied to all channels.
    # No restoration model, spatial displacement, local face detection, or crop.
    lum = base.convert("L")
    lp = np.asarray(lum, dtype=np.int16)
    smooth = np.asarray(lum.filter(ImageFilter.GaussianBlur(radius=1.0)),dtype=np.int16)
    delta = np.clip(np.rint((lp-smooth)*0.20),-MAX_DETAIL_DELTA,MAX_DETAIL_DELTA).astype(np.int16)
    pixels = np.asarray(base,dtype=np.int16)
    if image.mode=="RGB":
        # Avoid channel clipping changing chroma; constrain common additive delta.
        delta=np.maximum(delta,-pixels.min(axis=2))
        delta=np.minimum(delta,255-pixels.max(axis=2))
        output=np.clip(pixels+delta[...,None],0,255).astype(np.uint8)
    else:
        output=np.clip(pixels+delta,0,255).astype(np.uint8)
    result=Image.fromarray(output)
    destination.parent.mkdir(parents=True,exist_ok=True)
    temporary=destination.with_suffix(".partial.png")
    kwargs={"icc_profile":icc} if icc else {}
    result.save(temporary,format="PNG",**kwargs)
    with Image.open(temporary) as verification:
        verification.load()
        decoded_result=np.asarray(verification,dtype=np.int16)
        checks={
            "full_frame_dimensions":verification.size==(tw,th),
            "aspect_preserved":abs(tw-w*factor)<=0.5 and abs(th-h*factor)<=0.5,
            "pixel_mode_preserved":verification.mode==image.mode,
            "source_color_profile_preserved":verification.info.get("icc_profile")==icc,
            "lossless_png":np.array_equal(decoded_result,output),
            "bounded_detail_delta":decoded_result.shape==pixels.shape and int(np.abs(decoded_result-pixels).max())<=MAX_DETAIL_DELTA,
        }
        if image.mode=="RGB":
            checks["source_chroma_preserved"]=bool(np.array_equal(decoded_result[:,:,0]-decoded_result[:,:,1],pixels[:,:,0]-pixels[:,:,1]) and np.array_equal(decoded_result[:,:,2]-decoded_result[:,:,1],pixels[:,:,2]-pixels[:,:,1]))
        if not all(checks.values()):
            temporary.unlink(missing_ok=True)
            raise RuntimeError("PORTRAIT_VALIDATION_FAILED")
    temporary.replace(destination)
    return {
        "passed":True,"decision":"PORTRAIT_SOURCE_LOCK_PASS","checks":checks,
        "failed_checks":[],"mandatory_failures":[],
        "portrait_lock":{"version":1,"method":"full_frame_source_only_bicubic_bounded_detail",
            "no_crop":True,"no_geometry_warp":True,"no_generative_pixels":True,"no_colorization":True,
            "source_size":[w,h],"result_size":[tw,th],"source_sha256":_sha256(source),
            "result_sha256":_sha256(destination),"max_detail_delta":MAX_DETAIL_DELTA,
            "human_visual_qa_required":True,
            "limitation":"No recovery of facial details absent from the source."}
    }


def text_master(source: Path, destination: Path) -> dict:
    """Full-frame strict text protection. No donor, no sharpen, no OCR or glyph synthesis."""
    with Image.open(source) as decoded:
        if decoded.width * decoded.height > MAX_SOURCE_PIXELS or getattr(decoded,"n_frames",1)!=1:
            raise ValueError("TEXT_SOURCE_LOCK_UNSUPPORTED_SIZE_OR_FRAMES")
        icc=decoded.info.get("icc_profile")
        oriented=ImageOps.exif_transpose(decoded)
        if oriented.mode not in ("L","RGB","RGBA"):
            raise ValueError("TEXT_SOURCE_LOCK_UNSUPPORTED_PIXEL_MODE")
        image=oriented.copy()
    w,h=image.size
    if min(w,h)<2:
        raise ValueError("TEXT_SOURCE_LOCK_TOO_SMALL")
    scale=max(1.0,LONG_EDGE/max(w,h))
    tw,th=round(w*scale),round(h*scale)
    if tw*th>MAX_PIXELS:
        raise ValueError("TEXT_SOURCE_LOCK_OUTPUT_TOO_LARGE")
    base=image.resize((tw,th),Image.Resampling.BICUBIC) if (tw,th)!=(w,h) else image
    destination.parent.mkdir(parents=True,exist_ok=True)
    tmp=destination.with_suffix(".partial.png")
    base.save(tmp,format="PNG",**({"icc_profile":icc} if icc else {}))
    with Image.open(tmp) as verify:
        verify.load()
        checks={
            "full_frame_dimensions":verify.size==(tw,th),
            "aspect_preserved":abs(tw-w*scale)<=.5 and abs(th-h*scale)<=.5,
            "pixel_mode_preserved":verify.mode==image.mode,
            "source_color_profile_preserved":verify.info.get("icc_profile")==icc,
            "lossless_png":verify.format=="PNG",
            "source_resample_exact":verify.size==base.size and all(
                verify.crop((0,y,tw,min(y+128,th))).tobytes()==base.crop((0,y,tw,min(y+128,th))).tobytes()
                for y in range(0,th,128)),
        }
        if not all(checks.values()):
            tmp.unlink(missing_ok=True)
            raise RuntimeError("TEXT_SOURCE_LOCK_VALIDATION_FAILED")
    tmp.replace(destination)
    return {"passed":True,"decision":"TEXT_SOURCE_LOCK_PASS","checks":checks,"failed_checks":[],"mandatory_failures":[],
            "text_lock":{"version":1,"method":"full_frame_source_only_bicubic","no_crop":True,"no_geometry_warp":True,
                "no_generative_pixels":True,"no_colorization":True,"human_visual_qa_required":True,
                "source_size":[w,h],"result_size":[tw,th],"source_sha256":_sha256(source),
                "result_sha256":_sha256(destination),"limitation":"No invented or recovered absent glyph detail. Full frame source-only fallback."}}


def selective_text_master(source: Path, candidate: Path, destination: Path, regions: list) -> dict:
    """Restore confirmed rectangles with a source-only core and outward feather.
    The original scene QA must pass before this routine is called.
    """
    import math
    from PIL import ImageChops
    if not isinstance(regions,list) or not 1<=len(regions)<=48:
        raise ValueError("TEXT_REGIONS_REQUIRED")
    with Image.open(source) as decoded:
        if decoded.width*decoded.height>MAX_SOURCE_PIXELS or getattr(decoded,"n_frames",1)!=1:
            raise ValueError("TEXT_SOURCE_LOCK_UNSUPPORTED_SIZE_OR_FRAMES")
        icc=decoded.info.get("icc_profile")
        oriented=ImageOps.exif_transpose(decoded)
        if oriented.mode not in ("RGB","L"):
            raise ValueError("TEXT_SELECTIVE_UNSUPPORTED_PIXEL_MODE")
        original=oriented.convert("RGB")
    with Image.open(candidate) as decoded:
        if decoded.width*decoded.height>MAX_PIXELS or getattr(decoded,"n_frames",1)!=1:
            raise ValueError("TEXT_CANDIDATE_SIZE_HOLD")
        result=ImageOps.exif_transpose(decoded).convert("RGB")
    w,h=original.size
    tw,th=result.size
    if min(w,h,tw,th)<2 or max(tw,th)<min(3840,max(w,h)) or abs(tw*h-th*w)>max(w,h)*2:
        raise ValueError("TEXT_CANDIDATE_GEOMETRY_HOLD")
    # Do not silently reinterpret color profiles when restoring source pixels.
    if icc:
        with Image.open(candidate) as decoded:
            if decoded.info.get("icc_profile")!=icc:
                raise ValueError("TEXT_CANDIDATE_COLOR_PROFILE_HOLD")
    base=original.resize((tw,th),Image.Resampling.BICUBIC)
    alpha=Image.new("L",(tw,th),0)
    cores=[]
    for box in regions:
        if not isinstance(box,list) or len(box)!=4 or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=10000 or int(v)!=v for v in box):
            raise ValueError("TEXT_REGION_INVALID")
        x0,y0,x1,y1=box
        if x1<=x0 or y1<=y0: raise ValueError("TEXT_REGION_INVALID")
        l,t=max(0,math.floor(x0*tw/10000)),max(0,math.floor(y0*th/10000))
        r,b=min(tw,math.ceil(x1*tw/10000)),min(th,math.ceil(y1*th/10000))
        # Core includes the whole confirmed sign plus 1% local padding (minimum 3 px).
        pad=max(3,round(min(tw,th)*.003))
        l,t,r,b=max(0,l-pad),max(0,t-pad),min(tw,r+pad),min(th,b+pad)
        cores.append((l,t,r,b))
        feather=max(3,round(min(tw,th)*.004))
        L,T,R,B=max(0,l-feather),max(0,t-feather),min(tw,r+feather),min(th,b+feather)
        xx=np.arange(L,R,dtype=np.float32);yy=np.arange(T,B,dtype=np.float32)
        dx=np.maximum(np.maximum(l-xx,xx-(r-1)),0)
        dy=np.maximum(np.maximum(t-yy,yy-(b-1)),0)
        weights=np.rint(255*np.clip(1-np.maximum(dx[None,:],dy[:,None])/feather,0,1)).astype(np.uint8)
        patch=Image.fromarray(weights)
        alpha.paste(ImageChops.lighter(alpha.crop((L,T,R,B)),patch),(L,T))
    merged=Image.composite(base,result,alpha)
    destination.parent.mkdir(parents=True,exist_ok=True)
    tmp=destination.with_suffix(".partial.png")
    merged.save(tmp,format="PNG",**({"icc_profile":icc} if icc else {}))
    with Image.open(tmp) as verify:
        verify.load()
        checks={"lossless_png":verify.format=="PNG","source_core_exact":all(
            verify.crop(box).tobytes()==base.crop(box).tobytes() for box in cores),
            "candidate_outside_mask_exact":all(
                ImageChops.difference(verify.crop((0,y,tw,min(y+128,th))),result.crop((0,y,tw,min(y+128,th)))).convert("RGB").getbbox() is None
                if alpha.crop((0,y,tw,min(y+128,th))).getbbox() is None else
                not np.any((np.asarray(verify.crop((0,y,tw,min(y+128,th))))!=np.asarray(result.crop((0,y,tw,min(y+128,th))))) & (np.asarray(alpha.crop((0,y,tw,min(y+128,th))))==0)[...,None])
                for y in range(0,th,128)),
            "full_frame_dimensions":verify.size==(tw,th),"source_color_profile_preserved":verify.info.get("icc_profile")==icc}
        if not all(checks.values()):
            tmp.unlink(missing_ok=True)
            raise RuntimeError("TEXT_SELECTIVE_VALIDATION_FAILED")
    tmp.replace(destination)
    return {"version":1,"method":"confirmed_regions_source_composite","regions":regions,"core_boxes":cores,
            "source_sha256":_sha256(source),"result_sha256":_sha256(destination),"checks":checks,
            "source_size":[w,h],"result_size":[tw,th],"human_visual_qa_required":True,
            "limitation":"Only confirmed regions are pixel-verified; undetected or newly generated text requires visual review."}
