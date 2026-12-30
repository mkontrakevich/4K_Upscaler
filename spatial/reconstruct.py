"""Offline, review-only monocular Gaussian surfels. No network/inference API calls.
Model: Depth Anything V2 Small HF safetensors, Apache-2.0; relative inverse depth.
No claim of metric calibration, hidden geometry, or approved technical pixels.
"""
import argparse
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
import numpy as np
from PIL import Image, ImageOps
try:
    from .source_raster import MAX_BYTES, file_sha, review_preview
except ImportError:  # direct CLI
    from source_raster import MAX_BYTES, file_sha, review_preview

MODEL_ID = 'depth-anything/Depth-Anything-V2-Small-hf'
MODEL_REVISION = '5426e4f0f36572d16453bbda7a8389317b1bef99'
MODEL_FILES = {
    'model.safetensors': '3152477ce0d8d6978d76b995120de97cb5b928701fd0f817769f59e249a16b70',
    'config.json': 'c56698d3643dde1f83ea2212759e6b31a22b8f827246a36dd007ee8a22b3ff75',
    'preprocessor_config.json': 'd41175c0d889477ca8fc67191e540faef14baf6275157b3fdecf78469e6bbf84',
}
LINEAGE_POLICIES = {'MANUAL_SOURCE_BOUND_DISPLAY_V1','GLOBAL_DISPLAY_GAMMA_V1'}
SHA_RE = re.compile(r'[a-f0-9]{64}')

def _approved_at(value):
    if not isinstance(value,str):
        return False
    try:
        datetime.strptime(value,'%Y-%m-%dT%H:%M:%SZ')
        return True
    except ValueError:
        return False


def _display_size(path):
    with Image.open(path) as image:
        if getattr(image,'n_frames',1) != 1:
            raise ValueError('RECON_LINEAGE_DISPLAY_HOLD')
        size=ImageOps.exif_transpose(image).size
    return list(size)


def _technical_size(path):
    import tifffile
    with tifffile.TiffFile(path) as tif:
        page=tif.pages[0]
        if (len(tif.pages) != 1 or len(tif.series) != 1 or page.subifds or
            page.dtype != np.dtype('uint16') or page.photometric != 2 or
            page.planarconfig != 1 or page.samplesperpixel != 3 or page.extrasamples or
            (page.tags.get('Orientation') and page.tags['Orientation'].value != 1)):
            raise ValueError('RECON_LINEAGE_TECH_HOLD')
        return [page.imagewidth,page.imagelength]


def bind_reconstruction_lineage(scene, display, original=None, technical_master=None, receipt=None):
    """Bind a display raster to its original and RGB16 TECH parent.

    A pending receipt is useful for review but cannot become an approval. Even
    an independently recorded display approval cannot make inferred geometry
    eligible for handoff; the downstream spatial and human gates remain.
    """
    supplied=[original is not None,technical_master is not None,receipt is not None]
    if not any(supplied):
        scene['reconstructionLineage']=None
        scene['inputApproval']='UNAVAILABLE'
        scene['handoffEligible']=False
        return scene
    if not all(supplied):
        raise ValueError('RECON_LINEAGE_TRIPLET_REQUIRED')
    paths=[Path(x) for x in (display,original,technical_master,receipt)]
    if any(not p.is_file() for p in paths) or any(not 1 <= p.stat().st_size <= MAX_BYTES for p in paths[:3]) or not 1 <= paths[3].stat().st_size <= 1_000_000:
        raise ValueError('RECON_LINEAGE_FILE_HOLD')
    raw=paths[3].read_bytes()
    try:
        data=json.loads(raw)
    except Exception as exc:
        raise ValueError('RECON_LINEAGE_JSON_HOLD') from exc
    display_sha=file_sha(paths[0]);original_sha=file_sha(paths[1]);master_sha=file_sha(paths[2])
    display_size=_display_size(paths[0]);master_size=_technical_size(paths[2])
    approval=data.get('approval') or {};decision=approval.get('decision')
    valid=(data.get('schema')=='mg4k-reconstruction-lineage-v1'
        and data.get('displayPolicy') in LINEAGE_POLICIES
        and data.get('originalSha')==original_sha and data.get('technicalMasterSha')==master_sha
        and data.get('displaySha')==display_sha and data.get('displaySize')==display_size
        and data.get('technicalMasterSize')==master_size and display_size==master_size
        and scene.get('sourceSha')==display_sha and scene.get('sourceSize')==display_size
        and decision in {'PENDING','APPROVED'} and approval.get('scope')=='RECONSTRUCTION_DISPLAY_ONLY')
    if decision=='PENDING':
        valid=valid and approval.get('artifactSha') is None and approval.get('approvedBy') is None and approval.get('approvedAt') is None
    else:
        valid=valid and bool(SHA_RE.fullmatch(str(approval.get('artifactSha') or ''))) \
            and isinstance(approval.get('approvedBy'),str) and 1 <= len(approval['approvedBy']) <= 160 \
            and _approved_at(approval.get('approvedAt'))
    if not valid:
        raise ValueError('RECON_LINEAGE_MISMATCH_HOLD')
    scene['reconstructionLineage']={
        'schema':data['schema'],'receiptSha':hashlib.sha256(raw).hexdigest(),
        'originalSha':original_sha,'technicalMasterSha':master_sha,'displaySha':display_sha,
        'displayPolicy':data['displayPolicy'],'technicalMasterSize':master_size,
        'manualDisplayApproval':decision,'approvalArtifactSha':approval.get('artifactSha'),
        'approvalIdentityVerified':False,
        'limitation':'Display lineage only. It does not verify optics, metric scale, hidden surfaces, pose, masks or semantic completeness.'}
    scene['inputApproval']=decision
    scene['handoffEligible']=False
    return scene


def scene_from_depth(rgb, disparity, k, source_sha, model_sha):
    rgb = np.asarray(rgb)
    d = np.asarray(disparity, dtype=np.float64)
    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8 or rgb.shape[:2] != d.shape:
        raise ValueError('INVALID_RGB_DEPTH_PAIR')
    h, w = d.shape
    if not (2 <= w <= 512 and 2 <= h <= 512) or not np.isfinite(d).all():
        raise ValueError('INVALID_DEPTH_GRID')
    fx, fy, cx, cy = (float(k[x]) for x in ('fx', 'fy', 'cx', 'cy'))
    if not np.isfinite([fx, fy, cx, cy]).all() or min(fx, fy) <= 0:
        raise ValueError('INVALID_INTRINSICS')
    for value in (source_sha, model_sha):
        if len(value) != 64 or any(c not in 'abcdef0123456789' for c in value):
            raise ValueError('INVALID_SHA256')
    lo, hi = np.percentile(d, [5, 95])
    if hi - lo <= max(1e-8, max(abs(hi), abs(lo)) * 1e-6):
        raise ValueError('DEGENERATE_RELATIVE_DEPTH')
    # Arbitrary non-metric gauge: plausible near/far ratio; not physical scale.
    inv = 0.25 + 0.75 * np.clip((d - lo) / (hi - lo), 0, 1)
    z = 1 / inv
    edge = np.zeros_like(z, dtype=bool)
    for axis in (0, 1):
        diff = np.abs(np.diff(np.log(z), axis=axis)) > .10
        a, b = [slice(None)] * 2, [slice(None)] * 2
        a[axis], b[axis] = slice(None, -1), slice(1, None)
        edge[tuple(a)] |= diff
        edge[tuple(b)] |= diff
    splats = []
    for y, x in np.ndindex(h, w):
        depth = float(z[y, x])
        # Visible source sample back-projected to a 3D camera-space Gaussian.
        sx, sy = .55 * depth / fx, .55 * depth / fy
        sz = .15 * min(sx, sy)
        splats.append({'mean': [(x-cx)*depth/fx, (y-cy)*depth/fy, depth],
                       'covariance': [[sx*sx,0,0],[0,sy*sy,0],[0,0,sz*sz]],
                       'rgb': rgb[y,x].tolist(), 'opacity': .98,
                       'sourcePixel': [x,y], 'depthEdge': bool(edge[y,x])})
    return {'schema':'mg4k-gaussian-visible-v1','sourceSha':source_sha,
            'model': {'id':MODEL_ID, 'revision':MODEL_REVISION,'weightsSha':model_sha,'license':'Apache-2.0'},
            'width':w,'height':h,'intrinsics':dict(fx=fx,fy=fy,cx=cx,cy=cy),
            'metricScaleVerified':False,'opticsVerified':False,'status':'REVIEW_ONLY',
            'depthGauge':'inverse-relative-p05-p95-near1-far4','splats':splats}


def reconstruct(source, model, max_side, focal_px, original=None, technical_master=None, lineage=None):
    import torch
    from transformers import AutoImageProcessor, AutoModelForDepthEstimation
    if not 16 <= max_side <= 512 or not np.isfinite(focal_px) or focal_px <= 0:
        raise ValueError('INVALID_PREVIEW_PARAMETERS')
    model = Path(model)
    for filename, expected in MODEL_FILES.items():
        with (model/filename).open('rb') as f:
            if hashlib.file_digest(f, 'sha256').hexdigest() != expected:
                raise ValueError('MODEL_FILE_HASH_MISMATCH:'+filename)
    model_sha = MODEL_FILES['model.safetensors']
    torch.set_num_threads(min(4, torch.get_num_threads()))
    # Must be a locally provisioned pinned model, no hub download, no remote code, no pickle.
    processor = AutoImageProcessor.from_pretrained(model, local_files_only=True, trust_remote_code=False, use_fast=False)
    net = AutoModelForDepthEstimation.from_pretrained(model, local_files_only=True, trust_remote_code=False, use_safetensors=True).eval()
    if getattr(net.config, 'model_type', '') != 'depth_anything' or getattr(net.config, 'depth_estimation_type', '') != 'relative':
        raise ValueError('WRONG_DEPTH_MODEL')
    grid,(sw,sh),source_sha = review_preview(source,max_side)
    w, h = grid.size
    with torch.inference_mode():
        # Inference is bounded to the exact scene grid. The full-resolution
        # source remains represented by its file SHA and native dimensions.
        pred = net(**processor(images=grid,return_tensors='pt')).predicted_depth
        d = torch.nn.functional.interpolate(pred[:,None], size=(h,w), mode='bicubic', align_corners=False)[0,0].cpu().numpy()
    scene=scene_from_depth(np.asarray(grid),d,dict(fx=focal_px*w/sw,fy=focal_px*h/sh,cx=(w-1)/2,cy=(h-1)/2),source_sha,model_sha)
    scene['sourceSize']=[sw,sh]  # native oriented raster; never infer from preview aspect
    return bind_reconstruction_lineage(scene,source,original,technical_master,lineage)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',required=True); p.add_argument('--model-dir',required=True)
    p.add_argument('--output',required=True); p.add_argument('--max-side',type=int,default=128)
    p.add_argument('--focal-px',type=float,required=True,help='Estimated focal length in full-resolution oriented source pixels; not a calibration certificate')
    p.add_argument('--original');p.add_argument('--technical-master');p.add_argument('--lineage')
    a = p.parse_args()
    scene = reconstruct(a.source,a.model_dir,a.max_side,a.focal_px,a.original,a.technical_master,a.lineage)
    with open(a.output,'x',encoding='utf-8') as f:
        json.dump(scene,f,separators=(',',':'),allow_nan=False)


