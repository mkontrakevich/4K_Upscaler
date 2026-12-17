"""Private container-side no-generation technical raster service.

The caller is the Cloudflare Worker container stub, not a browser endpoint.
New editorial jobs cannot invoke the existing paid /jobs/{id}/start pipeline.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from urllib.parse import unquote

ROOT=Path(os.environ.get("MG4K_EDITORIAL_TECH_ROOT","/tmp/mg4k-editorial-tech")).resolve()
ROOT.mkdir(parents=True,exist_ok=True)
ID=re.compile(r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$",re.I)
SHA=re.compile(r"^[0-9a-f]{64}$",re.I)
STATES={}
PREVIEWS={}
MUTEX=threading.RLock()
PROCESS_SLOT=threading.Lock()
MAX_SOURCE=90*1024*1024
MAX_PARENT_TIFF=480_000_000+1024*1024

def _path(job_id: str)->Path:
    return ROOT/job_id

def _status(job_id: str)->dict:
    with MUTEX:
        state=dict(STATES.get(job_id) or {})
    if state.get("status")=="PROCESSING" and state.get("stage")=="technical_master":
        try:
            marker=json.loads((_path(job_id)/"progress.json").read_text(encoding="utf-8"))
            if marker.get("job_id")==job_id and isinstance(marker.get("progress"),int) and 20<=marker["progress"]<=90:
                state.update(stage=marker["stage"],progress=marker["progress"])
        except (OSError,ValueError,KeyError):
            pass
    return state

def _set(job_id: str,**values)->None:
    with MUTEX:
        current=STATES.setdefault(job_id,{"job_id":job_id})
        current.update(values)

def _start_worker(job_id: str,filename: str,expected_sha: str)->None:
    try:
        _set(job_id,status="PROCESSING",stage="waiting_for_processing_slot",progress=5)
        with PROCESS_SLOT:
            _set(job_id,status="PROCESSING",stage="technical_master",progress=20)
            jobdir=_path(job_id)
            source=jobdir/"source"
            if not source.is_file():raise ValueError("source_missing")
            digest=hashlib.sha256()
            with source.open("rb") as f:
                for block in iter(lambda:f.read(1024*1024),b""):digest.update(block)
            if digest.hexdigest()!=expected_sha:raise ValueError("source_sha256_mismatch")
            correction_path=jobdir/"correction-plan.json"
            plan=json.loads(correction_path.read_text(encoding="utf-8")) if correction_path.exists() else {}
            parent_photo=plan.get("photometric_policy")=="EXPLICIT_PARENT_MASTER_V2"
            original_sha=plan.get("original_source_sha256") if parent_photo else expected_sha
            if not SHA.fullmatch(str(original_sha or "")):raise ValueError("original_source_sha256_invalid")
            script=Path(__file__).resolve().parent/"scripts"/"editorial_raster_technical_master.py"
            cmd=[sys.executable,str(script),"--input",str(source),"--out",str(jobdir/"technical"),
                 "--job-id",job_id,"--source-sha256",original_sha,"--progress-path",str(jobdir/"progress.json")]
            correction_path=jobdir/"correction-plan.json"
            if correction_path.exists():
                cmd+=["--correction-plan",str(correction_path)]
            semantic_path=jobdir/"scene-intelligence.json"
            if semantic_path.exists() and not correction_path.exists():
                cmd+=["--scene-intelligence",str(semantic_path)]
            history_path=jobdir/"geometry-history.json"
            if history_path.exists() and not correction_path.exists():
                cmd+=["--geometry-history",str(history_path)]
            outcome=subprocess.run(cmd,capture_output=True,text=True,timeout=900,check=False)
            if outcome.returncode!=0:
                reason=outcome.stderr[-1200:]
                if "CORRECTION_HOLD:" in reason:
                    raise ValueError("CORRECTION_HOLD:"+reason.split("CORRECTION_HOLD:")[-1].splitlines()[0][:180])
                raise RuntimeError("technical_script_failed:exit="+str(outcome.returncode)+":"+reason)
            qa=json.loads((jobdir/"technical"/"qa.json").read_text(encoding="utf-8"))
            if qa.get("technical_status")!="TECHNICAL_QA_PASS" or qa.get("HDR_applied") is not False or qa.get("master_bit_depth")!=16:
                raise RuntimeError("technical_qa_failed")
            if qa.get("job_id")!=job_id or qa.get("source_sha256")!=original_sha or (parent_photo and qa.get("parent_input_sha256")!=expected_sha):
                raise RuntimeError("technical_lineage_failed")
            if correction_path.exists():
                p=json.loads(correction_path.read_text(encoding="utf-8"))
                proof=qa.get("correction")
                if qa.get("correction_status")!="APPLIED" or proof is None or (
                   proof.get("parent_job_id")!=p.get("parent_job_id") or
                   proof.get("parent_master_sha256")!=p.get("parent_master_sha256") or
                   proof.get("remarks_sha256")!=p.get("remarks_sha256") or
                   proof.get("HDR_applied") is not False or
                   proof.get("geometry_transform")!=p.get("geometry_transform") or
                   proof.get("generative_processing") is not False or
                   not isinstance(proof.get("operations"),list) or
                   not proof["operations"]):
                    raise RuntimeError("corrected_master_provenance_HOLD")
            _set(job_id,status="READY",stage="technical_qa_ready",progress=100,
                 master_sha256=qa["master_sha256"],master_bytes=qa["master_bytes"])
    except Exception as error:
        msg=str(error)[-1600:]
        hold="CORRECTION_HOLD:" in msg
        _set(job_id,status="HOLD" if hold else "FAILED",
            stage="correction_hold" if hold else "technical_failed",
            progress=None,error=msg)

def _preview_worker(job_id: str, expected_sha: str)->None:
    """RAW-only camera thumbnail; NEVER invokes technical_master or auto geometry."""
    try:
        source=_path(job_id)/"preview-source"
        if not source.is_file():
            raise ValueError("preview_source_missing")
        checksum=hashlib.sha256()
        with source.open("rb") as verify_file:
            while True:
                chunk=verify_file.read(1024*1024)
                if not chunk:break
                checksum.update(chunk)
        if checksum.hexdigest()!=expected_sha:
            raise ValueError("preview_source_sha256_mismatch")
        import cv2
        import numpy as np
        import rawpy
        # RAW preview and technical development share a bounded processing slot;
        # no simultaneous full-resolution LibRaw allocations on the same container.
        with PROCESS_SLOT:
            with rawpy.imread(str(source)) as raw:
                image=None
                try:
                    thumb=raw.extract_thumb()
                    if thumb.format==rawpy.ThumbFormat.JPEG:
                        image=cv2.imdecode(np.frombuffer(thumb.data,dtype=np.uint8),cv2.IMREAD_COLOR)
                    else:
                        image=cv2.cvtColor(thumb.data,cv2.COLOR_RGB2BGR)
                except Exception:
                    image=None
                if (image is None or image.ndim!=3 or image.shape[2]!=3 or
                    min(image.shape[:2])<80):
                    # Missing, unreadable or very small camera thumbnail:
                    # develop a reduced RAW preview only, not a Tech Master.
                    image=cv2.cvtColor(raw.postprocess(
                        half_size=True,use_camera_wb=True,no_auto_bright=True,
                        output_bps=8,output_color=rawpy.ColorSpace.sRGB
                    ),cv2.COLOR_RGB2BGR)
        if image is None or image.ndim!=3 or image.shape[2]!=3:
            raise ValueError("RAW_preview_decode_failed")
        h,w=image.shape[:2]
        if h<80 or w<80:
            raise ValueError("RAW_preview_too_small")
        if max(h,w)>1600:
            ratio=1600/max(h,w)
            image=cv2.resize(image,(max(1,round(w*ratio)),max(1,round(h*ratio))),
                             interpolation=cv2.INTER_AREA)
        ok,encoded=cv2.imencode(".jpg",image,[cv2.IMWRITE_JPEG_QUALITY,92])
        if not ok or encoded.nbytes<10000:
            raise ValueError("RAW_preview_encode_failed")
        output=_path(job_id)/"source-preview.jpg"
        data=encoded.tobytes()
        output.write_bytes(data)
        with MUTEX:
            PREVIEWS[job_id]={
                "job_id":job_id,"source_sha256":expected_sha,
                "status":"READY","stage":"source_preview_ready",
                "preview_sha256":hashlib.sha256(data).hexdigest(),
                "preview_bytes":len(data),"preview_kind":"RAW_CAMERA_THUMBNAIL_NOT_TECH_MASTER",
                "HDR_applied":False,"generation_started":False
            }
    except Exception as error:
        with MUTEX:
            PREVIEWS[job_id]={
                "job_id":job_id,"source_sha256":expected_sha,
                "status":"FAILED","stage":"source_preview_failed",
                "error":str(error)[-300:],"generation_started":False
            }


def _json(handler,status: int,body: dict)->None:
    data=json.dumps(body,ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("content-type","application/json; charset=utf-8")
    handler.send_header("cache-control","no-store")
    handler.send_header("content-length",str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)

def _send_file(handler,path:Path,content_type:str)->None:
    if not path.is_file():
        return _json(handler,404,{"error":"technical_artifact_missing"})
    handler.send_response(200)
    handler.send_header("content-type",content_type)
    handler.send_header("content-length",str(path.stat().st_size))
    handler.send_header("cache-control","no-store")
    handler.end_headers()
    with path.open("rb") as fh:
        shutil.copyfileobj(fh,handler.wfile,length=1024*1024)

CANVAS={}
def _canvas_worker(run_id,plan):
    try:
        from scripts.editorial_canvas_fill import complete
        with PROCESS_SLOT:
            with MUTEX:CANVAS[run_id].update(status="PROCESSING",stage="masked_composition",progress=65)
            root=_path(run_id)/"canvas"
            def report(stage,progress):
                with MUTEX:CANVAS[run_id].update(stage=stage,progress=progress)
            proof=complete(root/"master",root/"donor",plan,root/"output",progress=report)
            with MUTEX:CANVAS[run_id].update(status="READY",proof=proof)
    except Exception as e:
        with MUTEX:CANVAS[run_id].update(status="HOLD",error=str(e)[:300])

def _canvas_route(handler,method,run_id,action):
    folder=_path(run_id)/"canvas"
    with MUTEX:state=dict(CANVAS.get(run_id) or {})
    if method=="GET":
        if action=="canvas-status":
            _json(handler,200,state or {"status":"NOT_FOUND"});return True
        if action=="canvas-reference":
            if state.get("status")!="MASTER_READY" or not state.get("preflight",{}).get("reference"):
                _json(handler,409,{"error":"canvas_reference_not_ready"});return True
            _send_file(handler,folder/"reference.jpg","image/jpeg");return True
        if action=="canvas-object-reference":
            if state.get("status")!="MASTER_READY" or not state.get("object_mask"):
                _json(handler,409,{"error":"canvas_object_mask_not_ready"});return True
            _send_file(handler,folder/"object-mask-reference.png","image/png");return True
        names={"canvas-result":("filled16.tif","image/tiff"),"canvas-preview":("preview.jpg","image/jpeg")}
        if action not in names or state.get("status")!="READY":
            _json(handler,409,{"error":"canvas_output_not_ready"});return True
        name,mime=names[action];_send_file(handler,folder/"output"/name,mime);return True
    if method=="POST" and action=="canvas-object-mask":
        try:
            if state.get("status")!="MASTER_READY":raise ValueError("canvas_master_not_ready")
            length=int(handler.headers.get("content-length") or handler.headers.get("x-mg4k-source-size") or 0)
            if not 2<=length<=262144:raise ValueError("canvas_object_manifest_size")
            raw=handler.rfile.read(length)
            if len(raw)!=length or hashlib.sha256(raw).hexdigest()!=handler.headers.get("x-source-sha256"):raise ValueError("canvas_object_manifest_hash")
            manifest=json.loads(raw)
            plan=json.loads((folder/"plan.json").read_text())
            from scripts.editorial_canvas_fill import prepare_object_mask,OBJECT_POLICY
            if plan.get("object_policy")!=OBJECT_POLICY:raise ValueError("canvas_object_policy_required")
            if manifest.get("reference_sha256")!=state.get("preflight",{}).get("reference",{}).get("sha256"):raise ValueError("CANVAS_OBJECT_REFERENCE_MISMATCH")
            with PROCESS_SLOT:
                receipt=prepare_object_mask(folder/"master",plan,manifest,folder)
            plan["object_mask_receipt"]=receipt
            plan["object_mask_path"]=str(folder/"object-mask.png")
            (folder/"plan.json").write_text(json.dumps(plan))
            with MUTEX:CANVAS[run_id].update(object_mask=receipt)
            _json(handler,200,receipt)
        except Exception as e:
            _json(handler,409,{"error":str(e)[:300]})
        return True
    if method!="POST" or action not in ("canvas-master","canvas-donor"):
        _json(handler,405,{"error":"canvas_action_not_allowed"});return True
    try:
        length=int(handler.headers.get("content-length") or handler.headers.get("x-mg4k-source-size") or 0)
        expected=str(handler.headers.get("x-source-sha256") or "")
        if not SHA.fullmatch(expected) or not 1000<=length<=(MAX_PARENT_TIFF if action=="canvas-master" else 32*1024*1024):
            raise ValueError("canvas_input_contract_invalid")
        if action=="canvas-master":
            header=handler.headers.get("x-canvas-plan") or ""
            if len(header)>4096:raise ValueError("canvas_plan_too_large")
            plan=json.loads(unquote(header))
            if plan.get("master_sha256")!=expected or plan.get("master_bytes")!=length:
                raise ValueError("canvas_master_identity_mismatch")
        else:
            if state.get("status")!="MASTER_READY":raise ValueError("canvas_master_not_ready")
            plan=json.loads((folder/"plan.json").read_text())
            grid_policy=handler.headers.get("x-canvas-donor-grid","LEGACY_STRETCH")
            if grid_policy not in ("LEGACY_STRETCH","ASPECT_RATIO_LOCK_V2"):raise ValueError("canvas_donor_grid_policy_unknown")
            plan["donor_grid_policy"]=grid_policy
            if plan.get("object_policy") and (not state.get("object_mask") or handler.headers.get("x-canvas-object-mask-sha")!=state["object_mask"]["mask_sha256"]):raise ValueError("CANVAS_OBJECT_MASK_REQUIRED")
        folder.mkdir(parents=True,exist_ok=True)
        dst=folder/("master" if action=="canvas-master" else "donor")
        with MUTEX:
            existing=CANVAS.get(run_id) or {}
            if action=="canvas-master" and existing.get("status") in ("MASTER_READY","QUEUED","PROCESSING","READY"):
                if existing.get("master_sha256")!=expected:raise ValueError("canvas_master_conflict")
                _json(handler,200,existing);return True
            if action=="canvas-donor" and existing.get("status")!="MASTER_READY":
                raise ValueError("canvas_donor_conflict")
            CANVAS[run_id]={"status":"RECEIVING","master_sha256":plan["master_sha256"]}
        digest=hashlib.sha256();remaining=length
        with dst.open("wb") as f:
            while remaining:
                b=handler.rfile.read(min(1024*1024,remaining))
                if not b:break
                f.write(b);digest.update(b);remaining-=len(b)
        if remaining or digest.hexdigest()!=expected:raise ValueError("canvas_input_hash_mismatch")
        if action=="canvas-master":
            from scripts.editorial_canvas_fill import preflight,prepare_reference
            with PROCESS_SLOT:
                verified=preflight(dst,plan)
                verified["reference"]=prepare_reference(dst,plan,folder/"reference.jpg")
            (folder/"plan.json").write_text(json.dumps(plan))
            with MUTEX:CANVAS[run_id].update(status="MASTER_READY",preflight=verified)
        else:
            with MUTEX:CANVAS[run_id].update(status="QUEUED")
            threading.Thread(target=_canvas_worker,args=(run_id,plan),daemon=True,name="canvas-"+run_id[:8]).start()
        _json(handler,202,{"status":"MASTER_READY" if action=="canvas-master" else "QUEUED"})
    except Exception as e:
        _json(handler,409,{"error":str(e)[:300]})
    return True

def route(handler,method:str)->bool:
    parts=handler.path.strip("/").split("/")
    if len(parts)!=4 or parts[:2]!=["editorial-tech","jobs"]:
        return False
    _,_,job_id,action=parts
    if not ID.fullmatch(job_id):
        _json(handler,400,{"error":"invalid_editorial_job"})
        return True
    if action.startswith("canvas-"):
        return _canvas_route(handler,method,job_id,action)
    if method=="GET":
        if action=="preview-status":
            with MUTEX:
                v=dict(PREVIEWS.get(job_id) or {})
            _json(handler,200,v or {"status":"NOT_FOUND","job_id":job_id})
            return True
        if action=="preview-image":
            with MUTEX:
                v=dict(PREVIEWS.get(job_id) or {})
            if v.get("status")!="READY":
                _json(handler,409,{"error":"source_preview_not_ready"})
            else:
                _send_file(handler,_path(job_id)/"source-preview.jpg","image/jpeg")
            return True
        state=_status(job_id)
        if action=="status":
            _json(handler,200,state if state else {"status":"NOT_FOUND","job_id":job_id})
            return True
        if re.fullmatch(r"stage-(optics|geometry|photometry)(-meta)?",action):
            stage=action.removesuffix("-meta")
            metadata=action.endswith("-meta")
            _send_file(handler,_path(job_id)/"technical"/(stage+(".json" if metadata else ".jpg")),
                       "application/json" if metadata else "image/jpeg")
            return True
        if state.get("status") in ("READY","FAILED","HOLD"):
            if action=="geometry-experience-checkpoint":
                _send_file(handler,_path(job_id)/"technical"/"geometry-experience-checkpoint.json","application/json")
                return True
            if re.fullmatch(r"geometry-attempt-[0-3]",action):
                _send_file(handler,_path(job_id)/"technical"/(action+".jpg"),"image/jpeg")
                return True
        if state.get("status")!="READY":
            _json(handler,409,{"error":"technical_master_not_ready"})
            return True
        files={"master":("master16.tif","image/tiff"),"qa":("qa.json","application/json"),
               "preview":("fullres-preview.jpg","image/jpeg"),
               "source-preview":("source-preview.jpg","image/jpeg")}
        if action not in files:
            _json(handler,404,{"error":"editorial_action_not_found"})
            return True
        name,mime=files[action]
        _send_file(handler,_path(job_id)/"technical"/name,mime)
        return True
    if method!="POST" or action not in ("start","preview-start"):
        _json(handler,405,{"error":"method_not_allowed"})
        return True
    if action=="preview-start":
        length=int(handler.headers.get("content-length") or handler.headers.get("x-mg4k-source-size") or 0)
        source_sha=str(handler.headers.get("x-source-sha256") or "").lower()
        if not SHA.fullmatch(source_sha) or length<10000 or length>MAX_SOURCE:
            _json(handler,400,{"error":"invalid_preview_source_integrity_or_length"})
            return True
        # A retry after an interrupted stream must never attach to a stale
        # UPLOADING record. Each receive has its own file and ownership token.
        attempt=uuid.uuid4().hex
        with MUTEX:
            existing=PREVIEWS.get(job_id)
            if existing and existing.get("source_sha256")!=source_sha:
                _json(handler,409,{"error":"preview_source_conflict"});return True
            if existing and existing.get("status") in ("QUEUED","PROCESSING","READY"):
                _json(handler,200,dict(existing));return True
            PREVIEWS[job_id]={"job_id":job_id,"source_sha256":source_sha,
                              "status":"UPLOADING","stage":"preview_source_receive","receive_attempt":attempt}
        folder=_path(job_id);folder.mkdir(parents=True,exist_ok=True)
        source_path=folder/"preview-source"
        pending=folder/("preview-source."+attempt+".part")
        digest=hashlib.sha256();received=0
        try:
            with pending.open("wb") as out:
                while received<length:
                    chunk=handler.rfile.read(min(1024*1024,length-received))
                    if not chunk:break
                    out.write(chunk);digest.update(chunk);received+=len(chunk)
            if received!=length or digest.hexdigest()!=source_sha:
                raise ValueError("preview_source_sha256_mismatch")
            with MUTEX:
                if PREVIEWS.get(job_id,{}).get("receive_attempt")!=attempt:
                    _json(handler,409,{"error":"preview_receive_superseded"});return True
                pending.replace(source_path)
                PREVIEWS[job_id].update(status="QUEUED",stage="preview_only_queued")
        except Exception as error:
            with MUTEX:
                if PREVIEWS.get(job_id,{}).get("receive_attempt")==attempt:
                    PREVIEWS[job_id].update(status="FAILED",stage="preview_receive_failed",error=str(error)[:200])
            _json(handler,409,{"error":"preview_source_transfer_failed"});return True
        finally:
            pending.unlink(missing_ok=True)
        threading.Thread(target=_preview_worker,args=(job_id,source_sha),daemon=True,
                         name="editorial-preview-"+job_id[:8]).start()
        _json(handler,202,dict(PREVIEWS[job_id]))
        return True
    plan_header=str(handler.headers.get("x-mg4k-correction-plan") or "")
    if len(plan_header)>4096:
        _json(handler,400,{"error":"correction_plan_header_too_large"})
        return True
    try:
        plan=json.loads(unquote(plan_header)) if plan_header else None
    except (ValueError, TypeError):
        _json(handler,400,{"error":"invalid_correction_plan_json"})
        return True
    if plan is not None and (not isinstance(plan,dict) or
        plan.get("type") not in ("DETERMINISTIC_TECH_REWORK","GEOMETRY_FACADE_QUAD_V1") or
        plan.get("HDR_allowed") is not False or
        plan.get("geometry_transform")!=(
            "CONTROLLED_PROJECTIVE_WARP" if plan.get("type")=="GEOMETRY_FACADE_QUAD_V1" else "IDENTITY")):
        _json(handler,400,{"error":"unapproved_correction_profile"})
        return True
    length=int(handler.headers.get("content-length") or handler.headers.get("x-mg4k-source-size") or 0)
    source_sha=str(handler.headers.get("x-source-sha256") or "").lower()
    scene_header=str(handler.headers.get("x-mg4k-scene-intelligence") or "")
    if len(scene_header)>4096:
        _json(handler,400,{"error":"scene_header_too_large"});return True
    try: semantic=json.loads(unquote(scene_header)) if scene_header else None
    except (ValueError,TypeError):
        _json(handler,400,{"error":"invalid_scene_intelligence"});return True
    if semantic is not None and (not isinstance(semantic,dict) or semantic.get("source_sha256")!=source_sha or semantic.get("status")!="READY" or plan is not None):
        _json(handler,400,{"error":"scene_lineage_invalid"});return True
    history_header=str(handler.headers.get("x-mg4k-geometry-history") or "")
    if len(history_header)>2048:
        _json(handler,400,{"error":"geometry_history_header_too_large"});return True
    try: history=json.loads(unquote(history_header)) if history_header else None
    except (ValueError,TypeError):
        _json(handler,400,{"error":"invalid_geometry_history"});return True
    if history is not None and (not isinstance(history,dict) or history.get("source_sha256")!=source_sha or plan is not None or not ID.fullmatch(str(history.get("job_id") or "")) or not SHA.fullmatch(str(history.get("optics_proof_sha256") or "")) or history.get("profile") not in ("SHADOW_DETAIL","LONG_STRUCTURAL_LINES")):
        _json(handler,400,{"error":"geometry_history_lineage_invalid"});return True
    parent_photo=bool(plan and plan.get("photometric_policy")=="EXPLICIT_PARENT_MASTER_V2")
    if parent_photo and (plan.get("type")!="DETERMINISTIC_TECH_REWORK" or source_sha!=plan.get("parent_master_sha256") or length!=plan.get("parent_master_bytes") or not SHA.fullmatch(str(plan.get("original_source_sha256") or "")) or handler.headers.get("content-type")!="image/tiff"):
        _json(handler,400,{"error":"parent_master_input_contract_invalid"})
        return True
    if not SHA.fullmatch(source_sha) or length<10000 or length>(MAX_PARENT_TIFF if parent_photo else MAX_SOURCE):
        _json(handler,400,{"error":"invalid_source_integrity_or_length"})
        return True
    with MUTEX:
        existing=STATES.get(job_id)
        if existing:
            if existing.get("source_sha256")!=source_sha or existing.get("source_bytes")!=length:
                _json(handler,409,{"error":"job_id_source_conflict"})
            else:
                _json(handler,200,dict(existing))
            return True
        STATES[job_id]={"job_id":job_id,"source_sha256":source_sha,"source_bytes":length,
                        "status":"UPLOADING","stage":"source_receive","progress":0}
    folder=_path(job_id);folder.mkdir(parents=True,exist_ok=True)
    source_path=folder/"source"
    digest=hashlib.sha256()
    received=0
    with source_path.open("wb") as out:
        while received<length:
            chunk=handler.rfile.read(min(1024*1024,length-received))
            if not chunk:
                break
            out.write(chunk);digest.update(chunk);received+=len(chunk)
    if received!=length or digest.hexdigest()!=source_sha:
        try: source_path.unlink(missing_ok=True)
        except Exception: pass
        _set(job_id,status="FAILED",error="source_sha256_mismatch")
        _json(handler,409,{"error":"source_sha256_mismatch"})
        return True
    if plan is not None:
        (folder/"correction-plan.json").write_text(json.dumps(plan,sort_keys=True),encoding="utf-8")
    if semantic is not None:
        (folder/"scene-intelligence.json").write_text(json.dumps(semantic,sort_keys=True),encoding="utf-8")
    if history is not None:
        (folder/"geometry-history.json").write_text(json.dumps(history,sort_keys=True),encoding="utf-8")
    name=Path(unquote(handler.headers.get("x-source-filename") or "source.jpg")).name
    _set(job_id,status="QUEUED",stage="queued",progress=0,filename=name)
    threading.Thread(target=_start_worker,args=(job_id,name,source_sha),daemon=True,
                     name="editorial-tech-"+job_id[:8]).start()
    _json(handler,202,_status(job_id))
    return True
