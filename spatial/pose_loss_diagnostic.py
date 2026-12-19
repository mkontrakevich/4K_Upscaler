"""Explain native ownership losses without modifying the Gaussian or master.

Every source sample receives one mutually exclusive fate. Edge flags remain
conservative even at identity; a retained clean sample is not verified geometry.
No inference, fill, permission change, or handoff. Exact receipt inputs are
validated using the existing native audit before classifying its output.
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.native_pose_audit import (audit, validate_bundle, pose_math,
    lift_intrinsics, EMPTY, BLOCK, MAX_AUDIT_PIXELS, require, sha, load_json)
from spatial.source_raster import read_bytes

FATES=('BEHIND_NEAR_PLANE','OUTSIDE_FRAME','COLLISION_LOST_NEARER',
       'COLLISION_LOST_TIE','RETAINED_EDGE_AND_COLLISION',
       'RETAINED_EDGE_ONLY','RETAINED_COLLISION_ONLY','RETAINED_NO_LOCAL_RISK')

def explain(depth, edges, k, pose, owner, georisk, mask, risk, w, h):
    """Classify source raster indices; independently verify owner and risk.
    
    Nearer means inferred camera depth, NOT physically proven occlusion.
    Equal-depth integer bin collisions use the existing lowest-index tie rule.
    """
    n=w*h;gh,gw=depth.shape
    require(1<=n<=MAX_AUDIT_PIXELS and depth.shape==edges.shape
        and np.isfinite(depth).all() and (depth>0).all() and edges.dtype==np.bool_
        and owner.dtype==np.uint32 and owner.shape==georisk.shape==mask.shape==risk.shape==(n,),
        'LOSS_DIMENSION_HOLD')
    require(all(v.dtype==np.uint8 and np.all((v==0)|(v==255)) for v in (georisk,mask,risk)),
        'LOSS_BINARY_HOLD')
    r,c,target=pose_math(pose,k);src=lift_intrinsics(k,gw,gh,w,h)
    dst=lift_intrinsics(target,gw,gh,w,h)
    def project(si):
        x=si%w;y=si//w
        gx=((2*x.astype(np.uint64)+1)*gw//(2*w)).astype(np.intp)
        gy=((2*y.astype(np.uint64)+1)*gh//(2*h)).astype(np.intp)
        z=depth[gy,gx]
        xyz=np.stack(((x-src['cx'])*z/src['fx'],(y-src['cy'])*z/src['fy'],z),axis=1)
        view=(xyz-c)@r
        with np.errstate(divide='ignore',invalid='ignore'):
            px=dst['fx']*view[:,0]/view[:,2]+dst['cx']
            py=dst['fy']*view[:,1]/view[:,2]+dst['cy']
        front=view[:,2]>1e-4
        inside=front&np.isfinite(px)&np.isfinite(py)&(px>=-.5)&(px<w-.5)&(py>=-.5)&(py<h-.5)
        di=np.full(len(si),-1,np.int64)
        di[inside]=np.floor(py[inside]+.5).astype(np.int64)*w+np.floor(px[inside]+.5).astype(np.int64)
        return view[:,2],front,inside,di,edges[gy,gx]
    def blocks():
        for start in range(0,n,BLOCK):
            si=np.arange(start,min(start+BLOCK,n),dtype=np.int64)
            yield si,project(si)
    count=np.zeros(n,np.uint32);winner_z=np.full(n,np.inf)
    winner=np.full(n,EMPTY,np.uint32)
    for si,(z,front,inside,di,edge) in blocks():
        d=di[inside];np.add.at(count,d,1);np.minimum.at(winner_z,d,z[inside])
    for si,(z,front,inside,di,edge) in blocks():
        ix=np.flatnonzero(inside);ix=ix[z[ix]==winner_z[di[ix]]]
        np.minimum.at(winner,di[ix],si[ix].astype(np.uint32))
    require(np.array_equal(winner,owner),'LOSS_OWNER_MISMATCH_HOLD')
    fate=np.full(n,255,np.uint8)
    expected_risk=owner==EMPTY
    edges_source=np.zeros(n,bool)
    for si,(z,front,inside,di,edge) in blocks():
        edges_source[si]=edge
        fate[si[~front]]=0;fate[si[front&~inside]]=1
        ix=np.flatnonzero(inside);dest=di[ix];kept=owner[dest]==si[ix]
        lose=ix[~kept];ld=di[lose]
        require(np.all(z[lose]>=winner_z[ld]),'LOSS_DEPTH_ORDER_HOLD')
        fate[si[lose]]=np.where(z[lose]==winner_z[ld],3,2)
        keep=ix[kept];kd=di[keep];coll=count[kd]>1
        expected_risk[kd]=edge[keep]|coll
        fate[si[keep]]=np.where(edge[keep],np.where(coll,4,5),np.where(coll,6,7))
    require(np.all(fate<len(FATES)) and np.array_equal(expected_risk,georisk==255),
            'LOSS_RISK_MISMATCH_HOLD')
    def summarize(selection):
        values=np.bincount(fate[selection],minlength=len(FATES))
        return {**dict(zip(FATES,map(int,values))), 'total':int(selection.sum()),
                'sourceDepthEdge':int(np.count_nonzero(selection&edges_source))}
    stats={key:summarize(selection) for key,selection in
           [('all',np.ones(n,bool)),('protected',mask==255),('uncertain',risk==255)]}
    return fate,stats

def diagnose(master,scene,context,manifest,transport,mask,risk,mask_receipt,pose_receipt):
    args=(master,scene,context,manifest,transport,mask,risk,mask_receipt,pose_receipt)
    outputs,receipt=audit(*args)
    rgb,m,u,depth,edges,k,pr=validate_bundle(*args)
    h,w=rgb.shape[:2]
    fate,stats=explain(depth,edges,k,pr['requestedPose'],outputs['owner.u32le'],
                       outputs['georisk.bin'],m,u,w,h)
    q=receipt['pixelCounts'];p=stats['protected'];a=stats['all']
    require(sum(p[f] for f in FATES[:4])==q['lostForeground']
        and sum(p[f] for f in FATES[4:7])==q['protectedGeometricRisk']
        and sum(a[f] for f in FATES[:4])==q['lostInputSamples'],
        'LOSS_ACCOUNTING_HOLD')
    return fate,dict(schema='mg4k-native-pose-loss-v1',status='REVIEW_ONLY_UNVERIFIED',
        handoffEligible=False,metricScaleVerified=False,opticsVerified=False,
        jobId=pr['jobId'],revision=pr['revision'],masterSha=receipt['masterSha'],
        sceneSha=receipt['sceneSha'],sourceProtectionSha=receipt['sourceProtectionSha'],
        sourceUncertaintySha=receipt['sourceUncertaintySha'],
        spatialReceiptSha=receipt['spatialReceiptSha'],nativeBufferSha=receipt['bufferSha'],
        requestedPose=pr['requestedPose'],width=w,height=h,gridSize=[depth.shape[1],depth.shape[0]],
        nativeSourceIntrinsics=lift_intrinsics(k,depth.shape[1],depth.shape[0],w,h),
        nativeTargetIntrinsics=lift_intrinsics(pose_math(pr['requestedPose'],k)[2],depth.shape[1],depth.shape[0],w,h),
        fateSha=sha(fate.tobytes()),
        fateEncoding=dict(enumerate(FATES)),counts=stats,unverifiedPixels=w*h,
        limitation='Integer sample ownership with coarse inferred depth. Collision is not proof of physical occlusion. No-local-risk is not verified. All geometry remains unverified.')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('master','scene','context','manifest','transport','mask','uncertainty','mask-receipt','pose-receipt','output-prefix'):
        p.add_argument('--'+name,required=True)
    a=p.parse_args()
    fate,receipt=diagnose(read_bytes(a.master),read_bytes(a.scene),load_json(read_bytes(a.context)),
        load_json(read_bytes(a.manifest)),load_json(read_bytes(a.transport)),read_bytes(a.mask),
        read_bytes(a.uncertainty),read_bytes(a.mask_receipt),read_bytes(a.pose_receipt))
    with open(a.output_prefix+'.fate.bin','xb') as f:f.write(fate.tobytes())
    with open(a.output_prefix+'.receipt.json','x') as f:json.dump(receipt,f,indent=2,allow_nan=False)
    print(json.dumps(receipt['counts']))
if __name__=='__main__':main()
