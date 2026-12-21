import {readTechnicalCandidate,diagnosticStatus} from "./editorial_diagnostic_protocol.js";
import {spatialHandoffGate} from "./spatial_handoff_gate.mjs";
import {validateSpatialArtifactHeads,validateSpatialReceiptSemantics,validateNativeProtectionMaskStream,validateNativeUncertaintyMaskStream,validatePoseUnknownMaskStream,buildSpatialCandidate,buildSpatialApproval} from "./spatial_candidate_transaction.mjs";
import {SPATIAL_UPLOAD_POLICY,SPATIAL_UPLOAD_TTL_MS,SPATIAL_UPLOAD_ARTIFACTS,validateSpatialUploadIntentRequest,buildSpatialUploadIntent,spatialUploadDescriptor,constantTimeHexEqual} from "./spatial_artifact_upload.mjs";
import {geometryExperienceStatus,geometryExperiencePreview,recordGeometryExperienceFeedback,acceptGeometryCandidate,readCandidateReview} from "./editorial_geometry_experience.js";
import {fullExtentProof} from "./editorial_full_extent_proof.js";
// Per-upload Editorial Photo records. Historical DSC09818/V9/V10 artifacts are never mutated.
import {canvasPlan,readCanvasState,canvasOutputVerified,canvasGeometryConsentValid} from "./editorial_canvas_fill.js";
import {analyzeScene,scenePending,sceneForStatus} from "./editorial_scene_intelligence.js";
const ROOT = "tropicana-park/editorial-jobs/";
const idOK = id => /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(String(id||""));
const json = (x,status=200) => Response.json(x,{status,headers:{"cache-control":"private, no-store","x-content-type-options":"nosniff"}});
const key = (id,name) => ROOT+id+"/"+name;
const SHA = /^[0-9a-f]{64}$/;
const DEFECT_TYPES=Object.freeze(["geometry","exposure","color","detail","materials","other"]);
const MAX_UPLOAD=8*1024*1024;

const LOCKS = Object.freeze({geometry:"HARD",perspective:"HARD",composition:"HARD",architecture:"HARD",materials:"HARD",identity:"HARD",source:"IMMUTABLE",hdr:"PROHIBITED",generation:"HUMAN_QA_FIRST"});
const hash = async bytes => [...new Uint8Array(await crypto.subtle.digest("SHA-256",bytes))].map(v=>v.toString(16).padStart(2,"0")).join("");
const shaBytes=hex=>Uint8Array.from(String(hex).match(/.{2}/g)||[],h=>parseInt(h,16)).buffer;
const hex=bytes=>[...new Uint8Array(bytes)].map(v=>v.toString(16).padStart(2,"0")).join("");
const randomHex=length=>{const bytes=new Uint8Array(length);crypto.getRandomValues(bytes);return hex(bytes.buffer)};


export async function createEditorialIntakeJob(env,session,{filename,mime,source_key,source_sha256,bytes,
  parent_job_id=null,root_job_id=null,revision_num=1,inherit_access_hash=null,
  correction_plan=null,geometry_retry_reference_sha256=null,accepted_review_context=null}) {
  const id=crypto.randomUUID();
  const token=crypto.randomUUID().replaceAll("-","")+crypto.randomUUID().replaceAll("-","");
  const stamp=new Date().toISOString();
  const record={
    schema:1,job_id:id,owner_session_id:session.id,
    access_hash:inherit_access_hash||await hash(new TextEncoder().encode(token)),
    parent_job_id,root_job_id,revision_num,correction_plan,geometry_retry_reference_sha256,accepted_review_context,
    project:"tropicana-park",filename:String(filename||"image").slice(0,128),
    mime,source_key,source_sha256,source_bytes:bytes,created_at:stamp,
    status:parent_job_id?"QUEUED":"AWAITING_TECH_PROCESSING",stage:parent_job_id?"revision_queued":"source_stored",progress:parent_job_id?0:null,
    message:"Файл сохранён. Техническая обработка ещё не запущена.",
    locks:LOCKS,auto_generation:false,technical_master_ready:false
  };
  await env.TROPICANA_EDITORIAL_R2.put(key(id,"job.json"),JSON.stringify(record),{httpMetadata:{contentType:"application/json"}});
  return {...record,job_token:inherit_access_hash?null:token};
}

async function owned(request,env,url,authorizeSession,id) {
  if(!idOK(id))return null;
  const obj=await env.TROPICANA_EDITORIAL_R2.get(key(id,"job.json"));
  if(!obj)return null;
  const job=await obj.json();
  if(job.job_id!==id)return null;
  const session=await authorizeSession(request,url,env);
  const sameSession=!!session&&job.owner_session_id===session.id;
  const bearer=String(request.headers.get("x-editorial-job-token")||"");
  const tokenOK=/^[a-f0-9]{64}$/.test(bearer)&&!!job.access_hash&&
    (await hash(new TextEncoder().encode(bearer)))===job.access_hash;
  if(!sameSession&&!tokenOK)return null;
  return {job,session:session&&sameSession?session:{id:job.owner_session_id},auth_mode:sameSession?"SESSION":"JOB_TOKEN"};
}

// Only a trusted technical processor with R2 write access can publish QA evidence.
// Uploading a JPEG does not manufacture a 16-bit RAW-derived technical master.

function approvedGeometryStandard(ap){
  const f=ap?.guide_fit,q=ap?.guide_output_qa,a=ap?.geometry_acceptance;
  if(!f||!q||a?.policy!=="GEO001_VISUAL_STANDARD_V1"||a.status!=="PASS"||a.decision!=="AUTO_ACCEPTED")return false;
  const le=(n,m)=>Number.isFinite(n)&&n>=0&&n<=m;
  const metrics=(v,m,p,x)=>!!v&&le(v.median_deg,m)&&le(v.p90_deg,p)&&le(v.max_deg,x);
  const ids=f.primary_pair?.ids||[],rows=q.measurements||[],support=f.independent_support_ids||[];
  if(!Array.isArray(ids)||!Array.isArray(rows)||!Array.isArray(support)||ids.length!==2||new Set(ids).size!==2)return false;
  const active=rows.filter(r=>r.vertical_qa===true),measured=active.filter(r=>r.redetected===true);
  const strong=active.filter(r=>r.classification==="CORROBORATED_VERTICAL_CANDIDATE"),sm=strong.filter(r=>r.redetected===true);
  const byId=new Map(measured.map(r=>[r.id,r])),projected=new Map((f.projected_guides||[]).map(r=>[r.id,r]));
  const h=f.horizon||{},hq=q.horizon||{},ind=hq.independent_output||{};
  const before=q.all_before,after=q.all_after,ex=q.excluded_ids||[],fex=f.source_angle_filter?.excluded_ids||[];
  const weak=measured.filter(r=>Number.isFinite(r.residual_deg)&&r.residual_deg>1.55);
  const diagnosticOk=weak.length>0&&metrics(after,.45,1.65,2.25)&&
    weak.every(r=>r.classification==="UNCLASSIFIED"&&le(r.residual_deg,2.25)&&Number.isFinite(r.before_deg)&&
      le(r.residual_deg,r.before_deg)&&le(projected.get(r.id)?.residual_deg,2.25)&&
      Math.abs(r.residual_deg-projected.get(r.id).residual_deg)<=.6)&&
    weak.length<=.15*measured.length&&Math.abs(Math.max(...weak.map(r=>r.residual_deg))-after.max_deg)<1e-6&&
    f.primary_zero_lock?.status==="PASS";
  return f.fit_basis==="CORROBORATED"&&ids.every(i=>byId.get(i)?.classification==="CORROBORATED_VERTICAL_CANDIDATE"&&le(byId.get(i)?.residual_deg,.45)&&le(projected.get(i)?.residual_deg,.15))&&
    new Set(support.filter(i=>!ids.includes(i))).size>=6&&metrics(f.independent_support_metrics,.45,1.25,1.55)&&metrics(f.corroborated_projected_metrics,.45,1.25,1.55)&&
    active.length>=8&&sm.length>=8&&measured.length>=.75*active.length&&sm.length>=.75*strong.length&&new Set(sm.map(r=>r.band)).size>=2&&
    (metrics(after,.45,1.25,1.55)||diagnosticOk)&&metrics(q.corroborated_after,.45,1.25,1.55)&&Number.isFinite(before?.median_deg)&&before.median_deg>0&&after.median_deg<=.20*before.median_deg&&
    h.status==="AGREES"&&le(Math.abs(h.projected_line?.tilt_deg),.45)&&
    ((hq.status==="PASS"&&le(Math.abs(hq.output_line?.tilt_deg),.45)&&le(hq.residual_pitch_deg,1.05))||
      (hq.status==="HOLD"&&ind.status==="UNVERIFIED"&&ind.reason==="MATCHED_FAMILY_INSUFFICIENT"))&&
    Array.isArray(ex)&&Array.isArray(fex)&&JSON.stringify([...new Set(ex)].sort())===JSON.stringify([...new Set(fex)].sort())&&
    !ids.some(i=>ex.includes(i))&&new Set(rows.map(r=>r.id)).size===rows.length;
}

async function verifiedTech(env,job) {
  const proof=await env.TROPICANA_EDITORIAL_R2.get(key(job.job_id,"technical/qa.json"));
  if(!proof)return null;
  let q;try{q=await proof.json()}catch{return null}
  const sourceKind=String(q?.source_kind||"RASTER");
  const expected=key(job.job_id,"technical/master16.tif");
  const geom=job.correction_plan?.type==="GEOMETRY_FACADE_QUAD_V1";
  const parentPhoto=job.correction_plan?.photometric_policy==="EXPLICIT_PARENT_MASTER_V2";
  const parentSpatial=parentPhoto&&job.correction_plan.parent_context?.geometry!=="IDENTITY_NO_CORRECTION";
  const ao=q.auto_optics_correction,ag=q.auto_geometry_correction;
  const ap=q.auto_vertical_perspective_correction,ph=q.auto_photometric_correction;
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
  if(q.job_id!==job.job_id||q.source_sha256!==job.source_sha256||
     q.technical_status!=="TECHNICAL_QA_PASS"||q.HDR_applied!==false||
     q.virtual_exposures!==false||q.local_HDR!==false||
     q.qa_checks?.HDR_ABSENT!=="PASS"||
     q.qa_checks?.SOURCE_SHA256!=="PASS"||
     !["RASTER","CAMERA_RAW"].includes(sourceKind)||
     (sourceKind==="CAMERA_RAW"&&(
       q.raw_decoder!=="rawpy-0.28.0/LibRaw"||
       q.qa_checks?.RAW_CAMERA_WB_APPLIED!=="PASS"||
       !Array.isArray(q.raw_camera_white_balance)||q.raw_camera_white_balance.length<3||
       q.base_color_management?.status!=="CAMERA_WB_APPLIED"||
       !SHA.test(String(q.source_preview_sha256||""))||
       !Number.isInteger(q.source_preview_bytes)||q.source_preview_bytes<10000
     ))||
     (geom?
       (q.qa_checks?.GEOMETRY_TRANSFORM_EVIDENCED!=="PASS"||
        q.qa_checks?.GEOMETRY_UNCHANGED!=="NOT_APPLICABLE"):
       (autoSpatial||parentSpatial)?
       (q.qa_checks?.GEOMETRY_TRANSFORM_EVIDENCED!=="PASS"||
        q.qa_checks?.GEOMETRY_UNCHANGED!=="NOT_APPLICABLE"):
       q.qa_checks?.GEOMETRY_UNCHANGED!=="PASS")||
     (!job.correction_plan&&q.technical_version!=="AUTO_TECH_MASTER_V2")||
     (!job.correction_plan&&(!ao||!ag||!ap||!ph))||
     (!job.correction_plan&&(
       ao?.engine!=="AUTO_PROFILED_OPTICS_V2"||ao?.HDR_applied!==false||
       ao?.generative_processing!==false||
       !opticsStage(opticsDistortion)||!opticsStage(opticsCA)||!opticsStage(opticsVignette)||
       q.qa_checks?.AUTO_LENS_DISTORTION_CORRECTED!==opticsQa(opticsDistortion)||
       q.qa_checks?.AUTO_CA_CORRECTED!==opticsQa(opticsCA)||
       q.qa_checks?.AUTO_VIGNETTING_CORRECTED!==opticsQa(opticsVignette)||
       q.qa_checks?.AUTO_OPTICS_CORRECTED!==opticsQa(opticsDistortion)||
       q.qa_checks?.AUTO_OPTICS_PROFILE_VERIFIED!==(ao?.profile_verified===true?"PASS":"HOLD")||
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
     ))||
     (autoRoll&&(
       q.qa_checks?.AUTO_GEOMETRY_CORRECTED!=="PASS"||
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
     ))||
     (autoPerspective&&(
       q.qa_checks?.AUTO_VERTICAL_PERSPECTIVE_CORRECTED!=="PASS"||
       !["AUTO_VERTICAL_PERSPECTIVE_V1","GUIDE_CAMERA_ROTATION_V1"].includes(ap?.engine)||
       (ap?.engine==="GUIDE_CAMERA_ROTATION_V1"&&(
         ap.guide_policy!=="FIXED_GEOMETRY_GUIDES_V1"||
         !/^[a-f0-9]{64}$/.test(ap.guide_registry_sha256||"")||
         ap.guide_fit?.registry_sha256!==ap.guide_registry_sha256||
         ap.guide_fit?.target_orientation_deg!==90||
         (ap.guide_fit?.model_gate!=="PASS"&&!approvedGeometryStandard(ap))||
         !Array.isArray(ap.guide_fit?.primary_pair?.ids)||ap.guide_fit.primary_pair.ids.length!==2||
         new Set(ap.guide_fit.primary_pair.ids).size!==2||
         !Array.isArray(ap.guide_fit?.independent_support_ids)||ap.guide_fit.independent_support_ids.length<6||
         ap.guide_fit.independent_support_ids.some(id=>ap.guide_fit.primary_pair.ids.includes(id))||
         ap.guide_fit?.source_angle_filter?.policy!=="SOURCE_VERTICAL_ANGLE_ENVELOPE_V1"||
         ap.guide_fit.source_angle_filter.stage!=="POST_OPTICS_PRE_WARP"||
         !Array.isArray(ap.guide_fit.source_angle_filter.excluded_ids)||
         ap.guide_fit.source_angle_filter.excluded_ids.some(id=>ap.guide_fit.primary_pair.ids.includes(id)||ap.guide_fit.independent_support_ids.includes(id))||
         !Array.isArray(ap.guide_output_qa?.excluded_ids)||
         JSON.stringify([...ap.guide_fit.source_angle_filter.excluded_ids].sort())!==JSON.stringify([...ap.guide_output_qa.excluded_ids].sort())||
         !Array.isArray(ap.guide_fit.source_angle_filter.records)||
         !ap.guide_fit.source_angle_filter.records.every(r=>Number.isFinite(r.signed_angle_deg)&&Number.isFinite(r.expected_vertical_angle_deg)&&Number.isFinite(r.angle_limit_deg)&&Number.isFinite(r.deviation_from_vp_deg)&&(
           ap.guide_fit.source_angle_filter.excluded_ids.includes(r.id)?
             r.role==="INCLINED_PLANE_HYPOTHESIS"&&Math.abs(r.signed_angle_deg)>r.angle_limit_deg&&r.deviation_from_vp_deg>3:
             r.role==="VERTICAL_CANDIDATE"))||
         ap.guide_fit?.horizon?.policy!=="INDEPENDENT_HORIZONTAL_VANISHING_FAMILIES_V1"||
         !["AGREES","INFERRED_ONLY"].includes(ap.guide_fit.horizon.status)||
         ap.guide_fit.horizon.other_perspective_lines_horizontalized!==false||
         !Number.isFinite(ap.guide_fit.horizon.projected_line?.tilt_deg)||
         Math.abs(ap.guide_fit.horizon.projected_line.tilt_deg)>.45||
         (ap.guide_fit.horizon.status==="AGREES"&&!approvedGeometryStandard(ap)&&(
           ap.guide_output_qa?.horizon?.status!=="PASS"||
           !Number.isFinite(ap.guide_output_qa.horizon.output_line?.tilt_deg)||
           Math.abs(ap.guide_output_qa.horizon.output_line.tilt_deg)>.45||
           !Number.isFinite(ap.guide_output_qa.horizon.residual_pitch_deg)||
           ap.guide_output_qa.horizon.residual_pitch_deg>1.05
         ))||
         (ap.guide_fit.horizon.status==="INFERRED_ONLY"&&ap.guide_output_qa?.horizon?.status!=="UNVERIFIED")||
         ap.guide_output_qa?.source_registry_sha256!==ap.guide_registry_sha256||
         (ap.guide_output_qa?.status!=="PASS"&&!approvedGeometryStandard(ap))||
         ap.guide_output_qa?.method!=="INDEPENDENT_OUTPUT_LSD_SPATIAL_MATCH"||
         ap.guide_output_qa?.corroborated_after?.count<8||
         !Number.isFinite(ap.guide_output_qa?.corroborated_after?.max_deg)||
         (!approvedGeometryStandard(ap)&&(
           ap.guide_output_qa.corroborated_after.max_deg>1.2||
           ap.guide_output_qa.corroborated_after.p90_deg>1.05||
           ap.guide_output_qa.corroborated_after.median_deg>.45||
           !Array.isArray(ap.guide_output_qa?.bands)||ap.guide_output_qa.bands.length<3||
           !ap.guide_output_qa.bands.every(b=>b.status==="PASS"&&b.count===b.measured_count)))||
         ap.crop_area_fraction!==0||ap.horizontal_depth_preserved_by_design!==true||
         ap.facade_frontality_changed!==false
       ))||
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
     ))||
     (!job.correction_plan&&(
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
         !Number.isFinite(ph.exposure_ev)||ph.exposure_ev<0||ph.exposure_ev>(sourceKind==="CAMERA_RAW"&&ph.evidence?.dark_raw_headroom?.policy==="DARK_RAW_GLOBAL_GAIN_V1"&&ph.evidence.dark_raw_headroom.vertical_tracks>=8&&ph.evidence.dark_raw_headroom.horizontal_lines>=20&&ph.evidence?.lighting_profile==="LOW_KEY_ARCHITECTURE_CANDIDATE"&&ph.evidence?.scene_basis==="MEASURED_ARCHITECTURE_HYPOTHESIS"&&ph.gain_rgb?.every(x=>x===1)&&ph.evidence?.display_luminance_percentiles?.p50>.003&&ph.evidence.display_luminance_percentiles.p50<=.035&&ph.evidence.display_luminance_percentiles.p95>.065&&ph.evidence.display_luminance_percentiles.p95<.22&&ph.evidence.display_luminance_percentiles.p99<.35&&ph.evidence.source_saturated_fraction<.001&&ph.evidence.display_luminance_percentiles.p95-ph.evidence.display_luminance_percentiles.p50>.05?1.5:.50)||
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
         (ph.evidence?.lighting_profile==="LOW_KEY_ARCHITECTURE_CANDIDATE"&&(ph.color_status!=="HOLD"||ph.exposure_reason!=="LOW_KEY_ARCHITECTURE_HEADROOM"||!["SOURCE_BOUND_SEMANTIC","MEASURED_ARCHITECTURE_HYPOTHESIS"].includes(ph.evidence?.scene_basis)))||
         !Array.isArray(ph.operations)||ph.operations.some(o=>!["GLOBAL_LINEAR_EXPOSURE","GLOBAL_BOUNDED_RGB_GAIN"].includes(o?.op))
       ))||
       (ph?.status==="APPLIED"&&(
         !Number.isFinite(ph?.changed_mean_absolute_fraction)||ph.changed_mean_absolute_fraction<.0015||
         !Number.isFinite(ph?.clipped_pixel_fraction)||ph.clipped_pixel_fraction>.006||
         !Array.isArray(ph?.operations)||ph.operations.length===0
       ))
     ))||
     q.qa_checks?.TIFF_READBACK!=="PASS"||
     (job.correction_plan&&(
       q.correction_status!=="APPLIED"||
       q.correction?.parent_job_id!==job.correction_plan.parent_job_id||
       q.correction?.parent_master_sha256!==job.correction_plan.parent_master_sha256||
       q.correction?.remarks_sha256!==job.correction_plan.remarks_sha256||
       q.master_sha256===job.correction_plan.parent_master_sha256||
       (!Number.isFinite(q.correction?.changed_mean_absolute_fraction)||
        q.correction.changed_mean_absolute_fraction<.003||
        q.correction.changed_mean_absolute_fraction>.99)||
       !Array.isArray(q.correction?.operations)||
       q.correction.operations.length<1||
       q.correction?.correction_status!=="APPLIED"||
       q.correction?.geometry_transform!==(geom?"CONTROLLED_PROJECTIVE_WARP":"IDENTITY")||
        (job.correction_plan.frontal_review_focus==="UPPER_AND_LOWER_HORIZONTALS"&&
       !["upper","lower"].every(band=>{
         const v=q.correction?.automatic_anchor_evidence?.residual_QA?.horizontal_bands?.[band];
         return Number.isInteger(v?.support)&&v.support>=3&&Number.isFinite(v.before_p90_deg)&&
           v.before_p90_deg>=0&&Number.isFinite(v.after_p90_deg)&&v.after_p90_deg>=0&&
           v.after_p90_deg<=Math.min(.70,Math.max(.35,v.before_p90_deg+.15));
       }))||
     (job.correction_plan.anchor_mode==="AUTO_FRONT"&&(q.correction?.anchor_mode!=="AUTO_FRONT"||q.correction?.correction_class!=="AUTO_INFERRED_PROJECTIVE"||!q.correction?.automatic_anchor_evidence?.residual_QA))||
       (geom&&(q.correction?.perspective_corrected!==true||
               q.correction?.off_plane_geometry_review_required!==true||
               (q.correction?.invalid_border_fraction>.001&&!fullExtentProof(q.correction))||
               !Number.isFinite(q.correction?.max_normalized_displacement)||
               q.correction.max_normalized_displacement>.18))||
       q.correction?.generative_processing!==false
     ))||
     (parentPhoto&&(q.correction?.photometric_policy!=="EXPLICIT_PARENT_MASTER_V2"||
       q.correction?.geometry_reference!=="VERIFIED_PARENT_MASTER"||
       q.correction?.photometric_parameters?.exposure!==job.correction_plan.photometric_parameters?.exposure||
       JSON.stringify(q.correction?.photometric_parameters?.color)!==JSON.stringify(job.correction_plan.photometric_parameters?.color)||
       q.qa_checks?.PARENT_MASTER_SHA256!=="PASS"||q.qa_checks?.PARENT_GEOMETRY_PRESERVED!=="PASS"||
       !Number.isFinite(q.correction?.clipped_pixel_fraction)||q.correction.clipped_pixel_fraction>.001||
       !Number.isFinite(q.correction?.new_black_fraction)||q.correction.new_black_fraction>.001||
       q.parent_input_sha256!==job.correction_plan.parent_master_sha256||
       q.width!==job.correction_plan.parent_context.width||q.height!==job.correction_plan.parent_context.height))||
     q.geometry!==(parentPhoto?job.correction_plan.parent_context.geometry:geom?"CONTROLLED_PROJECTIVE_WARP":
        autoPerspective?"AUTO_VERTICAL_PERSPECTIVE_CORRECTION":
        autoRoll?"AUTO_CAMERA_ROLL_CORRECTION":
        autoOptics?"AUTO_LENS_PROFILE_CORRECTION":"IDENTITY_NO_CORRECTION")||
     ![8,16].includes(q.source_signal_bits)||
     !Number.isInteger(q.width)||q.width<320||
     !Number.isInteger(q.height)||q.height<320||
     q.master_bit_depth!==16||
     q.master_key!==expected||!SHA.test(String(q.master_sha256||""))||
     !Number.isInteger(q.master_bytes)||q.master_bytes<200000)return null;
  const head=await env.TROPICANA_EDITORIAL_R2.head(expected);
  if(!head||head.size!==q.master_bytes||head.httpMetadata?.contentType!=="image/tiff"||
     head.customMetadata?.sha256!==q.master_sha256||
     !head.checksums?.sha256||hex(head.checksums.sha256)!==q.master_sha256)return null;
  const first=await env.TROPICANA_EDITORIAL_R2.get(expected,{range:{offset:0,length:4}});
  if(!first)return null;
  const signature=new Uint8Array(await first.arrayBuffer());
  const tiff=signature.length===4&&(
    (signature[0]===73&&signature[1]===73&&(signature[2]===42||signature[2]===43)&&signature[3]===0)||
    (signature[0]===77&&signature[1]===77&&signature[2]===0&&(signature[3]===42||signature[3]===43))
  );
  if(!tiff)return null;
  return q;
}
async function revisionLink(env,id){
  const o=await env.TROPICANA_EDITORIAL_R2.get(key(id,"rework/revision.json"));
  return o?o.json():null;
}
async function decision(env,id) {
  const o=await env.TROPICANA_EDITORIAL_R2.get(key(id,"technical/decision.json"));
  return o?o.json():null;
}
// The approved canvas result is a separate immutable output, never a rewrite of TECH.
function finalMaster(job,q,canvas){
  if(!q)return null;
  if(!canvas&&[q.correction,q.auto_vertical_perspective_correction,q.auto_geometry_correction].some(fullExtentProof))return null;
  if(!canvas)return {...q,output_kind:"TECH_MASTER",handoff_record:"handoff.json",preview_key:key(job.job_id,"technical/fullres-preview.jpg")};
  if(canvas.can_download!==true||canvas.decision!=="APPROVED"||canvas.master_sha256!==q.master_sha256||!canvas.proof)return null;
  const p=canvas.proof,folder="canvas-fill/"+canvas.run_id+"/";
  return {...q,master_key:key(job.job_id,folder+"filled16.tif"),master_sha256:p.output_sha256,master_bytes:p.output_bytes,
    preview_key:key(job.job_id,folder+"preview.jpg"),preview_sha256:p.preview_sha256,preview_bytes:p.preview_bytes,
    output_kind:"CANVAS_FILLED",canvas_run_id:canvas.run_id,parent_master_sha256:q.master_sha256,handoff_record:folder+"handoff.json"};
}
// Final results are immutable project artifacts, independent of the MG4K staging buffer.
function projectResultKey(job,output){
  return ROOT.replace(/editorial-jobs\/$/,"results/")+job.job_id+"/"+output.master_sha256+".tif";
}
async function projectResultExists(env,job,output){
  if(!output)return false;
  const target=await env.TROPICANA_EDITORIAL_R2.head(projectResultKey(job,output));
  return !!(target&&target.size===output.master_bytes&&target.httpMetadata?.contentType==="image/tiff"&&
    target.customMetadata?.editorial_job_id===job.job_id&&target.customMetadata?.sha256===output.master_sha256&&
    hex(target.checksums?.sha256||new ArrayBuffer(0))===output.master_sha256);
}
async function saveProjectResult(env,job,output){
  if(!output)return {ok:false,error:"approved_final_output_required"};
  const dest=projectResultKey(job,output);
  if(await projectResultExists(env,job,output))return {ok:true,key:dest,idempotent:true};
  const source=await env.TROPICANA_EDITORIAL_R2.get(output.master_key);
  if(!source||source.size!==output.master_bytes||source.httpMetadata?.contentType!=="image/tiff"||
      hex(source.checksums?.sha256||new ArrayBuffer(0))!==output.master_sha256)return {ok:false,error:"project_result_source_integrity"};
  await env.TROPICANA_EDITORIAL_R2.put(dest,source.body,{onlyIf:new Headers({"If-None-Match":"*"}),sha256:shaBytes(output.master_sha256),
    httpMetadata:{contentType:"image/tiff"},customMetadata:{sha256:output.master_sha256,editorial_job_id:job.job_id,source_sha256:job.source_sha256,output_kind:output.output_kind,qa_status:"APPROVED",filename:job.filename||"image"}});
  return await projectResultExists(env,job,output)?{ok:true,key:dest}:{ok:false,error:"project_result_verification_failed"};
}
async function trySaveProjectResult(env,job,output){
  try{return await saveProjectResult(env,job,output)}catch{return {ok:false,error:"project_result_save_failed"};}
}
async function availability(env,job) {
  const q=await verifiedTech(env,job),d=await decision(env,job.job_id);
  const approved=!!(q&&d&&d.decision==="APPROVED"&&d.master_sha256===q.master_sha256&&d.source_sha256===q.source_sha256);
  // Geometry warnings are not technical-integrity failures; never count a warning consent as geometry approval.
  const canAcceptCanvasWarning=!approved&&!!canvasPlan(q,job)&&geometryHoldReason(q)==="FRONTAL_AXES_UNCONFIRMED";
  const warningObject=canAcceptCanvasWarning?await env.TROPICANA_EDITORIAL_R2.get(key(job.job_id,"technical/canvas-warning.json")):null;
  const warning=warningObject?await warningObject.json().catch(()=>null):null;
  const canvasWarning=canAcceptCanvasWarning&&canvasGeometryConsentValid(warning,job,q);
  const canvas=await readCanvasState(env,job);
  const output=approved?finalMaster(job,q,canvas):null;
  const projectSaved=await projectResultExists(env,job,output);
  const [spatialCandidateObject,spatialApprovalObject]=await Promise.all([
    env.TROPICANA_EDITORIAL_R2.get(key(job.job_id,"spatial/candidate.json")),
    env.TROPICANA_EDITORIAL_R2.get(key(job.job_id,"spatial/approval.json"))
  ]);
  let spatialCandidate=null,spatialApproval=null;
  try{
    spatialCandidate=spatialCandidateObject?await spatialCandidateObject.json():null;
    spatialApproval=spatialApprovalObject?await spatialApprovalObject.json():null;
  }catch{}
  const spatialCandidateSha=SHA.test(String(spatialCandidateObject?.customMetadata?.sha256||""))?
    spatialCandidateObject.customMetadata.sha256:null;
  let imported=null;
  if(output&&env.TEMP_BUFFER_R7){
    const record=await env.TROPICANA_EDITORIAL_R2.get(key(job.job_id,output.handoff_record));
    if(record){
      const m=await record.json();
      const target=m.schema===2&&m.master_sha256===output.master_sha256&&m.generation_authorized===false
        ?await env.TEMP_BUFFER_R7.head(m.mg4k_master_key):null;
      if(target&&target.size===output.master_bytes&&target.customMetadata?.technical_master_sha256===output.master_sha256&&hex(target.checksums?.sha256||new ArrayBuffer(0))===output.master_sha256)
        imported=m;
    }
  }
  const processObject=await env.TROPICANA_EDITORIAL_R2.get(key(job.job_id,"processing-state.json"));
  let processing=null;
  if(processObject){try{processing=await processObject.json()}catch{}}
  const autoHold=!!(job.correction_plan&&processing?.status==="HOLD");
  const revision=await revisionLink(env,job.job_id);
  const isRaw=job.mime==="application/x-camera-raw";
  const previewStateObject=isRaw?await env.TROPICANA_EDITORIAL_R2.get(key(job.job_id,"preview-state.json")):null;
  let previewState=null;
  if(previewStateObject){try{previewState=await previewStateObject.json()}catch{}}
  const previewHead=isRaw?await env.TROPICANA_EDITORIAL_R2.head(key(job.job_id,"preview/source-preview.jpg")):null;
  const previewReady=!isRaw||!!(previewState?.status==="READY"&&
    previewState.source_sha256===job.source_sha256&&
    previewHead&&previewHead.size===previewState.preview_bytes&&
    previewHead.httpMetadata?.contentType==="image/jpeg"&&
    previewHead.customMetadata?.sha256===previewState.preview_sha256&&
    previewHead.customMetadata?.source_sha256===job.source_sha256&&
    previewHead.checksums?.sha256&&hex(previewHead.checksums.sha256)===previewState.preview_sha256);
  return {q,d,approved,imported,processing,revision,autoHold,previewReady,previewState,canvas,output,projectSaved,
    spatialCandidate,spatialCandidateSha,spatialApproval,canAcceptCanvasWarning,canvasWarning};
}
// A successful TIFF readback is not proof of corrected camera geometry.
function measuredGeometryHold(q){
  if(!q)return false;
  if(q.final_plumb_line_review?.status==="RESIDUAL_CURVATURE_DETECTED"||q.auto_optics_correction?.plumb_line_review?.status==="RESIDUAL_CURVATURE_DETECTED")return true;
  if(q.correction?.perspective_corrected===true)return false;
  const vp=q.auto_vertical_perspective_correction;
  if(vp?.engine==="GUIDE_CAMERA_ROTATION_V1"&&vp.status==="HOLD")return true;
  if(vp?.status==="HOLD"&&/SAFE_CROP|CANVAS_LIMIT/.test(vp.reason||"")&&vp.evidence?.angular_support_ratio>=.80)return true;
  const frontal=vp?.frontality_review;
  if(q.auto_geometry_analysis?.semantic_advice?.mode==="MAIN_PLANE"&&!(frontal?.intent==="FRONT_CANDIDATE"&&["APPLIED","NO_CHANGE_NEEDED"].includes(frontal.status)))return true;
  if(frontal?.intent==="FRONT_CANDIDATE"&&frontal.status==="HOLD")return true;
  const a=q.auto_geometry_analysis,v=a?.verticals;
  const intent=a?.scene?.intent;
  // Strong distributed evidence of residual tilt must not be hidden by UNKNOWN scene classification.
  const uncorrected=q.auto_geometry_correction?.status!=="APPLIED"&&vp?.status!=="APPLIED";
  const protectedScene=a?.semantic_advice?.mode==="PRESERVE_DEPTH"&&["PORTRAIT","REPORTAGE","PANORAMA","LANDSCAPE","STAGE"].includes(a.semantic_advice.type);
  if(!protectedScene&&uncorrected&&vp?.status==="HOLD"&&v?.status==="HOLD"&&
      (a?.vertical_track_count||0)>=6&&v.spatial_x_span>=.30&&v.spatial_y_span>=.25&&
      Number.isFinite(v.median_tilt_deg)&&Math.abs(v.median_tilt_deg)>=.75)return true;
  if(!protectedScene&&uncorrected&&a?.evidence_ensemble&&
      (a.vertical_track_count||0)>=6&&v?.spatial_x_span>=.30&&v?.spatial_y_span>=.25&&
      ((v?.status==="CANDIDATE_FOR_VALIDATION"&&Math.abs(v.median_tilt_deg)>=.55)||
       (vp?.evidence?.method==="DISTRIBUTED_TRACK_CONSENSUS_V1"&&a.vertical_p90_abs_deg>=1.5)))return true;
  if(!["ANGLE","FRONT_CANDIDATE"].includes(intent)||v?.status!=="CANDIDATE_FOR_VALIDATION")return false;
  return Number.isFinite(v.median_tilt_deg)&&Math.abs(v.median_tilt_deg)>.55&&
    q.auto_geometry_correction?.status!=="APPLIED"&&q.auto_vertical_perspective_correction?.status!=="APPLIED";
}
function geometryHoldReason(q){
  if(!measuredGeometryHold(q))return null;
  if(q.final_plumb_line_review?.status==="RESIDUAL_CURVATURE_DETECTED"||q.auto_optics_correction?.plumb_line_review?.status==="RESIDUAL_CURVATURE_DETECTED")return "RESIDUAL_CURVATURE";
  const vp=q.auto_vertical_perspective_correction;
  if(q.auto_geometry_analysis?.semantic_advice?.mode==="MAIN_PLANE"||vp?.frontality_review?.intent==="FRONT_CANDIDATE"&&vp.frontality_review.status==="HOLD")return "FRONTAL_AXES_UNCONFIRMED";
  if(vp?.status==="HOLD"&&/SAFE_CROP|CANVAS_LIMIT/.test(vp.reason||""))return "FULL_EXTENT_LIMIT";
  return "VERTICALS_UNCONFIRMED";
}
// The pre-roll scene label is not authoritative after projective correction.
function effectiveGeometryIntent(q){
  const before=q?.auto_geometry_analysis?.scene?.intent||"UNKNOWN";
  const semantic=q?.auto_geometry_analysis?.semantic_advice;
  if(semantic?.mode==="PRESERVE_DEPTH")return semantic.type==="ANGLE"||["AXIAL_INTERIOR","PERSPECTIVE_INTERIOR"].includes(semantic.type)?"ANGLE":"UNKNOWN";
  const pitch=q?.auto_vertical_perspective_correction;
  const after=pitch?.status==="APPLIED"?pitch.frontality_review?.intent:null;
  if(before==="ANGLE"||after==="ANGLE")return "ANGLE";
  return after==="FRONT_CANDIDATE"?"FRONT_CANDIDATE":before==="FRONT_CANDIDATE"&&(!after||after==="FRONT_CANDIDATE")?"FRONT_CANDIDATE":"UNKNOWN";
}
function canGeometryRetry(job,a){
  if(a.revision||a.approved||(job.revision_num||1)>=12)return false;
  if(!a.q&&job.parent_job_id&&["HOLD","FAILED"].includes(a.processing?.status))return true;
  if(a.autoHold&&job.correction_plan?.type==="GEOMETRY_FACADE_QUAD_V1")return true;
  if(!a.q)return false;
  if(a.d&&!(a.d.decision==="REWORK_REQUESTED"&&a.d.categories?.length===1&&a.d.categories[0]==="geometry"))return false;
  const vp=a.q.auto_vertical_perspective_correction;
  if(vp?.status==="APPLIED"&&!vp.frontality_review)return true;
  if(vp?.frontality_review?.status==="HOLD"||vp?.status==="HOLD"&&/SAFE_CROP|CANVAS_LIMIT/.test(vp.reason||""))return true;
  if(a.d?.decision==="REWORK_REQUESTED"&&effectiveGeometryIntent(a.q)!=="FRONT_CANDIDATE")return true;
  if(effectiveGeometryIntent(a.q)==="ANGLE"&&a.q.auto_geometry_analysis)return true;
  if(measuredGeometryHold(a.q))return true;
  if(a.q.auto_geometry_correction?.policy_version===2)return false;
  return measuredGeometryHold(a.q)||(!a.d&&!a.q.auto_geometry_correction&&(job.revision_num||1)===1)||
    (a.q.auto_geometry_analysis?.scene?.intent==="ANGLE");
}
function sourceVerification(job,a){
  const q=a.q,checks=q?.qa_checks||{};
  // This is a truthful record of automated checks, NOT an approval of photo quality.
  const shaOK=checks.SOURCE_SHA256==="PASS"&&q?.source_sha256===job.source_sha256;
  const rasterOK=shaOK&&[8,16].includes(q?.source_signal_bits)&&
    Number.isInteger(q?.width)&&Number.isInteger(q?.height)&&
    q.width>=320&&q.height>=320;
  const autoLevelled=rasterOK&&checks.AUTO_GEOMETRY_CORRECTED==="PASS";
  const autoPerspective=rasterOK&&checks.AUTO_VERTICAL_PERSPECTIVE_CORRECTED==="PASS";
  const optics=q?.auto_optics_correction||null;
  const distortion=optics?.distortion||null;
  const ca=optics?.chromatic_aberration||null;
  const vignette=optics?.vignetting||null;
  const autoOptics=rasterOK&&checks.AUTO_LENS_DISTORTION_CORRECTED==="PASS";
  const geometryModified=rasterOK&&checks.GEOMETRY_TRANSFORM_EVIDENCED==="PASS"&&
    q.geometry==="CONTROLLED_PROJECTIVE_WARP";
  const geometryUnchanged=rasterOK&&checks.GEOMETRY_UNCHANGED==="PASS"&&
    q.geometry==="IDENTITY_NO_CORRECTION";
  return {
    status:shaOK&&rasterOK?"TECHNICAL_PASS":q?"INCOMPLETE_EVIDENCE":"PENDING",
    sha256_status:shaOK?"PASS":q?"NOT_CONFIRMED":"PENDING",
    raster_status:rasterOK?"PASS":q?"NOT_CONFIRMED":"PENDING",
    geometry_preservation:measuredGeometryHold(q)?"GEOMETRY_HOLD":q?.correction?.geometry_reference==="VERIFIED_PARENT_MASTER"&&q.geometry!=="IDENTITY_NO_CORRECTION"?"CORRECTED_PENDING_HUMAN_QA":geometryModified?"CORRECTED_PENDING_HUMAN_QA":
      autoPerspective?"AUTO_PERSPECTIVE_PENDING_HUMAN_QA":
      autoLevelled?"AUTO_LEVELLED_PENDING_HUMAN_QA":
      autoOptics?"AUTO_OPTICS_PENDING_HUMAN_QA":
      geometryUnchanged?"PASS":q?"NOT_CONFIRMED":"PENDING",
    mime:job.mime,source_bytes:job.source_bytes,
    source_sha256:job.source_sha256,
    source_kind:q?.source_kind||"RASTER",
    raw_decoder:q?.raw_decoder||null,
    width:rasterOK?q.width:null,height:rasterOK?q.height:null,
    signal_bits:rasterOK?q.source_signal_bits:null,
    alpha_handling:rasterOK?(q.alpha_handling||"none"):null,
    optical_profile:checks.AUTO_OPTICS_PROFILE_VERIFIED==="PASS"?"VERIFIED":
      optics?"HOLD_PROFILE_NOT_VERIFIED":"NOT_PERFORMED",
    optical_correction:distortion?.status==="APPLIED"?"PROFILE_APPLIED_PENDING_VISUAL_QA":
      distortion?.status==="NO_CHANGE_NEEDED"?"NO_CHANGE_NEEDED":
      distortion?.status==="HOLD"?"HOLD_UNCALIBRATED":"NOT_PERFORMED",
    optical_correction_reason:distortion?.reason||null,
    plumb_line_review:q?.final_plumb_line_review||null,
    frontal_lock_review:q?.final_frontal_review||null,
    optical_plumb_line_review:optics?.plumb_line_review||null,
    optical_profile_strength:distortion?.profile_strength??distortion?.profile_stage?.profile_strength??null,
    residual_radial_correction:optics?.residual_radial_correction||null,
    chromatic_aberration:ca?.status==="APPLIED"?"PROFILE_APPLIED_PENDING_VISUAL_QA":
      ca?.status==="NO_CHANGE_NEEDED"?"NO_CHANGE_NEEDED":
      ca?.status==="HOLD"?"HOLD":"NOT_PERFORMED",
    chromatic_aberration_reason:ca?.reason||null,
    vignetting:vignette?.status==="APPLIED"?"PROFILE_APPLIED_PENDING_VISUAL_QA":
      vignette?.status==="NO_CHANGE_NEEDED"?"NO_CHANGE_NEEDED":
      vignette?.status==="HOLD"?"HOLD":"NOT_PERFORMED",
    vignetting_reason:vignette?.reason||null,
    perspective_correction:geometryModified?"CONTROLLED_PROJECTIVE_PENDING_VISUAL_QA":
      autoPerspective?"AUTO_VERTICAL_PERSPECTIVE_PENDING_VISUAL_QA":
      autoLevelled?"AUTO_CAMERA_ROLL_PENDING_VISUAL_QA":"NOT_PERFORMED",
    exposure_correction:q?.auto_photometric_correction?.exposure_status||"NOT_PERFORMED",
    photometric_policy:q?.auto_photometric_correction?.policy||null,
    photometric_evidence:q?.auto_photometric_correction?.evidence||null,
    exposure_correction_reason:q?.auto_photometric_correction?.exposure_reason||null,
    color_correction_reason:q?.auto_photometric_correction?.color_reason||null,
    color_correction:q?.source_kind==="CAMERA_RAW"&&checks.RAW_CAMERA_WB_APPLIED==="PASS"?
      (q?.auto_photometric_correction?.color_status==="APPLIED"?"CAMERA_WB_PLUS_RESIDUAL_APPLIED":
       q?.auto_photometric_correction?.color_status==="NO_CHANGE_NEEDED"?"CAMERA_WB_APPLIED":
       "CAMERA_WB_APPLIED_RESIDUAL_HOLD"):
      q?.auto_photometric_correction?.color_status||"NOT_PERFORMED",
    visual_review:a.d?.decision==="APPROVED"?"INCLUDED_IN_APPROVED_TECH_QA":
      a.d?.decision==="REWORK_REQUESTED"?"REWORK_REQUESTED":"PENDING_HUMAN_QA",
    verified_proof_sha:q?.master_sha256||null
  };
}
function rejectedPreviewVerified(obj,job){
 return !!(obj&&obj.size>=4&&obj.size<=64*1024*1024&&obj.httpMetadata?.contentType==="image/jpeg"&&
 obj.customMetadata?.kind==="UNVERIFIED_TECH_PREVIEW"&&obj.customMetadata?.job_id===job.job_id&&
 obj.customMetadata?.source_sha256===job.source_sha256&&SHA.test(obj.customMetadata?.sha256||"")&&
 obj.checksums?.sha256&&hex(obj.checksums.sha256)===obj.customMetadata.sha256);
}
const LIVE_STAGE_NAMES=["optics","photometry","geometry","rejected"];
function stagePreviewKey(job,stage){return key(job.job_id,stage==="rejected"?"diagnostics/rejected-preview.jpg":"diagnostics/stage-"+stage+".jpg");}
async function stagePreviewEvidence(env,job,stage){
 if(!LIVE_STAGE_NAMES.includes(stage))return null;
 const h=await env.TROPICANA_EDITORIAL_R2.head(stagePreviewKey(job,stage)),m=h?.customMetadata;
 const valid=stage==="rejected"?rejectedPreviewVerified(h,job):h&&h.size>=4&&h.size<=8*1024*1024&&
   h.httpMetadata?.contentType==="image/jpeg"&&m?.kind==="TECH_STAGE_PREVIEW"&&m.job_id===job.job_id&&
   m.source_sha256===job.source_sha256&&m.stage===stage&&SHA.test(m.sha256||"")&&h.checksums?.sha256&&hex(h.checksums.sha256)===m.sha256;
 return valid?{stage,sha256:m.sha256,bytes:h.size,operation_status:m.operation_status||"UNVERIFIED"}:null;
}
async function stageReview(env,job,evidence){
 if(!evidence)return null;
 const o=await env.TROPICANA_EDITORIAL_R2.get(key(job.job_id,"diagnostics/stage-review-"+evidence.stage+".json"));
 const r=o?await o.json().catch(()=>null):null;
 return r?.policy==="TECH_STAGE_VISUAL_ACCEPTANCE_V1"&&r.job_id===job.job_id&&r.source_sha256===job.source_sha256&&
   r.preview_sha256===evidence.sha256&&r.stage===evidence.stage&&r.decision==="ACCEPTED"?r:null;
}
// A draft is a checksum-verified TIFF, not an approval or a handoff.
async function draftMaster(env,job,a){
  if(a.approved)return null;
  if(a.q)return {job,q:a.q,previous:false};
  if(!a.autoHold||!idOK(job.parent_job_id))return null;
  const obj=await env.TROPICANA_EDITORIAL_R2.get(key(job.parent_job_id,"job.json"));
  const parent=obj?await obj.json().catch(()=>null):null;
  if(parent?.job_id!==job.parent_job_id||parent.owner_session_id!==job.owner_session_id||
     parent.access_hash!==job.access_hash||parent.source_sha256!==job.source_sha256||
     (parent.root_job_id||parent.job_id)!==(job.root_job_id||job.job_id))return null;
  const q=await verifiedTech(env,parent);
  if(!q||job.correction_plan?.parent_master_sha256!==q.master_sha256)return null;
  return {job:parent,q,previous:true};
}
const FRONT_FEEDBACK=new Set(["UPPER_RIGHT_DOWN","UPPER_LEFT_DOWN","UPPER_RESIDUAL"]);
const geometryFeedbackKey=job=>key(job.root_job_id||job.job_id,"technical/geometry-feedback.json");
async function geometryFeedback(env,job){
  const obj=await env.TROPICANA_EDITORIAL_R2.get(geometryFeedbackKey(job));
  const value=obj?await obj.json().catch(()=>null):null;
  return value?.source_sha256===job.source_sha256&&value.owner_session_id===job.owner_session_id&&FRONT_FEEDBACK.has(value.label)?value:null;
}
// Open, user-facing operation report. A valid TIFF is not evidence that
// geometry or photometry changed; each status comes from its own proof.
function processingSummary(job,a){
  const q=a.q;if(!q)return null;
  const checks=q.qa_checks||{},obs=q.auto_geometry_analysis||{},v=obs.verticals||{};
  const p=q.auto_vertical_perspective_correction||{},r=q.auto_geometry_correction||{};
  const o=q.auto_optics_correction||{},ph=q.auto_photometric_correction||{};
  const adaptive=q.adaptive_geometry_review||null;
  const explicit=q.correction?.perspective_corrected===true;
  const inherited=q.correction?.geometry_reference==="VERIFIED_PARENT_MASTER";
  const params=q.correction?.photometric_parameters||{};
  const own=(k)=>Object.prototype.hasOwnProperty.call(params,k);
  const proofStatus=(s)=>s==="PASS"||s==="APPLIED"?"APPLIED":s==="NO_CHANGE_NEEDED"?"NO_CHANGE_NEEDED":s==="HOLD"?"UNCONFIRMED":"NOT_PERFORMED";
  const rows=[];
  const add=(id,label,status,detail="")=>rows.push({id,label,status,detail});
  const deg=x=>Number.isFinite(x)?Math.abs(x).toFixed(2)+"°":null;
  const ev=x=>Number.isFinite(x)?(x>0?"+":"")+x.toFixed(2)+" EV":"";
  const reason={
    VERTICAL_VP_UNSTABLE:"Точка схода вертикалей нестабильна",
    ROBUST_VP_NO_DISTRIBUTED_CONSENSUS:"Нет согласованной группы вертикалей",
    VERTICAL_VP_TOO_CLOSE_FOR_SAFE_RECTIFICATION:"Слишком сильная перспектива для безопасной автокоррекции",
    INDEPENDENT_VERTICAL_SUPPORT_INSUFFICIENT:"Недостаточно независимых опорных линий",
    CAMERA_ROLL_UNCERTAIN_OR_LARGE:"Наклон камеры не подтверждён или слишком велик",
    VERTICAL_DIRECTION_ROLL_TOO_HIGH:"Поворот камеры превышает безопасный предел",
    FRONT_RESIDUAL_QA_FAILED:"Не пройдена проверка горизонталей фасада",
    FRONT_HORIZONTAL_EVIDENCE_HOLD:"Недостаточно подтверждённых горизонталей",
    SEMANTIC_PROTECT_COMPOSITION:"Ракурс намеренно сохранён",
    OPTICS_METADATA_INCOMPLETE:"Нет проверенных данных объектива",
    HISTOGRAM_DOES_NOT_ESTABLISH_EXPOSURE_ERROR:"Нет доказанной ошибки экспозиции",
    LOW_CHROMA_DOES_NOT_ESTABLISH_NEUTRAL_REFERENCE:"Нет подтверждённой нейтральной поверхности",
    NO_VERIFIED_PHOTOMETRIC_REFERENCE:"Нет надёжного светового или цветового эталона",
    MIXED_NIGHT_LIGHT_PRESERVED:"Сохранён характер ночного освещения"
  };
  const explain=(code,fallback)=>reason[code]||fallback;
  add("source","Исходник",proofStatus(checks.SOURCE_SHA256),"Проверка целостности оригинала");
  if(q.source_kind==="CAMERA_RAW")add("raw","Проявка RAW",proofStatus(checks.RAW_CAMERA_WB_APPLIED),"Баланс камеры; яркость предпросмотра не является отдельной экспокоррекцией");
  add("optics","Дисторсия объектива",proofStatus(checks.AUTO_LENS_DISTORTION_CORRECTED),explain(o.distortion?.reason,"По проверенному профилю или измеренным линиям"));
  add("ca","Хроматические аберрации",proofStatus(checks.AUTO_CA_CORRECTED),explain(o.chromatic_aberration?.reason,""));
  add("vignette","Виньетирование",proofStatus(checks.AUTO_VIGNETTING_CORRECTED),explain(o.vignetting?.reason,""));
  const intent=effectiveGeometryIntent(q),semantic=obs.semantic_advice||{};
  const sceneName={FRONT_CANDIDATE:"Близкий к фронтальному",ANGLE:"Перспективный"}[intent]||
    ({AXIAL_INTERIOR:"Осевой интерьер",PERSPECTIVE_INTERIOR:"Перспективный интерьер",PORTRAIT:"Портрет",REPORTAGE:"Репортаж",PANORAMA:"Панорама",LANDSCAPE:"Пейзаж",STAGE:"Сцена"}[semantic.type]);
  add("scene","Тип ракурса",sceneName?"MEASURED":obs.status?"UNCONFIRMED":"NOT_PERFORMED",sceneName||"Ракурс достоверно не определён");
  const tilt=deg(v.median_tilt_deg),residual=deg(p.status==="APPLIED"?p.vertical_residual_after_deg:r.vertical_residual_after_deg);
  const verticalApplied=explicit||p.status==="APPLIED"||r.status==="APPLIED";
  const verticalStatus=inherited?"PRESERVED":verticalApplied?"APPLIED":r.status==="NO_CHANGE_NEEDED"||p.status==="NO_CHANGE_NEEDED"?"NO_CHANGE_NEEDED":
    adaptive?.status==="PROTECTED"?"PRESERVED":p.status==="HOLD"||r.status==="HOLD"?"UNCONFIRMED":"NOT_PERFORMED";
  add("verticals","Вертикали",verticalStatus,inherited?"Геометрия предыдущего мастера сохранена":verticalApplied?(residual?"Остаточный наклон "+residual:"Проверено геометрической трансформацией"):
    [tilt?"Измеренный наклон "+tilt:"",explain(r.reason||p.reason,verticalStatus==="UNCONFIRMED"?"Коррекция не подтверждена":"")].filter(Boolean).join(" · "));
  const front=p.frontality_review||{},regional=q.final_frontal_review||{};
  const partial=front.status==="HOLD"||regional.status==="WARNING";
  const perspectiveStatus=inherited?"PRESERVED":(explicit||p.status==="APPLIED")?(partial?"PARTIAL":"APPLIED"):
    partial&&p.status==="NO_CHANGE_NEEDED"?"PARTIAL":
    adaptive?.status==="PROTECTED"?"PRESERVED":p.status==="NO_CHANGE_NEEDED"?"NO_CHANGE_NEEDED":p.status==="HOLD"?"UNCONFIRMED":"NOT_PERFORMED";
  add("perspective","Перспектива",perspectiveStatus,inherited?"Без изменения ракурса":
    partial?"Не все геометрические критерии подтверждены":explain(p.reason,perspectiveStatus==="UNCONFIRMED"?"Безопасная трансформация не подтверждена":intent==="ANGLE"?"Глубинная перспектива сохранена":""));
  if(adaptive)add("retry","Повторный анализ",adaptive.attempt_count>1?"MEASURED":"NOT_APPLICABLE",
    adaptive.attempt_count>1?("Анализов: "+adaptive.attempt_count+" из "+adaptive.max_attempts+" · "+(adaptive.selected_attempt>1?"выбран вариант "+adaptive.selected_attempt:"сохранён первый безопасный результат")):"Дополнительные попытки не понадобились или ракурс защищён");
  add("exposure","Экспозиция",own("exposure")?"APPLIED":ph.exposure_status==="APPLIED"?"APPLIED":ph.exposure_status==="HOLD"?"PRESERVED":proofStatus(ph.exposure_status),
    own("exposure")?ev(params.exposure):ph.exposure_status==="APPLIED"?ev(ph.exposure_ev):explain(ph.exposure_reason,ph.exposure_status==="HOLD"?"Дополнительная коррекция не применена":""));
  const wb=checks.RAW_CAMERA_WB_APPLIED==="PASS";
  add("color","Баланс белого / цвет",own("color")||ph.color_status==="APPLIED"?"APPLIED":wb||ph.color_status==="HOLD"?"PRESERVED":proofStatus(ph.color_status),
    own("color")||ph.color_status==="APPLIED"?"Коэффициенты RGB: "+(own("color")?params.color:ph.gain_rgb||[]).join(" / "):wb?"Сохранён баланс камеры; дополнительной коррекции нет":explain(ph.color_reason,""));
  add("master","TIFF 16 бит",proofStatus(checks.TIFF_READBACK),"Файл проверен; это не подтверждение исправленной перспективы");
  const canvas=a.canvas;
  const needsCanvas=!!canvasPlan(q,job);
  add("canvas","Заполнение окружения",canvas?.decision==="APPROVED"&&canvas.can_download?"APPLIED":
    canvas?.active?"PROCESSING":canvas?.can_review?"REVIEW_REQUIRED":
    ["HOLD","FAILED"].includes(canvas?.status)?"UNCONFIRMED":needsCanvas?"PENDING":"NOT_APPLICABLE",
    needsCanvas?"Заполнение только по маске; отдельная приёмка":"");
  add("review","Визуальная приёмка",a.approved?"APPLIED":a.d?.decision==="REWORK_REQUESTED"?"REVIEW_REQUIRED":"PENDING",
    a.approved?"Утверждено пользователем":"Автоматическая проверка не заменяет визуальное утверждение");
  const hold=measuredGeometryHold(q);
  const incomplete=rows.some(x=>x.status==="UNCONFIRMED"||x.status==="PARTIAL");
  return {policy:"TECH_STAGE_REPORT_V1",processing_complete:true,
          quality:hold?"GEOMETRY_REVIEW_REQUIRED":incomplete?"REVIEW_REQUIRED":"VISUAL_REVIEW_REQUIRED",
          geometry_confirmed:!hold&&["APPLIED","NO_CHANGE_NEEDED"].includes(perspectiveStatus),
          attempts:adaptive?.attempts||[],rows};
}

// Infrastructure recovery is distinct from a creative rework. It never
// approves a TIFF or replaces an existing acceptance.
function recoverableTechnicalTimeout(a){
 return !a.q&&!a.d&&!a.revision&&a.processing?.status==="FAILED"&&
   a.processing?.error==="technical_processing_timeout";
}
async function canResumeTechnical(env,job,a){
 return recoverableTechnicalTimeout(a)&&!await env.TROPICANA_EDITORIAL_R2.head(key(job.job_id,"recovery/timeout-resume.json"));
}
function state(job,a) {
  // The producer may finish its work before the receiver verifies its R2 proof.
  // Never display "awaiting human QA" until the strict technical gate actually passes.
  const qaIntegrityHold=!a.q&&a.processing?.status==="AWAITING_HUMAN_QA";
  const status=qaIntegrityHold?"QA_INTEGRITY_HOLD":
    a.autoHold&&a.revision?"REVISION_CREATED":
    a.d?.decision==="REWORK_REQUESTED"?(a.revision?"REVISION_CREATED":"REWORK_REQUESTED"):a.d?.decision==="REJECTED"?"REJECTED":a.imported?"MG4K_MASTER_IMPORTED":a.approved?"TECH_MASTER_APPROVED":measuredGeometryHold(a.q)?"GEOMETRY_HOLD":a.q?"AWAITING_HUMAN_QA":a.processing?.status||job.status;
  return {
    ok:true,job_id:job.job_id,filename:job.filename,project:job.project,
    revision_num:job.revision_num||1,parent_job_id:job.parent_job_id||null,
    root_job_id:job.root_job_id||job.job_id,
    accepted_review_context:job.accepted_review_context||null,
    source_sha256:job.source_sha256,source_bytes:job.source_bytes,
    source_verification:sourceVerification(job,a),
    processing_summary:processingSummary(job,a),
    automatic_geometry_analysis:a.q?.auto_geometry_analysis?{
      status:a.q.auto_geometry_analysis.status,
      intent:effectiveGeometryIntent(a.q),
      initial_intent:a.q.auto_geometry_analysis.scene?.intent||"UNKNOWN",
      confidence:a.q.auto_geometry_analysis.scene?.confidence??null,
      vertical_lines:a.q.auto_geometry_analysis.vertical_inlier_count||0,
      vertical_tracks:a.q.auto_geometry_analysis.vertical_track_count??null,
      evidence_ensemble:a.q.auto_geometry_analysis.evidence_ensemble||null,
      vertical_tilt_deg:a.q.auto_geometry_analysis.verticals?.median_tilt_deg??null,
      tilt_status:a.q.auto_geometry_analysis.verticals?.status||"HOLD",
      perspective_applied:a.q?.auto_vertical_perspective_correction?.status==="APPLIED",
      perspective_residual_deg:a.q?.auto_vertical_perspective_correction?.vertical_residual_after_deg??null,
      perspective_status:a.q?.auto_vertical_perspective_correction?.status||"NOT_PERFORMED",
      perspective_reason:a.q?.auto_vertical_perspective_correction?.reason||null,
      frontality_review:a.q?.correction?.perspective_corrected===true?{status:"APPLIED",intent:"FRONT_CANDIDATE",evidence:a.q.correction.automatic_anchor_evidence?.residual_QA||null}:a.q?.auto_vertical_perspective_correction?.frontality_review||null,
      canvas_review:[a.q?.correction,a.q?.auto_vertical_perspective_correction,a.q?.auto_geometry_correction].find(x=>x?.canvas_review?.status==="BACKGROUND_FILLED")?.canvas_review||null,
      correction_applied:a.q?.auto_geometry_correction?.status==="APPLIED",
      correction_status:a.q?.auto_geometry_correction?.status||"NOT_PERFORMED",
      roll_correction_deg:a.q?.auto_geometry_correction?.camera_roll_correction_deg??null,
      residual_after_deg:a.q?.auto_geometry_correction?.vertical_residual_after_deg??null,
      crop_fraction:a.q?.auto_geometry_correction?.crop_area_fraction??null,
      crop_quality:"GEOMETRIC_ONLY_NOT_SEMANTIC",
      hold_reason:a.q?.auto_geometry_correction?.reason||null
    }:null,
    technical_correction:job.correction_plan?{
      requested:true,categories:job.correction_plan.categories,
      status:a.q?.correction_status||a.processing?.status||"QUEUED",
      evidence:a.q?.correction||null,
      geometry_correction:job.correction_plan.type==="GEOMETRY_FACADE_QUAD_V1"?
        (a.q?.correction_status==="APPLIED"?"CONTROLLED_PENDING_VISUAL_QA":"PENDING"):"NOT_PERFORMED",
      source_sha256:job.source_sha256,
      parent_master_sha256:job.correction_plan.parent_master_sha256
    }:null,
    status,stage:a.q?"technical_qa_ready":qaIntegrityHold?"technical_qa_integrity_hold":a.processing?.stage||job.stage,
    source_preview_ready:a.previewReady||!!(a.q&&a.q.source_kind==="CAMERA_RAW"),
    source_preview_status:job.mime==="application/x-camera-raw"?
      (a.previewState?.status||"PREPARING"):"READY",
    can_start_processing:!a.q&&!a.d&&!a.processing&&
      job.status==="AWAITING_TECH_PROCESSING"&&a.previewReady,
    can_recheck_integrity:qaIntegrityHold,
    destination_choices:[
      {id:"marins-mg4k",name:"MG4K — улучшение",enabled:true},
      {id:"marins-welcome-studio",name:"Студия приветствий",enabled:false,reason:"Приём TIFF не подключён"},
      {id:"marins-dynamo",name:"Динамо",enabled:false,reason:"Приём TIFF не подключён"},
      {id:"marins-photo-studio",name:"Подбор фотографий",enabled:false,reason:"Контур не опубликован"}
    ],
    progress:a.q?100:typeof a.processing?.progress==="number"?Math.min(99,a.processing.progress):!a.processing&&job.parent_job_id?0:null,
    progress_kind:a.q?"TECHNICAL_STAGE_COMPLETE":a.processing?.status==="PROCESSING"?"TECHNICAL_STAGE_MILESTONES":"NOT_MEASURED",
    message:a.q?.final_plumb_line_review?.status==="RESIDUAL_CURVATURE_DETECTED"||a.q?.auto_optics_correction?.plumb_line_review?.status==="RESIDUAL_CURVATURE_DETECTED"?"Обнаружена остаточная кривизна архитектурных линий. Мастер не допускается к утверждению.":
    a.d?.decision==="REWORK_REQUESTED"?
      "Мастер возвращён на доработку. Для фронтального фасада запустите автоисправление перспективы либо укажите 4 угла; для света и цвета доступен отдельный корректор.":
      measuredGeometryHold(a.q)?"Обработка завершена, геометрия не подтверждена. Доступен черновик для просмотра и скачивания.":
      a.q&&job.geometry_retry_reference_sha256===a.q.master_sha256?"Повторная коррекция не изменила мастер. Нового подтверждённого геометрического преобразования нет; проверьте остаточный дефект.":
      a.q?"Технический мастер готов; требуется визуальное утверждение QA.":
      qaIntegrityHold?"HOLD: технический TIFF сохранён, но проверка целостности не подтверждена. Откройте диагностику задания.":
      a.processing?.message||job.message,
    error:a.processing?.error||null,
    geometry_retry_unchanged:!!(a.q&&job.geometry_retry_reference_sha256&&a.q.master_sha256===job.geometry_retry_reference_sha256),
    // Read-only verified master lineage for local Spatial SIGN LOCK. No approval or generation authority.
    technical_master_ready:!!a.q,technical_qa:a.q?{
      master_sha256:a.q.master_sha256,preview_sha256:a.q.preview_sha256,master_bytes:a.q.master_bytes,bit_depth:16,HDR_applied:false,source_kind:a.q.source_kind||"RASTER",
      job_id:a.q.job_id,source_sha256:a.q.source_sha256,master_bit_depth:a.q.master_bit_depth,
      width:a.q.width,height:a.q.height,technical_status:a.q.technical_status,generative_processing:a.q.generative_processing
    }:null,
    locks:job.locks,approval:a.d?{decision:a.d.decision,at:a.d.at}:null,
    can_approve:!!a.q&&!a.d&&!measuredGeometryHold(a.q),can_operator_approve:!!a.q&&!a.d&&measuredGeometryHold(a.q),can_reject:!!a.q&&!a.d,
    can_rework:!!a.q&&!a.revision&&!a.approved&&(!a.d||a.d.decision==="REWORK_REQUESTED")&&(job.revision_num||1)<12,
    can_rework_accepted_master:a.approved&&!a.revision&&(job.revision_num||1)<12,
    can_retry_rework:!!a.q&&!a.revision&&a.d?.decision==="REWORK_REQUESTED"&&(job.revision_num||1)<12,
    can_upload_revision:(a.d?.decision==="REWORK_REQUESTED"||a.autoHold)&&!a.revision,
    geometry_hold:measuredGeometryHold(a.q),
    geometry_hold_reason:geometryHoldReason(a.q),
    frontal_rework_available:effectiveGeometryIntent(a.q)==="FRONT_CANDIDATE"&&!a.revision&&!a.approved&&(job.revision_num||1)<12&&(!a.d||(a.d.decision==="REWORK_REQUESTED"&&a.d.categories?.length===1&&a.d.categories[0]==="geometry")),
    can_auto_geometry_reprocess:canGeometryRetry(job,a),
    can_geometry_rework:!!a.q&&!a.revision&&(
      !a.d||(a.d.decision==="REWORK_REQUESTED"&&
      a.d.categories?.length===1&&a.d.categories[0]==="geometry")),
    can_auto_rework:a.d?.decision==="REWORK_REQUESTED"&&!a.revision&&
      Array.isArray(a.d.categories)&&a.d.categories.length>0&&
      a.d.categories.every(c=>c==="exposure"||c==="color"),
    auto_rework_hold_reason:a.d?.decision==="REWORK_REQUESTED"&&
      a.d.categories?.some(c=>c!=="exposure"&&c!=="color")?
      "Коррекция экспозиции здесь недоступна. Для фронтальной перспективы используйте отдельный автоматический или ручной геометрический инструмент.":"",
    rework:a.d?.decision==="REWORK_REQUESTED"?{categories:a.d.categories,note:a.d.note,at:a.d.at}:
      a.autoHold?{categories:job.correction_plan?.categories||[],
        note:"Коррекция остановлена. Повторите анализ сохранённого оригинала.",
        at:job.created_at}:null,
    next_revision_job_id:a.revision?.job_id||null,
    canvas_fill:a.canvas||null,
    canvas_fill_available:!!canvasPlan(a.q,job),
    can_accept_canvas_warning:a.canAcceptCanvasWarning&&!a.canvasWarning,
    canvas_geometry_warning:a.canvasWarning,
    can_canvas_fill:!!((a.approved||a.canvasWarning)&&canvasPlan(a.q,job)&&(!a.canvas||a.canvas.can_retry||a.canvas.can_reuse_donor)),
    can_download:a.approved,can_handoff:!!a.output&&!a.imported,
    project_saved:a.projectSaved===true,can_save_project:!!a.output&&!a.projectSaved,
    project_result_key:a.projectSaved?projectResultKey(job,a.output):null,
    handoff_output_kind:a.output?.output_kind||null,
    mg4k_imported:!!a.imported,
    mg4k_import_url:a.imported?"/?editorial_import="+encodeURIComponent(job.job_id):null,
    spatial_handoff:{registered:!!a.spatialCandidate,approved:!!(a.spatialCandidate&&a.spatialApproval),
      candidate_sha256:a.spatialCandidateSha||null,status:a.spatialApproval?"APPROVED":a.spatialCandidate?"MANUAL_APPROVAL_REQUIRED":"NOT_REGISTERED"},
    auto_generation:false
  };
}


// MG4K holds the approved immutable master in its own R2 storage.  No paid
// processor job is created and the imported TIFF is never passed to a model.
async function importIntoMg4k(env,job,q) {
  if(!env.TEMP_BUFFER_R7)return {error:"mg4k_storage_missing",code:503};
  const dest="editorial-imports/"+job.job_id+"/"+(q.output_kind==="CANVAS_FILLED"?"canvas-"+q.canvas_run_id+"-approved16.tif":"approved-master16.tif");
  const source=await env.TROPICANA_EDITORIAL_R2.get(q.master_key);
  if(!source||source.size!==q.master_bytes||source.httpMetadata?.contentType!=="image/tiff"||
    source.customMetadata?.sha256!==q.master_sha256||hex(source.checksums?.sha256||new ArrayBuffer(0))!==q.master_sha256)return {error:"technical_master_integrity_mismatch",code:409};
  const metadata={source_project:job.project,editorial_job_id:job.job_id,source_sha256:job.source_sha256,
    technical_master_sha256:q.master_sha256,qa_status:"APPROVED",generation_authorized:"false"};
  const committed=await env.TEMP_BUFFER_R7.put(dest,source.body,{
    onlyIf:new Headers({"If-None-Match":"*"}),sha256:shaBytes(q.master_sha256),
    httpMetadata:{contentType:"image/tiff"},customMetadata:metadata
  });
  const target=await env.TEMP_BUFFER_R7.head(dest);
  if(!target||target.size!==q.master_bytes||target.httpMetadata?.contentType!=="image/tiff"||
      target.customMetadata?.technical_master_sha256!==q.master_sha256||
      target.customMetadata?.editorial_job_id!==job.job_id||hex(target.checksums?.sha256||new ArrayBuffer(0))!==q.master_sha256)
    return {error:"mg4k_import_verification_failed",code:409};
  return {dest,size:target.size,created:!!committed};
}


// Called by the core MG4K paid job intake only on an explicit user click.
// The user-supplied LOCK form is not trusted: return the server-owned profile.
export async function verifyEditorialArtisticInput(env,id,bearer,bytes){
 if(!idOK(id)||!/^[a-f0-9]{64}$/.test(String(bearer||"")))
   throw Error("editorial_import_access_invalid");
 const r=await env.TROPICANA_EDITORIAL_R2.get(key(id,"job.json"));
 if(!r)throw Error("editorial_import_not_found");
 const job=await r.json();
 if(job.job_id!==id||(await hash(new TextEncoder().encode(bearer)))!==job.access_hash)
   throw Error("editorial_import_forbidden");
 const a=await availability(env,job);
 if(!a.approved||!a.imported||!a.q||a.d?.decision!=="APPROVED"||
    !["preview_reviewed","geometry","materials","no_hdr"].every(k=>a.d.visual_qa_checks?.[k]===true))
   throw Error("editorial_import_not_human_QA_approved");
 const output=a.output;
 if(!output)throw Error("editorial_import_output_not_approved");
 const preview=await env.TROPICANA_EDITORIAL_R2.head(output.preview_key);
 if(!preview||preview.size!==output.preview_bytes||
    preview.httpMetadata?.contentType!=="image/jpeg"||
    hex(preview.checksums?.sha256||new ArrayBuffer(0))!==output.preview_sha256)
   throw Error("editorial_import_preview_lineage_HOLD");
 if((await hash(bytes))!==output.preview_sha256)throw Error("editorial_import_bytes_do_not_match_approved_proxy");
 const master=await env.TEMP_BUFFER_R7.head(a.imported.mg4k_master_key);
 if(!master||master.size!==output.master_bytes||
    hex(master.checksums?.sha256||new ArrayBuffer(0))!==output.master_sha256)
   throw Error("editorial_import_master_hash_HOLD");
 return {locks:{...a.imported.mg4k_locks},job_id:id,project:job.project,
    approved_master_sha256:output.master_sha256,original_source_sha256:job.source_sha256,
    approved_proxy_sha256:output.preview_sha256,qa_approved_at:a.d.at,output_kind:output.output_kind,canvas_run_id:output.canvas_run_id||null,
    technical_geometry:a.q.geometry||null,technical_geometry_unchanged:a.q.qa_checks?.GEOMETRY_UNCHANGED==="PASS"};
}

// The same conditional R2 lock protects manual retries and the one automatic
// generation authorized by an explicit geometry acceptance.
async function dispatchCanvasFill(env,id,job,a,input){
    const plan=canvasPlan(a.q,job);
    if(!plan||(!a.approved&&!a.canvasWarning)||measuredGeometryHold(a.q)&&!a.canvasWarning&&!a.d?.operator_geometry_override)return json({error:"approved_canvas_master_required"},409);
    const reuse=input?.reuse_donor===true;
    if(input?.master_sha256!==plan.master_sha256||(!reuse&&input?.paid_confirmed!==true))return json({error:"explicit_paid_canvas_confirmation_required"},422);
    if(reuse&&!a.canvas?.can_reuse_donor)return json({error:"canvas_recovery_donor_unavailable"},409);
    if(!env.TROPICANA_TECH_WORKFLOW)return json({error:"canvas_workflow_missing"},503);
    if(!reuse&&!env.OPENROUTER_API_KEY)return json({error:"canvas_provider_key_missing"},503);
    if(a.canvas&&!(reuse?a.canvas.can_reuse_donor:a.canvas.can_retry))return json({error:"canvas_attempt_exists",canvas_fill:a.canvas},409);
    const base=key(id,"canvas-fill/"),run=crypto.randomUUID(),r=base+run+"/";
    const current=await env.TROPICANA_EDITORIAL_R2.get(base+"current.json");
    if((!!current)!==!!a.canvas)return json({error:"canvas_state_conflict"},409);
    if(current){const existing=await current.json();if(existing.run_id!==a.canvas.run_id)return json({error:"canvas_state_changed"},409)}
    await env.TROPICANA_EDITORIAL_R2.put(r+"request.json",JSON.stringify({...plan,run_id:run,paid_confirmed:!reuse,...(a.canvasWarning?{geometry_warning:"FRONTAL_AXES_UNCONFIRMED"}:{}),...(reuse?{reuse_from_run:a.canvas.run_id}:{}),at:new Date().toISOString()}),{onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}});
    const lock=await env.TROPICANA_EDITORIAL_R2.put(base+"current.json",JSON.stringify({run_id:run,master_sha256:plan.master_sha256}),{
      onlyIf:current?{etagMatches:current.etag}:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}});
    if(!lock)return json({error:"canvas_attempt_race_conflict"},409);
    await env.TROPICANA_EDITORIAL_R2.put(r+"state.json",JSON.stringify({status:"QUEUED",stage:"dispatch",progress:0}),{httpMetadata:{contentType:"application/json"}});
    try{
      await env.TROPICANA_TECH_WORKFLOW.create({id:run,params:{job_id:id,canvas_fill_run_id:run}});
    }catch(error){
      // Dispatch can be ambiguous. Do not retry paid calls automatically.
      await env.TROPICANA_EDITORIAL_R2.put(r+"state.json",JSON.stringify({status:"HOLD",stage:"dispatch_hold",error:"WORKFLOW_DISPATCH_NOT_CONFIRMED"}),{httpMetadata:{contentType:"application/json"}});
      return json({error:"canvas_workflow_dispatch_not_confirmed",run_id:run},503);
    }
    return json({ok:true,status:"QUEUED",run_id:run},202);
}
export async function editorialJobApi(request,env,url,authorizeSession) {
  let path=url.pathname;const method=request.method.toUpperCase();
  const id=url.searchParams.get("job")||"";
  if(!env.TROPICANA_EDITORIAL_R2)return json({error:"r2_missing"},503);
  const owner=await owned(request,env,url,authorizeSession,id);
  if(!owner)return json({error:"job_not_found_or_unauthorized"},404);
  const {job}=owner;
  const a=await availability(env,job);
  if(path==="/api/editorial/job/scene-analysis"&&method==="POST"){
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    if(input?.paid_confirmed!==true)return json({error:"explicit_vision_confirmation_required"},422);
    if(job.status!=="AWAITING_TECH_PROCESSING"||a.processing||a.q||a.d||!a.previewReady)
      return json({error:"scene_analysis_requires_unprocessed_source"},409);
    return json(await analyzeScene(env,job));
  }
  if(path==="/api/editorial/job/canvas-geometry-consent"&&method==="POST"){
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    if(!a.canAcceptCanvasWarning||input?.continue_with_warning!==true||input.master_sha256!==a.q?.master_sha256)
      return json({error:"frontal_warning_consent_not_eligible"},409);
    if(a.canvasWarning)return json({ok:true,idempotent:true});
    const consent={schema:1,policy:"MASK_ONLY_WITH_FRONTAL_WARNING",job_id:id,
      owner_session_id:job.owner_session_id,source_sha256:job.source_sha256,master_sha256:a.q.master_sha256,
      reason:"FRONTAL_AXES_UNCONFIRMED",at:new Date().toISOString()};
    const result=await env.TROPICANA_EDITORIAL_R2.put(key(id,"technical/canvas-warning.json"),JSON.stringify(consent),
      {onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}});
    return result?json({ok:true}):json({error:"canvas_warning_conflict"},409);
  }
  if(path==="/api/editorial/job/spatial-upload-intent"&&method==="POST"){
    if(env.SPATIAL_UPLOAD_POLICY!==SPATIAL_UPLOAD_POLICY)return json({error:"spatial_upload_disabled"},403);
    if(owner.auth_mode!=="SESSION")return json({error:"authenticated_session_required"},403);
    if(!a.approved||!a.output||a.spatialCandidate||a.imported)return json({error:"approved_unregistered_current_output_required"},409);
    const length=Number(request.headers.get("content-length"));
    if(!Number.isSafeInteger(length)||length<1||length>2*1024*1024)return json({error:"spatial_intent_body_length_required"},413);
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    const context={jobId:id,revision:job.revision_num||1,sourceSha:job.source_sha256,
      techMasterSha:a.q.master_sha256,masterSha:a.output.master_sha256,width:a.q.width,height:a.q.height,
      artifactPrefix:key(id,"spatial/artifacts/")};
    if(!validateSpatialUploadIntentRequest(input,context))return json({error:"SPATIAL_UPLOAD_AUTHORIZATION_HOLD"},409);
    const intentId=crypto.randomUUID(),token=randomHex(32),tokenSha=await hash(new TextEncoder().encode(token));
    const createdAt=new Date(),expiresAt=new Date(createdAt.getTime()+SPATIAL_UPLOAD_TTL_MS);
    const intent=buildSpatialUploadIntent(input,context,{intentId,tokenSha,
      createdAt:createdAt.toISOString(),expiresAt:expiresAt.toISOString()});
    if(!intent)return json({error:"SPATIAL_UPLOAD_AUTHORIZATION_HOLD"},409);
    const raw=JSON.stringify(intent),intentSha=await hash(new TextEncoder().encode(raw));
    const written=await env.TROPICANA_EDITORIAL_R2.put(key(id,"spatial/upload-intents/"+intentId+".json"),raw,{
      onlyIf:new Headers({"If-None-Match":"*"}),sha256:shaBytes(intentSha),
      httpMetadata:{contentType:"application/json"},customMetadata:{sha256:intentSha,job_id:id,
        revision:String(job.revision_num||1),source_sha256:job.source_sha256,
        tech_master_sha256:a.q.master_sha256,master_sha256:a.output.master_sha256}});
    if(!written)return json({error:"spatial_upload_intent_conflict"},409);
    return json({ok:true,status:"AUTHORIZED_NOT_UPLOADED",upload_intent_id:intentId,
      upload_token:token,expires_at:intent.expiresAt,allowed_artifacts:Object.keys(SPATIAL_UPLOAD_ARTIFACTS),
      approval_authorized:false,handoff_authorized:false},201);
  }
  if(path==="/api/editorial/job/spatial-artifact"&&method==="PUT"){
    if(env.SPATIAL_UPLOAD_POLICY!==SPATIAL_UPLOAD_POLICY)return json({error:"spatial_upload_disabled"},403);
    if(owner.auth_mode!=="SESSION")return json({error:"authenticated_session_required"},403);
    if(!a.approved||!a.output||a.spatialCandidate||a.imported)return json({error:"approved_unregistered_current_output_required"},409);
    const intentId=String(url.searchParams.get("intent")||""),kind=String(url.searchParams.get("kind")||"");
    if(!/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(intentId)||
      !Object.prototype.hasOwnProperty.call(SPATIAL_UPLOAD_ARTIFACTS,kind))return json({error:"invalid_spatial_upload_target"},400);
    const intentObject=await env.TROPICANA_EDITORIAL_R2.get(key(id,"spatial/upload-intents/"+intentId+".json"));
    if(!intentObject)return json({error:"spatial_upload_intent_not_found"},404);
    const intentNativeSha=intentObject.checksums?.sha256?hex(intentObject.checksums.sha256):null;
    if(intentObject.httpMetadata?.contentType!=="application/json"||!SHA.test(String(intentNativeSha||""))||
      intentObject.customMetadata?.sha256!==intentNativeSha||intentObject.customMetadata?.job_id!==id||
      Number(intentObject.customMetadata?.revision)!==(job.revision_num||1)||
      intentObject.customMetadata?.source_sha256!==job.source_sha256||
      intentObject.customMetadata?.tech_master_sha256!==a.q.master_sha256||
      intentObject.customMetadata?.master_sha256!==a.output.master_sha256)
      return json({error:"spatial_upload_intent_integrity_HOLD"},409);
    let intent;try{intent=await intentObject.json()}catch{return json({error:"spatial_upload_intent_integrity_HOLD"},409)}
    const token=String(request.headers.get("x-spatial-upload-token")||"");
    const tokenSha=await hash(new TextEncoder().encode(token));
    if(!constantTimeHexEqual(tokenSha,intent.tokenSha))return json({error:"spatial_upload_token_invalid"},403);
    const context={jobId:id,revision:job.revision_num||1,sourceSha:job.source_sha256,
      techMasterSha:a.q.master_sha256,masterSha:a.output.master_sha256,width:a.q.width,height:a.q.height,
      artifactPrefix:key(id,"spatial/artifacts/")};
    const descriptor=spatialUploadDescriptor(intent,kind,context,new Date().toISOString());
    if(!descriptor)return json({error:"SPATIAL_UPLOAD_INTENT_LINEAGE_HOLD"},409);
    const length=Number(request.headers.get("content-length"));
    if(length!==descriptor.bytes||request.headers.get("content-type")!==descriptor.contentType||!request.body)
      return json({error:"SPATIAL_ARTIFACT_TRANSPORT_HOLD"},409);
    const matches=head=>!!head&&head.size===descriptor.bytes&&head.httpMetadata?.contentType===descriptor.contentType&&
      head.customMetadata?.sha256===descriptor.sha256&&head.customMetadata?.job_id===id&&
      Number(head.customMetadata?.revision)===(job.revision_num||1)&&head.customMetadata?.source_sha256===job.source_sha256&&
      head.customMetadata?.tech_master_sha256===a.q.master_sha256&&head.customMetadata?.master_sha256===a.output.master_sha256&&
      head.customMetadata?.upload_intent_id===intentId&&head.checksums?.sha256&&hex(head.checksums.sha256)===descriptor.sha256;
    const existing=await env.TROPICANA_EDITORIAL_R2.head(descriptor.key);
    if(existing)return matches(existing)?json({ok:true,idempotent:true,kind,sha256:descriptor.sha256}):json({error:"spatial_artifact_conflict"},409);
    let stored;try{
      stored=await env.TROPICANA_EDITORIAL_R2.put(descriptor.key,request.body,{
        onlyIf:new Headers({"If-None-Match":"*"}),sha256:shaBytes(descriptor.sha256),
        httpMetadata:{contentType:descriptor.contentType},customMetadata:{sha256:descriptor.sha256,kind,
          job_id:id,revision:String(job.revision_num||1),source_sha256:job.source_sha256,
          tech_master_sha256:a.q.master_sha256,master_sha256:a.output.master_sha256,upload_intent_id:intentId}});
    }catch{return json({error:"SPATIAL_ARTIFACT_HASH_HOLD"},409)}
    const head=await env.TROPICANA_EDITORIAL_R2.head(descriptor.key);
    if(!matches(head))return json({error:"SPATIAL_ARTIFACT_PERSISTENCE_HOLD"},409);
    return json({ok:true,idempotent:!stored,kind,sha256:descriptor.sha256},stored?201:200);
  }
  if(path==="/api/editorial/job/spatial-candidate"&&method==="POST"){
    if(owner.auth_mode!=="SESSION")return json({error:"authenticated_session_required"},403);
    if(!a.approved||!a.output||a.imported)return json({error:"approved_current_output_required"},409);
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    const fields=["scene","poseReceipt","unknownMask","protectionMask","protectionReceipt","uncertainty"];
    const objects=await Promise.all(fields.map(name=>typeof input?.[name]?.key==="string"?
      env.TROPICANA_EDITORIAL_R2.head(input[name].key):null));
    const heads=Object.fromEntries(fields.map((name,i)=>[name==="poseReceipt"?"pose":name==="protectionReceipt"?"protection":name,
      objects[i]?{size:objects[i].size,nativeSha256:objects[i].checksums?.sha256?hex(objects[i].checksums.sha256):null,
        httpMetadata:objects[i].httpMetadata,customMetadata:objects[i].customMetadata}:null]));
    const context={jobId:id,revision:job.revision_num||1,sourceSha:job.source_sha256,
      techMasterSha:a.q.master_sha256,masterSha:a.output.master_sha256,width:a.q.width,height:a.q.height,
      artifactPrefix:key(id,"spatial/artifacts/")};
    if(!validateSpatialArtifactHeads(input,heads,context))return json({error:"SPATIAL_ARTIFACT_LINEAGE_HOLD"},409);
    // Only the two bounded receipts are read. The potentially 128 MiB scene
    // remains streaming/R2-resident and is bound by its SHA in the pose receipt.
    const receiptObjects=await Promise.all([input.poseReceipt,input.protectionReceipt].map(x=>
      env.TROPICANA_EDITORIAL_R2.get(x.key)));
    if(receiptObjects.some(x=>!x))return json({error:"SPATIAL_RECEIPT_CONTENT_HOLD"},409);
    const receiptBytes=await Promise.all(receiptObjects.map(x=>x.arrayBuffer()));
    const receiptHashes=await Promise.all(receiptBytes.map(x=>hash(x)));
    if(receiptHashes[0]!==input.poseReceipt.sha256||receiptHashes[1]!==input.protectionReceipt.sha256)
      return json({error:"SPATIAL_RECEIPT_CONTENT_HOLD"},409);
    let receipts;try{
      const decoder=new TextDecoder("utf-8",{fatal:true});
      receipts={pose:JSON.parse(decoder.decode(receiptBytes[0])),protection:JSON.parse(decoder.decode(receiptBytes[1]))};
    }catch{return json({error:"SPATIAL_RECEIPT_CONTENT_HOLD"},409)}
    if(!validateSpatialReceiptSemantics(input,receipts,context))
      return json({error:"SPATIAL_RECEIPT_SEMANTICS_HOLD"},409);
    const [unknownMaskObject,protectionMaskObject,uncertaintyObject]=await Promise.all([
      env.TROPICANA_EDITORIAL_R2.get(input.unknownMask.key),env.TROPICANA_EDITORIAL_R2.get(input.protectionMask.key),
      env.TROPICANA_EDITORIAL_R2.get(input.uncertainty.key)]);
    if(!unknownMaskObject||!protectionMaskObject||!uncertaintyObject||
      !await validatePoseUnknownMaskStream(unknownMaskObject.body,receipts.pose)||
      !await validateNativeProtectionMaskStream(protectionMaskObject.body,context,receipts.protection)||
      !await validateNativeUncertaintyMaskStream(uncertaintyObject.body,context,receipts.protection))
      return json({error:"SPATIAL_NATIVE_MASK_CONTENT_HOLD"},409);
    const candidate=buildSpatialCandidate(input,context,new Date().toISOString());
    const raw=JSON.stringify(candidate),candidateSha=await hash(new TextEncoder().encode(raw));
    if(a.spatialCandidate){
      return a.spatialCandidateSha===candidateSha?json({ok:true,idempotent:true,candidate_sha256:candidateSha,status:"MANUAL_APPROVAL_REQUIRED"}):
        json({error:"spatial_candidate_already_registered"},409);
    }
    const written=await env.TROPICANA_EDITORIAL_R2.put(key(id,"spatial/candidate.json"),raw,{
      onlyIf:new Headers({"If-None-Match":"*"}),sha256:shaBytes(candidateSha),
      httpMetadata:{contentType:"application/json"},customMetadata:{sha256:candidateSha,job_id:id,
        revision:String(job.revision_num||1),source_sha256:job.source_sha256,
        tech_master_sha256:a.q.master_sha256,master_sha256:a.output.master_sha256}});
    if(!written)return json({error:"spatial_candidate_race_conflict"},409);
    return json({ok:true,candidate_sha256:candidateSha,status:"MANUAL_APPROVAL_REQUIRED"},201);
  }
  if(path==="/api/editorial/job/spatial-approval"&&method==="POST"){
    if(owner.auth_mode!=="SESSION")return json({error:"authenticated_session_required"},403);
    if(!a.approved||!a.output||!a.spatialCandidate||!a.spatialCandidateSha||a.imported)
      return json({error:"registered_current_spatial_candidate_required"},409);
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    const reviewerSessionSha=await hash(new TextEncoder().encode(owner.session.id));
    const context={jobId:id,revision:job.revision_num||1,sourceSha:job.source_sha256,
      techMasterSha:a.q.master_sha256,masterSha:a.output.master_sha256,
      candidateSha:a.spatialCandidateSha,reviewerSessionSha};
    const approval=buildSpatialApproval(input,a.spatialCandidate,context,new Date().toISOString());
    if(!approval)return json({error:"SPATIAL_MANUAL_APPROVAL_HOLD"},409);
    if(a.spatialApproval)return a.spatialApproval.candidateSha===a.spatialCandidateSha?
      json({ok:true,idempotent:true,status:"APPROVED"}):json({error:"spatial_approval_conflict"},409);
    const raw=JSON.stringify(approval),approvalSha=await hash(new TextEncoder().encode(raw));
    const written=await env.TROPICANA_EDITORIAL_R2.put(key(id,"spatial/approval.json"),raw,{
      onlyIf:new Headers({"If-None-Match":"*"}),sha256:shaBytes(approvalSha),
      httpMetadata:{contentType:"application/json"},customMetadata:{sha256:approvalSha,
        candidate_sha256:a.spatialCandidateSha,job_id:id,revision:String(job.revision_num||1)}});
    if(!written)return json({error:"spatial_approval_race_conflict"},409);
    return json({ok:true,status:"APPROVED",approval_sha256:approvalSha},201);
  }
  if(path==="/api/editorial/job/project-save"&&method==="POST"){
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    if(!a.output||input?.master_sha256!==a.output.master_sha256)return json({error:"approved_final_output_required"},409);
    const spatialGate=spatialHandoffGate({job,tech:a.q,decision:a.d,output:a.output,
      candidate:a.spatialCandidate,candidateRecordSha:a.spatialCandidateSha,approval:a.spatialApproval});
    if(!spatialGate.allowed)return json({error:spatialGate.code,spatial_handoff_required:true},409);
    const saved=await trySaveProjectResult(env,job,a.output);
    return json(saved,saved.ok?200:409);
  }
  if(path==="/api/editorial/job/canvas-fill"&&method==="POST"){
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    return dispatchCanvasFill(env,id,job,a,input);
  }
  if(path==="/api/editorial/job/canvas-decision"&&method==="POST"){
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    const c=a.canvas;
    if((!a.approved&&!a.canvasWarning)||!c?.can_review||input?.run_id!==c.run_id||input.output_sha256!==c.proof?.output_sha256||
      !["APPROVED","REJECTED"].includes(input.decision)||input.decision==="APPROVED"&&input.seam_reviewed!==true)
      return json({error:"canvas_visual_review_required"},409);
    const ok=await env.TROPICANA_EDITORIAL_R2.put(key(id,"canvas-fill/"+c.run_id+"/decision.json"),JSON.stringify({decision:input.decision,output_sha256:input.output_sha256,at:new Date().toISOString(),seam_reviewed:input.seam_reviewed===true}),{onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}});
    if(!ok)return json({error:"canvas_decision_conflict"},409);
    // Saving is independent of paid generation and requires the actual final approval.
    const project_save=input.decision==="APPROVED"&&a.approved?
      await trySaveProjectResult(env,job,finalMaster(job,a.q,{...c,decision:"APPROVED",can_download:true})):null;
    return json({ok:true,decision:input.decision,project_save});
  }
  if((path==="/api/editorial/job/canvas-preview"||path==="/api/editorial/job/canvas-download")&&method==="GET"){
    const c=a.canvas,download=path.endsWith("download");
    if((!a.approved&&!a.canvasWarning)||!c?.can_preview||download&&!c.can_download)return json({error:"canvas_review_or_output_not_ready"},409);
    const proof=c.proof,mime=download?"image/tiff":"image/jpeg",digest=download?proof.output_sha256:proof.preview_sha256,
      bytes=download?proof.output_bytes:proof.preview_bytes;
    const o=await env.TROPICANA_EDITORIAL_R2.get(key(id,"canvas-fill/"+c.run_id+"/"+(download?"filled16.tif":"preview.jpg")));
    if(!o||o.size!==bytes||o.httpMetadata?.contentType!==mime||!o.checksums?.sha256||hex(o.checksums.sha256)!==digest)return json({error:"canvas_output_integrity_HOLD"},409);
    return new Response(o.body,{headers:{"content-type":mime,"content-length":String(bytes),"cache-control":"private,no-store","x-content-type-options":"nosniff",...(download?{"content-disposition":'attachment; filename="MG4K_CANVAS_'+(a.canvasWarning?"GEOMETRY_UNCONFIRMED_":"")+id+'.tif"',...(a.canvasWarning?{"x-editorial-geometry":"FRONTAL_AXES_UNCONFIRMED"}:{})}:{})}});
  }
  let retrySelection=null;
  // Retry an unlaunched return with an explicitly selected supported correction.
  // The original decision remains immutable; the selected request is recorded in the child revision link.
  if(path==="/api/editorial/job/rework/retry"&&method==="POST"){
    if(!a.q||a.d?.decision!=="REWORK_REQUESTED"||a.revision||a.approved||(job.revision_num||1)>=12)
      return json({error:"rework_retry_not_eligible"},409);
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    const cats=input?.categories,note=String(input?.note||"").trim();
    if(!Array.isArray(cats)||!cats.length||new Set(cats).size!==cats.length||note.length<12||note.length>2000||input.master_sha256!==a.q.master_sha256)
      return json({error:"structured_rework_remarks_required"},422);
    const geometry=cats.length===1&&cats[0]==="geometry";
    if(!geometry&&!cats.every(c=>c==="exposure"||c==="color"))return json({error:"choose_geometry_or_light_color",message:"Выберите геометрию отдельно либо свет и цвет. Детализация и материалы требуют отдельной проверки."},422);
    retrySelection={categories:[...cats],note,at:new Date().toISOString()};
    a.d={...a.d,categories:[...cats],note};
    // A frontal return must actually invoke the two-axis facade solver, not rerun an identical automatic pass.
    const front=effectiveGeometryIntent(a.q)==="FRONT_CANDIDATE";
    path=geometry?(front?"/api/editorial/job/rework/geometry":"/api/editorial/job/auto-geometry"):"/api/editorial/job/rework/auto";
    request=new Request(request.url,{method:"POST",headers:request.headers,body:JSON.stringify({anchor_mode:"AUTO_FRONT",frontality_requested:true,photometric_parameters:input.photometric_parameters})});
  }

  if(path==="/api/editorial/job/geometry-experience"&&method==="GET"){
    return json(await geometryExperienceStatus(env,job));
  }
  if(path==="/api/editorial/job/geometry-experience-preview"&&method==="GET"){
    const raw=url.searchParams.get("attempt")||"";
    if(!/^[0-3]$/.test(raw))return json({error:"invalid_geometry_attempt"},400);
    const object=await geometryExperiencePreview(env,job,Number(raw));
    if(!object)return json({error:"geometry_attempt_missing_or_integrity_HOLD"},404);
    return new Response(object.body,{headers:{"content-type":"image/jpeg","cache-control":"private,no-store","x-content-type-options":"nosniff"}});
  }
  if(path==="/api/editorial/job/geometry-candidate-accept"&&method==="POST"){
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    const event=await acceptGeometryCandidate(env,job,input);
    return event?json({ok:true,event},201):json({error:"candidate_acceptance_invalid_or_integrity_HOLD"},422);
  }
  if(path==="/api/editorial/job/stage-preview"&&method==="GET"){
    const stage=url.searchParams.get("stage"),ev=await stagePreviewEvidence(env,job,stage);
    if(!ev)return json({error:"stage_preview_unavailable"},404);
    const o=await env.TROPICANA_EDITORIAL_R2.get(stagePreviewKey(job,stage));
    if(!o||o.size!==ev.bytes||!o.checksums?.sha256||hex(o.checksums.sha256)!==ev.sha256)return json({error:"stage_preview_integrity_HOLD"},409);
    return new Response(o.body,{headers:{"content-type":"image/jpeg","cache-control":"private,no-store","x-content-type-options":"nosniff"}});
  }
  if(path==="/api/editorial/job/stage-accept"&&method==="POST"){
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    const ev=await stagePreviewEvidence(env,job,input?.stage);
    if(!ev||input.preview_sha256!==ev.sha256)return json({error:"stage_preview_integrity_HOLD"},422);
    let review=await stageReview(env,job,ev);
    if(!review){
      const record={policy:"TECH_STAGE_VISUAL_ACCEPTANCE_V1",job_id:id,source_sha256:job.source_sha256,stage:ev.stage,
        preview_sha256:ev.sha256,decision:"ACCEPTED",at:new Date().toISOString(),effect:"PREVIEW_ACCEPTED_NOT_TIFF_APPROVAL"};
      await env.TROPICANA_EDITORIAL_R2.put(key(id,"diagnostics/stage-review-"+ev.stage+".json"),JSON.stringify(record),{
        onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}});
      review=await stageReview(env,job,ev);
    }
    return review?json({ok:true,event:review},201):json({error:"stage_review_conflict"},409);
  }
  if(path==="/api/editorial/job/resume"&&method==="POST"){
    if(!await canResumeTechnical(env,job,a))return json({error:"technical_resume_not_available"},409);
    if(!env.TROPICANA_TECH_WORKFLOW)return json({error:"technical_workflow_missing"},503);
    const original=await env.TROPICANA_EDITORIAL_R2.head(job.source_key);
    const native=original?.checksums?.sha256?hex(original.checksums.sha256):null;
    if(!original||original.size!==job.source_bytes||(native||original.customMetadata?.sha256)!==job.source_sha256)
      return json({error:"immutable_original_integrity_HOLD"},409);
    const run=crypto.randomUUID(),b=env.TROPICANA_EDITORIAL_R2,stamp=new Date().toISOString();
    const marker=await b.put(key(id,"recovery/timeout-resume.json"),JSON.stringify({
      policy:"SAME_JOB_TIMEOUT_RECOVERY_V1",job_id:id,workflow_id:run,source_sha256:job.source_sha256,at:stamp
    }),{onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}});
    if(!marker)return json({error:"technical_resume_already_requested"},409);
    await b.put(key(id,"processing-state.json"),JSON.stringify({job_id:id,status:"QUEUED",stage:"technical_resume",
      progress:null,message:"Восстанавливаем обработку текущего задания. Приёмки сохранены.",
      generation_started:false,updated_at:stamp}),{httpMetadata:{contentType:"application/json"}});
    try{
      await env.TROPICANA_TECH_WORKFLOW.create({id:run,params:{job_id:id,recover_timeout:true}});
    }catch(error){
      await b.put(key(id,"processing-state.json"),JSON.stringify({job_id:id,status:"HOLD",stage:"technical_resume_dispatch_hold",
        error:"technical_resume_dispatch_not_confirmed",generation_started:false,updated_at:new Date().toISOString()}),{httpMetadata:{contentType:"application/json"}});
      return json({error:"technical_resume_dispatch_not_confirmed"},503);
    }
    return json({ok:true,job_id:id,revision_num:job.revision_num||1,status:"QUEUED",generation_started:false},202);
  }
  if(path==="/api/editorial/job/accepted-rework"&&method==="POST"){
    // An accepted preview or approved master can start a new independent
    // analysis from the immutable original. Never mutate the prior acceptance.
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    const note=typeof input?.note==="string"?input.note.trim():"";
    if(note.length>2000)return json({error:"invalid_rework_note"},422);
    if((job.revision_num||1)>=12)return json({error:"revision_limit_reached"},409);
    if(a.revision)return json({error:"revision_already_created",job_id:a.revision.job_id},409);
    let review=null;
    if(input?.attempt_number!==undefined){
      review=await readCandidateReview(env,job,input.attempt_number);
      if(!review||review.preview_sha256!==input.preview_sha256||!await geometryExperiencePreview(env,job,input.attempt_number))
        return json({error:"accepted_candidate_required"},409);
    }else if(input?.stage!==undefined){
      const ev=await stagePreviewEvidence(env,job,input.stage);
      if(!ev||input.preview_sha256!==ev.sha256)return json({error:"stage_preview_integrity_HOLD"},409);
      review=await stageReview(env,job,ev);
      // A real, checksum-bound checkpoint can be revised even while the parent
      // finishes processing. The independent child never alters parent pixels.
      if(!review&&!["QUEUED","PROCESSING","TECHNICAL_QA_PENDING","AWAITING_HUMAN_QA","FAILED","HOLD","QA_INTEGRITY_HOLD","GEOMETRY_HOLD"].includes(state(job,a).status))return json({error:"stage_rework_unavailable"},409);
      review=review||{stage:ev.stage,preview_sha256:ev.sha256,at:null};
    }else if(input?.retry_failed===true){
      if(!["FAILED","HOLD","QA_INTEGRITY_HOLD","GEOMETRY_HOLD"].includes(state(job,a).status))return json({error:"terminal_job_required"},409);
    }else if(!a.q||input?.master_sha256!==a.q.master_sha256||!(a.approved||state(job,a).can_rework)){
      return json({error:"verified_master_required"},409);
    }
    if(!env.TROPICANA_TECH_WORKFLOW)return json({error:"technical_workflow_missing"},503);
    const original=await env.TROPICANA_EDITORIAL_R2.head(job.source_key);
    const native=original?.checksums?.sha256?hex(original.checksums.sha256):null;
    if(!original||original.size!==job.source_bytes||(native||original.customMetadata?.sha256)!==job.source_sha256)
      return json({error:"immutable_original_integrity_HOLD"},409);
    const version=(job.revision_num||1)+1;
    const context={kind:review?.stage?"STAGE_REWORK":review?"ACCEPTED_GEOMETRY_CANDIDATE":input?.retry_failed?"FAILED_JOB_REWORK":a.approved?"APPROVED_MASTER":"VERIFIED_MASTER_REWORK",stage:review?.stage||null,
      attempt_number:review?.attempt_number||null,preview_sha256:review?.preview_sha256||null,
      master_sha256:a.approved?a.q.master_sha256:null,accepted_at:review?.at||a.d?.at,
      note,source_sha256:job.source_sha256};
    const child=await createEditorialIntakeJob(env,{id:job.owner_session_id},{
      filename:job.filename,mime:job.mime,source_key:job.source_key,source_sha256:job.source_sha256,bytes:job.source_bytes,
      parent_job_id:id,root_job_id:job.root_job_id||id,revision_num:version,
      inherit_access_hash:job.access_hash,correction_plan:null,geometry_retry_reference_sha256:a.q?.master_sha256||null,
      accepted_review_context:context
    });
    const link={schema:2,type:"ACCEPTED_RESULT_REWORK_V1",job_id:child.job_id,revision_num:version,
      source_sha256:job.source_sha256,source_unchanged:true,parent_decision_mutated:false,
      accepted_review_context:context,created_at:new Date().toISOString()};
    const saved=await env.TROPICANA_EDITORIAL_R2.put(key(id,"rework/revision.json"),JSON.stringify(link),{
      onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}});
    if(!saved){await env.TROPICANA_EDITORIAL_R2.delete(key(child.job_id,"job.json"));return json({error:"revision_race_conflict"},409);}
    let started=false;
    try{await env.TROPICANA_TECH_WORKFLOW.create({id:child.job_id,params:{job_id:child.job_id}});started=true;}
    catch(error){await env.TROPICANA_EDITORIAL_R2.put(key(child.job_id,"processing-state.json"),JSON.stringify({
      job_id:child.job_id,status:"HOLD",stage:"accepted_rework_dispatch_hold",progress:null,
      error:String(error?.message||error).slice(0,250),message:"Доработка не запущена. Принятый вариант сохранён."
    }),{httpMetadata:{contentType:"application/json"}});}
    return json({ok:true,job_id:child.job_id,parent_job_id:id,revision_num:version,status:started?"QUEUED":"HOLD",
      workflow_started:started,source_unchanged:true,parent_decision_mutated:false,generation_started:false},201);
  }
  if(path==="/api/editorial/job/geometry-experience-feedback"&&method==="POST"){
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    const event=await recordGeometryExperienceFeedback(env,job,input);
    return event?json({ok:true,event},201):json({error:"candidate_feedback_invalid_or_integrity_HOLD"},422);
  }
  if(path==="/api/editorial/job/status"&&method==="GET"){
    const out=state(job,a);
    out.rejected_preview_available=out.status==="FAILED"&&!a.q&&rejectedPreviewVerified(await env.TROPICANA_EDITORIAL_R2.head(key(id,"diagnostics/rejected-preview.jpg")),job);
    const stages=(await Promise.all(LIVE_STAGE_NAMES.map(stage=>stagePreviewEvidence(env,job,stage)))).filter(Boolean);
    out.stage_previews=await Promise.all(stages.map(async ev=>({...ev,accepted:!!await stageReview(env,job,ev)})));
    out.can_resume_processing=!!await canResumeTechnical(env,job,a);
    out.can_retry_failed=["FAILED","HOLD","QA_INTEGRITY_HOLD","GEOMETRY_HOLD"].includes(out.status)&&!a.revision&&(job.revision_num||1)<12;
    out.can_rework_stage=stages.length>0&&!a.revision&&(job.revision_num||1)<12&&["QUEUED","PROCESSING","TECHNICAL_QA_PENDING","AWAITING_HUMAN_QA","FAILED","HOLD","QA_INTEGRITY_HOLD","GEOMETRY_HOLD"].includes(out.status);
    const [draft,feedback]=await Promise.all([draftMaster(env,job,a),geometryFeedback(env,job)]);
    out.draft_result=draft?{revision:draft.job.revision_num||1,previous:draft.previous,
      sha256:draft.q.master_sha256,geometry_approved:false}:null;
    out.geometry_feedback=feedback?.label||null;
    const record=await env.TROPICANA_EDITORIAL_R2.get(key(id,"scene-intelligence.json"));
    const scene=record?await record.json():null;
    out.scene_intelligence=scene?.source_sha256===job.source_sha256?sceneForStatus(scene):null;
    out.scene_vision_available=!!env.OPENROUTER_API_KEY&&["image/jpeg","image/png","image/webp"].includes(job.mime)&&job.source_bytes<=MAX_UPLOAD;
    return json(out);
  }
  if(path==="/api/editorial/job/diagnostics"&&method==="GET"){
    // Per-owner forensic QA gate; no secrets, private object URLs or raw media.
    const obj=await env.TROPICANA_EDITORIAL_R2.get(key(id,"technical/qa.json"));
    const proof=obj?await obj.json().catch(()=>null):null;
    const masterKey=key(id,"technical/master16.tif");
    const head=proof?await env.TROPICANA_EDITORIAL_R2.head(masterKey):null;
    const prefix=head?await env.TROPICANA_EDITORIAL_R2.get(masterKey,{range:{offset:0,length:4}}):null;
    const bytes=prefix?new Uint8Array(await prefix.arrayBuffer()):new Uint8Array();
    const signature=bytes.length===4&&(
      (bytes[0]===73&&bytes[1]===73&&(bytes[2]===42||bytes[2]===43)&&bytes[3]===0)||
      (bytes[0]===77&&bytes[1]===77&&bytes[2]===0&&(bytes[3]===42||bytes[3]===43)));
    const checks={
      technical_proof_present:!!proof,
      technical_status_pass:proof?.technical_status==="TECHNICAL_QA_PASS",
      source_proof_match:proof?.source_sha256===job.source_sha256,
      qa_hdr_absent:proof?.HDR_applied===false,
      master_size_match:!!(head&&proof&&head.size===proof.master_bytes),
      master_content_type:head?.httpMetadata?.contentType==="image/tiff",
      master_custom_sha_match:!!(head&&proof&&head.customMetadata?.sha256===proof.master_sha256),
      master_checksum_match:!!(head&&proof&&head.checksums?.sha256&&
        hex(head.checksums.sha256)===proof.master_sha256),
      master_tiff_signature:signature,
      range_response_bytes:bytes.length,
      server_technical_qa_verified:!!a.q
    };
    const candidate=await readTechnicalCandidate(env,id,job);
    const processing=diagnosticStatus(a.processing);
    const rawError=String(processing.error||"");
    const parts=rawError.match(/^technical_QA_proof_HOLD:([A-Z_]+)(?::([A-Z_,]+))?$/);
    return json({ok:true,schema:1,policy:"MARINS_DIAGNOSTIC_PROTOCOL_V1",stage:"technical_integrity_diagnostic",
      job_id:id,source_sha256:job.source_sha256,revision_num:job.revision_num||1,parent_job_id:job.parent_job_id||null,
      overall:a.q?"PASS":"HOLD",checks,processing,
      failed_group:parts?.[1]||null,failed_criteria:parts?.[2]?.split(",")||[],
      candidate_available:!!candidate,candidate,
      no_generation_started:job.auto_generation!==true});
  }
  if(path==="/api/editorial/job/recheck"&&method==="POST"){
    const verified=await verifiedTech(env,job);
    if(verified){
      await env.TROPICANA_EDITORIAL_R2.put(key(id,"processing-state.json"),JSON.stringify({
        job_id:id,status:"AWAITING_HUMAN_QA",stage:"technical_qa_verified",
        progress:100,message:"TECH MASTER проверен. Сравните его с исходником.",
        generation_started:false,updated_at:new Date().toISOString()
      }),{httpMetadata:{contentType:"application/json"}});
      return json({ok:true,status:"AWAITING_HUMAN_QA",technical_master_ready:true});
    }
    return json({ok:false,status:"QA_INTEGRITY_HOLD",
      message:"Проверка пока не прошла. Откройте диагностику для причины."},409);
  }

  if(path==="/api/editorial/job/preview-retry"&&method==="POST"){
    if(job.mime!=="application/x-camera-raw"||job.status!=="AWAITING_TECH_PROCESSING"||a.processing||a.q||a.d)
      return json({error:"preview_retry_not_allowed"},409);
    if(a.previewReady)return json({ok:true,status:"READY"});
    if(!env.TROPICANA_TECH_WORKFLOW)return json({error:"technical_workflow_not_configured"},503);
    const original=await env.TROPICANA_EDITORIAL_R2.head(job.source_key);
    if(!original||original.size!==job.source_bytes||(original.checksums?.sha256?hex(original.checksums.sha256):original.customMetadata?.sha256)!==job.source_sha256)
      return json({error:"immutable_original_integrity_HOLD"},409);
    const stateKey=key(id,"preview-state.json"),old=await env.TROPICANA_EDITORIAL_R2.get(stateKey);
    const prev=old?await old.json():null;
    const age=Date.now()-Date.parse(prev?.updated_at||prev?.at||job.created_at);
    if(prev&&["QUEUED","PROCESSING"].includes(prev.status)&&age<360000)return json({ok:true,status:prev.status},202);
    const mark=await env.TROPICANA_EDITORIAL_R2.put(stateKey,JSON.stringify({job_id:id,status:"QUEUED",stage:"preview_retry",updated_at:new Date().toISOString()}),{onlyIf:old?{etagMatches:old.etag}:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}});
    if(!mark)return json({ok:true,status:"QUEUED"},202);
    try{await env.TROPICANA_TECH_WORKFLOW.create({id:crypto.randomUUID(),params:{job_id:id,preview_only:true}})}
    catch(error){await env.TROPICANA_EDITORIAL_R2.put(stateKey,JSON.stringify({job_id:id,status:"FAILED",stage:"preview_dispatch_failed",error:String(error?.message||error).slice(0,200),updated_at:new Date().toISOString()}),{httpMetadata:{contentType:"application/json"}});return json({error:"preview_dispatch_failed"},503)}
    return json({ok:true,status:"QUEUED"},202);
  }

  if(path==="/api/editorial/job/process"&&method==="POST"){
    // Explicit user action only. Historical rework jobs have their own guarded entrypoints.
    if(job.status!=="AWAITING_TECH_PROCESSING"||a.processing||a.q||a.d)
      return json({error:"technical_processing_already_started_or_not_allowed"},409);
    if(!a.previewReady)return json({error:"source_preview_must_be_visible_before_processing"},409);
    const sceneRecord=await env.TROPICANA_EDITORIAL_R2.get(key(id,"scene-intelligence.json"));
    if(sceneRecord&&scenePending(await sceneRecord.json()))return json({error:"scene_analysis_pending"},409);
    if(!env.TROPICANA_TECH_WORKFLOW)return json({error:"technical_workflow_not_configured"},503);
    const original=await env.TROPICANA_EDITORIAL_R2.head(job.source_key);
    const nativeSha=original?.checksums?.sha256?hex(original.checksums.sha256):null;
    const metadataSha=original?.customMetadata?.sha256||null;
    if(!original||original.size!==job.source_bytes||
       ((nativeSha||metadataSha)!==job.source_sha256))
      return json({error:"immutable_original_integrity_HOLD"},409);
    const mark=await env.TROPICANA_EDITORIAL_R2.put(key(id,"processing-state.json"),JSON.stringify({
      job_id:id,status:"QUEUED",stage:"operator_requested_technical_analysis",
      progress:0,message:"Автоанализ и безопасная коррекция запущены по нажатию оператора.",
      started_by_operator:true,generation_started:false,at:new Date().toISOString()
    }),{onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}});
    if(!mark)return json({error:"technical_start_race_or_already_queued"},409);
    try{
      await env.TROPICANA_TECH_WORKFLOW.create({id,params:{job_id:id}});
    }catch(error){
      await env.TROPICANA_EDITORIAL_R2.put(key(id,"processing-state.json"),JSON.stringify({
        job_id:id,status:"FAILED",stage:"operator_start_failed",
        error:String(error?.message||error).slice(0,200),
        message:"Запуск обработчика не подтверждён. Исходник сохранён.",generation_started:false
      }),{httpMetadata:{contentType:"application/json"}});
      return json({error:"technical_workflow_dispatch_failed",source_preserved:true},503);
    }
    return json({ok:true,job_id:id,status:"QUEUED",stage:"technical_analysis_queued",
      generation_started:false,source_preserved:true},202);
  }
  if(path==="/api/editorial/job/source"&&method==="GET"){
    if(job.mime==="application/x-camera-raw" || a.q?.source_kind==="CAMERA_RAW"){
      // Preview-only extraction is available BEFORE technical master and QA.
      const completed=!!a.q?.source_preview_sha256;
      const path=completed?"technical/source-preview.jpg":"preview/source-preview.jpg";
      const expectedSha=completed?a.q.source_preview_sha256:a.previewState?.preview_sha256;
      const expectedSize=completed?a.q.source_preview_bytes:a.previewState?.preview_bytes;
      if(!completed&&!a.previewReady)
        return json({error:"RAW_source_preview_not_ready",status:a.previewState?.status||"PREPARING"},409);
      const preview=await env.TROPICANA_EDITORIAL_R2.get(key(id,path));
      if(!preview||preview.size!==expectedSize||
         preview.httpMetadata?.contentType!=="image/jpeg"||
         preview.customMetadata?.sha256!==expectedSha||
         !preview.checksums?.sha256||hex(preview.checksums.sha256)!==expectedSha)
        return json({error:"RAW_source_preview_integrity_HOLD"},409);
      return new Response(preview.body,{headers:{"content-type":"image/jpeg","cache-control":"private,no-store",
        "x-content-type-options":"nosniff","x-mg4k-source-representation":
          completed?"RAW_NEUTRAL_PREVIEW":"RAW_CAMERA_PREVIEW_UNCORRECTED",
        "x-mg4k-original-source-sha256":job.source_sha256}});
    }
    const src=await env.TROPICANA_EDITORIAL_R2.get(job.source_key);
    const nativeSha=src?.checksums?.sha256?hex(src.checksums.sha256):null;
    const metadataSha=src?.customMetadata?.sha256||null;
    if(!src||src.size!==job.source_bytes||
       ((nativeSha||metadataSha)!==job.source_sha256)||
       !["image/jpeg","image/png","image/webp"].includes(src.httpMetadata?.contentType))
      return json({error:"source_integrity_HOLD"},409);
    return new Response(src.body,{headers:{"content-type":job.mime,"cache-control":"private,no-store",
       "x-content-type-options":"nosniff","x-mg4k-source-representation":"ORIGINAL_RASTER"}});
  }
  if(path==="/api/editorial/job/auto-geometry"&&method==="POST"){
    // Non-destructive, no control points or rejection of the existing V1.
    // Create one independently reviewed child from the immutable source.
    if(!canGeometryRetry(job,a))
      return json({error:"auto_geometry_retry_not_eligible",message:"Для фронтального кадра используйте исправление перспективы."},409);
    if((job.revision_num||1)>=12)return json({error:"revision_limit_reached"},409);
    if(!env.TROPICANA_TECH_WORKFLOW)return json({error:"technical_workflow_missing"},503);
    const version=(job.revision_num||1)+1;
    const child=await createEditorialIntakeJob(env,{id:job.owner_session_id},{
      filename:job.filename,mime:job.mime,source_key:job.source_key,
      source_sha256:job.source_sha256,bytes:job.source_bytes,
      parent_job_id:id,root_job_id:job.root_job_id||id,revision_num:version,
      inherit_access_hash:job.access_hash,correction_plan:null,
      geometry_retry_reference_sha256:a.q?.master_sha256||job.correction_plan?.parent_master_sha256||job.geometry_retry_reference_sha256||null
    });
    const link={
      schema:2,type:"AUTO_GEOMETRY_REPROCESS_V1",
      job_id:child.job_id,revision_num:version,
      source_sha256:job.source_sha256,source_unchanged:true,
      original_master_sha256:a.q?.master_sha256||job.correction_plan?.parent_master_sha256||null,
      parent_decision_mutated:false,
      ...(retrySelection?{retry_selection:retrySelection}:{}),
      created_at:new Date().toISOString()
    };
    const result=await env.TROPICANA_EDITORIAL_R2.put(
      key(id,"rework/revision.json"),JSON.stringify(link),{
        onlyIf:new Headers({"If-None-Match":"*"}),
        httpMetadata:{contentType:"application/json"}
      });
    if(!result){
      await env.TROPICANA_EDITORIAL_R2.delete(key(child.job_id,"job.json"));
      const existing=await revisionLink(env,id);
      return json({error:"auto_geometry_revision_conflict",job_id:existing?.job_id||null},409);
    }
    let started=false,error=null;
    try{
      await env.TROPICANA_TECH_WORKFLOW.create({id:child.job_id,params:{job_id:child.job_id}});
      started=true;
    }catch(err){
      error=String(err?.message||err).slice(0,250);
      await env.TROPICANA_EDITORIAL_R2.put(key(child.job_id,"processing-state.json"),
        JSON.stringify({job_id:child.job_id,status:"HOLD",stage:"auto_geometry_dispatch_hold",
          progress:null,error,message:"Автокоррекция не запущена. Исходник и V1 сохранены."}),
        {httpMetadata:{contentType:"application/json"}});
    }
    return json({ok:true,job_id:child.job_id,parent_job_id:id,
      revision_num:version,source_unchanged:true,
      parent_decision_mutated:false,status:started?"QUEUED":"HOLD",
      workflow_started:started,generation_started:false,error},201);
  }

  if(path==="/api/editorial/job/rework/geometry"&&method==="POST"){
    const firstGeometryReturn=!a.d&&!!a.q;
    const previouslyReturned=a.d?.decision==="REWORK_REQUESTED"&&
      a.d.categories?.length===1&&a.d.categories[0]==="geometry";
    if(!a.q||(!firstGeometryReturn&&!previouslyReturned))
      return json({error:"geometry_master_not_ready_or_already_decided"},409);
    if(a.revision)return json({error:"revision_already_created",job_id:a.revision.job_id},409);
    let input;try{input=await request.json()}catch{return json({error:"invalid_geometry_input"},400)}
    const automatic=input?.anchor_mode==="AUTO_FRONT";
    if(automatic&&effectiveGeometryIntent(a.q)!=="FRONT_CANDIDATE"&&input.dominant_facade_confirmed!==true)return json({error:"frontality_not_confirmed",message:"Фронтальная плоскость не подтверждена. Используйте повторную коррекцию с сохранением ракурса."},409);
    if(automatic?input.frontality_requested!==true:input?.facade_assumption_confirmed!==true)
      return json({error:automatic?"explicit_frontality_request_required":"rectangular_planar_facade_confirmation_required"},422);
    if(firstGeometryReturn&&(
      input.commit_parent_return!==true||
      input.master_sha256!==a.q.master_sha256||
      typeof input.note!=="string"||
      input.note.trim().length<12||input.note.trim().length>2000))
      return json({error:"explicit_geometry_return_confirmation_and_master_hash_required"},422);
    const pts=input?.source_quad_norm;
    if(!automatic){
    if(!Array.isArray(pts)||pts.length!==4||
       !pts.every(p=>Array.isArray(p)&&p.length===2&&p.every(n=>
         typeof n==="number"&&Number.isFinite(n)&&n>=.015&&n<=.985)))
      return json({error:"four_valid_normalized_facade_corners_required"},422);
    const [tl,tr,br,bl]=pts;
    const cross=(a,b,c)=>(b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0]);
    if(!(tl[0]<tr[0]&&bl[0]<br[0]&&tl[1]<bl[1]&&tr[1]<br[1])||
       pts.some((p,i)=>cross(p,pts[(i+1)%4],pts[(i+2)%4])<=.0025))
      return json({error:"invalid_quad_order_or_nonconvex_geometry"},422);
    const lx=(tl[0]+bl[0])/2,rx=(tr[0]+br[0])/2;
    const ty=(tl[1]+tr[1])/2,by=(bl[1]+br[1])/2;
    const area=Math.abs(pts.reduce((z,p,i)=>z+
      p[0]*pts[(i+1)%4][1]-p[1]*pts[(i+1)%4][0],0)/2);
    if(area<.035||area>.78||rx-lx<.22||by-ty<.18||
       Math.max(Math.abs(tl[0]-bl[0]),Math.abs(tr[0]-br[0]),
        Math.abs(tl[1]-tr[1]),Math.abs(bl[1]-br[1]))>.17)
      return json({error:"facade_quad_outside_safe_limits"},422);
    }
    if(!env.TROPICANA_TECH_WORKFLOW)return json({error:"technical_workflow_missing"},503);
    const v=(job.revision_num||1)+1;
    if(v>12)return json({error:"revision_limit_reached"},409);
    const note=firstGeometryReturn?input.note.trim():a.d.note;
    const noteHash=await hash(new TextEncoder().encode(note));
    let returnRecord=a.d;
    if(firstGeometryReturn){
      returnRecord={
        schema:1,job_id:id,decision:"REWORK_REQUESTED",
        source_sha256:job.source_sha256,master_sha256:a.q.master_sha256,
        at:new Date().toISOString(),owner_session_id:owner.session.id,
        visual_qa_checks:null,categories:["geometry"],note,
        revision_num:job.revision_num||1,
        frontal_review_context:a.q.final_frontal_review?{root_job_id:job.root_job_id||id,technical_version:a.q.technical_version,review:a.q.final_frontal_review}:null
      };
      const saved=await env.TROPICANA_EDITORIAL_R2.put(
        key(id,"technical/decision.json"),JSON.stringify(returnRecord),{
          onlyIf:new Headers({"If-None-Match":"*"}),
          httpMetadata:{contentType:"application/json"}
        });
      if(!saved)return json({error:"geometry_return_conflict_retry"},409);
    }
    const feedback=automatic?await geometryFeedback(env,job):null;
    const plan={schema:1,type:"GEOMETRY_FACADE_QUAD_V1",parent_job_id:id,
      ...(feedback?{frontal_review_focus:"UPPER_AND_LOWER_HORIZONTALS"}:{}),
      parent_master_sha256:returnRecord.master_sha256,remarks_sha256:noteHash,
      categories:["geometry"],HDR_allowed:false,
      geometry_transform:"CONTROLLED_PROJECTIVE_WARP",
      allowed_algorithm:automatic?"AUTO_INFERRED_FACADE_HOMOGRAPHY":"HUMAN_ANCHORED_FACADE_HOMOGRAPHY",
      ...(automatic?{anchor_mode:"AUTO_FRONT",frontality_requested:true,dominant_facade_confirmed:input.dominant_facade_confirmed===true}:{source_quad_norm:pts.map(p=>p.map(x=>Math.round(x*1e7)/1e7)),facade_assumption_confirmed:true}),
      no_outpainting:true,human_approval_required:true,
      source_dimensions:[a.q.width,a.q.height]};
    const child=await createEditorialIntakeJob(env,{id:job.owner_session_id},{
      filename:job.filename,mime:job.mime,source_key:job.source_key,
      source_sha256:job.source_sha256,bytes:job.source_bytes,
      parent_job_id:id,root_job_id:job.root_job_id||id,revision_num:v,
      inherit_access_hash:job.access_hash,correction_plan:plan
    });
    const link={schema:2,job_id:child.job_id,revision_num:v,
      source_sha256:job.source_sha256,source_unchanged:true,
      correction_type:plan.type,anchor_mode:automatic?"AUTO_FRONT":"HUMAN",source_quad_norm:plan.source_quad_norm,
      parent_master_sha256:returnRecord.master_sha256,remarks_sha256:noteHash,
      rework_decision_at:returnRecord.at,...(retrySelection?{retry_selection:retrySelection}:{}),created_at:new Date().toISOString()};
    const written=await env.TROPICANA_EDITORIAL_R2.put(
      key(id,"rework/revision.json"),JSON.stringify(link),{
        onlyIf:new Headers({"If-None-Match":"*"}),
        httpMetadata:{contentType:"application/json"}
      });
    if(!written){
      await env.TROPICANA_EDITORIAL_R2.delete(key(child.job_id,"job.json"));
      const existing=await revisionLink(env,id);
      return json({error:"revision_race_conflict",job_id:existing?.job_id||null},409);
    }
    let started=false,error=null;
    try{
      await env.TROPICANA_TECH_WORKFLOW.create({id:child.job_id,params:{job_id:child.job_id}});
      started=true;
    }catch(err){
      error=String(err?.message||err).slice(0,250);
      await env.TROPICANA_EDITORIAL_R2.put(key(child.job_id,"processing-state.json"),
        JSON.stringify({job_id:child.job_id,status:"HOLD",stage:"geometry_dispatch_hold",
          progress:null,error,message:"Коррекция геометрии не запущена. Исходник сохранён."}),
        {httpMetadata:{contentType:"application/json"}});
    }
    return json({ok:true,job_id:child.job_id,parent_job_id:id,revision_num:v,
      status:started?"QUEUED":"HOLD",workflow_started:started,
      correction_type:plan.type,source_unchanged:true,
      corrected_master_ready:false,generation_started:false,error},201);
  }

  if(path==="/api/editorial/job/rework/auto"&&method==="POST"){
    if(a.d?.decision!=="REWORK_REQUESTED"||!a.q)
      return json({error:"rework_decision_and_verified_master_required"},409);
    if(a.revision)return json({error:"revision_already_created",job_id:a.revision.job_id},409);
    if(!Array.isArray(a.d.categories)||!a.d.categories.length)
      return json({error:"invalid_rework_remarks"},409);
    const unsupported=a.d.categories.filter(c=>c!=="exposure"&&c!=="color");
    if(unsupported.length)
      return json({ok:false,status:"HOLD",error:"verified_geometry_or_detail_references_required",
        categories:unsupported,reason:"Нужны достоверные опорные геометрические точки/калибровка или работа специалиста. "+
        "Без них автоматическая коррекция этих замечаний запрещена. Исходник и V1 сохранены.",
        generation_started:false},409);
    if(!env.TROPICANA_TECH_WORKFLOW)
      return json({error:"free_technical_workflow_missing"},503);
    const version=(job.revision_num||1)+1;
    if(version>12)return json({error:"revision_limit_reached"},409);
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    const params=input?.photometric_parameters,cats=a.d.categories;
    const valid=(x,lo,hi)=>typeof x==="number"&&Number.isFinite(x)&&x>=lo&&x<=hi;
    if(!params||typeof params!=="object"||Array.isArray(params)||Object.keys(params).length!==cats.length||
       Object.keys(params).some(k=>!cats.includes(k))||
       (cats.includes("exposure")&&(!valid(params.exposure,-.65,.65)||Math.abs(params.exposure)<.05))||
       (cats.includes("color")&&(!Array.isArray(params.color)||params.color.length!==3||!params.color.every(x=>valid(x,.92,1.08))||Math.max(...params.color.map(x=>Math.abs(x-1)))<.009999)))
      return json({error:"explicit_photometric_parameters_required",message:"Укажите ненулевую экспокоррекцию в пределах ±0,65 EV и/или коэффициенты RGB 0,92–1,08."},422);
    const parent=a.q;
    if(measuredGeometryHold(parent))return json({error:"geometry_review_required_first",message:"Сначала исправьте геометрию мастера."},409);
    const context={source_kind:parent.source_kind,source_signal_bits:parent.source_signal_bits,
      width:parent.width,height:parent.height,geometry:parent.geometry,
      raw_decoder:parent.raw_decoder||null,raw_camera_white_balance:parent.raw_camera_white_balance||null,
      base_color_management:parent.base_color_management||null,
      source_preview_sha256:parent.source_preview_sha256||null,source_preview_bytes:parent.source_preview_bytes||null,
      display_white:parent.display_white||null};
    const noteHash=await hash(new TextEncoder().encode(a.d.note));
    const plan={schema:1,type:"DETERMINISTIC_TECH_REWORK",
      parent_job_id:id,parent_master_sha256:a.d.master_sha256,
      remarks_sha256:noteHash,categories:[...a.d.categories],
      HDR_allowed:false,geometry_transform:"IDENTITY",
      allowed_algorithm:"BOUNDED_GLOBAL_PHOTOMETRY",human_approval_required:true,
      photometric_policy:"EXPLICIT_PARENT_MASTER_V2",photometric_parameters:params,
      parent_context:context,parent_master_bytes:parent.master_bytes,original_source_sha256:job.source_sha256};
    // The verified parent TIFF is the pixel input; retain immutable original lineage.
    const child=await createEditorialIntakeJob(env,{id:job.owner_session_id},{
      filename:job.filename,mime:job.mime,source_key:job.source_key,
      source_sha256:job.source_sha256,bytes:job.source_bytes,
      parent_job_id:id,root_job_id:job.root_job_id||id,revision_num:version,
      inherit_access_hash:job.access_hash,correction_plan:plan
    });
    const link={schema:2,job_id:child.job_id,revision_num:version,
      source_sha256:job.source_sha256,source_unchanged:true,
      correction_type:plan.type,correction_categories:plan.categories,
      remarks_sha256:noteHash,parent_master_sha256:a.d.master_sha256,
      rework_decision_at:a.d.at,...(retrySelection?{retry_selection:retrySelection}:{}),created_at:new Date().toISOString()};
    const written=await env.TROPICANA_EDITORIAL_R2.put(
      key(id,"rework/revision.json"),JSON.stringify(link),{
      onlyIf:new Headers({"If-None-Match":"*"}),
      httpMetadata:{contentType:"application/json"}});
    if(!written){
      await env.TROPICANA_EDITORIAL_R2.delete(key(child.job_id,"job.json"));
      const winner=await revisionLink(env,id);
      return json({error:"revision_race_conflict",job_id:winner?.job_id||null},409);
    }
    let started=false,error=null;
    try{
      await env.TROPICANA_TECH_WORKFLOW.create({id:child.job_id,params:{job_id:child.job_id}});
      started=true;
    }catch(err){
      error=String(err?.message||err).slice(0,250);
      await env.TROPICANA_EDITORIAL_R2.put(key(child.job_id,"processing-state.json"),
        JSON.stringify({job_id:child.job_id,status:"HOLD",
          stage:"correction_dispatch_hold",progress:null,error,
          message:"Технический процессор не запущен. Генеративные кредиты не расходуются."}),
        {httpMetadata:{contentType:"application/json"}});
    }
    return json({ok:true,job_id:child.job_id,parent_job_id:id,
      revision_num:version,status:started?"QUEUED":"HOLD",
      workflow_started:started,source_unchanged:true,
      correction_type:"DETERMINISTIC_GLOBAL_PHOTOMETRY",
      corrected_master_ready:false,generation_started:false,error},201);
  }

  if(path==="/api/editorial/job/revision"&&method==="POST"){
    if(a.d?.decision!=="REWORK_REQUESTED"&&!a.autoHold)
      return json({error:"rework_decision_or_auto_hold_required"},409);
    if(a.revision)return json({error:"revision_already_created",job_id:a.revision.job_id},409);
    let form;try{form=await request.formData()}catch{return json({error:"invalid_revision_form"},400)}
    const file=form.get("file");
    if(!file||typeof file.arrayBuffer!=="function"||file.size<10000||file.size>MAX_UPLOAD||
      !["image/jpeg","image/png","image/webp"].includes(file.type))
      return json({error:"valid_revision_image_required_max_8mb"},400);
    const bytes=await file.arrayBuffer(),newSha=await hash(bytes);
    if(newSha===job.source_sha256)return json({error:"revision_source_unchanged"},409);
    const version=(job.revision_num||1)+1;
    if(version>12)return json({error:"revision_limit_reached"},409);
    const sourceKey="tropicana-park/editorial-revisions/"+id+"/"+crypto.randomUUID()+
      (file.type==="image/png"?".png":file.type==="image/webp"?".webp":".jpg");
    await env.TROPICANA_EDITORIAL_R2.put(sourceKey,bytes,{
      httpMetadata:{contentType:file.type},customMetadata:{sha256:newSha,parent_job_id:id}
    });
    const child=await createEditorialIntakeJob(env,{id:job.owner_session_id},{
      filename:file.name,mime:file.type,source_key:sourceKey,source_sha256:newSha,bytes:bytes.byteLength,
      parent_job_id:id,root_job_id:job.root_job_id||id,revision_num:version,
      inherit_access_hash:job.access_hash
    });
    const link={schema:1,job_id:child.job_id,revision_num:version,source_sha256:newSha,
      parent_master_sha256:a.d?.master_sha256||job.correction_plan?.parent_master_sha256,
      rework_decision_at:a.d?.at||null,
      fallback_from_auto_hold:a.autoHold,
      created_at:new Date().toISOString()};
    const written=await env.TROPICANA_EDITORIAL_R2.put(key(id,"rework/revision.json"),JSON.stringify(link),{
      onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}
    });
    if(!written){
      // Only the successful conditional writer owns the new revision. The
      // losing request has not launched Workflow, so delete its unlinked input.
      await env.TROPICANA_EDITORIAL_R2.delete([sourceKey,key(child.job_id,"job.json")]);
      const winner=await revisionLink(env,id);
      return json({error:"revision_race_conflict",job_id:winner?.job_id||null},409);
    }
    let started=false,error=null;
    try{
      if(!env.TROPICANA_TECH_WORKFLOW)throw Error("technical_workflow_missing");
      await env.TROPICANA_TECH_WORKFLOW.create({id:child.job_id,params:{job_id:child.job_id}});
      started=true;
    }catch(err){
      error=String(err?.message||err).slice(0,180);
      await env.TROPICANA_EDITORIAL_R2.put(key(child.job_id,"processing-state.json"),
        JSON.stringify({job_id:child.job_id,status:"FAILED",stage:"workflow_dispatch_failed",
          progress:null,error,message:"Техническая обработка V"+version+" не запущена."}),
        {httpMetadata:{contentType:"application/json"}});
    }
    return json({ok:true,job_id:child.job_id,parent_job_id:id,root_job_id:job.root_job_id||id,
      revision_num:version,source_sha256:newSha,
      status:started?"QUEUED":"FAILED",workflow_started:started,error,generation_started:false},201);
  }

  if(path==="/api/editorial/job/rejected-preview"&&method==="GET"){
    if(a.q||a.processing?.status!=="FAILED")return json({error:"rejected_preview_not_available"},409);
    const obj=await env.TROPICANA_EDITORIAL_R2.get(key(id,"diagnostics/rejected-preview.jpg"));
    if(!rejectedPreviewVerified(obj,job))return json({error:"rejected_preview_integrity_HOLD"},409);
    return new Response(obj.body,{headers:{"content-type":"image/jpeg","cache-control":"private,no-store","x-content-type-options":"nosniff"}});
  }
  if(path==="/api/editorial/job/preview"&&method==="GET"){
    if(!a.q)return json({error:"technical_preview_not_ready"},409);
    const obj=await env.TROPICANA_EDITORIAL_R2.get(key(id,"technical/fullres-preview.jpg"));
    if(!obj||obj.httpMetadata?.contentType!=="image/jpeg"||
       obj.size!==a.q.preview_bytes||obj.customMetadata?.sha256!==a.q.preview_sha256||
       !obj.checksums?.sha256||hex(obj.checksums.sha256)!==a.q.preview_sha256)
      return json({error:"technical_preview_integrity_HOLD"},409);
    return new Response(obj.body,{headers:{"content-type":"image/jpeg",
      "cache-control":"private,no-store","x-content-type-options":"nosniff"}});
  }
  if(path==="/api/editorial/job/import-preview"&&method==="GET"){
    if(!a.imported||!a.output)return json({error:"mg4k_import_not_ready"},409);
    const q=a.output,o=await env.TROPICANA_EDITORIAL_R2.get(q.preview_key);
    if(!o||o.size!==q.preview_bytes||o.httpMetadata?.contentType!=="image/jpeg"||hex(o.checksums?.sha256||new ArrayBuffer(0))!==q.preview_sha256)
      return json({error:"editorial_import_preview_lineage_HOLD"},409);
    return new Response(o.body,{headers:{"content-type":"image/jpeg","cache-control":"private,no-store","x-content-type-options":"nosniff","x-editorial-master-sha256":q.master_sha256}});
  }
  if(path==="/api/editorial/job/import-status"&&method==="GET") {
    if(!a.imported)return json({error:"mg4k_import_not_ready"},409);
    const m=a.imported;
    return json({ok:true,job_id:id,project:job.project,filename:job.filename,
      stage:"MG4K_MASTER_IMPORTED",source_sha256:job.source_sha256,
      master_sha256:m.master_sha256,master_bytes:m.master_bytes,
      master_bit_depth:m.master_bit_depth,locked:true,output_kind:a.output.output_kind,canvas_run_id:a.output.canvas_run_id||null,
      locks:m.locks,mg4k_locks:m.mg4k_locks,
      human_QA_at:m.QA.at,generation_started:false,
      message:"Файл в хранилище MG 4K. Художественная генерация не запускалась."});
  }

  if(path==="/api/editorial/job/decision"&&method==="POST") {
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    if(!["APPROVED","REWORK_REQUESTED"].includes(input?.decision))return json({error:"invalid_decision"},400);
    const categories=input?.categories;
    if(input.decision==="REWORK_REQUESTED"&&
       (!Array.isArray(categories)||!categories.length||categories.length>DEFECT_TYPES.length||
        new Set(categories).size!==categories.length||!categories.every(x=>DEFECT_TYPES.includes(x))||
        typeof input.note!=="string"||input.note.trim().length<12||input.note.trim().length>2000))
      return json({error:"structured_rework_remarks_required"},400);
    if(input.decision==="APPROVED"&&
      !["preview_reviewed","geometry","materials","no_hdr"].every(k=>input.checks?.[k]===true))
      return json({error:"visual_QA_checklist_required"},400);
    if(a.d)return json(a.d.decision===input.decision?{ok:true,idempotent:true,decision:a.d.decision}:{error:"decision_already_recorded"},a.d.decision===input.decision?200:409);
    if(!a.q)return json({error:"technical_master_not_ready_or_failed_QA"},409);
    if(input.master_sha256!==a.q.master_sha256)return json({error:"master_hash_mismatch"},409);
    const geometryOverride=input.decision==="APPROVED"&&measuredGeometryHold(a.q);
    if(geometryOverride){
      if(input.operator_geometry_override!==true||input.preview_sha256!==a.q.preview_sha256)
        return json({error:"geometry_correction_HOLD"},409);
      const preview=await env.TROPICANA_EDITORIAL_R2.head(key(id,"technical/fullres-preview.jpg"));
      if(!preview||preview.size!==a.q.preview_bytes||preview.httpMetadata?.contentType!=="image/jpeg"||
        preview.customMetadata?.sha256!==a.q.preview_sha256||!preview.checksums?.sha256||hex(preview.checksums.sha256)!==a.q.preview_sha256)
        return json({error:"technical_preview_integrity_HOLD"},409);
    }
    const d={schema:1,job_id:id,decision:input.decision,source_sha256:job.source_sha256,
      master_sha256:a.q.master_sha256,at:new Date().toISOString(),owner_session_id:owner.session.id,
      visual_qa_checks:input.decision==="APPROVED"?input.checks:null,
      auto_canvas_paid_confirmed:input.decision==="APPROVED"&&input.auto_canvas_paid_confirmed===true,
      operator_geometry_override:geometryOverride?{decision:"USER_ACCEPTED",automatic_verdict:"HOLD",reason:geometryHoldReason(a.q),preview_sha256:a.q.preview_sha256}:null,
      categories:input.decision==="REWORK_REQUESTED"?categories:null,
      note:input.decision==="REWORK_REQUESTED"?input.note.trim():null,
      revision_num:job.revision_num||1,
      frontal_review_context:a.q.final_frontal_review?{root_job_id:job.root_job_id||id,technical_version:a.q.technical_version,review:a.q.final_frontal_review}:null};
    const result=await env.TROPICANA_EDITORIAL_R2.put(key(id,"technical/decision.json"),JSON.stringify(d),{
      onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}
    });
    if(!result)return json({error:"decision_race_retry_status"},409);
    // Only the newly recorded, explicitly authorized decision can dispatch
    // an automatic generation. Status reads, reloads and duplicate decisions
    // never initiate paid work. No missing canvas means no provider call.
    if(d.auto_canvas_paid_confirmed&&canvasPlan(a.q,job)){
      let canvas_start;
      try{
        const response=await dispatchCanvasFill(env,id,job,{...a,d,approved:true},{master_sha256:d.master_sha256,paid_confirmed:true});
        canvas_start={...(await response.json()),http_status:response.status};
      }catch(error){canvas_start={ok:false,error:"canvas_auto_dispatch_failed",http_status:503};}
      return json({ok:true,decision:d.decision,at:d.at,job_id:id,canvas_start});
    }
    const output=d.decision==="APPROVED"?finalMaster(job,a.q,a.canvas):null;
    const project_save=output?await trySaveProjectResult(env,job,output):null;
    return json({ok:true,decision:d.decision,at:d.at,job_id:id,project_save});
  }

  if(path==="/api/editorial/job/geometry-feedback"&&method==="POST"){
    let input;try{input=await request.json()}catch{return json({error:"invalid_json"},400)}
    if(!FRONT_FEEDBACK.has(input?.label))return json({error:"invalid_geometry_feedback"},422);
    const draft=await draftMaster(env,job,a);
    if(!draft||input.master_sha256!==draft.q.master_sha256)return json({error:"draft_version_mismatch"},409);
    const value={schema:1,source_sha256:job.source_sha256,owner_session_id:job.owner_session_id,
      job_id:id,reviewed_job_id:draft.job.job_id,master_sha256:draft.q.master_sha256,label:input.label,at:new Date().toISOString()};
    // Preserve each observation, even though the latest label remains available for legacy rework UI.
    await env.TROPICANA_EDITORIAL_R2.put(key(id,"diagnostics/geometry-feedback-history/"+crypto.randomUUID()+".json"),JSON.stringify(value),{onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}});
    await env.TROPICANA_EDITORIAL_R2.put(geometryFeedbackKey(job),JSON.stringify(value),{httpMetadata:{contentType:"application/json"}});
    return json({ok:true,label:value.label});
  }
  if(path==="/api/editorial/job/draft-download"&&method==="GET"){
    const draft=await draftMaster(env,job,a);
    if(!draft)return json({error:"verified_draft_not_available"},409);
    const {q}=draft;
    const master=await env.TROPICANA_EDITORIAL_R2.get(q.master_key);
    if(!master||master.size!==q.master_bytes||master.httpMetadata?.contentType!=="image/tiff"||
      !master.checksums?.sha256||hex(master.checksums.sha256)!==q.master_sha256)
      return json({error:"draft_integrity_HOLD"},409);
    return new Response(master.body,{headers:{
      "content-type":"image/tiff","content-length":String(master.size),
      "content-disposition":'attachment; filename="MG4K_DRAFT_UNAPPROVED_'+draft.job.job_id+'.tif"',
      "x-editorial-review":"DRAFT_GEOMETRY_NOT_APPROVED",
      "cache-control":"private,no-store","x-content-type-options":"nosniff"
    }});
  }
  if(path==="/api/editorial/job/download"&&method==="GET") {
    if(!a.approved)return json({error:"human_QA_approval_required"},409);
    const master=await env.TROPICANA_EDITORIAL_R2.get(a.q.master_key);
    if(!master||master.size!==a.q.master_bytes)return json({error:"master_missing"},409);
    return new Response(master.body,{headers:{
      "content-type":"image/tiff","content-length":String(master.size),
      "content-disposition":'attachment; filename="MG4K_TECH_MASTER_'+id+'.tif"',
      "cache-control":"private, no-store","x-content-type-options":"nosniff"
    }});
  }

  if(path==="/api/editorial/job/handoff"&&method==="POST") {
    let handoffInput={};
    if(request.body){
      try{handoffInput=await request.json()}catch{return json({error:"invalid_handoff_json"},400)}
    }
    const target=String(handoffInput?.target_id||"marins-mg4k");
    if(target!=="marins-mg4k")
      return json({error:"receiver_not_integrated_for_16bit_TIFF",
        requested_target:target,available_target:"marins-mg4k"},409);
    if(!a.approved)return json({error:"human_QA_approval_required"},409);
    const output=a.output;
    if(!output)return json({error:"canvas_visual_review_required_before_handoff"},409);
    // A browser-local Spatial receipt is evidence only. Registration and
    // approval are separate immutable server records.
    const spatialGate=spatialHandoffGate({job,tech:a.q,decision:a.d,output,
      candidate:a.spatialCandidate,candidateRecordSha:a.spatialCandidateSha,approval:a.spatialApproval});
    if(!spatialGate.allowed)return json({
      error:spatialGate.code,spatial_handoff_required:spatialGate.required,
      message:"Spatial-кандидат требует отдельного серверного source-bound утверждения."
    },409);
    const saved=await trySaveProjectResult(env,job,output);
    if(!saved.ok)return json({error:saved.error},409);
    const transfer=await importIntoMg4k(env,job,output);
    if(transfer.error)return json({error:transfer.error},transfer.code);
    const manifest={
      schema:2,type:"MG4K_TECHNICAL_HANDOFF",job_id:id,project:job.project,
      source_key:job.source_key,source_sha256:job.source_sha256,
      master_key:output.master_key,master_sha256:output.master_sha256,
      master_bytes:output.master_bytes,master_bit_depth:16,output_kind:output.output_kind,project_result_key:saved.key,
      parent_master_sha256:output.parent_master_sha256||null,canvas_run_id:output.canvas_run_id||null,
      QA:{decision:"APPROVED",at:a.d.at,source_sha256:a.d.source_sha256,master_sha256:a.d.master_sha256},
      locks:LOCKS,mg4k_locks:{camera:"hard",composition:"hard",geometry:"hard",architecture:"hard",facade_details:"hard",textures:"hard",text_signage:"hard",interior:"hard",furniture:"hard"},
      mg4k_master_key:transfer.dest,mg4k_master_bytes:transfer.size,
      spatial_approval:spatialGate.required?{
        schema:spatialGate.approval.schema,candidate_sha256:spatialGate.approval.candidateSha,
        approved_at:spatialGate.approval.approvedAt,
        scene_sha256:spatialGate.approval.sceneSha,pose_receipt_sha256:spatialGate.approval.poseReceiptSha,
        unknown_mask_sha256:spatialGate.approval.unknownMaskSha,
        protection_mask_sha256:spatialGate.approval.protectionMaskSha,
        protection_receipt_sha256:spatialGate.approval.protectionReceiptSha,
        uncertainty_sha256:spatialGate.approval.uncertaintySha,
        unknown_pixels:spatialGate.approval.unknownPixels,
        unknown_pixels_policy:spatialGate.approval.unknownPixelsPolicy,
        hidden_geometry_verified:false
      }:null,
      generation_authorized:false,stage:"MG4K_MASTER_IMPORTED"
    };
    const result=await env.TROPICANA_EDITORIAL_R2.put(key(id,output.handoff_record),JSON.stringify(manifest),{
      onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}
    });
    // Stages an immutable manifest; does not create or launch an expensive MG4K job.
    if(!result) {
      const old=await env.TROPICANA_EDITORIAL_R2.get(key(id,output.handoff_record));
      if(!old)return json({error:"handoff_conflict"},409);
      const existing=await old.json();
      if(existing.master_sha256!==manifest.master_sha256)return json({error:"handoff_hash_conflict"},409);
    }
    return json({ok:true,job_id:id,stage:"MG4K_MASTER_IMPORTED",
      project_result_key:saved.key,mg4k_import_url:"/?editorial_import="+encodeURIComponent(id),
      message:"Утверждённый TIFF перенесён в хранилище MG 4K; художественная генерация не запускалась.",
      generation_started:false});
  }
  return json({error:"job_api_not_found"},404);
}
