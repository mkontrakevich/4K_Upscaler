import { Container, ContainerProxy, getContainer } from "@cloudflare/containers";
import { editorialApi, EditorialPhotoWorkflow } from "./editorial_photo.js";
import { verifyEditorialArtisticInput } from "./editorial_jobs.js";
export { EditorialPhotoWorkflow };
export { EditorialTechWorkflow } from "./editorial_tech_workflow.js";
import { promptAssistantEnabled, promptAssistantModel, sanitizeAssistantContext, runPromptAssistant } from "./prompt_assistant.js";

import { providerCreditPreflight, canResumeCreditJob, creditAllowsGeneration } from "./provider_credit_guard.js";
import { recoverReviewReceipt, dispatchFailureDiagnostic } from "./processor_review_recovery.mjs";
import { acquireDispatchClaim, dispatchIdentity, recordDispatchIntent, readDispatchClaim, readDispatchIntent, validDispatchState, withinDispatchGrace } from "./processor_dispatch.mjs";

import {validateTextMask,frameTextMask,validMaskEncoding} from "./text_mask_transport.mjs";

export { ContainerProxy };

export class MG4KProcessor extends Container {
  defaultPort = 8080;
  sleepAfter = "15m";
  enableInternet = true;

  onStart() {
    console.log("MG4K_PROCESSOR_STARTED");
  }

  onStop() {
    console.log("MG4K_PROCESSOR_STOPPED");
  }

  onError(error) {
    console.error("MG4K_PROCESSOR_ERROR", error);
  }

  async shutdownContainer(reason = "retired") {
    const wasRunning = Boolean(this.ctx?.container?.running);
    if (wasRunning) {
      await this.ctx.container.destroy(String(reason || "retired").slice(0, 120));
    }
    return { ok: true, was_running: wasRunning };
  }
}

const SESSION_TTL = 60 * 10;
const JOB_TTL = 60 * 60 * 24 * 7;
const PAIR_TTL = 60 * 10;
const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;
const WORKER_BUILD_ID = "pid1-tini-r11b";
const CONTAINER_BUILD_ID = "result-persist-r11b";
const CONTAINER_INSTANCE_NAME = "primary-result-persist-r11b";
const LEGACY_CONTAINER_INSTANCE_NAMES = [
  "primary-result-persist-r10a",
  "primary",
  "primary-result-persist-r10",
  "primary-result-persist-r10b",
];

const SCENE_LOCK_CATALOG = [
  { id:"camera", name:"Камера", description:"viewpoint, perspective, focal length, crop and horizon" },
  { id:"composition", name:"Композиция", description:"subject placement, framing balance, negative space and visual hierarchy" },
  { id:"geometry", name:"Геометрия", description:"object contours, proportions, massing, terrain and spatial relationships" },
  { id:"architecture", name:"Архитектура", description:"building identity, floors, openings, rooflines and design language" },
  { id:"facade_details", name:"Детали фасада", description:"mouldings, joints, cornices, railings, decorative and facade micro-elements" },
  { id:"textures", name:"Материалы / текстуры", description:"material category, finish, joints, texture direction, roughness and scale" },
  { id:"text_signage", name:"Текст / вывески", description:"letters, numerals, logos, signage, road markings and readable symbols" },
  { id:"lighting", name:"Освещение", description:"time of day, exposure, light direction, shadows, contrast and mood" },
  { id:"sky", name:"Небо / облака", description:"sky structure, clouds, atmosphere and horizon tone" },
  { id:"weather", name:"Погода", description:"rain, snow, fog, haze and atmospheric weather state" },
  { id:"vegetation", name:"Озеленение", description:"trees, shrubs, grass, planting positions, mass and character" },
  { id:"ground", name:"Земля / покрытие", description:"paving, asphalt, soil, curbs, paths and ground boundaries" },
  { id:"water", name:"Вода / отражения", description:"water bodies, reflections, puddles, shadow/reflection causal logic" },
  { id:"glass_reflections", name:"Стекло / отражения", description:"glazing, transparent surfaces, reflections and interior/exterior visibility" },
  { id:"people_vehicles", name:"Люди / транспорт", description:"count, position, scale, orientation and identity of people and vehicles" },
  { id:"faces_identity", name:"Лица / идентичность", description:"recognizable face identity, facial geometry, age cues and expression" },
  { id:"pose_body", name:"Поза / тело", description:"body pose, anatomy, hands, gesture, silhouette and proportions" },
  { id:"clothing", name:"Одежда", description:"garments, colors, cut, logos, accessories and fabric identity" },
  { id:"interior", name:"Интерьер", description:"room layout, walls, ceilings, floor, built-ins and spatial identity" },
  { id:"furniture", name:"Мебель", description:"furniture count, placement, dimensions, model and finish" },
  { id:"products", name:"Предмет / продукт", description:"hero product identity, packaging, geometry, branding and surface finish" },
  { id:"small_objects", name:"Малые объекты", description:"props, lamps, signs, street furniture and secondary scene objects" },
  { id:"color_palette", name:"Цветовая палитра", description:"dominant colors, white balance and brand/product color identity" },
  { id:"depth_of_field", name:"Глубина резкости", description:"focus plane, blur distribution, bokeh and optical depth cues" },
];

function sceneAnalysisEnabled(env) {
  const raw = String(env.SCENE_ANALYSIS_ENABLED ?? "true").trim().toLowerCase();
  return !["0","false","off","no"].includes(raw) && Boolean(String(env.OPENROUTER_API_KEY || "").trim());
}

function sceneAnalysisModel(env) {
  return String(env.SCENE_ANALYSIS_MODEL || "google/gemini-3.8-flash").trim();
}


function sceneAnalysisPrompt() {
  const catalog = SCENE_LOCK_CATALOG.map(item => `- ${item.id}: ${item.name} — ${item.description}`).join("\n");
  return `You are the MG 4K visual scene analyzer. Inspect the SOURCE image and select only LOCK parameters that are materially relevant to this exact image.

GOAL:
- hide irrelevant controls from the operator;
- recommend conservative HARD / SOFT / FREE defaults for relevant controls;
- protect identity-critical content;
- do not invent objects that are not visibly present.

RULES:
1. Return between 2 and 14 relevant locks.
2. CAMERA and COMPOSITION are normally relevant to every image.
3. If a building/exterior is visible, include GEOMETRY and ARCHITECTURE.
4. If any facade cladding, paving, tile, lattice, perforation, relief, ornament, joint rhythm or other visible surface pattern exists, include TEXTURES and recommend HARD. A changed motif is factually wrong, not a creative refinement.
5. Include TEXT_SIGNAGE with HARD whenever any visible text, logo, sign, numbers, road marking or glyph-like symbol is present, even tiny, blurred or partially unreadable. Never omit it because it is not the main subject. If uncertain, include it conservatively.
6. Include FACES_IDENTITY only when one or more recognizable human faces are visible.
7. Include POSE_BODY / CLOTHING only when people are visually important enough that drift would matter.
8. Include PRODUCTS only when a product/object is the primary subject.
9. Use HARD for identity, geometry, text/logo, recognizable faces, hero products, or other elements whose change would make the image factually wrong.
10. Use SOFT where controlled refinement is useful.
11. Use FREE only where creative variation is safe.
12. Give a concise Russian reason for every suggested lock.
13. Confidence is 0.0 to 1.0.
14. Do not return any id outside this catalog.

LOCK CATALOG:
${catalog}

Return text_regions as [left,top,right,bottom] integer boxes in 0..10000 normalized coordinates of the entire image, enclosing whole signs/logos/lettering, not individual glyphs. Include all visible text, even unreadable; use [] if no reliable localization. Never guess coordinates. Return JSON matching the supplied schema only.`;
}

function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, Math.min(bytes.length, i + chunk)));
  }
  return btoa(binary);
}

function openRouterMessageText(message) {
  const content = message?.content;
  if (typeof content === "string") return content;
  if (Array.isArray(content)) {
    return content.map(part => typeof part?.text === "string" ? part.text : "").join("").trim();
  }
  return "";
}

function sanitizeSceneAnalysis(raw) {
  const allowed = new Set(SCENE_LOCK_CATALOG.map(item => item.id));
  const seen = new Set();
  const relevant = [];
  for (const item of Array.isArray(raw?.relevant_locks) ? raw.relevant_locks : []) {
    const id = String(item?.id || "");
    if (!allowed.has(id) || seen.has(id)) continue;
    seen.add(id);
    const recommended = ["hard","soft","free"].includes(String(item?.recommended_level || "").toLowerCase())
      ? String(item.recommended_level).toLowerCase()
      : "soft";
    relevant.push({
      id,
      recommended_level: id==="text_signage"?"hard":recommended,
      confidence: Math.max(0, Math.min(1, Number(item?.confidence || 0))),
      reason: String(item?.reason || "").slice(0, 300),
    });
    if (relevant.length >= 24) break;
  }
  if (!seen.has("camera")) relevant.unshift({id:"camera",recommended_level:"hard",confidence:1,reason:"Ракурс и перспектива определяют соответствие исходнику."});
  if (!relevant.some(item => item.id === "composition")) relevant.splice(1,0,{id:"composition",recommended_level:"hard",confidence:1,reason:"Композицию и положение главного объекта следует сохранить."});
  if(validTextRegions(raw?.text_regions)&&!relevant.some(item=>item.id==="text_signage"))relevant.unshift({id:"text_signage",recommended_level:"hard",confidence:1,reason:"Обнаружены области надписей."});
  const textIndex=relevant.findIndex(item=>item.id==="text_signage");
  if(textIndex>=14)relevant.splice(2,0,...relevant.splice(textIndex,1));
  return {
    scene_type: String(raw?.scene_type || "unknown").slice(0, 120),
    summary: String(raw?.summary || "").slice(0, 700),
    relevant_locks: relevant.slice(0, 14),
    text_regions:validTextRegions(raw?.text_regions)?raw.text_regions:[],
    detected_features: (Array.isArray(raw?.detected_features) ? raw.detected_features : []).map(x=>String(x).slice(0,120)).slice(0,16),
  };
}

async function consumeSceneAnalysisBudget(env, sessionId, signReview=false) {
  const sessionKey = `scene-analysis:session:${sessionId}`;
  const current = Number(await env.SESSION_STATE_R7.get(sessionKey) || 0);
  if (current >= (signReview?40:20)) return { ok:false, error:"scene_analysis_session_limit" };
  await env.SESSION_STATE_R7.put(sessionKey, String(current + 1), { expirationTtl: SESSION_TTL });

  const hour = new Date().toISOString().slice(0, 13);
  const globalKey = `scene-analysis:hour:${hour}`;
  const globalCurrent = Number(await env.SESSION_STATE_R7.get(globalKey) || 0);
  const globalMax = Math.max(10, Math.min(1000, Number(env.SCENE_ANALYSIS_MAX_PER_HOUR || 120)));
  if (globalCurrent >= globalMax) return { ok:false, error:"scene_analysis_hourly_budget" };
  await env.SESSION_STATE_R7.put(globalKey, String(globalCurrent + 1), { expirationTtl: 7200 });
  return { ok:true };
}

// CPU OCR and paid vision review use distinct bounded budgets. Detailed OCR
// must not exhaust the existing paid scene-analysis allowance.
async function consumeTextVisionBudget(env, sessionId) {
  const sessionKey=`text-vision:session:${sessionId}`;
  const current=Number(await env.SESSION_STATE_R7.get(sessionKey)||0);
  if(current>=56)return {ok:false,error:"text_vision_session_limit"};
  const hour=new Date().toISOString().slice(0,13);
  const globalKey=`text-vision:hour:${hour}`;
  const globalCurrent=Number(await env.SESSION_STATE_R7.get(globalKey)||0);
  const globalMax=Math.max(56,Math.min(1000,Number(env.TEXT_VISION_MAX_PER_HOUR||240)));
  if(globalCurrent>=globalMax)return {ok:false,error:"text_vision_hourly_budget"};
  await env.SESSION_STATE_R7.put(sessionKey,String(current+1),{expirationTtl:SESSION_TTL});
  await env.SESSION_STATE_R7.put(globalKey,String(globalCurrent+1),{expirationTtl:7200});
  return {ok:true};
}
async function consumePromptAssistantBudget(env, sessionId) {
  const sessionKey=`prompt-assistant:session:${sessionId}`;
  const current=Number(await env.SESSION_STATE_R7.get(sessionKey)||0);
  if(current>=60)return {ok:false,error:"prompt_assistant_session_limit"};
  await env.SESSION_STATE_R7.put(sessionKey,String(current+1),{expirationTtl:SESSION_TTL});
  const hour=new Date().toISOString().slice(0,13);
  const globalKey=`prompt-assistant:hour:${hour}`;
  const globalCurrent=Number(await env.SESSION_STATE_R7.get(globalKey)||0);
  const globalMax=Math.max(20,Math.min(2000,Number(env.PROMPT_ASSISTANT_MAX_PER_HOUR||300)));
  if(globalCurrent>=globalMax)return {ok:false,error:"prompt_assistant_hourly_budget"};
  await env.SESSION_STATE_R7.put(globalKey,String(globalCurrent+1),{expirationTtl:7200});
  return {ok:true};
}

// The text-localization contract is intentionally distinct from the legacy scene schema.
function decodeTextLocalization(raw) {
  if(raw?.coordinate_space!=="current_image_xy_0_1000"||!Array.isArray(raw.regions)||raw.regions.length>48)throw Error("text_localization_invalid_coordinate_space");
  return raw.regions.map(r=>{
    const v=[r?.left,r?.top,r?.right,r?.bottom];
    if(!v.every(n=>Number.isInteger(n)&&n>=0&&n<=1000)||v[2]<=v[0]||v[3]<=v[1]||typeof r.text!=="string"||!r.text.trim()||!["dark","light","mixed"].includes(r.polarity))throw Error("text_localization_invalid_region");
    return {box:v.map(n=>n*10),text:r.text.trim().slice(0,120),polarity:r.polarity};
  });
}
async function analyzeSceneWithOpenRouter(env, file, textFocus=false) {
  const key = String(env.OPENROUTER_API_KEY || "").trim();
  if (!key) throw new Error("scene_analysis_openrouter_key_missing");
  const bytes = await file.arrayBuffer();
  if (bytes.byteLength > 8 * 1024 * 1024) throw new Error("scene_analysis_file_too_large");
  const mime = String(file.type || "image/jpeg");
  const dataUrl = `data:${mime};base64,${arrayBufferToBase64(bytes)}`;

  const schema = {
    type:"object",
    additionalProperties:false,
    required:["scene_type","summary","relevant_locks","detected_features","text_regions"],
    properties:{
      scene_type:{type:"string"},
      summary:{type:"string"},
      detected_features:{type:"array",items:{type:"string"},maxItems:16},
      text_regions:{type:"array",maxItems:48,items:{type:"array",minItems:4,maxItems:4,items:{type:"integer",minimum:0,maximum:10000}}},
      relevant_locks:{
        type:"array",
        minItems:2,
        maxItems:14,
        items:{
          type:"object",
          additionalProperties:false,
          required:["id","recommended_level","confidence","reason"],
          properties:{
            id:{type:"string",enum:SCENE_LOCK_CATALOG.map(item=>item.id)},
            recommended_level:{type:"string",enum:["hard","soft","free"]},
            confidence:{type:"number",minimum:0,maximum:1},
            reason:{type:"string"},
          },
        },
      },
    },
  };

  const models=[...new Set([sceneAnalysisModel(env),String(env.SCENE_ANALYSIS_FALLBACK_MODEL||"openai/gpt-4.1-mini").trim(),"google/gemini-2.5-flash"].filter(Boolean))];
  const coord={type:"integer",minimum:0,maximum:1000};
  const focusedSchema={type:"object",additionalProperties:false,required:["coordinate_space","regions"],properties:{coordinate_space:{type:"string",enum:["current_image_xy_0_1000"]},regions:{type:"array",maxItems:48,items:{type:"object",additionalProperties:false,required:["left","top","right","bottom","text","polarity"],properties:{left:coord,top:coord,right:coord,bottom:coord,text:{type:"string"},polarity:{type:"string",enum:["dark","light","mixed"]}}}}}};
  const response = await fetch("https://openrouter.ai/api/v1/chat/completions", {
    method:"POST",
    headers:{
      authorization:`Bearer ${key}`,
      "content-type":"application/json",
      "HTTP-Referer":"https://4k-upscaler.kontrakevich.workers.dev/",
      "X-Title":"MG 4K Scene LOCK Analyzer",
    },
    body:JSON.stringify({
      models,
      provider:{allow_fallbacks:true,require_parameters:true},
      temperature:0.1,
      max_tokens:textFocus?1800:2200,
      response_format:{type:"json_schema",json_schema:{name:textFocus?"mg4k_text_regions":"mg4k_scene_lock_analysis",strict:true,schema:textFocus?focusedSchema:schema}},
      messages:[
        {role:"system",content:textFocus?`Detect only actual visible text, numbers and identifiable logos in THIS image. First locate glyph strokes, then bound each entire word or line tightly with a small background margin. Do not mark clouds, branches, shadows, windows, facade texture or decorative noise. Do not invent text or coordinates. For each region report the visible text (use [unreadable text] only if actual strokes are visible, [logo] only for an identifiable logo), and whether strokes are dark, light or mixed relative to the background. Use named left/right horizontal x coordinates and top/bottom vertical y coordinates, integers from 0 to 1000, relative to this exact supplied image: top-left is (0,0), bottom-right is (1000,1000). Do NOT use pixels, 0..10000, or coordinates relative to another image. Return coordinate_space current_image_xy_0_1000 and regions; empty regions if no actual glyphs. Include distant rooftop signage, but never confuse sky with text.`:sceneAnalysisPrompt()},
        {role:"user",content:[
          {type:"text",text:textFocus?"Locate every visible text line, word, logo and number in this image or crop. Return named left/top/right/bottom coordinates on the explicitly specified 0..1000 scale.":"Analyze this SOURCE image and propose only the relevant LOCK controls and their initial levels."},
          {type:"image_url",image_url:{url:dataUrl}},
        ]},
      ],
    }),
  });
  const payload = await response.json().catch(()=>({}));
  if (!response.ok || payload?.error || payload?.choices?.[0]?.finish_reason==="error") {
    const err=payload?.error||payload?.choices?.[0]?.error||{};
    const status=Number(response.status),code=String(err.code||status).replace(/[^a-zA-Z0-9_-]/g,"").slice(0,40),provider=String(err.metadata?.provider_name||payload?.provider||"unknown").replace(/[^a-zA-Z0-9 _.-]/g,"").slice(0,60);
    console.warn("MG4K_SCENE_PROVIDER_ERROR",JSON.stringify({status,code,provider,models,textFocus}));
    throw new Error("scene_analysis_failed:HTTP_"+status+"; code="+code+"; provider="+provider);
  }
  const text = openRouterMessageText(payload?.choices?.[0]?.message);
  let parsed;
  try { parsed = JSON.parse(text); } catch { throw new Error("scene_analysis_invalid_json"); }
  const localized=textFocus?decodeTextLocalization(parsed):null;
  const result = sanitizeSceneAnalysis(textFocus?{text_regions:localized.map(r=>r.box)}:parsed);
  const rawCost = payload?.usage?.cost;
  const cost = rawCost === null || rawCost === undefined ? null : Number(rawCost);
  return {
    ...result,
    ...(textFocus?{text_coordinate_space:"current_image_xy_0_10000",text_candidates:localized}:{}),
    model: String(payload?.model || sceneAnalysisModel(env)),
    provider: String(payload?.provider || "").slice(0,80),
    analysis_cost_usd: Number.isFinite(cost) && cost >= 0 ? cost : null,
  };
}


function decodeTextMaskReview(raw,count){
 if(!Number.isInteger(count)||count<1||count>8||!Array.isArray(raw?.reviews)||raw.reviews.length!==count)throw Error("text_mask_review_incomplete");
 const seen=new Set(),allowed=new Set(["TEXT_MASK_MATCH","NO_TEXT","MASK_MISMATCH","UNCERTAIN"]);
 const reviews=raw.reviews.map(r=>{
  if(!Number.isInteger(r?.index)||r.index<1||r.index>count||seen.has(r.index)||!allowed.has(r.decision))throw Error("text_mask_review_invalid");
  seen.add(r.index);return {index:r.index,decision:r.decision};
 });
 return reviews.sort((a,b)=>a.index-b.index);
}
async function reviewTextMasksWithOpenRouter(env,file,count,coverage=false){
 if(!Number.isInteger(count)||count<1||count>8)throw Error("text_mask_review_count_invalid");
 const key=String(env.OPENROUTER_API_KEY||"").trim();if(!key)throw Error("scene_analysis_openrouter_key_missing");
 const dataUrl="data:"+String(file.type||"image/png")+";base64,"+arrayBufferToBase64(await file.arrayBuffer());
 const models=[...new Set([String(env.TEXT_MASK_REVIEW_MODEL||"openai/gpt-4.1-mini").trim(),"google/gemini-2.5-flash",sceneAnalysisModel(env)].filter(Boolean))];
 const schema={type:"object",additionalProperties:false,required:["reviews"],properties:{reviews:{type:"array",minItems:count,maxItems:count,items:{type:"object",additionalProperties:false,required:["index","decision"],properties:{index:{type:"integer",minimum:1,maximum:count},decision:{type:"string",enum:["TEXT_MASK_MATCH","NO_TEXT","MASK_MISMATCH","UNCERTAIN"]}}}}}};
 const response=await fetch("https://openrouter.ai/api/v1/chat/completions",{method:"POST",headers:{authorization:"Bearer "+key,"content-type":"application/json","HTTP-Referer":"https://4k-upscaler.kontrakevich.workers.dev/","X-Title":"MG4K Text Mask Review"},body:JSON.stringify({models,provider:{allow_fallbacks:true,require_parameters:true},temperature:0,max_tokens:1200,response_format:{type:"json_schema",json_schema:{name:"mg4k_text_mask_review",strict:true,schema}},messages:[{role:"system",content:coverage?"Compare the left ORIGINAL half and the right half showing the same complete image tile with magenta protected pixels. Check every visible component of signage artwork: lettering, digits, stars, brand waves, logos, emblems, pictograms and decorative graphic strokes, including artwork outside all magenta regions. Preserve intentional long graphic strokes; distinguish them from unrelated roof edges, mounts, cables and architecture. Do not assume detected regions are complete. TEXT_MASK_MATCH only if all visible signage artwork contours are covered and no unrelated background or mounting structure is masked. NO_TEXT only if neither half has visible signage artwork or mask. MASK_MISMATCH if any lettering or graphic component is missing or unrelated pixels are masked. UNCERTAIN if the resolution or evidence is insufficient. Return one decision with index 1. Never guess.":"Review a contact sheet of numbered image crops. Each row has an ORIGINAL crop on the left and the exact same crop with a magenta candidate glyph mask on the right. Judge each row separately; do not assume there is text. TEXT_MASK_MATCH only when visible letters, digits or signage artwork (stars, brand waves, logos, emblems, pictograms) are present and magenta covers their real contours without marking unrelated background, mounts, cables or architecture. Do not reject an intentional graphic stroke because it is long or linear. NO_TEXT only when the original crop clearly contains no lettering or signage artwork, for example pure clouds or sky; MASK_MISMATCH when artwork exists but mask misses any visible strokes, marks unrelated pixels, or is absent; UNCERTAIN whenever resolution or evidence is insufficient. Return one decision for every numbered row, never guess. Do not treat the row number or labels outside crops as source lettering."},{role:"user",content:[{type:"text",text:coverage?"Audit the entire paired tile for any missed visible text.":"Review all "+count+" numbered crop pairs."},{type:"image_url",image_url:{url:dataUrl}}]}]})});
 const payload=await response.json().catch(()=>({}));
 if(!response.ok||payload?.error||payload?.choices?.[0]?.finish_reason==="error")throw Error("text_mask_review_provider_error_HTTP_"+response.status);
 let raw;try{raw=JSON.parse(openRouterMessageText(payload?.choices?.[0]?.message));}catch{throw Error("text_mask_review_invalid_json");}
 return {reviews:decodeTextMaskReview(raw,count),model:String(payload?.model||""),provider:String(payload?.provider||"")};
}

function processorContainer(env) {
  return getContainer(env.MG4K_PROCESSOR, CONTAINER_INSTANCE_NAME);
}

function processorContainerForJob(env, job) {
  const instanceName = String(job?.container_instance_name || CONTAINER_INSTANCE_NAME);
  return {
    instanceName,
    container: getContainer(env.MG4K_PROCESSOR, instanceName),
  };
}

function hasArchivedResult(job) {
  return Boolean(
    job?.archive_final_key
    || job?.archive_result_key
    || (Array.isArray(job?.archive_donor_keys) && job.archive_donor_keys.length)
  );
}

function persistedReviewIsDurable(job) {
  return String(job?.status || "") === "review"
    && Boolean(job?.result_key || hasArchivedResult(job))
    && Number(job?.result_bytes || 0) > 0
    && Boolean(job?.result_persisted_at);
}

function persistedDecisionIsDurable(job) {
  return String(job?.status || "") === "decision_pending"
    && Boolean(job?.result_key)
    && Number(job?.result_bytes || 0) > 0
    && ["approve", "reject", "skip"].includes(String(job?.decision || ""));
}

async function reconcilePersistedReview(env, job) {
  if (job?.status !== "review" || persistedReviewIsDurable(job)) return job;
  const repaired = await recoverReviewReceipt(env.TEMP_BUFFER_R7, job, (j,digest)=>
    protectedProofValid(j.mode,j.validation,j.source_sha256,digest,j.text_regions,j.text_mask_sha256));
  if (!repaired) return job;
  // Do not change a decision or overwrite a newer processor update.
  const current = await readJob(env,job.id);
  if (!current || current.status!=="review" || current.decision!==job.decision || current.updated_at!==job.updated_at) return current || job;
  await writeJob(env,repaired);
  console.warn("MG4K_REVIEW_RECEIPT_RECONCILED",job.id);
  return repaired;
}

async function hasInFlightProcessorJob(env, instanceNames) {
  const targets = new Set(Array.from(instanceNames || []).map(String));
  if (!targets.size) return null;
  let cursor;
  do {
    const listed = await env.SESSION_STATE_R7.list({ prefix:"job:",limit:1000,...(cursor?{cursor}:{}) });
    for (const key of listed.keys) {
      const raw = await env.SESSION_STATE_R7.get(key.name);
      if (!raw) continue;
      let job = JSON.parse(raw);
      if (!job.container_dispatched && !(job.container_dispatch_attempted_at && !job.review_detached_from_container && ["queued","processing"].includes(job.status))) continue;
      const instanceName = String(job.container_instance_name || "primary");
      if (!targets.has(instanceName)) continue;
      if (!["processing","review","decision_pending"].includes(String(job.status||"")) && !(job.status==="queued"&&job.container_dispatch_attempted_at)) continue;
      // A stale KV receipt cannot hold the processor hostage if the exact
      // review bytes already exist in the authenticated durable archive.
      if(job.status==="review"&&!persistedReviewIsDurable(job)) job=await reconcilePersistedReview(env,job);
      if((!job.container_dispatched && !(job.container_dispatch_attempted_at && !job.review_detached_from_container && ["queued","processing"].includes(job.status))) || persistedReviewIsDurable(job) || persistedDecisionIsDurable(job)) continue;
      if (!["processing","review","decision_pending"].includes(String(job.status||"")) && !(job.status==="queued"&&job.container_dispatch_attempted_at)) continue;
      return {id:job.id,status:job.status,stage:String(job.stage||""),instance_name:instanceName};
    }
    cursor=listed.list_complete===false?listed.cursor:null;
  } while(cursor);
  return null;
}

async function retirePreviousProcessorInstances(env) {
  const remembered = await env.SESSION_STATE_R7.get("processor:active_instance");
  const candidates = new Set([
    ...(remembered ? [remembered] : []),
    ...LEGACY_CONTAINER_INSTANCE_NAMES,
  ]);
  candidates.delete(CONTAINER_INSTANCE_NAME);

  if (!candidates.size) return { retired: [], blocked: false };
  const blocker = await hasInFlightProcessorJob(env, candidates);
  if (blocker) {
    console.log("MG4K_PROCESSOR_RETIRE_BLOCKED_ACTIVE_JOB", { candidates: [...candidates], blocker });
    return { retired: [], blocked: true, blocker };
  }

  const retired = [];
  for (const name of candidates) {
    try {
      const stub = getContainer(env.MG4K_PROCESSOR, name);
      const result = await stub.shutdownContainer(`retired_for_${CONTAINER_BUILD_ID}`);
      retired.push({ name, was_running: Boolean(result?.was_running) });
    } catch (error) {
      console.warn("MG4K_PROCESSOR_RETIRE_WARNING", name, error?.message || String(error));
    }
  }
  return { retired, blocked: false };
}

function json(data, status = 200, headers = {}) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      ...headers,
    },
  });
}

function now() {
  return new Date().toISOString();
}

function cleanName(name = "image") {
  return String(name)
    .replace(/[\\/]+/g, "_")
    .replace(/[^\p{L}\p{N}._ -]+/gu, "_")
    .slice(0, 160) || "image";
}

function escapeHtmlText(value = "") {
  return String(value).replace(/[&<>"']/g, ch => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[ch]));
}

function humanBytesServer(value) {
  const bytes = Math.max(0, Number(value || 0));
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function archiveKindFromKey(key, prefix) {
  const relative = String(key || "").slice(String(prefix || "").length);
  return relative.split("/")[0] || "FILE";
}

function isArchiveImageKey(key) {
  return /\.(?:png|jpe?g|webp|avif|tiff?|heic|heif)$/i.test(String(key || ""));
}

function protectedSourceMode(mode){return mode==="portrait_lock"||mode==="text_lock"||mode==="selective_text_lock";}
function validTextRegions(boxes){return Array.isArray(boxes)&&boxes.length>0&&boxes.length<=48&&boxes.every(b=>Array.isArray(b)&&b.length===4&&b.every(v=>Number.isInteger(v)&&v>=0&&v<=10000)&&b[2]>b[0]&&b[3]>b[1]);}
function selectiveTextProofValid(validation,sourceHash,resultHash,regions,maskHash){const p=validation?.selective_text_lock;return validation?.passed===true&&!validation?.mandatory_failures?.length&&!validation?.failed_checks?.length&&!String(validation?.decision||"").toUpperCase().startsWith("REJECTED")&&p?.version===2&&p.method==="confirmed_glyph_mask_source_composite"&&/^[a-f0-9]{64}$/.test(String(maskHash||""))&&p.mask_sha256===maskHash&&p.human_visual_qa_required===true&&/^[a-f0-9]{64}$/.test(String(sourceHash||""))&&/^[a-f0-9]{64}$/.test(String(resultHash||""))&&p.source_sha256===sourceHash&&p.result_sha256===resultHash&&validTextRegions(regions)&&JSON.stringify(p.regions)===JSON.stringify(regions)&&["lossless_png","source_core_exact","candidate_outside_mask_exact","full_frame_dimensions","source_color_profile_preserved","contour_mask_used"].every(k=>p.checks?.[k]===true); }
function textProofValid(validation,sourceHash,resultHash){
  const p=validation?.text_lock;
  return validation?.passed===true&&validation?.decision==="TEXT_SOURCE_LOCK_PASS"&&p?.version===1&&p.method==="full_frame_source_only_bicubic"&&p.no_crop===true&&p.no_geometry_warp===true&&p.no_generative_pixels===true&&p.no_colorization===true&&p.human_visual_qa_required===true&&/^[a-f0-9]{64}$/.test(String(sourceHash||""))&&/^[a-f0-9]{64}$/.test(String(resultHash||""))&&p.source_sha256===sourceHash&&p.result_sha256===resultHash&&["full_frame_dimensions","aspect_preserved","pixel_mode_preserved","source_color_profile_preserved","lossless_png","source_resample_exact"].every(name=>validation.checks?.[name]===true)&&Object.values(validation.checks||{}).every(x=>x===true);
}
function protectedProofValid(mode,validation,sourceHash,resultHash,regions,maskHash){return mode==="selective_text_lock"?selectiveTextProofValid(validation,sourceHash,resultHash,regions,maskHash):mode==="text_lock"?textProofValid(validation,sourceHash,resultHash):portraitProofValid(validation,sourceHash,resultHash); }
function portraitProofValid(validation,sourceHash,resultHash){
  const p=validation?.portrait_lock;
  return validation?.passed===true&&validation?.decision==="PORTRAIT_SOURCE_LOCK_PASS"&&p?.version===1&&p.no_crop===true&&p.no_geometry_warp===true&&p.no_generative_pixels===true&&p.no_colorization===true&&p.human_visual_qa_required===true&&/^[a-f0-9]{64}$/.test(String(sourceHash||""))&&/^[a-f0-9]{64}$/.test(String(resultHash||""))&&p.source_sha256===sourceHash&&p.result_sha256===resultHash&&["full_frame_dimensions","aspect_preserved","pixel_mode_preserved","source_color_profile_preserved","lossless_png","bounded_detail_delta"].every(name=>validation.checks?.[name]===true)&&Object.values(validation.checks||{}).every(x=>x===true);
}

function sanitizeProviderCostSummary(value) {
  if (!value || typeof value !== "object") return null;
  const requestCount = Math.max(0, Math.min(20, Math.trunc(Number(value.request_count || 0))));
  const reportedCount = Math.max(0, Math.min(requestCount, Math.trunc(Number(value.reported_cost_count || 0))));
  let costUsd = null;
  if (value.cost_usd !== null && value.cost_usd !== undefined && value.cost_usd !== "") {
    const parsed = Number(value.cost_usd);
    if (!Number.isFinite(parsed) || parsed < 0 || parsed > 100) return null;
    costUsd = Math.round(parsed * 100000000) / 100000000;
  }
  return {
    provider: String(value.provider || "openrouter").slice(0, 40),
    currency: String(value.currency || "USD").slice(0, 8),
    request_count: requestCount,
    reported_cost_count: reportedCount,
    cost_usd: costUsd,
    complete: Boolean(value.complete) && ((requestCount > 0 && reportedCount === requestCount && costUsd !== null)||(value.provider==="local"&&requestCount===0&&costUsd===0)),
  };
}

function randomToken() {
  const bytes = new Uint8Array(24);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
}

function randomCode() {
  const alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const bytes = new Uint8Array(8);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, b => alphabet[b % alphabet.length]).join("");
}

async function sha256(value) {
  const data = new TextEncoder().encode(String(value));
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
}

function billingMode(env) {
  const mode = String(env.BILLING_MODE || "off").toLowerCase();
  return ["sandbox", "live"].includes(mode) ? mode : "off";
}

function billingEnabled(env) {
  return billingMode(env) !== "off"
    && Boolean(String(env.BILLING_GATEWAY_URL || "").trim())
    && Boolean(String(env.BILLING_PERMIT_HMAC_SECRET || "").trim())
    && Boolean(String(env.BILLING_WORKER_SHARED_SECRET || "").trim());
}

function base64urlToBytes(value) {
  const normalized = String(value || "").replace(/-/g, "+").replace(/_/g, "/");
  const padded = normalized + "=".repeat((4 - normalized.length % 4) % 4);
  const binary = atob(padded);
  return Uint8Array.from(binary, ch => ch.charCodeAt(0));
}

function bytesToBase64url(bytes) {
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function constantTimeTextEqual(a, b) {
  const left = new TextEncoder().encode(String(a || ""));
  const right = new TextEncoder().encode(String(b || ""));
  let diff = left.length ^ right.length;
  const size = Math.max(left.length, right.length);
  for (let i = 0; i < size; i++) diff |= (left[i % Math.max(1, left.length)] || 0) ^ (right[i % Math.max(1, right.length)] || 0);
  return diff === 0;
}

async function billingHmac(value, secret) {
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(String(secret)),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const signature = new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(String(value))));
  return bytesToBase64url(signature);
}

async function verifyBillingPermit(token, env) {
  const [version, body, signature] = String(token || "").split(".");
  if (version !== "v1" || !body || !signature) throw new Error("billing_permit_invalid");
  const expected = await billingHmac(version + "." + body, String(env.BILLING_PERMIT_HMAC_SECRET || ""));
  if (!constantTimeTextEqual(signature, expected)) throw new Error("billing_permit_signature_invalid");
  let payload;
  try {
    payload = JSON.parse(new TextDecoder().decode(base64urlToBytes(body)));
  } catch {
    throw new Error("billing_permit_payload_invalid");
  }
  if (payload.typ !== "generation_permit" || payload.aud !== "mg4k-worker") throw new Error("billing_permit_type_invalid");
  if (Number(payload.exp || 0) < Math.floor(Date.now() / 1000)) throw new Error("billing_permit_expired");
  if (!payload.sub || !payload.reservation_id || !payload.jti || Number(payload.credits || 0) !== 1) throw new Error("billing_permit_fields_invalid");
  return payload;
}

async function billingGatewayRequest(env, path, payload) {
  const base = String(env.BILLING_GATEWAY_URL || "").replace(/\/$/, "");
  if (!base) throw new Error("billing_gateway_missing");
  const response = await fetch(base + path, {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "x-mg4k-worker-secret": String(env.BILLING_WORKER_SHARED_SECRET || ""),
    },
    body: JSON.stringify(payload),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || ("billing_gateway_http_" + response.status));
  return body;
}

async function settleBilling(env, job, { resultAvailable = false, hardSystemFailure = false } = {}) {
  if (!billingEnabled(env) || !job?.billing_reservation_id) return null;
  try {
    const outcome = await billingGatewayRequest(env, "/api/internal/generation/settle", {
      reservation_id: job.billing_reservation_id,
      job_id: job.id,
      provider: job.provider_cost_provider || "openrouter",
      provider_request_count: Number(job.provider_request_count || 0),
      provider_cost_usd: job.provider_cost_usd ?? null,
      provider_cost_complete: Boolean(job.provider_cost_complete),
      result_available: Boolean(resultAvailable || job.result_key),
      hard_system_failure: Boolean(hardSystemFailure),
    });
    job.billing_settlement = outcome.status || null;
    job.billing_settlement_warning = null;
    job.billing_settled_at = now();
    await writeJob(env, job);
    return outcome;
  } catch (error) {
    job.billing_settlement_warning = error?.message || String(error);
    await writeJob(env, job);
    console.warn("MG4K_BILLING_SETTLEMENT_WARNING", job.id, job.billing_settlement_warning);
    return null;
  }
}

async function readSession(env, id) {
  if (!id) return null;
  const raw = await env.SESSION_STATE_R7.get(`session:${id}`);
  return raw ? JSON.parse(raw) : null;
}

async function writeSession(env, session) {
  session.updated_at = now();
  await env.SESSION_STATE_R7.put(`session:${session.id}`, JSON.stringify(session), { expirationTtl: SESSION_TTL });
}

async function readJob(env, id) {
  const raw = await env.SESSION_STATE_R7.get(`job:${id}`);
  return raw ? JSON.parse(raw) : null;
}

async function writeJob(env, job) {
  job.updated_at = now();
  await env.SESSION_STATE_R7.put(`job:${job.id}`, JSON.stringify(job), { expirationTtl: JOB_TTL });
}

function publicJob(job) {
  if (!job) return null;
  return {
    id: job.id,
    status: job.status,
    created_at: job.created_at,
    updated_at: job.updated_at,
    filename: job.filename,
    content_type: job.content_type,
    bytes: job.bytes,
    locks: job.locks,
    mode: job.mode,
    progress: job.progress || 0,
    stage: job.stage || "queued",
    result_available: Boolean(job.result_key || hasArchivedResult(job)),
    error: job.error || null,
    diagnostic_excerpt: job.diagnostic_excerpt || null,
    result_sync_warning: job.result_sync_warning || null,
    result_sync_attempts: Number(job.result_sync_attempts || 0),
    result_bytes: Number(job.result_bytes || 0),
    result_content_type: job.result_content_type || null,
    result_checksum_sha256: job.result_checksum_sha256 || null,
    result_persist_source: job.result_persist_source || null,
    result_persisted_at: job.result_persisted_at || null,
    container_build_id: job.container_build_id || null,
    container_instance_name: job.container_instance_name || null,
    manual_retry_required: Boolean(job.manual_retry_required),
    can_resume_credit: canResumeCreditJob(job),
    resumed_from_job_id:job.resumed_from_job_id||null,
    validation: job.validation || null,
    decision: job.decision || null,
    approval_mode: job.approval_mode || null,
    review_detached_from_container: Boolean(job.review_detached_from_container),
    provider_cost_usd: job.provider_cost_usd ?? null,
    provider_request_count: Number(job.provider_request_count || 0),
    provider_cost_complete: Boolean(job.provider_cost_complete),
    provider_cost_provider: job.provider_cost_provider || null,
    billing_account_id: job.billing_account_id || null,
    billing_reservation_id: job.billing_reservation_id || null,
    billing_settlement: job.billing_settlement || null,
    billing_settlement_warning: job.billing_settlement_warning || null,
    prompt_override: job.prompt_override || null,
    prompt_sha256: job.prompt_sha256 || null,
    diagnostic_code: job.diagnostic_code || null,
    diagnostic_layer: job.diagnostic_layer || null,
    diagnostic_summary: job.diagnostic_summary || null,
    diagnostic_action: job.diagnostic_action || null,
    diagnostic_retryable: job.diagnostic_retryable ?? null,
    diagnostic_http_status: job.diagnostic_http_status ?? null,
    credit_check_warning:job.credit_check_warning||null,
    credit_check_reason:job.credit_check_reason||null,
    credit_check_endpoint:job.credit_check_endpoint||null,
    diagnostic_provider_model: job.diagnostic_provider_model || null,
    diagnostic_routing_step: job.diagnostic_routing_step || null,
  };
}

function jobToken(request, url) {
  return request.headers.get("x-job-token") || url.searchParams.get("token") || "";
}

function sessionCredentials(request, url, body = null) {
  return {
    id: request.headers.get("x-session-id") || url.searchParams.get("session_id") || body?.session_id || "",
    token: request.headers.get("x-session-token") || url.searchParams.get("session_token") || body?.session_token || "",
  };
}

async function authorizeJob(request, url, job) {
  const token = jobToken(request, url);
  if (!token || !job?.access_hash) return false;
  return (await sha256(token)) === job.access_hash;
}

async function authorizeSession(request, url, env, body = null) {
  const { id, token } = sessionCredentials(request, url, body);
  if (!id || !token) return null;
  const session = await readSession(env, id);
  if (!session?.access_hash) return null;
  if ((await sha256(token)) !== session.access_hash) return null;
  return session;
}

async function authorizeProcessor(request, env) {
  const auth = request.headers.get("authorization") || "";
  const token = auth.toLowerCase().startsWith("bearer ") ? auth.slice(7).trim() : "";
  if (!token) return false;

  const tokenHash = await sha256(token);

  const sharedSecret = String(env.PROCESSOR_SHARED_SECRET || "").trim();
  if (sharedSecret && tokenHash === await sha256(sharedSecret)) {
    return true;
  }

  const expected = await env.SESSION_STATE_R7.get("processor:token_hash");
  if (!expected) return false;
  return tokenHash === expected;
}

async function listAllObjects(env, prefix) {
  const objects = [];
  let cursor;
  do {
    const page = await env.TEMP_BUFFER_R7.list({ prefix, cursor, limit: 1000 });
    objects.push(...page.objects);
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor);
  return objects;
}

async function recoverSessionResultFromR2(env, job) {
  if (!job?.session_id || !job?.id || job.result_key) return job;
  const prefix = `sessions/${job.session_id}/jobs/${job.id}/result/`;
  const objects = await listAllObjects(env, prefix);
  if (!objects.length) return job;

  objects.sort((a, b) => String(b.uploaded || "").localeCompare(String(a.uploaded || "")));
  const candidate = objects[0];
  const head = await env.TEMP_BUFFER_R7.head(candidate.key);
  if (!head) return job;
  if(protectedSourceMode(job.mode)&&!protectedProofValid(job.mode,job.validation,job.source_sha256,head.customMetadata?.sha256,job.text_regions,job.text_mask_sha256))return job;

  job.result_key = candidate.key;
  if(protectedSourceMode(job.mode))job.result_checksum_sha256=head.customMetadata.sha256;
  job.result_bytes = Number(candidate.size || head.size || 0);
  job.result_content_type = head.httpMetadata?.contentType || job.result_content_type || "application/octet-stream";
  job.result_persist_source = "r2_prefix_recovery";
  job.result_recovered_at = now();
  job.result_sync_attempts = 0;
  job.result_sync_warning = null;
  job.manual_retry_required = false;
  if (String(job.stage || "") === "result_sync_failed") {
    job.status = job.container_review_status === "done" ? "done" : "review";
    job.stage = job.status === "done" ? "final" : "awaiting_approval";
    job.progress = job.status === "done" ? 100 : 90;
    job.error = null;
  }
  await writeJob(env, job);
  console.warn("MG4K_RESULT_METADATA_RECOVERED_FROM_R2", job.id, candidate.key);
  return job;
}

async function deletePrefix(env, prefix) {
  const objects = await listAllObjects(env, prefix);
  const keys = objects.map(item => item.key);
  for (let i = 0; i < keys.length; i += 1000) {
    await env.TEMP_BUFFER_R7.delete(keys.slice(i, i + 1000));
  }
  return keys.length;
}

function archiveTimestamp() {
  return new Date().toISOString().replace(/[:.]/g, "-");
}

async function persistArchiveAccessManifest(env, job) {
  if (!job?.id || !job?.access_hash) return;
  const key = `archive/jobs/${job.id}/_access.json`;
  await env.TEMP_BUFFER_R7.put(key, JSON.stringify({
    job_id: job.id,
    session_id: job.session_id || null,
    access_hash: job.access_hash,
    filename: job.filename || null,
    mode:job.mode||null,
    text_regions:job.text_regions||null,
    text_mask_sha256:job.text_mask_sha256||null,
    portrait_validation:protectedSourceMode(job.mode)&&job.validation?.passed===true?job.validation:null,
    portrait_approved:protectedSourceMode(job.mode)&&job.decision==="approve"&&job.status==="done",
    source_sha256:job.source_sha256||null,
    updated_at: now(),
  }), {
    httpMetadata: { contentType: "application/json; charset=utf-8" },
    customMetadata: {
      job_id: job.id,
      session_id: String(job.session_id || ""),
      job_access_hash: String(job.access_hash),
      kind: "access_manifest",
    },
  });
}

async function recoverArchivedJobForAccess(env, jobId, token) {
  if (!jobId || !token) return null;
  const key = `archive/jobs/${jobId}/_access.json`;
  const object = await env.TEMP_BUFFER_R7.get(key);
  if (!object) return null;
  let manifest = {};
  try { manifest = JSON.parse(await object.text()); } catch { return null; }
  const accessHash = String(manifest.access_hash || object.customMetadata?.job_access_hash || "");
  if (!accessHash || await sha256(token) !== accessHash) return null;

  const prefix = `archive/jobs/${jobId}/`;
  const objects = await listAllObjects(env, prefix);
  const imageObjects = objects.filter(item => isArchiveImageKey(item.key));
  imageObjects.sort((a, b) => String(b.uploaded || "").localeCompare(String(a.uploaded || "")));
  const finalKeys = imageObjects.filter(item => archiveKindFromKey(item.key, prefix) === "FINAL").map(item => item.key);
  const donorKeys = imageObjects.filter(item => archiveKindFromKey(item.key, prefix) === "DONOR_RAW").map(item => item.key);
  const resultKeys = imageObjects.filter(item => archiveKindFromKey(item.key, prefix) === "RESULT").map(item => item.key);
  const latest = finalKeys[0] || resultKeys[0] || donorKeys[0] || (protectedSourceMode(manifest.mode)?null:imageObjects[0]?.key) || null;
  if (!latest) return null;
  const head = await env.TEMP_BUFFER_R7.head(latest);
  if(protectedSourceMode(manifest.mode)&&!protectedProofValid(manifest.mode,manifest.portrait_validation,manifest.source_sha256,head?.customMetadata?.sha256,manifest.text_regions,manifest.text_mask_sha256))return null;
  const status = finalKeys.length || (protectedSourceMode(manifest.mode)&&manifest.portrait_approved===true) ? "done" : "review";
  const job = {
    id: jobId,
    session_id: manifest.session_id || null,
    access_hash: accessHash,
    filename: cleanName(manifest.filename || latest.split("/").pop() || "result.png"),
    mode:manifest.mode||"generative",
    text_regions:manifest.text_regions||null,
    text_mask_sha256:manifest.text_mask_sha256||null,
    source_sha256:manifest.source_sha256||null,
    validation:manifest.portrait_validation||null,
    result_checksum_sha256:head?.customMetadata?.sha256||null,
    status,
    stage: status === "done" ? "final" : "awaiting_approval",
    progress: status === "done" ? 100 : 90,
    created_at: manifest.updated_at || now(),
    updated_at: now(),
    result_key: null,
    result_bytes: Number(head?.size || 0),
    result_content_type: head?.httpMetadata?.contentType || "application/octet-stream",
    result_persist_source: "archive_manifest_recovery",
    result_persisted_at: manifest.updated_at || now(),
    archive_final_key: finalKeys[0] || null,
    archive_result_key: resultKeys[0] || null,
    archive_donor_keys: donorKeys,
    review_detached_from_container: true,
    container_dispatched: false,
    manual_retry_required: false,
  };
  await writeJob(env, job);
  console.warn("MG4K_JOB_RECOVERED_FROM_ARCHIVE_MANIFEST", jobId);
  return job;
}

async function archiveBytes(env, {
  job,
  bytes,
  contentType,
  name,
  kind,
  status,
  checksum,
  persistSource,
}) {
  const safeName = cleanName(name || "artifact");
  const stamp = archiveTimestamp();
  const digest = checksum || await sha256(bytes);
  const key = `archive/jobs/${job.id}/${kind}/${stamp}_${digest.slice(0,16)}_${safeName}`;
  await env.TEMP_BUFFER_R7.put(key, bytes, {
    httpMetadata: { contentType: contentType || "application/octet-stream" },
    customMetadata: {
      session_id: job.session_id,
      job_id: job.id,
      kind,
      status: String(status || ""),
      original_name: safeName,
      sha256: digest,
      persist_source: persistSource || "unknown",
      archived_at: new Date().toISOString(),
      job_access_hash: String(job.access_hash || ""),
    },
  });
  const eventKey = `archive/jobs/${job.id}/events/${stamp}_${kind}_${digest.slice(0,16)}.json`;
  await env.TEMP_BUFFER_R7.put(eventKey, JSON.stringify({
    job_id: job.id,
    session_id: job.session_id,
    archived_at: new Date().toISOString(),
    kind,
    status: status || null,
    name: safeName,
    sha256: digest,
    bytes: bytes.byteLength ?? null,
    content_type: contentType || null,
    persist_source: persistSource || null,
    archive_key: key,
    source_filename: job.filename || null,
    mode: job.mode || null,
    locks: job.locks || {},
    prompt_sha256: job.prompt_sha256 || null,
  }, null, 2), {
    httpMetadata: { contentType: "application/json; charset=utf-8" },
    customMetadata: {
      job_id: job.id,
      kind: "archive_event",
      artifact_kind: kind,
      sha256: digest,
    },
  });
  return key;
}

async function endSession(env, session) {
  let deletedObjects = 0;
  try {
    deletedObjects = await deletePrefix(env, `sessions/${session.id}/`);
  } catch (error) {
    console.error("SESSION_R2_DELETE_ERROR", session.id, error);
  }

  for (const jobId of session.jobs || []) {
    try { await env.SESSION_STATE_R7.delete(`job:${jobId}`); } catch {}
  }
  await env.SESSION_STATE_R7.delete(`session:${session.id}`);
  return deletedObjects;
}

async function nextQueuedJob(env) {
  const listed = await env.SESSION_STATE_R7.list({ prefix: "job:", limit: 1000 });
  let candidate = null;
  for (const key of listed.keys) {
    const raw = await env.SESSION_STATE_R7.get(key.name);
    if (!raw) continue;
    const job = JSON.parse(raw);
    if (job.status !== "queued") continue;

    const session = await readSession(env, job.session_id);
    if (!session) {
      await env.SESSION_STATE_R7.delete(key.name);
      continue;
    }

    if (!candidate || String(job.created_at).localeCompare(String(candidate.created_at)) < 0) {
      candidate = job;
    }
  }
  return candidate;
}

async function cleanupOrphanedR2(env) {
  const objects = await listAllObjects(env, "sessions/");
  const sessionIds = new Set();
  for (const object of objects) {
    const parts = object.key.split("/");
    if (parts.length >= 2 && parts[0] === "sessions") sessionIds.add(parts[1]);
  }

  let sessionsCleaned = 0;
  let objectsDeleted = 0;
  for (const sessionId of sessionIds) {
    const active = await readSession(env, sessionId);
    if (active) continue;
    objectsDeleted += await deletePrefix(env, `sessions/${sessionId}/`);
    sessionsCleaned++;
  }
  console.log("MG4K_CLEANUP", { sessionsCleaned, objectsDeleted });
}

async function ensureCloudProcessor(env, origin, requirePortrait=false,requireText=false,requireSelective=false,requireOCR=false) {
  const processorToken = String(env.PROCESSOR_SHARED_SECRET || "").trim();
  const openRouterKey = String(env.OPENROUTER_API_KEY || "").trim();

  if (!processorToken) {
    throw new Error("PROCESSOR_SHARED_SECRET is not configured.");
  }
  if (!openRouterKey && !requirePortrait) {
    throw new Error("OPENROUTER_API_KEY is not configured.");
  }

  const retirement = await retirePreviousProcessorInstances(env);
  if (retirement.blocked) {
    const b = retirement.blocker;
    throw new Error(`processor_rollout_waiting_for_inflight_job:${b?.id||"unknown"}:${b?.instance_name||"unknown"}:${b?.status||"unknown"}`);
  }

  const container = processorContainer(env);
  const startConfig = {
    ports: [8080],
    startOptions: {
      envVars: {
        MG4K_CLOUD_URL: "http://mg4k.worker",
        MG4K_PUBLIC_ORIGIN: origin,
        MG4K_PROCESSOR_TOKEN: processorToken,
        OPENROUTER_API_KEY: openRouterKey,
        MG4K_MIN_PROVIDER_CREDITS_USD: String(env.MG4K_MIN_PROVIDER_CREDITS_USD||"0.50"),
        MG4K_SINGLE_PAID_ATTEMPT: "1",
        MG4K_HEADLESS: "1",
        MG4K_RUNTIME_DIR: "/runtime/bridge",
        MG4K_JOBS_ROOT: "/tmp/mg4k-jobs",
        MG4K_HEALTH_PORT: "8080",
        MG4K_EXIT_WHEN_IDLE_SECONDS: "45",
        MG4K_PAID_START_STABILIZATION_SECONDS: "90",
        MG4K_CONTAINER_BUILD_ID: CONTAINER_BUILD_ID,
      },
      enableInternet: true,
    },
    cancellationOptions: {
      portReadyTimeoutMS: 60_000,
    },
  };

  const assertSafeToRecycleCurrentInstance = async (reason) => {
    const blocker = await hasInFlightProcessorJob(env, new Set([CONTAINER_INSTANCE_NAME]));
    if (blocker) {
      throw new Error(
        `processor_recycle_waiting_for_inflight_job:${blocker.id}:${blocker.instance_name}:${blocker.status}:${reason}`
      );
    }
  };

  const recycleCurrentInstance = async (reason) => {
    await assertSafeToRecycleCurrentInstance(reason);
    const result = await container.shutdownContainer(reason);
    console.log("MG4K_PROCESSOR_PRESTART_RECYCLE", {
      instance: CONTAINER_INSTANCE_NAME,
      reason,
      was_running: Boolean(result?.was_running),
    });
    return result;
  };

  const startWithCapacityRecovery = async () => {
    let lastError = null;
    for (let attempt = 1; attempt <= 3; attempt++) {
      try {
        await container.startAndWaitForPorts(startConfig);
        return;
      } catch (error) {
        lastError = error;
        const message = String(error?.message || error || "");
        const capacityError = message.includes("Maximum number of running container instances exceeded");
        if (!capacityError || attempt >= 3) throw error;

        await recycleCurrentInstance(`capacity_recovery_${CONTAINER_BUILD_ID}_attempt_${attempt}`);
        await new Promise(resolve => setTimeout(resolve, 750 * attempt));
      }
    }
    throw lastError || new Error("processor_start_failed");
  };

  // IMPORTANT: do not call startAndWaitForPorts before stale-slot recovery.
  // Cloudflare enforces max_instances before health can be inspected, so an
  // old Container can otherwise block the very code that would replace it.
  const rememberedBuild = String(
    await env.SESSION_STATE_R7.get("processor:active_build_id") || ""
  );
  if (rememberedBuild !== CONTAINER_BUILD_ID) {
    await recycleCurrentInstance(`prestart_upgrade_to_${CONTAINER_BUILD_ID}`);
  }

  const readHealth = async () => {
    const response = await container.fetch(new Request("http://container/healthz"));
    const health = await response.json().catch(() => ({}));
    return { response, health };
  };

  await startWithCapacityRecovery();
  let { response: healthResponse, health } = await readHealth();

  if (!healthResponse.ok || String(health.build_id || "") !== CONTAINER_BUILD_ID || health.dispatch_admission_version!==1 || (requirePortrait && health.portrait_lock_version!==1) || (requireText && health.text_lock_version!==1) || (requireSelective && (health.selective_text_lock_version!==2||health.text_mask_transport!=="source-prefix-v1")) || (requireOCR && health.text_vision_version!==1)) {
    await recycleCurrentInstance(`health_mismatch_upgrade_to_${CONTAINER_BUILD_ID}`);
    await startWithCapacityRecovery();
    ({ response: healthResponse, health } = await readHealth());
  }

  if (!healthResponse.ok || String(health.build_id || "") !== CONTAINER_BUILD_ID || health.dispatch_admission_version!==1 || (requirePortrait && health.portrait_lock_version!==1) || (requireText && health.text_lock_version!==1) || (requireSelective && (health.selective_text_lock_version!==2||health.text_mask_transport!=="source-prefix-v1")) || (requireOCR && health.text_vision_version!==1)) {
    throw new Error(
      `container_build_mismatch:expected=${CONTAINER_BUILD_ID}:actual=${String(health.build_id || "unknown")}`
    );
  }

  await env.SESSION_STATE_R7.put("processor:active_instance", CONTAINER_INSTANCE_NAME);
  await env.SESSION_STATE_R7.put("processor:active_build_id", CONTAINER_BUILD_ID);
  return container;
}

function applyContainerState(job, state) {
  if (!state) return job;
  if (state.status) job.status = String(state.status);
  if (state.stage) job.stage = String(state.stage);
  if (state.progress !== undefined) job.progress = Math.max(0, Math.min(100, Number(state.progress || 0)));
  if (state.error !== undefined) job.error = state.error || null;
  if (state.diagnostic_excerpt !== undefined) job.diagnostic_excerpt = state.diagnostic_excerpt || null;
  if (state.validation !== undefined) job.validation = state.validation || null;
  if (state.decision !== undefined) job.decision = state.decision || null;
  if (state.provider_cost_usd !== undefined) job.provider_cost_usd = state.provider_cost_usd === null ? null : Number(state.provider_cost_usd);
  if (state.provider_request_count !== undefined) job.provider_request_count = Math.max(0, Number(state.provider_request_count || 0));
  if (state.provider_cost_complete !== undefined) job.provider_cost_complete = Boolean(state.provider_cost_complete);
  if (state.provider_cost_provider !== undefined) job.provider_cost_provider = state.provider_cost_provider || null;
  if (state.diagnostic_code !== undefined) job.diagnostic_code = state.diagnostic_code || null;
  if (state.diagnostic_layer !== undefined) job.diagnostic_layer = state.diagnostic_layer || null;
  if (state.diagnostic_summary !== undefined) job.diagnostic_summary = state.diagnostic_summary || null;
  if (state.diagnostic_action !== undefined) job.diagnostic_action = state.diagnostic_action || null;
  if (state.diagnostic_retryable !== undefined) job.diagnostic_retryable = state.diagnostic_retryable;
  if (state.diagnostic_http_status !== undefined) job.diagnostic_http_status = state.diagnostic_http_status ?? null;
  if (state.diagnostic_provider_model !== undefined) job.diagnostic_provider_model = state.diagnostic_provider_model || null;
  if (state.diagnostic_routing_step !== undefined) job.diagnostic_routing_step = state.diagnostic_routing_step || null;
  job.container_result_available = Boolean(state.result_available);
  if (state.build_id) job.container_build_id = String(state.build_id);
  job.container_synced_at = now();
  return job;
}

async function storeContainerResult(env, container, job) {
  if(protectedSourceMode(job.mode))throw new Error("portrait_result_requires_verified_push");
  const response = await container.fetch(new Request(`http://container/jobs/${job.id}/result`));
  if (!response.ok) {
    let detail = "";
    try { detail = (await response.text()).slice(0, 500); } catch {}
    throw new Error(`container_result_http_${response.status}${detail ? ":" + detail : ""}`);
  }

  const resultName = cleanName(response.headers.get("x-mg4k-filename") || `4K_${job.filename}`);
  const contentType = response.headers.get("content-type") || "image/jpeg";
  const declaredBytes = Number(response.headers.get("content-length") || 0);

  // Buffer the Container response before R2. This avoids keeping a cross-runtime
  // response stream open while R2 consumes it and gives us deterministic size
  // validation and diagnostics.
  const bytes = await response.arrayBuffer();
  const actualBytes = bytes.byteLength;
  if (!actualBytes) {
    throw new Error("container_result_empty");
  }
  if (declaredBytes > 0 && declaredBytes !== actualBytes) {
    throw new Error(`container_result_size_mismatch:declared=${declaredBytes}:actual=${actualBytes}`);
  }
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  const checksum = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");

  const resultKey = `sessions/${job.session_id}/jobs/${job.id}/result/${resultName}`;
  if (job.result_key && job.result_key !== resultKey) {
    try { await env.TEMP_BUFFER_R7.delete(job.result_key); } catch {}
  }

  await env.TEMP_BUFFER_R7.put(resultKey, bytes, {
    httpMetadata: { contentType },
    customMetadata: {
      session_id: job.session_id,
      job_id: job.id,
      kind: "result",
      original_name: resultName,
      bytes: String(actualBytes),
      sha256: checksum,
      persist_source: "container_pull",
    },
  });
  job.archive_result_key = await archiveBytes(env, {
    job,
    bytes,
    contentType,
    name: resultName,
    kind: "RESULT",
    status: job.status || "processing",
    checksum,
    persistSource: "container_pull",
  });

  job.result_key = resultKey;
  job.result_bytes = actualBytes;
  job.result_content_type = contentType;
  job.result_checksum_sha256 = checksum;
  job.result_persist_source = "container_pull";
  job.result_persisted_at = now();
  job.result_sync_attempts = 0;
  job.result_sync_warning = null;
  return job;
}

async function dispatchJobToContainer(env, job, origin) {
  let identity, claimed=false;
  try {
    identity=dispatchIdentity(job,CONTAINER_INSTANCE_NAME);
  } catch {
    return {job:{...job,stage:"container_dispatch_claim_hold",diagnostic_code:"PROCESSOR_SOURCE_UNAVAILABLE",
      diagnostic_summary:"Исходник не имеет подтверждённого SHA-256 и размера. Запуск заблокирован.",diagnostic_retryable:false},container:null};
  }
  try {
    claimed=await acquireDispatchClaim(env.TEMP_BUFFER_R7,identity,now());
  } catch(error) {
    // A timed-out conditional R2 write may still have committed. Without a
    // confirmed claim, no processor POST or billing settlement is allowed.
    console.warn("MG4K_DISPATCH_CLAIM_UNCONFIRMED",job.id);
    return {job:{...job,stage:"container_dispatch_claim_hold",diagnostic_code:"DISPATCH_CLAIM_UNCONFIRMED",
      diagnostic_summary:"Не подтверждена безопасная блокировка запуска.",diagnostic_retryable:false},container:null};
  }
  if(!claimed){
    // Concurrent/stale KV reader: only the claim owner may change preflight
    // state, settle billing, or POST. Recover a lost KV attempt from R2.
    const latest=await readJob(env,job.id)||job;
    if(latest.container_dispatch_attempted_at||!["queued","processing"].includes(latest.status))return {job:latest,container:null};
    const claim=await readDispatchClaim(env.TEMP_BUFFER_R7,identity);
    const intent=await readDispatchIntent(env.TEMP_BUFFER_R7,identity);
    if(intent&&!withinDispatchGrace(intent.at)){
      return {job:await syncJobFromContainer(env,{...latest,status:"processing",stage:"container_dispatch_confirmation",
        container_dispatch_attempted_at:intent.at,container_instance_name:intent.instanceName},origin),container:null};
    }
    return {job:{...latest,stage:intent?"container_dispatch_confirmation":"container_dispatch_claim_hold",
      diagnostic_code:intent?"CONTAINER_DISPATCH_UNCERTAIN":"DISPATCH_CLAIM_HELD",
      diagnostic_summary:"Запуск уже зарезервирован. Повторный платный запрос заблокирован.",
      diagnostic_action:!intent&&!withinDispatchGrace(claim.at)?"Подготовка не подтверждена; требуется сверка журнала R2 и статуса процессора.":"Ожидайте подтверждения процессора.",
      diagnostic_retryable:false},container:null};
  }
  // From here only the durable claim owner can dispatch or settle preflight.
  try {return await dispatchClaimedJobToContainer(env,job,origin,identity);}
  catch(error){
    const current=await readJob(env,job.id)||job;
    if(!["queued","processing"].includes(current.status))return {job:current,container:null};
    const attempted=Boolean(current.container_dispatch_attempted_at||job.container_dispatch_attempted_at);
    const diagnostic=dispatchFailureDiagnostic(error?.message||String(error),attempted);
    Object.assign(current,{status:attempted?"processing":"failed",stage:attempted?"container_dispatch_confirmation":"container_dispatch_failed",
      error:diagnostic.summary,diagnostic_code:diagnostic.code,diagnostic_layer:"processor_dispatch",
      diagnostic_summary:diagnostic.summary,diagnostic_action:diagnostic.action,
      diagnostic_retryable:diagnostic.retryable,diagnostic_routing_step:diagnostic.route,
      diagnostic_excerpt:diagnostic.evidence,diagnostic_http_status:diagnostic.httpStatus});
    if(attempted){
      current.container_dispatch_attempted_at=current.container_dispatch_attempted_at||job.container_dispatch_attempted_at;
      current.container_instance_name=CONTAINER_INSTANCE_NAME;
      current.manual_retry_required=true;
    }
    await writeJob(env,current);
    if(!attempted)await settleBilling(env,current,{resultAvailable:false,hardSystemFailure:true});
    return {job:current,container:null};
  }
}

async function dispatchClaimedJobToContainer(env, job, origin, identity) {
  const portrait=job.mode==="portrait_lock"||job.mode==="text_lock";
  const credit=portrait?{ok:true}:await providerCreditPreflight(env);
  if(!creditAllowsGeneration(credit)){
    job.status="failed";job.stage="provider_credit_hold";job.progress=0;
    job.error=credit.summary;job.diagnostic_code=credit.code;
    job.diagnostic_summary=credit.summary;job.diagnostic_layer="provider_billing";
    job.diagnostic_http_status=credit.http_status??null;
    job.credit_check_reason=credit.reason||null;job.credit_check_endpoint=credit.endpoint||null;
    job.diagnostic_action=credit.endpoint==="credits"&&[401,403].includes(credit.http_status)?"Проверьте Management Key уровня аккаунта/организации.":"Обновите статус для повторной бесплатной проверки.";
    job.diagnostic_retryable=false;job.provider_request_count=0;job.provider_cost_usd=0;
    job.provider_cost_complete=true;job.container_dispatched=false;
    await writeJob(env,job);
    await settleBilling(env,job,{resultAvailable:false,hardSystemFailure:true});
    return {job,container:null};
  }
  job.credit_check_warning=credit.ok?null:credit.summary;
  job.credit_check_reason=credit.reason||null;
  job.credit_check_endpoint=credit.endpoint||null;
  const source = await env.TEMP_BUFFER_R7.get(job.source_key);
  if (!source) {
    throw new Error("source_missing_before_container_dispatch");
  }
  const bytes = await source.arrayBuffer();
  const sourceHash=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),b=>b.toString(16).padStart(2,"0")).join("");
  if(bytes.byteLength!==identity.sourceBytes||sourceHash!==identity.sourceSha)throw Error("source_integrity_mismatch");
  const headers = new Headers({
    "content-type": job.content_type || "application/octet-stream",
    "x-mg4k-filename": encodeURIComponent(job.filename),
    "x-mg4k-locks": JSON.stringify(job.locks || {}),
    "x-mg4k-mode": job.mode || "generative",
    "x-mg4k-text-regions":JSON.stringify(job.text_regions||[]),
    "x-mg4k-source-size": String(bytes.byteLength),
    "x-mg4k-source-sha256": sourceHash,
    "x-mg4k-prompt-b64": job.prompt_override ? bytesToBase64url(new TextEncoder().encode(job.prompt_override)) : "",
  });
  let dispatchBody=bytes;
  if(job.mode==="selective_text_lock"){
    const artifact=job.text_mask_key?await env.TEMP_BUFFER_R7.get(job.text_mask_key):null;
    const mask=artifact?await artifact.text():job.text_mask;
    if(!validMaskEncoding(mask)||sourceHash!==job.source_sha256||await sha256(mask)!==job.text_mask_sha256||
      (job.text_mask_key&&(!artifact||artifact.customMetadata?.source_sha256!==sourceHash||artifact.customMetadata?.sha256!==job.text_mask_sha256)))throw Error("text_mask_artifact_lineage_failed");
    const framed=frameTextMask(bytes,mask,sourceHash,job.text_mask_sha256);
    for(const [k,v] of Object.entries(framed.headers))headers.set(k,v);
    dispatchBody=framed.body;
  }
  const container = portrait?await ensureCloudProcessor(env,origin,true,job.mode==="text_lock"):await ensureCloudProcessor(env, origin,false,false,job.mode==="selective_text_lock");
  // Set in memory before writing intent: an ambiguous R2 response fails closed.
  job.container_dispatch_attempted_at=now();
  job.container_instance_name=CONTAINER_INSTANCE_NAME;
  await recordDispatchIntent(env.TEMP_BUFFER_R7,identity,job.container_dispatch_attempted_at);
  await writeJob(env,job);
  const response = await container.fetch(new Request(
    `http://container/jobs/${job.id}/start`,
    { method: "POST", headers, body: dispatchBody },
  ));
  const state = await response.json().catch(() => ({}));
  if (!response.ok || !validDispatchState(state,job.id,CONTAINER_BUILD_ID)) {
    throw new Error(`container_dispatch_confirmation_http_${response.status}`);
  }
  job.container_dispatched = true;
  job.container_dispatched_at = now();
  job.container_instance_name = CONTAINER_INSTANCE_NAME;
  applyContainerState(job, state);
  await writeJob(env, job);
  return { job, container };
}

async function syncJobFromContainer(env, job, origin) {
  const owner = processorContainerForJob(env, job);
  let container = owner.container;

  const preDispatchStages = new Set([
    "uploaded",
    "processor_starting",
    "processor_ready_waiting_claim",
    "container_dispatch_pending",
  ]);
  const needsDispatch = job.status === "queued"
    && preDispatchStages.has(String(job.stage || ""))
    && !job.container_dispatch_attempted_at
    && !job.result_key;

  if (needsDispatch) {
    return (await dispatchJobToContainer(env, job, origin)).job;
  }

  if (!job.container_dispatched && !needsDispatch && !job.container_dispatch_attempted_at) {
    job.status = "failed";
    job.stage = "manual_retry_required";
    job.error = "Container state is unavailable. Automatic redispatch is blocked to prevent an unintended paid regeneration.";
    job.manual_retry_required = true;
    await writeJob(env, job);
    return job;
  }

  let response;
  try {
    response = await container.fetch(new Request(`http://container/jobs/${job.id}/status`));
  } catch (error) {
    if (!job.container_dispatched && job.container_dispatch_attempted_at) {
      // Read-only reconciliation. Do not start/recycle an instance whose
      // previous start may still be in flight.
      return {...job,status:"processing",stage:"container_dispatch_confirmation",manual_retry_required:false,
        diagnostic_summary:"Статус передачи недоступен. Повтор и перезапуск процессора заблокированы.",
        diagnostic_retryable:false};
    }
    if (owner.instanceName !== CONTAINER_INSTANCE_NAME) {
      throw new Error(`container_owner_unavailable:${owner.instanceName}:${error?.message || String(error)}`);
    }
    container = await ensureCloudProcessor(env, origin);
    response = await container.fetch(new Request(`http://container/jobs/${job.id}/status`));
  }

  if (response.status === 404) {
    // The start upload may still be in flight. A 404 is not proof of failure.
    if(!job.container_dispatched && job.container_dispatch_attempted_at){
      return {...job,status:"processing",stage:"container_dispatch_confirmation",manual_retry_required:false,
        diagnostic_code:"CONTAINER_DISPATCH_UNCERTAIN",
        diagnostic_summary:"Процессор ещё не подтвердил задание; 404 не доказывает отсутствие платного вызова.",
        diagnostic_action:"Сверьте журнал запуска и расходы провайдера перед любым новым запуском.",diagnostic_retryable:false};
    }
    job.container_dispatched = false;
    const safeToRedispatch = job.status === "queued"
      && preDispatchStages.has(String(job.stage || ""))
      && !job.container_dispatch_attempted_at
      && !job.result_key;

    if (safeToRedispatch) {
      job.stage = "container_dispatch_pending";
      job.progress = Math.max(Number(job.progress || 0), 8);
      await writeJob(env, job);
      return (await dispatchJobToContainer(env, job, origin)).job;
    }

    const hadReachedReview = job.status === "review"
      || job.container_review_status === "review"
      || Number(job.progress || 0) >= 90;
    job.status = "failed";
    job.stage = hadReachedReview ? "result_lost_after_container_restart" : "manual_retry_required";
    job.error = hadReachedReview
      ? "The generated RESULT is no longer available after the temporary Container restarted. Automatic regeneration was blocked to prevent a duplicate paid API call."
      : "Container state was lost during processing. Automatic redispatch was blocked to prevent an unintended paid API call.";
    job.manual_retry_required = true;
    job.result_key = null;
    await writeJob(env, job);
    return job;
  }

  const state = await response.json().catch(() => ({}));
  if (!response.ok || !state.build_id || !validDispatchState(state,job.id,state.build_id)) {
    throw new Error(`container_status_http_${response.status}`);
  }

  const latest=await readJob(env,job.id);
  if(latest&&persistedReviewIsDurable(latest))return latest;
  if(job.container_dispatch_attempted_at){job.container_dispatched=true;job.manual_retry_required=false;}
  const hadResult = Boolean(job.result_key);
  const previousStatus = job.status;
  applyContainerState(job, state);

  // Persist authoritative Container state before resolving RESULT persistence.
  await writeJob(env, job);

  // The Container pushes RESULT to Worker/R2 before review. If an older pull-sync
  // raced with that push and overwrote result_key, recover metadata from the
  // deterministic job-specific R2 prefix without regenerating anything.
  if (!job.result_key) {
    job = await recoverSessionResultFromR2(env, job);
  }

  if (state.result_available && !job.result_key && (!hadResult || (state.status === "done" && previousStatus !== "done"))) {
    const pushAwareContainer = String(state.build_id || job.container_build_id || "") === CONTAINER_BUILD_ID;
    if (pushAwareContainer) {
      // Current Containers persist RESULT by POSTing it to Worker/R2 themselves.
      // Never start a competing large-file pull: it can disconnect the Container
      // and, worse, let stale job metadata overwrite the successful push.
      job.container_review_status = String(state.status || job.status || "");
      job.status = "processing";
      job.stage = state.result_persisted ? "result_push_commit_wait" : "result_push_pending";
      job.progress = Math.min(89, Math.max(1, Number(state.progress || job.progress || 0)));
      job.result_sync_warning = state.result_persisted
        ? "Container reports RESULT persisted; waiting for Worker metadata visibility."
        : "RESULT generated; waiting for canonical Container push to R2.";
      job.error = null;
      await writeJob(env, job);
    } else {
      // Legacy Container compatibility only.
      try {
        await storeContainerResult(env, container, job);
        job.result_sync_warning = null;
        job.error = state.error || null;
        await writeJob(env, job);
      } catch (error) {
        job.container_review_status = String(state.status || job.status || "");
        job.result_sync_attempts = Number(job.result_sync_attempts || 0) + 1;
        job.result_sync_warning = error?.message || String(error);
        job.error = null;

        if (job.result_sync_attempts >= 5) {
          job.status = "failed";
          job.stage = "result_sync_failed";
          job.manual_retry_required = true;
          job.progress = Math.min(89, Math.max(1, Number(state.progress || job.progress || 0)));
          job.error = "RESULT was generated but could not be copied to R2 after 5 attempts. Paid regeneration was not started.";
        } else {
          job.status = "processing";
          job.stage = "result_sync_retry";
          job.progress = Math.min(89, Math.max(1, Number(state.progress || job.progress || 0)));
        }
        await writeJob(env, job);
      }
    }
  }

  if (job.billing_reservation_id && ["review", "done", "failed", "skipped"].includes(String(job.status || ""))) {
    await settleBilling(env, job, {
      resultAvailable: Boolean(job.result_key || state.result_available),
      hardSystemFailure: String(job.status || "") === "failed",
    });
  }

  return job;
}

async function sendContainerDecision(env, job, action) {
  const { container, instanceName } = processorContainerForJob(env, job);
  const response = await container.fetch(new Request(
    `http://container/jobs/${job.id}/decision`,
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ action }),
    },
  ));
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.error || `container_decision_http_${response.status}:${instanceName}`);
  }
  return payload;
}

MG4KProcessor.outboundByHost = {
  "mg4k.worker": async (request, env) => {
    const url = new URL(request.url);
    if (!url.pathname.startsWith("/api/processor/")) {
      return json({ error: "container_internal_route_forbidden" }, 403);
    }
    return handleApi(request, env, null, url);
  },
};

async function handleApi(request, env, ctx, url) {
  const path = url.pathname;
  const method = request.method.toUpperCase();
  if (path.startsWith("/api/editorial/")) return editorialApi(request, env, url, authorizeSession);

  if (path === "/api/health" && method === "GET") {
    return json({
      status: "ok",
      service: "MG 4K Cloud Intake",
      version: "cloud-r2-ephemeral",
      worker: "4k-upscaler",
      worker_build_id: WORKER_BUILD_ID,
      processor_build_expected: CONTAINER_BUILD_ID,
      processor_dispatch_admission_expected: 1,
      processor_instance_expected: CONTAINER_INSTANCE_NAME,
      processor_lifecycle: "tini-pid1-group-forwarding",
      review_recovery_policy:"ARCHIVE_RECEIPT_RECONCILIATION_V1",
      session_ttl_seconds: SESSION_TTL,
      job_ttl_seconds: JOB_TTL,
      persistence: "short-ui-session + durable-job/archive-access",
      persistent_user_database: false,
      session_store: "Cloudflare KV with sliding TTL",
      image_buffer: "private Cloudflare R2, session-scoped",
      billing_mode: billingMode(env),
      billing_enabled: billingEnabled(env),
      scene_analysis_enabled: sceneAnalysisEnabled(env),
      scene_analysis_model: sceneAnalysisEnabled(env) ? sceneAnalysisModel(env) : null,
      prompt_assistant_enabled: promptAssistantEnabled(env),
      prompt_assistant_model: promptAssistantEnabled(env) ? promptAssistantModel(env) : null,
      prompt_assistant_enabled: promptAssistantEnabled(env),
      prompt_assistant_model: promptAssistantEnabled(env) ? promptAssistantModel(env) : null,
    });
  }

  // OCR does not depend on OpenRouter for localization. The existing session
  // and rate budget still apply, and a missing container capability fails closed.
  if (path === "/api/text-vision" && method === "POST") {
    const session = await authorizeSession(request, url, env);
    if (!session) return json({error:"session_required"},403);
    const budget = await consumeTextVisionBudget(env, session.id);
    if (!budget.ok) return json({error:budget.error},429);
    let form;try {form=await request.formData();}catch{return json({error:"invalid_form_data"},400);}
    const file=form.get("file");
    if(!file||typeof file.arrayBuffer!=="function"||!["image/png","image/jpeg","image/webp"].includes(file.type))return json({error:"ocr_raster_required"},400);
    if(!file.size||file.size>8*1024*1024)return json({error:"ocr_invalid_bytes"},413);
    try {
      const container=await ensureCloudProcessor(env,url.origin,false,false,false,true);
      const bytes=await file.arrayBuffer();
      const response=await container.fetch(new Request("http://container/text-vision/detect",{method:"POST",headers:{"content-type":file.type,"x-mg4k-source-size":String(bytes.byteLength)},body:bytes}));
      const output=await response.json().catch(()=>({error:"ocr_invalid_response"}));
      if(!response.ok)return json({error:String(output.error||"ocr_inference_failed").slice(0,120),retryable:response.status===409||response.status>=500},response.status);
      if(output.text_vision_version!==1||output.coordinate_space!=="current_raster_xy_pixels"||!Array.isArray(output.regions))return json({error:"ocr_invalid_response"},502);
      return json(output);
    } catch(error) {
      console.warn("MARINS_TEXT_VISION_ROUTE_ERROR",String(error?.message||"ocr_unavailable").slice(0,200));
      return json({error:"ocr_processor_unavailable",retryable:true},503);
    }
  }

  if (path === "/api/scene-analysis" && method === "POST") {
    if (!sceneAnalysisEnabled(env)) return json({ error:"scene_analysis_disabled" }, 503);
    const session = await authorizeSession(request, url, env);
    if (!session) return json({ error:"session_required" }, 403);

    let form;
    try { form = await request.formData(); } catch { return json({ error:"invalid_form_data" }, 400); }
    const file = form.get("file");
    if (!file || typeof file !== "object" || typeof file.arrayBuffer !== "function") {
      return json({ error:"image_file_required" }, 400);
    }
    if (Number(file.size || 0) > 8 * 1024 * 1024) {
      return json({ error:"scene_analysis_file_too_large", max_bytes:8*1024*1024 }, 413);
    }
    const type = String(file.type || "");
    if (!type.startsWith("image/")) return json({ error:"unsupported_scene_analysis_type" }, 415);

    const purpose=form.get("purpose");
    const budget = await consumeSceneAnalysisBudget(env, session.id, purpose==="text_coverage_review"||purpose==="text_mask_review");
    if (!budget.ok) return json({ error:budget.error }, 429);
    try {
      const analysis = purpose==="text_coverage_review"?await reviewTextMasksWithOpenRouter(env,file,1,true):form.get("purpose")==="text_mask_review"?await reviewTextMasksWithOpenRouter(env,file,Number(form.get("count"))):await analyzeSceneWithOpenRouter(env, file, form.get("purpose")==="text_localization");
      return json({
        ok:true,
        ...analysis,
        catalog_version:"scene-locks-v1",
        analyzed_at:now(),
      });
    } catch (error) {
      console.warn("MG4K_SCENE_ANALYSIS_ERROR", error?.message || String(error));
      return json({ error:String(error?.message || "scene_analysis_failed").slice(0,400) }, 502);
    }
  }

  if (path === "/api/prompt-assistant" && method === "POST") {
    if (!promptAssistantEnabled(env)) return json({ error:"prompt_assistant_disabled" }, 503);
    const session = await authorizeSession(request, url, env);
    if (!session) return json({ error:"session_required" }, 403);
    const budget = await consumePromptAssistantBudget(env, session.id);
    if (!budget.ok) return json({ error:budget.error }, 429);
    let body = {};
    try { body = await request.json(); } catch { return json({ error:"invalid_json" }, 400); }
    const context = sanitizeAssistantContext(body);
    if (!context.request) return json({ error:"prompt_assistant_request_required" }, 400);
    try {
      return json({ ok:true, ...(await runPromptAssistant(env, context)), generated_at:now() });
    } catch (error) {
      console.warn("MG4K_PROMPT_ASSISTANT_ERROR", error?.message || String(error));
      return json({ error:String(error?.message || "prompt_assistant_failed").slice(0,400) }, 502);
    }
  }

  if (path === "/api/billing/config" && method === "GET") {
    const enabled = billingEnabled(env);
    return json({
      enabled,
      mode: billingMode(env),
      gateway_url: enabled ? String(env.BILLING_GATEWAY_URL || "").replace(/\/$/, "") : null,
      credits_per_generation: 1,
      trial_credits: 2,
    });
  }

  if (path === "/api/session/start" && method === "POST") {
    const id = crypto.randomUUID();
    const token = randomToken();
    const session = {
      id,
      access_hash: await sha256(token),
      created_at: now(),
      updated_at: now(),
      jobs: [],
    };
    await writeSession(env, session);
    return json({ id, token, ttl_seconds: SESSION_TTL }, 201);
  }

  if (path === "/api/session/heartbeat" && method === "POST") {
    let body = {};
    try { body = await request.json(); } catch {}
    const session = await authorizeSession(request, url, env, body);
    if (!session) return json({ error: "session_unauthorized" }, 403);
    await writeSession(env, session);

    for (const jobId of session.jobs || []) {
      const job = await readJob(env, jobId);
      if (job) await writeJob(env, job);
    }

    return json({ ok: true, ttl_seconds: SESSION_TTL });
  }

  if (path === "/api/session/end" && method === "POST") {
    let body = {};
    try { body = await request.json(); } catch {}
    const session = await authorizeSession(request, url, env, body);
    if (!session) return json({ ok: true });
    const deleted = await endSession(env, session);
    return json({ ok: true, deleted_objects: deleted });
  }

  if (path === "/api/jobs" && method === "POST") {
    const session = await authorizeSession(request, url, env);
    if (!session) return json({ error: "session_required" }, 403);

    const requestIdRaw = String(request.headers.get("x-mg4k-request-id") || "").trim();
    const requestId = /^[A-Za-z0-9._:-]{8,128}$/.test(requestIdRaw) ? requestIdRaw : "";
    const requestHash = requestId ? await sha256(`job:${session.id}:${requestId}`) : "";
    const id = requestId
      ? `${requestHash.slice(0,8)}-${requestHash.slice(8,12)}-${requestHash.slice(12,16)}-${requestHash.slice(16,20)}-${requestHash.slice(20,32)}`
      : crypto.randomUUID();
    const sessionToken = String(request.headers.get("x-session-token") || "");
    const accessToken = requestId
      ? (await sha256(`job-access:${session.id}:${requestId}:${sessionToken}`)).slice(0,48)
      : randomToken();

    if (requestId) {
      const existing = await readJob(env, id);
      if (existing) {
        return json({
          id,
          token: accessToken,
          status: existing.status,
          stage: existing.stage,
          progress: existing.progress,
          idempotent: true,
        }, 200);
      }
    }

    const commercial = billingEnabled(env);
    let billingPermitToken = "";
    let billingPermit = null;
    if (commercial) {
      billingPermitToken = request.headers.get("x-mg4k-entitlement") || "";
      try {
        billingPermit = await verifyBillingPermit(billingPermitToken, env);
      } catch (error) {
        return json({ error: error?.message || "billing_permit_required" }, 402);
      }
    }

    let form;
    try {
      form = await request.formData();
    } catch {
      return json({ error: "invalid_form_data" }, 400);
    }

    const file = form.get("file");
    if (!file || typeof file !== "object" || typeof file.stream !== "function") {
      return json({ error: "image_file_required" }, 400);
    }

    if (file.size > MAX_UPLOAD_BYTES) {
      return json({ error: "file_too_large", max_bytes: MAX_UPLOAD_BYTES }, 413);
    }

    const type = String(file.type || "application/octet-stream");
    if (!type.startsWith("image/") && !/\.(heic|heif)$/i.test(String(file.name || ""))) {
      return json({ error: "unsupported_file_type" }, 415);
    }

    let locks = {};
    try {
      locks = JSON.parse(String(form.get("locks") || "{}"));
    } catch {
      return json({ error: "invalid_lock_profile" }, 400);
    }

    const mode = String(form.get("mode") || "generative");
    if(!["generative","portrait_lock","text_lock","selective_text_lock"].includes(mode))return json({error:"unsupported_processing_mode"},400);
    if(mode==="portrait_lock")locks={...locks,camera:"hard",faces_identity:"hard"};
    if(String(form.get("text_lock_policy")||"")==="strict-v1"&&String(locks.text_signage||"").toLowerCase()==="hard"&&!["text_lock","selective_text_lock"].includes(mode))return json({error:"text_lock_requires_source_mode"},409);
    if(mode==="text_lock"||mode==="selective_text_lock")locks={...locks,camera:"hard",geometry:"hard",text_signage:"hard"};
    let textRegions=null,textMask=null,textMaskHash=null,textMaskKey=null;
    if(mode==="selective_text_lock"){
      try{textRegions=JSON.parse(String(form.get("text_regions")||"[]"));}catch{}
      if(!validTextRegions(textRegions))return json({error:"text_regions_required"},422);
      if(String(form.get("text_regions_confirmed")||"")!=="1")return json({error:"text_regions_confirmation_required"},422);
      textMask=String(form.get("text_mask")||"");
      try{await validateTextMask(textMask,textRegions);}catch{return json({error:"text_mask_invalid"},422);}
      textMaskHash=await sha256(textMask);
    }
    let promptOverride = mode==="text_lock"?"":String(form.get("prompt") || "").trim();
    if (promptOverride.length > 30000) return json({ error: "prompt_too_long", max_chars: 30000 }, 413);
    const filename = cleanName(file.name || "source-image");
    const sourceKey = `sessions/${session.id}/jobs/${id}/source/${filename}`;

    const sourceBytes = await file.arrayBuffer();
    const sourceChecksum = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",sourceBytes)),b=>b.toString(16).padStart(2,"0")).join("");
    if(mode==="selective_text_lock"&&String(form.get("text_mask_source_sha256")||"")!==sourceChecksum)return json({error:"text_mask_source_mismatch"},409);
    let editorialLineage=null;
    const editorialJobId=String(request.headers.get("x-editorial-job-id")||"");
    if(editorialJobId){
      if(!["generative","portrait_lock","text_lock","selective_text_lock"].includes(mode)||type!=="image/jpeg")
        return json({error:"editorial_import_mode_or_type_invalid"},409);
      try{
        editorialLineage=await verifyEditorialArtisticInput(
          env,editorialJobId,String(request.headers.get("x-editorial-job-token")||""),sourceBytes
        );
      }catch(error){
        return json({error:"editorial_import_contract_failed",
          reason:String(error?.message||error).slice(0,180)},409);
      }
      if((mode==="portrait_lock"||(mode==="text_lock"&&String(locks.faces_identity).toLowerCase()==="hard"))&&(editorialLineage.technical_geometry!=="IDENTITY_NO_CORRECTION"||!editorialLineage.technical_geometry_unchanged))
        return json({error:"PORTRAIT_TECH_GEOMETRY_HOLD",message:"TECH изменил геометрию кадра. Для защищённого портрета нужен мастер без пространственной коррекции."},409);
      locks={...locks,...editorialLineage.locks};
      if(mode==="portrait_lock")locks={...locks,camera:"hard",faces_identity:"hard"};
      const constraint="MG4K EDITORIAL IMPORT: Preserve exact approved architecture, camera/perspective, composition, materials, text/signage, identity and scene geometry. No HDR, fabricated architectural detail, invented sky, added fixtures or changed objects. User hard locks are mandatory.";
      if(mode==="generative"||mode==="selective_text_lock")promptOverride=(promptOverride+"\\n\\n"+constraint).slice(0,30000);
    }
    await env.TEMP_BUFFER_R7.put(sourceKey, sourceBytes, {
      httpMetadata: { contentType: type },
      customMetadata: {
        session_id: session.id,
        job_id: id,
        kind: "source",
        original_name: filename,
      },
    });
    if(mode==="selective_text_lock"){
      textMaskKey=`sessions/${session.id}/jobs/${id}/text-mask/confirmed.deflate.b64`;
      await env.TEMP_BUFFER_R7.put(textMaskKey,textMask,{httpMetadata:{contentType:"application/octet-stream"},customMetadata:{source_sha256:sourceChecksum,sha256:textMaskHash,job_id:id}});
    }
    await archiveBytes(env, {
      job: { id, session_id: session.id, filename, mode, locks, prompt_sha256: promptOverride ? await sha256(promptOverride) : null },
      bytes: sourceBytes,
      contentType: type,
      name: filename,
      kind: "SOURCE",
      status: "uploaded",
      checksum: sourceChecksum,
      persistSource: "worker_upload",
    });

    let billingClaim = null;
    if (commercial) {
      try {
        billingClaim = await billingGatewayRequest(env, "/api/internal/generation/claim", {
          permit: billingPermitToken,
          job_id: id,
        });
      } catch (error) {
        try { await env.TEMP_BUFFER_R7.delete(sourceKey); if(textMaskKey)await env.TEMP_BUFFER_R7.delete(textMaskKey); } catch {}
        return json({ error: error?.message || "billing_permit_claim_failed" }, 402);
      }
    }

    const job = {
      id,
      session_id: session.id,
      access_hash: await sha256(accessToken),
      status: "queued",
      stage: "uploaded",
      progress: 5,
      created_at: now(),
      updated_at: now(),
      filename,
      content_type: type,
      bytes: Number(file.size || 0),
      mode,
      text_regions:textRegions,
      text_mask:null,text_mask_key:textMaskKey,text_mask_sha256:textMaskHash,
      locks,
      editorial_lineage: editorialLineage,
      prompt_override: promptOverride || null,
      prompt_sha256: promptOverride ? await sha256(promptOverride) : null,
      source_key: sourceKey,
      source_sha256:sourceChecksum,
      result_key: null,
      error: null,
      validation: null,
      decision: null,
      billing_account_id: commercial ? String(billingClaim?.account_id || billingPermit?.sub || "") : null,
      billing_reservation_id: commercial ? String(billingClaim?.reservation_id || billingPermit?.reservation_id || "") : null,
      billing_permit_jti: commercial ? String(billingPermit?.jti || "") : null,
      billing_settlement: commercial ? "reserved" : null,
    };

    await writeJob(env, job);
    try { await persistArchiveAccessManifest(env, job); } catch (error) {
      console.warn("MG4K_ARCHIVE_ACCESS_MANIFEST_WARNING", job.id, error?.message || String(error));
    }
    if (!session.jobs.includes(id)) session.jobs.push(id);
    await writeSession(env, session);

    let starting = null;
    try {
      starting = await readJob(env, id);
      if (starting && starting.status === "queued") {
        starting.stage = "processor_starting";
        starting.progress = Math.max(Number(starting.progress || 0), 6);
        await dispatchJobToContainer(env, starting, url.origin);
      }
    } catch (error) {
      // No owner proof at this boundary. Do not write a competing failure
      // or settle the reservation; the durable claim/intent remains authoritative.
      console.warn("MG4K_CONTAINER_DISPATCH_RECONCILIATION_REQUIRED",id);
    }

    const created = await readJob(env, id) || job;
    return json({
      id,
      token: accessToken,
      status: created.status,
      stage: created.stage,
      progress: created.progress,
    }, 201);
  }

  const jobStatusMatch = path.match(/^\/api\/jobs\/([0-9a-f-]+)$/i);
  if (jobStatusMatch && method === "GET") {
    const token = jobToken(request, url);
    let job = await readJob(env, jobStatusMatch[1]);
    if (!job) job = await recoverArchivedJobForAccess(env, jobStatusMatch[1], token);
    if (!job) return json({ error: "job_not_found" }, 404);
    if (!await authorizeJob(request, url, job)) return json({ error: "forbidden" }, 403);
    try { await persistArchiveAccessManifest(env, job); } catch (error) {
      console.warn("MG4K_ARCHIVE_ACCESS_MANIFEST_WARNING", job.id, error?.message || String(error));
    }
    // Recover legacy result_sync_failed jobs whose RESULT bytes reached R2
    // but whose result_key metadata was lost by the former push/pull race.
    if (job.status === "failed" && job.stage === "result_sync_failed" && !job.result_key) {
      job = await recoverSessionResultFromR2(env, job);
    }

    job=await reconcilePersistedReview(env,job);
    const durableReview = persistedReviewIsDurable(job);
    if (!["done", "failed", "skipped"].includes(job.status) && !durableReview) {
      try {
        job = await syncJobFromContainer(env, job, url.origin);
      } catch (error) {
        console.error("MG4K_CONTAINER_SYNC_FAILED", job.id, error);
        job.result_sync_warning = error?.message || String(error);
        if (!["review", "done"].includes(job.status)) {
          job.stage = "container_sync_retry";
        }
        if(job.container_dispatch_attempted_at||job.container_dispatched)await writeJob(env, job);
      }
    }
    return json(publicJob(job));
  }

  const creditCheckMatch=path.match(/^\/api\/jobs\/([0-9a-f-]+)\/credit-check$/i);
  if(creditCheckMatch&&method==="GET"){
    const job=await readJob(env,creditCheckMatch[1]);
    if(!job)return json({error:"job_not_found"},404);
    if(!await authorizeJob(request,url,job))return json({error:"forbidden"},403);
    if(!canResumeCreditJob(job))return json({error:"credit_check_not_applicable"},409);
    // Read-only check: no dispatch, queue changes, job mutation, or paid call.
    const credit=await providerCreditPreflight(env);
    return json({...credit,allow_generation:creditAllowsGeneration(credit)},creditAllowsGeneration(credit)?200:credit.code==="PROVIDER_CREDITS_EXHAUSTED"?402:503);
  }

  const creditResumeMatch=path.match(/^\/api\/jobs\/([0-9a-f-]+)\/resume-credit$/i);
  if(creditResumeMatch&&method==="POST"){
    const parent=await readJob(env,creditResumeMatch[1]);
    if(!parent)return json({error:"job_not_found"},404);
    if(!await authorizeJob(request,url,parent))return json({error:"forbidden"},403);
    if(!canResumeCreditJob(parent))return json({error:"credit_resume_not_safe"},409);
    // Commercial mode requires a new reservation rather than reusing a settled one.
    if(billingEnabled(env)||parent.billing_reservation_id)return json({error:"fresh_billing_reservation_required"},409);
    const session=await authorizeSession(request,url,env);
    if(!session)return json({error:"session_required"},403);
    const token=jobToken(request,url);
    const digest=await sha256("credit-resume:"+parent.id);
    const id=`${digest.slice(0,8)}-${digest.slice(8,12)}-${digest.slice(12,16)}-${digest.slice(16,20)}-${digest.slice(20,32)}`;
    const accessToken=(await sha256("credit-resume-access:"+parent.id+":"+token)).slice(0,48);
    const existing=await readJob(env,id);
    if(existing?.resumed_from_job_id===parent.id)return json({...publicJob(existing),token:accessToken,idempotent:true});
    const credit=await providerCreditPreflight(env);
    if(!creditAllowsGeneration(credit))return json({error:credit.code,message:credit.summary,reason:credit.reason,endpoint:credit.endpoint,http_status:credit.http_status},credit.code==="PROVIDER_CREDITS_EXHAUSTED"?402:503);
    // Inspect durable archive as well as transient state, in case the Container
    // was retired after producing an artifact. Never resume an accepted donor.
    const archived=await listAllObjects(env,`archive/jobs/${parent.id}/`);
    if(archived.some(o=>/\/(DONOR_RAW|RESULT|FINAL)\//.test(o.key)))return json({error:"existing_paid_artifact"},409);
    let source=parent.source_key?await env.TEMP_BUFFER_R7.get(parent.source_key):null;
    if(!source){
      const candidates=archived.filter(o=>o.key.startsWith(`archive/jobs/${parent.id}/SOURCE/`));
      if(candidates.length!==1)return json({error:"original_source_unavailable"},409);
      source=await env.TEMP_BUFFER_R7.get(candidates[0].key);
    }
    if(!source||Number(source.size)!==Number(parent.bytes))return json({error:"original_source_unavailable"},409);
    const bytes=await source.arrayBuffer();
    if(parent.mode==="selective_text_lock"&&Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),b=>b.toString(16).padStart(2,"0")).join("")!==parent.source_sha256)return json({error:"text_mask_source_mismatch"},409);
    // One atomic durable claim per failed parent prevents double-clicks and
    // concurrent requests from authorizing multiple paid children.
    const claim=await env.TEMP_BUFFER_R7.put(`archive/jobs/${parent.id}/_credit_resume.json`,JSON.stringify({child_id:id,created_at:now()}),{onlyIf:new Headers({"If-None-Match":"*"})});
    if(!claim)return json({error:"credit_resume_already_claimed"},409);
    const sourceKey=`sessions/${session.id}/jobs/${id}/source/${cleanName(parent.filename)}`;
    await env.TEMP_BUFFER_R7.put(sourceKey,bytes,{httpMetadata:{contentType:parent.content_type},customMetadata:{job_id:id,session_id:session.id,kind:"source"}});
    const child={id,session_id:session.id,access_hash:await sha256(accessToken),resumed_from_job_id:parent.id,
      status:"queued",stage:"uploaded",progress:5,created_at:now(),updated_at:now(),
      filename:parent.filename,content_type:parent.content_type,bytes:parent.bytes,mode:parent.mode,
      credit_check_warning:credit.ok?null:credit.summary,credit_check_reason:credit.reason||null,credit_check_endpoint:credit.endpoint||null,
      locks:parent.locks,text_regions:parent.text_regions||null,text_mask:parent.text_mask||null,text_mask_key:parent.text_mask_key||null,text_mask_sha256:parent.text_mask_sha256||null,source_sha256:Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),b=>b.toString(16).padStart(2,"0")).join(""),editorial_lineage:parent.editorial_lineage||null,prompt_override:parent.prompt_override||null,
      prompt_sha256:parent.prompt_sha256||null,source_key:sourceKey,result_key:null,error:null,validation:null,decision:null};
    await archiveBytes(env,{job:child,bytes,contentType:child.content_type,name:child.filename,kind:"SOURCE",status:"credit_resumed",persistSource:"server_original_reuse"});
    await writeJob(env,child);await persistArchiveAccessManifest(env,child);
    if(!session.jobs.includes(id))session.jobs.push(id);await writeSession(env,session);
    // Normal authenticated polling dispatches the child. No timer or credit
    // replenishment can start a generation without this explicit POST.
    return json({...publicJob(child),token:accessToken},201);
  }

  const jobDecisionMatch = path.match(/^\/api\/jobs\/([0-9a-f-]+)\/decision$/i);
  if (jobDecisionMatch && method === "POST") {
    let job = await readJob(env, jobDecisionMatch[1]);
    if (!job) return json({ error: "job_not_found" }, 404);
    if (!await authorizeJob(request, url, job)) return json({ error: "forbidden" }, 403);
    job=await reconcilePersistedReview(env,job);
    if (job.status !== "review") return json({ error: "job_not_waiting_for_review", status: job.status }, 409);
    if (!persistedReviewIsDurable(job)) {
      return json({ error: "review_result_not_persisted", status: job.status }, 409);
    }

    let body = {};
    try { body = await request.json(); } catch {}
    const action = String(body.action || "").toLowerCase();
    if (!["approve", "reject", "skip"].includes(action)) return json({ error: "invalid_decision" }, 400);
    if(action==="approve"&&protectedSourceMode(job.mode)&&!protectedProofValid(job.mode,job.validation,job.source_sha256,job.result_checksum_sha256,job.text_regions,job.text_mask_sha256))return json({error:job.mode==="selective_text_lock"?"selective_text_qa_required":job.mode==="text_lock"?"text_lock_qa_required":"portrait_lock_qa_required"},409);

    // The review pixels are already durable in R2. Container notification is
    // best-effort only, so a retired/stale Container can never hold the user's
    // decision hostage or block the next job.
    if (job.container_instance_name && job.result_persist_source!=="archive_receipt_reconciliation") {
      const notify = sendContainerDecision(env, job, action).catch(error => {
        console.warn("MG4K_REVIEW_DECISION_CONTAINER_NOTIFY_WARNING", job.id, error?.message || String(error));
      });
      if (ctx?.waitUntil) ctx.waitUntil(notify);
    }

    job.decision = action;
    job.container_dispatched = false;
    job.review_detached_from_container = true;
    job.review_decided_at = now();
    job.manual_retry_required = false;

    if (action === "approve") {
      job.status = "done";
      job.stage = "final";
      job.progress = 100;
      job.error = null;
      const validationPassed = Boolean(job.validation?.passed);
      job.approval_mode = validationPassed ? "explicit_user_approval" : "explicit_user_manual_override";
    } else if (action === "reject") {
      job.status = "failed";
      job.stage = "rejected";
      job.progress = 100;
      job.error = "rejected_by_user";
      job.approval_mode = "rejected_by_user";
    } else {
      job.status = "skipped";
      job.stage = "skipped_by_user";
      job.progress = 100;
      job.error = null;
      job.approval_mode = "skipped_by_user";
    }

    await writeJob(env, job);
    if(protectedSourceMode(job.mode))await persistArchiveAccessManifest(env,job);
    return json({ ok: true, job: publicJob(job) });
  }

  const jobResetMatch = path.match(/^\/api\/jobs\/([0-9a-f-]+)\/reset$/i);
  if (jobResetMatch && method === "POST") {
    const job = await readJob(env, jobResetMatch[1]);
    if (!job) return json({ error: "job_not_found" }, 404);
    if (!await authorizeJob(request, url, job)) return json({ error: "forbidden" }, 403);

    const status = String(job.status || "");
    if (["queued", "processing", "decision_pending"].includes(status)) {
      return json({
        error: "job_busy_cannot_reset",
        status,
        stage: job.stage || null,
      }, 409);
    }

    let resetWarning = null;
    if (status === "review" && job.container_instance_name && job.result_persist_source!=="archive_receipt_reconciliation") {
      const notify = sendContainerDecision(env, job, "skip").catch(error => {
        resetWarning = error?.message || String(error);
        console.warn("MG4K_RESET_CONTAINER_NOTIFY_WARNING", job.id, resetWarning);
      });
      if (ctx?.waitUntil) ctx.waitUntil(notify);
    }

    job.decision = "reset";
    job.status = "skipped";
    job.stage = "operator_reset";
    job.progress = 100;
    job.error = null;
    job.manual_retry_required = false;
    job.container_dispatched = false;
    job.reset_at = now();
    job.reset_warning = resetWarning;
    await writeJob(env, job);
    return json({ ok: true, job: publicJob(job), reset_warning: resetWarning });
  }

  const jobArchiveFileMatch = path.match(/^\/api\/jobs\/([0-9a-f-]+)\/archive-file$/i);
  if (jobArchiveFileMatch && method === "GET") {
    const token = jobToken(request, url);
    let job = await readJob(env, jobArchiveFileMatch[1]);
    if (!job) job = await recoverArchivedJobForAccess(env, jobArchiveFileMatch[1], token);
    if (!job) return json({ error: "job_not_found" }, 404);
    if (!await authorizeJob(request, url, job)) return json({ error: "forbidden" }, 403);
    const prefix = `archive/jobs/${job.id}/`;
    const key = String(url.searchParams.get("key") || "");
    if (!key.startsWith(prefix)) return json({ error: "invalid_archive_key" }, 400);
    const object = await env.TEMP_BUFFER_R7.get(key);
    if (!object) return json({ error: "archive_file_not_found" }, 404);
    const headers = new Headers();
    object.writeHttpMetadata(headers);
    headers.set("etag", object.httpEtag);
    headers.set("cache-control", "private, no-store");
    const name = cleanName(key.split("/").pop() || "MG4K_RESULT");
    headers.set(
      "content-disposition",
      url.searchParams.get("download") === "1"
        ? `attachment; filename="${name}"`
        : `inline; filename="${name}"`
    );
    return new Response(object.body, { headers });
  }

  const jobArchiveMatch = path.match(/^\/api\/jobs\/([0-9a-f-]+)\/archive$/i);
  if (jobArchiveMatch && method === "GET") {
    const token = jobToken(request, url);
    let job = await readJob(env, jobArchiveMatch[1]);
    if (!job) job = await recoverArchivedJobForAccess(env, jobArchiveMatch[1], token);
    if (!job) return json({ error: "job_not_found" }, 404);
    if (!await authorizeJob(request, url, job)) return json({ error: "forbidden" }, 403);

    const prefix = `archive/jobs/${job.id}/`;
    const files = await listAllObjects(env, prefix);
    files.sort((a, b) => String(b.uploaded || "").localeCompare(String(a.uploaded || "")));
    const tokenEncoded = encodeURIComponent(token);
    const images = files.filter(item => isArchiveImageKey(item.key));
    const kindPriority = { FINAL: 4, RESULT: 3, DONOR_RAW: 2, SOURCE: 1 };
    const preferred = images.slice().sort((a, b) => {
      const ak = archiveKindFromKey(a.key, prefix);
      const bk = archiveKindFromKey(b.key, prefix);
      return (kindPriority[bk] || 0) - (kindPriority[ak] || 0)
        || String(b.uploaded || "").localeCompare(String(a.uploaded || ""));
    })[0] || null;

    const fileUrl = key => `/api/jobs/${job.id}/archive-file?token=${tokenEncoded}&key=${encodeURIComponent(key)}`;
    const rows = files.map(item => {
      const kind = archiveKindFromKey(item.key, prefix);
      const relative = String(item.key).slice(prefix.length);
      const view = fileUrl(item.key);
      const download = view + "&download=1";
      return `<tr><td><b>${escapeHtmlText(kind)}</b></td><td class="name">${escapeHtmlText(relative)}</td><td>${escapeHtmlText(humanBytesServer(item.size))}</td><td>${escapeHtmlText(String(item.uploaded || "—"))}</td><td><a href="${escapeHtmlText(view)}" target="_blank" rel="noopener">Открыть</a> <a href="${escapeHtmlText(download)}">Скачать</a></td></tr>`;
    }).join("");

    const preferredHtml = preferred ? (() => {
      const src = fileUrl(preferred.key);
      const kind = archiveKindFromKey(preferred.key, prefix);
      return `<section class="preview"><div><b>Текущий сохранённый RESULT</b><span>${escapeHtmlText(kind)} · ${escapeHtmlText(humanBytesServer(preferred.size))}</span></div><a href="${escapeHtmlText(src)}" target="_blank" rel="noopener"><img src="${escapeHtmlText(src)}" alt="MG4K RESULT"></a><p><a class="primary" href="${escapeHtmlText(src)}" target="_blank" rel="noopener">Открыть изображение</a><a href="${escapeHtmlText(src + "&download=1")}">Скачать</a></p></section>`;
    })() : `<section class="preview"><b>Изображения в архиве job пока не найдены.</b></section>`;

    const html = `<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MG4K · ${escapeHtmlText(job.id)}</title><style>
      body{margin:0;background:#07111b;color:#eef5ff;font:14px Inter,Segoe UI,Arial,sans-serif}main{max-width:1500px;margin:auto;padding:24px}h1{font-size:20px;margin:0 0 4px}header span,.preview span{color:#8fa7ba;font-size:12px}.preview{margin:18px 0;padding:16px;border:1px solid #294054;border-radius:10px;background:#0a1928}.preview>div{display:flex;justify-content:space-between;gap:16px}.preview img{display:block;max-width:100%;max-height:72vh;margin:14px auto;background:#030a10;object-fit:contain}.preview p{display:flex;gap:8px;margin:12px 0 0}a{color:#61dafb;text-decoration:none}.preview p a{border:1px solid #35536b;padding:9px 12px;border-radius:7px}.preview p a.primary{background:#0a293b}table{width:100%;border-collapse:collapse;background:#091725;border:1px solid #294054}th,td{padding:9px 10px;border-bottom:1px solid #22384a;text-align:left;vertical-align:top}th{color:#91a7bb;font-size:11px}.name{font-family:Consolas,monospace;font-size:11px;word-break:break-all}@media(max-width:800px){table{font-size:11px}.preview>div{display:block}}
    </style></head><body><main><header><h1>MG 4K · файлы генерации</h1><span>job ${escapeHtmlText(job.id)} · archive/jobs/${escapeHtmlText(job.id)}/</span></header>${preferredHtml}<table><thead><tr><th>Тип</th><th>Файл</th><th>Размер</th><th>Изменён</th><th>Действия</th></tr></thead><tbody>${rows || '<tr><td colspan="5">Архив пуст.</td></tr>'}</tbody></table></main></body></html>`;
    return new Response(html, {
      headers: {
        "content-type": "text/html; charset=utf-8",
        "cache-control": "private, no-store",
        "x-robots-tag": "noindex, nofollow",
      },
    });
  }

  const jobSourceMatch = path.match(/^\/api\/jobs\/([0-9a-f-]+)\/source$/i);
  if (jobSourceMatch && method === "GET") {
    const job = await readJob(env, jobSourceMatch[1]);
    if (!job) return json({ error: "job_not_found" }, 404);
    if (!await authorizeJob(request, url, job)) return json({ error: "forbidden" }, 403);
    const object = await env.TEMP_BUFFER_R7.get(job.source_key);
    if (!object) return json({ error: "source_missing" }, 404);

    const headers = new Headers();
    object.writeHttpMetadata(headers);
    headers.set("etag", object.httpEtag);
    headers.set("cache-control", "private, no-store");
    headers.set("content-disposition", "inline");
    return new Response(object.body, { headers });
  }

  const jobResultMatch = path.match(/^\/api\/jobs\/([0-9a-f-]+)\/result$/i);
  if (jobResultMatch && method === "GET") {
    const token = jobToken(request, url);
    let job = await readJob(env, jobResultMatch[1]);
    if (!job) job = await recoverArchivedJobForAccess(env, jobResultMatch[1], token);
    if (!job) return json({ error: "job_not_found" }, 404);
    if (!await authorizeJob(request, url, job)) return json({ error: "forbidden" }, 403);
    job=await reconcilePersistedReview(env,job);
    if (!job.result_key && !hasArchivedResult(job) && !["failed", "skipped"].includes(job.status)) {
      try { job = await syncJobFromContainer(env, job, url.origin); } catch {}
    }
    if (!job.result_key) {
      job = await recoverSessionResultFromR2(env, job);
    }
    let object = job.result_key ? await env.TEMP_BUFFER_R7.get(job.result_key) : null;
    let servedFromArchive = false;
    const archiveCandidates = [
      job.archive_final_key,
      job.archive_result_key,
      ...((job.archive_donor_keys || []).slice().reverse()),
    ].filter(Boolean);
    if (!object) {
      for (const archiveKey of archiveCandidates) {
        object = await env.TEMP_BUFFER_R7.get(archiveKey);
        if (!object) continue;
        servedFromArchive = true;
        job.result_recovered_from_archive_at = now();
        job.result_recovery_warning = null;
        await writeJob(env, job);
        console.warn("MG4K_RESULT_RECOVERED_FROM_ARCHIVE", job.id, archiveKey);
        break;
      }
    }
    if (!object) {
      job.result_recovery_warning = job.archive_result_key
        ? "Both live RESULT and archived RESULT are missing from R2."
        : "Live RESULT is missing from R2 and no archive_result_key is recorded.";
      await writeJob(env, job);
      return json({
        error: "result_missing",
        archive_available: Boolean(job.archive_result_key),
      }, 404);
    }

    const headers = new Headers();
    object.writeHttpMetadata(headers);
    if (servedFromArchive) headers.set("x-mg4k-result-source", "archive");
    headers.set("etag", object.httpEtag);
    headers.set("cache-control", "private, no-store");
    if (url.searchParams.get("download") === "1") {
      headers.set("content-disposition", `attachment; filename="4K_${cleanName(job.filename)}"`);
    } else {
      headers.set("content-disposition", "inline");
    }
    return new Response(object.body, { headers });
  }

  if (path === "/api/processor/pair/request" && method === "POST") {
    const code = randomCode();
    const token = randomToken();
    const pair = {
      code,
      token_hash: await sha256(token),
      created_at: now(),
    };
    await env.SESSION_STATE_R7.put(`pair:${code}`, JSON.stringify(pair), { expirationTtl: PAIR_TTL });
    return json({ code, token, expires_in_seconds: PAIR_TTL }, 201);
  }

  if (path === "/api/processor/pair/approve" && method === "POST") {
    let body = {};
    try { body = await request.json(); } catch {}
    const code = String(body.code || "").trim().toUpperCase();
    if (!code) return json({ error: "pair_code_required" }, 400);

    const raw = await env.SESSION_STATE_R7.get(`pair:${code}`);
    if (!raw) return json({ error: "pair_code_invalid_or_expired" }, 404);
    const pair = JSON.parse(raw);

    await env.SESSION_STATE_R7.put("processor:token_hash", pair.token_hash);
    await env.SESSION_STATE_R7.delete(`pair:${code}`);
    return json({ paired: true });
  }

  if (path === "/api/processor/pair/status" && method === "POST") {
    const ok = await authorizeProcessor(request, env);
    return json({ paired: ok }, ok ? 200 : 403);
  }

  if(path==="/api/processor/credit-check"&&method==="GET"){
    if(!await authorizeProcessor(request,env))return json({error:"processor_unauthorized"},403);
    const credit=await providerCreditPreflight(env);
    return json({...credit,allow_generation:creditAllowsGeneration(credit)},creditAllowsGeneration(credit)?200:credit.code==="PROVIDER_CREDITS_EXHAUSTED"?402:503);
  }

  if (path === "/api/processor/claim" && method === "POST") {
    if (!await authorizeProcessor(request, env)) {
      const configured = Boolean(
        String(env.PROCESSOR_SHARED_SECRET || "").trim()
        || await env.SESSION_STATE_R7.get("processor:token_hash")
      );
      return json({ error: configured ? "processor_unauthorized" : "processor_not_paired" }, configured ? 403 : 428);
    }

    const job = await nextQueuedJob(env);
    if (!job) return json({ job: null }, 200);

    job.status = "processing";
    job.stage = "claimed";
    job.progress = Math.max(Number(job.progress || 0), 10);
    job.claimed_at = now();
    await writeJob(env, job);

    return json({
      job: {
        ...publicJob(job),
        source_url: `/api/processor/jobs/${job.id}/source`,
      },
    });
  }

  const processorSourceMatch = path.match(/^\/api\/processor\/jobs\/([0-9a-f-]+)\/source$/i);
  if (processorSourceMatch && method === "GET") {
    if (!await authorizeProcessor(request, env)) return json({ error: "processor_unauthorized" }, 403);
    const job = await readJob(env, processorSourceMatch[1]);
    if (!job) return json({ error: "job_not_found" }, 404);
    const object = await env.TEMP_BUFFER_R7.get(job.source_key);
    if (!object) return json({ error: "source_missing" }, 404);

    const headers = new Headers();
    object.writeHttpMetadata(headers);
    headers.set("cache-control", "private, no-store");
    headers.set("x-mg4k-filename", encodeURIComponent(job.filename));
    return new Response(object.body, { headers });
  }

  const processorProgressMatch = path.match(/^\/api\/processor\/jobs\/([0-9a-f-]+)\/progress$/i);
  if (processorProgressMatch && method === "POST") {
    if (!await authorizeProcessor(request, env)) return json({ error: "processor_unauthorized" }, 403);
    const job = await readJob(env, processorProgressMatch[1]);
    if (!job) return json({ error: "job_not_found" }, 404);
    let body = {};
    try { body = await request.json(); } catch {}
    job.status = String(body.status || job.status || "processing");
    job.stage = String(body.stage || job.stage || "processing");
    job.progress = Math.max(0, Math.min(100, Number(body.progress ?? job.progress ?? 0)));
    if (body.validation !== undefined) job.validation = body.validation;
    if (body.error !== undefined) job.error = body.error;
    await writeJob(env, job);
    return json({ ok: true, job: publicJob(job) });
  }

  const processorDecisionMatch = path.match(/^\/api\/processor\/jobs\/([0-9a-f-]+)\/decision$/i);
  if (processorDecisionMatch && method === "GET") {
    if (!await authorizeProcessor(request, env)) return json({ error: "processor_unauthorized" }, 403);
    const job = await readJob(env, processorDecisionMatch[1]);
    if (!job) return json({ error: "job_not_found" }, 404);
    return json({ decision: job.decision || null, status: job.status, stage: job.stage });
  }

  const processorResultMatch = path.match(/^\/api\/processor\/jobs\/([0-9a-f-]+)\/result$/i);
  if (processorResultMatch && method === "POST") {
    if (!await authorizeProcessor(request, env)) return json({ error: "processor_unauthorized" }, 403);

    const job = await readJob(env, processorResultMatch[1]);
    if (!job) return json({ error: "job_not_found" }, 404);

    const session = await readSession(env, job.session_id);
    // Processor authentication is sufficient for RESULT persistence.
    // The UI session may expire while a paid generation is still running.
    const contentType = request.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      let body = {};
      try { body = await request.json(); } catch {}
      job.status = String(body.status || "failed");
      job.stage = String(body.stage || job.status);
      job.progress = Math.max(0, Math.min(100, Number(body.progress ?? (job.status === "failed" ? job.progress : 100))));
      job.error = body.error || null;
      job.validation = body.validation || job.validation || null;
      const providerCost = sanitizeProviderCostSummary(body.provider_cost);
      if (providerCost) {
        job.provider_cost_usd = providerCost.cost_usd;
        job.provider_request_count = providerCost.request_count;
        job.provider_cost_complete = providerCost.complete;
        job.provider_cost_provider = providerCost.provider;
        job.provider_cost_recorded_at = now();
      }
      await writeJob(env, job);
      if (job.billing_reservation_id && ["failed", "skipped", "done"].includes(job.status)) {
        await settleBilling(env, job, {
          resultAvailable: Boolean(job.result_key),
          hardSystemFailure: job.status === "failed",
        });
      }
      return json({ ok: true, job: publicJob(job) });
    }

    let form;
    try { form = await request.formData(); } catch { return json({ error: "invalid_form_data" }, 400); }
    const file = form.get("file");
    if (!file || typeof file !== "object" || typeof file.stream !== "function") {
      return json({ error: "result_file_required" }, 400);
    }

    let validation = null;
    try { validation = JSON.parse(String(form.get("validation") || "null")); } catch {}
    let providerCost = null;
    try { providerCost = sanitizeProviderCostSummary(JSON.parse(String(form.get("provider_cost") || "null"))); } catch {}
    const requestedStatus = String(form.get("status") || "done").toLowerCase();

    const resultName = cleanName(file.name || `4K_${job.filename}`);
    const resultKey = `sessions/${job.session_id}/jobs/${job.id}/result/${resultName}`;
    const resultContentType = String(file.type || "image/jpeg");
    const bytes = await file.arrayBuffer();
    const actualBytes = bytes.byteLength;
    if (!actualBytes) return json({ error: "result_file_empty" }, 400);
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    const checksum = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");

    if(protectedSourceMode(job.mode)){
      if(!protectedProofValid(job.mode,validation,job.source_sha256,checksum,job.text_regions,job.text_mask_sha256)||resultContentType!=="image/png"||(job.mode!=="selective_text_lock"&&(providerCost?.provider!=="local"||providerCost?.request_count!==0||providerCost?.cost_usd!==0)))return json({error:job.mode==="selective_text_lock"?"selective_text_qa_required":job.mode==="text_lock"?"text_lock_qa_required":"portrait_lock_qa_required"},409);
      if(requestedStatus==="done"&&(job.decision!=="approve"||job.result_checksum_sha256!==checksum))return json({error:"portrait_lock_explicit_approval_required"},409);
      if(!["review","done"].includes(requestedStatus))return json({error:"invalid_portrait_result_status"},400);
    }
    if (job.result_key && job.result_key !== resultKey) {
      try { await env.TEMP_BUFFER_R7.delete(job.result_key); } catch {}
    }
    await env.TEMP_BUFFER_R7.put(resultKey, bytes, {
      httpMetadata: { contentType: resultContentType },
      customMetadata: {
        session_id: job.session_id,
        job_id: job.id,
        kind: "result",
        original_name: resultName,
        bytes: String(actualBytes),
        sha256: checksum,
        persist_source: "container_push",
      },
    });

    const archiveKind = requestedStatus === "review" ? (protectedSourceMode(job.mode)?"RESULT":"DONOR_RAW") : "FINAL";
    const archiveKey = await archiveBytes(env, {
      job,
      bytes,
      contentType: resultContentType,
      name: resultName,
      kind: archiveKind,
      status: requestedStatus,
      checksum,
      persistSource: "container_push",
    });
    if (requestedStatus === "review") {
      if(protectedSourceMode(job.mode))job.archive_result_key=archiveKey;
      else job.archive_donor_keys = Array.from(new Set([...(job.archive_donor_keys || []), archiveKey]));
    } else {
      job.archive_final_key = archiveKey;
    }

    job.result_key = resultKey;
    job.result_bytes = actualBytes;
    job.result_content_type = resultContentType;
    job.result_checksum_sha256 = checksum;
    job.result_persist_source = "container_push";
    job.result_persisted_at = now();
    job.result_sync_attempts = 0;
    job.result_sync_warning = null;
    if (providerCost) {
      job.provider_cost_usd = providerCost.cost_usd;
      job.provider_request_count = providerCost.request_count;
      job.provider_cost_complete = providerCost.complete;
      job.provider_cost_provider = providerCost.provider;
      job.provider_cost_recorded_at = now();
    }
    job.status = requestedStatus === "review" ? "review" : "done";
    job.stage = requestedStatus === "review" ? "awaiting_approval" : "final";
    job.progress = requestedStatus === "review" ? 90 : 100;
    job.validation = validation;
    job.error = null;
    if (requestedStatus === "review") {
      job.container_dispatched = false;
      job.review_detached_from_container = true;
      job.container_review_released_at = now();
    } else {
      job.decision = "approve";
    }
    await writeJob(env, job);
    try { await persistArchiveAccessManifest(env, job); } catch (error) {
      console.warn("MG4K_ARCHIVE_ACCESS_MANIFEST_WARNING", job.id, error?.message || String(error));
    }
    if (session) await writeSession(env, session);
    if (job.billing_reservation_id) {
      await settleBilling(env, job, { resultAvailable: true, hardSystemFailure: false });
    }

    return json({ ok: true, job: publicJob(job) });
  }

  return json({ error: "api_not_found" }, 404);
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname.startsWith("/api/")) {
      try {
        return await handleApi(request, env, ctx, url);
      } catch (error) {
        console.error("MG4K_WORKER_ERROR", error);
        return json({
          error: "internal_error",
          message: error?.message || String(error),
        }, 500);
      }
    }
    if(url.pathname==="/studio"||url.pathname==="/studio/"){
      const page=new URL(request.url);page.pathname="/";page.search="";
      return env.ASSETS.fetch(new Request(page,request));
    }
    return env.ASSETS.fetch(request);
  },

  async scheduled(controller, env, ctx) {
    ctx.waitUntil(cleanupOrphanedR2(env));
  },
};


