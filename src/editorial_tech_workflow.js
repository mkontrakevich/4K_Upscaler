import {archiveTechnicalCandidate} from "./editorial_diagnostic_protocol.js";
import {fullExtentProof} from "./editorial_full_extent_proof.js";
import { WorkflowEntrypoint } from "cloudflare:workers";
import { getContainer } from "@cloudflare/containers";
import { runCanvasFill } from "./editorial_canvas_fill.js";
import { persistGeometryExperience,geometryHistoryHint } from "./editorial_geometry_experience.js";

// Independent container instance: no Internet, no OpenRouter credentials, no
// main MG4K processor recycling, and no accidental paid generation.
const INSTANCE="editorial-tech-v1";
const ROOT=id=>"tropicana-park/editorial-jobs/"+id+"/";
const ID=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const SHA=/^[0-9a-f]{64}$/;
const hex=buf=>Array.from(new Uint8Array(buf),v=>v.toString(16).padStart(2,"0")).join("");
const fromHex=s=>Uint8Array.from(s.match(/../g)||[],h=>parseInt(h,16)).buffer;
const endpoint=(id,action)=>"http://container/editorial-tech/jobs/"+id+"/"+action;

// Keep the strict diagnostic verdict separate from the owner-approved geometry
// acceptance envelope. Recompute the decision from measured evidence.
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

async function update(env,id,s,previewOnly=false){
  await env.TROPICANA_EDITORIAL_R2.put(ROOT(id)+(previewOnly?"preview-state.json":"processing-state.json"),
    JSON.stringify({...s,job_id:id,updated_at:new Date().toISOString()}),
    {httpMetadata:{contentType:"application/json"}});
}
async function processor(env){
  const c=getContainer(env.MG4K_PROCESSOR,INSTANCE);
  await c.startAndWaitForPorts({
    ports:[8080],
    startOptions:{enableInternet:false,envVars:{
      MG4K_HEADLESS:"1",MG4K_EDITORIAL_TECH_ROOT:"/tmp/mg4k-editorial-tech",
      MG4K_JOBS_ROOT:"/tmp/mg4k-jobs",MG4K_HEALTH_PORT:"8080",
      MG4K_CONTAINER_BUILD_ID:INSTANCE
    }},
    cancellationOptions:{portReadyTimeoutMS:60000}
  });
  const health=await c.fetch(new Request("http://container/healthz"));
  const info=health.ok?await health.json():{};
  if(info.editorial_geometry_policy_version!==3||info.editorial_photometry_policy!=="EVIDENCE_ONLY_V2"||info.editorial_plumb_line_policy!=="PLUMB_LINE_GUARD_V1")
    throw Error("EDITORIAL_PROCESSOR_VERSION_MISMATCH: deployed container lacks current geometry/photometry/straight-line policy");
  return c;
}
async function start(env,id,job,previewOnly=false){
  let input=await env.TROPICANA_EDITORIAL_R2.get(job.source_key);
  if(!input||input.size!==job.source_bytes||!input.body)throw Error("source_missing_or_size_changed");
  const nativeSha=input.checksums?.sha256?hex(input.checksums.sha256):null;
  const metadataSha=input.customMetadata?.sha256||null;
  if(nativeSha&&nativeSha!==job.source_sha256)throw Error("source_R2_checksum_mismatch");
  if(metadataSha&&metadataSha!==job.source_sha256)throw Error("source_SHA_metadata_mismatch");
  if(!nativeSha&&!metadataSha)throw Error("source_SHA_evidence_missing");
  const plan=job.correction_plan,parentPhoto=!previewOnly&&plan?.photometric_policy==="EXPLICIT_PARENT_MASTER_V2";
  let inputSha=job.source_sha256,inputMime=job.mime;
  if(parentPhoto){
    if(!ID.test(plan.parent_job_id)||!SHA.test(plan.parent_master_sha256)||plan.original_source_sha256!==job.source_sha256)
      throw Error("parent_lineage_invalid");
    await input.body.cancel();
    const parentQA=await env.TROPICANA_EDITORIAL_R2.get(ROOT(plan.parent_job_id)+"technical/qa.json");
    const pq=parentQA?await parentQA.json():null;
    if(!pq||pq.job_id!==plan.parent_job_id||pq.source_sha256!==job.source_sha256||
       pq.master_sha256!==plan.parent_master_sha256||pq.master_bytes!==plan.parent_master_bytes||
       pq.geometry!==plan.parent_context?.geometry||pq.width!==plan.parent_context?.width||pq.height!==plan.parent_context?.height||
       pq.source_kind!==plan.parent_context?.source_kind||pq.source_signal_bits!==plan.parent_context?.source_signal_bits||
       pq.technical_status!=="TECHNICAL_QA_PASS"||pq.master_bit_depth!==16)
      throw Error("parent_QA_integrity_HOLD");
    input=await env.TROPICANA_EDITORIAL_R2.get(ROOT(plan.parent_job_id)+"technical/master16.tif");
    if(!input||!input.body||input.size!==plan.parent_master_bytes||
       input.httpMetadata?.contentType!=="image/tiff"||
       input.customMetadata?.sha256!==plan.parent_master_sha256||
       !input.checksums?.sha256||hex(input.checksums.sha256)!==plan.parent_master_sha256)
      throw Error("parent_TIFF_integrity_HOLD");
    inputSha=plan.parent_master_sha256;inputMime="image/tiff";
  }
  const c=await processor(env);
  const {readable,writable}=new FixedLengthStream(input.size);
  const copy=input.body.pipeTo(writable);
  const request=new Request(endpoint(id,previewOnly?"preview-start":"start"),{
    method:"POST",body:readable,headers:{
      "content-type":inputMime,
      "x-source-sha256":inputSha,
      "x-source-filename":encodeURIComponent(job.filename),"x-mg4k-source-size":String(input.size),
      ...(job.correction_plan?{"x-mg4k-correction-plan":encodeURIComponent(JSON.stringify(job.correction_plan))}:{}),
      ...(!previewOnly&&job.scene_intelligence?{"x-mg4k-scene-intelligence":encodeURIComponent(JSON.stringify(job.scene_intelligence))}:{}),
      ...(!previewOnly&&!job.correction_plan&&job.geometry_history?{"x-mg4k-geometry-history":encodeURIComponent(JSON.stringify(job.geometry_history))}:{})
    }
  });
  const fetchPromise=c.fetch(request);
  const [res]=await Promise.all([fetchPromise,copy]);
  const data=await res.json().catch(()=>({}));
  if(!res.ok)throw Error("technical_start_"+res.status+":"+String(data.error||"unknown"));
  return {status:String(data.status||"QUEUED")};
}
async function status(env,id,previewOnly=false){
  const c=await processor(env);
  const r=await c.fetch(new Request(endpoint(id,previewOnly?"preview-status":"status")));
  if(!r.ok)throw Error("technical_status_http_"+r.status);
  return r.json();
}
async function proof(env,id,job){
  const c=await processor(env);
  const r=await c.fetch(new Request(endpoint(id,"qa")));
  if(!r.ok)throw Error("technical_QA_missing_"+r.status);
  const qa=await r.json();
  // Archive before any QA rejection; never store this as an approved technical proof.
  await archiveTechnicalCandidate(env,id,job,qa);
  try{
    await persistGeometryExperience(env,id,job,qa,n=>c.fetch(new Request(endpoint(id,"geometry-attempt-"+n))));
  }catch(error){
    await recordExperienceFailure(env,id,job,"ARCHIVE_FAILED",error).catch(()=>{});
  }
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
         !Number.isFinite(ph.exposure_ev)||ph.exposure_ev<0||ph.exposure_ev>(qa.source_kind==="CAMERA_RAW"&&ph.evidence?.dark_raw_headroom?.policy==="DARK_RAW_GLOBAL_GAIN_V1"&&ph.evidence.dark_raw_headroom.vertical_tracks>=8&&ph.evidence.dark_raw_headroom.horizontal_lines>=20&&ph.evidence?.lighting_profile==="LOW_KEY_ARCHITECTURE_CANDIDATE"&&ph.evidence?.scene_basis==="MEASURED_ARCHITECTURE_HYPOTHESIS"&&ph.gain_rgb?.every(x=>x===1)&&ph.evidence?.display_luminance_percentiles?.p50>.003&&ph.evidence.display_luminance_percentiles.p50<=.035&&ph.evidence.display_luminance_percentiles.p95>.065&&ph.evidence.display_luminance_percentiles.p95<.22&&ph.evidence.display_luminance_percentiles.p99<.35&&ph.evidence.source_saturated_fraction<.001&&ph.evidence.display_luminance_percentiles.p95-ph.evidence.display_luminance_percentiles.p50>.05?1.5:.50)||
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
      ["HORIZONTAL_BANDS",()=>p.frontal_review_focus!=="UPPER_AND_LOWER_HORIZONTALS"||["upper","lower"].every(band=>{
        const v=q?.automatic_anchor_evidence?.residual_QA?.horizontal_bands?.[band];
        return Number.isInteger(v?.support)&&v.support>=3&&Number.isFinite(v.before_p90_deg)&&
          v.before_p90_deg>=0&&Number.isFinite(v.after_p90_deg)&&v.after_p90_deg>=0&&
          v.after_p90_deg<=Math.min(.70,Math.max(.35,v.before_p90_deg+.15));
      })],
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
  return qa;
}

// ContainerProxy responses expose a Content-Length header, but their ReadableStream
// is not considered length-bearing by the R2 binding. FixedLengthStream restores
// a strict content length without buffering a potentially large 16-bit TIFF.
async function persistKnownLength(env,key,response,expectedSize,options){
  if(!Number.isSafeInteger(expectedSize)||expectedSize<=0||!response.body)
    throw Error("technical_stream_expected_length_invalid");
  const bucket=env.TROPICANA_EDITORIAL_R2;
  const already=await bucket.head(key);
  if(already){
    if(already.size!==expectedSize||
       already.customMetadata?.sha256!==options.customMetadata?.sha256||
       !already.checksums?.sha256||
       hex(already.checksums.sha256)!==options.customMetadata.sha256)
      throw Error("technical_output_collision_integrity_HOLD");
    await response.body.cancel();
    return already;
  }
  const {readable,writable}=new FixedLengthStream(expectedSize);
  const copy=response.body.pipeTo(writable);
  const save=bucket.put(key,readable,options);
  const [,stored]=await Promise.all([copy,save]);
  if(!stored)throw Error("technical_output_conditional_write_HOLD");
  return stored;
}

// A failed quality proof may still have a viewable candidate. Store only an
// integrity-checked JPEG in an isolated diagnostic namespace, never a master.
async function recordExperienceFailure(env,id,job,stage,error){
 const record={policy:"GEOMETRY_EXPERIENCE_TERMINAL_V1",job_id:id,source_sha256:job.source_sha256,
  revision_num:job.revision_num||1,stage,error_code:String(error?.message||error||"unknown").split(":")[0].slice(0,100),
  at:new Date().toISOString(),effect:"DIAGNOSTIC_ONLY"};
 await env.TROPICANA_EDITORIAL_R2.put(ROOT(id)+"diagnostics/geometry-experience-terminal-"+stage+".json",JSON.stringify(record),{
  onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}});
}
// Stage previews are independent of final TIFF QA and survive later failure.
async function persistStagePreviews(env,id,job){
 const c=await processor(env),bucket=env.TROPICANA_EDITORIAL_R2;
 for(const stage of ["optics","photometry","geometry"]){
  const k=ROOT(id)+"diagnostics/stage-"+stage+".jpg";
  if(await bucket.head(k))continue;
  try{
   const res=await c.fetch(new Request(endpoint(id,"stage-"+stage+"-meta")));
   if(!res.ok)continue;
   const m=await res.json();
   if(m.policy!=="TECH_STAGE_PREVIEW_V1"||m.job_id!==id||m.source_sha256!==job.source_sha256||
     m.stage!==stage||m.preview_only!==true||!SHA.test(String(m.sha256||""))||
     !Number.isSafeInteger(m.bytes)||m.bytes<4||m.bytes>8*1024*1024)continue;
   const img=await c.fetch(new Request(endpoint(id,"stage-"+stage)));
   if(!img.ok||img.headers.get("content-type")!=="image/jpeg"||Number(img.headers.get("content-length"))!==m.bytes)continue;
   await persistKnownLength(env,k,img,m.bytes,{
     onlyIf:new Headers({"If-None-Match":"*"}),sha256:fromHex(m.sha256),httpMetadata:{contentType:"image/jpeg"},
     customMetadata:{kind:"TECH_STAGE_PREVIEW",job_id:id,source_sha256:job.source_sha256,sha256:m.sha256,stage,
       operation_status:String(m.operation_status||"UNVERIFIED").slice(0,40)}
   });
  }catch{}
 }
}
async function recoverExperience(env,id,job,stage,error){
 await persistStagePreviews(env,id,job).catch(()=>{});
 try{
   const c=await processor(env);
   const response=await c.fetch(new Request(endpoint(id,"geometry-experience-checkpoint")));
   if(response.ok){
     const checkpoint=await response.json();
     await persistGeometryExperience(env,id,job,checkpoint,n=>c.fetch(new Request(endpoint(id,"geometry-attempt-"+n))));
   }
 }catch{}
 await recordExperienceFailure(env,id,job,stage,error).catch(()=>{});
}
async function persistRejectedPreview(env,id,job){
 const c=await processor(env);
 const r=await c.fetch(new Request(endpoint(id,"qa")));
 if(!r.ok)return false;
 const q=await r.json();
 if(q.job_id!==id||q.source_sha256!==job.source_sha256||
    !SHA.test(String(q.preview_sha256||""))||!Number.isSafeInteger(q.preview_bytes)||
    q.preview_bytes<4||q.preview_bytes>64*1024*1024)return false;
 const view=await c.fetch(new Request(endpoint(id,"preview")));
 if(!view.ok||view.headers.get("content-type")!=="image/jpeg"||
    Number(view.headers.get("content-length"))!==q.preview_bytes)return false;
 await persistKnownLength(env,ROOT(id)+"diagnostics/rejected-preview.jpg",view,q.preview_bytes,{
    onlyIf:new Headers({"If-None-Match":"*"}),sha256:fromHex(q.preview_sha256),
    httpMetadata:{contentType:"image/jpeg"},
    customMetadata:{sha256:q.preview_sha256,source_sha256:job.source_sha256,job_id:id,kind:"UNVERIFIED_TECH_PREVIEW"}
 });
 return true;
}

async function persist(env,id,job,qa){
  const c=await processor(env);
  const master=await c.fetch(new Request(endpoint(id,"master")));
  if(!master.ok||master.headers.get("content-type")!=="image/tiff"||
     Number(master.headers.get("content-length"))!==qa.master_bytes)
    throw Error("master_stream_missing_or_invalid");
  const output=ROOT(id)+"technical/master16.tif";
  await persistKnownLength(env,output,master,qa.master_bytes,{
    onlyIf:new Headers({"If-None-Match":"*"}),sha256:fromHex(qa.master_sha256),
    httpMetadata:{contentType:"image/tiff"},
    customMetadata:{sha256:qa.master_sha256,source_sha256:job.source_sha256,job_id:id}
  });
  const head=await env.TROPICANA_EDITORIAL_R2.head(output);
  if(!head||head.size!==qa.master_bytes||
     head.customMetadata?.sha256!==qa.master_sha256||
     !head.checksums?.sha256||hex(head.checksums.sha256)!==qa.master_sha256)
    throw Error("R2_master_integrity_HOLD");
  const view=await c.fetch(new Request(endpoint(id,"preview")));
  if(!view.ok||view.headers.get("content-type")!=="image/jpeg"||
     Number(view.headers.get("content-length"))!==qa.preview_bytes)
    throw Error("technical_preview_invalid");
  await persistKnownLength(env,ROOT(id)+"technical/fullres-preview.jpg",view,qa.preview_bytes,{
    onlyIf:new Headers({"If-None-Match":"*"}),sha256:fromHex(qa.preview_sha256),
    httpMetadata:{contentType:"image/jpeg"},customMetadata:{sha256:qa.preview_sha256}
  });
  const vh=await env.TROPICANA_EDITORIAL_R2.head(ROOT(id)+"technical/fullres-preview.jpg");
  if(!vh||vh.size!==qa.preview_bytes)throw Error("technical_preview_R2_HOLD");

  if(qa.source_kind==="CAMERA_RAW"){
    if(!Number.isInteger(qa.source_preview_bytes)||qa.source_preview_bytes<10000||
       !SHA.test(String(qa.source_preview_sha256||"")))
      throw Error("RAW_source_preview_QA_missing");
    let sourceView;
    if(job.correction_plan?.photometric_policy==="EXPLICIT_PARENT_MASTER_V2"){
      const parentView=await env.TROPICANA_EDITORIAL_R2.get(ROOT(job.correction_plan.parent_job_id)+"technical/source-preview.jpg");
      if(!parentView||parentView.size!==qa.source_preview_bytes||!parentView.checksums?.sha256||
         hex(parentView.checksums.sha256)!==qa.source_preview_sha256||parentView.customMetadata?.sha256!==qa.source_preview_sha256)
        throw Error("parent_RAW_preview_integrity_HOLD");
      sourceView=new Response(parentView.body,{headers:{"content-type":"image/jpeg","content-length":String(parentView.size)}});
    }else sourceView=await c.fetch(new Request(endpoint(id,"source-preview")));
    if(!sourceView.ok||sourceView.headers.get("content-type")!=="image/jpeg"||
       Number(sourceView.headers.get("content-length"))!==qa.source_preview_bytes)
      throw Error("RAW_source_preview_invalid");
    await persistKnownLength(env,ROOT(id)+"technical/source-preview.jpg",sourceView,qa.source_preview_bytes,{
      onlyIf:new Headers({"If-None-Match":"*"}),sha256:fromHex(qa.source_preview_sha256),
      httpMetadata:{contentType:"image/jpeg"},
      customMetadata:{sha256:qa.source_preview_sha256,source_sha256:job.source_sha256,kind:"raw_neutral_source_preview"}
    });
  }
  await env.TROPICANA_EDITORIAL_R2.put(ROOT(id)+"technical/qa.json",JSON.stringify(qa),{
    onlyIf:new Headers({"If-None-Match":"*"}),httpMetadata:{contentType:"application/json"}
  });
  return {master_sha256:qa.master_sha256,master_bytes:qa.master_bytes,
          signal_bits:qa.source_signal_bits,geometry:qa.geometry};
}

async function runSourcePreview(env,id,job,step){
  // Thumbnail extraction is a separate, free, non-generative operation.
  // The technical master Workflow must never be invoked on upload.
  if(job.mime!=="application/x-camera-raw"||job.correction_plan)
    throw Error("preview_only_requires_original_camera_raw");
  await update(env,id,{status:"PROCESSING",stage:"RAW_thumbnail_only",
    message:"Извлекается превью RAW; техническая коррекция ещё не запущена."},true);
  await step.do("transfer-source-for-preview",async()=>{const result=await start(env,id,job,true);if(result.status==="UPLOADING")throw Error("RAW_preview_transfer_incomplete");return result});
  let ready=null;
  for(let n=0;n<120;n++){
    await step.sleep("preview-wait-"+n,"2 seconds");
    const state=await step.do("preview-poll-"+n,()=>status(env,id,true));
    if(state.status==="READY"){ready=state;break}
    if(state.status==="FAILED")throw Error("RAW_thumbnail_failed:"+String(state.error||"unknown"));
  }
  if(!ready)throw Error("RAW_thumbnail_timeout");
  if(!Number.isSafeInteger(ready.preview_bytes)||ready.preview_bytes<10000||
     !SHA.test(String(ready.preview_sha256||""))||
     ready.source_sha256!==job.source_sha256||
     ready.preview_kind!=="RAW_CAMERA_THUMBNAIL_NOT_TECH_MASTER")
    throw Error("RAW_thumbnail_QA_invalid");
  const c=await processor(env);
  const image=await c.fetch(new Request(endpoint(id,"preview-image")));
  if(!image.ok||image.headers.get("content-type")!=="image/jpeg"||
     Number(image.headers.get("content-length"))!==ready.preview_bytes)
    throw Error("RAW_thumbnail_response_invalid");
  const objectKey=ROOT(id)+"preview/source-preview.jpg";
  await persistKnownLength(env,objectKey,image,ready.preview_bytes,{
    onlyIf:new Headers({"If-None-Match":"*"}),sha256:fromHex(ready.preview_sha256),
    httpMetadata:{contentType:"image/jpeg"},
    customMetadata:{sha256:ready.preview_sha256,source_sha256:job.source_sha256,
      kind:"RAW_PREVIEW_ONLY_NO_CORRECTION"}
  });
  const head=await env.TROPICANA_EDITORIAL_R2.head(objectKey);
  if(!head||head.size!==ready.preview_bytes||
     head.customMetadata?.sha256!==ready.preview_sha256||
     !head.checksums?.sha256||hex(head.checksums.sha256)!==ready.preview_sha256)
    throw Error("RAW_preview_R2_integrity_HOLD");
  await update(env,id,{status:"READY",stage:"source_preview_ready",
    source_sha256:job.source_sha256,preview_sha256:ready.preview_sha256,
    preview_bytes:ready.preview_bytes,generation_started:false,
    message:"Превью загружено. Анализ и коррекция — только по вашей кнопке."},true);
  return {job_id:id,status:"SOURCE_PREVIEW_READY",technical_processing_started:false};
}

export class EditorialTechWorkflow extends WorkflowEntrypoint{
  async run(event,step){
    const payload=typeof event.payload==="string"?JSON.parse(event.payload):event.payload||{};
    const id=String(payload.job_id||"");
    if(!ID.test(id))throw Error("invalid_technical_job_id");
    const env=this.env,root=ROOT(id);
    if(payload.canvas_fill_run_id)return runCanvasFill(env,id,String(payload.canvas_fill_run_id),step,processor);
    try {
      const job=await step.do("verify-intake",async()=>{
        const o=await env.TROPICANA_EDITORIAL_R2.get(root+"job.json");
        if(!o)throw Error("technical_job_missing");
        const j=await o.json();
        if(j.job_id!==id||!SHA.test(j.source_sha256)||j.source_bytes>90*1024*1024)
          throw Error("technical_job_invalid");
        return {job_id:id,root_job_id:j.root_job_id||id,revision_num:j.revision_num||1,
                source_key:j.source_key,source_sha256:j.source_sha256,source_bytes:j.source_bytes,
                filename:j.filename,mime:j.mime,
                correction_plan:j.correction_plan||null};
      });
      if(payload.preview_only===true)
        return await runSourcePreview(env,id,job,step);
      await update(env,id,{status:"PROCESSING",stage:"technical_dispatch",progress:0,
        message:"Сохранённый источник проверяется и передаётся техническому процессору."});
      const semantic=await step.do("read-source-bound-scene",async()=>{
        if(job.correction_plan)return null;
        const obj=await env.TROPICANA_EDITORIAL_R2.get(root+"scene-intelligence.json");
        const r=obj?await obj.json():null;
        return r?.status==="READY"&&r.source_sha256===job.source_sha256?r:null;
      });
      job.scene_intelligence=semantic;
      job.geometry_history=await step.do("read-approved-geometry-experience",async()=>{
        if(job.correction_plan)return null;
        const object=await env.TROPICANA_EDITORIAL_R2.get(root+"job.json");
        const ownerJob=object?await object.json():null;
        if(!ownerJob||ownerJob.job_id!==id||ownerJob.source_sha256!==job.source_sha256)return null;
        try{return await geometryHistoryHint(env,ownerJob)}catch{return null}
      });
      // Reattach to a live/finished processor before considering replay from
      // the immutable source. A deployment can discard ephemeral container state.
      await step.do("start-technical-processor",async()=>{
        if(payload.recover_timeout===true){
          const p=await status(env,id);
          if(["READY","PROCESSING","QUEUED","UPLOADING"].includes(p.status))return {status:p.status,reused_processor:true};
          if(p.status!=="NOT_FOUND")throw Error("technical_resume_processor_"+String(p.status||"unknown")+":"+String(p.error||""));
        }
        return start(env,id,job);
      });
      let ready=false,restarts=0;
      // 20-minute poll budget allows the full-resolution geometry stage to
      // complete even after bounded container restarts or slot contention.
      for(let n=0;n<240;n++){
        await step.sleep("technical-poll-wait-"+n,"5 seconds");
        const state=await step.do("technical-poll-"+n,async()=>{
          const p=await status(env,id);
          if(p.status==="READY"||p.status==="FAILED"||p.status==="HOLD"||Number(p.progress)>=45)await persistStagePreviews(env,id,job).catch(()=>{});
          await update(env,id,{status:p.status==="READY"?"TECHNICAL_QA_PENDING":p.status,
            stage:p.status==="READY"?"master_verification":p.stage||"technical_processing",
            progress:p.status==="READY"?94:typeof p.progress==="number"?Math.min(93,p.progress):null,
            message:p.status==="READY"?"Мастер готов, проверяем целостность.":"Техническая обработка без HDR."});
          return {status:p.status,error:p.error||null,stage:p.stage||null,progress:p.progress??null};
        });
        if(state.status==="READY"){ready=true;break}
        if(state.status==="FAILED")throw Error("technical_processor_failed:"+String(state.error||"unknown"));
        if(state.status==="HOLD"){
          const reason=String(state.error||"technical_correction_requires_review").slice(0,240);
          await step.do("preserve-held-experience",()=>recoverExperience(env,id,job,"HOLD",reason));
          await update(env,id,{status:"HOLD",stage:"correction_hold",progress:null,
            message:"Безопасная автоматическая коррекция остановлена: "+reason,
            error:reason,last_processing_stage:state.stage||"technical_processing",last_processing_progress:state.progress??null});
          return {job_id:id,status:"HOLD",reason,generation_started:false};
        }
        if(state.status==="NOT_FOUND"){
          if(++restarts>3)throw Error("technical_processor_restart_limit");
          await step.do("restart-technical-"+n,()=>start(env,id,job));
        }
      }
      if(!ready)throw Error("technical_processing_timeout");
      let qa;
      try{
        qa=await step.do("validate-technical-QA",()=>proof(env,id,job));
      }catch(error){
        // Diagnostic preview only; a failed QA gate still fails the workflow.
        if(/technical_QA_proof_HOLD|EDITORIAL_.*_HOLD|EDITORIAL_PHOTOMETRY_POLICY_MISSING/.test(String(error?.message||error))){
          try{await step.do("preserve-rejected-preview",()=>persistRejectedPreview(env,id,job));}catch{}
        }
        throw error;
      }
      await update(env,id,{status:"TECHNICAL_QA_PENDING",stage:"master_storage",progress:97,message:"Сохраняю проверенный мастер."});
      const saved=await step.do("persist-verified-technical-master",()=>persist(env,id,job,qa));
      await update(env,id,{status:"AWAITING_HUMAN_QA",stage:"technical_qa_ready",progress:100,
        message:job.correction_plan?.type==="GEOMETRY_FACADE_QUAD_V1"?
          (job.correction_plan.anchor_mode==="AUTO_FRONT"?"Фронтальная перспектива исправлена по автоматически найденной сетке линий. Проверьте здание и окружение перед утверждением.":"Перспектива фасада скорректирована по четырём точкам. Проверьте здание и объекты вне фасада перед утверждением."):
          job.correction_plan?
          "Исправленная V2 готова: "+job.correction_plan.categories.join(", ")+
          ". Проверьте изменения визуально, автоматически не утверждается.":
          qa.auto_vertical_perspective_correction?.status==="APPLIED"?
          "Вертикальная перспектива исправлена. Проверьте геометрию и естественное схождение линий глубины.":
          qa.auto_geometry_correction?.status==="APPLIED"?
          "Камера выровнена автоматически, границы безопасно обрезаны. Проверьте сплит, архитектуру и композицию перед утверждением.":
          "Технический 16-битный TIFF готов. Проверка Auto Perspective не означает выполненную коррекцию.",
        technical_master_sha256:saved.master_sha256});
      return {job_id:id,status:"AWAITING_HUMAN_QA",...saved};
    }catch(error){
      if(payload.preview_only===true){
        await update(env,id,{status:"FAILED",stage:"raw_thumbnail_failed",
          error:String(error?.message||error).slice(0,500),
          message:"Превью RAW недоступно. Коррекция не запускалась."},true);
      }else{
        try{
          const object=await env.TROPICANA_EDITORIAL_R2.get(root+"job.json");
          const failedJob=object?await object.json():null;
          if(failedJob?.job_id===id&&SHA.test(failedJob.source_sha256))
            await step.do("preserve-failed-experience",()=>recoverExperience(env,id,failedJob,"FAILED",error));
        }catch{}
        const last=await env.TROPICANA_EDITORIAL_R2.get(ROOT(id)+"processing-state.json").then(o=>o?o.json():null).catch(()=>null);
        await update(env,id,{status:"FAILED",stage:"technical_failed",progress:null,
          last_processing_stage:last?.last_processing_stage||last?.stage||null,last_processing_progress:last?.last_processing_progress??last?.progress??null,
          error:String(error?.message||error).slice(0,1000),
          message:"Техническая обработка завершилась ошибкой. Генерация заблокирована."});
      }
      throw error;
    }
  }
}
