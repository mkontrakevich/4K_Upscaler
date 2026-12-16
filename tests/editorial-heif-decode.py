"""Real HEIF encode/decode smoke; no network or paid provider."""
import sys
import hashlib
import tifffile
import tempfile
from pathlib import Path
import numpy as np
from PIL import Image
import pillow_heif

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from editorial_heif_decode import decode_heif,is_heif

pillow_heif.register_heif_opener()
with tempfile.TemporaryDirectory() as d:
    root=Path(d)
    source=root/"original.heic"
    # Asymmetric fixture verifies primary resolution and orientation.
    rgb=np.zeros((480,640,3),dtype=np.uint8)
    rgb[:240,:320]=[220,20,20]
    rgb[240:,320:]=[20,220,20]
    rgb=np.clip(rgb.astype(np.int16)+np.random.default_rng(42).integers(-16,17,size=rgb.shape),0,255).astype(np.uint8)
    Image.fromarray(rgb).save(source,format="HEIF",quality=95)
    original=source.read_bytes()
    for name in ("original.heic","original.heif","extensionless"):
        p=root/name
        p.write_bytes(original)
        assert is_heif(p),name
        decoded,bits=decode_heif(p)
        assert bits==8 and decoded.dtype==np.uint8 and decoded.shape==(480,640,3),name
        assert decoded[120,160,0]>decoded[120,160,1]+100,name
        assert decoded[360,480,1]>decoded[360,480,0]+100,name
        assert p.read_bytes()==original,name
    from editorial_raster_technical_master import prepare
    digest=hashlib.sha256(original).hexdigest()
    result=prepare(source,root/"tech","123e4567-e89b-42d3-a456-426614174000",digest)
    assert result["source_kind"]=="RASTER" and result["source_signal_bits"]==8
    assert result["source_sha256"]==digest and result["HDR_applied"] is False
    assert result["source_decoder"]=="pillow-heif/libheif"
    master=tifffile.imread(root/"tech"/"master16.tif")
    assert master.dtype==np.uint16 and master.shape==(480,640,3)
    assert source.read_bytes()==original
    png=root/"original.png"
    Image.fromarray(rgb).save(png)
    assert not is_heif(png)
print("HEIC/HEIF real decoder, extensionless source, orientation and immutable original: PASS")
