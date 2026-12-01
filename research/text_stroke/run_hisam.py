"""Research adapter for pinned upstream Efficient Hi-SAM-S.
No production imports, automatic downloads, pickle fallback, or external API.
"""
from pathlib import Path
from types import SimpleNamespace
import argparse
import hashlib
import json
import subprocess
import sys
import time
import zipfile

import numpy as np
from PIL import Image
import torch

UPSTREAM = "69009434d4dba5541f228d8f5acb0754c333d417"

def file_hash(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def load_model(repo, checkpoint, expected_sha=None):
    actual=subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip()
    if actual != UPSTREAM:
        raise ValueError("upstream_commit_mismatch")
    if not zipfile.is_zipfile(checkpoint):
        raise ValueError("checkpoint_is_not_torch_zip")
    digest=file_hash(checkpoint)
    if expected_sha and digest != expected_sha.lower():
        raise ValueError("checkpoint_sha256_mismatch")
    # Never switch to unsafe full pickle deserialization.
    raw=torch.load(checkpoint,map_location="cpu",weights_only=True)
    state=raw.get("model",raw) if isinstance(raw,dict) else None
    if not isinstance(state,dict) or not all(isinstance(k,str) and isinstance(v,torch.Tensor) for k,v in state.items()):
        raise ValueError("checkpoint_is_not_tensor_state_dict")
    sys.path.insert(0,str(repo))
    from hi_sam.modeling.build import model_registry
    from hi_sam.modeling.predictor import SamPredictor
    model=model_registry["vit_s"](SimpleNamespace(checkpoint=None,model_type="vit_s",hier_det=False,attn_layers=1,prompt_len=12))
    required=model.state_dict()
    missing=set(required)-set(state)
    extras=set(state)-set(required)
    if missing or any(not k.startswith("hi_decoder.") for k in extras):
        raise ValueError(f"checkpoint_incompatible:missing={len(missing)},unexpected={len(extras)}")
    model.load_state_dict({k:state[k] for k in required},strict=True)
    del raw,state
    model.eval().to("cpu")
    print("HISAM_CHECKPOINT_SHA256",digest,flush=True)
    return SamPredictor(model),digest

def starts(n,patch=512,stride=384):
    last=max(0,n-patch)
    return sorted(set(range(0,last+1,stride))|{last})

def predict(predictor,image):
    h,w=image.shape[:2]
    sums=np.zeros((h,w),np.float32)
    weights=np.zeros((h,w),np.uint16)
    with torch.inference_mode():
        for y in starts(h):
            for x in starts(w):
                crop=np.ascontiguousarray(image[y:y+512,x:x+512])
                predictor.set_image(crop)
                _,hr,_,_=predictor.predict(multimask_output=False,return_logits=True)
                logits=np.asarray(hr)
                if logits.shape != (1,*crop.shape[:2]) or not np.isfinite(logits).all():
                    raise ValueError("model_mask_geometry_mismatch")
                dh,dw=crop.shape[:2]
                sums[y:y+dh,x:x+dw]+=logits[0]
                weights[y:y+dh,x:x+dw]+=1
    if not weights.all():
        raise RuntimeError("uncovered_model_tile")
    return ((sums/weights)>predictor.model.mask_threshold).astype(np.uint8)*255

def main(args):
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    started=time.monotonic()
    predictor,digest=load_model(args.repo.resolve(),args.checkpoint.resolve(),args.sha256)
    print("HISAM_INIT_SECONDS",round(time.monotonic()-started,3),flush=True)
    manifest=json.loads(args.manifest.read_text())
    args.output.mkdir(parents=True,exist_ok=True)
    records=[]
    for rec in manifest["records"]:
        path=args.manifest.parent/rec["source"]
        if file_hash(path)!=rec["source_sha256"]:
            raise ValueError("source_hash_mismatch")
        with Image.open(path) as im:
            if im.size!=(rec["width"],rec["height"]):
                raise ValueError("source_geometry_mismatch")
            if im.width*im.height>8_000_000:
                raise ValueError("research_resource_limit")
            image=np.asarray(im.convert("RGB"))
        started=time.monotonic()
        mask=predict(predictor,image)
        Image.fromarray(mask).save(args.output/(rec["id"]+".png"))
        elapsed=round(time.monotonic()-started,3)
        records.append(dict(id=rec["id"],seconds=elapsed))
        print(rec["id"],"hisam_seconds",elapsed,flush=True)
    (args.output/"model_run.json").write_text(json.dumps(dict(model="Efficient Hi-SAM-S",upstream=UPSTREAM,checkpoint_sha256=digest,checkpoint_vendor_hash_verified=bool(args.sha256),records=records),indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--repo",type=Path,required=True)
    p.add_argument("--checkpoint",type=Path,required=True)
    p.add_argument("--sha256")
    p.add_argument("--manifest",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    main(p.parse_args())
