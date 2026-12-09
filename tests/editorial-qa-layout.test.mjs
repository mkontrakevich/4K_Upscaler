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
  assert.match(html,/if\(recent\)activateIntake\(recent\)/);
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
 assert.match(e("intake-live-action").textContent,/Готово/);
});

 test("history registry lists only locally authorized job IDs and resumes without generation",async()=>{
 const code=between("const HISTORY_PAGE_SIZE=8;","function reviewChecksPass(){");
 const a="11111111-1111-4111-8111-111111111111",b="22222222-2222-4222-8222-222222222222",bad="33333333-3333-4333-8333-333333333333";
 const entries={[a]:{token:"a".repeat(64),at:1},[b]:{token:"b".repeat(64),at:2},[bad]:{token:"invalid",at:3}};
 const nodes=new Map();const make=()=>({children:[],textContent:"",append(...x){this.children.push(...x)},replaceChildren(){this.children=[]},scrollIntoView(){}});
 const e=id=>{if(!nodes.has(id))nodes.set(id,make());return nodes.get(id)};
 const requests=[],opened=[];
 const context={localStorage:{getItem:()=>JSON.stringify(entries)},jobAccessStore:"authorized",e,document:{createElement:make},URL:{revokeObjectURL(){},createObjectURL(){return "blob:test"}},base:"/api/editorial",readableStatus:{TECH_MASTER_APPROVED:"Утверждено"},intakeId:"",sourceUploadBusy:false,intakeBusy:false,canvasFillBusy:false,jobToken:id=>entries[id]?.token,beginNewSource:()=>opened.push("reset"),activateIntake:(id,v)=>opened.push([id,v]),fetch:async(url,opts)=>{requests.push([url,opts]);const id=new URLSearchParams(url.split("?")[1]).get("job");return {ok:true,json:async()=>({job_id:id,filename:"photo.jpg",revision_num:2,status:"TECH_MASTER_APPROVED",created_at:"2026-12-01T10:00:00Z"})};}};
 const run=new Script(code+";({historyEntries,loadEditorialHistory})").runInNewContext(context);
 assert.equal(run.historyEntries().map(x=>x[0]).join(","),b+","+a);
 await run.loadEditorialHistory();
 assert.equal(requests.length,2);
 assert.ok(requests.every(([url,opts])=>url.includes("/job/status?")&&opts.headers["x-editorial-job-token"]&&opts.cache==="no-store"));
 const rows=e("editorial-history-list").children;
 assert.equal(rows.length,2);assert.equal(rows[0].children[1].children[0].textContent,"photo.jpg");
 rows[0].children[2].onclick();assert.deepEqual(opened,["reset",[b,2]]);
 assert.ok(!html.includes("/job/history?public"));
 });
