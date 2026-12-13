import {archiveTechnicalCandidate} from "./editorial_diagnostic_protocol.js";
import {validateTechnicalQA,TECH_QA_POLICY} from "./editorial_qa_contract.js";
import { WorkflowEntrypoint } from "cloudflare:workers";
import { getContainer } from "@cloudflare/containers";
import { runCanvasFill } from "./editorial_canvas_fill.js";

// Independent container instance: no Internet, no OpenRouter credentials, no
// main MG4K processor recycling, and no accidental paid generation.
const INSTANCE="editorial-tech-v1";
const ROOT=id=>"tropicana-park/editorial-jobs/"+id+"/";
const ID=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const SHA=/^[0-9a-f]{64}$/;
const hex=buf=>Array.from(new Uint8Array(buf),v=>v.toString(16).padStart(2,"0")).join("");
const fromHex=s=>Uint8Array.from(s.match(/../g)||[],h=>parseInt(h,16)).buffer;
const endpoint=(id,action)=>"http://container/editorial-tech/jobs/"+id+"/"+action;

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
      ...(!previewOnly&&job.scene_intelligence?{"x-mg4k-scene-intelligence":encodeURIComponent(JSON.stringify(job.scene_intelligence))}:{})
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
  return validateTechnicalQA(qa,job,id);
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
  await env.TROPICANA_EDITORIAL_R2.put(ROOT(id)+"technical/qa.json",JSON.stringify({...qa,server_qa_policy:TECH_QA_POLICY}),{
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
  await step.do("transfer-source-for-preview",()=>start(env,id,job,true));
  let ready=null;
  for(let n=0;n<48;n++){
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
        return {source_key:j.source_key,source_sha256:j.source_sha256,source_bytes:j.source_bytes,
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
      await step.do("start-technical-processor",()=>start(env,id,job));
      let ready=false;
      for(let n=0;n<96;n++){
        await step.sleep("technical-poll-wait-"+n,"5 seconds");
        const state=await step.do("technical-poll-"+n,async()=>{
          const p=await status(env,id);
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
          await update(env,id,{status:"HOLD",stage:"correction_hold",progress:null,
            message:"Безопасная автоматическая коррекция остановлена: "+reason,
            error:reason,last_processing_stage:state.stage||"technical_processing",last_processing_progress:state.progress??null});
          return {job_id:id,status:"HOLD",reason,generation_started:false};
        }
        if(state.status==="NOT_FOUND")await step.do("restart-technical-"+n,()=>start(env,id,job));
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
