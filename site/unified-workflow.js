/* Studio preview: separate browser state, existing approved TECH/MG4K engines. */
(function(){
"use strict";
if(!/^\/studio\/?$/.test(location.pathname)&&new URLSearchParams(location.search).get("unified")!=="1")return;
window.MG4KUnifiedActive=true;
const shell=document.getElementById("mg4k-shell"),section=document.getElementById("unified-tech"),frame=document.getElementById("unified-tech-frame"),nav=shell.querySelector(".workflow-nav");
document.title="MG4K Studio";
shell.classList.add("mg4k-unified");
shell.querySelector(".brand-copy strong").textContent="MG4K Studio";
shell.querySelector(".brand-copy span").hidden=true;
shell.querySelector(".studio-tab")?.setAttribute("aria-current","page");
const tabs=shell.querySelector(".top-actions"),old=document.createElement("a");
old.href="/";old.className="studio-tab";old.textContent="4K Upscaler";tabs.prepend(old);
const historyLink=document.createElement("a");historyLink.href="/editorial-photo.html?history=1";historyLink.className="studio-tab";historyLink.textContent="История";tabs.prepend(historyLink);
historyLink.addEventListener("click",event=>{event.preventDefault();showTech();try{const panel=frame.contentDocument?.getElementById("editorial-history");if(panel){panel.open=true;panel.scrollIntoView({block:"start"});return;}}catch{} frame.src="/editorial-photo.html?embedded=1&history=1";});
const labels=["SOURCE","TECH","AI LOCK","MG4K","REVIEW","FINAL"];
const hints=["Загрузите оригинальную фотографию.","Проверьте технический мастер и утвердите его.","Проверьте локеры и запустите обработку.","Дождитесь окончания обработки.","Сравните изображение и утвердите результат.","Скачайте готовую фотографию."];
nav.replaceChildren(...labels.map((label,i)=>{
 const el=document.createElement("button");el.type="button";el.className="workflow-step";el.dataset.step=String(i);
 const n=document.createElement("b");n.textContent=String(i+1);const title=document.createElement("strong");title.textContent=label;el.append(n,title);return el;
}));
const status=document.createElement("div");status.id="unified-status";status.setAttribute("role","status");nav.after(status);
const guide=document.createElement("span");guide.id="studio-guide";
const tag=document.createElement("span");tag.id="studio-scene";tag.hidden=true;
const detail=document.createElement("span");detail.id="studio-detail";detail.hidden=true;
const meter=document.createElement("progress");meter.id="studio-progress";meter.max=100;meter.hidden=true;
const percent=document.createElement("output");percent.id="studio-percent";percent.hidden=true;
status.append(guide,tag,detail,meter,percent);
const KEY="mg4k.unified.stage.v1";
let importing=false,activeStage="tech",stage=0,scene=null,portrait=false,activeTechId="",sourceEpoch=0;
const currentArtMatches=()=>!!activeTechId&&window.MG4KGetCurrentSource?.()===activeTechId;
window.MG4KStudioSourceAllowed=id=>!!activeTechId&&id===activeTechId;
function sceneLabel(type){const t=String(type||"").toLowerCase();return /portrait|портрет/.test(t)?"Портрет":/arch|interior|building/.test(t)?"Архитектура":/product|food|object/.test(t)?"Предметы":t?"Сцена":""}
function updateStage(i,{message="",progress=null,indeterminate=false,guideText=null}={}){
 stage=i;
 nav.querySelectorAll(".workflow-step").forEach((el,j)=>{
  el.classList.toggle("ready",j<i);el.classList.toggle("active",j===i);
  if(j===i)el.setAttribute("aria-current","step");else el.removeAttribute("aria-current");
  el.disabled=!(j<=1||(j===2&&currentArtMatches()));
 });
 guide.textContent=guideText||hints[i];tag.textContent=i>=2&&scene?(portrait?"Портрет · защита лица":sceneLabel(scene)):"";tag.hidden=!tag.textContent;
 detail.textContent=message;detail.hidden=!message;
 meter.hidden=typeof progress!=="number"&&!indeterminate;percent.hidden=typeof progress!=="number";
 if(indeterminate&&typeof progress!=="number")meter.removeAttribute("value");
 else if(!meter.hidden){meter.value=Math.max(0,Math.min(100,progress));percent.textContent=Math.round(meter.value)+"%";}
}
function collapse(panel,title){
 if(!panel)return;const box=document.createElement("details");box.className="studio-disclosure";
 const summary=document.createElement("summary");summary.textContent=title;panel.before(box);box.append(summary,panel);
}
collapse(shell.querySelector(".log-panel"),"Журнал обработки");
collapse(document.getElementById("prompt-panel"),"Дополнительные настройки");
collapse(document.getElementById("analysis-panel"),"Техническая проверка");
function jobStage(job){
 if(!job)return;
 const p=Number(job.progress||0);
 if(job.status==="done")updateStage(5);
 else if(job.status==="review"&&job.result_available!==false)updateStage(4,{message:job.passed===false||job.blocked||job.validation?.passed===false?"Проверка не пройдена. Утверждение недоступно.":""});
 else if(["failed","skipped"].includes(job.status))updateStage(3,{message:"Обработка остановлена. Проверьте причину в журнале."});
 else updateStage(3,{progress:p});
}
function syncArt(){
 const data=window.MG4KGetStudioState?.();scene=data?.scene||null;portrait=!!data?.portrait;
 if(data?.job)jobStage(data.job);else updateStage(2,{message:data?.busy?"Определяю тип сцены…":""});
}
function save(stage,id){try{sessionStorage.setItem(KEY,JSON.stringify({stage,id:id||null}));}catch{}}
function showTech(){
 activeStage="tech";shell.classList.add("unified-tech-active");section.hidden=false;
 if(!frame.getAttribute("src"))frame.src="/editorial-photo.html?embedded=1";
 updateStage(activeTechId?1:0);save("tech",activeTechId);
}
function showArt(){
 if(!currentArtMatches())return;
 activeStage="art";shell.classList.remove("unified-tech-active");section.hidden=true;syncArt();
 save("art",window.MG4KGetCurrentSource?.());
}
window.MG4KShowTech=showTech;
window.addEventListener("mg4k-studio-analysis",event=>{
 if(activeStage!=="art")return;scene=event.detail.scene;portrait=event.detail.portrait;
 if(stage<=2)updateStage(2,{message:event.detail.busy?"Определяю тип сцены…":""});
});
window.addEventListener("mg4k-studio-job",event=>{
 if(activeStage==="art")jobStage({...event.detail,result_available:event.detail.resultAvailable});
});
window.addEventListener("mg4k-studio-status",event=>{
 if(activeStage==="art"&&["warn","err","error"].includes(event.detail.level)){detail.textContent=event.detail.text;detail.hidden=false;}
});
nav.addEventListener("click",event=>{
 const button=event.target.closest("[data-step]");if(!button)return;
 if(Number(button.dataset.step)<=1)showTech();else if(Number(button.dataset.step)===2&&currentArtMatches())showArt();
});
async function handoff(id){
 if(importing||id!==activeTechId||!(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id)))return;
 const epoch=sourceEpoch;
 const isCurrent=()=>epoch===sourceEpoch&&id===activeTechId;
 importing=true;updateStage(1,{message:"Передаю утверждённый мастер…"});
 try{
  await window.MG4KUiReady;
  if(!isCurrent())return;
  const token=JSON.parse(localStorage.getItem("mg4k-editorial-job-access-v1")||"{}")[id]?.token||"";
  if(!/^[a-f0-9]{64}$/.test(token))throw Error("Нет доступа к TECH MASTER");
  const headers={"x-editorial-job-token":token},query="?job="+encodeURIComponent(id);
  const r=await fetch("/api/editorial/job/import-status"+query,{headers,cache:"no-store"});
  const data=await r.json().catch(()=>({}));
  if(!r.ok||data.stage!=="MG4K_MASTER_IMPORTED"||data.generation_started!==false||data.master_bit_depth!==16||data.locked!==true)throw Error(data.error||"Мастер не утверждён");
  const response=await fetch("/api/editorial/job/import-preview"+query,{headers,cache:"no-store"});
  if(!response.ok||response.headers.get("x-editorial-master-sha256")!==data.master_sha256)throw Error("Утверждённое изображение недоступно");
  const blob=await response.blob();if(blob.type!=="image/jpeg")throw Error("Неверный формат изображения");
  const file=new File([blob],String(data.filename||"source").replace(/\.[^.]+$/,"")+"_TECH_APPROVED.jpg",{type:"image/jpeg"});
  if(!isCurrent())return;
  window.MG4KImportEditorial(file,{jobId:id,token,masterSHA:data.master_sha256});showArt();
 }catch(error){if(isCurrent()){if(activeStage!=="tech")showTech();updateStage(1,{message:"Передача остановлена: "+String(error?.message||error)});}}
 finally{if(isCurrent())importing=false}
}
window.addEventListener("message",event=>{
 if(event.origin!==location.origin||event.source!==frame.contentWindow)return;
 if(event.data?.type==="MG4K_TECH_NEW_SOURCE"){
  sourceEpoch++;activeTechId="";importing=false;scene=null;portrait=false;previous=null;showTech();return;
 }
 if(event.data?.type==="MG4K_TECH_APPROVED"){handoff(String(event.data.jobId||""));return;}
 if(event.data?.type==="MG4K_TECH_STATE"){
  const d=event.data,id=String(d.jobId||"");
  if(id!==activeTechId){sourceEpoch++;activeTechId=id;importing=false;scene=null;portrait=false;showTech();}
  if(activeStage==="tech"&&!importing)updateStage(id?1:0,{message:d.error||"",guideText:d.label||null,progress:typeof d.progress==="number"?d.progress:null,indeterminate:d.indeterminate===true});
  if(previous?.stage==="art"&&previous.id===id&&d.status==="MG4K_MASTER_IMPORTED"){previous=null;handoff(id);}
 }
});
document.addEventListener("click",event=>{
 const a=event.target.closest("a");if(!a)return;const url=new URL(a.href,location.href);
 if(url.origin===location.origin&&url.pathname==="/editorial-photo.html"&&!a.closest(".top-actions")){event.preventDefault();showTech();}
});
let previous=null;try{previous=JSON.parse(sessionStorage.getItem(KEY)||"null");}catch{}
showTech();
// Resume art only after the iframe confirms the same active TECH job.
})();
