"""Synthetic source-bound technical geometry diagnostic contract; no photo fixtures."""
import copy
import sys
from pathlib import Path
import cv2
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.manual_geometry_review import (validate_ledger,fit_two_anchors,repeat_reference_edges,
    matched_summary,render_candidate,_camera_matrix,_rotation,_angles,_project)

def rejects(fn,error):
    try:fn()
    except ValueError as e:assert error in str(e),e
    else:raise AssertionError(error)

w,h=800,600
k=_camera_matrix(w,h,35.)
g=np.array([.02,1.,.04]);H,_=_rotation(g/np.linalg.norm(g),k)
ideal=np.array([[[x,150],[x,430]] for x in (100,650,220,340,490)],float)
p=_project(ideal,np.linalg.inv(H))
tech=dict(sourceSha='raw',qaSha='qa',jobId='job')
ledger=dict(schema='mg4k-manual-geometry-review-v1',status='REVIEW_ONLY_UNVERIFIED',
    sourceSha='raw',masterSha='master',qaSha='qa',jobId='job',referenceSha='ref',
    referenceSize=[w,h],nativeSize=[w,h],coordinateSpace='REFERENCE_PIXEL_CENTER',focal35mm=35.,
    guides=[dict(id=str(i),physicalElement=str(i),role='ANCHOR' if i<2 else 'HOLDOUT',
                 endpoints=v.tolist()) for i,v in enumerate(p)])
def validate(l):return validate_ledger(l,tech,'master','ref',(w,h),(w,h),35.)
r=validate(ledger)
for key in ('sourceSha','masterSha','qaSha','referenceSha','jobId','coordinateSpace'):
    bad=copy.deepcopy(ledger);bad[key]='wrong';rejects(lambda:validate(bad),'LINEAGE_HOLD')
bad=copy.deepcopy(ledger);bad['guides'][3]['physicalElement']='2'
rejects(lambda:validate(bad),'DUPLICATE_PHYSICAL_GUIDE_HOLD')
bad=copy.deepcopy(ledger);bad['guides'][3]['endpoints']=bad['guides'][2]['endpoints']
rejects(lambda:validate(bad),'DUPLICATE_PHYSICAL_GUIDE_HOLD')
meas={str(i):dict(redetected=True,xyxy_norm=(v/[w,h]).ravel().tolist(),residual_deg=float(_angles(v[None])[0])) for i,v in enumerate(p)}
F,_,_=fit_two_anchors(r,35.,meas)
assert np.max(_angles(_project(p,F)))<1e-5
bad=copy.deepcopy(meas);bad['0']['redetected']=False
rejects(lambda:fit_two_anchors(r,35.,bad),'ANCHOR_REDETECTION_HOLD')
bad=copy.deepcopy(meas);bad['2']['xyxy_norm']=[0,0,1,1]
G,_,_=fit_two_anchors(r,35.,bad);assert np.array_equal(F,G)
after={i:dict(v,residual_deg=0.) for i,v in meas.items()}
assert matched_summary(r,meas,after)['sparseLineGate']=='OBSERVED_PASS'
after['4']['residual_deg']=2.
assert matched_summary(r,meas,after)['sparseLineGate']=='HOLD'
after['4']['redetected']=False
assert matched_summary(r,meas,after)['matchedHoldoutCount']==2
assert matched_summary(r,meas,after)['sparseLineGate']=='HOLD'
rgb=np.full((h,w,3),[800,1600,3200],np.uint16);original=rgb.copy()
out,valid,M,canvas=render_candidate(rgb,F)
assert out.shape==rgb.shape and out.dtype==np.uint16 and np.array_equal(rgb,original)
assert 0<canvas['blankFraction']<.45 and np.all(out[valid==0]==0) and np.all(out[valid==1]==original[valid==1])
assert canvas['sourceCropFraction']==0.
blank=np.zeros((h,w,3),np.uint8)
assert not any(v['redetected'] for v in repeat_reference_edges(blank,r).values())
print('manual geometry review: lineage, unique guides, 2-anchor fit, holdout fail-closed, 16-bit validity, no fake detection PASS')
