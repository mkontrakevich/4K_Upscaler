import sys,unittest
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.sign_mask import guided_mask,encode_native,transport_raster,normalized_rect
from portrait_source_lock import text_mask_rect

class NativeSign(unittest.TestCase):
    def test_native_roundtrip_across_tiles(self):
        a=np.zeros((786,2048),np.uint8)
        a[130:144,100:1950]=255
        a[150:160,100:1950]=255
        a[460:475,200:1800]=255
        boxes,enc=encode_native(a)
        self.assertGreater(len(boxes),1)
        self.assertTrue(np.array_equal(transport_raster(enc,boxes,(2048,786)),a))
        for rect in [(0,0,2048,786),(123,12,1000,565),(1024,393,2048,786)]:
            self.assertEqual(text_mask_rect(normalized_rect(rect,(2048,786)),(2048,786)),rect)
    def test_holds_unrepresentable_and_sparse(self):
        a=np.zeros((32,32),np.uint8);a[1,1]=255
        with self.assertRaisesRegex(ValueError,'DENSITY'):encode_native(a)
        with self.assertRaises(ValueError):normalized_rect((1,1,2,2),(20000,20000))
    def test_explicit_foreground_and_exclusion(self):
        im=Image.new('RGB',(90,60),(239,240,240));d=ImageDraw.Draw(im)
        d.rectangle((15,18,44,22),fill=(45,70,100))
        d.line((5,30,85,30),fill=(40,40,40),width=1)
        d.rectangle((55,18,75,22),fill=(45,70,100))
        sha='a'*64;guide={'schema':'mg4k-sign-guide-v1','sourceSha':sha,'size':[90,60],'regions':[{
          'include':[[[10,12],[80,12],[80,35],[10,35]]],'exclude':[[[54,14],[80,14],[80,25],[54,25]]],
          'polarity':'dark','contrast':25,'blueChroma':15,'radius':5}]}
        mask,u=guided_mask(im,guide,sha)
        self.assertTrue((mask[18:23,15:45]==255).all())
        self.assertFalse(mask[30].any());self.assertFalse(mask[18:23,55:76].any())
        self.assertFalse((mask.astype(bool)&u.astype(bool)).any())
        with self.assertRaisesRegex(ValueError,'SOURCE_HOLD'):guided_mask(im,guide,'b'*64)
    def test_material_filter_keeps_source_glyph_and_flags_distractor(self):
        image = Image.new('RGB', (100, 70), (230, 230, 230))
        draw = ImageDraw.Draw(image)
        # Both regions are dark and blue relative to the same facade.
        draw.rectangle((15, 20, 35, 24), fill=(40, 65, 110))
        draw.rectangle((48, 20, 75, 24), fill=(75, 55, 75))
        region = {
            'include': [[[10, 15], [82, 15], [82, 28], [10, 28]]],
            'polarity': 'dark', 'contrast': 25, 'blueChroma': 0, 'radius': 6,
        }
        sha = 'a' * 64
        guide = {'schema': 'mg4k-sign-guide-v1', 'sourceSha': sha,
                 'size': [100, 70], 'regions': [region]}
        baseline, _ = guided_mask(image, guide, sha)
        self.assertEqual(baseline[22, 65], 255)
        region['materials'] = {
            'sign': [[[18, 21], [23, 21], [23, 23], [18, 23]]],
            'background': [
                [[55, 21], [60, 21], [60, 23], [55, 23]],
                [[55, 30], [60, 30], [60, 33], [55, 33]],
            ],
        }
        mask, uncertain = guided_mask(image, guide, sha)
        self.assertTrue((mask[20:25, 15:36] == 255).all())
        self.assertFalse(mask[20:25, 48:76].any())
        self.assertEqual(uncertain[22, 65], 255)
        region['materials']['sign'] = region['materials']['background']
        mask, uncertain = guided_mask(image, guide, sha)
        self.assertFalse(mask.any())
        self.assertEqual(uncertain[22, 65], 255)

if __name__=='__main__':unittest.main()
