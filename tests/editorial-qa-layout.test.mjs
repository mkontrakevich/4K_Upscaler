import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { Script } from "node:vm";

const html=readFileSync("site/editorial-photo.html","utf8");
const between=(a,b)=>html.slice(html.indexOf(a),html.indexOf(b));
const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(x=>x[1]);

test("current user flow is primary and archival diagnostics stay collapsed",()=>{
  const layout=html.indexOf('class="grid editorial-layout"');
  const primary=html.indexOf('class="stack workspace-primary"');
  const qa=html.indexOf('class="panel qa-panel"');
  const archive=html.indexOf('id="legacy-archive"');
  const archiveMaster=html.indexOf('Technical Master V10 · NO HDR · DSC09818');
  const sidebar=html.indexOf('class="stack workspace-rail"');
  assert.ok(layout>=0 && primary>layout && qa>primary && archive>qa);
  assert.ok(archiveMaster>archive);
  assert.ok(sidebar>layout&&sidebar<primary);
  assert.match(html,/grid-template-areas:"primary rail"/);
  assert.match(html,/\.workspace-primary\{grid-area:primary/);
  assert.match(html,/\.workspace-rail\{grid-area:rail/);
  assert.match(html,/<details class="archive-bundle diagnostics-archive" id="legacy-archive">/);
  assert.doesNotMatch(html,/<details class="archive-bundle diagnostics-archive" id="legacy-archive" open/);
  assert.match(html,/id="yandex-url"/);
  assert.match(html,/id="yandex-open"/);
  assert.match(html,/id="yandex-files"/);
  assert.match(html,/id="yandex-import"/);
  assert.match(html,/Создать TECH MASTER/);
  assert.match(html,/\.intake-technical-id,.intake-technical-stage\{display:none\}/);
  assert.ok(html.indexOf('id="intake-preview-frame"')<archive);
});
test("primary QA shows source integrity proof separately from visual acceptance",()=>{
  for(const id of ["intake-id","intake-status","intake-preview-frame","intake-image-workspace",
    "intake-source-verification","intake-source-sha","intake-source-raster","intake-source-dimensions",
    "intake-source-geometry","intake-source-visual-status","intake-source-visual-note",
    "intake-approve","intake-reject","intake-download","intake-handoff","intake-visual-checks",
    "intake-rework-form","intake-revision-panel","intake-comparison"])
    assert.ok(ids.includes(id),"missing "+id);
  assert.equal(ids.length,new Set(ids).size,"Duplicate element IDs");
  assert.doesNotMatch(html,/intake-show-source|toggleSourceComparison|Показать два кадра рядом/);
  assert.ok(html.includes('fetch(base+"/job/source?job="'));
  assert.match(html,/id="intake-preview-native"/);
  assert.match(html,/id="intake-split-source-native"/);
  assert.ok(html.includes('function updateSourceVerification(data)'));
  assert.match(html,/Проверка исходника/);
  assert.match(html,/Автоматическая коррекция объектива/);
  assert.match(html,/id="intake-check-geometry"/);
  assert.match(html,/id="intake-check-materials"/);
  assert.match(html,/id="intake-rework-note"/);
});
test("responsive desktop/tablet/mobile and genuine empty state",()=>{
  assert.match(html,/@media\(max-width:800px\)\{\.grid\.editorial-layout\{grid-template-columns:minmax\(0,1fr\);grid-template-areas:"rail" "primary"\}\}/);
  assert.match(html,/@media\(max-width:600px\)\{\.qa-image-workspace\.is-compare\{grid-template-columns:1fr\}/);
  assert.match(html,/\[hidden\]\{display:none!important\}/);
  assert.match(html,/id="intake-progress"[^>]*value="0" hidden/);
  assert.match(html,/id="intake-empty"/);
  assert.match(html,/bar\.value=0;bar\.hidden=true;/);
  assert.doesNotMatch(html,/if\(recent\)activateIntake\(recent\)/);
  assert.doesNotMatch(html,/id="source-restore-previous"/);
});
test("inline page script compiles without requiring browser side effects",()=>{
 const scripts=[...html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/gi)].map(x=>x[1]);
 assert.ok(scripts.length);
 scripts.forEach(s=>new Script(s));
});


test("auto geometry summary is compact, truthful, and old jobs are not silently marked corrected",()=>{
  assert.ok(html.includes('id="intake-auto-geometry-status"'));
  assert.ok(html.includes('data.automatic_geometry_analysis'));
  assert.ok(html.includes('Исправление не выполнялось'),"explicit no-correction status required");
  assert.ok(html.includes('Автовыравнивание выполнено'),"real correction status required");
  assert.ok(html.includes('Создать TECH MASTER'),"one-click technical correction must be discoverable");
  assert.ok(html.includes('Автоанализ геометрии ещё не выполнялся'));
  assert.ok(html.indexOf('id="intake-auto-geometry-status"')<html.indexOf('id="intake-source-verification"'));
});

test("Yandex thumbnail gallery preserves original identity and labels unambiguous RAW/JPEG pairs",()=>{
 const source=readFileSync("src/editorial_photo.js","utf8");
 assert.ok(source.includes('preview_size:"M",preview_crop:"false"'));
 assert.ok(source.includes('_embedded.items.preview'));
 const functions=source.slice(source.indexOf("function safeYandexPreview("),source.indexOf("async function object("));
 const {safeYandexPreview,withYandexPreviews}=new Script(functions+"\n;({safeYandexPreview,withYandexPreviews})").runInNewContext({URL,RAW_EXTENSIONS:new Set(["arw"])});
 const preview="https://downloader.disk.yandex.ru/preview/example";
 assert.equal(safeYandexPreview(preview),preview);
 assert.equal(safeYandexPreview("https://yandex.ru.example.org/preview"),null);
 assert.equal(safeYandexPreview("javascript:alert(1)"),null);
 const raw={type:"file",ext:"arw",path:"/folder/DSC09810.ARW",name:"DSC09810.ARW",sha256:"a".repeat(64),preview_url:null};
 const jpg={type:"file",ext:"jpg",path:"/folder/DSC09810.JPG",preview_url:preview};
 const other={...jpg,path:"/other/DSC09810.JPG"};
 const pairs=withYandexPreviews([raw,jpg,other]);
 assert.equal(pairs[0].paired_preview_url,preview);
 assert.equal(pairs[0].path,raw.path);
 assert.equal(pairs[0].sha256,raw.sha256);
 assert.equal(withYandexPreviews([raw,other])[0].paired_preview_url,null);
 assert.equal(withYandexPreviews([raw,jpg,{...jpg,ext:"jpeg",path:"/folder/DSC09810.jpeg",preview_url:null}])[0].paired_preview_url,null);
 assert.ok(html.includes('img.loading="lazy"'));
 assert.ok(html.includes('Парный JPG'));
 assert.ok(html.includes('object-fit:contain'));
 assert.ok(html.includes('const selection=yandexSelected.path,url=yandexPublicUrl;'));
 assert.ok(html.includes('body:JSON.stringify({url,path:selection})'));
 assert.ok(html.includes('Превью недоступно'));
});

test("rework displays one revision-aware server progress bar, including unmeasured submission",()=>{
 const code=html.slice(html.indexOf("function renderTechnicalProgress("),html.indexOf("function setIntake(data)"));
 const nodes=new Map();
 const e=id=>{if(!nodes.has(id))nodes.set(id,{hidden:true,value:0,textContent:"",removeAttribute(name){if(name==="value")delete this.value;}});return nodes.get(id)};
 const run=new Script("let reworkSubmitting=false;"+code+";({renderTechnicalProgress,setSubmitting:x=>reworkSubmitting=x})").runInNewContext({e,studioEmbedded:false});
 run.setSubmitting(true);run.renderTechnicalProgress({revision_num:1,status:"AWAITING_HUMAN_QA",technical_master_ready:true,progress:100});
 assert.equal(e("intake-progress").hidden,false);
 assert.equal(e("intake-live-percent").textContent,"");
 assert.match(e("intake-live-action").textContent,/V2/);
 run.setSubmitting(false);run.renderTechnicalProgress({revision_num:2,status:"PROCESSING",stage:"geometry_correction",progress:55});
 assert.equal(e("intake-progress").value,55);
 assert.equal(e("intake-live-percent").textContent,"55%");
 run.renderTechnicalProgress({revision_num:2,status:"TECHNICAL_QA_PENDING",progress:100});
 assert.equal(e("intake-progress").value,99);
 run.renderTechnicalProgress({revision_num:2,status:"HOLD"});
 assert.equal(e("intake-progress").hidden,true);
 assert.match(e("intake-live-action").textContent,/Остановлено/);
 run.renderTechnicalProgress({revision_num:2,status:"AWAITING_HUMAN_QA",technical_master_ready:true,progress:100});
 assert.equal(e("intake-progress").value,100);
 assert.match(e("intake-live-action").textContent,/требуется приёмка/);
});

test("expired upload session renews and retries only a definitive authorization rejection",async()=>{
 const code=between("let sessionStarting=null;","async function health()");
 const storage=new Map([["session",JSON.stringify({id:"old",token:"old",expiresAt:0})]]);
 let starts=0;
 const api=new Script("let session=null;"+code+";({sessionStart,withUploadSession})").runInNewContext({sessionStore:"session",sessionStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},fetch:async()=>({ok:true,json:async()=>({id:"fresh"+(++starts),token:"test",ttl_seconds:600})})});
 const ids=[];const rejected={status:403,clone:()=>({json:async()=>({error:"session_required"})})};
 const good={status:201};
 assert.equal(await api.withUploadSession(async s=>{ids.push(s.id);return ids.length===1?rejected:good}),good);
 assert.deepEqual(ids,["fresh1","fresh2"]);
 let attempts=0;const limit={status:429};
 assert.equal(await api.withUploadSession(async()=>{attempts++;return limit}),limit);
 assert.equal(attempts,1);assert.equal(starts,2);
 attempts=0;assert.equal(await api.withUploadSession(async()=>{attempts++;return rejected}),rejected);assert.equal(attempts,2);
});

test("source upload capacity and quota messages preserve the existing hourly guard",()=>{
 const server=readFileSync("src/editorial_photo.js","utf8");
 assert.match(server,/const MAX_UPLOADS_PER_SESSION=5;/);
 assert.equal((server.match(/if\(usage>=MAX_UPLOADS_PER_SESSION\)return uploadSessionLimit\(\);/g)||[]).length,3);
 assert.match(server,/Number\(ipCount\|\|0\)>=5\|\|Number\(globalCount\|\|0\)>=30/);
 const fn=new Script(between("function sourceUploadError(","async function withUploadSession(")+";sourceUploadError").runInNewContext({});
 assert.match(fn({error:"upload_session_limit",limit:5}),/5/);
 assert.match(fn({error:"editorial_upload_hourly_limit"}),/часовой лимит/);
});

test("source UX separates upload, confirmed storage, readiness, and recoverable errors",()=>{
 const code=between("let sourceUI=","function getIntakeSplitViewer()");
 const nodes=new Map();const e=id=>{if(!nodes.has(id))nodes.set(id,{dataset:{},hidden:false});return nodes.get(id)};
 const run=new Script('let intakeId="",intakeStagePreviewFor="",sourceUploadBusy=false,intakeBusy=false;'+code.slice(0,code.indexOf('let yandexPublicUrl='))+';({setSourceUI,syncSourceUI,setJob:(id,preview)=>{intakeId=id;intakeStagePreviewFor=preview}})').runInNewContext({e,studioEmbedded:false});
 run.setSourceUI("uploading",{filename:"photo.jpg",kind:"local"});assert.equal(e("source-state-title").textContent,"Загружаем фотографию");assert.equal(e("intake-status-row").hidden,true);assert.equal(e("source-state-progress").hidden,true); // local upload has the dedicated byte progress bar
 run.setSourceUI("uploading",{filename:"photo.jpg",kind:"yandex"});assert.equal(e("source-state-progress").hidden,false);
 run.setSourceUI("error",{error:"Сервер отклонил загрузку"});assert.equal(e("source-state-title").textContent,"Фото не загружено");assert.equal(e("source-state-retry").hidden,false);
 run.setJob("job","");run.syncSourceUI({job_id:"job",status:"AWAITING_TECH_PROCESSING",can_start_processing:true});assert.equal(e("source-state-title").textContent,"Фото загружено");
 run.setJob("job","job");run.syncSourceUI({job_id:"job",status:"AWAITING_TECH_PROCESSING",can_start_processing:true});assert.equal(e("source-state-title").textContent,"Фото загружено. Можно начинать");assert.equal(e("source-state-progress").hidden,true);
 run.syncSourceUI({job_id:"job",status:"PROCESSING"});assert.equal(e("source-upload-state").hidden,true);assert.equal(e("intake-status-row").hidden,false);
 assert.match(html,/id="source-state-progress"[^>]+hidden/);assert.match(html,/if\(image.decode\)await image.decode\(\)/);
});

test("source screen hides future QA and does not race concurrent preview requests",()=>{
 assert.match(html,/id="intake-qa-actions" hidden/);
 // Single-action dock replaced legacy QA buttons. Assert the legacy row stays
 // hidden AND that the visible dock derives from the active job, not stale QA.
 assert.match(html,/e\("intake-qa-actions"\).hidden=true/);
 const target=between("function simpleReviewTarget(data){","function renderSimpleReview(data){");
 const run=new Script(target+";simpleReviewTarget").runInNewContext({intakeId:"job",liveStageDisplayed:null,intakeStagePreviewFor:"job",intakePreviewReady:false});
 assert.equal(run({job_id:"stale",can_approve:true}),null);
 assert.equal(run({job_id:"job",can_start_processing:true}),null);
 assert.equal(run({job_id:"job",technical_master_ready:true,can_approve:true}),null); // no decoded preview
 assert.match(html,/panel.hidden=!target;panel.dataset.kind=target\?\.kind/);
 assert.match(html,/if\(sourcePreviewRequest\?\.id===id\)return sourcePreviewRequest.promise/);
 assert.match(html,/if\(sourcePreviewRequest===request\)sourcePreviewRequest=null/);
 assert.match(html,/AWAITING_TECH_PROCESSING:"Исходник сохранён"/);
 assert.match(html,/intakeState=null;updateIntakeActions\(\);setSourceUI\("confirmation_error"\)/);
});

test("geometry HOLD explains blocked approval and provides an eligible next action",()=>{
 const code=between("function geometryHoldPresentation(data){","function updateIntakeActions(){");
 const nodes=new Map();const e=id=>{if(!nodes.has(id))nodes.set(id,{hidden:false,checked:true,disabled:false});return nodes.get(id)};
 const api=new Script(code+";({geometryHoldPresentation,renderGeometryHold})").runInNewContext({e,intakeBusy:false});
 api.renderGeometryHold({geometry_hold:true,geometry_hold_reason:"FRONTAL_AXES_UNCONFIRMED",can_geometry_rework:true,frontal_rework_available:true});
 assert.equal(e("intake-geometry-hold").hidden,false);
 assert.match(e("intake-geometry-hold-reason").textContent,/главной плоскости/);
 assert.equal(e("intake-hold-retry").hidden,false);assert.equal(e("intake-hold-retry").disabled,false);
 assert.equal(e("intake-check-geometry").checked,false);assert.equal(e("intake-check-geometry").disabled,true);
 api.renderGeometryHold({geometry_hold:true,can_geometry_rework:true,can_auto_geometry_reprocess:true});
 assert.equal(e("intake-hold-front").hidden,true);
 api.renderGeometryHold({geometry_hold:true});assert.equal(e("intake-hold-unavailable").hidden,false);
 api.renderGeometryHold({geometry_hold:false,can_approve:true});assert.equal(e("intake-geometry-hold").hidden,true);assert.equal(e("intake-check-geometry").disabled,false);
 assert.match(html,/id="intake-approve" disabled type="button">Утвердить геометрию/);
 assert.match(html,/e\("intake-canvas-start"\).hidden=!c&&data.geometry_hold===true&&!data.canvas_geometry_warning/);
});


test("scene UX displays the hypothesis and offers a non-provider fallback",()=>{
 const code=between("const SCENE_TYPE_NAMES=","async function requestSceneIntelligence(){");
 const nodes=new Map();const e=id=>{if(!nodes.has(id))nodes.set(id,{hidden:false,disabled:false,parentElement:null,classList:{toggle(){}},append(child){child.parentElement=this;}});return nodes.get(id)};
 const run=new Script(code+";renderSceneIntelligence").runInNewContext({e,sceneAnalysisBusy:false,intakeBusy:false,intakeStagePreviewFor:"job"});
 const d={job_id:"job",can_start_processing:true,scene_vision_available:true};
 run(d);assert.equal(e("intake-scene-intelligence").parentElement,e("tech-legacy-controls"));assert.equal(e("intake-scene-analyze").hidden,false);assert.equal(e("intake-process").textContent,"Коррекция без ИИ");
 run({...d,scene_intelligence:{status:"PENDING"}});assert.equal(e("intake-process").disabled,true);
 run({...d,scene_intelligence:{status:"READY",scene:{type:"PSEUDO_FRONTAL",subject:"Фасад",reason:"Малая боковая перспектива"}}});
 assert.equal(e("intake-scene-title").textContent,"Тип кадра определён");assert.match(e("intake-scene-result").textContent,/Почти фронтальный/);assert.equal(e("intake-scene-analyze").hidden,true);
 run({...d,scene_intelligence:{status:"HOLD"}});assert.match(e("intake-scene-detail").textContent,/без ИИ/);
 assert.match(html,/paid_confirmed:true/);assert.match(html,/передаст фотографию сервису OpenRouter/);
});

test("first screen has static top navigation and no duplicate or history controls",()=>{
 assert.match(html,/<main>\s*<nav id="tech-workflow-nav"[\s\S]*?<\/nav>\s*<h1>/);
 assert.doesNotMatch(html,/Восстановить предыдущую задачу|Или выбрать файл на компьютере|ТЕКУЩАЯ ФОТОГРАФИЯ/);
 assert.match(html,/panel.hidden=phase==="later"\|\|phase==="idle"/);
 assert.match(html,/top.append\(e\("intake-phase-strip"\)\)/);
});

test("failed technical proof is translated without claiming a verified result",()=>{
 const code=between("function technicalFailureMessage(error){","let experienceFor=");
 const explain=new Script(code+";technicalFailureMessage").runInNewContext({});
 assert.match(explain("technical_QA_proof_HOLD:PERSPECTIVE_PROOF"),/перспективы/);
 assert.match(explain("technical_QA_proof_HOLD:TIFF_READBACK"),/TIFF/);
 assert.match(explain("technical_QA_proof_HOLD"),/не записан/);
 assert.equal(explain(null),"");
 assert.doesNotMatch(explain("unrecognized_internal_code"),/unrecognized_internal_code/);
 assert.match(html,/id="intake-failure-panel"[^>]+hidden/);
 assert.match(html,/id="intake-technical-error"[^>]+hidden/);
 assert.match(html,/error:data.error\?technicalFailureMessage\(data.error\):null/);
 const worker=readFileSync("src/editorial_tech_workflow.js","utf8");
 const tags=[...worker.matchAll(/throw Error\("technical_QA_proof_HOLD:([A-Z_]+)"\)/g)].map(m=>m[1]);
 assert.equal(tags.length,23);assert.equal(new Set(tags).size,23);assert.match(worker,/technical_QA_proof_HOLD:REVISION_PROOF:/);
 assert.ok(tags.includes("PERSPECTIVE_PROOF")&&tags.includes("ROLL_PROOF")&&tags.includes("SOURCE_LINEAGE"));
});

test("Canvas Fill overrides completed TECH progress and never reports ready before acceptance",()=>{
 const code=between("function renderTechnicalProgress(data){","function setIntake(data){");
 const nodes=new Map();const e=id=>{if(!nodes.has(id))nodes.set(id,{hidden:true,value:0,textContent:"",removeAttribute(name){if(name==="value")delete this.value;}});return nodes.get(id)};
 const messages=[];
 const run=new Script("let reworkSubmitting=false;"+code+";renderTechnicalProgress").runInNewContext({e,studioEmbedded:true,intakeId:"job",location:{origin:"https://example.test"},window:{parent:{postMessage:x=>messages.push(x)}}});
 const d={job_id:"job",status:"AWAITING_HUMAN_QA",technical_master_ready:true,progress:100,approval:{decision:"APPROVED"},canvas_fill_available:true};
 run({...d,canvas_fill:{active:true,stage:"generation",progress:25}});
 assert.equal(messages.at(-1).progress,25);assert.match(messages.at(-1).label,/Генерация окружения/);
 run({...d,canvas_fill:{active:false,can_review:true,progress:100}});
 assert.equal(messages.at(-1).progress,null);assert.match(messages.at(-1).label,/Проверьте заполнение/);
 run({...d,canvas_fill:{status:"FAILED"}});
 assert.equal(messages.at(-1).progress,null);assert.equal(messages.at(-1).indeterminate,false);
 run({...d,canvas_fill:{decision:"APPROVED",can_download:true}});
 assert.equal(messages.at(-1).progress,100);
 assert.match(html,/intake-destination-panel"\).hidden=data.can_download!==true\|\|/);
});

test("diagnostic report is available independently of technical acceptance",()=>{
 assert.match(html,/id="intake-download-diagnostics"/);
 assert.match(html,/base\+"\/job\/diagnostics\?job="/);
 assert.match(html,/data\.candidate_available/);
 const worker=readFileSync("src/editorial_tech_workflow.js","utf8");
 assert.ok(worker.indexOf("await archiveTechnicalCandidate(env,id,job,qa)")<worker.indexOf("technical_QA_proof_HOLD:JOB_LINEAGE"));
 assert.ok(worker.includes("![2,3].includes(ph?.policy_version)"));
});


test("completed but unresolved geometry uses a full progress bar and a separate warning",()=>{
 const code=between("function renderTechnicalProgress(data){","function setIntake(data){");
 const nodes=new Map();const e=id=>{if(!nodes.has(id))nodes.set(id,{hidden:false,value:0,textContent:"",dataset:{},removeAttribute(name){if(name==="value")delete this.value;}});return nodes.get(id)};
 const run=new Script("let reworkSubmitting=false;"+code+";renderTechnicalProgress").runInNewContext({e,studioEmbedded:false});
 run({status:"GEOMETRY_HOLD",technical_master_ready:true,geometry_hold:true,progress:100,draft_result:{revision:1},processing_summary:{quality:"GEOMETRY_REVIEW_REQUIRED"}});
 assert.equal(e("intake-progress").hidden,false);
 assert.equal(e("intake-progress").value,100);
 assert.equal(e("intake-live-percent").textContent,"100%");
 assert.equal(e("intake-progress").dataset.quality,"review");
 assert.match(e("intake-live-action").textContent,/геометрия не подтверждена/);
 assert.match(html,/id="intake-stage-report" hidden/);
 assert.match(html,/e\("intake-rework-action"\)\.hidden=data\.frontal_rework_available!==true/);
 assert.doesNotMatch(html,/\.qa-progress\{max-width:500px\}/);
});


test("geometry experience panel compares actual protected artifacts and does not approve the master",()=>{
 for(const id of ["intake-experience","intake-experience-reference","intake-experience-image","intake-experience-attempts","intake-experience-history","intake-experience-feedback-history","intake-experience-save"])assert.ok(ids.includes(id),id);
 assert.match(html,/base\+"\/job\/geometry-experience-preview\?job="/);
 assert.match(html,/base\+"\/job\/geometry-experience-feedback\?job="/);
 assert.match(html,/preview_sha256:a\.preview_sha256/);
 assert.match(html,/function clearIntakeBuffer\(\)\{\s*resetExperience\(\)/);
 assert.match(html,/local\.forEach\(URL\.revokeObjectURL\)/);
 assert.match(html,/Мастер не утверждён этой оценкой/);
});


test("four technical phases follow server stages, actual proof and separate acceptance",()=>{
 const code=between("function renderTechnicalProgress(data){","function setIntake(data){");
 const derive=new Script(code+";deriveTechPhases").runInNewContext({});
 const states=m=>Array.from(m.steps,s=>s.state);
 assert.deepEqual(states(derive({})),["pending","pending","pending","pending"]);
 assert.equal(derive({}).visible,false);
 assert.deepEqual(states(derive({job_id:"x",status:"PROCESSING",stage:"optics_correction"})),["active","pending","pending","pending"]);
 let m=derive({job_id:"x",status:"PROCESSING",stage:"geometry_retry_2"});
 assert.deepEqual(states(m),["review","review","active","pending"]);
 assert.equal(m.steps[2].status,"Попытка 3 из 3");
 assert.deepEqual(states(derive({job_id:"x",status:"PROCESSING",stage:"photometric_correction"})),["review","active","pending","pending"]);
 assert.deepEqual(states(derive({job_id:"x",status:"FAILED",stage:"geometry_correction"})),["review","review","hold","pending"]);
 assert.deepEqual(states(derive({job_id:"x",status:"PROCESSING",stage:"requested_correction",technical_correction:{requested:true,categories:["exposure"]}})),["pending","active","pending","pending"]);
 const rows=["optics","ca","vignette","verticals","perspective","exposure","color"].map(id=>({id,status:"APPLIED"}));
 const base={job_id:"x",status:"AWAITING_HUMAN_QA",technical_master_ready:true,canvas_fill_available:true,processing_summary:{rows}};
 m=derive(base);
 assert.deepEqual(states(m),["done","done","review","pending"]);
 assert.equal(m.steps[3].status,"После приёмки геометрии");
 m=derive({...base,geometry_hold:true,processing_summary:{rows,quality:"GEOMETRY_REVIEW_REQUIRED"}});
 assert.equal(m.steps[2].state,"hold");
 assert.match(m.note,/100% обработки не означает приёмку/);
 const confirmed={...base,approval:{decision:"APPROVED"}};
 assert.deepEqual(states(derive(confirmed)),["done","done","done","pending"]);
 m=derive({...confirmed,canvas_fill:{active:true,stage:"generation",progress:25}});
 assert.equal(m.steps[3].state,"active");assert.equal(m.scope,"canvas");
 assert.equal(derive({...confirmed,canvas_fill:{can_review:true}}).steps[3].state,"review");
 assert.equal(derive({...confirmed,canvas_fill:{status:"FAILED"}}).steps[3].state,"hold");
 assert.equal(derive({...confirmed,canvas_fill:{decision:"APPROVED",can_download:true}}).steps[3].state,"done");
 assert.equal(derive({...confirmed,canvas_fill_available:false,processing_summary:{rows:[...rows,{id:"canvas",status:"NOT_APPLICABLE"}]}}).steps[3].state,"skipped");
 assert.equal(derive({...confirmed,canvas_geometry_warning:true,canvas_fill:{decision:"APPROVED",can_download:true}}).steps[2].state,"hold");
 assert.deepEqual(states(derive(confirmed,true)),["pending","pending","pending","pending"]);
 const photoPreserved=rows.map(r=>["exposure","color"].includes(r.id)?{...r,status:"PRESERVED"}:r);
 assert.equal(derive({...base,processing_summary:{rows:photoPreserved}}).steps[1].state,"skipped");
});
test("phase strip is mirrored by Studio and not duplicated inside embedded page",()=>{
 const studio=readFileSync("site/unified-workflow.js","utf8");
 const css=readFileSync("site/studio.css","utf8");
 assert.match(html,/id="intake-phase-strip"/);
 assert.match(html,/label,progress,phaseModel,indeterminate:/);
 assert.match(studio,/phaseModel:d\.phaseModel\|\|null/);
 assert.match(studio,/renderPhases\(i<=1\?phaseModel:null\)/);
 assert.match(css,/\.mg4k-embedded #intake-phase-strip\{display:none!important\}/);
 assert.match(css,/#studio-progress\{flex:1 1 100%;width:100%/);
 assert.match(css,/prefers-reduced-motion:reduce/);
});


test("geometry overlay uses independent measured coordinates, stable candidate numbers and a real SVG hidden attribute",()=>{
 const code=between("function syncGuideVisibility(svg){","async function showExperienceCandidate(");
 const node=()=>({children:[],dataset:{},attrs:{},textContent:"",
   replaceChildren(){this.children=[]},append(x){this.children.push(x)},
   get childElementCount(){return this.children.length},
   setAttribute(k,v){this.attrs[k]=v},toggleAttribute(k,v){if(v)this.attrs[k]="";else delete this.attrs[k]},
   addEventListener(k,fn){this.listener=fn}});
 const nodes=new Map();const e=id=>{if(!nodes.has(id))nodes.set(id,node());return nodes.get(id)};
 const toggle=e("intake-guide-toggle");toggle.checked=true;
 const {drawGuideOverlay}=new Script(code+";({drawGuideOverlay})").runInNewContext({e,document:{createElementNS:()=>node()}});
 const registry=[{id:"a"},{id:"b"},{id:"c"}];
 const items=[{id:"b",redetected:true,xyxy_norm:[.25,.1,.26,.7],residual_deg:1.3},
 {id:"c",redetected:false,xyxy_norm:[.4,.1,.4,.7],residual_deg:0},
 {id:"a",redetected:true,xyxy_norm:[.1,.2,.1,.8],residual_deg:.1}];
 drawGuideOverlay("intake-guide-result",items,false,{line_norm:[0,.5,1,.5]},["a","b"],[],registry,"HOLD");
 const result=e("intake-guide-result");
 assert.equal(result.children.length,6);
 assert.equal(result.children[0].attrs.x1,"250");
 assert.equal(result.children[0].dataset.guide,"hold");
 assert.equal(result.children[1].textContent,"О2 1.30°");
 assert.equal(result.children[2].dataset.trackId,"a");
 assert.equal(result.children[4].dataset.guide,"horizon-hold");
 assert.match(result.children[5].textContent,/конфликт/);
 assert.equal("hidden" in result.attrs,false);
 toggle.checked=false;toggle.listener();assert.equal("hidden" in result.attrs,true);
 toggle.checked=true;toggle.listener();assert.equal("hidden" in result.attrs,false);
 drawGuideOverlay("intake-guide-source",[{id:"a",xyxy_norm:[.12,.2,.15,.8],before_deg:3}],true,{line_norm:[0,.4,1,.6]},["a"],[],registry,"INFERRED_ONLY");
 const source=e("intake-guide-source");
 assert.equal(source.children[0].attrs.x1,"120");
 assert.equal(source.children[1].textContent,"О1 3.00°");
 assert.equal(source.children[2].dataset.guide,"horizon-calculated");
 assert.match(source.children[3].textContent,/расчётный/);
 drawGuideOverlay("intake-guide-result",[],false,null,[],[],registry,"UNVERIFIED");
 assert.equal("hidden" in result.attrs,true);
});


test("comparison passes the same source registry and independent horizon status to output overlay",()=>{
 const show=between("async function showExperienceCandidate(","async function saveExperienceFeedback(");
 assert.match(show,/drawGuideOverlay\("intake-guide-result"[^\n]*a\.guide_registry\?\.guides\|\|\[\],a\.guide_output_qa\?\.horizon\?\.status\)/);
 assert.match(html,/#intake-experience-compare>label,#intake-guide-missing\{grid-column:1\/-1\}/);
 assert.match(html,/data-guide="horizon-unverified"/);
});



test("continuous progress motion follows actual processing rather than numerical percent",()=>{
 const code=between("function renderTechnicalProgress(data){","function setIntake(data){");
 const nodes=new Map();const e=id=>{if(!nodes.has(id))nodes.set(id,{hidden:false,value:0,textContent:"",dataset:{},removeAttribute(name){if(name==="value")delete this.value;}});return nodes.get(id)};
 const messages=[];
 const run=new Script("let reworkSubmitting=false;"+code+";({renderTechnicalProgress,setSubmitting:x=>reworkSubmitting=x})").runInNewContext({e,studioEmbedded:true,intakeId:"job",location:{origin:"https://example.test"},window:{parent:{postMessage:x=>messages.push(x)}}});
 const draw=data=>run.renderTechnicalProgress({job_id:"job",...data});
 for(const progress of [0,0,25,25,55,99]){
  draw({status:"PROCESSING",stage:"technical_dispatch",progress});
  assert.equal(e("intake-progress").dataset.motion,"active");
  assert.equal(e("intake-progress").value,progress);
  assert.equal(e("intake-live-percent").textContent,progress+"%");
  assert.equal(messages.at(-1).animated,true);
 }
 draw({status:"PROCESSING",stage:"geometry_analysis"});
 assert.equal(e("intake-progress").dataset.motion,"active");
 assert.equal(messages.at(-1).indeterminate,true);
 draw({status:"GEOMETRY_HOLD",technical_master_ready:true,geometry_hold:true,progress:100});
 assert.equal(e("intake-progress").dataset.motion,"idle");
 assert.equal(messages.at(-1).animated,false);
 draw({status:"FAILED"});assert.equal(e("intake-progress").dataset.motion,"idle");
 const base={status:"TECH_MASTER_APPROVED",technical_master_ready:true,approval:{decision:"APPROVED"},canvas_fill_available:true};
 draw(base);assert.equal(e("intake-progress").dataset.motion,"idle");
 draw({...base,canvas_fill:{active:true,stage:"generation",progress:0}});
 assert.equal(e("intake-progress").dataset.motion,"active");
 assert.equal(e("intake-live-percent").textContent,"0%");
 draw({...base,canvas_fill:{can_review:true}});
 assert.equal(e("intake-progress").dataset.motion,"idle");
 draw({...base,canvas_fill:{status:"FAILED"}});
 assert.equal(e("intake-progress").dataset.motion,"idle");
 run.setSubmitting(true);draw(base);assert.equal(e("intake-progress").dataset.motion,"active");
 const css=readFileSync("site/studio.css","utf8");
 const studio=readFileSync("site/unified-workflow.js","utf8");
 assert.match(css,/\[data-motion="active"\]/);
 assert.match(css,/animation:tech-progress-sweep 1\.8s linear infinite/);
 assert.match(css,/tech-progress-stripes/);
 assert.match(studio,/animated:d\.animated===true/);
 assert.match(studio,/meter\.dataset\.motion=/);
});

test("rejected real candidates are visible and operator acceptance is independent from TIFF approval",()=>{
 assert.match(html,/id="intake-candidate-accept"/);
 assert.match(html,/id="intake-candidate-rework" hidden/);
 assert.match(html,/id="intake-approved-rework"[^>]+hidden/);
 assert.match(html,/if\(diagnostic\)await showExperienceCandidate\(id,diagnostic\)/);
 assert.match(html,/sourceOnly\?\[0\]:referenceAvailable\?\[0,a.attempt_number\]:\[a.attempt_number\]/);
 assert.match(html,/job\/geometry-candidate-accept\?job=/);
 assert.match(html,/job\/accepted-rework\?job=/);
 assert.match(html,/e\("intake-experience"\)\.append\(e\("intake-experience-compare"\)\)/);
});


test("intermediate acceptance uses decoded current-job source and result in a draggable display split",()=>{
 assert.match(html,/id="live-split-frame"[^>]+data-split-ready="false"/);
 assert.match(html,/id="live-split-range"[^>]+value="50"/);
 assert.match(html,/clip-path:inset\(0 calc\(100% - var\(--live-split-cut\)\) 0 0\)/);
 assert.match(html,/await loadSourceStagePreview\(id\)/);
 assert.match(html,/const url=intakeSourceFor===id\?intakeSourceURL:null/);
 assert.match(html,/if\(intakeId!==id\|\|liveStageKey!==key\|\|liveSplitRequest!==key\)return/);
 assert.match(html,/setLiveSplit\(50\);showLiveSplit\(true\)/);
 assert.match(html,/intake-stage-accept"\)\.disabled=intakeBusy\|\|liveSplitReadyKey!==liveStageKey\|\|!liveSplitReadyKey/);
 assert.match(html,/liveSplitFrame.addEventListener\("pointermove"/);
 assert.match(html,/liveSplitReadyKey="";liveSplitRequest="";liveSplitPointer=null/);
});

test("live progress uses fixed popup outside layout and stable stage strip",()=>{
 assert.match(html,/#tech-progress-popup\{position:fixed/);
 assert.match(html,/document.body.append\(popup\)/);
 assert.match(html,/for\(const id of \["intake-status-row","intake-live-stage","intake-progress","local-upload-live"\]\)e\("tech-popup-content"\).append\(e\(id\)\)/);
 assert.match(html,/#tech-top-state #intake-phase-strip\[hidden\]\{visibility:hidden\}/);
 assert.match(html,/bar.dataset.motion==="active"&&!bar.hidden/);
 assert.match(html,/showProgressDispatch\("Запуск технической обработки"\)/);
 assert.match(html,/hideProgressDispatch\(\);intakeBusy=false/);
});


test("simple stage review uses one action pair and thin split",()=>{
 assert.match(html,/#live-split-divider\{width:1px;box-shadow:none\}/);
 assert.doesNotMatch(html,/id="live-split-divider"[^>]*><span>/);
 assert.match(html,/id="simple-accept"[^>]*>Принять</);
 assert.match(html,/id="simple-redo"[^>]*>Переделать</);
 assert.match(html,/function simpleReviewTarget\(data\)/);
 assert.match(html,/data.can_rework_stage\|\|data.can_retry_failed/);
 assert.match(html,/liveSplitReadyKey===liveStageKey/);
 assert.match(html,/canvas\?\.can_review&&canvasSplitReady\(\)/);
 assert.match(html,/target.kind==="stage"\|\|target.kind==="retry"/);
});

test("compact popup replaces duplicate upload status and preserves full width split slider",()=>{
 assert.match(html,/#tech-progress-popup\{display:grid;grid-template-columns:minmax\(0,1fr\) auto/);
 assert.match(html,/id="tech-popup-toggle"[^>]+>Свернуть</);
 assert.match(html,/popup.dataset.collapsed=String\(collapsed\)/);
 assert.match(html,/#tech-top-state .tech-phase small,#tech-top-state .tech-phase-note\{display:none!important\}/);
 assert.match(html,/#source-upload-state:is\(\[data-phase="uploading"\]/);
 assert.match(html,/id="live-split-controls"[^>]*><input id="live-split-range"/);
 assert.match(html,/if\(archive\)e\("intake-tech-details"\).append\(archive\)/);
});


test("diagnostics are collapsed below the uploaded photograph and reset with new source",()=>{
 assert.match(html,/<details class="qa-tech-details" id="intake-tech-details" hidden>/);
 assert.match(html,/photo.after\(e\("intake-tech-details"\)\)/);
 assert.match(html,/intakeStagePreviewFor=id;\s*e\("intake-tech-details"\).hidden=false/);
 assert.match(html,/function clearIntakeBuffer\(\)\{\s*resetExperience\(\);hideProgressDispatch\(\);\s*e\("intake-tech-details"\).hidden=true;e\("intake-tech-details"\).open=false/);
 assert.match(html,/body:has\(#intake-tech-details\[hidden\]\) #tech-control-panel:not\(:has/);
});


test("photo-first layout has one fixed bottom dock and reserves room for the image",()=>{
 assert.match(html,/dock.append\(navigation,progressSlot,rail\);document.body.append\(dock\)/);
 assert.match(html,/navigation.append\(e\("tech-workflow-nav"\),top\)/);
 assert.match(html,/progressSlot.append\(idle,popup\)/);
 assert.match(html,/#tech-control-dock\{position:fixed/);
 assert.match(html,/resize.observe\(dock\)/);
 assert.match(html,/padding-bottom:calc\(var\(--tech-dock-height\) \+ 18px\)/);
 assert.match(html,/grid-template-areas:"primary";gap:0/);
 assert.match(html,/#tech-dock-progress\{height:40px/);
 assert.match(html,/workspace-rail\{position:static;height:96px;max-height:96px/);
 assert.match(html,/photo.after\(e\("intake-tech-details"\)\)/);
});


test("integrity recovery has one explicit action and protocol stays outside task controls",()=>{
 const target=between("function simpleReviewTarget(data){","function renderSimpleReview(data){");
 const run=new Script(target+";simpleReviewTarget").runInNewContext({intakeId:"job"});
 assert.equal(run({job_id:"job",status:"QA_INTEGRITY_HOLD",can_recheck_integrity:true}).kind,"recheck");
 assert.match(html,/if\(target.kind==="recheck"\)return recheckIntegrity\(\)/);
 assert.match(html,/#intake-tech-details:not\(\[open\]\)\{display:none!important\}/);
 assert.match(html,/diagnosticsLink.href="#intake-tech-details"/);
 const producer=readFileSync("src/editorial_tech_workflow.js","utf8"),receiver=readFileSync("src/editorial_jobs.js","utf8");
 const begin='!["AUTO_VERTICAL_PERSPECTIVE_V1","GUIDE_CAMERA_ROTATION_V1"].includes(ap?.engine)',end='ap?.geometry_transform!=="AUTO_VERTICAL_PERSPECTIVE_CORRECTION"';
 const guard=s=>s.slice(s.indexOf(begin),s.indexOf(end,s.indexOf(begin)));
 assert.ok(guard(producer).length>3000);assert.equal(guard(receiver),guard(producer));
});


test("source actions stay visible and cloud browser opens as native dialog outside dock flow",()=>{
 assert.match(html,/cloudButton.textContent="По ссылке из облака"/);
 assert.match(html,/document.createElement\("dialog"\);yandex.id="dock-yandex"/);
 assert.match(html,/yandex.showModal\(\)/);
 assert.match(html,/if\(e\("dock-yandex"\).open\)e\("dock-yandex"\).close\(\)/);
 assert.match(html,/progressSlot.append\(messages\)/);
 assert.match(html,/\["intake-source-caption","intake-live-preview-caption","live-split-notice"/);
 assert.doesNotMatch(html,/replaceLink.id="tech-replace-file"/);
});


test("split comparison can update its notice after the notice moves to the dock",()=>{
 const split=readFileSync("site/editorial-split.js","utf8");
 assert.ok(split.includes('root.ownerDocument?.getElementById(prefix+"-notice")'));
 assert.match(html,/if\(!target\)\{panel.dataset.identity="";e\("simple-stage-notice"\).textContent="";return;\}/);
});


test("operational dock has intrinsic height and horizontal actions without nested scrolling",()=>{
 const css=between("/* Final dock layout:","</style><link rel=\"stylesheet\" href=\"/editorial-compare.css\">");
 assert.match(css,/#tech-control-dock\{height:auto;max-height:none;overflow:visible/);
 assert.match(css,/#tech-control-dock \.workspace-rail,#tech-control-dock #tech-control-panel,#tech-control-dock #tech-dock-progress,#tech-control-dock #tech-dock-messages\{height:auto;max-height:none;overflow:visible/);
 assert.match(css,/#simple-stage-actions:not\(\[hidden\]\)\{display:grid;grid-template-columns:minmax\(0,1fr\) minmax\(0,1fr\)/);
 assert.match(css,/grid-template-columns:minmax\(0,1fr\) minmax\(0,1\.35fr\)/);
 assert.match(css,/\[data-kind="next-canvas"\]:not\(\[hidden\]\)\{grid-template-columns:minmax\(0,1\.65fr\) minmax\(0,1fr\)/);
 assert.match(css,/:has\(#simple-redo\[hidden\]\) #simple-accept/);
 assert.doesNotMatch(css,/overflow(?:-y)?:auto/);
});


test("environment has one explicit build action, hidden legacy QA and fixed dock height",()=>{
 const target=between("function simpleReviewTarget(data){","function renderSimpleReview(data){");
 const run=new Script(target+";simpleReviewTarget").runInNewContext({intakeId:"job"});
 const job={job_id:"job",approval:{decision:"APPROVED"},can_canvas_fill:true,canvas_fill_available:true,can_rework_accepted_master:true};
 assert.equal(run(job).kind,"next-canvas");assert.equal(run(job).redo,false);
 assert.equal(run({...job,canvas_fill:{active:true}}),null);
 assert.match(html,/Построить окружение/);
 assert.match(html,/#tech-control-dock\{height:184px;max-height:none;overflow:visible/);
 assert.match(html,/#tech-control-dock :is\(#intake-visual-checks,#intake-qa-actions,#intake-canvas-fill,#intake-approved-rework\)\{display:none!important\}/);
 assert.match(html,/e\("intake-qa-actions"\).hidden=true/);
});


test("status does not participate in action-row geometry",()=>{
 assert.match(html,/progressSlot.append\(stageLabel\)/);
 assert.match(html,/grid-template-rows:28px minmax\(0,1fr\) 44px/);
 assert.match(html,/grid-template-rows:28px minmax\(0,1fr\) 94px/);
 assert.match(html,/#tech-control-dock \.workspace-rail\{grid-row:3;align-self:end/);
 assert.match(html,/#tech-control-dock #simple-stage-actions:not\(\[hidden\]\)\{grid-template-rows:44px/);
});


test("draft and legacy forms never participate in fixed dock geometry",()=>{
 assert.match(html,/const legacyIds=\["intake-draft-panel","intake-geometry-hold","intake-failure-panel"/);
 assert.match(html,/controls.append\(legacy\)/);assert.doesNotMatch(html,/tech-extra-actions|Дополнительные действия/);
 assert.match(html,/#tech-control-dock #tech-control-panel>:not\(#simple-stage-actions,\.raw-process-actions\)\{display:none!important\}/);
 assert.match(html,/#tech-control-dock>\.workspace-rail\{grid-row:3;grid-column:1;height:44px/);
 assert.match(html,/if\(target.kind==="geometry-hold"\)\{if\(accept\)return acceptCanvasWarning\(\)/);
});


test("failed environment run is a persistent explicit retry, not a new initial action",()=>{
 const target=between("function canvasFailureLabel(error){","function renderSimpleReview(data){");
 const run=new Script(target+";simpleReviewTarget").runInNewContext({intakeId:"job"});
 const d={job_id:"job",approval:{decision:"APPROVED"},can_canvas_fill:true,canvas_fill:{status:"HOLD",can_retry:true,error:"CANVAS_OBJECT_EXPANSION_LIMIT"}};
 assert.equal(run(d).kind,"canvas-retry");assert.match(run(d).label,/Остановлено/);
 assert.equal(run({...d,canvas_fill:{...d.canvas_fill,can_retry:false}}).accept,false);
});


test("export stays in the fixed action dock before and after transfer",()=>{
 const target=between("function simpleReviewTarget(data){","function renderSimpleReview(data){");
 const run=new Script(target+";simpleReviewTarget").runInNewContext({intakeId:"job"});
 const d={job_id:"job",approval:{decision:"APPROVED"},can_handoff:true,can_download:true,canvas_fill:{decision:"APPROVED",can_download:true}};
 assert.equal(run(d).kind,"next-handoff");assert.equal(run(d).redo,true);
 const done=run({...d,can_handoff:false,mg4k_imported:true,mg4k_import_url:"/?editorial_import=job"});
 assert.equal(done.kind,"export-complete");assert.equal(done.accept,true);assert.equal(done.redo,true);assert.equal(done.newSource,true);
 assert.match(html,/return data.canvas_fill\?\.can_download\?downloadCanvasFill\(\):intakeDownload\(\)/);
 assert.match(html,/e\("simple-new-source"\).addEventListener/);
 assert.match(html,/#tech-control-dock #simple-stage-actions\[data-kind="export-complete"\]/);
});


test("project archival recovery remains a primary dock action",()=>{
 const target=between("function simpleReviewTarget(data){","function renderSimpleReview(data){");
 const run=new Script(target+";simpleReviewTarget").runInNewContext({intakeId:"job"});
 assert.equal(run({job_id:"job",can_save_project:true,mg4k_imported:true}).kind,"project-save");
 assert.match(html,/if\(target.kind==="project-save"\)return saveFinalProjectResult\(\)/);
});
