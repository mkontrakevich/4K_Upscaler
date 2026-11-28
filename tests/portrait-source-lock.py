"""Synthetic full-frame tests; no person recognition or real user photos."""
import tempfile
import hashlib
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from PIL import Image
import portrait_source_lock as p

def run():
    p.LONG_EDGE=384
    with tempfile.TemporaryDirectory() as td:
        root=Path(td)
        # Distinct corners and asymmetric features exercise full frame, geometry,
        # grayscale and uniform detail constraints in portrait and landscape.
        yy,xx=np.mgrid[:160,:120]
        g=(30+((xx*3+yy*2)%190)).astype(np.uint8)
        g[0:12,0:12]=12;g[-12:,-12:]=235
        for source_image in [Image.fromarray(g),Image.fromarray(np.stack([g,g,g],axis=-1)),Image.fromarray(np.stack([g,g//2,255-g],axis=-1)),Image.fromarray(g.T)]:
            source=root/"source.png";out=root/"result.png"
            source_image.save(source)
            src_before=source.read_bytes()
            report=p.portrait_master(source,out)
            assert source.read_bytes()==src_before
            assert report["passed"] and all(report["checks"].values())
            proof=report["portrait_lock"]
            assert all(proof[k] for k in ["no_crop","no_geometry_warp","no_generative_pixels","no_colorization","human_visual_qa_required"])
            assert proof["source_sha256"]==hashlib.sha256(src_before).hexdigest()
            assert proof["result_sha256"]==hashlib.sha256(out.read_bytes()).hexdigest()
            with Image.open(out) as im:
                assert max(im.size)==384 and im.mode==source_image.mode
                base=np.asarray(source_image.resize(im.size,Image.Resampling.BICUBIC),dtype=np.int16)
                arr=np.asarray(im,dtype=np.int16)
                assert np.max(np.abs(arr-base))<=3
                if im.mode=="RGB":
                    assert np.array_equal(arr[:,:,0]-arr[:,:,1],base[:,:,0]-base[:,:,1])
                    assert np.array_equal(arr[:,:,2]-arr[:,:,1],base[:,:,2]-base[:,:,1])
            # Existing higher-than-target sources are not downsampled.
        source_image=Image.new("L",(400,450),127)
        source_image.save(source);p.portrait_master(source,out)
        with Image.open(out) as im: assert im.size==(400,450)
        Image.new("RGBA",(80,90)).save(source)
        try: p.portrait_master(source,out)
        except ValueError as e: assert "PORTRAIT_UNSUPPORTED_PIXEL_MODE" in str(e)
        else: raise AssertionError("Unsupported mode did not HOLD")
    print("PORTRAIT_LOCK full-frame synthetic regression: PASS")

if __name__=="__main__": run()
