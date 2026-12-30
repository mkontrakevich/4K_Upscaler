import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const main=readFileSync("site/index.html","utf8");
const tech=readFileSync("site/editorial-photo.html","utf8");
const importer=readFileSync("site/editorial-import.js","utf8");
const worker=readFileSync("src/worker.js","utf8");

test("MG4K exposes one continuous SOURCE to FINAL workflow",()=>{
  for(const token of [
    'aria-label="MG 4K pipeline"',
    "<strong>SOURCE</strong>",
    "<strong>TECH MASTER</strong>",
    "<strong>MG4K</strong>",
    "<strong>ИНСПЕКЦИЯ</strong>",
    "<strong>FINAL</strong>",
    "TECH MASTER / RAW",
    'id="action-inspect"',
    'id="actions-panel"',
  ]) assert.ok(main.includes(token),token);
});

test("TECH MASTER remains a non-generative QA-gated stage",()=>{
  for(const token of [
    'class="brand">MG <span>4K</span> / TECH MASTER',
    "NO HDR",
    'id="intake-approve"',
    "Сохранить и передать в выбранный контур",
    "Открыть Tech Master в MG4K",
    'id="intake-check-preview"',
    'id="intake-check-geometry"',
    'id="intake-check-materials"',
    "intakeHandoff",
  ]) assert.ok(tech.includes(token),token);
  assert.match(tech,/<button[^>]*id="intake-approve"[^>]*disabled[^>]*>Утвердить геометрию<\/button>/);
  assert.ok(tech.includes('if(decision==="APPROVED"&&!reviewChecksPass())'));
  assert.ok(tech.includes("Финальный TIFF передан в MG4K."));
});

test("MG4K handoff cannot bypass Tech Master approval and provenance",()=>{
  for(const token of [
    'body.stage!=="MG4K_MASTER_IMPORTED"',
    'body.master_bit_depth!==16',
    'body.locked!==true',
    "window.MG4KImportEditorial",
    "approved_preview_unavailable",
  ]) assert.ok(importer.includes(token),token);

  for(const token of [
    "verifyEditorialArtisticInput",
    "editorial_import_contract_failed",
    "editorial_lineage",
    "MG4K EDITORIAL IMPORT:",
  ]) assert.ok(worker.includes(token),token);
});

test("universal camera RAW intake preserves no-HDR technical boundaries",()=>{
  const editorial=readFileSync("src/editorial_photo.js","utf8");
  const workflow=readFileSync("src/editorial_tech_workflow.js","utf8");
  const service=readFileSync("editorial_tech_service.py","utf8");
  const raster=readFileSync("scripts/editorial_raster_technical_master.py","utf8");
  const requirements=readFileSync("requirements.txt","utf8");

  for(const token of [
    'MAX_RAW_SOURCE=90*1024*1024',
    'RAW_EXTENSIONS=new Set(["arw","dng","nef","nrw","cr2","cr3","raf","orf","rw2","pef","srw","3fr","iiq","x3f"])',
    '"/api/editorial/upload-raw"',
    'new FixedLengthStream(expectedSize)',
    'sha256:expectedSha',
    'source_kind:"CAMERA_RAW"',
  ]) assert.ok(editorial.includes(token),token);

  assert.ok(workflow.includes("j.source_bytes>90*1024*1024"));
  assert.ok(workflow.includes('qa.source_kind==="CAMERA_RAW"'));
  assert.ok(workflow.includes('endpoint(id,"source-preview")'));
  assert.ok(service.includes("MAX_SOURCE=90*1024*1024"));
  assert.ok(service.includes('digest=hashlib.sha256()'));
  assert.ok(service.includes('while received<length'));

  for(const token of [
    "rawpy.imread",
    "no_auto_bright=True",
    "output_bps=16",
    "gamma=(1, 1)",
    "HDR_applied",
    '"generative_processing": False',
    '"source_kind": source_kind',
    '"raw_decoder": raw_decoder',
    '"source_preview_sha256"',
  ]) assert.ok(raster.includes(token),token);
  assert.match(requirements,/rawpy==0\.28\.0/);
  assert.match(requirements,/lensfunpy==1\.18\.0/);
  assert.match(requirements,/ExifRead>=3\.0,<4/);
  assert.ok(raster.includes("source_metadata"));
  assert.ok(raster.includes("AUTO_CA_CORRECTED"));
  assert.ok(raster.includes("AUTO_VIGNETTING_CORRECTED"));
});

test("TECH MASTER UI accepts RAW but keeps explicit human QA",()=>{
  for(const token of [
    ".arw,.dng,.nef,.nrw,.cr2,.cr3,.raf,.orf,.rw2,.pef,.srw,.3fr,.iiq,.x3f",
    "RAW больше 90 MiB",
    'sendLocalUpload(base+"/upload-raw"',
    "Проверяю SHA-256 RAW",
    "LibRaw",
    "Хроматические аберрации",
    "Виньетирование",
    "Профиль камеры / объектива",
    'id="intake-approve"',
  ]) assert.ok(tech.includes(token),token);
});


import { providerCreditPreflight, canResumeCreditJob, creditAllowsGeneration } from "../src/provider_credit_guard.js";
test("credit preflight is read-only and fail-closed for missing account/key budget",async()=>{
 const env={OPENROUTER_API_KEY:"test-key",OPENROUTER_MANAGEMENT_KEY:"test-management"};
 let calls=[];
 const mock=(remaining,balance)=>async(url,init)=>{
   calls.push({url,method:init.method||"GET",auth:init.headers.Authorization});
   return new Response(JSON.stringify({data:url.endsWith("/key")?{limit_remaining:remaining,is_free_tier:false}:{total_credits:5,total_usage:5-balance}}));
 };
 assert.equal((await providerCreditPreflight(env,mock(.1,5))).code,"PROVIDER_CREDITS_EXHAUSTED");
 assert.equal((await providerCreditPreflight(env,mock(null,.1))).code,"PROVIDER_CREDITS_EXHAUSTED");
 assert.equal((await providerCreditPreflight(env,mock(2,2))).ok,true);
 assert.equal((await providerCreditPreflight({OPENROUTER_API_KEY:"key"},mock(2,2))).code,"PROVIDER_CREDIT_CHECK_UNAVAILABLE");
 assert.equal((await providerCreditPreflight(env,mock(undefined,2))).ok,false);
 assert.equal((await providerCreditPreflight(env,async()=>{throw Error("network")})).ok,false);
 assert.ok(calls.every(c=>c.method==="GET"&&c.auth===(c.url.endsWith("/key")?"Bearer test-key":"Bearer test-management")||c.auth==="Bearer key"));
});
test("credit resume is restricted to refused requests without paid artifacts",()=>{
 const job={status:"failed",mode:"generative",diagnostic_code:"PROVIDER_CREDITS_EXHAUSTED",diagnostic_http_status:402,provider_request_count:1,provider_cost_usd:0};
 assert.equal(canResumeCreditJob(job),true);
 assert.equal(canResumeCreditJob({...job,provider_cost_usd:.25}),false);
 assert.equal(canResumeCreditJob({...job,provider_request_count:2}),false);
 assert.equal(canResumeCreditJob({...job,archive_donor_keys:["donor"]}),false);
 assert.equal(canResumeCreditJob({...job,result_key:"result"}),false);
 assert.equal(canResumeCreditJob({...job,diagnostic_code:"PROVIDER_TIMEOUT"}),false);
 assert.equal(canResumeCreditJob({...job,status:"processing"}),false);
 const dispatch=worker.slice(worker.indexOf("async function dispatchJobToContainer"),worker.indexOf("async function syncJobFromContainer"));
 assert.ok(dispatch.includes("portrait?{ok:true}:await providerCreditPreflight(env)"));
 assert.ok(dispatch.indexOf("creditAllowsGeneration(credit)")<dispatch.indexOf("ensureCloudProcessor(env"));
 assert.ok(worker.includes('onlyIf:new Headers({"If-None-Match":"*"})'));
 assert.ok(worker.includes('resumed_from_job_id:parent.id'));
 assert.ok(main.includes('/resume-credit'));
 const py=readFileSync("v8_safe_appearance.py","utf8");
 const processor=readFileSync("cloud_processor_service.py","utf8");
 assert.ok(py.includes('max_retries = 1 if os.environ.get("MG4K_SINGLE_PAID_ATTEMPT")'));
 assert.ok(py.includes('/api/processor/credit-check'));
 assert.ok(processor.includes('PAID_REPLACEMENT_REQUIRES_EXPLICIT_OPERATOR_ACTION'));
});


test("preflight preserves exact endpoint and HTTP reason without leaking key or provider body",async()=>{
 const env={OPENROUTER_API_KEY:"secret-generation",OPENROUTER_MANAGEMENT_KEY:"secret-management"};
 const keyOk=()=>new Response(JSON.stringify({data:{limit_remaining:null,is_free_tier:false}}));
 for(const status of [401,403,429,500]){
   const result=await providerCreditPreflight(env,async url=>url.endsWith("/key")?keyOk():new Response("secret-provider-response",{status}));
   assert.equal(result.code,"PROVIDER_CREDIT_CHECK_UNAVAILABLE");
   assert.equal(result.endpoint,"credits");
   assert.equal(result.http_status,status);
   assert.equal(result.reason,"upstream_http");
   assert.ok(!JSON.stringify(result).includes("secret-"));
 }
 const bad=await providerCreditPreflight(env,async url=>url.endsWith("/key")?new Response("not JSON"):new Response(JSON.stringify({data:{total_credits:5,total_usage:1}})));
 assert.equal(bad.reason,"invalid_json");
 assert.equal(bad.endpoint,"key");
 const duplicated=await providerCreditPreflight({...env,OPENROUTER_MANAGEMENT_KEY:env.OPENROUTER_API_KEY},async()=>{throw Error("must not fetch")});
 assert.equal(duplicated.reason,"management_key_matches_generation_key");
 const network=await providerCreditPreflight(env,async()=>{throw Error("secret-network-detail")});
 assert.equal(network.reason,"network_error");
 assert.ok(!JSON.stringify(network).includes("secret-"));
 const checkRoute=worker.slice(worker.indexOf("const creditCheckMatch"),worker.indexOf("const creditResumeMatch"));
 assert.ok(checkRoute.includes('method==="GET"'));
 assert.ok(checkRoute.includes("authorizeJob(request,url,job)"));
 assert.ok(checkRoute.includes("providerCreditPreflight(env)"));
 assert.doesNotMatch(checkRoute,/dispatchJobToContainer|writeJob\(|ensureCloudProcessor/);
 assert.ok(main.includes('/credit-check'));
});

test("unknown optional balance allows one explicit attempt; confirmed exhaustion and generation-key denial block",async()=>{
 const env={OPENROUTER_API_KEY:"gen",OPENROUTER_MANAGEMENT_KEY:"management"};
 const mock=(keyRemaining,creditStatus,balance=5)=>async url=>url.endsWith("/key")?new Response(JSON.stringify({data:{limit_remaining:keyRemaining,is_free_tier:false}})):new Response(JSON.stringify({data:{total_credits:5,total_usage:5-balance}}),{status:creditStatus});
 for(const status of [401,403,429,500])assert.equal(creditAllowsGeneration(await providerCreditPreflight(env,mock(null,status))),true);
 assert.equal(creditAllowsGeneration(await providerCreditPreflight({OPENROUTER_API_KEY:"gen"},mock(.1,200))),false);
 assert.equal(creditAllowsGeneration(await providerCreditPreflight({OPENROUTER_API_KEY:"gen"},mock(null,200))),true);
 assert.equal(creditAllowsGeneration(await providerCreditPreflight(env,mock(null,200,.1))),false);
 assert.equal(creditAllowsGeneration(await providerCreditPreflight(env,async()=>new Response("",{status:401}))),false);
 assert.equal(creditAllowsGeneration(await providerCreditPreflight(env,async()=>{throw Error("network")})),true);
 assert.equal(creditAllowsGeneration(await providerCreditPreflight({},mock(null,200))),false);
 assert.ok(worker.includes("if(!creditAllowsGeneration(credit))"));
 assert.ok(worker.includes("allow_generation:creditAllowsGeneration(credit)"));
 assert.ok(main.includes("Баланс не проверен · можно продолжить"));
});

test("portrait lock routes complete source to non-generative processor and requires matching proof",()=>{
 assert.ok(main.includes('id="portrait-lock-toggle"'));
 assert.ok(main.includes('form.append("mode",text?selectedTextMode:portrait?"portrait_lock":"generative")'));
 assert.ok(main.includes('if(protectedSource&&!skipSignLock&&selectedTextMode!=="selective_text_lock")form.append("prompt","");else form.append("prompt",currentPrompt)'));
 assert.ok(worker.includes('requirePortrait && health.portrait_lock_version!==1'));
 assert.ok(worker.includes('protectedProofValid(job.mode,job.validation,job.source_sha256,job.result_checksum_sha256,job.text_regions,job.text_mask_sha256)'));
 assert.ok(worker.includes('protectedProofValid(job.mode,validation,job.source_sha256,checksum,job.text_regions,job.text_mask_sha256)'));
 const processor=readFileSync("cloud_processor_service.py","utf8");
 const start=processor.indexOf("def _process_portrait_job"),end=processor.indexOf("def _process_job",start);
 const route=processor.slice(start,end);
 assert.ok(route.includes("portrait_master(source_path, candidate)"));
 assert.ok(route.includes("_wait_for_decision(job_id)"));
 assert.doesNotMatch(route,/run_pipeline|generate_image|openrouter/);
 assert.ok(processor.includes('if job.get("mode") == "portrait_lock":'));
});

 test("unified workspace preserves approval, provenance and explicit paid launch",()=>{
 const ui=readFileSync("site/unified-workflow.js","utf8");
 const editorial=readFileSync("src/editorial_jobs.js","utf8");
 assert.ok(main.includes('id="unified-tech-frame"'));
 assert.ok(main.includes('!currentSourceItem()?.editorialImport||!sceneAnalysis||sceneAnalysisBusy'));
 assert.ok(ui.includes('event.origin!==location.origin||event.source!==frame.contentWindow'));
 assert.ok(ui.includes('data.stage!=="MG4K_MASTER_IMPORTED"'));
 assert.ok(ui.includes('window.MG4KImportEditorial(file,{jobId:id,token,masterSHA:data.master_sha256})'))
 assert.ok(ui.includes('/api/editorial/job/import-preview'))
 assert.ok(ui.includes('response.headers.get("x-editorial-master-sha256")!==data.master_sha256'));
 assert.ok(ui.includes('frame.src="/editorial-photo.html?embedded=1"'));
 assert.doesNotMatch(ui,/prepareJob\(|\/api\/jobs[^/]/);
 // Approval must not automatically launch paid generation or transfer the TIFF.
 const decision=tech.slice(tech.indexOf("async function intakeDecision("),tech.indexOf("async function draftAction("));
 assert.ok(decision.includes('await intakeStatus()'));
 assert.doesNotMatch(decision,/await\s+(?:launchCanvasFill|intakeHandoff)\s*\(/);
 const target=tech.slice(tech.indexOf("function simpleReviewTarget("),tech.indexOf("function renderSimpleReview("));
 assert.match(target,/data\.can_canvas_fill\)return \{kind:"next-canvas"/);
 assert.match(target,/data\.can_handoff\)return \{kind:"next-handoff"/);
 const action=tech.slice(tech.indexOf("async function simpleReviewAction("),tech.indexOf("function renderStageRecovery("));
 assert.ok(action.includes('if(target.kind==="next-canvas")return launchCanvasFill()'));
 assert.ok(action.includes('if(target.kind==="next-handoff"){if(accept)return intakeHandoff()'));
 assert.ok(worker.includes('PORTRAIT_TECH_GEOMETRY_HOLD'));
 assert.ok(editorial.includes('technical_geometry_unchanged:a.q.qa_checks?.GEOMETRY_UNCHANGED==="PASS"'));
 });

 test("Studio trial isolates navigation and displays six live stages",()=>{
 const ui=readFileSync("site/unified-workflow.js","utf8");
 const css=readFileSync("site/studio.css","utf8");
 assert.ok(worker.includes('url.pathname==="/studio"'));
 assert.ok(main.includes('href="/studio"'));
 assert.ok(tech.includes('href="/studio"'));
 assert.ok(main.includes('mg4k.studio.history.v1'));
 assert.ok(tech.includes('mg4k-studio-editorial-last-job-v1'));
 assert.ok(ui.includes('["ИСХОДНИК","КОРРЕКЦИЯ","ЗАЩИТА","MG4K","ПРОВЕРКА","ГОТОВО"]'));
 assert.ok(ui.includes('MG4K_TECH_STATE'));
 assert.ok(ui.includes('mg4k-studio-job'));
 assert.ok(ui.includes('collapse(shell.querySelector(".log-panel"),"Журнал обработки")'));
 assert.ok(css.includes(".mg4k-embedded main>h1"));
 });

test("hard text lock bypasses generation and requires an exact resample proof",()=>{
 const processor=readFileSync("cloud_processor_service.py","utf8");
 assert.ok(main.includes('form.append("text_lock_policy","strict-v1")'));
 assert.ok(main.includes('visible.add("text_signage")'));
 assert.ok(main.includes('recommended.has("text_signage")?"hard":"soft"'));
 assert.ok(worker.includes('text_lock_requires_source_mode'));
 assert.ok(worker.includes('requireText && health.text_lock_version!==1'));
 assert.ok(worker.includes('source_resample_exact'));
 assert.ok(processor.includes('if job.get("mode") == "text_lock":'));
 assert.ok(processor.includes('text_master(source_path, candidate) if text else portrait_master'));
 const start=worker.indexOf("function protectedSourceMode("),end=worker.indexOf("function sanitizeProviderCostSummary(",start);
 const get=new Function(worker.slice(start,end)+";return {textProofValid,protectedProofValid};");
 const {textProofValid,protectedProofValid}=get();
 const source="a".repeat(64),result="b".repeat(64);
 const validation={passed:true,decision:"TEXT_SOURCE_LOCK_PASS",checks:Object.fromEntries(["full_frame_dimensions","aspect_preserved","pixel_mode_preserved","source_color_profile_preserved","lossless_png","source_resample_exact"].map(x=>[x,true])),text_lock:{version:1,method:"full_frame_source_only_bicubic",no_crop:true,no_geometry_warp:true,no_generative_pixels:true,no_colorization:true,human_visual_qa_required:true,source_sha256:source,result_sha256:result}};
 assert.equal(textProofValid(validation,source,result),true);
 assert.equal(protectedProofValid("text_lock",validation,source,result),true);
 assert.equal(textProofValid(validation,source,"c".repeat(64)),false);
 assert.equal(textProofValid({...validation,checks:{...validation.checks,source_resample_exact:false}},source,result),false);
 assert.equal(protectedProofValid("portrait_lock",validation,source,result),false);
});

test("selective text protection requires confirmed regions, keeps paid path, and rejects mismatched proof",()=>{
 const processor=readFileSync("cloud_processor_service.py","utf8");
 assert.ok(main.includes('confirmTextRegions(source)'));
 assert.ok(main.includes('form.append("text_regions_confirmed","1")'));
 assert.ok(worker.includes('text_regions_confirmation_required'));
 assert.ok(worker.includes('requireSelective && (health.selective_text_lock_version!==2||health.text_mask_transport!=="source-prefix-v1")'));
 assert.ok(processor.includes('"text_mask_transport": "source-prefix-v1"'));
 assert.ok(worker.includes('text_mask_artifact_lineage_failed'));
 assert.ok(worker.includes('text_mask_source_mismatch'));
 assert.ok(worker.includes('const portrait=job.mode==="portrait_lock"||job.mode==="text_lock"'));
 assert.ok(processor.includes('TEXT_SELECTIVE_SCENE_QA_HOLD'));
 assert.ok(processor.includes('selective_text_master(source_path,candidate,protected,job["text_regions"],job["text_mask"])'));
 assert.ok(processor.includes('candidate=protected'));
 const start=worker.indexOf("function protectedSourceMode("),end=worker.indexOf("function sanitizeProviderCostSummary(",start);
 const {protectedProofValid}=new Function(worker.slice(start,end)+";return {protectedProofValid};")();
 const source="a".repeat(64),result="b".repeat(64),regions=[[100,200,300,400]],maskHash="d".repeat(64);
 const validation={passed:true,decision:"PASS",mandatory_failures:[],failed_checks:[],selective_text_lock:{version:2,method:"confirmed_glyph_mask_source_composite",mask_sha256:maskHash,human_visual_qa_required:true,regions,source_sha256:source,result_sha256:result,checks:Object.fromEntries(["lossless_png","source_core_exact","candidate_outside_mask_exact","full_frame_dimensions","source_color_profile_preserved","contour_mask_used"].map(x=>[x,true]))}};
 assert.equal(protectedProofValid("selective_text_lock",validation,source,result,regions,maskHash),true);
 assert.equal(protectedProofValid("selective_text_lock",validation,source,result,[[100,200,301,400]],maskHash),false);
 assert.equal(protectedProofValid("selective_text_lock",{...validation,mandatory_failures:["geometry"]},source,result,regions,maskHash),false);
 assert.equal(protectedProofValid("selective_text_lock",{...validation,selective_text_lock:{...validation.selective_text_lock,checks:{...validation.selective_text_lock.checks,source_core_exact:false}}},source,result,regions,maskHash),false);
});

test("glyph mask preview preserves holes and refuses ambiguous backgrounds",()=>{
 const start=main.indexOf("function segmentTextPixels("),end=main.indexOf("async function encodeTextMasks(",start);
 const segment=new Function(main.slice(start,end)+";return segmentTextPixels;")();
 const w=100,h=80,rgba=new Uint8ClampedArray(w*h*4).fill(255);
 for(let y=20;y<60;y++)for(let x=25;x<75;x++)if(x<34||x>=66||y<29||y>=51){const i=(y*w+x)*4;rgba[i]=rgba[i+1]=rgba[i+2]=20;}
 const mask=segment(rgba,w,h);
 assert.ok(mask);
 const on=(x,y)=>Boolean(mask.bits[(y*w+x)>>3]&(128>>((y*w+x)&7)));
 assert.equal(on(26,40),true);
 assert.equal(on(50,40),false);
 assert.equal(on(5,5),false);
 assert.equal(segment(new Uint8ClampedArray(w*h*4).fill(255),w,h),null);
 assert.ok(main.includes('form.append("text_mask",textMask)'));
 assert.ok(worker.includes('text_mask_sha256'));
 assert.ok(worker.includes('p.mask_sha256===maskHash'));
});

test("automatic text protection maps crop coordinates and does not require manual annotation",()=>{
 const start=main.indexOf("function mapTextRegions("),end=main.indexOf("function confirmTextRegions(",start);
 const {mapTextRegions,mergeTextRegions}=new Function(main.slice(start,end)+";return {mapTextRegions,mergeTextRegions};")();
 assert.deepEqual(mapTextRegions({text_regions:[[0,0,10000,10000]]},[4200,4200,5800,5800]),[[4200,4200,10000,10000]]);
 assert.deepEqual(mapTextRegions({text_regions:[[100,100,100,400],[-1,0,200,200],[10,10,20,20]]},[0,0,10000,10000]),[[10,10,20,20]]);
 assert.equal(mergeTextRegions([[100,100,1000,1000],[105,105,995,995],[3000,3000,4000,4000]]).length,2);
 const dialog=main.slice(end,main.indexOf("function renderLocks(",end));
 assert.ok(dialog.includes('img.onload=()=>void scan()'));
 assert.ok(dialog.includes('signFetch("/api/text-vision"'));
 assert.ok(!dialog.includes('form.append("purpose","text_localization")'));
 assert.ok(dialog.includes('searching||encoding||editsPending||!masks.some(Boolean)'));
 assert.ok(dialog.includes('brushLayer.addEventListener("pointerdown"'));
 assert.ok(dialog.includes('img.onload=()=>void scan()'));
 assert.ok(worker.includes('form.get("purpose")==="text_localization"'));
});

test("text localization uses bounded provider fallback and keeps successful fragments",()=>{
 assert.ok(worker.includes('SCENE_ANALYSIS_FALLBACK_MODEL||"openai/gpt-4.1-mini"'));
 assert.ok(worker.includes('provider:{allow_fallbacks:true,require_parameters:true}'));
 assert.ok(worker.includes('schema:textFocus?focusedSchema:schema'));
 assert.ok(worker.includes('MG4K_SCENE_PROVIDER_ERROR'));
 assert.ok(main.includes('const completedCrops=new Map()'));
 assert.ok(main.includes('if(completedCrops.has(i))return'));
 assert.ok(main.includes('cropsComplete=crops.every((_,i)=>completedCrops.has(i))'));
});

test("TEXT LOCK 3 uses explicit coordinates and retains visual review warnings",()=>{
 const a=worker.indexOf("function decodeTextLocalization("),b=worker.indexOf("async function analyzeSceneWithOpenRouter(",a);
 const decode=new Function(worker.slice(a,b)+";return decodeTextLocalization;")();
 const data=decode({coordinate_space:"current_image_xy_0_1000",regions:[{left:100,top:200,right:800,bottom:400,text:"SIGN",polarity:"dark"}]});
 assert.deepEqual(data,[{box:[1000,2000,8000,4000],text:"SIGN",polarity:"dark"}]);
 assert.throws(()=>decode({coordinate_space:"unknown",regions:[]}));
 assert.throws(()=>decode({coordinate_space:"current_image_xy_0_1000",regions:[{left:100,top:200,right:8000,bottom:400,text:"SIGN",polarity:"dark"}]}));
 const x=main.indexOf("function mapTextRegions("),y=main.indexOf("function confirmTextRegions(",x);
 const map=new Function(main.slice(x,y)+";return mapTextCandidates;")();
 const mapped=map({text_coordinate_space:"current_image_xy_0_10000",text_candidates:data,text_regions:data.map(r=>r.box)},[4200,0,5800,5800]);
 assert.deepEqual(Array.from(mapped[0]),[4780,1160,8840,2320]);
 assert.equal(mapped[0].polarity,"dark");
 assert.throws(()=>map({text_regions:[[1000,2000,8000,4000]]},[0,0,10000,10000]));
 const c=worker.indexOf("function decodeTextMaskReview("),d=worker.indexOf("async function reviewTextMasksWithOpenRouter(",c);
 const review=new Function(worker.slice(c,d)+";return decodeTextMaskReview;")();
 assert.deepEqual(review({reviews:[{index:2,decision:"NO_TEXT"},{index:1,decision:"TEXT_MASK_MATCH"}]},2),[{index:1,decision:"TEXT_MASK_MATCH"},{index:2,decision:"NO_TEXT"}]);
 assert.throws(()=>review({reviews:[{index:1,decision:"NO_TEXT"},{index:1,decision:"TEXT_MASK_MATCH"}]},2));
 assert.throws(()=>review({reviews:[]},1));
 assert.ok(main.includes('masks.some(m=>!m?.reviewed)'));
 assert.ok(main.includes('if(!m||ocrOverlap'));
 assert.ok(main.includes('review.decision==="NO_TEXT"&&!m'));
 assert.ok(main.includes('review.decision==="TEXT_MASK_MATCH"&&m'));
 assert.ok(main.includes('const missing=await reviewCoverage(session,scanCount)'));
});
test("local stroke segmentation rejects smooth cloud gradients and handles both polarities",()=>{
 const a=main.indexOf("function segmentTextPixels("),b=main.indexOf("async function encodeTextMasks(",a);
 const segment=new Function(main.slice(a,b)+";return segmentTextPixels;")();
 const w=120,h=48;
 function make(cloud,light=false){const rgba=new Uint8ClampedArray(w*h*4);for(let y=0;y<h;y++)for(let x=0;x<w;x++){let g=cloud?Math.round(160+30*Math.sin(x/23)*Math.cos(y/18)):light?25:225;if(!cloud&&y>=12&&y<36&&x>=15&&x<105&&((x-15)%18<4||y<16||y>=32))g=light?225:25;rgba.set([g,g,g,255],(y*w+x)*4)}return rgba}
 assert.ok(segment(make(false),w,h,"dark"));
 assert.ok(segment(make(false,true),w,h,"light"));
 assert.equal(segment(make(true),w,h,"dark"),null);
 assert.equal(segment(make(true),w,h,"light"),null);
});

test("OCR locations use verified raster dimensions, content digest and pixel polygons",()=>{
 const a=main.indexOf("function mapOCRRegions("),b=main.indexOf("function confirmTextRegions(",a);
 const {mapOCRRegions,mergeOCRRegions}=new Function(main.slice(a,b)+";return {mapOCRRegions,mergeOCRRegions}")();
 const raster={width:1000,height:500,sha256:"a".repeat(64)};
 const data={text_vision_version:1,coordinate_space:"current_raster_xy_pixels",...raster,regions:[{box_px:[100,100,800,250],polygon_px:[[100,100],[799,100],[799,249],[100,249]],det_score:.92}]};
 const mapped=mapOCRRegions(data,[4200,0,5800,5800],raster);
 assert.deepEqual(Array.from(mapped[0]),[4780,1160,8840,2900]);
 assert.equal(mapped[0].polygon.length,4);
 assert.throws(()=>mapOCRRegions({...data,width:2000},[0,0,10000,10000],raster));
 assert.throws(()=>mapOCRRegions({...data,sha256:"wrong"},[0,0,10000,10000],raster));
 assert.throws(()=>mapOCRRegions({...data,regions:[{...data.regions[0],polygon_px:[[10,10],[900,100],[800,250],[100,250]]}]},[0,0,10000,10000],raster));
 assert.equal(mergeOCRRegions([[100,100,1000,1000],[105,105,995,995],[3000,3000,4000,4000]]).length,2);
 assert.ok(main.includes('OCR — области текста'));
 assert.ok(worker.includes('path === "/api/text-vision"'));
 assert.ok(worker.includes('requireOCR && health.text_vision_version!==1'));
});

test("coverage scan retains complete lines and has no spatial gaps",()=>{
 const a=main.indexOf("function mapOCRRegions("),b=main.indexOf("function confirmTextRegions(",a);
 const {mergeOCRRegions,groupOCRLines,ocrScanCrops,ocrRecoveryCrops,expandOCRLine}=new Function(main.slice(a,b)+";return {mergeOCRRegions,groupOCRLines,ocrScanCrops,ocrRecoveryCrops,expandOCRLine}")();
 const merged=mergeOCRRegions([[100,100,600,300],[100,100,1600,300],[1500,100,2000,300]]);
 assert.equal(merged.length,2);
 const lines=groupOCRLines(merged,1);
 assert.equal(lines.length,1);assert.deepEqual(Array.from(lines[0]),[100,100,2000,300]);
 assert.equal(groupOCRLines([[100,100,600,300],[100,500,600,700]],1).length,2);
 const crops=ocrScanCrops();assert.equal(crops.length,17);
 for(let y=0;y<10000;y+=250)for(let x=0;x<10000;x+=250)
  assert.ok(crops.slice(8).some(c=>x>=c[0]&&y>=c[1]&&x<c[0]+c[2]&&y<c[1]+c[3]));
 const rec=ocrRecoveryCrops(lines,1);assert.equal(rec.length,1);
 assert.ok(rec[0][0]+rec[0][2]>2000);
 assert.ok(expandOCRLine(lines[0],1)[2]>2000);
 assert.ok(main.includes('invalid+=missing'));
 assert.ok(main.includes('purpose","text_coverage_review"'));
 assert.ok(worker.includes('purpose==="text_coverage_review"'));
 assert.ok(worker.includes('consumeTextVisionBudget(env, session.id)'));
 assert.ok(worker.includes('if(current>=56)'));
});
test("thin antialiased glyph strokes recover connected faint edges without painting background",()=>{
 const a=main.indexOf("function segmentTextPixels("),b=main.indexOf("async function encodeTextMasks(",a);
 const seg=new Function(main.slice(a,b)+";return segmentTextPixels")();
 const w=240,h=60,rgba=new Uint8ClampedArray(w*h*4);
 for(let y=0;y<h;y++)for(let x=0;x<w;x++){
  const d=x%25;let g=220;
  if(y>=15&&y<45&&x>20&&x<220){if(d===7||d===8)g=35;else if(d===6||d===9)g=165;}
  rgba.set([g,g,g,255],(y*w+x)*4);
 }
 const m=seg(rgba,w,h,"dark");assert.ok(m);
 const on=(x,y)=>Boolean(m.bits[(y*w+x)>>3]&(128>>((y*w+x)&7)));
 assert.equal(on(32,30),true);assert.equal(on(31,30),true);assert.equal(on(20,5),false);
});

test("grouped OCR geometry never authorizes background between detector polygons",()=>{
 const a=main.indexOf("function mapOCRRegions("),b=main.indexOf("function confirmTextRegions(",a);
 const {groupOCRLines,ocrPolygons,ocrPolygonSupport,ocrMissingDetailCrops}=new Function(main.slice(a,b)+";return {groupOCRLines,ocrPolygons,ocrPolygonSupport,ocrMissingDetailCrops}")();
 const q=groupOCRLines([[100,100,500,300],[600,100,1000,300]],1);
 assert.equal(q.length,1);assert.equal(ocrPolygons(q[0]).length,2);
 const w=120,h=60,st=ocrPolygonSupport(ocrPolygons(q[0]),[0,0,1200,600],w,h);
 assert.equal(st[20*w+20],1);assert.equal(st[20*w+55],0);assert.equal(st[20*w+80],1);assert.equal(st[42*w+45],0);
 const detail=ocrMissingDetailCrops([[0,0,5800,5800],[4200,4200,10000,10000]]);
 assert.equal(detail.length,8);
 assert.ok(detail.every(c=>c[0]>=0&&c[1]>=0&&c[0]+c[2]<=10000&&c[1]+c[3]<=10000));
 assert.ok(main.includes('segment(chosen,b.polarity||"mixed",polygons)'));
 assert.ok(main.includes('detailPlan=ocrMissingDetailCrops([...coverageFailures,...maskFailures])'));
});
test("polygon-supported glyphs reject a long structural band and outside background",()=>{
 const a=main.indexOf("function segmentTextPixels("),b=main.indexOf("async function encodeTextMasks(",a);
 const seg=new Function(main.slice(a,b)+";return segmentTextPixels")();
 const w=360,h=60,rgba=new Uint8ClampedArray(w*h*4),support=new Uint8Array(w*h);
 for(let y=0;y<h;y++)for(let x=0;x<w;x++){
  const letter=x>20&&x<330&&y>=10&&y<39&&((x%32)>=9&&(x%32)<=12||y===11&&x%32>=9&&x%32<=23);
  const beam=y>=40&&y<48&&x>=15&&x<345;
  let g=letter||beam?25:220;
  rgba.set([g,g,g,255],(y*w+x)*4);
  if(x>=10&&x<350&&y>=5&&y<50)support[y*w+x]=1;
 }
 const m=seg(rgba,w,h,"dark",support);assert.ok(m);
 const on=(x,y)=>Boolean(m.bits[(y*w+x)>>3]&(128>>((y*w+x)&7)));
 assert.equal(on(42,25),true);assert.equal(on(180,43),false);assert.equal(on(4,43),false);
});

test("sign brush is an editable hint, preserves artwork strokes and cannot authorize flat background",()=>{
 const a=main.indexOf("function segmentTextPixels("),b=main.indexOf("async function encodeTextMasks(",a);
 const segment=new Function(main.slice(a,b)+";return segmentTextPixels")();
 const w=360,h=60,rgba=new Uint8ClampedArray(w*h*4),support=new Uint8Array(w*h);
 for(let y=0;y<h;y++)for(let x=0;x<w;x++){
  const artwork=y>=28&&y<33&&x>=20&&x<340;
  rgba.set([artwork?25:220,artwork?25:220,artwork?25:220,255],(y*w+x)*4);
  if(x>=15&&x<345&&y>=22&&y<39)support[y*w+x]=1;
 }
 assert.equal(segment(rgba,w,h,"dark",support),null);
 const m=segment(rgba,w,h,"dark",support,true);assert.ok(m);
 const on=(x,y)=>Boolean(m.bits[(y*w+x)>>3]&(128>>((y*w+x)&7)));
 assert.equal(on(180,30),true);assert.equal(on(180,10),false);
 assert.equal(segment(new Uint8ClampedArray(w*h*4).fill(255),w,h,"mixed",support,true),null);
 const x=main.indexOf("function ocrArea("),y=main.indexOf("function confirmTextRegions(",x);
 const {signStrokeBounds,signHintRegions,signEraseMask}=new Function(main.slice(x,y)+";return {signStrokeBounds,signHintRegions,signEraseMask}")();
 const add={kind:"add",rx:100,ry:200,points:[[50,100],[500,600]]};
 assert.deepEqual(signStrokeBounds(add),[0,0,600,800]);
 assert.deepEqual(signHintRegions([add,{kind:"add",rx:100,ry:100,points:[[550,700],[750,900]]},{kind:"erase",rx:10,ry:10,points:[[9999,9999]]}]),[[0,0,850,1000]]);
 const e=new Uint8Array(w*h);e[30*w+180]=1;
 const edited=signEraseMask({...m,reviewed:true},e);
 assert.ok(edited);assert.equal(edited.reviewed,false);assert.equal(Boolean(edited.bits[(30*w+180)>>3]&(128>>((30*w+180)&7))),false);assert.equal(on(180,30),true);
 assert.equal(signEraseMask(m,new Uint8Array(w*h).fill(1)),null);
 assert.ok(main.includes('segmentTextPixels(ctx.getImageData(0,0,w,h).data,w,h,"mixed",support,true)'));
 assert.ok(main.includes('omit[k]|=replace[k]'));
 assert.ok(main.includes('await reviewMasks(session,true)'));
 assert.ok(main.includes('await reviewCoverage(session,1)'));
 assert.ok(main.includes('const warning=!scanComplete||invalid>0||masks.some(m=>!m?.reviewed)'));
 assert.ok(main.includes('brushLayer.setPointerCapture(e.pointerId)'));
 assert.ok(worker.includes('stars, brand waves'));
 assert.ok(worker.includes('signReview?40:20'));
});

test("SIGN LOCK allows explicit human acceptance, stop, close and per-run skip",()=>{
 const a=main.indexOf("function confirmTextRegions(item)"),b=main.indexOf("function renderLocks()",a),d=main.slice(a,b);
 assert.ok(d.includes('button(header,"Закрыть ×",()=>finish(null))'));
 assert.ok(d.includes('button(footer,"Пропустить защиту"'));
 assert.ok(d.includes('stopRequested=true;controller?.abort()'));
 assert.ok(d.includes('setEditMode("add");paint()'));
 assert.ok(d.includes('const warning=!scanComplete||invalid>0||masks.some(m=>!m?.reviewed)'));
 assert.ok(d.includes('if(warning&&!window.confirm('));
 assert.ok(d.includes('pairs.map(x=>x.m)'));
 assert.ok(!d.includes('return await scan()'));
 assert.ok(d.includes('buildMasks(merged,aspect);paint()'));
 assert.ok(d.includes('position:sticky;bottom:0'));
 assert.ok(main.includes('skipSignLock?{...locks,text_signage:"soft"}:locks'));
 assert.ok(main.includes('if(skipSignLock&&!window.confirm('));
 assert.ok(main.includes('form.append("text_lock_policy","strict-v1")'));
 assert.ok(worker.includes('text_regions_confirmation_required'));
});

test("new SOURCE upload resets active buffer and gates old artistic handoffs",()=>{
 const ui=readFileSync("site/unified-workflow.js","utf8");
 const reset=tech.slice(tech.indexOf("function clearIntakeBuffer(){"),tech.indexOf("function updatePhotoParameters(){"));
 for(const token of ['intakeId=""','clearInterval(intakePoll)','intakeState=null','resetCanvasFill()','intakeSplitViewer.reset()','URL.revokeObjectURL(intakePreviewURL)','localStorage.removeItem(lastJobStore)','MG4K_TECH_NEW_SOURCE'])assert.ok(reset.includes(token),token);
 assert.doesNotMatch(reset,/localStorage\.removeItem\(jobAccessStore\)|\/api\/.*delete/);
 assert.match(tech,/beginNewSource\(\);sourceUploadBusy=true/);
 assert.match(tech,/upload\(\)\.catch\(err=>\{e\("upload-result"\)/);
 assert.match(ui,/sourceEpoch\+\+;activeTechId=""/);
 assert.match(ui,/const isCurrent=\(\)=>epoch===sourceEpoch&&id===activeTechId/);
 assert.match(ui,/if\(!isCurrent\(\)\)return;\s*window\.MG4KImportEditorial/);
 assert.match(main,/MG4KStudioSourceAllowed\?\.\(currentSourceItem\(\)\?\.editorialImport\?\.jobId\)/);
});

test("Studio mirrors source state only for the active job",()=>{const ui=readFileSync("site/unified-workflow.js","utf8");assert.match(ui,/MG4K_SOURCE_STATE/);assert.match(ui,/id!==activeTechId\)return/);assert.match(ui,/indeterminate:d.indeterminate===true/);});

test("Studio and TECH open a fresh source, never silently restore the last task",()=>{
 const ui=readFileSync("site/unified-workflow.js","utf8");
 const startup=tech.slice(tech.lastIndexOf('const hash=new URLSearchParams(location.hash.slice(1));'));
 assert.doesNotMatch(tech,/recentAuthorizedJob\(/);
 assert.doesNotMatch(tech,/location\.hash="intake="/);
 assert.match(startup,/activateIntake\(importedId\)/);
 assert.match(startup,/history\.replaceState\(null,"",location\.pathname\+location\.search\);\s*activateIntake/);
 assert.doesNotMatch(tech,/id="source-restore-previous"/);
 assert.doesNotMatch(startup,/activateIntake\(findPreviousAuthorizedJob\(\)\)/);
 assert.match(startup,/clearIntakeBuffer\(\);renderSourceUI\(\)/);
 assert.doesNotMatch(startup,/removeItem\(jobAccessStore\)/);
 assert.doesNotMatch(ui,/previous\?\.stage|sessionStorage\.getItem\(KEY\)/);
 assert.match(main,/const restored=!STUDIO_PATH&&await restoreSessionHistory\(\)/);
 assert.match(main,/if\(STUDIO_PATH\)location\.reload\(\);else restoreSessionHistory\(\)/);
});
