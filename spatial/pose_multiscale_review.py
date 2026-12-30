"""Conservative source-grid comparison of two offline pose-loss diagnostics.

This never selects a winner, changes a mask, or verifies a surface. A clean
sample in both grids is still unverified. Legacy receipts have externally
recorded grid dimensions and no attested intrinsics; explicitly opt in only
for retrospective diagnostics. No downstream approval or handoff consumes it.
"""
from __future__ import annotations
import hashlib
import json
import re
import numpy as np

FATES=('BEHIND_NEAR_PLANE','OUTSIDE_FRAME','COLLISION_LOST_NEARER','COLLISION_LOST_TIE',
       'RETAINED_EDGE_AND_COLLISION','RETAINED_EDGE_ONLY','RETAINED_COLLISION_ONLY','RETAINED_NO_LOCAL_RISK')
MAX_PIXELS=8_000_000

def sha(x):return hashlib.sha256(x).hexdigest()
def require(ok,reason):
    if not ok:raise ValueError(reason)
def is_sha(x):return isinstance(x,str) and re.fullmatch('[a-f0-9]{64}',x) is not None

def compare(receipts, fates, protection, uncertainty, master, *, legacy_grids=None):
    """Return full native-grid byte masks and a review-only comparison receipt.

    Receipts are local evidence, not signed attestations. The exact master and
    both source masks must match both receipts; every per-class count is
    independently rechecked. Legacy mode cannot prove camera calibration.
    """
    require(len(receipts)==len(fates)==2 and (legacy_grids is None or isinstance(legacy_grids,(list,tuple)) and len(legacy_grids)==2),'MULTISCALE_PAIR_HOLD')
    qs=[json.loads(r) for r in receipts]
    require(all(isinstance(q,dict) for q in qs),'MULTISCALE_RECEIPT_HOLD')
    a,b=qs;w,h=a.get('width'),a.get('height')
    require(type(w) is int and type(h) is int and w>0 and h>0 and w*h<=MAX_PIXELS,'MULTISCALE_DIMENSION_HOLD')
    n=w*h;ms=sha(master);msha=sha(protection);usha=sha(uncertainty)
    require(len(protection)==len(uncertainty)==n,'MULTISCALE_MASK_SIZE_HOLD')
    m=np.frombuffer(protection,np.uint8);u=np.frombuffer(uncertainty,np.uint8)
    require(all(np.all((v==0)|(v==255)) for v in (m,u)),'MULTISCALE_MASK_BINARY_HOLD')
    select={'all':np.ones(n,bool),'protected':m==255,'uncertain':u==255}
    grids=[];poses=[];ks=[];arr=[]
    for i,(q,raw) in enumerate(zip(qs,fates)):
        require(q.get('schema')=='mg4k-native-pose-loss-v1' and q.get('status')=='REVIEW_ONLY_UNVERIFIED'
            and all(q.get(k) is False for k in ('handoffEligible','metricScaleVerified','opticsVerified'))
            and all(q.get(k)==a.get(k) for k in ('jobId','revision','width','height'))
            and isinstance(q.get('jobId'),str) and type(q.get('revision')) is int and q['revision']>=1
            and q.get('unverifiedPixels')==n and q.get('masterSha')==ms
            and q.get('sourceProtectionSha')==msha and q.get('sourceUncertaintySha')==usha
            and all(is_sha(q.get(k)) for k in ('sceneSha','spatialReceiptSha','fateSha')),
            'MULTISCALE_LINEAGE_HOLD')
        require(q.get('fateEncoding')==dict(zip(map(str,range(len(FATES))),FATES)) and len(raw)==n and sha(raw)==q['fateSha'],'MULTISCALE_FATE_HOLD')
        f=np.frombuffer(raw,np.uint8);require(np.all(f<8),'MULTISCALE_FATE_HOLD');arr.append(f)
        for name,s in select.items():
            c=q.get('counts',{}).get(name,{})
            require(c.get('total')==int(s.sum()) and all(c.get(key)==int(v) for key,v in zip(FATES,np.bincount(f[s],minlength=8))), 'MULTISCALE_COUNT_HOLD')
        g=q.get('gridSize') if legacy_grids is None else legacy_grids[i]
        require(isinstance(g,(list,tuple)) and len(g)==2 and all(type(v) is int and 2<=v<=512 for v in g),'MULTISCALE_GRID_HOLD');grids.append(list(g))
        p=q.get('requestedPose');require(isinstance(p,dict),'MULTISCALE_POSE_HOLD')
        vals=[]
        for key,d in [('yaw',1),('pitch',1),('roll',1),('focalScale',1),('pivot',3),('translation',3),('shift',2)]:
            x=p.get(key);x=[x] if d==1 else x
            require(isinstance(x,list) and len(x)==d and all(type(v) in (float,int) and np.isfinite(v) for v in x),'MULTISCALE_POSE_HOLD')
            vals.extend([x[0]*w/g[0],x[1]*h/g[1]] if key=='shift' else x)
        poses.append(vals)
        if legacy_grids is None:
            vals=[]
            for field in ('nativeSourceIntrinsics','nativeTargetIntrinsics'):
                k=q.get(field);require(isinstance(k,dict) and all(type(k.get(x)) in (int,float) and np.isfinite(k[x]) for x in ('fx','fy','cx','cy')),'MULTISCALE_INTRINSICS_HOLD')
                require(k['fx']>0 and k['fy']>0,'MULTISCALE_INTRINSICS_HOLD');vals.extend(k[x] for x in ('fx','fy','cx','cy'))
            ks.append(vals)
    require(a['sceneSha']!=b['sceneSha'] and grids[0]!=grids[1] and np.allclose(poses[0],poses[1],rtol=0,atol=1e-8),'MULTISCALE_POSE_OR_GRID_MISMATCH_HOLD')
    if legacy_grids is None:require(np.allclose(ks[0],ks[1],rtol=0,atol=1e-8),'MULTISCALE_INTRINSICS_MISMATCH_HOLD')
    x,y=arr;rx=x!=7;ry=y!=7;lx=x<4;ly=y<4
    flags={'riskEither':rx|ry,'riskBoth':rx&ry,'riskDisagreement':rx^ry,'fateDisagreement':x!=y,'lostEither':lx|ly,'lostBoth':lx&ly,'combinedSourceUncertainty':rx|ry|(u==255)}
    buffers={k:(v.astype(np.uint8)*255).tobytes() for k,v in flags.items()}
    counts={name:{**{k:int(np.count_nonzero(v&s)) for k,v in flags.items()},'cleanBothUnverified':int(np.count_nonzero(~(rx|ry)&s)),'total':int(s.sum())} for name,s in select.items()}
    return buffers,dict(schema='mg4k-native-multiscale-review-v1',status='REVIEW_ONLY_UNVERIFIED',handoffEligible=False,metricScaleVerified=False,opticsVerified=False,
        geometryVerified=False,unverifiedPixels=n,masterSha=ms,jobId=a['jobId'],revision=a['revision'],width=w,height=h,sourceProtectionSha=msha,sourceUncertaintySha=usha,
        gridSizes=grids,gridEvidence='OPERATOR_RECORDED_LEGACY' if legacy_grids is not None else 'LOCAL_DIAGNOSTIC_RECEIPTS',
        intrinsicsEvidence='UNAVAILABLE_LEGACY' if legacy_grids is not None else 'NATIVE_INTRINSICS_MATCHED_NOT_CALIBRATED',
        inputReceiptSha=list(map(sha,receipts)),sceneSha=[q['sceneSha'] for q in qs],bufferSha={k:sha(v) for k,v in buffers.items()},counts=counts)
