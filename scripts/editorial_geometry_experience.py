"""Private diagnostic previews of actual solver output, never technical masters."""
from pathlib import Path
import hashlib
import json
import cv2
import numpy as np

POLICY="GEOMETRY_EXPERIENCE_V1"
MAX_EDGE=1800
MAX_BYTES=8*1024*1024


def engine_fingerprint():
    root=Path(__file__).resolve().parent
    files=("editorial_adaptive_geometry.py","editorial_auto_perspective_analysis.py",
           "editorial_auto_vertical_perspective.py","editorial_auto_roll_correction.py",
           "editorial_auto_optics.py","editorial_facade_geometry.py",
           "editorial_geometry_experience.py","editorial_geometry_guides.py","editorial_raster_technical_master.py")
    hashes={name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in files}
    return hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest(),hashes


def make_archive(out, rgb16, source_kind, source_sha, optics):
    h,w=rgb16.shape[:2]
    scale=min(1.,MAX_EDGE/max(h,w))
    size=(max(1,round(w*scale)),max(1,round(h*scale)))
    fingerprint,files=engine_fingerprint()
    # Full optical proof belongs to this job; same-source matching must also
    # compare the coordinate basis, not blindly reuse historical matrices.
    optics_sha=hashlib.sha256(json.dumps(optics or {},sort_keys=True,separators=(",",":")).encode()).hexdigest()
    baseline=cv2.resize(rgb16,size,interpolation=cv2.INTER_AREA)
    white=1.
    if source_kind=="CAMERA_RAW":
        values=baseline[baseline>0]
        white=max(float(np.percentile(values,99.5))/65535 if values.size else 1.,1/65535)
    def write(n,image,transform):
        if n not in (0,1,2,3) or image.shape!=rgb16.shape or image.dtype!=np.uint16:
            raise ValueError("candidate_shape_or_index_invalid")
        small=cv2.resize(image,size,interpolation=cv2.INTER_AREA)
        if source_kind=="CAMERA_RAW":
            display=np.power(np.clip(small.astype(np.float32)/65535/white*.96,0,1),1/2.2)
            view=np.uint8(np.rint(display*255))
        else:
            view=np.uint8(np.rint(small.astype(np.float32)/257))
        ok,encoded=cv2.imencode(".jpg",view[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,90])
        if not ok or encoded.size>MAX_BYTES:raise ValueError("candidate_preview_encode_failed")
        payload=encoded.tobytes()
        out.mkdir(parents=True,exist_ok=True)
        dst=out/f"geometry-attempt-{n}.jpg"
        dst.write_bytes(payload)
        mask=None
        if n and transform.get("homography") is not None:
            m=np.asarray(transform["homography"],float)
            if m.shape==(3,3) and np.all(np.isfinite(m)):
                valid=cv2.warpPerspective(np.ones((h,w),np.uint8),m,(w,h),
                    flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=0)
                mask={"policy":"RECONSTRUCTED_HOMOGRAPHY_VALIDITY","width":w,"height":h,
                      "sha256":hashlib.sha256(valid.tobytes()).hexdigest(),
                      "valid_fraction":float(np.mean(valid))}
        return {"sha256":hashlib.sha256(payload).hexdigest(),"bytes":len(payload),
                "width":size[0],"height":size[1],"native_width":w,"native_height":h,
                "kind":"ACTUAL_SOLVER_OUTPUT_PREVIEW" if n else "POST_OPTICS_REFERENCE_PREVIEW",
                "display_white":white,"source_sha256":source_sha,"validity_mask_evidence":mask}
    reference=write(0,rgb16,{})
    return write,{"policy":POLICY,"source_sha256":source_sha,"coordinate_basis":"POST_OPTICS_PRE_WARP",
                  "native_dimensions":[w,h],"optics_proof_sha256":optics_sha,
                  "engine_fingerprint":fingerprint,"engine_files":files,
                  "reference":reference,"preview_only":True,"no_hdr":True,"no_generation":True}
