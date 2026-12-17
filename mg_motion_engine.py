"""MG MOTION ENGINE: experimental local expression basis, not an anatomical rig.
Requires explicitly authored, registered per-vertex displacements and protection.
No expression inference, mouth interior, teeth, new geometry or texture synthesis.
"""
from dataclasses import replace
import numpy as np
from mg_view_engine import surface_digest, render

MAX_DELTA=.05 # face-width units, engineering bound only
MAX_CONTROLS=16

def local_control(surface, *, center_xy, radius_px, displacement, protected):
    """Compact-support smooth displacement; source pixel coordinates."""
    p=np.asarray(surface.source_xy,dtype=float)
    c=np.asarray(center_xy,dtype=float)
    d=np.asarray(displacement,dtype=float)
    mask=np.asarray(protected)
    if (p.shape!=(len(surface.vertices),2) or not np.isfinite(p).all()
        or c.shape!=(2,) or d.shape!=(3,) or not np.isfinite(c).all()
        or not np.isfinite(d).all() or np.linalg.norm(d)>MAX_DELTA
        or not np.isfinite(radius_px) or radius_px<=0
        or mask.dtype!=np.bool_ or mask.shape!=(len(p),)):
        raise ValueError("invalid registered local control")
    r=np.linalg.norm(p-c,axis=1)/radius_px
    weight=np.maximum(0,1-r*r)**2
    weight[mask]=0
    return weight[:,None]*d

def deform(surface, controls, coefficients, *, protected, expected_digest):
    """Create independent posed mesh; never update the source master.
    Preserve topology, all source attributes, protected vertex locations.
    Reject local foldover and excessive relative edge stretch/compression.
    These numerical gates do not establish anatomical realism.
    """
    if surface_digest(surface)!=expected_digest:
        raise ValueError("source master changed")
    v=np.asarray(surface.vertices,dtype=float)
    f=np.asarray(surface.triangles)
    p=np.asarray(protected)
    if (v.ndim!=2 or v.shape[1]!=3 or not np.isfinite(v).all()
        or f.ndim!=2 or f.shape[1]!=3 or not len(f) or f.dtype.kind not in "iu"
        or np.any(f<0) or np.any(f>=len(v)) or p.shape!=(len(v),)
        or p.dtype!=np.bool_ or not p.any()):
        raise ValueError("invalid protected source mesh")
    if set(controls)!=set(coefficients) or not 1<=len(controls)<=MAX_CONTROLS:
        raise ValueError("explicit coefficient per named control required")
    total=np.zeros_like(v)
    for name in sorted(controls):
        d=np.asarray(controls[name],dtype=float)
        c=float(coefficients[name])
        if (d.shape!=v.shape or not np.isfinite(d).all() or not np.isfinite(c)
            or not 0<=c<=1 or np.any(d[p]!=0)
            or np.any(np.linalg.norm(d,axis=1)>MAX_DELTA+1e-12)):
            raise ValueError("invalid or unprotected expression control")
        total+=c*d
    if np.any(np.linalg.norm(total,axis=1)>MAX_DELTA+1e-12):
        raise ValueError("combined expression displacement exceeds bound")
    q=v+total
    src=v[f]; dst=q[f]
    c0=np.cross(src[:,1]-src[:,0],src[:,2]-src[:,0])
    c1=np.cross(dst[:,1]-dst[:,0],dst[:,2]-dst[:,0])
    if (np.any(c0[:,2]<=0) or np.any(c1[:,2]<.2*c0[:,2])
        or np.any(np.sum(c0*c1,axis=1)<=0)):
        raise ValueError("foldover or excessive projected compression")
    for i,j in ((0,1),(1,2),(2,0)):
        l0=np.linalg.norm(src[:,i]-src[:,j],axis=1)
        l1=np.linalg.norm(dst[:,i]-dst[:,j],axis=1)
        if np.any(l0<=0) or np.any(l1<.5*l0) or np.any(l1>1.5*l0):
            raise ValueError("expression edge distortion exceeds bound")
    n=np.zeros_like(q)
    for k in range(3): np.add.at(n,f[:,k],c1)
    norm=np.linalg.norm(n,axis=1)
    if np.any(norm<=0): raise ValueError("invalid deformed normals")
    if not np.any(total):
        n=surface.normals.copy()
    else:
        n=(n/norm[:,None]).astype(surface.normals.dtype)
    result=replace(surface,vertices=q,normals=n,triangles=surface.triangles.copy(),
                   colors=surface.colors.copy(),uv=surface.uv.copy(),
                   source_xy=surface.source_xy.copy(),uncertainty=surface.uncertainty.copy())
    if not np.array_equal(q[p],v[p]) or surface_digest(surface)!=expected_digest:
        raise ValueError("source protection violated")
    return result,{"master_sha256":expected_digest,
        "posed_sha256":surface_digest(result),"protected_vertices":int(p.sum()),
        "moved_vertices":int(np.count_nonzero(np.any(total!=0,axis=1))),
        "identity_verified":False,"anatomical_motion_verified":False}

def motion_sequence(surface, controls, *, protected, states, camera):
    """Render bounded states independently from one source master."""
    states=list(states)
    if not 1<=len(states)<=60: raise ValueError("one to sixty states required")
    digest=surface_digest(surface)
    for i,state in enumerate(states):
        posed,proof=deform(surface,controls,state["coefficients"],
                          protected=protected,expected_digest=digest)
        yaw,pitch,roll=state["pose"]
        frame=render(posed,**camera,yaw=yaw,pitch=pitch,roll=roll)
        if surface_digest(surface)!=digest: raise ValueError("source master changed")
        yield frame,{**proof,"frame_index":i,"pose":frame.pose,
            "coefficients":dict(state["coefficients"]),"hidden_surface_generated":False}
