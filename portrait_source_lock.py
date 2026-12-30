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


def read_text_mask_prefix(stream, size: int, expected_sha: str) -> str:
    """Read the bounded ASCII artifact, leaving image bytes untouched."""
    import re
    if type(size)!=int or not 1<=size<=3_000_000 or not re.fullmatch(r"[a-f0-9]{64}",expected_sha or ""):
        raise ValueError("TEXT_MASK_TRANSPORT")
    prefix=stream.read(size)
    if len(prefix)!=size or hashlib.sha256(prefix).hexdigest()!=expected_sha:
        raise ValueError("TEXT_MASK_CHECKSUM_MISMATCH")
    return prefix.decode("ascii")


def decode_text_masks(encoded: str, regions: list) -> list:
    """Bounded decoding before any paid request; one confirmed binary mask per ROI."""
    import base64, json, zlib
    if not isinstance(encoded,str) or not 1<=len(encoded)<=3_000_000 or not isinstance(regions,list) or not 1<=len(regions)<=48:
        raise ValueError("TEXT_MASK_REQUIRED")
    try:
        raw=base64.b64decode(encoded,validate=True)
        decoder=zlib.decompressobj()
        payload=decoder.decompress(raw,2_200_001)
        if len(payload)>2_200_000 or decoder.unconsumed_tail or decoder.unused_data or not decoder.eof:
            raise ValueError("TEXT_MASK_SIZE")
        items=json.loads(payload)
        if not isinstance(items,list) or len(items)!=len(regions): raise ValueError("TEXT_MASK_COUNT")
        masks=[]
        for item,box in zip(items,regions):
            w,h=item["w"],item["h"]
            if type(w)!=int or type(h)!=int or not 6<=w<=1024 or not 6<=h<=1024 or w*h>263169: raise ValueError("TEXT_MASK_DIMENSIONS")
            if not isinstance(box,list) or len(box)!=4 or any(type(v)!=int or not 0<=v<=10000 for v in box) or box[2]<=box[0] or box[3]<=box[1]: raise ValueError("TEXT_REGION_INVALID")
            raw_bits=base64.b64decode(item["b"],validate=True)
            if len(raw_bits)!=(w*h+7)//8: raise ValueError("TEXT_MASK_LENGTH")
            mask=np.unpackbits(np.frombuffer(raw_bits,dtype=np.uint8))[:w*h].reshape(h,w)
            density=float(mask.mean())
            if not .006<=density<=.65 or int(mask.sum())<8: raise ValueError("TEXT_MASK_COVERAGE_HOLD")
            masks.append(Image.fromarray((mask*255).astype(np.uint8)))
        return masks
    except Exception as exc:
        raise ValueError("TEXT_MASK_INVALID: "+str(exc)) from exc


def text_mask_rect(box, size):
    """Canonical integer ROI mapping shared by local diagnostic and processor."""
    import math
    x0,y0,x1,y1=box
    w,h=size
    return (max(0,math.floor(x0*w/10000)),max(0,math.floor(y0*h/10000)),
            min(w,math.ceil(x1*w/10000)),min(h,math.ceil(y1*h/10000)))


def selective_text_master(source: Path, candidate: Path, destination: Path, regions: list, encoded: str) -> dict:
    """Restore confirmed glyph silhouettes, never the whole search rectangle."""
    import math
    import cv2
    from PIL import ImageChops
    masks=decode_text_masks(encoded,regions)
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
        if decoded.info.get("icc_profile")!=icc:
            raise ValueError("TEXT_CANDIDATE_COLOR_PROFILE_HOLD")
        result=ImageOps.exif_transpose(decoded).convert("RGB")
    w,h=original.size
    tw,th=result.size
    if min(w,h,tw,th)<2 or max(tw,th)<min(LONG_EDGE,max(w,h)) or abs(tw*h-th*w)>max(w,h)*2:
        raise ValueError("TEXT_CANDIDATE_GEOMETRY_HOLD")
    base=original.resize((tw,th),Image.Resampling.BICUBIC)
    alpha=Image.new("L",(tw,th),0)
    core=Image.new("L",(tw,th),0)
    for box,mask in zip(regions,masks):
        x0,y0,x1,y1=box
        l,t,r,b=text_mask_rect(box,(tw,th))
        if min(r-l,b-t)<2: raise ValueError("TEXT_MASK_OUTPUT_TOO_SMALL")
        # Reject a mask stretched disproportionately to its search window.
        if abs(mask.width/mask.height-(x1-x0)*w/((y1-y0)*h))>max(.25,2/mask.height):
            raise ValueError("TEXT_MASK_ASPECT_HOLD")
        # Bound edge protection to 1–3 output pixels. Feather is outside the core only.
        pad=2; feather=2; margin=pad+feather+1
        L,T,R,B=max(0,l-margin),max(0,t-margin),min(tw,r+margin),min(th,b+margin)
        arr=np.zeros((B-T,R-L),np.uint8)
        arr[t-T:b-T,l-L:r-L]=np.asarray(mask.resize((r-l,b-t),Image.Resampling.NEAREST))
        k=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*pad+1,2*pad+1))
        protected=cv2.dilate(arr,k)
        if not np.any(protected): raise ValueError("TEXT_MASK_EMPTY")
        dist=cv2.distanceTransform((protected==0).astype(np.uint8),cv2.DIST_L2,5)
        weights=np.rint(255*np.clip(1-dist/feather,0,1)).astype(np.uint8)
        patch=Image.fromarray(weights)
        core.paste(ImageChops.lighter(core.crop((L,T,R,B)),Image.fromarray(protected)),(L,T))
        alpha.paste(ImageChops.lighter(alpha.crop((L,T,R,B)),patch),(L,T))
    merged=Image.composite(base,result,alpha)
    destination.parent.mkdir(parents=True,exist_ok=True)
    tmp=destination.with_suffix(".partial.png")
    merged.save(tmp,format="PNG",**({"icc_profile":icc} if icc else {}))
    with Image.open(tmp) as verify:
        verify.load()
        source_exact=True; outside_exact=True; core_count=0; outside_count=0
        for y in range(0,th,128):
            strip=(0,y,tw,min(y+128,th))
            actual=np.asarray(verify.crop(strip)); source_pixels=np.asarray(base.crop(strip)); donor=np.asarray(result.crop(strip))
            c=np.asarray(core.crop(strip))==255; exterior=np.asarray(alpha.crop(strip))==0
            core_count+=int(c.sum());outside_count+=int(exterior.sum())
            source_exact &= bool(np.array_equal(actual[c],source_pixels[c]))
            outside_exact &= bool(np.array_equal(actual[exterior],donor[exterior]))
        checks={"lossless_png":verify.format=="PNG","source_core_exact":source_exact and core_count>0,
                "candidate_outside_mask_exact":outside_exact and outside_count>0,
                "full_frame_dimensions":verify.size==(tw,th),"source_color_profile_preserved":verify.info.get("icc_profile")==icc,
                "contour_mask_used":True}
        if not all(checks.values()):
            tmp.unlink(missing_ok=True)
            raise RuntimeError("TEXT_SELECTIVE_VALIDATION_FAILED")
    tmp.replace(destination)
    return {"version":2,"method":"confirmed_glyph_mask_source_composite","regions":regions,
            "mask_sha256":hashlib.sha256(encoded.encode("ascii")).hexdigest(),
            "protected_pixels":core_count,"unprotected_pixels":outside_count,
            "source_sha256":_sha256(source),"result_sha256":_sha256(destination),"checks":checks,
            "source_size":[w,h],"result_size":[tw,th],"human_visual_qa_required":True,
            "limitation":"Only confirmed glyph silhouettes are pixel-verified. Check missed or new text and alignment visually."}
