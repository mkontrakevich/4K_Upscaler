/* Trial unified SOURCE -> TECH -> AI LOCK -> QA -> FINAL workspace.
 * Existing TECH and MG4K engines stay isolated; only the navigation and
 * authorized, verified handoff are joined. No automatic paid generation.
 */
(function(){
"use strict";
if(new URLSearchParams(location.search).get("unified")!=="1")return;
window.MG4KUnifiedActive=true;
const shell=document.getElementById("mg4k-shell");
const section=document.getElementById("unified-tech");
const frame=document.getElementById("unified-tech-frame");
const nav=shell.querySelector(".workflow-nav");
const status=document.createElement("span");
status.id="unified-status";status.setAttribute("role","status");
status.style.cssText="font-size:12px;color:#b6cddd;padding:8px 12px";
nav.after(status);
const KEY="mg4k.unified.stage.v1";
let importing=false,activeStage="tech";
function save(stage,id){
 try{sessionStorage.setItem(KEY,JSON.stringify({stage,id:id||null}));}catch{}
}
function showTech(){
 activeStage="tech";
 shell.classList.add("mg4k-unified","unified-tech-active");
 section.hidden=false;
 if(!frame.getAttribute("src"))frame.src="/editorial-photo.html?embedded=1";
 nav.querySelectorAll(".workflow-step").forEach((el,i)=>el.classList.toggle("active",i===1));
 status.textContent="";
 save("tech",window.MG4KGetCurrentSource?.());
}
function showArt(){
 activeStage="art";
 shell.classList.add("mg4k-unified");
 shell.classList.remove("unified-tech-active");
 section.hidden=true;
 nav.querySelectorAll(".workflow-step").forEach((el,i)=>el.classList.toggle("active",i===2));
 status.textContent="";
 save("art",window.MG4KGetCurrentSource?.());
}
window.MG4KShowTech=showTech;
async function handoff(id){
 if(importing||!(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id)))return;
 importing=true;
 status.textContent="Проверяю утверждённый мастер…";
 try{
  await window.MG4KUiReady;
  if(window.MG4KGetCurrentSource?.()===id){showArt();return;}
  const token=JSON.parse(localStorage.getItem("mg4k-editorial-job-access-v1")||"{}")[id]?.token||"";
  if(!/^[a-f0-9]{64}$/.test(token))throw Error("Нет доступа к TECH MASTER");
  const headers={"x-editorial-job-token":token};
  const query="?job="+encodeURIComponent(id);
  const r=await fetch("/api/editorial/job/import-status"+query,{headers,cache:"no-store"});
  const data=await r.json().catch(()=>({}));
  if(!r.ok||data.stage!=="MG4K_MASTER_IMPORTED"||data.generation_started!==false||data.master_bit_depth!==16||data.locked!==true)throw Error(data.error||"Мастер не утверждён");
  const response=await fetch("/api/editorial/job/preview"+query,{headers,cache:"no-store"});
  if(!response.ok)throw Error("Утверждённое изображение недоступно");
  const blob=await response.blob();
  if(blob.type!=="image/jpeg")throw Error("Неверный формат изображения");
  const file=new File([blob],String(data.filename||"source").replace(/\.[^.]+$/,"")+"_TECH_APPROVED.jpg",{type:"image/jpeg"});
  window.MG4KImportEditorial(file,{jobId:id,token});
  showArt();
 }catch(error){
  if(activeStage!=="tech")showTech();
  status.textContent="Передача остановлена: "+String(error?.message||error);
  // Stay on TECH; user may retry the existing handoff button.
 }finally{importing=false}
}
window.addEventListener("message",event=>{
 if(event.origin!==location.origin||event.source!==frame.contentWindow||event.data?.type!=="MG4K_TECH_APPROVED")return;
 handoff(String(event.data.jobId||""));
});
document.addEventListener("click",event=>{
 const a=event.target.closest("a");
 if(!a)return;
 const url=new URL(a.href,location.href);
 if(url.origin!==location.origin)return;
 if(url.pathname==="/editorial-photo.html"){
  event.preventDefault();showTech();return;
 }
 if(a.closest(".workflow-nav")&&url.pathname==="/"){
  event.preventDefault();
  if(window.MG4KGetCurrentSource?.())showArt();else showTech();
 }
});
let previous=null;
try{previous=JSON.parse(sessionStorage.getItem(KEY)||"null");}catch{}
showTech();
if(previous?.stage==="art"&&previous.id){
 // Resume the same authorized master after reload; never auto-start processing.
 handoff(previous.id);
}
})();
