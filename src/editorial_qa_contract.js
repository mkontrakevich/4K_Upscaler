import {fullExtentProof} from "./editorial_full_extent_proof.js";
const SHA=/^[0-9a-f]{64}$/;
export const TECH_QA_POLICY="MARINS_TECH_QA_V1";
// One current acceptance contract, used before storage and before any release.
export function validateTechnicalQA(qa,job,id=job.job_id){
  if(!qa||typeof qa!=="object")throw Error("technical_QA_proof_HOLD:PROCESSOR_QA:RECORD_MISSING");
  if(job.scene_intelligence&&(qa.auto_geometry_analysis?.semantic_input_sha256!==job.source_sha256||qa.auto_geometry_analysis?.semantic_policy!=="GEOMETRY_INTELLIGENCE_V2"))throw Error("EDITORIAL_SEMANTIC_PROCESSOR_LINEAGE_HOLD");
  const geometryPlan=job.correction_plan?.type==="GEOMETRY_FACADE_QUAD_V1";
  const parentPhoto=job.correction_plan?.photometric_policy==="EXPLICIT_PARENT_MASTER_V2";
  const parentSpatial=parentPhoto&&job.correction_plan.parent_context?.geometry!=="IDENTITY_NO_CORRECTION";
  const ao=qa.auto_optics_correction,ag=qa.auto_geometry_correction;
  const ap=qa.auto_vertical_perspective_correction,ph=qa.auto_photometric_correction;
  if(!job.correction_plan&&![2,3].includes(ph?.policy_version))throw Error("EDITORIAL_PHOTOMETRY_POLICY_MISSING");
  if(!job.correction_plan&&qa.final_plumb_line_review?.policy!=="PLUMB_LINE_GUARD_V1")throw Error("EDITORIAL_PLUMB_LINE_POLICY_MISSING");
  const opticsDistortion=ao?.distortion, opticsCA=ao?.chromatic_aberration, opticsVignette=ao?.vignetting;
  const autoOptics=!job.correction_plan&&opticsDistortion?.status==="APPLIED";
  const autoRoll=!job.correction_plan&&ag?.status==="APPLIED";
  const autoPerspective=!job.correction_plan&&ap?.status==="APPLIED";
  const autoSpatial=autoOptics||autoRoll||autoPerspective;
  const radial=opticsDistortion?.residual_radial_correction;
  const radialProof=opticsDistortion?.correction_basis==="MEASURED_PLUMB_LINES"&&
    radial?.policy==="PLUMB_LINE_GUARD_V1"&&radial?.status==="APPLIED"&&radial?.geometry_transform==="RADIAL_PLUMB_LINE_CORRECTION"&&
    radial?.before?.status==="RESIDUAL_CURVATURE_DETECTED"&&radial?.after?.status==="STRAIGHT_WITHIN_MEASURED_TOLERANCE"&&
    Number.isFinite(radial?.before?.median_deviation_fraction)&&Number.isFinite(radial?.after?.median_deviation_fraction)&&
    radial.after.median_deviation_fraction<radial.before.median_deviation_fraction*.75&&
    radial.before.validation_support>=.65&&radial.before.validation_improvement>=.30&&radial.HDR_applied===false&&radial.generative_processing===false;
  const opticsStage=s=>s&&["APPLIED","NO_CHANGE_NEEDED","HOLD"].includes(String(s.status||""))&&
    s.HDR_applied===false&&s.generative_processing===false;
  const opticsQa=s=>s?.status==="APPLIED"?"PASS":s?.status==="NO_CHANGE_NEEDED"?"NO_CHANGE_NEEDED":"HOLD";
  if(qa.job_id!==id)throw Error("technical_QA_proof_HOLD:JOB_LINEAGE");
  if(qa.source_sha256!==job.source_sha256)throw Error("technical_QA_proof_HOLD:SOURCE_LINEAGE");
  if(qa.technical_status!=="TECHNICAL_QA_PASS")throw Error("technical_QA_proof_HOLD:PROCESSOR_QA");
  if(qa.master_bit_depth!==16)throw Error("technical_QA_proof_HOLD:TIFF_DEPTH");
  if(qa.HDR_applied!==false)throw Error("technical_QA_proof_HOLD:HDR");
  if(qa.virtual_exposures!==false)throw Error("technical_QA_proof_HOLD:VIRTUAL_EXPOSURES");
  if(qa.local_HDR!==false)throw Error("technical_QA_proof_HOLD:LOCAL_HDR");
  if(qa.qa_checks?.HDR_ABSENT!=="PASS")throw Error("technical_QA_proof_HOLD:HDR_PROOF");
  if(qa.qa_checks?.SOURCE_SHA256!=="PASS")throw Error("technical_QA_proof_HOLD:SOURCE_PROOF");
  if(!["RASTER","CAMERA_RAW"].includes(String(qa.source_kind||"")))throw Error("technical_QA_proof_HOLD:SOURCE_KIND");
  if((qa.source_kind==="CAMERA_RAW"&&(
       qa.raw_decoder!=="rawpy-0.28.0/LibRaw"||
       qa.qa_checks?.RAW_CAMERA_WB_APPLIED!=="PASS"||
       !Array.isArray(qa.raw_camera_white_balance)||qa.raw_camera_white_balance.length<3||
       qa.base_color_management?.status!=="CAMERA_WB_APPLIED"||
       !Number.isInteger(qa.source_preview_bytes)||qa.source_preview_bytes<10000||
       !SHA.test(String(qa.source_preview_sha256||""))
     )))throw Error("technical_QA_proof_HOLD:RAW_PROOF");
  if(qa.qa_checks?.TIFF_READBACK!=="PASS")throw Error("technical_QA_proof_HOLD:TIFF_READBACK");
  if((geometryPlan?
       (qa.qa_checks?.GEOMETRY_TRANSFORM_EVIDENCED!=="PASS"||
        qa.qa_checks?.GEOMETRY_UNCHANGED!=="NOT_APPLICABLE"||
        qa.geometry!=="CONTROLLED_PROJECTIVE_WARP"):
       (autoSpatial||parentSpatial)?
       (qa.qa_checks?.GEOMETRY_TRANSFORM_EVIDENCED!=="PASS"||
        qa.qa_checks?.GEOMETRY_UNCHANGED!=="NOT_APPLICABLE"||
        !(parentPhoto?qa.geometry===job.correction_plan.parent_context.geometry:["AUTO_LENS_PROFILE_CORRECTION","AUTO_CAMERA_ROLL_CORRECTION","AUTO_VERTICAL_PERSPECTIVE_CORRECTION"].includes(qa.geometry))):
       (qa.qa_checks?.GEOMETRY_UNCHANGED!=="PASS"||
        qa.geometry!=="IDENTITY_NO_CORRECTION")))throw Error("technical_QA_proof_HOLD:GEOMETRY_CONTRACT");
  if((!job.correction_plan&&qa.technical_version!=="AUTO_TECH_MASTER_V2"))throw Error("technical_QA_proof_HOLD:PROCESSOR_VERSION");
  if((!job.correction_plan&&(!ao||!ag||!ap||!ph)))throw Error("technical_QA_proof_HOLD:STAGE_PROOFS_MISSING");
  if((!job.correction_plan&&(
       ao?.engine!=="AUTO_PROFILED_OPTICS_V2"||ao?.HDR_applied!==false||
       ao?.generative_processing!==false||
       !opticsStage(opticsDistortion)||!opticsStage(opticsCA)||!opticsStage(opticsVignette)||
       qa.qa_checks?.AUTO_LENS_DISTORTION_CORRECTED!==opticsQa(opticsDistortion)||
       qa.qa_checks?.AUTO_CA_CORRECTED!==opticsQa(opticsCA)||
       qa.qa_checks?.AUTO_VIGNETTING_CORRECTED!==opticsQa(opticsVignette)||
       qa.qa_checks?.AUTO_OPTICS_CORRECTED!==opticsQa(opticsDistortion)||
       qa.qa_checks?.AUTO_OPTICS_PROFILE_VERIFIED!==(ao?.profile_verified===true?"PASS":"HOLD")||
       (opticsDistortion?.correction_basis==="MEASURED_PLUMB_LINES"&&!radialProof)||
       ((["APPLIED","NO_CHANGE_NEEDED"].includes(opticsDistortion?.status)&&!radialProof||
          ["APPLIED","NO_CHANGE_NEEDED"].includes(opticsCA?.status)||
          ["APPLIED","NO_CHANGE_NEEDED"].includes(opticsVignette?.status))&&ao?.profile_verified!==true)||
       (opticsDistortion?.status==="APPLIED"&&(
          !Number.isFinite(opticsDistortion?.crop_area_fraction)||
          opticsDistortion.crop_area_fraction<0||opticsDistortion.crop_area_fraction>.20
       ))||
       (opticsCA?.status==="APPLIED"&&(
          !Number.isFinite(opticsCA?.shift_p9999_px)||
          !Number.isFinite(opticsCA?.invalid_coordinate_fraction)||
          opticsCA.invalid_coordinate_fraction>.002
       ))||
       (opticsVignette?.status==="APPLIED"&&(
          !Number.isFinite(opticsVignette?.gain_p999)||
          opticsVignette.gain_p999>1.55||
          !Number.isFinite(opticsVignette?.clipped_pixel_fraction)||
          opticsVignette.clipped_pixel_fraction>.006
       ))
     )))throw Error("technical_QA_proof_HOLD:OPTICS_PROOF");
  if((autoRoll&&(
       qa.qa_checks?.AUTO_GEOMETRY_CORRECTED!=="PASS"||
       ag?.engine!=="AUTO_CAMERA_ROLL_SAFE_CROP_V1"||
       ag?.geometry_transform!=="AUTO_CAMERA_ROLL_CORRECTION"||
       ag?.HDR_applied!==false||ag?.generative_processing!==false||
       !Number.isFinite(ag?.vertical_residual_before_deg)||
       !Number.isFinite(ag?.vertical_residual_after_deg)||
       Math.abs(ag.vertical_residual_after_deg)>.40||
       Math.abs(ag.vertical_residual_after_deg)>=Math.abs(ag.vertical_residual_before_deg)*.40||
       !Number.isFinite(ag?.crop_area_fraction)||ag.crop_area_fraction<0||ag.crop_area_fraction>.15||
       !Number.isFinite(ag?.lost_salient_edge_fraction)||ag.lost_salient_edge_fraction>.055||
       (ag?.invalid_border_fraction!==0&&!fullExtentProof(ag))||
       !Number.isFinite(ag?.changed_mean_absolute_fraction)||
       ag.changed_mean_absolute_fraction<.003||
       !Array.isArray(ag?.operations)||ag.operations.length===0
     )))throw Error("technical_QA_proof_HOLD:ROLL_PROOF");
  if((autoPerspective&&(
       qa.qa_checks?.AUTO_VERTICAL_PERSPECTIVE_CORRECTED!=="PASS"||
       ap?.engine!=="AUTO_VERTICAL_PERSPECTIVE_V1"||
       ap?.geometry_transform!=="AUTO_VERTICAL_PERSPECTIVE_CORRECTION"||
       ap?.HDR_applied!==false||ap?.generative_processing!==false||
       !Number.isFinite(ap?.crop_area_fraction)||ap.crop_area_fraction<0||ap.crop_area_fraction>.30||
       !Number.isFinite(ap?.invalid_border_fraction)||ap.invalid_border_fraction<0||
       (ap.invalid_border_fraction>.00002&&(
         ap.canvas_policy_version!==3||ap.canvas_review?.status!=="BACKGROUND_FILLED"||
         ap.canvas_review?.source_extent_preserved!==true||
         ap.canvas_review?.blank_pixels_excluded_from_geometry_QA!==true||
         ap.canvas_review?.generative_fill!==false||
         ap.canvas_review?.background_fraction!==ap.invalid_border_fraction||
         ap.canvas_review?.background_fraction>.45||ap.crop_area_fraction!==0||
         JSON.stringify(ap.canvas_review?.background_rgb16)!=="[32768,32768,32768]"||
         !Array.isArray(ap.canvas_review?.projected_source_corners_norm)||
         ap.canvas_review.projected_source_corners_norm.length!==4||
         !ap.canvas_review.projected_source_corners_norm.every(p=>Array.isArray(p)&&p.length===2&&p.every(x=>Number.isFinite(x)&&x>=0&&x<=1))
       ))||
       !Number.isFinite(ap?.max_corner_drift_fraction)||ap.max_corner_drift_fraction>.19||
       !Number.isFinite(ap?.vertical_residual_after_deg)||Math.abs(ap.vertical_residual_after_deg)>.45||
       (ap?.facade_frontality_changed===true&&(
         ap.frontality_review?.status!=="APPLIED"||
         ap.frontality_review?.intent!=="FRONT_CANDIDATE"||
         ap.frontality_review?.after?.status!=="NO_CHANGE_NEEDED"||
         !Number.isFinite(ap.frontality_review?.before?.p90_deg)||
         !Number.isFinite(ap.frontality_review?.after?.p90_deg)||
         ap.frontality_review.after.p90_deg>.30||
         ap.frontality_review.after.p90_deg>=ap.frontality_review.before.p90_deg*.75||
         ap.horizontal_depth_preserved_by_design!==false||
         !ap.operations?.some(op=>op.op==="POST_VERTICAL_FRONT_ALIGNMENT")
       ))||
       !Number.isFinite(ap?.changed_mean_absolute_fraction)||ap.changed_mean_absolute_fraction<.002||
       !Array.isArray(ap?.operations)||ap.operations.length===0
     )))throw Error("technical_QA_proof_HOLD:PERSPECTIVE_PROOF");
  if((!job.correction_plan&&(
       !["APPLIED","NO_CHANGE_NEEDED","HOLD"].includes(String(ao?.status||""))||
       !["APPLIED","NO_CHANGE_NEEDED","HOLD"].includes(String(ag?.status||""))||
       !["APPLIED","NO_CHANGE_NEEDED","HOLD"].includes(String(ap?.status||""))||
       !["APPLIED","NO_CHANGE_NEEDED","HOLD"].includes(String(ph?.status||""))||
       ph?.engine!=="AUTO_NEUTRAL_PHOTOMETRY_V1"||
       ph?.HDR_applied!==false||ph?.generative_processing!==false||
       ph?.local_tone_mapping!==false||
       (ph?.policy_version===2&&(
         ph.policy!=="EVIDENCE_ONLY_V2"||
         ph.status!=="HOLD"||ph.exposure_status!=="HOLD"||ph.color_status!=="HOLD"||
         ph.exposure_ev!==0||ph.changed_mean_absolute_fraction!==0||
         !Array.isArray(ph.gain_rgb)||ph.gain_rgb.length!==3||ph.gain_rgb.some(x=>x!==1)||
         !Array.isArray(ph.operations)||ph.operations.length!==0||
         ph.decision!=="PRESERVE_SOURCE_TONE_AND_COLOR"||
         ph.evidence?.assessment!=="OBSERVATION_ONLY"||
         ph.evidence?.exposure_reference_verified!==false||
         ph.evidence?.neutral_reference_verified!==false
       ))||
       (ph?.policy_version===3&&(
         ph.policy!=="BOUNDED_SCENE_PHOTOMETRY_V3"||
         ph.status!=="APPLIED"||
         !["APPLIED","HOLD"].includes(ph.exposure_status)||
         !["APPLIED","HOLD"].includes(ph.color_status)||
         !Number.isFinite(ph.exposure_ev)||ph.exposure_ev<0||ph.exposure_ev>.50||
         !Array.isArray(ph.gain_rgb)||ph.gain_rgb.length!==3||ph.gain_rgb.some(x=>!Number.isFinite(x)||x<.97||x>1.03)||
         (ph.exposure_status==="APPLIED")!==(ph.exposure_ev>0)||
         (ph.color_status==="APPLIED")!==ph.gain_rgb.some(x=>x!==1)||
         ph.decision!=="BOUNDED_CORRECTION_PENDING_VISUAL_QA"||
         ph.evidence?.assessment!=="BOUNDED_HEURISTIC_NOT_CALIBRATED"||
         !["FRONTAL","PSEUDO_FRONTAL","ANGLE"].includes(ph.evidence?.scene_type)||
         ph.evidence?.exposure_reference_verified!==false||ph.evidence?.neutral_reference_verified!==false||
         ph.evidence?.exposure_analysis?.fusion!==false||
         ph.evidence?.exposure_analysis?.recovers_missing_detail!==false||
         !Number.isFinite(ph.evidence?.new_clipped_fraction)||ph.evidence.new_clipped_fraction<0||ph.evidence.new_clipped_fraction>.001||
         ph.evidence.new_clipped_fraction!==ph.clipped_pixel_fraction||
         ph.evidence?.applied_exposure_ev!==ph.exposure_ev||
         JSON.stringify(ph.evidence?.applied_gain_rgb)!==JSON.stringify(ph.gain_rgb)||
         (ph.color_status==="APPLIED"&&!(ph.evidence?.neutral_vote_tiles>=6))||
         !Array.isArray(ph.operations)||ph.operations.some(o=>!["GLOBAL_LINEAR_EXPOSURE","GLOBAL_BOUNDED_RGB_GAIN"].includes(o?.op))
       ))||
       (ph?.status==="APPLIED"&&(
         !Number.isFinite(ph?.changed_mean_absolute_fraction)||ph.changed_mean_absolute_fraction<.0015||
         !Number.isFinite(ph?.clipped_pixel_fraction)||ph.clipped_pixel_fraction>.006||
         !Array.isArray(ph?.operations)||ph.operations.length===0
       ))
     )))throw Error("technical_QA_proof_HOLD:PHOTOMETRY_PROOF");
  if((parentPhoto&&(qa.correction?.photometric_policy!=="EXPLICIT_PARENT_MASTER_V2"||
       qa.correction?.geometry_reference!=="VERIFIED_PARENT_MASTER"||
       qa.correction?.photometric_parameters?.exposure!==job.correction_plan.photometric_parameters?.exposure||
       JSON.stringify(qa.correction?.photometric_parameters?.color)!==JSON.stringify(job.correction_plan.photometric_parameters?.color)||
       qa.parent_input_sha256!==job.correction_plan.parent_master_sha256||
       qa.qa_checks?.PARENT_MASTER_SHA256!=="PASS"||qa.qa_checks?.PARENT_GEOMETRY_PRESERVED!=="PASS"||
       qa.geometry!==job.correction_plan.parent_context.geometry||
       qa.width!==job.correction_plan.parent_context.width||qa.height!==job.correction_plan.parent_context.height||
       !Number.isFinite(qa.correction?.clipped_pixel_fraction)||qa.correction.clipped_pixel_fraction>.001||
       !Number.isFinite(qa.correction?.new_black_fraction)||qa.correction.new_black_fraction>.001)))throw Error("technical_QA_proof_HOLD:PARENT_PHOTOMETRY_PROOF");
  if(!SHA.test(qa.master_sha256||""))throw Error("technical_QA_proof_HOLD:MASTER_HASH");
  if(!Number.isInteger(qa.master_bytes))throw Error("technical_QA_proof_HOLD:MASTER_SIZE_TYPE");
  if(qa.master_bytes<200000)throw Error("technical_QA_proof_HOLD:MASTER_SIZE_MIN");
  if(job.correction_plan){
    const p=job.correction_plan,q=qa.correction;
    const checks=[
      ["RESULT_STATUS",()=>qa.correction_status==="APPLIED"],
      ["PARENT_JOB",()=>q?.parent_job_id===p.parent_job_id],
      ["PARENT_SHA256",()=>q?.parent_master_sha256===p.parent_master_sha256],
      ["REMARKS_SHA256",()=>q?.remarks_sha256===p.remarks_sha256],
      ["MASTER_CHANGED",()=>qa.master_sha256!==p.parent_master_sha256],
      ["PIXEL_CHANGE_RANGE",()=>Number.isFinite(q?.changed_mean_absolute_fraction)&&q.changed_mean_absolute_fraction>=.003&&q.changed_mean_absolute_fraction<=.99],
      ["OPERATIONS_PRESENT",()=>Array.isArray(q?.operations)&&q.operations.length>=1],
      ["CORRECTION_STATUS",()=>q?.correction_status==="APPLIED"],
      ["AUTO_FRONT_EVIDENCE",()=>p.anchor_mode!=="AUTO_FRONT"||(q?.anchor_mode==="AUTO_FRONT"&&q?.correction_class==="AUTO_INFERRED_PROJECTIVE"&&!!q?.automatic_anchor_evidence?.residual_QA)],
      ["GEOMETRY_TRANSFORM",()=>q?.geometry_transform===(geometryPlan?"CONTROLLED_PROJECTIVE_WARP":"IDENTITY")],
      ["PERSPECTIVE_CORRECTED",()=>!geometryPlan||q?.perspective_corrected===true],
      ["OFF_PLANE_REVIEW",()=>!geometryPlan||q?.off_plane_geometry_review_required===true],
      ["SOURCE_QUAD",()=>!geometryPlan||q?.source_quad_norm?.length===4],
      ["FULL_EXTENT_OR_BORDER",()=>!geometryPlan||(Number.isFinite(q?.invalid_border_fraction)&&q.invalid_border_fraction>=0&&(q.invalid_border_fraction<=.001||fullExtentProof(q)))],
      ["DISPLACEMENT_LIMIT",()=>!geometryPlan||(Number.isFinite(q?.max_normalized_displacement)&&q.max_normalized_displacement<=.18)],
      ["HDR_ABSENT",()=>q?.HDR_applied===false],
      ["NO_GENERATION",()=>q?.generative_processing===false]
    ];
    const failures=checks.filter(([,ok])=>!ok()).map(([name])=>name);
    if(failures.length)throw Error("technical_QA_proof_HOLD:REVISION_PROOF:"+failures.join(","));
  }
  if(qa.geometry!==(parentPhoto?job.correction_plan.parent_context.geometry:geometryPlan?"CONTROLLED_PROJECTIVE_WARP":autoPerspective?"AUTO_VERTICAL_PERSPECTIVE_CORRECTION":autoRoll?"AUTO_CAMERA_ROLL_CORRECTION":autoOptics?"AUTO_LENS_PROFILE_CORRECTION":"IDENTITY_NO_CORRECTION"))throw Error("technical_QA_proof_HOLD:GEOMETRY_CONTRACT:MODE");
  if(![8,16].includes(qa.source_signal_bits)||!Number.isInteger(qa.width)||qa.width<320||!Number.isInteger(qa.height)||qa.height<320)throw Error("technical_QA_proof_HOLD:SOURCE_KIND:DIMENSIONS_OR_SIGNAL");
  if(qa.master_key!=="tropicana-park/editorial-jobs/"+id+"/technical/master16.tif")throw Error("technical_QA_proof_HOLD:MASTER_HASH:OUTPUT_KEY");
  if(!SHA.test(String(qa.preview_sha256||""))||!Number.isSafeInteger(qa.preview_bytes)||qa.preview_bytes<4||qa.preview_bytes>64*1024*1024)throw Error("technical_QA_proof_HOLD:TIFF_READBACK:PREVIEW_PROOF");
  return qa;
}
