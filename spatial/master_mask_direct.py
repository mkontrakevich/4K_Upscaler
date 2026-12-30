"""Offline diagnostic SIGN LOCK directly on the current byte-bound RGB16 TECH master.

Use when exact source-to-master replay cannot be proven (RAW, optics, tone,
chained geometry). No generated pixels, no approval, no network or handoff.
"""
from __future__ import annotations
import argparse, hashlib, json, re, sys
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from spatial.source_raster import read_bytes, native_tiff, is_tiff
from spatial.sign_mask import guided_mask, encode_native, transport_raster, write_artifacts
from spatial.sign_witness_audit import apply_explicit_edits
from spatial.sign_contour_patch import apply_contour_patch

def sha(b): return hashlib.sha256(b).hexdigest()

def direct_mask(master, context, guide):
    if not isinstance(context,dict) or not isinstance(guide,dict):
        raise ValueError('DIRECT_MASTER_CONTEXT_HOLD')
    q=context.get('technical_qa')
    if not isinstance(q,dict):raise ValueError('DIRECT_MASTER_LINEAGE_HOLD')
    master_sha=sha(master)
    source_sha=context.get('source_sha256')
    job=context.get('job_id')
    revision=context.get('revision_num')
    if not (isinstance(job,str) and re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}',job)
        and isinstance(source_sha,str) and re.fullmatch(r'[0-9a-f]{64}',source_sha)
        and type(revision) is int and revision>=1
        and context.get('technical_master_ready') is True
        and q.get('job_id')==job and q.get('source_sha256')==source_sha
        and q.get('master_sha256')==master_sha and q.get('master_bytes')==len(master)
        and q.get('master_bit_depth')==16 and q.get('technical_status')=='TECHNICAL_QA_PASS'
        and q.get('HDR_applied') is False and q.get('generative_processing') is False):
        raise ValueError('DIRECT_MASTER_LINEAGE_HOLD')
    if not is_tiff(master):raise ValueError('DIRECT_MASTER_FORMAT_HOLD')
    a=native_tiff(master)
    h,w=a.shape[:2]
    if [q.get('width'),q.get('height')]!=[w,h]:raise ValueError('DIRECT_MASTER_GRID_HOLD')
    if (guide.get('schema')!='mg4k-master-sign-guide-v1' or guide.get('masterSha')!=master_sha
        or guide.get('jobId')!=job or type(guide.get('revision')) is not int
        or guide['revision']!=revision or guide.get('size')!=[w,h]):
        raise ValueError('DIRECT_GUIDE_CONTEXT_HOLD')
    # Only the segmentation input is quantized to 8 bits, never the TIFF itself.
    im=Image.fromarray(((a.astype(np.uint32)+128)//257).astype(np.uint8))
    g={**guide,'schema':'mg4k-sign-guide-v1','sourceSha':master_sha}
    mask,uncertain=guided_mask(im,g,master_sha)
    edit_proof=None
    if "pixelEdits" in guide:
        mask,uncertain,edit_proof=apply_explicit_edits(a,mask,uncertain,guide["pixelEdits"])
    contour_proof=None
    if "contourPatch" in guide:
        mask,uncertain,contour_proof=apply_contour_patch(a,mask,uncertain,guide["contourPatch"],master_sha,job,revision)
    regions, encoded=encode_native(mask)
    if not np.array_equal(mask,transport_raster(encoded,regions,(w,h))):
        raise ValueError('DIRECT_MASTER_TRANSPORT_HOLD')
    receipt={'schema':'mg4k-master-direct-mask-v1','status':'REVIEW_ONLY_UNVERIFIED',
        'handoffEligible':False,'jobId':job,'revision':revision,'jobSourceSha':source_sha,
        'masterSha':master_sha,'width':w,'height':h,
        'maskSha':sha(mask.tobytes()),'uncertaintySha':sha(uncertain.tobytes()),
        'guideSha':sha(json.dumps(guide,sort_keys=True,separators=(',',':'),allow_nan=False).encode()),
        'transportSha':sha(encoded.encode('ascii')),
        'foregroundPixels':int(np.count_nonzero(mask)), 'uncertainPixels':int(np.count_nonzero(uncertain)),
        'fullRasterExactReplay':False,'method':'DIRECT_GUIDED_MASTER_GRID',
        'limitation':'Local candidate using a rounded RGB16 display raster. No proof of original glyph identity, complete segmentation, server attestation or human approval.'}
    if edit_proof is not None:receipt['explicitPixelEdits']=edit_proof
    if contour_proof is not None:receipt['nativeContourPatch']=contour_proof
    return mask,uncertain,regions,encoded,receipt

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('master','context','guide','output-prefix'):p.add_argument('--'+name,required=True)
    a=p.parse_args()
    load=lambda f:json.loads(Path(f).read_text())
    m,u,r,e,proof=direct_mask(read_bytes(a.master),load(a.context),load(a.guide))
    # Common protection manifest hashes exact mask; direct receipt additionally
    # binds job, revision, TIFF and uncertainty. Both are diagnostic only.
    write_artifacts(a.output_prefix,m,proof['masterSha'],(proof['width'],proof['height']),r,e)
    for suffix,data in (('.uncertain.bin',u.tobytes()),('.direct.json',json.dumps(proof,indent=2).encode())):
        with open(a.output_prefix+suffix,'xb') as f:f.write(data)
    print(json.dumps(proof))
if __name__=='__main__':main()
