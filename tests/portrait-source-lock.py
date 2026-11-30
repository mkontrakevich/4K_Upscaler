"""Synthetic full-frame tests; no person recognition or real user photos."""
import tempfile
import hashlib
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from PIL import Image, ImageDraw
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
        # Text and numerals are exact source-derived pixels, not inferred glyphs.
        for mode,size in [("RGB",(245,143)),("L",(143,245)),("RGBA",(420,460))]:
            image=Image.new(mode,size,255 if mode=="L" else (234,219,181,255) if mode=="RGBA" else (234,219,181))
            draw=ImageDraw.Draw(image)
            draw.text((10,12),"MARINS 0123456789 / A-B",fill=0 if mode=="L" else (22,48,70,255) if mode=="RGBA" else (22,48,70))
            draw.rectangle((8,40,73,55),outline=0 if mode=="L" else (22,48,70,255) if mode=="RGBA" else (22,48,70))
            image.save(source)
            original=source.read_bytes()
            report=p.text_master(source,out)
            assert report["decision"]=="TEXT_SOURCE_LOCK_PASS"
            assert all(report["checks"].values())
            assert source.read_bytes()==original
            proof=report["text_lock"]
            assert proof["source_sha256"]==hashlib.sha256(original).hexdigest()
            assert proof["result_sha256"]==hashlib.sha256(out.read_bytes()).hexdigest()
            with Image.open(out) as result:
                expected=image.resize(result.size,Image.Resampling.BICUBIC)
                assert np.array_equal(np.asarray(result),np.asarray(expected))
                assert max(result.size)>=384 and result.mode==mode
        # A hollow O is protected by glyph shape, not its bounding rectangle.
        import base64,json,zlib
        src=Image.new("RGB",(192,128),(220,220,220))
        draw=ImageDraw.Draw(src)
        draw.rectangle((38,34,81,73),fill=(20,30,40))
        draw.rectangle((46,42,73,65),fill=(220,220,220))
        src.save(source)
        candidate=root/"candidate.png"
        Image.new("RGB",(384,256),(110,130,150)).save(candidate)
        boxes=[[0,0,10000,10000]]
        mask=(np.asarray(src)[:,:,0]<100).astype(np.uint8)
        entry={"w":192,"h":128,"b":base64.b64encode(np.packbits(mask.ravel()).tobytes()).decode("ascii")}
        encoded=base64.b64encode(zlib.compress(json.dumps([entry]).encode())).decode("ascii")
        proof=p.selective_text_master(source,candidate,out,boxes,encoded)
        assert all(proof["checks"].values()),proof
        assert proof["regions"]==boxes and proof["version"]==2
        assert proof["mask_sha256"]==hashlib.sha256(encoded.encode()).hexdigest()
        with Image.open(out) as result:
            expected=src.resize(result.size,Image.Resampling.BICUBIC)
            assert result.getpixel((80,100))==expected.getpixel((80,100))
            assert result.getpixel((120,108))==(110,130,150) # inside the O
            assert result.getpixel((300,100))==(110,130,150)
        assert proof["source_sha256"]==hashlib.sha256(source.read_bytes()).hexdigest()
        assert proof["result_sha256"]==hashlib.sha256(out.read_bytes()).hexdigest()
        try: p.decode_text_masks("AAAA",boxes)
        except ValueError: pass
        else: raise AssertionError("Invalid mask accepted")
        Image.new("RGB",(384,300)).save(candidate)
        try: p.selective_text_master(source,candidate,out,boxes,encoded)
        except ValueError as e: assert "GEOMETRY_HOLD" in str(e)
        else: raise AssertionError("Mismatched geometry did not HOLD")
    print("PORTRAIT, TEXT and SELECTIVE TEXT LOCK synthetic regression: PASS")

if __name__=="__main__": run()
