"""Private real-image regression diagnostics. No approval or physical metric claim."""
import argparse
import hashlib
import json
from pathlib import Path
import cv2
import numpy as np
import tifffile

SOURCE="1b4344f4b8ca629830254850fbcbaf2931c83c00a158ab87d84e5ee7722046d5"
REFERENCE="f675cf3ce8a03e9c6f382d3af73efac90af51fd32eeefd53f3876a3d3070fe92"


def sha(path):
    digest=hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda:f.read(4*1024*1024),b""):digest.update(chunk)
    return digest.hexdigest()


def features(path):
    image=cv2.imread(str(path),cv2.IMREAD_GRAYSCALE)
    if image is None:raise ValueError("unreadable_regression_preview")
    h,w=image.shape
    scale=min(1.,1400/max(h,w))
    image=cv2.resize(image,(max(1,round(w*scale)),max(1,round(h*scale))),interpolation=cv2.INTER_AREA)
    image=cv2.createCLAHE(clipLimit=2.,tileGridSize=(8,8)).apply(image)
    points,descriptors=cv2.SIFT_create(nfeatures=2500).detectAndCompute(image,None)
    return image.shape,points,descriptors


def compare(path,reference):
    (h,w),points,desc=features(path)
    (rh,rw),rp,rd=reference
    if desc is None or rd is None:return {"status":"UNVERIFIED","reason":"INSUFFICIENT_FEATURES"}
    pairs=cv2.BFMatcher(cv2.NORM_L2).knnMatch(desc,rd,k=2)
    good=[m for pair in pairs if len(pair)==2 for m,n in [pair] if m.distance<.75*n.distance]
    if len(good)<12:return {"status":"UNVERIFIED","matches":len(good)}
    src=np.float32([points[m.queryIdx].pt for m in good])
    dst=np.float32([rp[m.trainIdx].pt for m in good])
    matrix,mask=cv2.findHomography(src,dst,cv2.USAC_MAGSAC,3.)
    if matrix is None or mask is None:return {"status":"UNVERIFIED","matches":len(good)}
    keep=mask.ravel().astype(bool)
    n=int(keep.sum())
    if n<12:return {"status":"UNVERIFIED","matches":len(good),"inliers":n}
    s,d=src[keep],dst[keep]
    span=np.ptp(s,axis=0)/[w,h]
    affine,similarity_mask=cv2.estimateAffinePartial2D(s,d,method=cv2.RANSAC,ransacReprojThreshold=3.)
    mapped=cv2.perspectiveTransform(s[:,None,:],matrix)[:,0,:]
    residual=np.linalg.norm(mapped-d,axis=1)
    result={"status":"OBSERVATION_ONLY","matches":len(good),"homography_inliers":n,
            "inlier_ratio":float(n/len(good)),"coverage_xy":span.tolist(),
            "homography_residual_median_px":float(np.median(residual)),
            "comparison_reference_dimensions":[rw,rh]}
    if affine is not None and similarity_mask is not None:
        projected=cv2.transform(s[:,None,:],affine)[:,0,:]
        error=np.linalg.norm(projected-d,axis=1)
        result.update(similarity_inlier_ratio=float(np.mean(similarity_mask)),
                      similarity_residual_median_px=float(np.median(error)),
                      similarity_residual_p90_px=float(np.quantile(error,.9)))
    return result


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--reference",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--commit",required=True)
    a=p.parse_args()
    assert sha(a.source)==SOURCE
    assert sha(a.reference)==REFERENCE
    q=json.loads((a.output/"qa.json").read_text())
    e=q["geometry_experience"];r=q["adaptive_geometry_review"]
    assert q["source_sha256"]==SOURCE and e["source_sha256"]==SOURCE
    assert q["HDR_applied"] is False and q["generative_processing"] is False
    assert 1<=r["attempt_count"]<=3
    with tifffile.TiffFile(a.output/"master16.tif") as t:
        assert t.pages[0].dtype.name=="uint16"
        assert t.pages[0].shape==(4688,7028,3)
    assert sha(a.output/"master16.tif")==q["master_sha256"]
    ref=features(a.reference)
    observations=[]
    for n,artifact in [(0,e["reference"])]+[(t["attempt_number"],t["artifact"]) for t in r["attempts"] if t.get("rendered_candidate")]:
        path=a.output/f"geometry-attempt-{n}.jpg"
        assert sha(path)==artifact["sha256"]
        assert path.stat().st_size==artifact["bytes"]
        observations.append({"attempt_number":n,"preview_sha256":artifact["sha256"],
                             "reference_comparison":compare(path,ref)})
    record={"case":"GEO-001","source_sha256":SOURCE,"historical_reference_sha256":REFERENCE,
            "commit":a.commit,"historical_reference":"TECH V10 NO HDR, differently cropped/optically calibrated; visual acceptance pending",
            "current_geometry":q["geometry"],"adaptive_status":r["status"],"selected_attempt":r["selected_attempt"],
            "attempts":r["attempts"],"reference_observations":observations,
            "physical_geometry_verified":False,"visual_acceptance":"PENDING",
            "regression_gate":"SOURCE_INTEGRITY_AND_CANDIDATE_ARCHIVE_ONLY",
            "comparison_note":"Feature alignment is observational; different lens and crop do not prove physical proportions or a final visual pass."}
    (a.output/"GEO-001-regression.json").write_text(json.dumps(record,ensure_ascii=False,indent=2))
    print("GEO-001 original SHA, no HDR, native TIFF and candidate archive verified.")
    print("Geometry status:",r["status"],"; visual acceptance pending.")
if __name__=="__main__":main()
