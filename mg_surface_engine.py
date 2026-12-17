"""MG SURFACE ENGINE v0.5: deterministic, visible-only 2.5D surface.

Input image must be the exact registered RGB crop used for the height field.
No hidden anatomy is synthesized. Source RGB includes baked lighting, not albedo.
Depth and uncertainty are estimates; mesh validation is not identity validation.
All operations in memory; no persistent face database or model weights.
"""
from dataclasses import dataclass
import numpy as np
from mg_anthro_engine import HeightField

MAX_MESH_PIXELS = 1_048_576

@dataclass(frozen=True)
class Surface:
    vertices: np.ndarray
    triangles: np.ndarray
    normals: np.ndarray
    colors: np.ndarray
    uv: np.ndarray
    source_xy: np.ndarray
    uncertainty: np.ndarray
    source_size: tuple

def _validate(field):
    z,u,m = map(np.asarray,(field.z,field.uncertainty,field.visible_mask))
    if (z.ndim != 2 or z.shape != u.shape or z.shape != m.shape
            or m.dtype != np.bool_ or z.size > MAX_MESH_PIXELS
            or not m.any() or min(z.shape)<2):
        raise ValueError("invalid or oversized height field")
    if not np.isfinite(z[m]).all() or not np.isfinite(u[m]).all() or np.any(u[m]<0):
        raise ValueError("invalid visible depth or uncertainty")
    if not np.isnan(z[~m]).all() or not np.isnan(u[~m]).all():
        raise ValueError("unobserved data must remain NaN")
    origin=np.asarray(field.origin_xy,dtype=float)
    if origin.shape!=(2,) or not np.isfinite(origin).all() or not np.isfinite(field.face_width_px) or field.face_width_px<=0:
        raise ValueError("invalid coordinate frame")
    return z,u,m

def refine_registered_depth(field, anchors, *, registration):
    """Add externally registered depth anchors WITHOUT pretending to infer registration.
    registration explicitly declares exact height-field scale/datum and provenance.
    Each anchor is {xy: integer source pixel, z: relative depth, uncertainty_scale:
    heuristic spread in same units}. Statistical marginal bounds are NOT sigmas;
    caller must provide a separately justified scale. No calibration claim.
    """
    z,u,m=_validate(field)
    if (registration.get("units")!="face_width" or registration.get("datum")!="cheek_plane"
            or registration.get("source") not in ("registered_profile","registered_population_prediction")
            or registration.get("face_width_px")!=field.face_width_px
            or tuple(registration.get("origin_xy",()))!=tuple(field.origin_xy)):
        raise ValueError("explicit matching scale, datum and origin required")
    if not isinstance(anchors,dict) or not 1<=len(anchors)<=32:
        raise ValueError("one to 32 registered anchors required")
    yy,xx=np.indices(z.shape,dtype=np.float64)
    denom=np.zeros(z.shape); delta=np.zeros(z.shape); spread=np.zeros(z.shape)
    seen=set(); records={name:{**a,"prior_evidence":a.get("evidence"),
        "evidence":"refined_surface_not_holdout"} for name,a in field.anchors.items()}
    for name,a in anchors.items():
        p=np.asarray(a["xy"],dtype=float)
        if p.shape!=(2,) or not np.isfinite(p).all() or np.any(p!=np.floor(p)):
            raise ValueError("integer registered pixel required")
        x,y=map(int,p)
        if not (0<=x<z.shape[1] and 0<=y<z.shape[0] and m[y,x]) or (x,y) in seen:
            raise ValueError("invalid or duplicate anchor location")
        seen.add((x,y))
        target,s=float(a["z"]),float(a["uncertainty_scale"])
        if not np.isfinite([target,s]).all() or not -.5<=target<=.7 or not .005<=s<=.5:
            raise ValueError("registered depth outside prototype bounds")
        if abs(target-float(z[y,x]))>.35:
            raise ValueError("large depth conflict; review registration")
        d2=((xx-x)**2+(yy-y)**2)/field.face_width_px**2
        w=1/(d2+1e-10)
        denom+=w
        delta+=w*(target-float(z[y,x]))
        spread+=w*s
        records["registered:"+str(name)]={"xy":[x,y],"relative_z":target,
            "uncertainty_scale":s,"evidence":registration["source"]}
    # Local correction decays away from registered measurements; preserve source XY.
    # This uncertainty proxy is deliberately conservative, not a posterior interval.
    gain=denom/(denom+25)
    out=np.where(m,z+gain*delta/denom,np.nan).astype(np.float32)
    unc=np.where(m,np.maximum(u,gain*spread/denom),np.nan).astype(np.float32)
    for a in anchors.values():
        x,y=map(int,a["xy"]); out[y,x]=a["z"]
    for name in field.anchors:
        a=records[name]; x,y=map(round,a["xy"])
        a["prior_relative_z"]=a["relative_z"]
        a["relative_z"]=float(out[y,x])
        a["uncertainty_scale"]=float(unc[y,x])
    return HeightField(out,unc,m.copy(),records,field.face_width_px,field.origin_xy,
                       version="mg-anthro-registered-0.1")

def build_surface(field, source_rgb):
    z,u,m=_validate(field)
    rgb=np.asarray(source_rgb)
    h,w=z.shape
    if rgb.shape!=(h,w,3) or rgb.dtype!=np.uint8:
        raise ValueError("registered uint8 RGB required")
    # Only complete 2x2 visible cells are triangulated; never bridge mask holes.
    ys,xs=np.where(m[:-1,:-1]&m[:-1,1:]&m[1:,:-1]&m[1:,1:])
    if len(xs)==0:
        raise ValueError("no complete visible cells")
    tl=ys*w+xs; tr=tl+1; bl=tl+w; br=bl+1
    # y up, z anterior: counterclockwise winding facing source camera.
    raw=np.concatenate((np.stack((tl,bl,tr),axis=1),np.stack((tr,bl,br),axis=1)))
    used,inv=np.unique(raw.ravel(),return_inverse=True)
    faces=inv.reshape(-1,3).astype(np.int32)
    y,x=np.divmod(used,w)
    ox,oy=field.origin_xy
    vertices=np.column_stack(((x-ox)/field.face_width_px,
        (oy-y)/field.face_width_px,z[y,x])).astype(np.float64)
    # Keep double precision for exact source-pixel projection; float32 XY can
    # move triangle boundaries outside the reference renderer's tolerance.
    tri=vertices[faces].astype(np.float64)
    cross=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
    if not np.isfinite(cross).all() or np.any(cross[:,2]<=0):
        raise ValueError("degenerate or reversed surface triangle")
    normals=np.zeros(vertices.shape,dtype=np.float64)
    for k in range(3):
        np.add.at(normals,faces[:,k],cross)
    length=np.linalg.norm(normals,axis=1)
    if np.any(length<=0): raise ValueError("invalid surface normals")
    normals=(normals/length[:,None]).astype(np.float32)
    return Surface(vertices,faces,normals,rgb[y,x].copy(),
        np.column_stack(((x+.5)/w,1-(y+.5)/h)).astype(np.float32),
        np.column_stack((x,y)).astype(np.int32),u[y,x].copy(),(w,h))

def validate_surface(surface, field, source_rgb):
    """Check numerical and source correspondence, not correctness of depth."""
    z,u,m=_validate(field)
    xy=surface.source_xy
    if xy.ndim!=2 or xy.shape[1]!=2 or xy.dtype.kind not in "iu":
        raise ValueError("invalid pixel coordinates")
    x,y=xy.T
    if np.any(x<0) or np.any(y<0) or np.any(x>=z.shape[1]) or np.any(y>=z.shape[0]):
        raise ValueError("surface samples outside image")
    expected=build_surface(field,source_rgb)
    # Exact rebuild catches invalid topology, color, UV and normal alterations.
    for key in ("vertices","triangles","normals","colors","uv","source_xy","uncertainty"):
        if not np.array_equal(getattr(surface,key),getattr(expected,key)):
            raise ValueError("surface differs from source-derived mesh: "+key)
    if surface.source_size!=expected.source_size:
        raise ValueError("source size mismatch")
    return {"vertices":len(x),"triangles":len(surface.triangles),
            "visible_vertex_fraction":float(len(x)/np.count_nonzero(m)),
            "source_color_exact":True,"geometry_correspondence_exact":True,
            "depth_independently_verified":False,"identity_verified":False}
