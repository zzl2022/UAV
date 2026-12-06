import * as THREE from 'three';
import {fleetAt,readFleetHistory} from './fleet-history.js';
import {createFleetVehicle} from './fleet-vehicle.js';

const bundled=new Set(Object.keys(import.meta.glob('/public/data/**/fleet-history.json')));
const clock=t=>new Date(t).toLocaleString('zh-CN',{hour12:false});

export function mountFleetReplay(body,scene,siteId){
 const host=document.createElement('div');body.append(host);
 host.innerHTML=`<h4>独立历史班次回放</h4><p class="hint">历史档案不参与当前方案调度，不改变当前车辆、覆盖统计或统一调度时间轴。</p><p role="status"></p>
 <label>导入脱敏历史班次 <input type="file" accept=".json,application/json"></label>
 <details><summary>历史文件格式</summary><p>JSON 格式使用 fleet-history/1。site 为当前地图标识，deidentified 为 true。每条 shifts 记录包含车辆代号 vehicle、带时区的起止时间 start、end 和定位段 segments。每个定位点含 time、当前地图米制坐标 position（东、上、南）及可选位置名称 label。定位中断时另起一段。</p><small></small></details>
 <table class="task3-table"><thead><tr><th>车辆</th><th>开始</th><th>结束</th><th>定位记录</th></tr></thead><tbody></tbody></table>
 <div hidden><button type="button">播放</button><input type="range" aria-label="历史班次时间"><output></output></div>`;
 const status=host.querySelector('[role=status]'),file=host.querySelector('[type=file]'),tbody=host.querySelector('tbody');
 const player=host.lastElementChild,button=player.querySelector('button'),range=player.querySelector('input'),output=player.querySelector('output');
 const layer=new THREE.Group();scene.add(layer);layer.visible=false;layer.name='Historical_Vehicle_Playback';
 let vehicle=null,material=null,texture=null,label=null;
 const labelCanvas=document.createElement('canvas');labelCanvas.width=512;labelCanvas.height=64;
 const imports=new Map();
 let key=null,rows=[],shift=null,lines=[],playing=false,time=0,last=0,labelText='',version=0,opened=false;
 function pause(){playing=false;last=0;button.textContent='播放';}
 function clear(){
  pause();shift=null;for(const line of lines){layer.remove(line);line.geometry.dispose();}lines=[];layer.visible=false;player.hidden=true;
  if(vehicle){layer.remove(vehicle.car);vehicle.dispose();vehicle=null;label.material.dispose();texture.dispose();material.dispose();labelText='';}
 }
 function draw(){
  range.value=String(time-shift.start);const state=fleetAt(shift,time);
  const marker=vehicle?.car;layer.visible=opened;if(marker)marker.visible=!!state;
  for(const [i,segment] of shift.segments.entries()){
   const count=time>=segment.at(-1).t?segment.length:state?.segment===segment?state.left+1:0;
   const line=lines[i],attr=line.geometry.attributes.position;
   if(state?.segment===segment&&count<segment.length){
    attr.setXYZ(count,...state.position);attr.needsUpdate=true;
   }
   line.geometry.setDrawRange(0,count+(state?.segment===segment&&count<segment.length?1:0));
   // Restore the original vertex before the next seek, including backwards seeks.
   if(line.userData.edited!=null&&line.userData.edited!==count){
    const index=line.userData.edited;attr.setXYZ(index,...segment[index].position);attr.needsUpdate=true;
   }
   line.userData.edited=state?.segment===segment&&count<segment.length?count:null;
  }
  if(state&&marker){
   marker.position.fromArray(state.position);
   const segment=state.segment,a=segment[Math.min(state.left,Math.max(0,segment.length-2))].position,b=segment[Math.min(state.left+1,segment.length-1)].position;
   marker.rotation.y=Math.atan2(b[0]-a[0],b[2]-a[2]);
   const text=shift.vehicle+' · '+(state.label||'历史定位');
   if(text!==labelText){
    const ctx=labelCanvas.getContext('2d');ctx.fillStyle='#142333';ctx.fillRect(0,0,512,64);
    ctx.fillStyle='white';ctx.font='30px sans-serif';ctx.fillText(text,12,44,488);texture.needsUpdate=true;labelText=text;
   }
  }
  output.textContent=clock(time)+' · '+(state?state.label||'有定位':'此时段没有定位记录');
 }
 function select(index){
  clear();shift=rows[index];time=shift.start;
  if(shift.segments.length){
   vehicle=createFleetVehicle();layer.add(vehicle.car);material=new THREE.LineBasicMaterial({color:0xffb34a});
   texture=new THREE.CanvasTexture(labelCanvas);label=new THREE.Sprite(new THREE.SpriteMaterial({map:texture,depthTest:false}));
   label.scale.set(32,4,1);vehicle.car.add(label);label.position.y=5;label.renderOrder=65;
  }
  for(const segment of shift.segments){
   const geometry=new THREE.BufferGeometry().setFromPoints(segment.map(p=>new THREE.Vector3(...p.position)));
   const line=new THREE.Line(geometry,material);line.renderOrder=63;line.frustumCulled=false;layer.add(line);lines.push(line);
  }
  for(const [i,tr] of [...tbody.rows].entries())tr.setAttribute('aria-selected',String(i===index));
  range.min='0';range.max=String(shift.end-shift.start);range.step='1';player.hidden=false;button.disabled=!lines.length;draw();
 }
 function install(data){
  rows=readFleetHistory(data,key);clear();tbody.replaceChildren();
  rows.forEach((row,i)=>{
   const tr=tbody.insertRow(),choose=document.createElement('button');choose.type='button';choose.textContent=row.vehicle;choose.onclick=()=>select(i);tr.insertCell().append(choose);
   for(const value of [clock(row.start),clock(row.end),row.segments.reduce((n,s)=>n+s.length,0)+' 点'])tr.insertCell().textContent=value;
  });
  status.textContent=rows.length?`已载入 ${rows.length} 个已结束班次。时间轴按原始时间回放，定位缺口留空。`:'档案没有已结束的班次。';
  if(rows.length)select(0);
 }
 async function refresh(show){
  if(!show){if(opened){version++;clear();key=null;}opened=false;return;}
  opened=true;
  const site=siteId();if(key===site){if(shift)layer.visible=true;return;}
  key=site;host.querySelector('small').textContent='当前地图标识：'+site;const current=++version;clear();rows=[];file.value='';tbody.replaceChildren();
  status.textContent='当前地图没有已载入的历史班次与定位记录。当前方案有限车辆调度见上方。';
  if(imports.has(site)){install(imports.get(site));return;}
  const path='data/'+(site==='recon'?'':'sites/'+site+'/')+'fleet-history.json';
  if(bundled.has('/public/'+path))try{
   const response=await fetch(new URL(path,document.baseURI));
   if(!response.ok)throw Error('当前地图的历史班次文件无法读取。');
   const data=await response.json();if(current===version)install(data);
  }catch(error){if(current===version)status.textContent=error.message;}
 }
 file.onchange=async()=>{
  const selected=file.files[0];if(!selected)return;const current=++version;
  try{const data=JSON.parse(await selected.text());if(current===version){install(data);imports.set(key,data);}}
  catch(error){if(current===version)status.textContent='导入失败：'+error.message;}
 };
 button.onclick=()=>{if(playing){pause();return;}if(time>=shift.end)time=shift.start;playing=true;button.textContent='暂停';last=0;};
 range.oninput=()=>{pause();time=shift.start+Number(range.value);draw();};
 function update(stamp){if(!playing||!opened)return;if(last)time=Math.min(shift.end,time+stamp-last);last=stamp;draw();if(time===shift.end)pause();}
 return {refresh,update};
}
