"""Isolated diagnostic codec. Not a production MG4K transport authorization."""
import numpy as np
from PIL import Image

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


