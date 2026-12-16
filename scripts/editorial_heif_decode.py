"""HEIC/HEIF primary-image decoder, shared by preview and TECH master.

The immutable input stays untouched. libheif resolves container orientation;
do not reapply the informational EXIF orientation. No HDR fusion is used.
"""
from pathlib import Path
import numpy as np

BRANDS={b"heic",b"heix",b"hevc",b"hevx",b"heim",b"heis",b"hevm",b"hevs",b"mif1",b"msf1"}

def is_heif(path: Path) -> bool:
    with Path(path).open("rb") as f:
        header=f.read(64)
    if len(header)<16 or header[4:8]!=b"ftyp" or header[8:12] in (b"avif",b"avis"):
        return False
    return header[8:12] in BRANDS or any(header[i:i+4] in BRANDS for i in range(16,len(header)-3,4))

def decode_heif(path: Path):
    import pillow_heif
    image=pillow_heif.open_heif(Path(path),convert_hdr_to_8bit=False,hdr_to_16bit=True)
    w,h=image.size
    if w<80 or h<80 or w*h>80_000_000:
        raise ValueError("invalid_HEIF_dimensions")
    bits=int(image.info.get("bit_depth",8))
    if bits not in (8,10,12,16):
        raise ValueError("unsupported_HEIF_signal_bits")
    rgb=np.asarray(image)
    if rgb.dtype not in (np.uint8,np.uint16):
        raise ValueError("unsupported_HEIF_pixel_type")
    if bits>8 and rgb.dtype!=np.uint16:
        raise ValueError("HEIF_precision_loss")
    if rgb.ndim==2:
        rgb=np.repeat(rgb[:,:,None],3,axis=2)
    if rgb.ndim!=3 or rgb.shape[2] not in (3,4):
        raise ValueError("unsupported_HEIF_channels")
    if rgb.shape[2]==4:
        alpha=rgb[:,:,3]
        max_value=np.iinfo(rgb.dtype).max
        full_signal=((1<<bits)-1)<<(16-bits) if rgb.dtype==np.uint16 else 255
        if not (np.all(alpha==max_value) or np.all(alpha==full_signal)):
            raise ValueError("HEIF_non_opaque_alpha_requires_matte")
        rgb=rgb[:,:,:3]
    return np.ascontiguousarray(rgb),bits
