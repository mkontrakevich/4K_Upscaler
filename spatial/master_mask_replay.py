"""Offline diagnostic mask transfer onto a byte-bound TECH master TIFF.

Only exact full-raster replay is accepted: unchanged 8-bit source expanded to
RGB16, or a single recorded TECH homography with the actual interpolation and
padding policy. Optics, RAW, color changes, chained transforms or replay
mismatch require direct annotation of the exact master instead. This is NOT a
Gaussian renderer or an approval, and cannot authorize MG4K handoff.
"""
from __future__ import annotations
import argparse, hashlib, io, json, re, sys
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.source_raster import read_bytes, review_raster, native_tiff, is_tiff
from spatial.sign_mask import encode_native, transport_raster, write_artifacts

def sha(b): return hashlib.sha256(b).hexdigest()

def require(ok, reason):
    if not ok: raise ValueError(reason)

def replay(source, master, qa, manifest, transport, original, context):
    source_sha, master_sha = sha(source),sha(master)
    require(qa.get('source_sha256')==source_sha and qa.get('master_sha256')==master_sha and
            qa.get('master_bytes')==len(master) and qa.get('source_kind')=='RASTER' and
            qa.get('technical_status')=='TECHNICAL_QA_PASS' and qa.get('master_bit_depth')==16 and
            qa.get('HDR_applied') is False and qa.get('generative_processing') is False and
            re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}',qa.get('job_id','')),
            'TECH_QA_LINEAGE_HOLD')
    require(context.get('job_id')==qa['job_id'] and context.get('source_sha256')==source_sha and
            type(context.get('revision_num')) is int and context['revision_num']>=1 and
            context.get('technical_master_ready') is True and
            (context.get('technical_qa') or {}).get('master_sha256')==master_sha and
            (context.get('technical_qa') or {}).get('master_bytes')==len(master),
            'REPLAY_REVISION_CONTEXT_HOLD')
    require(not is_tiff(source) and is_tiff(master),'REPLAY_FORMAT_HOLD')
    with Image.open(io.BytesIO(source)) as im:
        require(im.mode=='RGB' and im.getexif().get(274,1)==1,'REPLAY_SOURCE_ORIENTATION_OR_MODE_HOLD')
    src=np.asarray(review_raster(source))
    h,w=src.shape[:2]
    # The source decoder used by TECH must agree, not merely have the same size.
    tech=cv2.imdecode(np.frombuffer(source,np.uint8),cv2.IMREAD_UNCHANGED)
    require(tech is not None and tech.dtype==np.uint8 and tech.shape==src.shape and
            np.array_equal(tech[:,:,::-1],src),'REPLAY_SOURCE_DECODER_HOLD')
    dst=native_tiff(master)
    require(dst.shape==src.shape and [qa.get('width'),qa.get('height')]==[w,h],
            'REPLAY_NATIVE_GRID_HOLD')
    require(manifest.get('schema')=='mg4k-source-protection-v1' and
            manifest.get('coordinateSpace')=='exif-oriented-source-pixels' and
            manifest.get('status')=='REVIEW_ONLY_UNVERIFIED' and manifest.get('foreground')==255 and
            manifest.get('sourceSha')==source_sha and [manifest.get('width'),manifest.get('height')]==[w,h] and
            len(original)==w*h and manifest.get('maskSha')==sha(original) and
            transport.get('sourceSha')==source_sha and transport.get('size')==[w,h] and
            transport.get('status')=='REVIEW_ONLY_UNVERIFIED' and
            isinstance(transport.get('encoded'),str) and
            manifest.get('transportSha')==sha(transport['encoded'].encode('ascii')) and
            manifest.get('regionCount')==len(transport.get('regions',[])), 'REPLAY_MASK_LINEAGE_HOLD')
    mask=np.frombuffer(original,np.uint8).reshape(h,w)
    require(np.isin(mask,[0,255]).all() and np.array_equal(mask,transport_raster(
            transport['encoded'],transport['regions'],(w,h))),'REPLAY_MASK_BITS_HOLD')
    require((qa.get('auto_optics_correction') or {}).get('distortion',{}).get('status')!='APPLIED',
            'REPLAY_OPTICS_UNSUPPORTED')
    geom=qa.get('geometry')
    kinds={'CONTROLLED_PROJECTIVE_WARP':('correction',cv2.INTER_CUBIC),
           'AUTO_VERTICAL_PERSPECTIVE_CORRECTION':('auto_vertical_perspective_correction',cv2.INTER_LINEAR),
           'AUTO_CAMERA_ROLL_CORRECTION':('auto_geometry_correction',cv2.INTER_LINEAR)}
    applied=[key for key, _ in kinds.values() if
             (qa.get(key) or {}).get('status')=='APPLIED' or
             ((qa.get(key) or {}).get('geometry_transform')=='CONTROLLED_PROJECTIVE_WARP' and
              (qa.get(key) or {}).get('correction_status')=='APPLIED')]
    rgb16=src.astype(np.uint16)*257
    valid=np.ones((h,w),np.uint8)
    uncertainty=np.zeros_like(valid)
    matrix=np.eye(3)
    if geom=='IDENTITY_NO_CORRECTION':
        require(not applied,'REPLAY_CHAINED_GEOMETRY_HOLD')
        expected=rgb16; projected=mask.copy(); interpolation='IDENTITY'
    else:
        require(geom in kinds,'REPLAY_GEOMETRY_UNSUPPORTED')
        key,interp=kinds[geom]
        require(applied==[key],'REPLAY_CHAINED_GEOMETRY_HOLD')
        evidence=qa[key]; matrix=np.asarray(evidence.get('homography'),dtype=np.float64)
        require(matrix.shape==(3,3) and np.isfinite(matrix).all() and
                np.linalg.cond(matrix)<1e8,'REPLAY_HOMOGRAPHY_HOLD')
        canvas=evidence.get('canvas_review') or {}
        valid=cv2.warpPerspective(valid,matrix,(w,h),flags=cv2.INTER_NEAREST,
                                  borderMode=cv2.BORDER_CONSTANT,borderValue=0)
        if canvas.get('status')=='BACKGROUND_FILLED':
            require(canvas.get('valid_mask_sha256')==sha(valid.tobytes()),'REPLAY_VALID_MASK_HOLD')
        else:
            require(valid.all(),'REPLAY_UNPROVEN_PADDING_HOLD')
        expected=cv2.warpPerspective(rgb16,matrix,(w,h),flags=interp,borderMode=cv2.BORDER_REPLICATE)
        expected[valid==0]=32768
        projected=cv2.warpPerspective(mask,matrix,(w,h),flags=cv2.INTER_NEAREST,
                                      borderMode=cv2.BORDER_CONSTANT,borderValue=0)
        projected[valid==0]=0
        # Nearest mask is a candidate, not an interpolation fidelity claim.
        # Mark a conservative source neighborhood around mixed foreground /
        # background (larger for cubic), plus EVERY out-of-frame sample.
        radius=2 if interp==cv2.INTER_CUBIC else 1
        kernel=np.ones((2*radius+1,2*radius+1),np.uint8)
        mixed=cv2.dilate(mask,kernel,borderType=cv2.BORDER_CONSTANT,borderValue=0)!=cv2.erode(
              mask,kernel,borderType=cv2.BORDER_CONSTANT,borderValue=0)
        uncertainty=cv2.warpPerspective(mixed.astype(np.uint8)*255,matrix,(w,h),flags=cv2.INTER_NEAREST,
                                        borderMode=cv2.BORDER_CONSTANT,borderValue=255)
        uncertainty[valid==0]=255
        interpolation='CUBIC' if interp==cv2.INTER_CUBIC else 'LINEAR'
    # A matrix or equal dimensions alone are never evidence.
    require(np.array_equal(expected,dst),'REPLAY_MASTER_PIXEL_MISMATCH')
    regions,encoded=encode_native(projected)
    receipt={'schema':'mg4k-master-mask-replay-v1','status':'REVIEW_ONLY_UNVERIFIED','handoffEligible':False,
        'jobId':qa['job_id'],'revision':context['revision_num'],'sourceSha':source_sha,'masterSha':master_sha,'sourceMaskSha':sha(original),
        'masterMaskSha':sha(projected.tobytes()),'uncertaintySha':sha(uncertainty.tobytes()),
        'validSha':sha(valid.tobytes()),'width':w,'height':h,'geometry':geom,'homography':matrix.tolist(),
        'interpolation':interpolation,'fullRasterExactReplay':True,'unknownPixels':int((valid==0).sum()),
        'uncertainPixels':int((uncertainty!=0).sum()),'foregroundPixels':int((projected!=0).sum()),
        'protectedUncertaintyOverlap':int(((projected!=0)&(uncertainty!=0)).sum()),
        'limitation':'Local pixel replay only; neither server attestation, semantic completeness, Gaussian pose approval nor human approval.'}
    return projected,uncertainty,regions,encoded,receipt

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for x in ('source','master','qa','manifest','transport','mask','context','output-prefix'):p.add_argument('--'+x,required=True)
    a=p.parse_args()
    get=lambda x:json.loads(Path(x).read_text())
    m,u,r,e,receipt=replay(read_bytes(a.source),read_bytes(a.master),get(a.qa),
                           get(a.manifest),get(a.transport),read_bytes(a.mask),get(a.context))
    write_artifacts(a.output_prefix,m,receipt['masterSha'],(receipt['width'],receipt['height']),r,e)
    for suffix,data in (('.uncertain.bin',u.tobytes()),('.replay.json',json.dumps(receipt,indent=2).encode())):
        with open(a.output_prefix+suffix,'xb') as f:f.write(data)
    print(json.dumps(receipt))
if __name__=='__main__':main()
