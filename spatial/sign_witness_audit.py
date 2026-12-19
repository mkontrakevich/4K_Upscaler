"""Sparse source-bound SIGN LOCK witness audit and explicit pixel edits.

Witnesses are visual samples, NOT complete semantic ground truth. Never infer
glyphs or wire/background labels beyond explicitly marked native coordinates.
No source image changes, no automatic approval, no network.
"""
from __future__ import annotations
import hashlib
import json
import re
import numpy as np

POSITIVE=frozenset(('letter','wave','star'))
NEGATIVE=frozenset(('wire','background'))
KINDS=POSITIVE|NEGATIVE
LIMIT=4096
EMPTY=np.uint32(0xffffffff)

def sha(b):return hashlib.sha256(b).hexdigest()
def canonical_sha(obj):return sha(json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False).encode())
def require(ok,reason):
    if not ok:raise ValueError(reason)
def is_sha(x):return isinstance(x,str) and re.fullmatch(r'[0-9a-f]{64}',x) is not None

def validate_points(rgb,points,allow_holdout=True):
    require(rgb.dtype==np.uint16 and rgb.ndim==3 and rgb.shape[2]==3,'WITNESS_RGB16_HOLD')
    h,w=rgb.shape[:2]
    require(isinstance(points,list) and 1<=len(points)<=LIMIT,'WITNESS_POINT_LIMIT')
    ids=set();coords=set()
    for p in points:
        require(isinstance(p,dict) and p.get('kind') in KINDS and p.get('split') in ('EDIT','HOLDOUT')
            and (allow_holdout or p['split']=='EDIT') and isinstance(p.get('id'),str)
            and 1<=len(p['id'])<=80 and p['id'] not in ids,'WITNESS_LABEL_HOLD')
        x,y=p.get('x'),p.get('y')
        require(type(x) is int and type(y) is int and 0<=x<w and 0<=y<h and (x,y) not in coords,'WITNESS_COORDINATE_HOLD')
        require(isinstance(p.get('rgb16'),list) and len(p['rgb16'])==3 and all(type(v) is int and 0<=v<=65535 for v in p['rgb16'])
            and p['rgb16']==rgb[y,x].tolist(),'WITNESS_SOURCE_PIXEL_HOLD')
        ids.add(p['id']);coords.add((x,y))
    return points

def validate_ledger(rgb,ledger,master_sha,job,rev):
    h,w=rgb.shape[:2]
    require(isinstance(ledger,dict) and ledger.get('schema')=='mg4k-sign-witness-v1'
      and ledger.get('status')=='REVIEW_ONLY_UNVERIFIED' and ledger.get('scope')=='SPARSE_MANUAL_VISUAL_WITNESSES'
      and is_sha(master_sha) and ledger.get('masterSha')==master_sha and ledger.get('jobId')==job
      and type(rev) is int and rev>=1 and type(ledger.get('revision')) is int and ledger['revision']==rev
      and ledger.get('size')==[w,h],'WITNESS_LINEAGE_HOLD')
    return validate_points(rgb,ledger.get('points'))

def validate_masks(rgb,mask,risk):
    require(mask.dtype==risk.dtype==np.uint8 and mask.shape==risk.shape==rgb.shape[:2]
        and np.all((mask==0)|(mask==255)) and np.all((risk==0)|(risk==255))
        and not np.any(mask&risk),'WITNESS_MASK_BINARY_OR_OVERLAP_HOLD')

def apply_explicit_edits(rgb,mask,risk,patch):
    """Only explicit EDIT pixels may change; HOLDOUT points never enter this path."""
    validate_masks(rgb,mask,risk)
    require(isinstance(patch,dict) and patch.get('schema')=='mg4k-sign-pixel-edits-v1'
        and patch.get('baseMaskSha')==sha(mask.tobytes()) and patch.get('baseUncertaintySha')==sha(risk.tobytes()),
        'WITNESS_EDIT_BASE_HOLD')
    rows=validate_points(rgb,patch.get('points'),allow_holdout=False)
    m=mask.copy();u=risk.copy()
    added=removed=risk_cleared=0
    for p in rows:
        x,y=p['x'],p['y'];value=255 if p['kind'] in POSITIVE else 0
        added+=int(value==255 and m[y,x]==0);removed+=int(value==0 and m[y,x]==255)
        risk_cleared+=int(u[y,x]!=0);m[y,x]=value;u[y,x]=0
    return m,u,dict(schema='mg4k-sign-pixel-edit-proof-v1',status='REVIEW_ONLY_UNVERIFIED',
        patchSha=canonical_sha(patch),baseMaskSha=patch['baseMaskSha'],baseUncertaintySha=patch['baseUncertaintySha'],
        points=len(rows),addedForeground=added,removedForeground=removed,clearedUncertainty=risk_cleared,
        scope='EXPLICIT_NATIVE_PIXELS_ONLY',handoffEligible=False)

def valid_edit_proof(proof,mask_sha,risk_sha):
    if not isinstance(proof,dict):return False
    counts=[proof.get(k) for k in ('points','addedForeground','removedForeground','clearedUncertainty')]
    if not all(type(v) is int and v>=0 for v in counts):return False
    n,a,r,u=counts
    return (proof.get('schema')=='mg4k-sign-pixel-edit-proof-v1'
        and proof.get('status')=='REVIEW_ONLY_UNVERIFIED' and proof.get('handoffEligible') is False
        and proof.get('scope')=='EXPLICIT_NATIVE_PIXELS_ONLY'
        and all(is_sha(proof.get(k)) for k in ('patchSha','baseMaskSha','baseUncertaintySha'))
        and 1<=n<=LIMIT and a+r<=n and u<=n
        and (proof['baseMaskSha']!=mask_sha)==(a+r>0)
        and (proof['baseUncertaintySha']!=risk_sha)==(u>0))

def audit_witnesses(rgb,mask,risk,ledger,master_sha,job,rev,outputs=None,native_receipt=None):
    rows=validate_ledger(rgb,ledger,master_sha,job,rev)
    validate_masks(rgb,mask,risk)
    h,w=mask.shape;n=w*h
    require((outputs is None)==(native_receipt is None),'WITNESS_POSE_PAIR_HOLD')
    destination={};foreground=None;georisk=None
    if outputs is not None:
        q=native_receipt
        require(q.get('schema')=='mg4k-native-pose-correspondence-v1' and q.get('status')=='REVIEW_ONLY_UNVERIFIED'
            and q.get('handoffEligible') is False and q.get('masterSha')==master_sha and q.get('jobId')==job
            and q.get('revision')==rev and [q.get('width'),q.get('height')]==[w,h]
            and q.get('sourceProtectionSha')==sha(mask.tobytes()) and q.get('sourceUncertaintySha')==sha(risk.tobytes())
            and q.get('sourceSampleExact') is True and q.get('ownerEmptyValue')==int(EMPTY),'WITNESS_POSE_LINEAGE_HOLD')
        # Cross-check ALL buffers (not only the witness samples), and verify
        # exact correspondence/uniqueness before interpreting witness fate.
        keys={'owner.u32le':('<u4',(n,)),'rgb16le':('<u2',(n,3)),'foreground.bin':('u1',(n,)),
              'uncertain.bin':('u1',(n,)),'unknown.bin':('u1',(n,)),'georisk.bin':('u1',(n,)),'unverified.bin':('u1',(n,))}
        require(set(outputs)==set(keys) and set(q.get('bufferSha',{}))==set(keys),'WITNESS_POSE_BUFFERS_HOLD')
        for k,(dtype,shape) in keys.items():
            a=outputs[k]
            require(a.dtype==np.dtype(dtype) and a.shape==shape and sha(a.tobytes())==q['bufferSha'][k],'WITNESS_POSE_HASH_HOLD')
        owner=outputs['owner.u32le'];foreground=outputs['foreground.bin'];georisk=outputs['georisk.bin']
        valid=owner!=EMPTY;idx=owner[valid].astype(np.intp)
        require(np.all(idx<n) and len(np.unique(idx))==len(idx)
            and np.array_equal(outputs['rgb16le'][valid],rgb.reshape(-1,3)[idx])
            and np.array_equal(foreground[valid],mask.ravel()[idx])
            and np.array_equal(outputs['uncertain.bin'][valid],risk.ravel()[idx])
            and np.all(outputs['unknown.bin']==(~valid).astype(np.uint8)*255)
            and np.all(outputs['unverified.bin']==255)
            and np.all(georisk[~valid]==255) and np.all(foreground[~valid]==0)
            and np.all((georisk==0)|(georisk==255)),'WITNESS_POSE_OWNER_HOLD')
        want={p['y']*w+p['x'] for p in rows}
        for dest in np.flatnonzero(np.isin(owner,list(want))):destination[int(owner[dest])]=int(dest)
    results=[];summaries={}
    for p in rows:
        x,y=p['x'],p['y'];positive=p['kind'] in POSITIVE
        isfg=bool(mask[y,x]);uncertain=bool(risk[y,x]);ok=isfg==positive and not uncertain
        dest=destination.get(y*w+x);pose_seen=None if outputs is None else dest is not None
        pose_risk=None if dest is None else bool(georisk[dest])
        poselabel=None if dest is None else bool(foreground[dest])
        poseok=None if outputs is None else (pose_seen and not pose_risk and poselabel==positive if positive else
            (not pose_seen or (not poselabel and not pose_risk)))
        result=dict(id=p['id'],kind=p['kind'],split=p['split'],sourceCorrect=ok,sourceForeground=isfg,
            sourceUncertain=uncertain,poseSeen=pose_seen,poseRisk=pose_risk,poseCorrect=poseok,
            destination=None if dest is None else [dest%w,dest//w])
        results.append(result)
        key=p['split']+':'+p['kind']
        s=summaries.setdefault(key,dict(total=0,sourceCorrect=0,poseCorrect=0,poseLost=0,poseRisk=0))
        s['total']+=1;s['sourceCorrect']+=int(ok);s['poseCorrect']+=int(poseok is True)
        s['poseLost']+=int(pose_seen is False);s['poseRisk']+=int(pose_risk is True)
    source_ok=all(r['sourceCorrect'] for r in results)
    pose_ok=None if outputs is None else all(r['poseCorrect'] for r in results)
    return dict(schema='mg4k-sign-witness-audit-v1',status='REVIEW_ONLY_UNVERIFIED',handoffEligible=False,
        semanticCompletenessVerified=False,masterSha=master_sha,jobId=job,revision=rev,ledgerSha=canonical_sha(ledger),
        maskSha=sha(mask.tobytes()),uncertaintySha=sha(risk.tobytes()),
        nativeReceiptSha=None if native_receipt is None else canonical_sha(native_receipt),
        sourceWitnessGate='OBSERVED_PASS' if source_ok else 'HOLD',
        poseWitnessGate='NOT_RUN' if pose_ok is None else 'OBSERVED_PASS' if pose_ok else 'HOLD',
        summaries=summaries,results=results,
        limitation='Sparse visually labelled points, split before mask inspection; OBSERVED_PASS is not full glyph/face/geometry coverage or approval.')

def main():
    """Evaluate explicit local witnesses against a mask and optional native audit."""
    import argparse
    from pathlib import Path
    from spatial.source_raster import read_bytes,native_tiff
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('master','context','ledger','mask','uncertainty','output'):
        p.add_argument('--'+name,required=True)
    p.add_argument('--native-prefix',help='Prefix of existing native_pose_audit artifacts')
    a=p.parse_args()
    raw=read_bytes(a.master);rgb=native_tiff(raw);h,w=rgb.shape[:2];n=w*h
    require(n<=8_000_000,'WITNESS_NATIVE_SIZE_HOLD')
    ctx=json.loads(read_bytes(a.context));q=ctx.get('technical_qa') or {};ms=sha(raw)
    require(ctx.get('technical_master_ready') is True and q.get('technical_status')=='TECHNICAL_QA_PASS'
        and q.get('master_sha256')==ms and q.get('master_bytes')==len(raw) and q.get('master_bit_depth')==16
        and [q.get('width'),q.get('height')]==[w,h] and q.get('job_id')==ctx.get('job_id')
        and is_sha(ctx.get('source_sha256')) and q.get('source_sha256')==ctx.get('source_sha256')
        and q.get('HDR_applied') is False and q.get('generative_processing') is False,'WITNESS_CONTEXT_HOLD')
    m=np.frombuffer(read_bytes(a.mask),np.uint8);u=np.frombuffer(read_bytes(a.uncertainty),np.uint8)
    require(m.size==u.size==n,'WITNESS_MASK_SIZE_HOLD')
    outputs=receipt=None
    if a.native_prefix:
        receipt=json.loads(read_bytes(a.native_prefix+'.receipt.json'))
        formats={'owner.u32le':('<u4',(n,)),'rgb16le':('<u2',(n,3)),'foreground.bin':('u1',(n,)),
            'uncertain.bin':('u1',(n,)),'unknown.bin':('u1',(n,)),'georisk.bin':('u1',(n,)),'unverified.bin':('u1',(n,))}
        outputs={}
        for key,(dtype,shape) in formats.items():
            f=Path(a.native_prefix+'.'+key)
            require(f.stat().st_size==int(np.prod(shape))*np.dtype(dtype).itemsize,'WITNESS_POSE_BUFFER_SIZE_HOLD')
            outputs[key]=np.fromfile(f,dtype=dtype).reshape(shape)
    result=audit_witnesses(rgb,m.reshape(h,w),u.reshape(h,w),json.loads(read_bytes(a.ledger)),ms,
        ctx.get('job_id'),ctx.get('revision_num'),outputs,receipt)
    with open(a.output,'x') as f:json.dump(result,f,indent=2,allow_nan=False)
    print(json.dumps({k:result[k] for k in ('sourceWitnessGate','poseWitnessGate','summaries')}))

if __name__=='__main__':
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    main()
