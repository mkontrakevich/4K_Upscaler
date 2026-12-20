"""GEO-001 read-only diagnostic: same optics and source, common line population."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import cv2
import numpy as np
import rawpy
from editorial_auto_optics import apply as optics
from editorial_source_metadata import extract_source_metadata
from editorial_camera_rotation import preview, project, angles, metrics, render_and_measure

SOURCE="1b4344f4b8ca629830254850fbcbaf2931c83c00a158ab87d84e5ee7722046d5"
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda:f.read(4*1024*1024),b""):h.update(chunk)
    return h.hexdigest()
def save_image(out,name,rgb):
    path=out/name
    if not cv2.imwrite(str(path),rgb[:,:,::-1],[cv2.IMWRITE_JPEG_QUALITY,94]):
        raise ValueError("preview_write_failed")
    return {"file":name,"sha256":sha(path),"bytes":path.stat().st_size,"dimensions":[rgb.shape[1],rgb.shape[0]]}
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--commit",required=True)
    a=p.parse_args();cv2.setNumThreads(2)
    assert sha(a.source)==SOURCE
    q=json.loads((a.output/"qa.json").read_text())
    assert q["source_sha256"]==SOURCE and q["HDR_applied"] is False
    with rawpy.imread(str(a.source)) as raw:
        rgb=raw.postprocess(use_camera_wb=True,no_auto_bright=True,output_bps=16,gamma=(1,1),
                            highlight_mode=rawpy.HighlightMode.Blend,output_color=rawpy.ColorSpace.sRGB)
    meta=extract_source_metadata(a.source,"CAMERA_RAW")
    rgb,optical=optics(rgb,a.source,"CAMERA_RAW",meta,preserve_extent=True)
    assert optical.get("profile_backend")=="LENSFUN_BUNDLED_DATABASE",optical.get("profile_backend")
    assert optical.get("distortion",{}).get("status")=="APPLIED"
    assert optical.get("crop_area_fraction")==0
    assert optical==q["auto_optics_correction"],"OPTICAL_PROOF_DIFFERS_FROM_BASELINE"
    view,new=preview(rgb,meta.get("focal_35mm"))
    report={"case":"GEO-001","source_sha256":SOURCE,"commit":a.commit,
        "policy":"CAMERA_ROTATION_DIAGNOSTIC_V1","optics_identical":True,
        "optics_proof_sha256":hashlib.sha256(json.dumps(optical,sort_keys=True,separators=(",",":")).encode()).hexdigest(),
        "baseline_adaptive_status":q["adaptive_geometry_review"]["status"],
        "new":new,"old":None,"artifacts":[],"approval":"NOT_GRANTED",
        "scope":"REVIEW_RESOLUTION_ONLY; NOT A FULLRES TECH MASTER OR SEMANTIC VERTICAL CLASSIFIER"}
    if view is not None:
        report["artifacts"].append(save_image(a.output,"rotation-diagnostic-new.jpg",view))
        w,h=new["source_dimensions"];ww,hh=new["preview_dimensions"]
        small=cv2.resize(rgb,(ww,hh),interpolation=cv2.INTER_AREA)
        white=max(float(np.percentile(small[small>0],99.5)) if np.any(small>0) else 1.,1.)
        before=np.uint8(np.rint(np.clip(small.astype(np.float32)/white*.96,0,1)**(1/2.2)*255))
        report["artifacts"].append(save_image(a.output,"rotation-diagnostic-source.jpg",before))
        # Prefer the last transformed candidate, including a rejected one.
        attempt=next((x for x in reversed(q["adaptive_geometry_review"]["attempts"]) if x.get("transform",{}).get("homography")),None)
        if attempt:
            scale=np.diag([ww/w,hh/h,1.]);H=scale@np.array(attempt["transform"]["homography"])@np.linalg.inv(scale)
            mask=cv2.warpPerspective(np.ones((hh,ww),np.uint8),H,(ww,hh),flags=cv2.INTER_NEAREST)
            tracks=copy.deepcopy(new["tracks"])
            for t in tracks:
                t.pop("redetected_deg",None);t.pop("redetected_xyxy_norm",None)
            pts=np.array([t["xyxy_norm"] for t in tracks]).reshape(-1,2,2)*[ww,hh]
            projected=angles(project(pts,H))
            old_view,old_before,old_after=render_and_measure(small,white,H,mask,tracks)
            common=[(x,y) for x,y in zip(new["tracks"],tracks) if "redetected_deg" in x and "redetected_deg" in y]
            report["old"]={"attempt_number":attempt["attempt_number"],"profile":attempt["profile"],"selection":attempt.get("selection"),
                "projected_all_metrics":metrics(projected),"redetected_before":metrics(old_before),"redetected_after":metrics(old_after),
                "redetection_count":len(old_after),"blank_fraction":1-float(mask.mean()),"tracks":tracks}
            report["common_redetected"]={"count":len(common),"source":metrics([x["before_deg"] for x,y in common]),
                "old":metrics([y["redetected_deg"] for x,y in common]),"new":metrics([x["redetected_deg"] for x,y in common]),
                "missing_indices":[x["index"] for x,y in zip(new["tracks"],tracks) if "redetected_deg" not in x or "redetected_deg" not in y]}
            report["artifacts"].append(save_image(a.output,"rotation-diagnostic-old.jpg",old_view))
        else:
            report["comparison_reason"]="NO_TRANSFORMED_BASELINE_CANDIDATE"
    else:
        report["comparison_reason"]="NO_NEW_CANDIDATE"
    (a.output/"rotation-diagnostic-report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")
    print("GEO-001 same-source same-optics comparison recorded. Diagnostic only; no master approval.")
if __name__=="__main__":main()
