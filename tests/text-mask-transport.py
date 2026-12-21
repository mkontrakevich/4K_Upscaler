"""Lossless and bounded Python/JS transport contract, no image or network calls."""
import base64,zlib,json,sys,hashlib,io,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from portrait_source_lock import decode_text_masks,read_text_mask_prefix

class TextMaskContract(unittest.TestCase):
    def make(self,w=1024,h=256):
        rng=np.random.default_rng(42)
        mask=rng.integers(0,2,(h,w),dtype=np.uint8)
        entry=dict(w=w,h=h,b=base64.b64encode(np.packbits(mask).tobytes()).decode())
        return mask,base64.b64encode(zlib.compress(json.dumps([entry]).encode())).decode()
    def test_lossless_large_mask_and_prefix(self):
        for w,h in [(1024,256),(792,331)]:
            expected,encoded=self.make(w,h)
            self.assertGreater(len(encoded),6000)
            prefix=encoded.encode();source=b"raw-image-bytes"
            stream=io.BytesIO(prefix+source)
            parsed=read_text_mask_prefix(stream,len(prefix),hashlib.sha256(prefix).hexdigest())
            self.assertEqual(stream.read(),source)
            [mask]=decode_text_masks(parsed,[[0,0,10000,10000]])
            self.assertTrue(np.array_equal(np.asarray(mask)>0,expected>0))
            with self.assertRaises(ValueError):read_text_mask_prefix(io.BytesIO(prefix),len(prefix),"a"*64)
            with self.assertRaises(ValueError):read_text_mask_prefix(io.BytesIO(prefix[:-1]),len(prefix),hashlib.sha256(prefix).hexdigest())
    def test_bounds(self):
        for w,h in [(1025,256),(1024,259)]:
            _,encoded=self.make(w,h)
            with self.assertRaises(ValueError): decode_text_masks(encoded,[[0,0,10000,10000]])
        with self.assertRaises(ValueError):read_text_mask_prefix(io.BytesIO(),3_000_001,"a"*64)
if __name__=="__main__":unittest.main()
