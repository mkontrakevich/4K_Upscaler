"""Offline, source-bound SIGN LOCK candidate from explicit local polygon guidance.

The guide is an operator hint, not semantic proof. The result is NEVER approved
or eligible for automatic MG4K handoff. No external calls. Every foreground
sample is from the original oriented raster, never a generated glyph.
"""
from __future__ import annotations
import argparse
import base64
import hashlib
import json
import math
import sys
import zlib
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageChops
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from portrait_source_lock import decode_text_masks, text_mask_rect

from spatial.source_raster import MAX_PIXELS, read_review

def digest(b): return hashlib.sha256(b).hexdigest()

def read_source(path): return read_review(path)

def polygons_mask(size, polygons):
    w,h=size
    if not isinstance(polygons,list) or len(polygons)>256: raise ValueError('GUIDANCE_LIMIT')
    im=Image.new('L',size)
    draw=ImageDraw.Draw(im)
    for poly in polygons:
        if (not isinstance(poly,list) or not 3<=len(poly)<=256 or
            any(not isinstance(p,list) or len(p)!=2 or not all(type(v)==int for v in p) or not (0<=p[0]<w and 0<=p[1]<h) for p in poly)):
            raise ValueError('GUIDANCE_POLYGON_HOLD')
        draw.polygon([tuple(p) for p in poly],fill=255)
    return np.asarray(im)>0

def material_foreground(rgb, selected, materials):
    """Match source pixels against annotated sign and surrounding materials."""
    import cv2

    if not isinstance(materials, dict) or set(materials) != {'sign', 'background'}:
        raise ValueError('GUIDANCE_MATERIALS_HOLD')
    height, width = selected.shape
    palettes = {}
    for kind, samples in materials.items():
        if not isinstance(samples, list) or not 1 <= len(samples) <= 16:
            raise ValueError('GUIDANCE_MATERIALS_HOLD')
        colors = []
        for sample in samples:
            points = polygons_mask((width, height), [sample])
            if np.count_nonzero(points) < 9:
                raise ValueError('GUIDANCE_MATERIALS_HOLD')
            colors.append(np.median(rgb[points], axis=0))
        palettes[kind] = cv2.cvtColor(
            np.asarray(colors, dtype=np.float32)[None] / 255, cv2.COLOR_RGB2LAB
        )[0]

    if not np.any(selected):
        return selected
    pixels = cv2.cvtColor(rgb[selected].reshape(-1, 1, 3) / 255, cv2.COLOR_RGB2LAB)[:, 0]
    distances = {}
    for kind, colors in palettes.items():
        distance = np.full(len(pixels), np.inf, dtype=np.float32)
        for color in colors:
            np.minimum(distance, np.linalg.norm(pixels - color, axis=1), out=distance)
        distances[kind] = distance

    # A pixel must match an observed sign material and be distinctly closer
    # to it than to each sampled facade, cable, or other distractor material.
    foreground = selected.copy()
    foreground[selected] = (distances['sign'] <= 18) & (
        distances['sign'] + 6 < distances['background']
    )
    return foreground


def guided_mask(im,guide,source_sha):
    import cv2
    if guide.get('schema')!='mg4k-sign-guide-v1' or guide.get('sourceSha')!=source_sha or guide.get('size')!=list(im.size):
        raise ValueError('GUIDANCE_SOURCE_HOLD')
    rgb=np.asarray(im).astype(np.float32)
    gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    result=np.zeros(gray.shape,bool); uncertain=np.zeros_like(result)
    regions=guide.get('regions')
    if not isinstance(regions,list) or not 1<=len(regions)<=48:raise ValueError('GUIDANCE_LIMIT')
    for region in regions:
        # Bright local envelope in the native source raster. The signed
        # contrast test is explicit; a white halo never substitutes for dark ink.
        pol=region.get('polarity'); c=region.get('contrast'); chroma=region.get('blueChroma')
        if pol not in ('dark','light') or type(c) not in (int,float) or not 8<=c<=110 or (chroma is not None and (type(chroma) not in (int,float) or not 0<=chroma<=100)):
            raise ValueError('GUIDANCE_THRESHOLDS')
        support=polygons_mask(im.size,region.get('include'))
        exclude=polygons_mask(im.size,region.get('exclude',[]))
        # Background envelope uses an actual neighborhood, not painted pixels.
        radius=region.get('radius',7)
        if type(radius)!=int or not 2<=radius<=25:raise ValueError('GUIDANCE_RADIUS')
        kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(radius*2+1,radius*2+1))
        delta=(cv2.morphologyEx(gray,cv2.MORPH_CLOSE,kernel)-gray if pol=='dark' else gray-cv2.morphologyEx(gray,cv2.MORPH_OPEN,kernel))
        possible=support & ~exclude & (delta>=c*.55)
        selected=possible & (delta>=c)
        if chroma is not None:
            # Useful for coloured signage against neutral wires. Not applied to
            # neutral signs; wire/sign occlusion cannot be disambiguated here.
            selected &= rgb[:,:,2]-rgb[:,:,0]>=chroma
        if 'materials' in region:
            selected = material_foreground(rgb, selected, region['materials'])
        # Optional thick-core seed suppresses isolated one-pixel cables.
        # It also risks losing thin script; discarded samples remain uncertain.
        # No automatic claim of complete lettering.
        core=region.get('minCore',0)
        if type(core)!=int or not 0<=core<=2:raise ValueError('GUIDANCE_CORE')
        if core:
            k=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(core*2+1,core*2+1))
            seeds=cv2.morphologyEx(selected.astype(np.uint8),cv2.MORPH_OPEN,k)
            selected &= cv2.dilate(seeds,k)>0
        result |= selected
        uncertain |= possible & ~selected
    # Global explicit exclusion applies to all regions, including overlaps.
    excluded=polygons_mask(im.size,guide.get('exclude',[]))
    result &= ~excluded
    uncertain &= ~result & ~excluded
    return (result.astype(np.uint8)*255,uncertain.astype(np.uint8)*255)

def normalized_rect(rect,size):
    # For modest native rasters, choose normalized edges that map back to the
    # exact integer source window with the processor's floor/ceil convention.
    l,t,r,b=rect;w,h=size
    box=[math.ceil(l*10000/w),math.ceil(t*10000/h),math.floor(r*10000/w),math.floor(b*10000/h)]
    if text_mask_rect(box,size)!=rect:raise ValueError('NATIVE_COORDINATE_HOLD')
    return box

def encode_native(mask):
    """Tile without scaling or changing one foreground bit. Sparse/overdense
    tiles that violate existing transport limits HOLD rather than relax gates."""
    h,w=mask.shape
    if not 6<=w<=10000 or not 6<=h<=10000 or w*h>MAX_PIXELS or mask.dtype!=np.uint8 or not np.isin(mask,[0,255]).all():
        raise ValueError('NATIVE_MASK_HOLD')
    rows=[];items=[]
    def visit(l,t,r,b):
        tile=mask[t:b,l:r];count=int(np.count_nonzero(tile))
        if not count:return
        tw,th=r-l,b-t
        if tw>1024 or th>1024 or tw*th>263169:
            if tw>=th:
                m=(l+r)//2;visit(l,t,m,b);visit(m,t,r,b)
            else:
                m=(t+b)//2;visit(l,t,r,m);visit(l,m,r,b)
            return
        # Tighten sparse windows, retaining >=6 pixels per side. We never
        # discard small isolated components; if limits fail, HOLD.
        yy,xx=np.nonzero(tile)
        if count/(tw*th)<.006:
            x0,x1=int(xx.min())+l,int(xx.max())+l+1;y0,y1=int(yy.min())+t,int(yy.max())+t+1
            if x1-x0<6:x0=max(l,min(x0,r-6));x1=x0+6
            if y1-y0<6:y0=max(t,min(y0,b-6));y1=y0+6
            if (x0,y0,x1,y1)!=(l,t,r,b):return visit(x0,y0,x1,y1)
        if min(tw,th)<6 or count<8 or not .006<=count/(tw*th)<=.65:raise ValueError('NATIVE_TILE_DENSITY_HOLD')
        rows.append(normalized_rect((l,t,r,b),(w,h)))
        items.append({'w':tw,'h':th,'b':base64.b64encode(np.packbits(tile>0).tobytes()).decode()})
    visit(0,0,w,h)
    if not 1<=len(rows)<=48:raise ValueError('NATIVE_TILE_COUNT_HOLD')
    encoded=base64.b64encode(zlib.compress(json.dumps(items,separators=(',',':')).encode(),9)).decode()
    recovered=transport_raster(encoded,rows,(w,h))
    if not np.array_equal(recovered,mask):raise ValueError('NATIVE_ROUNDTRIP_HOLD')
    return rows,encoded

def transport_raster(encoded,regions,size):
    """Exact pre-padding glyph coverage in oriented source coordinates."""
    if min(size)<2 or size[0]*size[1]>MAX_PIXELS:raise ValueError('NATIVE_MASK_HOLD')
    out=Image.new('L',size)
    for box,mask in zip(regions,decode_text_masks(encoded,regions)):
        l,t,r,b=text_mask_rect(box,size)
        if min(r-l,b-t)<2:raise ValueError('TEXT_MASK_OUTPUT_TOO_SMALL')
        if abs(mask.width/mask.height-(box[2]-box[0])*size[0]/((box[3]-box[1])*size[1]))>max(.25,2/mask.height):
            raise ValueError('TEXT_MASK_ASPECT_HOLD')
        out.paste(ImageChops.lighter(out.crop((l,t,r,b)),mask.resize((r-l,b-t),Image.Resampling.NEAREST)),(l,t))
    return np.asarray(out).copy()

def write_artifacts(prefix, mask, source_sha, size, regions, encoded):
    blob=mask.tobytes()
    meta={'schema':'mg4k-source-protection-v1','sourceSha':source_sha,'maskSha':digest(blob),'width':size[0],'height':size[1],
          'coordinateSpace':'exif-oriented-source-pixels','foreground':255,'status':'REVIEW_ONLY_UNVERIFIED',
          'transportSha':digest(encoded.encode('ascii')),'regionCount':len(regions)}
    # Exclusive creation avoids replacing an earlier reviewed artifact.
    for suffix,data in [('.bin',blob),('.json',json.dumps(meta,indent=2).encode()),('.transport.json',json.dumps({'sourceSha':source_sha,'size':list(size),'status':'REVIEW_ONLY_UNVERIFIED','regions':regions,'encoded':encoded}).encode())]:
        with open(str(prefix)+suffix,'xb') as f:f.write(data)
    return meta

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',required=True);p.add_argument('--guide');p.add_argument('--transport');p.add_argument('--output-prefix',required=True)
    a=p.parse_args()
    if bool(a.guide)==bool(a.transport):p.error('choose exactly one of --guide and --transport')
    im,sha=read_source(a.source)
    if a.guide:
        mask,uncertain=guided_mask(im,json.loads(Path(a.guide).read_text()),sha)
        regions,encoded=encode_native(mask)
        with open(a.output_prefix+'.uncertain.bin','xb') as f:f.write(uncertain.tobytes())
    else:
        d=json.loads(Path(a.transport).read_text())
        if d.get('sourceSha')!=sha or d.get('size')!=list(im.size):raise ValueError('TRANSPORT_SOURCE_HOLD')
        regions,encoded=d['regions'],d['encoded'];mask=transport_raster(encoded,regions,im.size)
    print(json.dumps(write_artifacts(a.output_prefix,mask,sha,im.size,regions,encoded)))
if __name__=='__main__':main()
