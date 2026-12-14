import {fleetScheduleAt,fleetScheduleClock} from './fleet-schedule.js';

// Retained for the independent personnel-shift model and its regression tests.
export function shiftAt(shifts,timeS){
 if(!shifts.length||!Number.isFinite(timeS))return null;
 const start=shifts[0].begin,duration=(shifts.at(-1).end-start)*60;
 const elapsed=Math.max(0,Math.min(duration,timeS)),minute=start+elapsed/60;
 const index=shifts.findIndex(s=>minute<s.end);
 return {elapsed,duration,index:index<0?shifts.length-1:index,ended:elapsed===duration,
  next:index>=0&&index+1<shifts.length?shifts[index].end:null};
}

const hms=s=>[Math.floor(s/3600),Math.floor(s/60)%60,Math.floor(s)%60].map(n=>String(n).padStart(2,'0')).join(':');
const reducedMotion=()=>matchMedia('(prefers-reduced-motion: reduce)').matches;

// 主页面时间轴与面板显示解耦：setOpen 只控制可见性和播放，不销毁有效 schedule；
// 只有身份变化时由 fleet-panel 调用 clear() 显式释放。
export function mountFleetPlaybackBar(app,onOpen,onTime=()=>{}){
 const bar=document.createElement('section');bar.id='task3-fleet-playback-bar';bar.hidden=true;
 bar.setAttribute('aria-label','当前方案车辆调度时间轴');
 bar.innerHTML=`<strong>警车回放</strong><button type="button">播放</button>
 <div class="fleet-track"><input type="range" min="0" step="0.1" value="0" aria-label="车辆调度进度"><div aria-hidden="true"></div></div>
 <output></output><select aria-label="车辆调度播放速度"><option value="1">1×</option><option value="60">60×</option><option value="600" selected>600×</option></select>
 <span class="fleet-shift-label"></span>`;
 app.append(bar);
 const button=bar.querySelector('button'),range=bar.querySelector('input'),ticks=range.nextElementSibling,output=bar.querySelector('output');
 const speed=bar.querySelector('select'),label=bar.querySelector('.fleet-shift-label');
 let open=false,key=null,schedule=null,elapsed=0,playing=false,last=null,lastSecond=-1,lastState=null;
 function play(value){playing=value;last=null;button.textContent=value?'暂停':'播放';bar.dataset.playing=String(value);}
 function clear(){
  play(false);key=null;schedule=null;elapsed=0;lastSecond=-1;lastState=null;bar.hidden=true;ticks.replaceChildren();delete bar.dataset.timeSecond;delete bar.dataset.moving;onTime(null);
 }
 function show(){
  if(!schedule)return false;
  bar.hidden=false;bar.dataset.mode=open?'panel':'main';
  if(elapsed>=schedule.durationSeconds)elapsed=0;
  draw(true);
  if(!playing)play(!reducedMotion());
  return true;
 }
 function hide(){
  play(false);bar.hidden=true;onTime(null);
 }
 function setOpen(value){
  if(open===value)return;
  open=value;app.classList.toggle('task3-fleet-open',open);
  if(open){onOpen?.();show();}else hide();
 }
 function draw(force=false){
  if(!schedule)return;
  const state=fleetScheduleAt(schedule,elapsed);lastState=state;
  const second=Math.floor(elapsed);range.value=String(elapsed);
  bar.style.setProperty('--played',100*elapsed/schedule.durationSeconds+'%');
  bar.dataset.timeSecond=String(elapsed);bar.dataset.moving=String(state.movingVehicleCount);
  bar.dataset.covered=String(state.coveredBlindSampleIds.length);bar.dataset.firstServed=String(schedule.coverage.everCoveredCount);
  if(force||second!==lastSecond){
   lastSecond=second;
   output.textContent=fleetScheduleClock(schedule,second);
   output.title=`${fleetScheduleClock(schedule,second)} · ${hms(second)} / 总时长 ${hms(schedule.durationSeconds)}`;
   range.setAttribute('aria-valuetext',output.title);
   const ever=schedule.coverage.everCoveredCount;
   label.textContent=`行驶 ${state.movingVehicleCount} 辆 · 当前覆盖 ${state.coveredBlindSampleIds.length}/${schedule.blindSamples.length} · 首次服务 ${ever}`+
    (state.timeSecond===schedule.durationSeconds?' · 本次调度结束':'');
  }
  onTime(state);
 }
 function install(identity,rows){
  const next=JSON.stringify(identity);if(key===next&&schedule===rows)return;
  clear();if(!rows||!rows.vehicles.length)return;
  key=next;schedule=rows;elapsed=0;range.max=String(rows.durationSeconds);range.value='0';
  const boundaries=[...new Set(rows.coverage.intervals.flatMap(row=>[row.startSecond,row.endSecond]))].filter(value=>value>0&&value<rows.durationSeconds);
  const stride=Math.max(1,Math.ceil(boundaries.length/32));
  for(const [index,value] of boundaries.entries()){if(index%stride)continue;const tick=document.createElement('i');tick.style.left=value*100/rows.durationSeconds+'%';ticks.append(tick);}
  if(open)show();else draw(true);
 }
 function update(stamp){
  if(!open||!playing||!schedule)return;
  if(last!==null)elapsed=Math.min(schedule.durationSeconds,elapsed+Math.max(0,stamp-last)*Number(speed.value)/1000);
  last=stamp;draw();if(elapsed===schedule.durationSeconds)play(false);
 }
 button.onclick=()=>{if(!schedule)return;if(!playing&&elapsed===schedule.durationSeconds){elapsed=0;draw(true);}play(!playing);};
 range.oninput=()=>{play(false);elapsed=range.valueAsNumber;draw(true);};
 speed.onchange=()=>{last=null;};
 return {setOpen,clear,install,update,isPlaying:()=>playing,hasSchedule:()=>!!schedule,
  getState:()=>({open,visible:!bar.hidden,key,playing,elapsed,duration:schedule?.durationSeconds??0,speed:Number(speed.value),
   firstServedCount:schedule?.coverage.everCoveredCount??0,movingVehicleCount:lastState?.movingVehicleCount??0,
   coveredBlindSampleIds:[...(lastState?.coveredBlindSampleIds??[])],activeEventIds:[...(lastState?.activeEventIds??[])]})};
}
