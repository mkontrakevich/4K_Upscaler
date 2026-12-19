"""Synthetic native-gradient witness contract; never uses private photo data."""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.geometry_edge_track import measure_track,_profiles,_fit_profile
w,h=800,600
Y,X=np.mgrid[:h,:w]
def step(x):
    return np.repeat(np.uint16(np.where(X>=x,40000,12000))[...,None],3,axis=2)
q=np.array([[300.,100.],[300.,500.]])
a=measure_track(step(301.),None,q,1.)
assert a['redetected'] and a['polarity']==1 and a['residual_deg']<.1,a.get('reason')
# Pixel-defined inclined edge must not be reported as the vertical query.
b=measure_track(step(297.+.014*(Y-100)),None,q,1.)
assert b['redetected'] and .55<b['residual_deg']<1.1,b.get('reason')
# Plain raster and excluded support cannot magically yield an edge.
assert not measure_track(np.full((h,w,3),20000,np.uint16),None,q,1.)['redetected']
valid=np.full((h,w),255,np.uint8);valid[190:420,:]=0
assert not measure_track(step(301.),valid,q,1.)['redetected']
# Spatially distant edges must not be associated with the frozen corridor.
assert not measure_track(step(320.),None,q,1.)['redetected']
# Same-polarity competing strong parallel tracks; no proximity/angle tie-break.
double=np.repeat(np.uint16(np.where(X<297,5000,np.where(X<303,21000,48000)))[...,None],3,axis=2)
c=measure_track(double,None,q,1.)
assert not c['redetected'],c.get('reason')
# Detect polarity reversal rather than converting either edge into foreground.
d=measure_track(65535-step(301.),None,q,1.)
assert d['redetected'] and d['polarity']==-1
print('native geometry gradient: independent measured angle, signed polarity, ambiguity, invalid support, no invented edge PASS')
