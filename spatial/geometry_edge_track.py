"""Independent native gradient witness audit for a review-only TECH candidate.

No regenerated image, no new pose or guide fit, no automatic approval. A frozen
projected guide only bounds the search corridor; actual signed image gradients
supply each measured point. All failures and old detector evidence are retained.
"""
from __future__ import annotations
import argparse
import json
import math
import sys
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from spatial.manual_geometry_review import require,canonical_sha,validate_ledger,matched_summary,repeat_reference_edges,fit_two_anchors
from spatial.tiled_pose_audit import native_mmap,technical_lineage,file_sha,gamma_reference
from editorial_geometry_guides import _project,_angles,_same_edge,_canvas

# Same 4 preview-pixel corridor as the existing detector, with stricter coverage.
CORRIDOR_PREVIEW_PX=4.
MIN_SUPPORT=.60
MIN_QUARTER_SUPPORT=.40
MAX_POINT_ERROR=1.6
MIN_CONTRAST=2.
MIN_SPAN=.80

def _profiles(rgb,valid,q,white,sigma):
    h,w=rgb.shape[:2];d=q[1]-q[0];L=float(np.linalg.norm(d))
    if L<40:return None
    u=d/L;n=np.array([u[1],-u[0]])
    radius=CORRIDOR_PREVIEW_PX/min(1.,1800/max(w,h))
    # Search all rows normal to the frozen line; never assign an edge point from q.
    along=np.linspace(0,L,min(192,max(40,int(L/2))))
    cross=np.arange(-radius-2.,radius+2.01,.5)
    xy=q[0]+along[:,None,None]*u+cross[None,:,None]*n
    lo=np.maximum(np.floor(xy.min((0,1))-8).astype(int),0)
    hi=np.minimum(np.ceil(xy.max((0,1))+9).astype(int),[w,h])
    if np.any(hi-lo<3):return None
    x,y=lo;xx,yy=hi
    pixels=rgb[y:yy,x:xx]
    display=np.clip(pixels.astype(np.float32)/65535./white*.96,0,1)**(1/2.2)*255
    gray=cv2.cvtColor(display,cv2.COLOR_RGB2GRAY)
    gray=cv2.GaussianBlur(gray,(0,0),sigma)
    loc=(xy-lo).astype(np.float32)
    sampled=cv2.remap(gray,loc[:,:,0],loc[:,:,1],cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
    m=np.ones((yy-y,xx-x),np.uint8) if valid is None else (valid[y:yy,x:xx]==255).astype(np.uint8)
    # Strictly valid gradient neighbourhood; erosion includes blur support.
    pad=int(math.ceil(3*sigma))+2
    m=cv2.erode(m,np.ones((2*pad+1,2*pad+1),np.uint8),borderType=cv2.BORDER_CONSTANT,borderValue=0)
    ok=cv2.remap(m.astype(np.float32),loc[:,:,0],loc[:,:,1],cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)>.999
    deriv=sampled[:,2:]-sampled[:,:-2] # one native pixel separation
    valid_deriv=ok[:,2:]&ok[:,1:-1]&ok[:,:-2]
    offs=cross[1:-1];valid_deriv &= np.abs(offs)[None,:]<=radius
    return along,offs,deriv,valid_deriv,u,n,radius

def _fit_profile(along,offs,deriv,valid,polarity,radius):
    # Candidate peaks are measured pixels, independent of expected slope. Keep
    # local maxima above contrast floor; not an optimization towards vertical.
    g=polarity*deriv
    good=valid & (g>=MIN_CONTRAST)
    good[:,1:-1] &= (g[:,1:-1]>=g[:,:-2]) & (g[:,1:-1]>=g[:,2:])
    good[:,0]=good[:,-1]=False
    # Strongest 3 non-neighbour peaks per profile.
    row,idx=np.where(good)
    all_points=[]
    for i in np.unique(row):
        js=idx[row==i];js=sorted(js,key=lambda j:(-g[i,j],j))[:3]
        all_points.extend((int(i),float(offs[j]),float(g[i,j])) for j in js)
    if len(all_points)<len(along)*MIN_SUPPORT:return None,'LOW_PIXEL_CONTRAST_OR_SUPPORT'
    a=np.asarray(all_points);ri=a[:,0].astype(int);t=along[ri];v=a[:,1];strength=a[:,2]
    L=along[-1]
    # Deterministic minority hypotheses over measured distant sample rows.
    ii=np.flatnonzero((ri % max(1,len(along)//24))==0)
    if len(ii)<2:return None,'INSUFFICIENT_HYPOTHESES'
    candidates=[]
    for i in ii:
        for j in ii:
            if t[j]-t[i]<.45*L:continue
            slope=(v[j]-v[i])/(t[j]-t[i]);inter=v[i]-slope*t[i]
            if max(abs(inter),abs(inter+slope*L))>radius:continue
            error=np.abs(v-(inter+slope*t));keep=error<=MAX_POINT_ERROR
            count=len(np.unique(ri[keep]))
            if count>=MIN_SUPPORT*len(along):candidates.append((count,inter,slope))
    if not candidates:return None,'NO_CONSISTENT_MEASURED_TRACK'
    candidates.sort(key=lambda c:(-c[0],abs(c[1]),c[1],c[2]))
    models=[]
    for _,inter,slope in candidates:
        if any(max(abs(inter-i),abs(inter+slope*L-i-s*L))<2.5 for i,s,*_ in models):continue
        for _ in range(3):
            error=np.abs(v-(inter+slope*t));sel=[]
            for rowid in np.unique(ri[error<=MAX_POINT_ERROR]):
                ids=np.flatnonzero((ri==rowid)&(error<=MAX_POINT_ERROR))
                sel.append(min(ids,key=lambda i:(error[i],-strength[i],i)))
            if len(sel)<MIN_SUPPORT*len(along):break
            ids=np.array(sel);X=np.stack([np.ones(len(ids)),t[ids]],axis=1)
            inter,slope=np.linalg.lstsq(X,v[ids],rcond=None)[0]
        if len(sel)<MIN_SUPPORT*len(along):continue
        error=np.abs(v[ids]-(inter+slope*t[ids]))
        # Contiguous coverage throughout, no extrapolated full segment.
        coverage=len(ids)/len(along);span=(t[ids].max()-t[ids].min())/L
        quarters=[sum((t[ids]>=lo*L)&(t[ids]<(lo+.25)*L+(1e-8 if lo==.75 else 0)))/max(1,sum((along>=lo*L)&(along<(lo+.25)*L+(1e-8 if lo==.75 else 0)))) for lo in (0.,.25,.5,.75)]
        if min(quarters)<MIN_QUARTER_SUPPORT or span<MIN_SPAN or error.max()>MAX_POINT_ERROR or max(abs(inter),abs(inter+slope*L))>radius:continue
        models.append((float(inter),float(slope),coverage,span,float(np.median(strength[ids])),float(np.sqrt(np.mean(error**2))),[float(x) for x in quarters],ids))
        if len(models)>16:return None,'TOO_MANY_MEASURED_TRACKS_HOLD'
    if not models:return None,'INSUFFICIENT_DISTRIBUTED_PIXEL_SUPPORT'
    models.sort(key=lambda m:(-m[2],-m[4],m[5]))
    # Keep every distinct plausible measured model. Ambiguity is decided
    # jointly across scales rather than resolved by proximity to expected q.
    choices=[]
    for inter,slope,cov,span,contrast,rmse,quarters,ids in models:
        choices.append(dict(intercept=inter,slope=slope,coverage=cov,span=span,medianContrast=contrast,
          rmseNativePx=rmse,quarterSupport=quarters,measuredAlong=t[ids].tolist(),
          measuredOffset=v[ids].tolist(),measuredStrength=strength[ids].tolist()))
    return choices,None

def _unique_scale(models,L):
    if not models:return None
    a=models[0]
    if any(b['coverage']>=a['coverage']-.07 and b['medianContrast']>=a['medianContrast']*.8 and
         max(abs(a['intercept']-b['intercept']),abs(a['intercept']+a['slope']*L-b['intercept']-b['slope']*L))>=3.
         for b in models[1:]):return None
    return [a]

def measure_track(rgb,valid,q,white,policy='joint'):
    q=np.asarray(q,float)
    if q.shape!=(2,2) or not np.isfinite(q).all():return dict(redetected=False,reason='GUIDE_COORDINATE_HOLD')
    d=q[1]-q[0];L=float(np.linalg.norm(d))
    h,w=rgb.shape[:2]
    require(policy in ('joint','strict') and math.isfinite(white) and 1/65535<=white<=1,'EDGE_TRACK_POLICY_OR_WHITE_HOLD')
    if L<40 or d[1]<=0:return dict(redetected=False,reason='GUIDE_LENGTH_OR_DIRECTION_HOLD')
    reports={};stable=[]
    for polarity in (1,-1):
        estimates=[]
        for sigma in (.8,1.6):
            p=_profiles(rgb,valid,q,white,sigma)
            if p is None:estimates.append((None,'PROFILE_HOLD'));continue
            along,offs,deriv,ok,u,n,radius=p
            estimates.append(_fit_profile(along,offs,deriv,ok,polarity,radius))
        reports[str(polarity)]=[r if r is not None else {'reason':e} for r,e in estimates]
        fine,coarse=[v[0] for v in estimates]
        if policy=='strict':fine,coarse=_unique_scale(fine,L),_unique_scale(coarse,L)
        if fine is None or coarse is None:continue
        for a in fine:
            for b in coarse:
                if max(abs(a['intercept']-b['intercept']),abs(a['intercept']+a['slope']*L-b['intercept']-b['slope']*L))>2.5:continue
                if abs(math.degrees(math.atan(a['slope']))-math.degrees(math.atan(b['slope'])))>.45:continue
                stable.append((min(a['coverage'],b['coverage']),min(a['medianContrast'],b['medianContrast']),polarity,a))
    if not stable:return dict(redetected=False,reason='MULTISCALE_NATIVE_GRADIENT_HOLD',profiles=reports)
    stable.sort(key=lambda m:(-m[0],-m[1],m[3]['rmseNativePx']))
    cov,contrast,polarity,a=stable[0]
    # Jointly supported competing tracks remain ambiguous. Never select by q,
    # target angle, or by which result would pass downstream acceptance.
    if any(c>=cov-.07 and k>=contrast*.8 and max(abs(a['intercept']-b['intercept']),abs(a['intercept']+a['slope']*L-b['intercept']-b['slope']*L))>=3.
          for c,k,_,b in stable[1:]):
        return dict(redetected=False,reason='AMBIGUOUS_MULTISCALE_GRADIENT_TRACK',profiles=reports)
    u=d/L;n=np.array([u[1],-u[0]])
    t=np.array([min(a['measuredAlong']),max(a['measuredAlong'])])
    line=q[0]+t[:,None]*u+(a['intercept']+a['slope']*t)[:,None]*n
    return dict(redetected=True,residual_deg=float(_angles(line[None])[0]),xyxy_norm=(line/[w,h]).ravel().tolist(),
         polarity=polarity,coverage=cov,profiles=reports,method='NATIVE_SIGNED_GRADIENT_'+policy.upper()+'_TWO_SCALE')

def audit(tiff,original,qa_file,reference,ledger_file,candidate_dir,out,policy='joint'):
    base=Path(candidate_dir);r=json.loads((base/'receipt.json').read_text())
    require(r.get('schema')=='mg4k-manual-geometry-diagnostic-v1' and r.get('status')=='REVIEW_ONLY_UNVERIFIED'
      and r.get('handoffEligible') is False and r.get('geometryAccepted') is False,'EDGE_TRACK_PARENT_HOLD')
    rgb=native_mmap(tiff);master_sha=file_sha(tiff);tech=technical_lineage(tiff,rgb,master_sha,original,qa_file)
    require(r.get('technicalLineage')==tech and r.get('parentMasterSha')==master_sha,'EDGE_TRACK_SOURCE_HOLD')
    q=json.loads(Path(qa_file).read_text());white=q['raw_display_white'];focal=q['source_metadata']['focal_35mm']
    ref=Path(reference);data=json.loads(Path(ledger_file).read_text())
    with Image.open(ref) as im: pixels=np.asarray(im);size=im.size
    require(r.get('referenceSha')==file_sha(ref) and np.array_equal(pixels,np.asarray(gamma_reference(rgb,max(size),white))),'EDGE_TRACK_REFERENCE_HOLD')
    h,w=rgb.shape[:2];reg=validate_ledger(data,tech,master_sha,file_sha(ref),size,(w,h),focal)
    require(r.get('ledgerSha')==canonical_sha(data) and r.get('registrySha')==reg['registry_sha256'],'EDGE_TRACK_LEDGER_HOLD')
    cand=base/'geometry-review-only.tif';mask=base/'valid.bin'
    require(r.get('diagnosticSha')==file_sha(cand) and r.get('validMaskSha')==file_sha(mask)
      and r.get('sourceDetectionSha')==file_sha(base/'source-detection.json')
      and r.get('outputDetectionSha')==file_sha(base/'output-detection.json'),'EDGE_TRACK_CANDIDATE_BYTES_HOLD')
    output=native_mmap(cand);require(output.shape==rgb.shape and mask.stat().st_size==w*h,'EDGE_TRACK_DIMENSIONS_HOLD')
    valid=np.memmap(mask,np.uint8,'r',shape=(h,w));require(np.all((valid==0)|(valid==255)),'EDGE_TRACK_MASK_HOLD')
    H=np.asarray(r['canvasH'],float);model=np.asarray(r['modelH'],float)
    require(H.shape==model.shape==(3,3) and np.isfinite(H).all() and np.isfinite(model).all(),'EDGE_TRACK_TRANSFORM_HOLD')
    # Re-derive the parent transform from the frozen source-reference anchors
    # only; this checks stale or substituted transforms without using holdouts.
    reference_measurement=repeat_reference_edges(pixels,reg)
    derived,_,_=fit_two_anchors(reg,focal,reference_measurement)
    canvas=_canvas(derived,w,h)
    require(canvas is not None and np.allclose(model,derived,rtol=0,atol=1e-7)
        and np.allclose(H,canvas[0],rtol=0,atol=1e-7),'EDGE_TRACK_TRANSFORM_LINEAGE_HOLD')
    # Reuse frozen geometry; never refit it based on holdout outcomes.
    before={};after={};seen_source=[];seen_output=[]
    for g in sorted(reg['guides'],key=lambda x:(x['role']!='ANCHOR',x['role']=='EXCLUDED_AMBIGUOUS',x['id'])):
        if g['role']=='EXCLUDED_AMBIGUOUS':continue
        p=np.asarray(g['xyxy_norm']).reshape(2,2)*[w,h];dest=_project(p[None],H)[0]
        a=measure_track(rgb,None,p,white,policy);b=measure_track(output,valid,dest,white,policy)
        for record,seen in ((a,seen_source),(b,seen_output)):
            if record['redetected']:
                line=np.asarray(record['xyxy_norm']).reshape(2,2)*[w,h]
                if any(_same_edge(line,z,w,h) for z in seen):
                    record.update(redetected=False,reason='DUPLICATE_MEASURED_PHYSICAL_EDGE_HOLD')
                else:seen.append(line)
        if a['redetected'] and b['redetected'] and a['polarity']!=b['polarity']:
            b.update(redetected=False,reason='SOURCE_OUTPUT_POLARITY_MISMATCH_HOLD')
        before[g['id']]=a;after[g['id']]=b
    measured=matched_summary(reg,before,after)
    require(file_sha(tiff)==master_sha and file_sha(cand)==r['diagnosticSha'] and file_sha(mask)==r['validMaskSha']
      and technical_lineage(tiff,rgb,master_sha,original,qa_file)==tech,'EDGE_TRACK_CHANGED_HOLD')
    receipt=dict(schema='mg4k-native-geometry-edge-track-v1',status='REVIEW_ONLY_UNVERIFIED',handoffEligible=False,geometryAccepted=False,
      policy=policy,previousReceiptSha=file_sha(base/'receipt.json'),originalDetectorGate=r['measurement']['sparseLineGate'],originalMatchedHoldouts=r['measurement']['matchedHoldoutCount'],
      sourceSha=master_sha,outputSha=r['diagnosticSha'],validMaskSha=r['validMaskSha'],ledgerSha=r['ledgerSha'],
      measurement=measured,sourceMeasurements=before,outputMeasurements=after,
      limitation='Independent signed native gradients constrained by frozen guide corridor; physical identity, optics, horizon, human QA unverified; does not replace existing QA or approve geometry.')
    with Path(out).open('x') as f:json.dump(receipt,f,indent=2,allow_nan=False)
    return receipt
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('tiff','original','qa','reference','ledger','candidate','out'):p.add_argument('--'+n,required=True)
    p.add_argument('--policy',choices=('joint','strict'),default='joint')
    a=p.parse_args();r=audit(a.tiff,a.original,a.qa,a.reference,a.ledger,a.candidate,a.out,a.policy)
    print(json.dumps(r['measurement']))
if __name__=='__main__':main()
