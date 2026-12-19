"""Offline diagnostic technical camera rotation from two explicit structural guides.

This is conventional single-image technical geometry, NOT Gaussian reconstruction,
novel-view synthesis, metric calibration, or an approved TECH master. The existing
automatic geometry, human approval, billing and handoff gates are untouched.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import shutil
import sys
from pathlib import Path
import cv2
import numpy as np
import tifffile
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
from spatial.tiled_pose_audit import native_mmap,technical_lineage,file_sha,gamma_reference
from editorial_geometry_guides import (_camera_matrix,_normals,_rotation,_project,_angles,_canvas,
    _same_edge,measure_output,MAX_MEDIAN,MAX_P90,MAX_RESIDUAL)

def require(ok,reason):
    if not ok:raise ValueError(reason)
def canonical_sha(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def validate_ledger(ledger,tech,master_sha,reference_sha,size,native_size,focal):
    w,h=size;nw,nh=native_size
    require(isinstance(ledger,dict) and ledger.get('schema')=='mg4k-manual-geometry-review-v1'
      and ledger.get('status')=='REVIEW_ONLY_UNVERIFIED' and ledger.get('sourceSha')==tech['sourceSha']
      and ledger.get('masterSha')==master_sha and ledger.get('qaSha')==tech['qaSha']
      and ledger.get('jobId')==tech['jobId'] and ledger.get('referenceSha')==reference_sha
      and ledger.get('referenceSize')==[w,h] and ledger.get('nativeSize')==[nw,nh]
      and ledger.get('coordinateSpace')=='REFERENCE_PIXEL_CENTER' and ledger.get('focal35mm')==focal
      and type(focal) in (int,float) and math.isfinite(focal) and 10<=focal<=100,'MANUAL_GEOMETRY_LINEAGE_HOLD')
    rows=ledger.get('guides')
    require(isinstance(rows,list) and 5<=len(rows)<=48,'MANUAL_GEOMETRY_GUIDE_LIMIT')
    ids=set();physical=set();active=[];guides=[]
    for row in rows:
        require(isinstance(row,dict) and isinstance(row.get('id'),str) and 1<=len(row['id'])<=80
          and row['id'] not in ids and isinstance(row.get('physicalElement'),str) and 1<=len(row['physicalElement'])<=120
          and row.get('role') in ('ANCHOR','HOLDOUT','EXCLUDED_AMBIGUOUS'),'MANUAL_GEOMETRY_GUIDE_LABEL_HOLD')
        ids.add(row['id']);p=np.asarray(row.get('endpoints'),dtype=float)
        require(p.shape==(2,2) and np.isfinite(p).all() and np.all(p>=0) and np.all(p<=[w-1,h-1])
          and p[1,1]-p[0,1]>=.035*h and abs(p[1,0]-p[0,0])<=.35*(p[1,1]-p[0,1]),
          'MANUAL_GEOMETRY_GUIDE_COORD_HOLD')
        # Reference pixel centers map to native centers, not pixel boundaries.
        native=(p+.5)*[nw/w,nh/h]-.5
        if row['role']!='EXCLUDED_AMBIGUOUS':
            require(row['physicalElement'] not in physical and not any(_same_edge(native,v,nw,nh) for v in active),
              'MANUAL_GEOMETRY_DUPLICATE_PHYSICAL_GUIDE_HOLD')
            active.append(native);physical.add(row['physicalElement'])
        guides.append(dict(id=row['id'],physicalElement=row['physicalElement'],role=row['role'],
            xyxy_norm=(native/[nw,nh]).ravel().tolist(),band=min(4,int(5*native[:,0].mean()/nw)),
            classification='MANUAL_STRUCTURAL_CANDIDATE_UNVERIFIED',semantic_verified=False,
            before_deg=float(_angles(native[None])[0])))
    anchors=[g for g in guides if g['role']=='ANCHOR'];holdouts=[g for g in guides if g['role']=='HOLDOUT']
    require(len(anchors)==2 and len(holdouts)>=3 and len(set(g['band'] for g in holdouts))>=2
      and abs(np.mean(np.asarray(anchors[0]['xyxy_norm'])[::2])-np.mean(np.asarray(anchors[1]['xyxy_norm'])[::2]))>=.35,
      'MANUAL_GEOMETRY_DISTRIBUTION_HOLD')
    return dict(guides=guides,registry_sha256=canonical_sha(guides),native_dimensions=[nw,nh],
        policy='MANUAL_DIAGNOSTIC_ONLY')

def repeat_reference_edges(pixels,registry):
    """Repeat the frozen source-reference detector; never use ledger lines as measurements."""
    h,w=pixels.shape[:2];nw,nh=registry['native_dimensions']
    gray=cv2.cvtColor(pixels,cv2.COLOR_RGB2GRAY)
    found=[]
    for proxy in (gray,cv2.createCLAHE(clipLimit=2.5,tileGridSize=(8,8)).apply(gray)):
        raw=cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(proxy)[0]
        if raw is None:continue
        for p in raw.reshape(-1,2,2).astype(float):
            if p[1,1]<p[0,1]:p=p[::-1]
            if p[1,1]-p[0,1]>=.035*h:found.append(p)
    used=[];result={}
    for g in registry['guides']:
        q=(np.asarray(g['xyxy_norm']).reshape(2,2)*[nw,nh]+.5)*[w/nw,h/nh]-.5
        choices=[(float(np.max(np.linalg.norm(p-q,axis=1))),p) for p in found
            if not any(_same_edge(p,v,w,h) for v in used)]
        r=dict(id=g['id'],redetected=False)
        if choices:
            error,p=min(choices,key=lambda z:z[0])
            if error<=1.5:
                used.append(p);native=(p+.5)*[nw/w,nh/h]-.5
                r.update(redetected=True,residual_deg=float(_angles(native[None])[0]),
                    xyxy_norm=(native/[nw,nh]).ravel().tolist(),maxEndpointErrorReferencePx=error)
        result[g['id']]=r
    return result

def fit_two_anchors(registry,focal,measured):
    w,h=registry['native_dimensions'];anchors=[g for g in registry['guides'] if g['role']=='ANCHOR']
    require(all(measured.get(g['id'],{}).get('redetected') is True for g in anchors),'MANUAL_GEOMETRY_ANCHOR_REDETECTION_HOLD')
    points=np.array([measured[g['id']]['xyxy_norm'] for g in anchors]).reshape(2,2,2)*[w,h]
    k=_camera_matrix(w,h,focal);normals=_normals(points,k)
    gravity=np.cross(normals[0],normals[1]);mag=np.linalg.norm(gravity)
    require(mag>1e-8,'MANUAL_GEOMETRY_DEGENERATE_ANCHORS_HOLD')
    fit=_rotation(gravity/mag,k)
    require(fit is not None,'MANUAL_GEOMETRY_ROTATION_LIMIT_HOLD')
    H,angles=fit
    require(np.max(_angles(_project(points,H)))<1e-5,'MANUAL_GEOMETRY_ANCHOR_MODEL_HOLD')
    return H,angles,k

def summary(values):
    if not values:return None
    v=np.asarray(values,float)
    return dict(n=len(v),medianDeg=float(np.median(v)),p90Deg=float(np.quantile(v,.9)),maxDeg=float(np.max(v)))

def matched_summary(registry,before,after):
    rows=[]
    for g in registry['guides']:
        a=before.get(g['id'],{});b=after.get(g['id'],{})
        rows.append(dict(id=g['id'],role=g['role'],physicalElement=g['physicalElement'],
            beforeDeg=a.get('residual_deg') if a.get('redetected') else None,
            afterDeg=b.get('residual_deg') if b.get('redetected') else None,
            sourceDetected=bool(a.get('redetected')),outputDetected=bool(b.get('redetected')),
            sourceXY=a.get('xyxy_norm'),outputXY=b.get('xyxy_norm')))
    hold=[r for r in rows if r['role']=='HOLDOUT'];both=[r for r in hold if r['sourceDetected'] and r['outputDetected']]
    pre=summary([r['beforeDeg'] for r in both]);post=summary([r['afterDeg'] for r in both])
    anchor=[r for r in rows if r['role']=='ANCHOR']
    pass_observed=(len(both)==len(hold) and post is not None and pre is not None
        and post['medianDeg']<=MAX_MEDIAN and post['p90Deg']<=MAX_P90 and post['maxDeg']<=MAX_RESIDUAL
        and post['medianDeg']<=pre['medianDeg']*.7 and post['p90Deg']<=pre['p90Deg']+.15
        and all(r['sourceDetected'] and r['outputDetected'] and r['afterDeg']<=MAX_MEDIAN for r in anchor))
    return dict(rows=rows,holdoutCount=len(hold),matchedHoldoutCount=len(both),matchedBefore=pre,matchedAfter=post,
        sparseLineGate='OBSERVED_PASS' if pass_observed else 'HOLD')

def render_candidate(rgb,H):
    h,w=rgb.shape[:2];c=_canvas(H,w,h)
    require(c is not None,'MANUAL_GEOMETRY_CANVAS_HOLD')
    M,corners,drift,scale=c
    # Bilinear footprint: separate strict validity mask. Border support is
    # never silently promoted to content or filled by AI.
    support=cv2.warpPerspective(np.ones((h,w),np.float32),M,(w,h),flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,borderValue=0)
    valid=(support>=1.-1e-7).astype(np.uint8)
    blank=1-float(valid.mean())
    require(blank<=.45,'MANUAL_GEOMETRY_BACKGROUND_HOLD')
    output=cv2.warpPerspective(rgb,M,(w,h),flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,borderValue=(0,0,0))
    output[valid==0]=0
    return output,valid,M,dict(blankFraction=blank,canvasFitScale=scale,cornerDriftFraction=drift,
        projectedCorners=corners.tolist(),sourceExtentPreserved=True,sourceCropFraction=0.,
        interpolation='LINEAR_ONE_PASS',background='ZERO_UNVERIFIED_NO_FILL')

def audit(tiff,original,qa_file,reference,ledger_file,out):
    rgb=native_mmap(tiff);master_sha=file_sha(tiff)
    tech=technical_lineage(tiff,rgb,master_sha,original,qa_file)
    q=json.loads(Path(qa_file).read_text());white=q.get('raw_display_white');focal=(q.get('source_metadata') or {}).get('focal_35mm')
    require(type(white) in (int,float) and math.isfinite(white) and white>0,'MANUAL_GEOMETRY_DISPLAY_WHITE_HOLD')
    require(tech['geometry']=='IDENTITY_NO_CORRECTION' and q.get('geometry_visual_review')=='PENDING',
        'MANUAL_GEOMETRY_PARENT_NOT_IDENTITY_HOLD')
    ref=Path(reference);require(0<ref.stat().st_size<=32_000_000,'MANUAL_GEOMETRY_PREVIEW_BYTES_HOLD')
    with Image.open(ref) as im:
        require(im.format=='PNG' and im.mode=='RGB' and max(im.size)<=2048 and getattr(im,'n_frames',1)==1 and im.getexif().get(274,1)==1,
            'MANUAL_GEOMETRY_REFERENCE_HOLD')
        pixels=np.array(im);size=im.size
    require(np.array_equal(pixels,np.asarray(gamma_reference(rgb,max(size),white))),'MANUAL_GEOMETRY_REFERENCE_PIXEL_HOLD')
    ref_sha=file_sha(ref);ledger=Path(ledger_file);require(0<ledger.stat().st_size<=524288,'MANUAL_GEOMETRY_LEDGER_SIZE_HOLD')
    data=json.loads(ledger.read_text());h,w=rgb.shape[:2];registry=validate_ledger(data,tech,master_sha,ref_sha,size,(w,h),focal)
    out=Path(out);require(out.parent.is_dir() and shutil.disk_usage(out.parent).free>w*h*10+128*1024*1024,'MANUAL_GEOMETRY_DISK_HOLD')
    out.mkdir(exist_ok=False)
    anchors=[g['id'] for g in registry['guides'] if g['role']=='ANCHOR']
    excluded=[g['id'] for g in registry['guides'] if g['role']=='EXCLUDED_AMBIGUOUS']
    source=measure_output(rgb,np.ones((h,w),np.uint8),registry,np.eye(3),white=white*65535.,
        excluded_ids=excluded,primary_ids=anchors)
    native_before={r['id']:r for r in source['measurements']}
    before=repeat_reference_edges(pixels,registry)
    (out/'source-detection.json').write_text(json.dumps({'reference':before,'native':native_before},indent=2,allow_nan=False))
    H,angles,K=fit_two_anchors(registry,focal,before)
    candidate,valid,M,canvas=render_candidate(rgb,H)
    output=measure_output(candidate,valid,registry,M,white=white*65535.,excluded_ids=excluded,primary_ids=anchors)
    (out/'output-detection.json').write_text(json.dumps(output,indent=2,allow_nan=False))
    measured=matched_summary(registry,before,{r['id']:r for r in output['measurements']})
    tif=out/'geometry-review-only.tif';tifffile.imwrite(tif,candidate,photometric='rgb',bigtiff=True)
    mask=out/'valid.bin';mask.write_bytes((valid*255).tobytes())
    display=gamma_reference(candidate,max(size),white);display.save(out/'geometry-review.png')
    require(file_sha(tiff)==master_sha and file_sha(reference)==ref_sha and technical_lineage(tiff,rgb,master_sha,original,qa_file)==tech,
        'MANUAL_GEOMETRY_SOURCE_CHANGED_HOLD')
    receipt=dict(schema='mg4k-manual-geometry-diagnostic-v1',status='REVIEW_ONLY_UNVERIFIED',handoffEligible=False,
        approval='PENDING',opticsVerified=False,metricScaleVerified=False,geometryAccepted=False,
        method='TWO_ANCHORS_CAMERA_ROTATION_TECHNICAL_ONLY',notGaussianNovelView=True,technicalLineage=tech,
        parentMasterSha=master_sha,referenceSha=ref_sha,ledgerSha=canonical_sha(data),registrySha=registry['registry_sha256'],
        nativeSize=[w,h],focal35mm=focal,intrinsics=K.tolist(),pitchRollDeg=angles,modelH=H.tolist(),canvasH=M.tolist(),
        canvas=canvas,diagnosticSha=file_sha(tif),validMaskSha=file_sha(mask),measurement=measured,
        sourceDetector='REPEAT_VERIFIED_REFERENCE_LSD_ENDPOINT_MATCH',nativeSourceDetector=source['method'],
        nativeSourceMissing=source['missing_ids'],outputDetector=output['method'],
        sourceDetectionSha=file_sha(out/'source-detection.json'),outputDetectionSha=file_sha(out/'output-detection.json'),existingAutomaticGate='NOT_EVALUATED_NO_BYPASS',
        limitation='Approximate EXIF intrinsics, unverified optics, two anchors only, source reference detector repeated independently; native detector may miss edges (reported), output pixel redetection by spatial match not semantic proof. No independent horizon approval or Gaussian pose. Review-only TIFF is not approved or handoff eligible.')
    (out/'receipt.json').write_text(json.dumps(receipt,indent=2,allow_nan=False))
    return receipt

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('tiff','original','qa','reference','ledger','out'):p.add_argument('--'+name,required=True)
    a=p.parse_args();q=audit(a.tiff,a.original,a.qa,a.reference,a.ledger,a.out)
    print(json.dumps({k:q[k] for k in ('pitchRollDeg','canvas','measurement','status')}))
if __name__=='__main__':main()
