"""Disk-backed native RGB16 ownership diagnostic. Never an approved master.

The reduced-reference entrypoint only accepts an exact, deterministic preview
of a native TIFF, and preserves both hashes. It does NOT rebind a scene to the
TIFF or claim that a reduced scene verifies any native geometry. Mask absence
is explicit; no zero-filled substitute mask is exported for an absent mask.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path
import numpy as np
from PIL import Image
import tifffile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.native_pose_audit import (EMPTY, BLOCK, require, pose_math,
    lift_intrinsics, validate_scene, load_json, sha)

MAX_PIXELS=48_000_000
MAX_BYTES=320_000_000
MAX_REFERENCE_SIDE=2048
FORMATS={'owner.u32le':('<u4',1),'rgb16le':('<u2',3),
    'unknown.bin':('u1',1),'georisk.bin':('u1',1),'unverified.bin':('u1',1)}
MASK_FORMATS={'foreground.bin':('u1',1),'uncertain.bin':('u1',1)}

def file_sha(path):
    with open(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def native_mmap(path):
    """Separate strict diagnostic reader; existing source-raster caps unchanged."""
    path=Path(path)
    require(path.is_file() and 0<path.stat().st_size<=MAX_BYTES,'TILED_FILE_SIZE_HOLD')
    with tifffile.TiffFile(path) as t:
        p=t.pages[0]
        require(len(t.pages)==len(t.series)==1 and not p.subifds
          and p.dtype==np.dtype('uint16') and p.photometric==2 and p.planarconfig==1
          and p.samplesperpixel==3 and not p.extrasamples and p.is_memmappable
          and p.shape==(p.imagelength,p.imagewidth,3)
          and 1<=p.imagewidth*p.imagelength<=MAX_PIXELS
          and (not p.tags.get('Orientation') or p.tags['Orientation'].value==1),
          'TILED_NATIVE_RGB16_HOLD')
    return tifffile.memmap(path,mode='r')

def reduced_reference(rgb,side=MAX_REFERENCE_SIDE):
    """Exact prior producer round-to-8-bit then Lanczos preview, not tone correction."""
    h,w=rgb.shape[:2]
    require(16<=side<=MAX_REFERENCE_SIDE and h*w<=MAX_PIXELS,'TILED_REFERENCE_SIZE_HOLD')
    pixels=np.empty((h*w,3),np.uint8)
    source=rgb.reshape(-1,3)
    for start in range(0,h*w,BLOCK):
        end=min(start+BLOCK,h*w)
        pixels[start:end]=((source[start:end].astype(np.uint32)+128)//257).astype(np.uint8)
    im=Image.fromarray(pixels.reshape(h,w,3))
    im.thumbnail((side,side),Image.Resampling.LANCZOS)
    return im

def gamma_reference(rgb,side,white):
    # Display-only single global transform. Source TIFF remains exactly unchanged.
    import cv2
    require(type(white) in (float,int) and np.isfinite(white) and 1/65535<=white<=1
        and 16<=side<=MAX_REFERENCE_SIDE,'TILED_DISPLAY_WHITE_HOLD')
    h,w=rgb.shape[:2];scale=min(1.,side/max(h,w))
    view=cv2.resize(rgb,(max(1,round(w*scale)),max(1,round(h*scale))),interpolation=cv2.INTER_AREA)
    f=np.power(np.clip(view.astype(np.float32)/65535./white*.96,0,1),1/2.2)
    return Image.fromarray(np.uint8(np.rint(f*255)))

def blocks(n,w,h,depth,k,pose,block):
    gh,gw=depth.shape
    r,c,target=pose_math(pose,k);src=lift_intrinsics(k,gw,gh,w,h);dst=lift_intrinsics(target,gw,gh,w,h)
    for start in range(0,n,block):
        si=np.arange(start,min(start+block,n),dtype=np.uint32)
        x=si%w;y=si//w
        gx=((x.astype(np.uint64)*2+1)*gw//(2*w)).astype(np.intp)
        gy=((y.astype(np.uint64)*2+1)*gh//(2*h)).astype(np.intp)
        z=depth[gy,gx]
        xyz=np.stack(((x-src['cx'])*z/src['fx'],(y-src['cy'])*z/src['fy'],z),axis=1)
        view=(xyz-c)@r
        keep=view[:,2]>1e-4;si=si[keep];view=view[keep]
        px=dst['fx']*view[:,0]/view[:,2]+dst['cx'];py=dst['fy']*view[:,1]/view[:,2]+dst['cy']
        keep=np.isfinite(px)&np.isfinite(py)&(px>=-.5)&(px<w-.5)&(py>=-.5)&(py<h-.5)
        di=np.floor(py[keep]+.5).astype(np.intp)*w+np.floor(px[keep]+.5).astype(np.intp)
        yield si[keep],di,view[keep,2]

def project(rgb,depth,edges,k,pose,out,mask=None,risk=None,block=BLOCK):
    """Global z-buffer across source blocks. Files are created in a new directory."""
    h,w=rgb.shape[:2];n=h*w;gh,gw=depth.shape;out=Path(out)
    require(rgb.dtype==np.uint16 and rgb.shape==(h,w,3) and 1<=n<=MAX_PIXELS
        and type(block) is int and 1<=block<=BLOCK and depth.shape==edges.shape
        and np.isfinite(depth).all() and (depth>0).all(),'TILED_INPUT_HOLD')
    require((mask is None)==(risk is None),'TILED_MASK_PAIR_HOLD')
    if mask is not None:
        require(mask.dtype==risk.dtype==np.uint8 and mask.size==risk.size==n,'TILED_MASK_SIZE_HOLD')
        mask=mask.reshape(-1);risk=risk.reshape(-1)
        for start in range(0,n,block):
            for m in (mask,risk):
                a=m[start:start+block];require(np.all((a==0)|(a==255)),'TILED_MASK_BINARY_HOLD')
    formats={**FORMATS,**(MASK_FORMATS if mask is not None else {})}
    # Output + temporary depth/count/owner-seen + headroom; refuse before allocation.
    expected=n*(sum(np.dtype(t).itemsize*c for t,c in formats.values())+8+4+1)
    require(out.parent.is_dir() and shutil.disk_usage(out.parent).free>=expected+64*1024*1024,'TILED_DISK_SPACE_HOLD')
    out.mkdir(exist_ok=False)
    def mm(name,dtype,shape):
        return np.memmap(out/name,dtype=dtype,mode='w+',shape=shape)
    near=mm('.depth.tmp','<f8',(n,));near[:]=np.inf
    count=mm('.count.tmp','<u4',(n,));count[:]=0
    owner=mm('owner.u32le','<u4',(n,));owner[:]=EMPTY
    for si,di,z in blocks(n,w,h,depth,k,pose,block):
        np.minimum.at(near,di,z);np.add.at(count,di,1)
    for si,di,z in blocks(n,w,h,depth,k,pose,block):
        keep=z==near[di];np.minimum.at(owner,di[keep],si[keep])
    output={key:mm(key,t,(n,c) if c>1 else (n,)) for key,(t,c) in formats.items() if key!='owner.u32le'}
    seen=mm('.seen.tmp','u1',(n,));seen[:]=0
    source=rgb.reshape(-1,3)
    stats=dict(total=n,selected=0,holes=0,collisionTargets=0,projectedInputSamples=0,
        geometricRisk=0,unverified=n)
    if mask is not None:stats.update(sourceForeground=0,retainedForeground=0,sourceUncertainty=0,
        retainedUncertainty=0,protectedGeometricRisk=0)
    for start in range(0,n,block):
        end=min(start+block,n);o=owner[start:end];valid=o!=EMPTY;idx=o[valid].astype(np.intp)
        require(len(np.unique(idx))==len(idx) and not np.any(seen[idx]),'TILED_DUPLICATE_OWNER_HOLD')
        seen[idx]=1
        a=np.zeros((end-start,3),'<u2');a[valid]=source[idx]
        unknown=(~valid).astype(np.uint8)*255
        c=count[start:end];g=(~valid)|(c>1)
        gx=((idx%w*2+1)*gw//(2*w)).astype(np.intp);gy=((idx//w*2+1)*gh//(2*h)).astype(np.intp)
        g[valid]|=edges[gy,gx]
        output['rgb16le'][start:end]=a;output['unknown.bin'][start:end]=unknown
        output['georisk.bin'][start:end]=g.astype(np.uint8)*255;output['unverified.bin'][start:end]=255
        require(np.array_equal(output['rgb16le'][start:end][valid],source[idx]),'TILED_RGB_EXACT_HOLD')
        stats['selected']+=int(valid.sum());stats['holes']+=int((~valid).sum())
        stats['collisionTargets']+=int((c>1).sum());stats['projectedInputSamples']+=int(c.sum(dtype=np.uint64))
        stats['geometricRisk']+=int(g.sum())
        if mask is not None:
            fg=np.zeros(end-start,np.uint8);un=np.zeros_like(fg);fg[valid]=mask[idx];un[valid]=risk[idx]
            output['foreground.bin'][start:end]=fg;output['uncertain.bin'][start:end]=un
            stats['sourceForeground']+=int(np.count_nonzero(mask[start:end]))
            stats['sourceUncertainty']+=int(np.count_nonzero(risk[start:end]))
            stats['retainedForeground']+=int(np.count_nonzero(fg));stats['retainedUncertainty']+=int(np.count_nonzero(un))
            stats['protectedGeometricRisk']+=int(np.count_nonzero(fg[g]))
    stats['lostInputSamples']=n-stats['selected']
    if mask is not None:stats['lostForeground']=stats['sourceForeground']-stats['retainedForeground']
    for a in [near,count,owner,seen,*output.values()]:a.flush()
    del near,count,seen
    for name in ('.depth.tmp','.count.tmp','.seen.tmp'):(out/name).unlink()
    return stats,{key:file_sha(out/key) for key in formats}

def technical_lineage(tiff,rgb,native_sha,original,qa_file):
    require((original is None)==(qa_file is None),'TILED_TECH_PAIR_HOLD')
    if original is None:return None
    original=Path(original);qa_file=Path(qa_file)
    require(original.is_file() and 0<original.stat().st_size<=MAX_BYTES
        and qa_file.is_file() and 0<qa_file.stat().st_size<=2_000_000,'TILED_TECH_FILE_SIZE_HOLD')
    raw=qa_file.read_bytes();q=load_json(raw);source_sha=file_sha(original)
    h,w=rgb.shape[:2]
    require(q.get('source_sha256')==source_sha and q.get('master_sha256')==native_sha
        and q.get('master_bytes')==Path(tiff).stat().st_size and [q.get('width'),q.get('height')]==[w,h]
        and q.get('technical_status')=='TECHNICAL_QA_PASS' and q.get('master_bit_depth')==16
        and q.get('HDR_applied') is False and q.get('virtual_exposures') is False
        and q.get('local_HDR') is False and q.get('generative_processing') is False
        and (q.get('qa_checks') or {}).get('SOURCE_SHA256')=='PASS'
        and (q.get('qa_checks') or {}).get('TIFF_READBACK')=='PASS'
        and (q.get('qa_checks') or {}).get('HDR_ABSENT')=='PASS'
        and q.get('human_visual_QA')=='PENDING' and q.get('geometry_visual_review')=='PENDING'
        and isinstance(q.get('job_id'),str) and re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}',q['job_id']),
        'TILED_TECH_LINEAGE_HOLD')
    return dict(jobId=q['job_id'],sourceSha=source_sha,qaSha=sha(raw),technicalStatus=q['technical_status'],
        geometry=q.get('geometry'),humanVisualQA='PENDING',localEvidenceOnly=True)

def audit_reduced(tiff,reference,scene_file,pose,out,original=None,qa_file=None,display_white=None):
    rgb=native_mmap(tiff);native_sha=file_sha(tiff)
    tech=technical_lineage(tiff,rgb,native_sha,original,qa_file)
    ref=Path(reference);require(0<ref.stat().st_size<=32_000_000,'TILED_REFERENCE_BYTES_HOLD')
    with Image.open(ref) as im:
        require(im.format=='PNG' and im.mode=='RGB' and max(im.size)<=MAX_REFERENCE_SIDE
          and getattr(im,'n_frames',1)==1 and im.getexif().get(274,1)==1,'TILED_REFERENCE_FORMAT_HOLD')
        ref_rgb=np.array(im)
    if display_white is None:
        derived=reduced_reference(rgb,max(ref_rgb.shape[:2]))
        policy='LINEAR_ROUND_LANCZOS_V1'
    else:
        require(tech is not None and load_json(Path(qa_file).read_bytes()).get('raw_display_white')==display_white,
            'TILED_DISPLAY_QA_WHITE_HOLD')
        derived=gamma_reference(rgb,max(ref_rgb.shape[:2]),display_white)
        policy='GLOBAL_DISPLAY_GAMMA_V1'
    require(np.array_equal(np.asarray(derived),ref_rgb),'TILED_REFERENCE_PIXEL_MISMATCH')
    scene_path=Path(scene_file);require(0<scene_path.stat().st_size<=100_000_000,'TILED_SCENE_SIZE_HOLD')
    raw=scene_path.read_bytes();scene=load_json(raw);rs=file_sha(ref)
    depth,edges,k=validate_scene(scene,ref_rgb.astype(np.uint16)*257,rs)
    stats,hashes=project(rgb,depth,edges,k,pose,out)
    require(file_sha(tiff)==native_sha and file_sha(ref)==rs and file_sha(scene_path)==sha(raw),'TILED_SOURCE_CHANGED_HOLD')
    require(technical_lineage(tiff,rgb,native_sha,original,qa_file)==tech,'TILED_TECH_CHANGED_HOLD')
    receipt=dict(schema='mg4k-tiled-reduced-reference-audit-v1',status='REVIEW_ONLY_UNVERIFIED',
        handoffEligible=False,metricScaleVerified=False,opticsVerified=False,masterApproved=False,
        nativeSha=native_sha,referenceSha=rs,sceneSha=sha(raw),sceneSourceSha=scene['sourceSha'],
        referencePolicy=policy,displayWhite=display_white,referenceSize=list(derived.size),nativeSize=[rgb.shape[1],rgb.shape[0]],sceneGrid=[depth.shape[1],depth.shape[0]],
        exactReducedReference=True,sourceSampleExact=True,protectionStatus='UNAVAILABLE_NO_MASK',
        technicalLineage=tech,requestedPose=pose,pixelCounts=stats,bufferSha=hashes,ownerEmptyValue=int(EMPTY),
        limitation='Reduced reference scene, relative inferred depth, no native geometry verification or TECH approval. No mask/foreground claim. This is native point ownership, not Gaussian RGB compositing.')
    with (Path(out)/'receipt.json').open('x') as f:json.dump(receipt,f,indent=2,allow_nan=False)
    return receipt

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('tiff','reference','scene','pose','out'):p.add_argument('--'+name,required=True)
    p.add_argument('--original');p.add_argument('--tech-qa');p.add_argument('--display-white',type=float)
    a=p.parse_args()
    print(json.dumps(audit_reduced(a.tiff,a.reference,a.scene,json.loads(a.pose),a.out,a.original,a.tech_qa,a.display_white)['pixelCounts']))
if __name__=='__main__':main()
