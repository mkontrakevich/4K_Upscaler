from pathlib import Path
import sys
import cv2
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from editorial_geometry_guides import (build_registry,solve_registry,apply,_camera_matrix,_rotation,
                                       _project,_angles,PROFILES)

w,h=1200,800
K=_camera_matrix(w,h,24.)
g=np.array([.055,1.,-.08]);g/=np.linalg.norm(g)
R,_=_rotation(g,K)
assert np.allclose((np.linalg.inv(K)@R@K)@g,[0,1,0],atol=1e-10)
# Independent physical guide families distributed over the entire width.
vertical=np.array([[[x,150.],[x,650.]] for x in np.linspace(95,1105,15)])
src=_project(vertical,np.linalg.inv(R))
def observation(points):
    return {"vertical_candidate_lines":[{"xyxy_norm":(p/[w,h]).ravel().tolist()} for p in points]}
obs={profile:observation(src) for profile in PROFILES}
reg=build_registry(obs,w,h)
assert reg["count"]==15,reg
assert all(len(p["profiles"])==3 and not p["semantic_verified"] for p in reg["guides"])
reordered=build_registry({k:observation(src[::-1]) for k in reversed(PROFILES)},w,h)
assert reordered["registry_sha256"]==reg["registry_sha256"]
H,ev=solve_registry(reg,24.)
assert H is not None and ev["model_gate"]=="PASS",ev
assert np.max(_angles(_project(src,H)))<.001,ev
assert len(ev["holdout_bands"])>=4
assert solve_registry(reg,None)[0] is None
weak=build_registry({"STANDARD":observation(src)},w,h)
assert solve_registry(weak,24.)[1]["model_gate"]=="HOLD"
# A clearly inclined repeated edge is classified BEFORE rendering.
bad=np.array([[[570.,80.],[640.,630.]]])
mixed=build_registry({p:observation(np.concatenate([src,bad])) for p in PROFILES},w,h)
H,ev=solve_registry(mixed,24.)
assert H is not None and ev["model_gate"]=="PASS",ev
assert len(ev["source_angle_filter"]["excluded_ids"])==1
excluded=ev["source_angle_filter"]["excluded_ids"][0]
assert next(x for x in mixed["guides"] if x["id"]==excluded)["before_deg"]>7.
assert len(ev["independent_support_ids"])==13 and excluded not in ev["independent_support_ids"]
# Adding a classified inclined guide cannot change the actual camera matrix.
clean_H,clean_ev=solve_registry(reg,24.)
assert ev["primary_pair"]["ids"]==clean_ev["primary_pair"]["ids"]
assert np.allclose(H,clean_H,rtol=0,atol=1e-10)
assert ev["transform_authority"]["excluded_inclined_ids"]==[excluded]
assert excluded not in ev["transform_authority"]["vertical_anchor_ids"]
assert ev["transform_authority"]["individual_oblique_angles_used"] is False
# A moderately inconsistent line must not be discarded to make a result pass.
ambiguous=np.array([[[570.,80.],[620.,630.]]])
amb=build_registry({p:observation(np.concatenate([src,ambiguous])) for p in PROFILES},w,h)
H,ev=solve_registry(amb,24.)
assert H is not None and ev["model_gate"]=="HOLD",ev
assert not ev["source_angle_filter"]["excluded_ids"],ev
# Actual line pixels are generated from the same analytic tilted geometry.
im=np.full((h,w,3),4000,np.uint16)
for p in src:
    cv2.line(im,tuple(np.rint(p[0]).astype(int)),tuple(np.rint(p[1]).astype(int)),(45000,45000,45000),3,cv2.LINE_AA)
original=im.copy()
stages=[]
candidate,proof=apply(im,reg,24.,report=lambda *args:stages.append(args))
assert stages==[("geometry_correction",55)],stages
assert proof["guide_fit"]["transform_authority"]["stage"]=="POST_OPTICS_PRE_WARP"
no_model_stages=[]
no_model,no_model_proof=apply(im,reg,None,report=lambda *args:no_model_stages.append(args))
assert no_model is None and no_model_stages==[],no_model_proof
assert candidate is not None,proof
assert candidate.dtype==np.uint16 and candidate.shape==im.shape and np.array_equal(im,original)
assert proof["crop_area_fraction"]==0 and proof["horizontal_depth_preserved_by_design"] is True
assert proof["guide_output_qa"]["source_registry_sha256"]==reg["registry_sha256"]
assert len(proof["guide_output_qa"]["measurements"])==reg["count"]
# A blank image must never claim a physical pass, even with mathematically valid guides.
blank=np.full_like(im,4000)
_,failure=apply(blank,reg,24.)
assert failure["status"]=="HOLD"
print("FIXED_GUIDE_REGISTRY_CAMERA_ROTATION_AND_PIXEL_QA_PASS")

# Image borders and extrapolated rescue proposals cannot become structural guides.
edge=np.array([[[1.,90.],[1.,700.]]])
direct={profile:{"direct_vertical_tracks":observation(src)["vertical_candidate_lines"],
                 "vertical_candidate_lines":observation(np.concatenate([src,edge,bad]))["vertical_candidate_lines"]}
        for profile in PROFILES}
dreg=build_registry(direct,w,h)
assert dreg["count"]==15
assert len(dreg["unverified_proposals"])==3*17
assert dreg["registry_sha256"]==reg["registry_sha256"]
# A model from uncorroborated direct segments remains diagnostic, never accepted.
diagnostic=build_registry({"STANDARD":{"direct_vertical_tracks":observation(src)["vertical_candidate_lines"]}},w,h)
H,ev=solve_registry(diagnostic,24.)
assert H is not None and ev["fit_basis"]=="ALL_DIRECT_DIAGNOSTIC" and ev["model_gate"]=="HOLD"
print("DIRECT_SOURCE_SEGMENTS_AND_NO_UNCORROBORATED_APPROVAL_PASS")

# Local measured short segments are retained as hypotheses, not a bypass of
# independent profile support or the spatial/angle acceptance tests.
short={"xyxy_norm":[.72,.70,.724,.78],"detector":"LOCAL_DIRECT_LSD"}
local_registry=build_registry({"STANDARD":{"direct_vertical_tracks":[],"local_direct_vertical_tracks":[short]}},w,h)
assert local_registry["count"]==1
assert local_registry["guides"][0]["classification"]=="UNCLASSIFIED"
assert solve_registry(local_registry,24.)[0] is None
from editorial_auto_perspective_analysis import analyze
observed=analyze(im,include_local_guides=True)
assert "local_direct_vertical_tracks" in observed
assert all(x["detector"]=="LOCAL_DIRECT_LSD" for x in observed["local_direct_vertical_tracks"])
assert not analyze(im)["local_direct_vertical_tracks"]
assert np.array_equal(im,original)
print("SPATIAL_LOCAL_GUIDE_PROPOSALS_WITHOUT_QA_BYPASS_PASS")

# The horizon is the line joining two horizontal-world vanishing points.
# Receding edges are allowed to remain oblique after correction.
from editorial_geometry_guides import estimate_horizon,horizon_constraint,_horizon_line,_horizon_geometry
families=[]
for side in (-1,1):
    vp=np.array([K[0,2]+side*1.6*K[0,0],K[1,2]])
    for yy in (170.,245.,530.,610.,680.):
        start=np.array([450. if side==1 else 750.,yy])
        end=start+.20*(vp-start)
        families.append([start,end])
level_edges=np.asarray(families,float)
tilted_edges=_project(level_edges,np.linalg.inv(R))
he=estimate_horizon(tilted_edges,K,w,h)
assert he["status"]=="HYPOTHESIS",he
assert np.dot(he["normal"],g)>.99999,he
rr={**reg,"horizon_segments_norm":(tilted_edges/[w,h]).reshape(-1,4).tolist()}
H,ev=solve_registry(rr,24.)
assert ev["horizon"]["status"]=="AGREES",ev["horizon"]
assert abs(ev["horizon"]["projected_line"]["tilt_deg"])<.001
assert ev["model_gate"]=="PASS",ev
assert len(ev["primary_pair"]["ids"])==2 and len(ev["independent_support_ids"])==13
assert not set(ev["primary_pair"]["ids"])&set(ev["independent_support_ids"])
assert np.max(np.abs(_project(tilted_edges,H)-level_edges))<.01
# One VP family alone cannot verify a horizon independently.
assert estimate_horizon(tilted_edges[:5],K,w,h)["status"]=="UNVERIFIED"
# An incompatible independently measured horizon must not be used to approve the vertical fit.
rr={**reg,"horizon_segments_norm":(level_edges/[w,h]).reshape(-1,4).tolist()}
H,ev=solve_registry(rr,24.)
assert ev["horizon"]["status"]=="HOLD",ev["horizon"]
assert ev["model_gate"]=="HOLD"
print("TWO_PRIMARY_VERTICALS_INDEPENDENT_HORIZON_AND_PRESERVED_DEPTH_PASS")

# Float signed-angle classification is source-only; true steep verticals
# following the same vanishing point remain candidates.
from editorial_geometry_guides import source_angle_filter,_primary_pair
pair_trial,pair=_primary_pair(src,reg["guides"],np.ones(len(src),bool),K,w,h)
assert pair_trial is not None
# Use exact source ledger ordering for the filter.
pts=np.asarray([v["xyxy_norm"] for v in reg["guides"]]).reshape(-1,2,2)*[w,h]
_,pair=_primary_pair(pts,reg["guides"],np.ones(len(pts),bool),K,w,h)
steep=np.array([[[600.,200.],[740.,700.]]])
extra={"id":"inclined-plane-test","profiles":["STANDARD","SHADOW_DETAIL"],"length_fraction":.6}
fil=source_angle_filter(np.concatenate([pts,steep]),reg["guides"]+[extra],pair,K)
assert fil["excluded_ids"]==["inclined-plane-test"],fil
assert all(v["role"]=="VERTICAL_CANDIDATE" for v in fil["records"][:-1])
assert all(isinstance(v["signed_angle_deg"],float) for v in fil["records"])
assert fil["stage"]=="POST_OPTICS_PRE_WARP"
assert not set(fil["excluded_ids"])&set(pair["ids"])
print("SOURCE_FLOAT_ANGLE_FILTER_PRESERVES_TRUE_PERSPECTIVE_VERTICALS_PASS")


# Match independent pixel observations to the same frozen source horizon
# families, even when unrelated but coherent horizontal edges are present.
from editorial_geometry_guides import measure_matched_horizon
extra_family=np.array([[[150.,y],[350.,y+2.]] for y in (90.,110.,130.,690.,710.)])
matched=measure_matched_horizon(np.concatenate([level_edges,extra_family]),he["families"],R,K,w,h)
assert matched["status"]=="HYPOTHESIS",matched
assert abs(_horizon_geometry(_horizon_line(matched["normal"],K),w,h)["tilt_deg"])<.001,matched
assert all(v["inlier_count"]>=4 for v in matched["families"])
assert measure_matched_horizon(level_edges[:5],he["families"],R,K,w,h)["status"]=="UNVERIFIED"
assert measure_matched_horizon(np.empty((0,2,2)),he["families"],R,K,w,h)["status"]=="UNVERIFIED"
print("MATCHED_OUTPUT_HORIZON_WITH_DISTRACTORS_AND_MISSING_FAMILY_PASS")


# Native-resolution local redetection must measure actual slanted output,
# not substitute the predicted endpoints or force a 90-degree result.
from editorial_geometry_guides import _local_output_segments
lw,lh=2400,1600
local=np.full((lh,lw,3),1200,np.uint16)
cv2.line(local,(1150,400),(1180,1200),(2200,2200,2200),4)
valid=np.ones((lh,lw),np.uint8)
predicted=np.array([[1150.,400.],[1180.,1200.]])*0.75
detected=_local_output_segments(local,valid,predicted,(1800,1200))
assert detected, "native ROI must find a low-contrast measured edge"
assert any(1.0<float(_angles(p[None])[0])<3.5 for p in detected),detected
assert not _local_output_segments(np.full_like(local,1200),valid,predicted,(1800,1200))
assert not _local_output_segments(local,np.zeros_like(valid),predicted,(1800,1200))
print("NATIVE_ROI_REDETECTION_MEASURES_REAL_SLOPE_AND_REJECTS_FILL_PASS")


# The same local detector can recover a receding/horizontal-world edge,
# without forcing its output angle or permitting artificial padding.
local_h=np.full((lh,lw,3),1200,np.uint16)
cv2.line(local_h,(750,680),(1550,710),(2200,2200,2200),4)
predicted_h=np.array([[750.,680.],[1550.,710.]])*0.75
detected_h=_local_output_segments(local_h,valid,predicted_h,(1800,1200),axis="horizontal")
assert detected_h, "native ROI must find the real horizontal-family edge"
assert any(1.0<abs(90.-float(_angles(p[None])[0]))<3.5 for p in detected_h),detected_h
assert not _local_output_segments(local_h,np.zeros_like(valid),predicted_h,(1800,1200),axis="horizontal")
print("NATIVE_ROI_HORIZON_REDETECTION_PRESERVES_MEASURED_ANGLE_PASS")


# Disjoint real fragments may support a measured line; duplicated short
# detections cannot manufacture coverage or substitute a predicted slope.
from editorial_geometry_guides import _combine_measured_fragments
q=np.array([[100.,10.],[106.,110.]])
f1=np.array([[100.,10.],[101.5,35.]])
f2=np.array([[103.6,70.],[105.1,95.]])
joined=_combine_measured_fragments(q,[(0,f1),(1,f2)])
assert joined is not None, "two measured fragments cover half the guide"
assert .49<=joined["coverage_fraction"]<=.51
assert set(joined["indices"])=={0,1}
assert abs(float(_angles(joined["line"][None])[0])-np.degrees(np.arctan(.06)))<.01
assert _combine_measured_fragments(q,[(0,f1),(1,f1.copy())]) is None
assert _combine_measured_fragments(q,[(0,f1),(1,f2+[8.,0.])]) is None
print("REAL_FRAGMENT_FIT_NO_DUPLICATE_OR_PROJECTED_ANGLE_PASS")


# A source edge with a competing global match still deserves native recovery
# after the shared global edge is assigned to its actual owner.
import editorial_geometry_guides as guide_module
competing=level_edges[0]+[0.,3.5]
frozen=[{"source_lines_norm":(np.concatenate([level_edges[:5],competing[None]])/[w,h]).reshape(-1,4).tolist()},
        {"source_lines_norm":(level_edges[5:]/[w,h]).reshape(-1,4).tolist()}]
original_local=guide_module._local_output_segments
calls=[]
def recover_competing(image,mask,predicted,preview_size,axis="vertical"):
    calls.append((predicted.copy(),axis))
    return [competing.copy()] if np.allclose(predicted,competing,atol=.01) else []
try:
    guide_module._local_output_segments=recover_competing
    recovered=measure_matched_horizon(level_edges,frozen,np.eye(3),K,w,h,
        image=np.zeros((1,1,3)),mask=np.ones((1,1)))
    assert recovered["post_assignment_recovery_count"]==1,recovered
    assert recovered["families"][0]["matched_count"]==6,recovered
    assert any(axis=="horizontal" and np.allclose(q,competing,atol=.01) for q,axis in calls)
    guide_module._local_output_segments=lambda *args,**kwargs:[level_edges[0].copy()]
    duplicate=measure_matched_horizon(level_edges,frozen,np.eye(3),K,w,h,
        image=np.zeros((1,1,3)),mask=np.ones((1,1)))
    assert duplicate["post_assignment_recovery_count"]==0,duplicate
    assert duplicate["families"][0]["matched_count"]==5,duplicate
finally:
    guide_module._local_output_segments=original_local
print("HORIZON_POST_ASSIGNMENT_NATIVE_RECOVERY_AND_NO_DUPLICATE_PASS")


# A sparse real line is invisible to the 99th percentile in a wide ROI.
# Recovery must use actual valid pixel contrast, not the predicted angle.
sparse=np.full((lh,lw,3),1200,np.uint16)
cv2.line(sparse,(800,200),(1300,1200),(2200,2200,2200),1)
sparse_q=np.array([[800.,200.],[1300.,1200.]])*0.75
assert np.percentile(sparse[:,:,0],[2.,99.]).tolist()==[1200.,1200.]
sparse_lines=_local_output_segments(sparse,valid,sparse_q,(1800,1200))
assert sparse_lines, "sparse measured edge must survive contrast normalization"
assert any(25.<float(_angles(p[None])[0])<28. for p in sparse_lines),sparse_lines
assert not _local_output_segments(np.full_like(sparse,1200),valid,sparse_q,(1800,1200))
assert not _local_output_segments(sparse,np.zeros_like(valid),sparse_q,(1800,1200))
print("SPARSE_NATIVE_EDGE_CONTRAST_AND_MASK_GUARDS_PASS")


# Independent Canny/Hough fallback is driven by actual output gradients.
from editorial_geometry_guides import _gradient_output_segments
gradient=np.zeros((400,240),np.uint8)
cv2.line(gradient,(60,35),(90,355),160,2)
gradient_valid=np.ones_like(gradient)
segments=_gradient_output_segments(gradient,gradient_valid)
assert any(4.5<float(_angles(p[None])[0])<6.2 for p in segments),segments
assert not _gradient_output_segments(np.zeros_like(gradient),gradient_valid)
assert not _gradient_output_segments(gradient,np.zeros_like(gradient_valid))
gradient_valid[140:250]=0
assert all(not (p[:,1].min()<140 and p[:,1].max()>=250)
    for p in _gradient_output_segments(gradient,gradient_valid))
print("INDEPENDENT_GRADIENT_MEASURED_SLOPE_AND_MASK_PASS")


# Missing guide diagnostics retain measured candidates and explain rejection
# without changing thresholds or marking the projected query as a detection.
from editorial_geometry_guides import measure_output
diagnostic_query=np.array([[240.,200.],[240.,600.]])
diagnostic_registry={"registry_sha256":"test-frozen-ledger","guides":[
    {"id":"diagnostic-edge","xyxy_norm":(diagnostic_query/[w,h]).ravel().tolist(),
     "classification":"CORROBORATED_VERTICAL_CANDIDATE","band":1,"before_deg":0.}]}
original_local=guide_module._local_output_segments
try:
    guide_module._local_output_segments=lambda *args,**kwargs:[
        diagnostic_query+[9.,0.],np.array([[240.,200.],[240.,280.]])]
    diagnostic_qa=measure_output(np.full((h,w,3),4000,np.uint16),
        np.ones((h,w),np.uint8),diagnostic_registry,np.eye(3))
    record=diagnostic_qa["measurements"][0]
    assert not record["redetected"] and diagnostic_qa["status"]=="HOLD"
    assert record["search"]["local_rejections"]=={"SPATIAL_OFFSET":1,"FRAGMENT_ONLY":1},record
    assert np.allclose(record["search"]["projected_query_norm"],(diagnostic_query/[w,h]).ravel())
    evidence=record["search"]["local_evidence"]
    assert abs(evidence[0]["max_offset_preview_px"]-9.)<1e-8
    assert abs(evidence[1]["overlap_fraction"]-.2)<1e-8
    assert not np.allclose(evidence[0]["xyxy_norm"],record["search"]["projected_query_norm"])
finally:
    guide_module._local_output_segments=original_local
print("LOCAL_REJECTION_EVIDENCE_PRESERVES_HOLD_PASS")


# The independent horizon must never pull the two primary verticals away
# from mathematical zero, even when its normal differs slightly.
anchor_H,anchor_ev=solve_registry(reg,24.)
slightly_different=g+np.array([.003,0.,.002])
slightly_different/=np.linalg.norm(slightly_different)
other_H,_=_rotation(slightly_different,K)
different_edges=_project(level_edges,np.linalg.inv(other_H))
with_horizon={**reg,"horizon_segments_norm":(different_edges/[w,h]).reshape(-1,4).tolist()}
locked_H,locked_ev=solve_registry(with_horizon,24.)
assert locked_ev["horizon"]["status"]=="AGREES",locked_ev["horizon"]
assert locked_ev["horizon"]["normal_difference_deg"]>.05
assert np.allclose(locked_H,anchor_H,rtol=0,atol=1e-10)
assert locked_ev["primary_zero_lock"]["status"]=="PASS",locked_ev
assert max(locked_ev["primary_zero_lock"]["projected_residual_deg"])<=1e-6
assert locked_ev["primary_zero_lock"]["measurement_basis"]=="MODEL_PROJECTION_NOT_PIXEL_QA"
# A conflicting horizon retains the exact anchor lock but cannot approve.
conflict_H,conflict_ev=solve_registry({**reg,"horizon_segments_norm":(level_edges/[w,h]).reshape(-1,4).tolist()},24.)
assert np.allclose(conflict_H,anchor_H,rtol=0,atol=1e-10)
assert conflict_ev["primary_zero_lock"]["status"]=="PASS"
assert conflict_ev["horizon"]["status"]=="HOLD" and conflict_ev["model_gate"]=="HOLD"
print("EXACT_PRIMARY_ZERO_LOCK_WITH_INDEPENDENT_HORIZON_PASS")


# Owner-approved quality envelope: partial re-detection is permitted only
# when the anchors, independent evidence and measured quality agree.
from editorial_geometry_guides import evaluate_visual_standard
from copy import deepcopy
ids=[str(i) for i in range(25)]
f={"fit_basis":"CORROBORATED","primary_pair":{"ids":ids[:2]},
   "independent_support_ids":ids[2:13],
   "independent_support_metrics":{"median_deg":.30,"p90_deg":1.09,"max_deg":1.48},
   "corroborated_projected_metrics":{"median_deg":.17,"p90_deg":1.01,"max_deg":1.48},
   "projected_guides":[{"id":i,"residual_deg":.10} for i in ids[:2]],
   "source_angle_filter":{"excluded_ids":ids[22:]},
   "horizon":{"status":"AGREES","projected_line":{"tilt_deg":-.073}}}
q={"measurements":[{"id":i,"band":n%2,"vertical_qa":n<22,"redetected":n<10 or 13<=n<20,
    "classification":"CORROBORATED_VERTICAL_CANDIDATE" if n<13 else "UNCLASSIFIED","residual_deg":.30}
    for n,i in enumerate(ids)],"excluded_ids":ids[22:],
   "all_before":{"median_deg":3.49},"all_after":{"median_deg":.295,"p90_deg":1.167,"max_deg":1.467},
   "corroborated_after":{"median_deg":.325,"p90_deg":1.053,"max_deg":1.395},
   "horizon":{"status":"HOLD","independent_output":{"status":"UNVERIFIED","reason":"MATCHED_FAMILY_INSUFFICIENT"}}}
assert evaluate_visual_standard(f,q)["status"]=="PASS"
assert not evaluate_visual_standard(f,q)["output_horizon_independently_verified"]
bad=deepcopy(q);bad["measurements"][0]["redetected"]=False
assert evaluate_visual_standard(f,bad)["status"]=="HOLD"
bad=deepcopy(q);bad["horizon"]["independent_output"]={"status":"HYPOTHESIS"}
assert evaluate_visual_standard(f,bad)["status"]=="HOLD"
bad=deepcopy(q);bad["all_after"]["max_deg"]=1.7
assert evaluate_visual_standard(f,bad)["status"]=="HOLD"
bad=deepcopy(q);bad["measurements"][1]["residual_deg"]=.7
assert evaluate_visual_standard(f,bad)["status"]=="HOLD"
bad=deepcopy(q);bad["measurements"][2]["redetected"]=False
assert evaluate_visual_standard(f,bad)["status"]=="HOLD"
print("OWNER_VISUAL_STANDARD_ACCEPTS_EQUIVALENT_AND_REJECTS_CONFLICTS_PASS")


# Exact anchor lock can improve confirmed geometry even where weak,
# unclassified observations retain bounded, model-consistent residuals.
ff=deepcopy(f);qq=deepcopy(q)
ff["primary_zero_lock"]={"status":"PASS"}
ff["projected_guides"] += [{"id":"13","residual_deg":1.68},{"id":"14","residual_deg":1.81}]
qq["measurements"][13].update(residual_deg=2.098,before_deg=2.974)
qq["measurements"][14].update(residual_deg=1.837,before_deg=3.92)
qq["all_after"].update(p90_deg=1.554,max_deg=2.098)
assert evaluate_visual_standard(ff,qq)["status"]=="PASS"
bad=deepcopy(qq);bad["measurements"][13]["classification"]="CORROBORATED_VERTICAL_CANDIDATE"
assert evaluate_visual_standard(ff,bad)["status"]=="HOLD"
bad=deepcopy(qq);bad["measurements"][13]["before_deg"]=1.9
assert evaluate_visual_standard(ff,bad)["status"]=="HOLD"
bad=deepcopy(ff);bad["projected_guides"][-2]["residual_deg"]=.4
assert evaluate_visual_standard(bad,qq)["status"]=="HOLD"
bad=deepcopy(ff);bad["primary_zero_lock"]["status"]="HOLD"
assert evaluate_visual_standard(bad,qq)["status"]=="HOLD"
print("EXACT_LOCK_BOUNDED_UNCLASSIFIED_DIAGNOSTICS_PASS")
