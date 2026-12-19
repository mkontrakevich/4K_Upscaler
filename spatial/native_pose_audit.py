"""Offline native-sample correspondence audit for a review-only Gaussian scene.

This is NOT a Gaussian color compositor, a technical master, or an approval.
It independently projects each original RGB16 sample at its parent Gaussian
cell's inferred depth. A closest-depth sample wins each integer destination
pixel; exact source samples survive, holes remain holes, and all geometry is
unverified. No interpolated colors, inpainting, network or MG4K handoff.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.source_raster import read_bytes,native_tiff,is_tiff
from spatial.reconstruct import MODEL_ID,MODEL_REVISION,MODEL_FILES
from spatial.sign_mask import transport_raster
from spatial.sign_witness_audit import valid_edit_proof
from spatial.sign_contour_patch import valid_contour_proof

MAX_AUDIT_PIXELS=8_000_000  # explicit bounded full-raster audit, never downsample silently
EMPTY=np.uint32(0xffffffff)
BLOCK=262144
def sha(data):return hashlib.sha256(data).hexdigest()
def is_sha(value):return isinstance(value,str) and re.fullmatch(r'[a-f0-9]{64}',value) is not None
def require(test,reason):
    if not test:raise ValueError(reason)
def load_json(raw):
    obj=json.loads(raw)
    require(isinstance(obj,dict),'AUDIT_OBJECT_HOLD')
    return obj

def validate_bundle(master,scene_raw,context,manifest,transport,mask_raw,risk_raw,mask_receipt_raw,pose_receipt_raw):
    require(is_tiff(master),'AUDIT_MASTER_FORMAT_HOLD')
    # Inspect before allocating full arrays; strict limits are enforced by native_tiff
    # and the independent audit bound. Never create a smaller replacement master.
    import io,tifffile
    with tifffile.TiffFile(io.BytesIO(master)) as tf:
        require(len(tf.pages)==1 and tf.pages[0].imagewidth*tf.pages[0].imagelength<=MAX_AUDIT_PIXELS,'AUDIT_NATIVE_SIZE_HOLD')
    rgb=native_tiff(master);h,w=rgb.shape[:2];n=w*h
    master_sha=sha(master);source=context.get('source_sha256');job=context.get('job_id');rev=context.get('revision_num')
    q=context.get('technical_qa') or {}
    require(is_sha(source) and isinstance(job,str) and re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}',job)
        and type(rev) is int and rev>=1 and context.get('technical_master_ready') is True
        and q.get('job_id')==job and q.get('source_sha256')==source and q.get('master_sha256')==master_sha
        and q.get('master_bytes')==len(master) and q.get('width')==w and q.get('height')==h
        and q.get('master_bit_depth')==16 and q.get('technical_status')=='TECHNICAL_QA_PASS'
        and q.get('HDR_applied') is False and q.get('generative_processing') is False,'AUDIT_MASTER_LINEAGE_HOLD')
    mask_sha,risk_sha=sha(mask_raw),sha(risk_raw)
    require(len(mask_raw)==len(risk_raw)==n,'AUDIT_NATIVE_MASK_SIZE_HOLD')
    mask=np.frombuffer(mask_raw,np.uint8);risk=np.frombuffer(risk_raw,np.uint8)
    require(np.all((mask==0)|(mask==255)) and np.all((risk==0)|(risk==255)),'AUDIT_MASK_BINARY_HOLD')
    encoded=transport.get('encoded')
    require(manifest.get('schema')=='mg4k-source-protection-v1' and manifest.get('status')=='REVIEW_ONLY_UNVERIFIED'
        and manifest.get('coordinateSpace')=='exif-oriented-source-pixels' and manifest.get('foreground')==255
        and manifest.get('sourceSha')==master_sha and manifest.get('maskSha')==mask_sha
        and [manifest.get('width'),manifest.get('height')]==[w,h] and transport.get('sourceSha')==master_sha
        and transport.get('size')==[w,h] and transport.get('status')=='REVIEW_ONLY_UNVERIFIED'
        and isinstance(encoded,str) and manifest.get('transportSha')==sha(encoded.encode('ascii'))
        and manifest.get('regionCount')==len(transport.get('regions',[])),'AUDIT_MASK_MANIFEST_HOLD')
    require(np.array_equal(transport_raster(encoded,transport['regions'],(w,h)).ravel(),mask),'AUDIT_MASK_TRANSPORT_HOLD')
    mr=load_json(mask_receipt_raw);direct=mr.get('schema')=='mg4k-master-direct-mask-v1';replay=mr.get('schema')=='mg4k-master-mask-replay-v1'
    overlap=int(np.count_nonzero(mask&risk))
    contour=mr.get('nativeContourPatch')
    contour_ok=('nativeContourPatch' not in mr or valid_contour_proof(contour,mask_sha,risk_sha,int(np.count_nonzero(mask)),int(np.count_nonzero(risk)),w*h))
    edit_mask=contour['baseMaskSha'] if contour_ok and contour is not None else mask_sha
    edit_risk=contour['baseUncertaintySha'] if contour_ok and contour is not None else risk_sha
    require((direct or replay) and mr.get('status')=='REVIEW_ONLY_UNVERIFIED' and mr.get('handoffEligible') is False
        and mr.get('jobId')==job and mr.get('revision')==rev and mr.get('masterSha')==master_sha
        and mr.get('jobSourceSha' if direct else 'sourceSha')==source
        and mr.get('maskSha' if direct else 'masterMaskSha')==mask_sha and mr.get('uncertaintySha')==risk_sha
        and [mr.get('width'),mr.get('height')]==[w,h]
        and mr.get('foregroundPixels')==int(np.count_nonzero(mask)) and mr.get('uncertainPixels')==int(np.count_nonzero(risk))
        and (not direct or (mr.get('method')=='DIRECT_GUIDED_MASTER_GRID' and mr.get('fullRasterExactReplay') is False
             and mr.get('guideSha') and is_sha(mr['guideSha']) and mr.get('transportSha')==manifest['transportSha'] and overlap==0
             and contour_ok and ('explicitPixelEdits' not in mr or valid_edit_proof(mr['explicitPixelEdits'],edit_mask,edit_risk))))
        and (not replay or ('explicitPixelEdits' not in mr and 'nativeContourPatch' not in mr and mr.get('fullRasterExactReplay') is True and is_sha(mr.get('sourceMaskSha')) and is_sha(mr.get('validSha'))
             and mr.get('protectedUncertaintyOverlap')==overlap)),'AUDIT_MASK_RECEIPT_HOLD')
    scene=load_json(scene_raw);pr=load_json(pose_receipt_raw)
    require(pr.get('schema')=='mg4k-spatial-review-receipt-v2' and pr.get('status')=='REVIEW_ONLY_UNVERIFIED'
        and pr.get('handoffEligible') is False and pr.get('metricScaleVerified') is False and pr.get('opticsVerified') is False
        and pr.get('jobId')==job and pr.get('revision')==rev and pr.get('jobSourceSha')==source
        and pr.get('contextMasterSha')==master_sha and pr.get('sceneSourceKind')=='TECH_MASTER'
        and pr.get('sceneSourceSha')==master_sha and pr.get('sceneSha')==sha(scene_raw)
        and pr.get('sourceProtectionSha')==mask_sha and pr.get('sourceUncertaintySha')==risk_sha
        and pr.get('masterMaskReceiptSha')==sha(mask_receipt_raw)
        and pr.get('uncertaintyKind')==('DIRECT_CONTOUR' if direct else 'TECH_REPLAY_MIXED_OR_PADDING')
        and pr.get('contextMasterApproved')==((context.get('approval') or {}).get('decision')=='APPROVED'),
        'AUDIT_POSE_RECEIPT_LINEAGE_HOLD')
    depth,edges,k=validate_scene(scene,rgb,master_sha)
    gh,gw=depth.shape
    require([pr.get('width'),pr.get('height')]==[gw,gh],'AUDIT_POSE_GRID_HOLD')
    return rgb,mask,risk,depth,edges,k,pr

def validate_scene(scene,rgb,source_sha):
    h,w=rgb.shape[:2];gw,gh=scene.get('width'),scene.get('height')
    require(scene.get('schema')=='mg4k-gaussian-visible-v1' and scene.get('status')=='REVIEW_ONLY'
        and scene.get('sourceSha')==source_sha and scene.get('sourceSize')==[w,h]
        and scene.get('metricScaleVerified') is False and scene.get('opticsVerified') is False
        and scene.get('depthGauge')=='inverse-relative-p05-p95-near1-far4'
        and scene.get('model')=={'id':MODEL_ID,'revision':MODEL_REVISION,'weightsSha':MODEL_FILES['model.safetensors'],'license':'Apache-2.0'}
        and type(gw) is int and type(gh) is int and 2<=gw<=512 and 2<=gh<=512,'AUDIT_SCENE_LINEAGE_HOLD')
    # Recompute the *actual* producer photometric samples, not merely SHA metadata.
    im=Image.fromarray(((rgb.astype(np.uint32)+128)//257).astype(np.uint8))
    im.thumbnail((max(gw,gh),max(gw,gh)),Image.Resampling.LANCZOS)
    require(im.size==(gw,gh),'AUDIT_SCENE_GRID_HOLD')
    expected=np.asarray(im)
    k=scene.get('intrinsics') or {}
    require(all(type(k.get(x)) in (int,float) and np.isfinite(k[x]) for x in ('fx','fy','cx','cy'))
        and k['fx']>0 and k['fy']>0 and k['cx']==(gw-1)/2 and k['cy']==(gh-1)/2,'AUDIT_SCENE_INTRINSICS_HOLD')
    splats=scene.get('splats')
    require(isinstance(splats,list) and len(splats)==gw*gh,'AUDIT_SCENE_GRID_HOLD')
    depth=np.zeros((gh,gw),np.float64);edges=np.zeros_like(depth,bool)
    for s in splats:
        require(isinstance(s,dict) and isinstance(s.get('sourcePixel'),list) and len(s['sourcePixel'])==2,'AUDIT_SCENE_SAMPLE_HOLD')
        x,y=s['sourcePixel']
        require(type(x) is int and type(y) is int and 0<=x<gw and 0<=y<gh and depth[y,x]==0,'AUDIT_SCENE_SAMPLE_HOLD')
        mean=np.asarray(s.get('mean'),np.float64)
        require(mean.shape==(3,) and np.isfinite(mean).all() and 1-1e-10<=mean[2]<=4+1e-10,'AUDIT_SCENE_DEPTH_HOLD')
        z=mean[2];sx=.55*z/k['fx'];sy=.55*z/k['fy'];sz=.15*min(sx,sy)
        cov=np.asarray(s.get('covariance'),np.float64)
        require(abs(k['fx']*mean[0]/z+k['cx']-x)<1e-7 and abs(k['fy']*mean[1]/z+k['cy']-y)<1e-7
            and s.get('rgb')==expected[y,x].tolist() and s.get('opacity')==.98
            and type(s.get('depthEdge')) is bool and cov.shape==(3,3) and np.allclose(cov,np.diag([sx*sx,sy*sy,sz*sz]),rtol=1e-10,atol=1e-15),
            'AUDIT_SCENE_SOURCE_SAMPLE_HOLD')
        depth[y,x]=z;edges[y,x]=s['depthEdge']
    check=np.zeros_like(edges)
    for axis in (0,1):
        diff=np.abs(np.diff(np.log(depth),axis=axis))>.10
        a,b=[slice(None)]*2,[slice(None)]*2;a[axis],b[axis]=slice(None,-1),slice(1,None)
        check[tuple(a)]|=diff;check[tuple(b)]|=diff
    require(np.array_equal(check,edges),'AUDIT_SCENE_DEPTH_EDGE_HOLD')
    return depth,edges,k

def pose_math(p,k):
    require(isinstance(p,dict) and all(type(p.get(x)) in (int,float) and np.isfinite(p[x]) for x in ('yaw','pitch','roll','focalScale')),'AUDIT_POSE_HOLD')
    require(.25<=p['focalScale']<=4,'AUDIT_POSE_HOLD')
    for key,n in [('pivot',3),('translation',3),('shift',2)]:
        v=p.get(key);require(isinstance(v,list) and len(v)==n and all(type(x) in (int,float) and np.isfinite(x) for x in v),'AUDIT_POSE_HOLD')
    y,x,z=np.deg2rad([p['yaw'],p['pitch'],p['roll']]);cy,sy=np.cos(y),np.sin(y);cx,sx=np.cos(x),np.sin(x);cz,sz=np.cos(z),np.sin(z)
    r=np.array([[cy,0,sy],[0,1,0],[-sy,0,cy]])@np.array([[1,0,0],[0,cx,-sx],[0,sx,cx]])@np.array([[cz,-sz,0],[sz,cz,0],[0,0,1]])
    pivot=np.asarray(p['pivot']);center=pivot-r@pivot+np.asarray(p['translation'])
    target=dict(fx=k['fx']*p['focalScale'],fy=k['fy']*p['focalScale'],cx=k['cx']+p['shift'][0],cy=k['cy']+p['shift'][1])
    return r,center,target

def lift_intrinsics(k,gw,gh,w,h):
    sx,sy=w/gw,h/gh
    return dict(fx=k['fx']*sx,fy=k['fy']*sy,cx=(k['cx']+.5)*sx-.5,cy=(k['cy']+.5)*sy-.5)

def native_projection(rgb,mask,risk,depth,edges,k,pose):
    """Two passes: min depth and deterministic lowest source index on exact ties."""
    h,w=rgb.shape[:2];gh,gw=depth.shape;n=h*w
    require(1<=n<=MAX_AUDIT_PIXELS,'AUDIT_NATIVE_SIZE_HOLD')
    r,c,target=pose_math(pose,k);src=lift_intrinsics(k,gw,gh,w,h);dst=lift_intrinsics(target,gw,gh,w,h)
    def blocks():
        for start in range(0,n,BLOCK):
            si=np.arange(start,min(start+BLOCK,n),dtype=np.uint32)
            x=si%w;y=si//w
            gx=np.minimum(gw-1,((x.astype(np.uint64)*2+1)*gw//(2*w)).astype(np.intp))
            gy=np.minimum(gh-1,((y.astype(np.uint64)*2+1)*gh//(2*h)).astype(np.intp))
            z=depth[gy,gx]
            xyz=np.stack(((x-src['cx'])*z/src['fx'],(y-src['cy'])*z/src['fy'],z),axis=1)
            view=(xyz-c)@r
            keep=view[:,2]>1e-4;si=si[keep];view=view[keep]
            px=dst['fx']*view[:,0]/view[:,2]+dst['cx'];py=dst['fy']*view[:,1]/view[:,2]+dst['cy']
            keep=np.isfinite(px)&np.isfinite(py)&(px>=-.5)&(px<w-.5)&(py>=-.5)&(py<h-.5)
            di=(np.floor(py[keep]+.5).astype(np.intp)*w+np.floor(px[keep]+.5).astype(np.intp))
            yield si[keep],di,view[keep,2]
    near=np.full(n,np.inf,np.float64);count=np.zeros(n,np.uint32)
    for si,di,z in blocks():
        np.minimum.at(near,di,z);np.add.at(count,di,1)
    owner=np.full(n,EMPTY,np.uint32)
    for si,di,z in blocks():
        keep=z==near[di];np.minimum.at(owner,di[keep],si[keep])
    valid=owner!=EMPTY;idx=owner[valid].astype(np.intp)
    candidate=np.zeros((n,3),'<u2');candidate[valid]=rgb.reshape(-1,3)[idx]
    foreground=np.zeros(n,np.uint8);foreground[valid]=mask[idx]
    uncertain=np.zeros(n,np.uint8);uncertain[valid]=risk[idx]
    unknown=(~valid).astype(np.uint8)*255
    geometric=~valid | (count>1)
    gx=((idx%w*2+1)*gw//(2*w)).astype(np.intp);gy=((idx//w*2+1)*gh//(2*h)).astype(np.intp)
    geometric[valid]|=edges[gy,gx]
    unverified=np.full(n,255,np.uint8)
    geom=geometric.astype(np.uint8)*255
    require(np.array_equal(candidate[valid],rgb.reshape(-1,3)[idx]) and np.array_equal(foreground[valid],mask[idx])
        and np.array_equal(uncertain[valid],risk[idx]) and np.unique(idx).size==idx.size,'AUDIT_EXACT_SAMPLE_PROOF_HOLD')
    counts=dict(total=n,selected=int(valid.sum()),holes=int((~valid).sum()),collisionTargets=int((count>1).sum()),
        projectedInputSamples=int(count.sum(dtype=np.uint64)),lostInputSamples=int(n-valid.sum()),
        geometricRisk=int(geometric.sum()),unverified=n,sourceForeground=int(np.count_nonzero(mask)),
        retainedForeground=int(np.count_nonzero(foreground)),lostForeground=int(np.count_nonzero(mask)-np.count_nonzero(foreground)),
        sourceUncertainty=int(np.count_nonzero(risk)),retainedUncertainty=int(np.count_nonzero(uncertain)),
        protectedGeometricRisk=int(np.count_nonzero(foreground&geom)))
    return {'owner.u32le':owner.astype('<u4',copy=False),'rgb16le':candidate,'foreground.bin':foreground,
        'uncertain.bin':uncertain,'unknown.bin':unknown,'georisk.bin':geom,'unverified.bin':unverified},counts,src,dst

def audit(master,scene_raw,context,manifest,transport,mask,risk,mask_receipt,pose_receipt):
    rgb,m,u,depth,edges,k,pr=validate_bundle(master,scene_raw,context,manifest,transport,mask,risk,mask_receipt,pose_receipt)
    pose=pr.get('requestedPose');r,c,target=pose_math(pose,k);given=pr.get('cameraPose') or {};ki=pr.get('intrinsics') or {}
    require(np.asarray(given.get('rotation')).shape==(3,3) and np.asarray(given.get('center')).shape==(3,)
        and np.allclose(r,given['rotation'],atol=1e-10,rtol=1e-10) and np.allclose(c,given['center'],atol=1e-10,rtol=1e-10)
        and all(type(ki.get(x)) in (int,float) and np.isclose(ki[x],target[x],atol=1e-10,rtol=1e-10) for x in target),
        'AUDIT_POSE_MATH_HOLD')
    outputs,counts,src,dst=native_projection(rgb,m,u,depth,edges,k,pose)
    receipt=dict(schema='mg4k-native-pose-correspondence-v1',status='REVIEW_ONLY_UNVERIFIED',handoffEligible=False,
        metricScaleVerified=False,opticsVerified=False,jobId=pr['jobId'],revision=pr['revision'],jobSourceSha=pr['jobSourceSha'],
        masterSha=sha(master),sceneSha=sha(scene_raw),masterMaskReceiptSha=sha(mask_receipt),spatialReceiptSha=sha(pose_receipt),
        sourceProtectionSha=sha(mask),sourceUncertaintySha=sha(risk),width=rgb.shape[1],height=rgb.shape[0],
        sceneGrid=[depth.shape[1],depth.shape[0]],requestedPose=pose,sourceIntrinsics=src,targetIntrinsics=dst,
        pixelCounts=counts,bufferSha={key:sha(v.tobytes()) for key,v in outputs.items()},
        ownerEmptyValue=int(EMPTY),sourceSampleExact=True,
        limitation='Closest-depth integer native sample audit, not Gaussian RGB compositing or approved master. Coarse inferred depth lifted by nearest cell, no metric calibration, no hidden geometry, no inpaint. Holes encoded separately and every pixel unverified.')
    return outputs,receipt

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('master','scene','context','manifest','transport','mask','uncertainty','mask-receipt','pose-receipt','output-prefix'):
        p.add_argument('--'+name,required=True)
    a=p.parse_args()
    outputs,receipt=audit(read_bytes(a.master),read_bytes(a.scene),load_json(read_bytes(a.context)),
        load_json(read_bytes(a.manifest)),load_json(read_bytes(a.transport)),read_bytes(a.mask),
        read_bytes(a.uncertainty),read_bytes(a.mask_receipt),read_bytes(a.pose_receipt))
    for key,value in outputs.items():
        with open(a.output_prefix+'.'+key,'xb') as f:f.write(value.tobytes())
    with open(a.output_prefix+'.receipt.json','x') as f:json.dump(receipt,f,indent=2,allow_nan=False)
    print(json.dumps(receipt['pixelCounts']))
if __name__=='__main__':main()
