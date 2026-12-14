from pathlib import Path
import math
import sys
import cv2
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from editorial_camera_rotation import fit,model,project,angles,preview
w,h=1500,1000
f=math.hypot(w,h)*24/math.hypot(36,24)
K=np.array([[f,0,(w-1)/2],[0,f,(h-1)/2],[0,0,1.]])
g=np.array([.055,1.,-.08]);g/=np.linalg.norm(g)
known,_=model(g,K)
assert np.allclose((np.linalg.inv(K)@known@K)@g,[0,1,0],atol=1e-10)
vertical=np.array([[[x,200.],[x,750.]] for x in np.linspace(180,1320,12)])
tilted=project(vertical,np.linalg.inv(known))
for p in tilted:
    if p[1,1]<p[0,1]:p[:]=p[::-1]
H,e=fit(tilted,w,h,24.)
assert H is not None and e["consensus_tracks"]==12,e
assert np.max(angles(project(tilted,H)))<1e-7,e
assert e["status"]=="DIAGNOSTIC_ONLY"
assert fit(tilted[:4],w,h,24.)[0] is None
assert fit(tilted,w,h,None)[0] is None
image=np.zeros((600,900,3),np.uint16)
candidate,e=preview(image,24.)
assert candidate is None
print("CAMERA_ROTATION_MATH_AND_INSUFFICIENT_EVIDENCE_PASS")
