"""One native pixel coordinate convention for offline sign and depth review.

TIFF is accepted only as a single, contiguous, unsigned RGB16 image with
orientation 1. Display conversion is diagnostic, not a TIFF master rewrite.
"""
from pathlib import Path
import hashlib
import io
import numpy as np
from PIL import Image, ImageOps

MAX_PIXELS = 32_000_000
MAX_BYTES = 256 * 1024 * 1024

def read_bytes(path):
    path = Path(path)
    if not 1 <= path.stat().st_size <= MAX_BYTES:
        raise ValueError("SOURCE_SIZE_HOLD")
    raw = path.read_bytes()
    if not 1 <= len(raw) <= MAX_BYTES:
        raise ValueError("SOURCE_SIZE_HOLD")
    return raw

def is_tiff(raw):
    return raw[:4] in (b'II*\x00', b'MM\x00*', b'II+\x00', b'MM\x00+')

def native_tiff(raw):
    import tifffile
    with tifffile.TiffFile(io.BytesIO(raw)) as tif:
        page = tif.pages[0]
        if (len(tif.pages) != 1 or len(tif.series) != 1 or page.subifds or
            page.dtype != np.dtype('uint16') or page.photometric != 2 or
            page.planarconfig != 1 or page.samplesperpixel != 3 or
            page.extrasamples or page.shape != (page.imagelength,page.imagewidth,3) or
            not 1 <= page.imagewidth*page.imagelength <= MAX_PIXELS or
            (page.tags.get('Orientation') and page.tags['Orientation'].value != 1)):
            raise ValueError("TIFF_NATIVE_RGB16_HOLD")
        return page.asarray()

def review_raster(raw):
    if is_tiff(raw):
        # Rounded 16-bit-to-8-bit full-range diagnostic mapping. No tone
        # recovery, auto exposure, channel reordering or geometry modification.
        return Image.fromarray(((native_tiff(raw).astype(np.uint32)+128)//257).astype(np.uint8))
    with Image.open(io.BytesIO(raw)) as src:
        if src.width*src.height > MAX_PIXELS or getattr(src,'n_frames',1) != 1:
            raise ValueError("SOURCE_SIZE_HOLD")
        return ImageOps.exif_transpose(src).convert('RGB')

def read_review(path):
    raw=read_bytes(path)
    return review_raster(raw), hashlib.sha256(raw).hexdigest()
