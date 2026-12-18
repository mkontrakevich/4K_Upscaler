import {spatialContext,contextKey,initialPose} from "./review-contract.mjs";
const root=document.getElementById("spatial-review");
if(root){
 const q=x=>root.querySelector(x);
 const file=id=>q("#"+id).files[0]||null;
 const controls=q("#spatial-controls"),status=q("#spatial-status"),load=q("#spatial-load");
 const canvases=[q("#spatial-identity"),q("#spatial-camera")];
 const overlays=q("#spatial-overlay");let context=null,key="",worker=null,session=0,id=0,busy=false,pending=false,baseline=null,latest=null,binding=null;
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
 function disable(value){for(const {input} of Object.values(inputs))input.disabled=value;q("#spatial-reset").disabled=value;overlays.disabled=value;}
 function resetControls(){for(const {input,out,value} of Object.values(inputs)){input.value=value;out.value=value;}}
 function clearFrames(){for(const c of canvases){c.width=1;c.height=1;c.hidden=true;}q("#spatial-meta").textContent="";}
 function stop(){session++;worker?.terminate();worker=null;busy=false;pending=false;baseline=null;latest=null;binding=null;disable(true);load.disabled=!context;clearFrames();resetControls();}
 function setContext(data){
  const next=spatialContext(data),nextKey=contextKey(next);if(nextKey===key)return;
  context=next;key=nextKey;stop();root.hidden=!context;root.open=false;
  for(const input of root.querySelectorAll("input[type=file]"))input.value="";
  status.textContent=context?"Выберите локальный исходник и Gaussian JSON текущей версии.":"";
 }
 function paint(c,frame){
  if(!frame)return;const {meta,rgba,unknownMask,projectedProtection}=frame;const data=new Uint8ClampedArray(rgba),mode=overlays.value;
  for(let i=0;i<unknownMask.length;i++){
   const unknown=mode!=="none"&&unknownMask[i],protect=mode==="both"&&projectedProtection?.[i];
   if(unknown||protect){const k=i*4;const rgb=unknown?[240,160,20]:[30,230,200];for(let j=0;j<3;j++)data[k+j]=Math.round(data[k+j]*.3+rgb[j]*.7);data[k+3]=255;}
  }
  c.width=meta.width;c.height=meta.height;c.getContext("2d").putImageData(new ImageData(data,meta.width,meta.height),0,0);c.hidden=false;
 }
 function repaint(){paint(canvases[0],baseline);paint(canvases[1],latest);}
 function renderSoon(){if(!worker||!baseline)return;if(busy){pending=true;return;}busy=true;worker.postMessage({type:"render",session,id:++id,pose:pose()});}
 function start(){
  if(!context)return;const source=file("spatial-source"),scene=file("spatial-scene"),mask=file("spatial-mask"),manifest=file("spatial-mask-meta");
  if(!source||!scene||!!mask!==!!manifest){status.textContent="Выберите источник, сцену и, при необходимости, оба файла маски.";return;}
  stop();load.disabled=true;busy=true;status.textContent="Проверка SHA и 3D-растеризация локально…";
  const active=session;
  worker=new Worker(new URL("./review-worker.mjs",import.meta.url),{type:"module"});
  worker.onmessage=({data:d})=>{
   if(active!==session||d.session!==active)return;
   busy=false;
   if(d.type==="error"){stop();status.textContent="HOLD: "+d.error;return;}
   if(d.type==="loaded"){baseline=d;binding=d.binding;disable(false);load.disabled=false;}
   latest=d;repaint();
   const kind=binding?.kind==="TECH_MASTER"?"TIFF текущей версии"+(binding.masterApproved?" · утверждён отдельно":" · не утверждён"):"Оригинал · оптика не подтверждена";
   status.textContent=kind+" · REVIEW ONLY · не передаётся в MG4K";
   q("#spatial-meta").textContent="Неизвестные/рисковые пиксели: "+(d.meta.unseenFraction*100).toFixed(2)+"% · все пиксели пространственного результата не подтверждены";
   if(pending){pending=false;renderSoon();}
  };
  worker.onerror=()=>{if(active===session){stop();status.textContent="HOLD: локальный 3D renderer недоступен";}};
  worker.postMessage({type:"load",session:active,id:++id,context,source,scene,mask,manifest});
 }
 load.addEventListener("click",start);
 for(const input of root.querySelectorAll("input[type=file]"))input.addEventListener("change",()=>{stop();status.textContent="Файлы изменены. Требуется повторная проверка SHA."});
 overlays.addEventListener("change",repaint);
 q("#spatial-reset").addEventListener("click",()=>{resetControls();renderSoon()});
 root.addEventListener("toggle",()=>{if(!root.open&&worker){stop();status.textContent="Предпросмотр остановлен. Для продолжения загрузите сцену.";}});
 window.addEventListener("mg4k-spatial-context",event=>setContext(event.detail));
 setContext(window.MG4KSpatialContext||null);
 disable(true);
}
