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
MAX_RECON_PIXELS = 48_000_000
MAX_BYTES = 256 * 1024 * 1024
CONVERT_BLOCK = 262_144

def preview_information(image):
    """Return bounded display-code evidence used by the depth preflight.

    This is deliberately not auto exposure. A nearly black diagnostic raster
    cannot be promoted into a reconstructed scene without an explicit,
    source-bound display transform.
    """
    pixels=np.asarray(image,dtype=np.uint8)
    if pixels.ndim != 3 or pixels.shape[2] != 3 or not pixels.size:
        raise ValueError("RECON_PREVIEW_INFORMATION_HOLD")
    peak=pixels.max(axis=2)
    return {
        'blackFraction': float(np.count_nonzero(peak == 0) / peak.size),
        'p50': float(np.percentile(peak,50)),
        'p99': float(np.percentile(peak,99)),
    }

def require_informative_preview(image):
    evidence=preview_information(image)
    if evidence['blackFraction'] >= .5 and evidence['p50'] == 0 and evidence['p99'] <= 16:
        raise ValueError("RECON_PREVIEW_INFORMATION_HOLD")
    return evidence

def read_bytes(path):
    path = Path(path)
    if not 1 <= path.stat().st_size <= MAX_BYTES:
        raise ValueError("SOURCE_SIZE_HOLD")
    raw = path.read_bytes()
    if not 1 <= len(raw) <= MAX_BYTES:
        raise ValueError("SOURCE_SIZE_HOLD")
    return raw

def file_sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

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

def review_preview(path, max_side):
    """Bounded local preview for relative-depth reconstruction.

    The returned image is diagnostic. The source hash and oriented native
    dimensions always describe the complete file, never the reduced grid.
    """
    path=Path(path)
    if not 16 <= max_side <= 512 or not path.is_file() or not 1 <= path.stat().st_size <= MAX_BYTES:
        raise ValueError("SOURCE_SIZE_HOLD")
    with path.open('rb') as stream:
        header=stream.read(4)
    if is_tiff(header):
        import tifffile
        with tifffile.TiffFile(path) as tif:
            page=tif.pages[0]
            if (len(tif.pages) != 1 or len(tif.series) != 1 or page.subifds or
                page.dtype != np.dtype('uint16') or page.photometric != 2 or
                page.planarconfig != 1 or page.samplesperpixel != 3 or
                page.extrasamples or page.shape != (page.imagelength,page.imagewidth,3) or
                not 1 <= page.imagewidth*page.imagelength <= MAX_RECON_PIXELS or
                not page.is_memmappable or
                (page.tags.get('Orientation') and page.tags['Orientation'].value != 1)):
                raise ValueError("TIFF_RECON_RGB16_HOLD")
            sw,sh=page.imagewidth,page.imagelength
        source=tifffile.memmap(path,mode='r').reshape(-1,3)
        pixels=np.empty((sw*sh,3),np.uint8)
        for start in range(0,len(pixels),CONVERT_BLOCK):
            end=min(start+CONVERT_BLOCK,len(pixels))
            pixels[start:end]=((source[start:end].astype(np.uint32)+128)//257).astype(np.uint8)
        image=Image.fromarray(pixels.reshape(sh,sw,3))
    else:
        with Image.open(path) as source:
            if getattr(source,'n_frames',1) != 1:
                raise ValueError("SOURCE_SIZE_HOLD")
            sw,sh=source.size
            orientation=source.getexif().get(274,1)
            if orientation in (5,6,7,8):
                sw,sh=sh,sw
            if not 1 <= sw*sh <= MAX_RECON_PIXELS:
                raise ValueError("SOURCE_SIZE_HOLD")
            # JPEG decoders may select a lower native DCT scale before decode.
            # The complete file hash and original dimensions remain authoritative.
            if source.format == 'JPEG' and sw*sh > MAX_PIXELS:
                source.draft('RGB',(max_side,max_side))
            image=ImageOps.exif_transpose(source).convert('RGB')
    if max(sw/sh,sh/sw)>4:
        raise ValueError("SOURCE_ASPECT_HOLD")
    image.thumbnail((max_side,max_side),Image.Resampling.LANCZOS)
    require_informative_preview(image)
    return image,(sw,sh),file_sha(path)


