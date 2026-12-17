#!/usr/bin/env python3
"""Neutral TECH master for raster and camera RAW upload jobs. NO HDR / NO GEN.

Raster inputs (JPG/PNG/WebP) keep the existing deterministic path.
Camera RAW inputs (ARW/DNG/NEF/CR2 and other LibRaw-supported files) are
developed through rawpy/LibRaw into a genuine 16-bit RGB technical master.

This does not alter the immutable historical DSC09818 V10 reference pipeline.
8-bit raster sources still yield a 16-bit TIFF container, not invented sensor precision.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

import cv2
import numpy as np
import tifffile

UUID = re.compile(r"^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$", re.I)
cv2.setNumThreads(2)


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for part in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def prepare(source: Path, out: Path, job_id: str, expected_sha: str, correction_plan: Path | None = None, progress_path: Path | None = None, scene_intelligence: Path | None = None, geometry_history: Path | None = None) -> dict:
    def report(stage, percent):
        if progress_path is not None:
            tmp = progress_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"job_id":job_id,"stage":stage,"progress":percent}),encoding="utf-8")
            tmp.replace(progress_path)
    if not UUID.fullmatch(job_id):
        raise ValueError("invalid_job_id")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha, re.I):
        raise ValueError("invalid_source_sha")
    if not source.is_file() or source.stat().st_size < 10000:
        raise ValueError("source_missing_or_too_small")
    payload = json.loads(correction_plan.read_text(encoding="utf-8")) if correction_plan is not None else None
    parent_photo = bool(payload and payload.get("photometric_policy")=="EXPLICIT_PARENT_MASTER_V2")
    if parent_photo:
        from editorial_deterministic_correction import validate, CorrectionHold
        validate(payload)
        context=payload.get("parent_context") or {}
        if payload.get("original_source_sha256")!=expected_sha.lower() or sha(source)!=payload.get("parent_master_sha256") or source.stat().st_size!=payload.get("parent_master_bytes"):
            raise CorrectionHold("parent_master_integrity_mismatch")
        return prepare_parent_photo(source,out,job_id,expected_sha,payload,report)
    if sha(source) != expected_sha.lower():
        raise ValueError("source_sha256_mismatch")
    report("source_decode", 25)
    encoded = np.fromfile(source, dtype=np.uint8)
    raster = cv2.imdecode(encoded, cv2.IMREAD_UNCHANGED)
    source_kind = "RASTER"
    raw_decoder = None
    raw_camera_wb = None
    raw_visible_shape = None
    raw_alpha = False

    if raster is not None and raster.ndim in (2, 3):
        if raster.dtype not in (np.uint8, np.uint16):
            raise ValueError("unsupported_source_precision")
        if raster.ndim == 2:
            rgb = np.repeat(raster[:, :, None], 3, axis=2)
        elif raster.shape[2] == 3:
            rgb = raster[:, :, ::-1].copy()
        elif raster.shape[2] == 4:
            # Accept RGBA only if every pixel is fully opaque. No matting or
            # transparent-pixel color changes are permitted in a source master.
            fully_opaque = np.all(raster[:, :, 3] == np.iinfo(raster.dtype).max)
            if not fully_opaque:
                raise ValueError("non_opaque_alpha_requires_explicit_matte_and_QA")
            raw_alpha = True
            rgb = raster[:, :, 2::-1].copy()
        else:
            raise ValueError("unsupported_image_channels")
        signal_bits = 16 if rgb.dtype == np.uint16 else 8
        # No HDR, virtual exposures, tone recovery, resampling or new details.
        rgb16 = rgb if signal_bits == 16 else rgb.astype(np.uint16) * np.uint16(257)
    else:
        # RAW path: one deterministic LibRaw development, camera WB, no auto
        # brightness, no exposure fusion and no virtual exposures.
        try:
            import rawpy
            with rawpy.imread(str(source)) as camera_raw:
                raw_visible_shape = [
                    int(camera_raw.sizes.raw_height),
                    int(camera_raw.sizes.raw_width),
                ]
                raw_camera_wb = [float(x) for x in camera_raw.camera_whitebalance]
                rgb16 = camera_raw.postprocess(
                    use_camera_wb=True,
                    no_auto_bright=True,
                    output_bps=16,
                    gamma=(1, 1),
                    highlight_mode=rawpy.HighlightMode.Blend,
                    output_color=rawpy.ColorSpace.sRGB,
                )
        except Exception as error:
            raise ValueError("unsupported_raster_or_RAW:" + type(error).__name__) from error
        if rgb16 is None or rgb16.dtype != np.uint16 or rgb16.ndim != 3 or rgb16.shape[2] != 3:
            raise ValueError("RAW_decode_invalid")
        source_kind = "CAMERA_RAW"
        raw_decoder = "rawpy-0.28.0/LibRaw"
        signal_bits = 16
        rgb = rgb16

    height, width = rgb16.shape[:2]
    if width < 320 or height < 320 or width * height > 80_000_000:
        raise ValueError("invalid_source_dimensions")
    source_preview_rgb16 = rgb16.copy() if source_kind == "CAMERA_RAW" else None
    from editorial_source_metadata import extract_source_metadata
    source_metadata = extract_source_metadata(source, source_kind)
    payload = json.loads(correction_plan.read_text(encoding="utf-8")) if correction_plan is not None else None
    automatic_front = bool(payload and payload.get("type") == "GEOMETRY_FACADE_QUAD_V1" and payload.get("anchor_mode") == "AUTO_FRONT")
    correction = None
    auto_optics = None
    auto_geometry = None
    auto_perspective = None
    auto_photometry = None
    adaptive_geometry = None
    geometry_experience = None

    # Initial TECH MASTER is an active technical-development pipeline:
    # verified optics -> neutral exposure/color -> camera geometry.
    # Every risky stage can HOLD independently without blocking safe stages.
    if correction_plan is None or automatic_front:
        report("optics_correction", 35)
        try:
            from editorial_auto_optics import apply as auto_optics_apply
            rgb16, auto_optics = auto_optics_apply(rgb16, source, source_kind, source_metadata, preserve_extent=True)
        except Exception as error:
            auto_optics = {
                "schema":1, "engine":"AUTO_PROFILED_OPTICS_V1", "status":"HOLD",
                "reason":"OPTICS_ENGINE_FAILED_" + type(error).__name__,
                "HDR_applied":False, "generative_processing":False,
                "human_visual_QA":"PENDING"
            }

    # Persist actual pixel checkpoints before entering the next stage.
    # Atomic manifests bind each display preview to the original and the job.
    stage_display_white=None
    def stage_preview(stage, pixels, evidence):
        nonlocal stage_display_white
        try:
            out.mkdir(parents=True, exist_ok=True)
            h,w=pixels.shape[:2]
            scale=min(1.,1800/max(h,w))
            view=cv2.resize(pixels,(max(1,round(w*scale)),max(1,round(h*scale))),interpolation=cv2.INTER_AREA)
            f=view.astype(np.float32)/65535.
            if source_kind=="CAMERA_RAW":
                if stage_display_white is None:
                    src=source_preview_rgb16 if source_preview_rgb16 is not None else pixels
                    sh,sw=src.shape[:2]
                    sample=cv2.resize(src,(max(1,round(sw*min(1.,600/max(sh,sw)))),max(1,round(sh*min(1.,600/max(sh,sw))))),interpolation=cv2.INTER_AREA).astype(np.float32)/65535.
                    samples=sample[sample>0]
                    stage_display_white=max(float(np.percentile(samples,99.5)) if samples.size else 1.,1/65535)
                f=np.power(np.clip(f/stage_display_white*.96,0,1),1/2.2)
            ok,buf=cv2.imencode(".jpg",np.uint8(np.rint(np.clip(f,0,1)*255))[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,90])
            if not ok: return
            data=buf.tobytes()
            if len(data)>8*1024*1024: return
            import hashlib
            name="stage-"+stage
            img=out/(name+".jpg")
            tmp=img.with_suffix(".tmp");tmp.write_bytes(data);tmp.replace(img)
            meta={"policy":"TECH_STAGE_PREVIEW_V1","job_id":job_id,"source_sha256":expected_sha.lower(),
                  "stage":stage,"sha256":hashlib.sha256(data).hexdigest(),"bytes":len(data),
                  "operation_status":(evidence or {}).get("status","UNVERIFIED"),"preview_only":True}
            target=out/(name+".json")
            tmp=target.with_suffix(".tmp");tmp.write_text(json.dumps(meta),encoding="utf-8");tmp.replace(target)
        except Exception:
            pass

    if correction_plan is None or automatic_front:
        stage_preview("optics",rgb16,auto_optics)
    # Preliminary scene evidence informs conservative photometry; geometry is remeasured after it.
    try:
        from editorial_auto_perspective_analysis import analyze
        scene_analysis = analyze(rgb16)
    except Exception as error:
        scene_analysis = {
            "schema":1, "engine":"AUTO_SCENE_GEOMETRY_ANALYSIS_V1",
            "status":"HOLD", "pixels_corrected":False,
            "automatic_correction_applied":False,
            "hold_reason":"ANALYSIS_FAILED_" + type(error).__name__,
            "next_stage":"MANUAL_DIAGNOSTIC_ONLY"
        }

    semantic_advice=None
    if scene_intelligence is not None and correction_plan is None:
        from editorial_scene_intelligence import scene_advice
        semantic_advice=scene_advice(json.loads(scene_intelligence.read_text(encoding="utf-8")),expected_sha.lower())
        orientation=1
        try:
            from PIL import Image
            with Image.open(source) as im:orientation=int(im.getexif().get(274,1))
        except Exception:orientation=0
        if semantic_advice and semantic_advice.get("mode")=="MAIN_PLANE" and (orientation!=1 or (auto_optics or {}).get("distortion",{}).get("status")=="APPLIED"):
            # The source ROI is no longer an exact coordinate system after lens remap.
            # Do not silently use the wrong plane.
            semantic_advice={**semantic_advice,"roi_unmapped":True}
        scene_analysis["semantic_advice"]=semantic_advice
        scene_analysis["semantic_input_sha256"]=expected_sha.lower()
        scene_analysis["semantic_policy"]="GEOMETRY_INTELLIGENCE_V2"
    if correction_plan is None or automatic_front:
        report("photometric_correction", 40)
        try:
            from editorial_auto_photometry import apply as auto_photo
            # No generated padding exists yet: measure real pixels only.
            rgb16, auto_photometry = auto_photo(rgb16, source_kind, scene=semantic_advice, valid_mask=None, geometry_evidence=scene_analysis)
        except Exception as error:
            auto_photometry = {
                "schema":1, "engine":"AUTO_NEUTRAL_PHOTOMETRY_V1", "status":"HOLD",
                "reason":"PHOTOMETRY_ENGINE_FAILED_" + type(error).__name__,
                "HDR_applied":False, "local_tone_mapping":False,
                "generative_processing":False, "human_visual_QA":"PENDING"
            }
        stage_preview("photometry",rgb16,auto_photometry)
        report("geometry_analysis", 45)
        try:
            from editorial_auto_perspective_analysis import analyze
            measured_scene = analyze(rgb16)
            for meta_key in ("semantic_advice","semantic_input_sha256","semantic_policy"):
                if meta_key in scene_analysis:
                    measured_scene[meta_key]=scene_analysis[meta_key]
            scene_analysis=measured_scene
        except Exception as error:
            scene_analysis={"schema":1,"engine":"AUTO_SCENE_GEOMETRY_ANALYSIS_V1",
                            "status":"HOLD","pixels_corrected":False,
                            "automatic_correction_applied":False,
                            "hold_reason":"POST_PHOTOMETRY_ANALYSIS_FAILED_"+type(error).__name__,
                            "next_stage":"MANUAL_DIAGNOSTIC_ONLY"}
        report("geometry_correction", 55)
        from editorial_auto_roll_correction import apply as auto_roll
        from editorial_auto_roll_correction import _evidence as roll_evidence
        auto_geometry=roll_evidence("HOLD","SINGLE_SPATIAL_WARP_POLICY",scene_analysis)
        # Solve the projective transform first on the unpadded frame.
        # Explicit facade correction below must not warp an already padded raster.
        post_roll_analysis=scene_analysis
        try:
            if automatic_front:
                auto_perspective={"status":"HOLD","reason":"EXPLICIT_FACADE_SINGLE_WARP"}
            else:
                from editorial_adaptive_geometry import run as adaptive_run
                from editorial_geometry_experience import make_archive
                archive=None
                preferred=None
                try:
                    archive,geometry_experience=make_archive(out,rgb16,source_kind,expected_sha.lower(),auto_optics)
                    if geometry_history is not None:
                        history=json.loads(geometry_history.read_text(encoding="utf-8"))
                        if (history.get("source_sha256")==expected_sha.lower() and
                            history.get("optics_proof_sha256")==geometry_experience["optics_proof_sha256"] and
                            history.get("native_dimensions")==geometry_experience["native_dimensions"] and
                            history.get("coordinate_basis")==geometry_experience["coordinate_basis"] and
                            history.get("profile") in ("SHADOW_DETAIL","LONG_STRUCTURAL_LINES")):
                            preferred=history["profile"]
                            geometry_experience["prior_approved_job_id"]=history.get("job_id")
                except Exception as error:
                    if geometry_experience is None:
                        geometry_experience={"policy":"GEOMETRY_EXPERIENCE_V1","source_sha256":expected_sha.lower(),
                                             "archive_error":type(error).__name__}
                    else:
                        geometry_experience["history_error"]=type(error).__name__
                # Guide-first vertical correction on a verified optical basis.
                # Preserve the established frontal, protected-scene and raster
                # paths until independently validated by their own regression.
                v=post_roll_analysis.get("verticals") or {}
                scene=post_roll_analysis.get("scene") or {}
                focal=source_metadata.get("focal_35mm")
                semantic=semantic_advice or {}
                distortion=(auto_optics or {}).get("distortion",{})
                optics_verified=distortion.get("profile_verified") is True and distortion.get("status") in ("APPLIED","NO_CHANGE_NEEDED")
                guide_eligible=(source_kind=="CAMERA_RAW" and optics_verified
                    and isinstance(focal,(int,float)) and 10<=focal<=100
                    and scene.get("intent")!="FRONT_CANDIDATE"
                    and semantic.get("mode")!="MAIN_PLANE"
                    and semantic.get("type") not in ("PORTRAIT","REPORTAGE","PANORAMA","LANDSCAPE","STAGE")
                    and isinstance(v.get("median_tilt_deg"),(int,float)) and abs(v["median_tilt_deg"])>=.55)
                if guide_eligible:
                    from editorial_geometry_guides import run_guided
                    rgb16,auto_perspective,auto_geometry,adaptive_geometry=run_guided(
                        rgb16,post_roll_analysis,focal,report,archive)
                else:
                    rgb16,auto_perspective,auto_geometry,adaptive_geometry=adaptive_run(
                        rgb16,post_roll_analysis,semantic_advice,report,archive,preferred)
                # A downstream encoding failure must not discard
                # already rendered geometry candidates.
                try:
                    out.mkdir(parents=True,exist_ok=True)
                    checkpoint={"job_id":job_id,"source_sha256":expected_sha.lower(),
                        "technical_version":"ADAPTIVE_GEOMETRY_EXPERIENCE_V1",
                        "geometry_experience":geometry_experience,
                        "adaptive_geometry_review":adaptive_geometry,
                        "auto_optics_correction":auto_optics,
                        "HDR_applied":False,"generative_processing":False}
                    target=out/"geometry-experience-checkpoint.json"
                    temp=target.with_suffix(".tmp")
                    temp.write_text(json.dumps(checkpoint,ensure_ascii=False),encoding="utf-8")
                    temp.replace(target)
                except Exception as error:
                    if geometry_experience is not None:
                        geometry_experience["checkpoint_error"]=type(error).__name__
        except Exception as error:
            auto_perspective = {
                "schema":1, "engine":"AUTO_VERTICAL_PERSPECTIVE_V1", "status":"HOLD",
                "reason":"PERSPECTIVE_ENGINE_FAILED_" + type(error).__name__,
                "geometry_transform":"IDENTITY", "HDR_applied":False,
                "generative_processing":False, "human_visual_QA":"PENDING"
            }

        stage_preview("geometry",rgb16,auto_perspective)

    if correction_plan is not None:
        report("requested_correction", 75)
        if payload.get("type") == "GEOMETRY_FACADE_QUAD_V1":
            from editorial_facade_geometry import correct
        else:
            from editorial_deterministic_correction import correct
        rgb16, correction = correct(rgb16, payload)
    if correction_plan is not None:
        stage_preview("geometry" if payload.get("type") == "GEOMETRY_FACADE_QUAD_V1" else "photometry",rgb16,correction)
    # Re-detect actual output lines after all spatial operations. Exclude the
    # neutral canvas polygon so the padding edge never becomes evidence.
    final_plumb={"policy":"PLUMB_LINE_GUARD_V1","status":"UNVERIFIED","reason":"NO_FINAL_LINE_EVIDENCE"}
    try:
        from editorial_plumb_line_guard import review_image
        mask=None
        spatial=next((x for x in (correction,auto_perspective,auto_geometry) if x and (x.get("canvas_review") or {}).get("status")=="BACKGROUND_FILLED"),None)
        if spatial:
            mask=cv2.warpPerspective(np.ones((height,width),np.uint8),np.asarray(spatial["homography"],float),(width,height),flags=cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=0)
            rgb16[mask==0]=32768
        final_plumb=review_image(rgb16,mask)
    except Exception as error:
        final_plumb["reason"]="FINAL_PLUMB_LINE_ENGINE_FAILED_"+type(error).__name__
    # Final frontality diagnostics observe the actual rendered candidate,
    # never the padding or only the estimated support lines.
    try:
        from editorial_facade_geometry import final_frontal_lock
        final_front = final_frontal_lock(rgb16,scene_analysis,correction,auto_perspective,auto_geometry,mask)
    except Exception as error:
        final_front = {"policy":"FRONTAL_LOCK_V2","status":"UNVERIFIED",
                       "physical_proportions":"UNVERIFIED","reason":"FRONTAL_REVIEW_FAILED_"+type(error).__name__}
    report("master_encoding", 82)
    out.mkdir(parents=True, exist_ok=True)
    master = out / "master16.tif"
    preview = out / "fullres-preview.jpg"
    source_preview = out / "source-preview.jpg"
    qa = out / "qa.json"
    tifffile.imwrite(master, rgb16, photometric="rgb", bigtiff=True,
        metadata={"description": "Technical master; no HDR or generated details; geometry correction only if independently measured and proven"})
    # Browser preview is display-only. The 16-bit TIFF remains the technical master.
    # Raster sources retain their direct 16→8 mapping. Camera RAW receives one
    # deterministic global display transform (no local tone mapping / no HDR)
    # so visual QA and downstream MG4K can inspect the approved sensor-derived master.
    def encode_display_preview(pixels, destination, raw):
        # A full-size float32 RGB conversion, percentile selection and gamma
        # arrays can exceed the container memory limit on camera RAWs.
        # Histogram + lookup table preserves the same global display curve
        # while limiting temporaries to a small row strip.
        if raw and stage_display_white is not None:
            # One source-bound display reference for all stages. Canvas
            # padding and exposure changes must never renormalize brightness.
            linear=np.arange(65536,dtype=np.float32)/65535.
            lut=np.uint8(np.rint(np.power(np.clip(linear/stage_display_white*.96,0,1),1/2.2)*255))
        elif raw:
            hist=np.zeros(65536,dtype=np.int64)
            for y in range(0,pixels.shape[0],128):
                stripe=pixels[y:y+128]
                values=stripe[np.any(stripe>0,axis=2)]
                hist+=np.bincount(values.reshape(-1),minlength=65536)
            total=int(hist.sum())
            if total:
                rank=(total-1)*.995
                cumulative=np.cumsum(hist)
                low=int(np.searchsorted(cumulative,int(np.floor(rank))+1))
                high=int(np.searchsorted(cumulative,int(np.ceil(rank))+1))
                white=max((low+(high-low)*(rank-np.floor(rank)))/65535.,1/65535.)
            else:
                white=1.
            linear=np.arange(65536,dtype=np.float32)/65535.
            lut=np.uint8(np.rint(np.power(np.clip(linear/white*.96,0,1),1/2.2)*255))
        else:
            lut=np.uint8(np.rint(np.arange(65536,dtype=np.float32)/257))
        view=np.empty(pixels.shape,dtype=np.uint8)
        for y in range(0,pixels.shape[0],128):
            view[y:y+128]=lut[pixels[y:y+128,:,::-1]]
        ok,compressed=cv2.imencode(".jpg",view,[cv2.IMWRITE_JPEG_QUALITY,94])
        if not ok: raise ValueError("preview_encode_failed")
        destination.write_bytes(compressed.tobytes())

    encode_display_preview(rgb16,preview,source_kind=="CAMERA_RAW")
    if source_preview_rgb16 is not None:
        encode_display_preview(source_preview_rgb16,source_preview,True)
    report("master_verification", 90)
    with tifffile.TiffFile(master) as check:
        page = check.pages[0]
        if page.shape != (height, width, 3) or page.dtype != np.uint16:
            raise ValueError("written_tiff_invalid")
    master_sha = sha(master)
    record = {
        "schema": 1,
        "project": "tropicana-park",
        "job_id": job_id,
        "source_sha256": expected_sha.lower(),
        "source_kind": source_kind,
        "source_metadata": source_metadata,
        "source_signal_bits": signal_bits,
        "master_bit_depth": 16,
        "master_container_note": (
            "camera RAW developed once by rawpy/LibRaw into 16-bit linear sRGB; no HDR, no virtual exposures"
            if source_kind == "CAMERA_RAW" else
            "8-bit source expanded into uint16 container; no additional sensor precision"
            if signal_bits == 8 else "16-bit raster values retained"
        ),
        "raw_decoder": raw_decoder,
        "raw_camera_white_balance": raw_camera_wb,
        "base_color_management": {
            "status": "CAMERA_WB_APPLIED" if source_kind == "CAMERA_RAW" else "SOURCE_COLOR_PRESERVED",
            "method": "rawpy_use_camera_wb" if source_kind == "CAMERA_RAW" else "no_base_color_transform",
            "residual_neutral_refinement": auto_photometry.get("color_status") if auto_photometry else "NOT_PERFORMED",
            "HDR_applied": False,
            "generative_processing": False,
        },
        "raw_visible_shape": raw_visible_shape,
        "width": width,
        "height": height,
        "master_key": f"tropicana-park/editorial-jobs/{job_id}/technical/master16.tif",
        "master_sha256": master_sha,
        "master_bytes": master.stat().st_size,
        "preview_sha256": sha(preview),
        "preview_bytes": preview.stat().st_size,
        "source_preview_sha256": sha(source_preview) if source_preview.exists() else None,
        "source_preview_bytes": source_preview.stat().st_size if source_preview.exists() else None,
        "technical_version": ("CONTROLLED_GEOMETRY_RECTIFICATION_V1" if correction and
            correction["geometry_transform"] == "CONTROLLED_PROJECTIVE_WARP"
            else "DETERMINISTIC_PHOTOMETRIC_REWORK_V1") if correction else "AUTO_TECH_MASTER_V2",
        "correction": correction,
        "correction_status": correction["correction_status"] if correction else "NOT_REQUESTED",
        "auto_optics_correction": auto_optics,
        "final_plumb_line_review":final_plumb,
        "final_frontal_review":final_front,
        "adaptive_geometry_review":adaptive_geometry,
        "geometry_experience":geometry_experience,
        "auto_geometry_analysis": scene_analysis,
        "auto_geometry_analysis_status": scene_analysis["status"],
        "auto_geometry_correction": auto_geometry,
        "auto_vertical_perspective_correction": auto_perspective,
        "auto_photometric_correction": auto_photometry,
        "raw_display_white": stage_display_white if source_kind=="CAMERA_RAW" else None,
        "technical_status": "TECHNICAL_QA_PASS",
        "HDR_applied": False,
        "virtual_exposures": False,
        "local_HDR": False,
        "generative_processing": False,
        "geometry": (correction["geometry_transform"] if correction and
             correction["geometry_transform"] == "CONTROLLED_PROJECTIVE_WARP" else
             "AUTO_VERTICAL_PERSPECTIVE_CORRECTION" if auto_perspective and auto_perspective.get("status")=="APPLIED" else
             "AUTO_CAMERA_ROLL_CORRECTION" if auto_geometry and auto_geometry.get("status")=="APPLIED" else
             "AUTO_LENS_PROFILE_CORRECTION" if auto_optics and
                (auto_optics.get("distortion") or {}).get("status")=="APPLIED"
             else "IDENTITY_NO_CORRECTION"),
        "geometry_visual_review": "PENDING",
        "human_visual_QA": "PENDING",
        "opaque_alpha_verified": raw_alpha,
        "alpha_handling": "fully_opaque_alpha_removed_losslessly" if raw_alpha else "none",
        "model_input_generated": False,
        "qa_checks": {
            "SOURCE_SHA256": "PASS",
            "BIT_DEPTH_16": "PASS",
            "HDR_ABSENT": "PASS",
            "GEOMETRY_UNCHANGED": "NOT_APPLICABLE" if
               (correction and correction["geometry_transform"]=="CONTROLLED_PROJECTIVE_WARP") or
               (auto_optics and (auto_optics.get("distortion") or {}).get("status")=="APPLIED") or
               (auto_geometry and auto_geometry.get("status")=="APPLIED") or
               (auto_perspective and auto_perspective.get("status")=="APPLIED") else "PASS",
            "GEOMETRY_TRANSFORM_EVIDENCED": "PASS" if
               (correction and correction["geometry_transform"]=="CONTROLLED_PROJECTIVE_WARP") or
               (auto_optics and (auto_optics.get("distortion") or {}).get("status")=="APPLIED") or
               (auto_geometry and auto_geometry.get("status")=="APPLIED") or
               (auto_perspective and auto_perspective.get("status")=="APPLIED") else "NOT_APPLICABLE",
            "TIFF_READBACK": "PASS",
            "NO_GENERATIVE_PROCESSING": "PASS",
            "RAW_CAMERA_WB_APPLIED": "PASS" if source_kind == "CAMERA_RAW" and
                isinstance(raw_camera_wb, list) and len(raw_camera_wb) >= 3 else
                "NOT_APPLICABLE" if source_kind != "CAMERA_RAW" else "HOLD",
            "AUTO_OPTICS_PROFILE_VERIFIED":
                "PASS" if auto_optics and auto_optics.get("profile_verified") is True else
                "HOLD" if auto_optics else "NOT_APPLICABLE",
            "AUTO_OPTICS_CORRECTED":
                "PASS" if auto_optics and (auto_optics.get("distortion") or {}).get("status")=="APPLIED" else
                "NO_CHANGE_NEEDED" if auto_optics and (auto_optics.get("distortion") or {}).get("status")=="NO_CHANGE_NEEDED" else
                "HOLD" if auto_optics and (auto_optics.get("distortion") or {}).get("status")=="HOLD" else "NOT_APPLICABLE",
            "AUTO_LENS_DISTORTION_CORRECTED":
                "PASS" if auto_optics and (auto_optics.get("distortion") or {}).get("status")=="APPLIED" else
                "NO_CHANGE_NEEDED" if auto_optics and (auto_optics.get("distortion") or {}).get("status")=="NO_CHANGE_NEEDED" else
                "HOLD" if auto_optics and (auto_optics.get("distortion") or {}).get("status")=="HOLD" else "NOT_APPLICABLE",
            "AUTO_CA_CORRECTED":
                "PASS" if auto_optics and (auto_optics.get("chromatic_aberration") or {}).get("status")=="APPLIED" else
                "NO_CHANGE_NEEDED" if auto_optics and (auto_optics.get("chromatic_aberration") or {}).get("status")=="NO_CHANGE_NEEDED" else
                "HOLD" if auto_optics and (auto_optics.get("chromatic_aberration") or {}).get("status")=="HOLD" else "NOT_APPLICABLE",
            "AUTO_VIGNETTING_CORRECTED":
                "PASS" if auto_optics and (auto_optics.get("vignetting") or {}).get("status")=="APPLIED" else
                "NO_CHANGE_NEEDED" if auto_optics and (auto_optics.get("vignetting") or {}).get("status")=="NO_CHANGE_NEEDED" else
                "HOLD" if auto_optics and (auto_optics.get("vignetting") or {}).get("status")=="HOLD" else "NOT_APPLICABLE",
            "AUTO_GEOMETRY_ANALYZED": "PASS" if scene_analysis["status"]=="OBSERVATION_ONLY" else "HOLD",
            "AUTO_GEOMETRY_CORRECTED":
                "PASS" if auto_geometry and auto_geometry.get("status")=="APPLIED" else
                "NO_CHANGE_NEEDED" if auto_geometry and auto_geometry.get("status")=="NO_CHANGE_NEEDED" else
                "HOLD" if auto_geometry and auto_geometry.get("status")=="HOLD" else "NOT_APPLICABLE",
            "AUTO_VERTICAL_PERSPECTIVE_CORRECTED":
                "PASS" if auto_perspective and auto_perspective.get("status")=="APPLIED" else
                "NO_CHANGE_NEEDED" if auto_perspective and auto_perspective.get("status")=="NO_CHANGE_NEEDED" else
                "HOLD" if auto_perspective and auto_perspective.get("status")=="HOLD" else "NOT_APPLICABLE",
            "AUTO_EXPOSURE_CORRECTED":
                "PASS" if auto_photometry and auto_photometry.get("exposure_status")=="APPLIED" else
                "NO_CHANGE_NEEDED" if auto_photometry and auto_photometry.get("exposure_status")=="NO_CHANGE_NEEDED" else
                "HOLD" if auto_photometry and auto_photometry.get("status")=="HOLD" else "NOT_APPLICABLE",
            "AUTO_COLOR_CORRECTED":
                "PASS" if auto_photometry and auto_photometry.get("color_status")=="APPLIED" else
                "NO_CHANGE_NEEDED" if auto_photometry and auto_photometry.get("color_status")=="NO_CHANGE_NEEDED" else
                "HOLD" if auto_photometry and auto_photometry.get("color_status")=="HOLD" else "NOT_APPLICABLE",
        },
    }
    qa.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def prepare_parent_photo(source, out, job_id, expected_sha, plan, report):
    """Adjust a verified parent TIFF. No optics, warp, demosaic or scene generation."""
    from editorial_deterministic_correction import correct, CorrectionHold
    context=plan["parent_context"]
    report("source_decode",25)
    with tifffile.TiffFile(source) as tif:
        page=tif.pages[0]
        if len(tif.pages)!=1 or page.dtype!=np.uint16 or page.shape!=(context["height"],context["width"],3) or page.photometric.name!="RGB":
            raise CorrectionHold("parent_master_format_or_dimensions_mismatch")
        if page.shape[0]*page.shape[1]>80_000_000:
            raise CorrectionHold("parent_master_too_large")
        rgb=page.asarray()
    report("photometric_correction",70)
    adjusted,proof=correct(rgb,plan)
    kind=context["source_kind"]
    white=None
    if kind=="CAMERA_RAW":
        white=context.get("display_white")
        if not isinstance(white,(int,float)) or not 0<white<=1:
            # Use the same normalization basis as the parent preview. Keep
            # this fixed for the child and all subsequent light/color revisions.
            sample=rgb.astype(np.float32)/65535.0
            positive=sample[np.any(sample>0,axis=2)]
            white=max(float(np.percentile(positive,99.5)) if positive.size else 1.0,1/65535)
            del sample,positive
    del rgb
    report("master_encoding",82)
    out.mkdir(parents=True,exist_ok=True)
    master=out/"master16.tif"
    preview=out/"fullres-preview.jpg"
    tifffile.imwrite(master,adjusted,photometric="rgb",bigtiff=True,
        metadata={"description":"Explicit light/color adjustment of verified parent TECH master; no spatial change or HDR"})
    if kind=="CAMERA_RAW":
        view=np.uint8(np.rint(np.power(np.clip(adjusted.astype(np.float32)/65535.0/white*.96,0,1),1/2.2)*255))
    else:
        view=np.uint8(np.rint(adjusted.astype(np.float32)/257))
    ok,encoded=cv2.imencode(".jpg",view[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,94])
    if not ok:raise CorrectionHold("preview_encode_failed")
    preview.write_bytes(encoded.tobytes())
    report("master_verification",90)
    with tifffile.TiffFile(master) as t:
        if t.pages[0].shape!=adjusted.shape or t.pages[0].dtype!=np.uint16:
            raise CorrectionHold("written_tiff_invalid")
    geometry=context["geometry"]
    if geometry not in ("IDENTITY_NO_CORRECTION","AUTO_LENS_PROFILE_CORRECTION","AUTO_CAMERA_ROLL_CORRECTION","AUTO_VERTICAL_PERSPECTIVE_CORRECTION","CONTROLLED_PROJECTIVE_WARP"):
        raise CorrectionHold("parent_geometry_unknown")
    spatial=geometry!="IDENTITY_NO_CORRECTION"
    record={
      "schema":1,"project":"tropicana-park","job_id":job_id,
      "source_sha256":expected_sha.lower(),"parent_input_sha256":plan["parent_master_sha256"],
      "source_kind":kind,"source_signal_bits":context["source_signal_bits"],
      "width":context["width"],"height":context["height"],"master_bit_depth":16,
      "master_key":f"tropicana-park/editorial-jobs/{job_id}/technical/master16.tif",
      "master_sha256":sha(master),"master_bytes":master.stat().st_size,
      "preview_sha256":sha(preview),"preview_bytes":preview.stat().st_size,
      "source_preview_sha256":context.get("source_preview_sha256"),"source_preview_bytes":context.get("source_preview_bytes"),
      "raw_decoder":context.get("raw_decoder"),"raw_camera_white_balance":context.get("raw_camera_white_balance"),
      "base_color_management":context.get("base_color_management"),"display_white":white,
      "technical_version":"DETERMINISTIC_PHOTOMETRIC_REWORK_V1",
      "technical_status":"TECHNICAL_QA_PASS","correction_status":"APPLIED","correction":proof,
      "geometry":geometry,"geometry_visual_review":"PENDING","human_visual_QA":"PENDING",
      "HDR_applied":False,"virtual_exposures":False,"local_HDR":False,"generative_processing":False,
      "model_input_generated":False,
      "qa_checks":{"SOURCE_SHA256":"PASS","BIT_DEPTH_16":"PASS","HDR_ABSENT":"PASS","TIFF_READBACK":"PASS","NO_GENERATIVE_PROCESSING":"PASS",
        "PARENT_MASTER_SHA256":"PASS","PARENT_GEOMETRY_PRESERVED":"PASS",
        "GEOMETRY_UNCHANGED":"NOT_APPLICABLE" if spatial else "PASS",
        "GEOMETRY_TRANSFORM_EVIDENCED":"PASS" if spatial else "NOT_APPLICABLE",
        "RAW_CAMERA_WB_APPLIED":"PASS" if kind=="CAMERA_RAW" else "NOT_APPLICABLE"}
    }
    (out/"qa.json").write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding="utf-8")
    return record


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--job-id", required=True)
    p.add_argument("--source-sha256", required=True)
    p.add_argument("--correction-plan", type=Path, default=None)
    p.add_argument("--progress-path", type=Path, default=None)
    p.add_argument("--scene-intelligence", type=Path, default=None)
    p.add_argument("--geometry-history", type=Path, default=None)
    args = p.parse_args()
    print(json.dumps(prepare(args.input, args.out, args.job_id, args.source_sha256, args.correction_plan, args.progress_path, args.scene_intelligence, args.geometry_history),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
