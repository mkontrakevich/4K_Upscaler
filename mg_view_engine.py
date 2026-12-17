"""MG VIEW ENGINE v0.6. CPU reference renderer for research-sized meshes.

Orthographic camera, y-up geometry, z anterior. No new surface or texture is
synthesized. Unknown pixels are transparent, not black skin. Rotating estimated
geometry cannot verify its accuracy. RGB is source appearance with baked lighting.
"""
from dataclasses import dataclass
import hashlib
import numpy as np

MAX_VERTICES=65_536
MAX_TRIANGLES=131_072
MAX_OUTPUT_PIXELS=262_144
MAX_RASTER_SAMPLES=12_000_000

@dataclass(frozen=True)
class View:
    rgba: np.ndarray
    depth: np.ndarray
    uncertainty: np.ndarray
    triangle_index: np.ndarray
    pose: tuple

def surface_digest(surface):
    """Fingerprint geometry and attributes, not a biometric identity score."""
    h=hashlib.sha256()
    for name in ("vertices","triangles","normals","colors","uv","source_xy","uncertainty"):
        a=np.ascontiguousarray(getattr(surface,name))
        h.update(name.encode()); h.update(str(a.shape).encode())
        h.update(a.dtype.str.encode()); h.update(a.tobytes())
    h.update(str(tuple(surface.source_size)).encode())
    return h.hexdigest()

def rotation(yaw,pitch,roll):
    if not np.isfinite([yaw,pitch,roll]).all() or max(abs(yaw),abs(pitch),abs(roll))>180:
        raise ValueError("invalid pose")
    a,b,c=np.deg2rad([yaw,pitch,roll])
    ry=np.array([[np.cos(a),0,np.sin(a)],[0,1,0],[-np.sin(a),0,np.cos(a)]])
    rx=np.array([[1,0,0],[0,np.cos(b),-np.sin(b)],[0,np.sin(b),np.cos(b)]])
    rz=np.array([[np.cos(c),-np.sin(c),0],[np.sin(c),np.cos(c),0],[0,0,1]])
    return rz@rx@ry

def render(surface, *, size, pixels_per_unit, center_xy, yaw=0.,pitch=0.,roll=0.):
    """Rasterize front-facing triangles using barycentric interpolation and z-buffer.
    Angles describe rotation of the fixed surface relative to the virtual camera.
    Pixel centers are integer coordinates. Higher z is closer to the camera.
    """
    w,h=size
    if (type(w) is not int or type(h) is not int or min(w,h)<2
            or w*h>MAX_OUTPUT_PIXELS):
        raise ValueError("invalid or oversized output")
    center=np.asarray(center_xy,dtype=float)
    if center.shape!=(2,) or not np.isfinite(center).all() or not np.isfinite(pixels_per_unit) or not 0<pixels_per_unit<=4096:
        raise ValueError("invalid camera scale or center")
    v=np.asarray(surface.vertices,dtype=float)
    f=np.asarray(surface.triangles); rgb=np.asarray(surface.colors)
    u=np.asarray(surface.uncertainty,dtype=float)
    if (v.ndim!=2 or v.shape[1]!=3 or not 3<=len(v)<=MAX_VERTICES
        or f.ndim!=2 or f.shape[1]!=3 or not 1<=len(f)<=MAX_TRIANGLES
        or f.dtype.kind not in "iu" or np.any(f<0) or np.any(f>=len(v))
        or rgb.shape!=(len(v),3) or rgb.dtype!=np.uint8
        or u.shape!=(len(v),) or not np.isfinite(v).all()
        or not np.isfinite(u).all() or np.any(u<0)):
        raise ValueError("invalid or oversized reference surface")
    # Read-only transformation: no writes to input arrays.
    q=v@rotation(yaw,pitch,roll).T
    screen=q[:,:2]*[pixels_per_unit,-pixels_per_unit]+center
    rgba=np.zeros((h,w,4),dtype=np.uint8)
    depth=np.full((h,w),-np.inf)
    uncertainty=np.full((h,w),np.nan)
    owner=np.full((h,w),-1,dtype=np.int32)
    samples=0
    for i,ids in enumerate(f):
        p=screen[ids]
        # Front-facing winding in screen coordinates is negative.
        ab=p[1]-p[0]; ac=p[2]-p[0]
        area=ab[0]*ac[1]-ab[1]*ac[0]
        if area>=-1e-10: continue
        lo=np.maximum(np.ceil(p.min(axis=0)-1e-6),[0,0])
        hi=np.minimum(np.floor(p.max(axis=0)+1e-6),[w-1,h-1])
        if np.any(hi<lo): continue
        x0,y0=lo.astype(int); x1,y1=hi.astype(int)
        samples+=(x1-x0+1)*(y1-y0+1)
        if samples>MAX_RASTER_SAMPLES:
            raise ValueError("raster work exceeds reference renderer bound")
        yy,xx=np.mgrid[y0:y1+1,x0:x1+1]
        dx=xx-p[0,0]; dy=yy-p[0,1]
        b=(dx*ac[1]-dy*ac[0])/area
        c=(ab[0]*dy-ab[1]*dx)/area
        a=1-b-c
        inside=(a>=-1e-6)&(b>=-1e-6)&(c>=-1e-6)
        weights=np.stack((a,b,c),axis=-1)
        weights=np.clip(weights,0,1)
        weights/=np.maximum(weights.sum(axis=-1,keepdims=True),1e-15)
        z=weights@q[ids,2]
        old=depth[yy,xx]
        take=inside&(z>old+1e-9)
        if not take.any(): continue
        Y=yy[take]; X=xx[take]; bw=weights[take]
        depth[Y,X]=z[take]
        rgba[Y,X,:3]=np.clip(np.rint(bw@rgb[ids]),0,255).astype(np.uint8)
        rgba[Y,X,3]=255
        # Interpolated uncertainty proxy, not calibrated posterior.
        uncertainty[Y,X]=bw@u[ids]
        owner[Y,X]=i
    depth[owner<0]=np.nan
    return View(rgba,depth.astype(np.float32),uncertainty.astype(np.float32),owner,
                (float(yaw),float(pitch),float(roll)))

def reference_sequence(surface, *, size,pixels_per_unit,center_xy,poses):
    """Bounded iterator: fixed source mesh and explicit pose per frame.
    Not a video encoder; no invented expressions or hidden surfaces.
    """
    poses=list(poses)
    if not 1<=len(poses)<=60:
        raise ValueError("one to sixty reference poses")
    digest=surface_digest(surface)
    for index,pose in enumerate(poses):
        if len(pose)!=3: raise ValueError("yaw pitch roll required")
        if surface_digest(surface)!=digest:
            raise ValueError("source surface changed between frames")
        frame=render(surface,size=size,pixels_per_unit=pixels_per_unit,
                     center_xy=center_xy,yaw=pose[0],pitch=pose[1],roll=pose[2])
        if surface_digest(surface)!=digest:
            raise ValueError("source surface changed during rendering")
        yield frame,{"frame_index":index,"pose":frame.pose,"surface_sha256":digest,
                     "rendered_fraction":float(np.mean(frame.rgba[:,:,3]>0)),
                     "hidden_surface_generated":False,"identity_verified":False}
