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
