import {spatialContext,contextKey,makeSpatialReceipt,summarizeRisk} from "./review-contract.mjs";
import {buildLocalStagingBundle} from "./staging-bundle.mjs";
import {buildLocalStagingArchive} from "./staging-archive.mjs";
const root=document.getElementById("spatial-review");
if(root){
 const q=x=>root.querySelector(x);
 const file=id=>q("#"+id).files[0]||null;
 const controls=q("#spatial-controls"),status=q("#spatial-status"),load=q("#spatial-load");
 const canvases=[q("#spatial-identity"),q("#spatial-camera")];
 const overlays=q("#spatial-overlay"),receipt=q("#spatial-receipt"),bundle=q("#spatial-bundle");let context=null,key="",worker=null,session=0,id=0,busy=false,pending=false,baseline=null,latest=null,binding=null;
 overlays.add(new Option("Причины риска","causes"));
 const legend=document.createElement("div");
 legend.hidden=true;
 q("#spatial-meta").after(legend);
 const fields=[
 ["yaw","Yaw · °",-20,20,.5,0],["pitch","Pitch · °",-20,20,.5,0],["roll","Roll · °",-15,15,.5,0],
 ["pivot","Orbit · относительная глубина",0,4,.1,0],
 ["tx","Сдвиг камеры X",-0.5,.5,.01,0],["ty","Сдвиг камеры Y",-0.5,.5,.01,0],["tz","Сдвиг камеры Z",-0.5,.5,.01,0],
 ["sx","Сдвиг центра X · px",-40,40,1,0],["sy","Сдвиг центра Y · px",-40,40,1,0],["focal","Фокус · ×",.65,1.5,.01,1]];
 const inputs={};
 for(const [name,label,min,max,step,value] of fields){
  const row=document.createElement("label"),caption=document.createElement("span"),out=document.createElement("output"),input=document.createElement("input");
  caption.textContent=label;out.value=String(value);input.type="range";input.min=min;input.max=max;input.step=step;input.value=value;input.dataset.pose=name;input.setAttribute("aria-label",label);
  row.append(caption,out,input);controls.append(row);inputs[name]={input,out,value};
  input.addEventListener("input",()=>{out.value=input.value;renderSoon()});
 }
 const pose=()=>{const v=n=>Number(inputs[n].input.value);return {yaw:v("yaw"),pitch:v("pitch"),roll:v("roll"),pivot:[0,0,v("pivot")],translation:[v("tx"),v("ty"),v("tz")],shift:[v("sx"),v("sy")],focalScale:v("focal")}};
 const optical=document.createElement("button");
 optical.id="spatial-optical-center";optical.className="btn mutebtn";optical.type="button";
 optical.textContent="Вращать из оптического центра";
 optical.title="Обнулить орбиту и перенос камеры, сохранить углы, фокус и сдвиг проекции";
 q("#spatial-reset").after(optical);
 optical.addEventListener("click",()=>{
  for(const key of ["pivot","tx","ty","tz"]){
   inputs[key].input.value="0";inputs[key].out.value="0";
  }
  renderSoon();
 });
 function disable(value){optical.disabled=value;for(const {input} of Object.values(inputs))input.disabled=value;q("#spatial-reset").disabled=value;overlays.disabled=value;receipt.disabled=value;bundle.disabled=true;}
 function resetControls(){for(const {input,out,value} of Object.values(inputs)){input.value=value;out.value=value;}}
 function clearFrames(){legend.hidden=true;legend.textContent="";for(const c of canvases){c.width=1;c.height=1;c.hidden=true;}q("#spatial-meta").textContent="";}
 function stop(){session++;worker?.terminate();worker=null;busy=false;pending=false;baseline=null;latest=null;binding=null;disable(true);load.disabled=!context;clearFrames();resetControls();}
 function setContext(data){
  const next=spatialContext(data),nextKey=contextKey(next);if(nextKey===key)return;
  context=next;key=nextKey;stop();root.hidden=!context;root.open=false;
  for(const input of root.querySelectorAll("input[type=file]"))input.value="";
  status.textContent=context?"Выберите локальный исходник и Gaussian JSON текущей версии.":"";
 }
 function paint(c,frame){
  if(!frame)return;const {meta,rgba,unknownMask,projectedProtection,projectedUncertainty}=frame;const data=new Uint8ClampedArray(rgba),mode=overlays.value;
  for(let i=0;i<unknownMask.length;i++){
   if(mode==="causes"&&frame.riskCause[i]){
    const rgb=frame.riskCause[i]===1?[255,166,32]:frame.riskCause[i]===2?[56,185,255]:[238,85,200];
    data.set(rgb,i*4);data[i*4+3]=255;continue;
   }
   const unknown=(mode==="both"||mode==="unknown")&&unknownMask[i],
    protect=(mode==="both"||mode==="protection")&&projectedProtection?.[i],
    uncertain=(mode==="both"||mode==="uncertainty")&&projectedUncertainty?.[i];
   if(unknown||protect||uncertain){const k=i*4;const rgb=unknown?[240,160,20]:uncertain&&protect?[248,180,255]:uncertain?[220,90,242]:[30,230,200];for(let j=0;j<3;j++)data[k+j]=Math.round(data[k+j]*.3+rgb[j]*.7);data[k+3]=255;}
  }
  c.width=meta.width;c.height=meta.height;c.getContext("2d").putImageData(new ImageData(data,meta.width,meta.height),0,0);c.hidden=false;
 }
 function repaint(){
  paint(canvases[0],baseline);paint(canvases[1],latest);
  legend.hidden=overlays.value!=="causes"||!latest;
  if(legend.hidden)return;
  const {all,projectedProtection:p}=summarizeRisk(latest);
  const count=k=>p?all[k]+" ("+p[k]+")":String(all[k]);
  legend.textContent="Камера · пиксели"+(p?" (из них с защитой)":"")+
   " · янтарный — низкое покрытие "+count("coverageOnly")+
   " · голубой — перепад глубины "+count("depthEdgeOnly")+
   " · розовый — оба признака "+count("both");
 }
 function renderSoon(){if(!worker||!baseline)return;if(busy){pending=true;return;}busy=true;receipt.disabled=true;worker.postMessage({type:"render",session,id:++id,pose:pose()});}
 function start(){
  if(!context)return;const source=file("spatial-source"),scene=file("spatial-scene"),mask=file("spatial-mask"),manifest=file("spatial-mask-meta"),uncertainty=file("spatial-uncertainty"),masterReceipt=file("spatial-master-receipt");
  if(!source||!scene||!!mask!==!!manifest||!!uncertainty!==!!masterReceipt){
   status.textContent="Выберите источник, сцену и полный комплект доказательств. Для TIFF: foreground + манифест + uncertainty + receipt; для source-bound display допустима отдельная reconstruction uncertainty + receipt.";return;
  }
  stop();load.disabled=true;busy=true;status.textContent="Проверка SHA и 3D-растеризация локально…";
  const active=session;
  worker=new Worker(new URL("./review-worker.mjs",import.meta.url),{type:"module"});
  worker.onmessage=({data:d})=>{
   if(active!==session||d.session!==active)return;
   busy=false;
   if(d.type==="error"){stop();status.textContent="HOLD: "+d.error;return;}
   if(d.type==="loaded"){baseline=d;binding=d.binding;disable(false);load.disabled=false;}
   latest=d;repaint();receipt.disabled=false;bundle.disabled=!(binding?.kind==="TECH_MASTER"&&binding.masterApproved===true&&d.protectionSha&&d.uncertaintySha&&d.masterMaskReceiptSha);
   const kind=binding?.kind==="TECH_MASTER"?"TIFF текущей версии"+(binding.masterApproved?" · утверждён отдельно":" · не утверждён"):
    binding?.kind==="BOUND_DISPLAY"?"Source-bound display · ручное утверждение "+binding.inputApproval.toLowerCase():"Оригинал · оптика не подтверждена";
   status.textContent=kind+" · REVIEW ONLY · не передаётся в MG4K";
   const f=d.meta.nativeFraming;
   const framing=f?` · Защищённые точки (${f.total}): за кадром ${f.outside}, за ближней плоскостью ${f.behind}, без однозначной проекции ${f.unresolved}. Перекрытия не проверены`:"";
   const owners=d.meta.nativeOwnership;
   const overlap=!owners?"":owners.status==="REVIEW_ONLY_UNVERIFIED"
    ?` · При совпадении проекций потеряно ${owners.collisionLoss} из ${f.inFrame} точек в кадре. Из ${owners.retained} сохранённых у ${owners.contested} есть конкурирующие проекции`
    :` · Расчёт совпадений недоступен (${owners.status})`;
   const dZ=d.meta.depthSensitivity;
   const sensitivity=dZ?` · На перепадах глубины смещение ≥1 пикселя исходника возможно для ${dZ.oneOrMore} из ${dZ.underOne+dZ.oneOrMore} точек. Без оценки: ${dZ.unresolved}`:"";
   const suggestion=d.meta.framingShift;
   const hint=suggestion?` · Чтобы вместить защищённые точки, задайте сдвиг центра X = ${suggestion[0]}, Y = ${suggestion[1]} px`:"";
   const uncertaintyCount=d.projectedUncertainty?.reduce((a,v)=>a+(v===255),0);
   q("#spatial-meta").textContent="Геометрический риск: "+(d.meta.unseenFraction*100).toFixed(2)+"%"+framing+overlap+sensitivity+hint+
    (uncertaintyCount!==undefined?" · "+(d.uncertaintyKind==="DIRECT_CONTOUR"?"Неопределённость контуров":d.uncertaintyKind==="RECONSTRUCTION_DEPTH_EDGE"?"Неопределённость глубины Gaussian":"Риск переноса / заполнения")+": "+(uncertaintyCount*100/(d.meta.width*d.meta.height)).toFixed(2)+"%":" · карта неопределённости не загружена")+
    " · все пиксели пространственного результата не подтверждены";
   if(pending){pending=false;renderSoon();}
  };
  worker.onerror=()=>{if(active===session){stop();status.textContent="HOLD: локальный 3D renderer недоступен";}};
  worker.postMessage({type:"load",session:active,id:++id,context,source,scene,mask,manifest,uncertainty,masterReceipt});
 }
 load.addEventListener("click",start);
 for(const input of root.querySelectorAll("input[type=file]"))input.addEventListener("change",()=>{stop();status.textContent="Файлы изменены. Требуется повторная проверка SHA."});
 overlays.addEventListener("change",repaint);
 q("#spatial-reset").addEventListener("click",()=>{resetControls();renderSoon()});
 receipt.addEventListener("click",async()=>{
  if(!latest||!context||busy||pending)return;
  const active=session,frame=latest,ctx=context,bind=binding;
  receipt.disabled=true;
  try{
   const proof=await makeSpatialReceipt(ctx,bind,frame);
   if(active!==session||frame!==latest||busy||pending)return;
   const url=URL.createObjectURL(new Blob([JSON.stringify(proof,null,2)],{type:"application/json"}));
   const link=document.createElement("a");link.href=url;link.download="mg4k-spatial-review-receipt.json";
   document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }catch(e){if(active===session)status.textContent="HOLD: "+String(e.message||e);}
  finally{if(active===session&&frame===latest&&!busy&&!pending)receipt.disabled=false;}
 });
 bundle.addEventListener("click",async()=>{
  if(!latest||!context||busy||pending||bundle.disabled)return;
  const active=session,frame=latest,ctx=context,bind=binding;
  bundle.disabled=true;
  try{
   const proof=await makeSpatialReceipt(ctx,bind,frame);
   const pack=await buildLocalStagingBundle({context:ctx,binding:bind,frame,poseReceipt:proof,
    sceneFile:file("spatial-scene"),protectionMaskFile:file("spatial-mask"),protectionReceiptFile:file("spatial-master-receipt"),uncertaintyFile:file("spatial-uncertainty")});
   if(active!==session||frame!==latest||busy||pending)return;
   const url=URL.createObjectURL(buildLocalStagingArchive(pack,frame.unknownMask));
   const link=document.createElement("a");link.href=url;link.download="mg4k-spatial-local-staging-bundle.zip";
   document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
   status.textContent="Локальный staging bundle подготовлен. Файлы не загружены; утверждение и handoff не выполнены.";
  }catch(e){if(active===session)status.textContent="HOLD: "+String(e.message||e);}
  finally{if(active===session&&frame===latest&&!busy&&!pending)bundle.disabled=!(binding?.kind==="TECH_MASTER"&&binding.masterApproved===true&&frame.protectionSha&&frame.uncertaintySha&&frame.masterMaskReceiptSha);}
 });
 root.addEventListener("toggle",()=>{if(!root.open&&worker){stop();status.textContent="Предпросмотр остановлен. Для продолжения загрузите сцену.";}});
 window.addEventListener("mg4k-spatial-context",event=>setContext(event.detail));
 setContext(window.MG4KSpatialContext||null);
 disable(true);
}


