import {mountFleetReplay} from './fleet-replay.js';
import {planCrewShifts} from './fleet-shifts.js';
import {mountFleetPlaybackBar} from './fleet-playback-bar.js';
import {buildFleetSchedule,fleetScheduleClock,FLEET_SCHEDULE_DEFAULTS} from './fleet-schedule.js';
import {mountFleetScheduleLayer} from './fleet-schedule-layer.js';

const minuteOf=value=>{
 if(!/^([01]\d|2[0-3]):[0-5]\d$/.test(value))return NaN;
 const [hour,minute]=value.split(':').map(Number);return hour*60+minute;
};
const positionText=position=>position?`东 ${position[0].toFixed(1)} m，南 ${position[2].toFixed(1)} m`:'—';

export function mountFleetPanel(pane,getState,mobileInput,{app,pauseThreat,scene,siteId,visible,focus}){
 const section=document.createElement('section');pane.append(section);
 section.innerHTML=`<button type="button" aria-controls="task3-daily-body" aria-expanded="false" id="task3-daily-toggle">日常部署</button>
 <div id="task3-daily-body" hidden><label>可用警车数量 / 辆<input type="number" min="0" step="1" inputmode="numeric" aria-describedby="task3-fleet-hint" class="fleet-count"></label>
 <p class="hint" id="task3-fleet-hint">车数是硬约束。驻点与覆盖来自当前方案移动补盲最终复核；车辆按停留/转移时隙调度，不再把同时驻点或历史回放当作日常调度。</p>
 <p role="status" class="task3-fleet-status"></p><p class="hint fleet-reference" hidden></p>
 <button type="button" class="fleet-retry" hidden>重新核算</button><p class="fleet-live-coverage" aria-live="polite"></p>
 <label class="task3-main-demo-toggle"><input type="checkbox" class="fleet-main-demo"> 主页面演示警车部署</label>
 <p class="hint fleet-main-demo-hint" role="status">生成车辆排程后可开启主页面演示。</p>
 <div class="fleet-roster" hidden><h4>当前方案完整车辆时刻表</h4><div class="fleet-schedule-list"></div>
 <h4>人员班次（独立辅助估算）</h4><details class="fleet-crew-settings"><summary>调整接班时间、服务时长与班长</summary>
 <label>首班接班时间<input type="time" value="08:00" class="fleet-start"></label>
 <label>连续服务时长 / 小时<input type="number" min="1" max="24" step="1" value="24" class="fleet-hours"></label>
 <label>每班最长 / 小时<input type="number" min="1" max="24" step="1" value="8" class="fleet-shift-hours"></label></details>
 <p class="fleet-staff" aria-live="polite"></p>
 <table class="task3-table fleet-crew-table" aria-label="驻点值守班次"><thead><tr><th>班次</th><th>接班</th><th>交班</th><th>时长</th></tr></thead><tbody></tbody></table>
 <p class="hint">人员班段只用于车组轮换估算，不生成额外覆盖。实际出勤需与值班表核对。</p></div></div>`;
 const toggle=section.firstElementChild,body=toggle.nextElementSibling,input=body.querySelector('.fleet-count');
 const status=body.querySelector('.task3-fleet-status'),reference=body.querySelector('.fleet-reference'),retry=body.querySelector('.fleet-retry'),live=body.querySelector('.fleet-live-coverage');
 const mainDemoInput=body.querySelector('.fleet-main-demo'),mainDemoHint=body.querySelector('.fleet-main-demo-hint');
 const roster=body.querySelector('.fleet-roster'),staff=roster.querySelector('.fleet-staff'),shiftTable=roster.querySelector('.fleet-crew-table'),scheduleList=roster.querySelector('.fleet-schedule-list');
 const replay=mountFleetReplay(body,scene,siteId),mapLayer=mountFleetScheduleLayer(scene);
 let schedule=null,context=null,basis=null,baselineWorker=null,solveWorker=null,timer=null,lastSignature=null,requestSerial=0,lastNotify=0,crewEditing=false,mainDemo=false;
 const eventRows=new Map(),activeRows=new Set();
 const notify=()=>{const now=performance.now();if(now-lastNotify<180)return;lastNotify=now;app.dispatchEvent(new CustomEvent('task3-fleet-update'));};
 const timeline=mountFleetPlaybackBar(app,pauseThreat,state=>{
  if(state)mapLayer.update(state);
  for(const row of activeRows)row.classList.remove('is-active');activeRows.clear();
  if(state)for(const id of state.activeEventIds){const row=eventRows.get(id);if(row){row.classList.add('is-active');activeRows.add(row);}}
  if(state&&schedule){
   live.textContent=`统一时刻 ${fleetScheduleClock(schedule,state.timeSecond)}：当前覆盖 ${state.coveredBlindSampleIds.length}/${schedule.blindSamples.length}，${state.movingVehicleCount} 辆转移中。当前未覆盖 ID：${state.uncoveredBlindSampleIds.join('、')||'无'}。`;
   live.dataset.coveredCount=String(state.coveredBlindSampleIds.length);live.dataset.timeSecond=String(state.timeSecond);
  }
  notify();
 });
 const canMainDemo=()=>!!schedule&&schedule.schema==='fleet-schedule/1'&&schedule.usedVehicleCount>0&&!!getState().fresh&&sameContext(getState());
 function mainDemoReason(){
  if(!schedule)return '生成车辆排程后可开启主页面演示。';
  if(!schedule.usedVehicleCount)return '当前排程没有使用车辆，无法开启主页面演示。';
  if(!sameContext(getState()))return '当前方案、工况或地图已变化，请重新生成车辆排程。';
  if(!getState().fresh)return '当前结果正在更新或已失效，请重新生成车辆排程。';
  return '已开启：离开警车模块或收起任务三面板后，警车与时间轴仍在主地图播放。';
 }
 function syncMainDemo(){
  if(!canMainDemo())mainDemo=false;
  mainDemoInput.checked=mainDemo;mainDemoInput.disabled=!canMainDemo();
  mainDemoHint.textContent=mainDemoReason();
  mainDemoHint.dataset.tone=canMainDemo()?'ready':'warning';
 }
 function applyAnimationVisibility(open){
  const show=!!open||mainDemo;
  mapLayer.setOpen(show);timeline.setOpen(show);
 }
 function stopSolve(){clearTimeout(timer);timer=null;solveWorker?.terminate();solveWorker=null;}
 function stopBaseline(){baselineWorker?.terminate();baselineWorker=null;}
 function clearSchedule(){
  stopSolve();timeline.clear();mapLayer.clear();schedule=null;lastSignature=null;eventRows.clear();activeRows.clear();scheduleList.replaceChildren();live.textContent='';delete live.dataset.coveredCount;delete live.dataset.timeSecond;roster.hidden=!crewEditing;mainDemo=false;syncMainDemo();
 }
 function sameContext(state){
  return context&&context.basePlan===state.basePlan&&context.runId===state.runId&&context.condition===state.condition&&context.summary===state.summary&&context.site===siteId();
 }
 function crewOptions(){
  const startMinute=minuteOf(roster.querySelector('.fleet-start').value),serviceHours=roster.querySelector('.fleet-hours').valueAsNumber,maxShiftHours=roster.querySelector('.fleet-shift-hours').valueAsNumber;
  if(!Number.isSafeInteger(startMinute))throw Error('请输入有效的接班时间。');
  if(!Number.isSafeInteger(maxShiftHours)||maxShiftHours<1||maxShiftHours>24)throw Error('每班上限应为 1 至 24 的整小时数。');
  return {startMinute,serviceHours,maxShiftHours};
 }
 function signature(state,available,options){return JSON.stringify([siteId(),state.runId,state.planId,state.condition,available,options]);}
 function getEstimate(){
  const state=getState();if(!schedule||!state.fresh||!sameContext(state)||schedule.availableVehicleCount!==input.valueAsNumber)return null;
  return {...schedule,runId:schedule.identity?.runId??null,planId:schedule.identity?.planId??null,conditionId:schedule.identity?.conditionId??null,
   available:schedule.availableVehicleCount,used:schedule.usedVehicleCount,covered:schedule.coverage.everCoveredCount,total:schedule.blindSamples.length,
   reachable:schedule.stations.reduce((set,station)=>{for(const id of station.coverSampleIds)set.add(id);return set;},new Set()).size,
   ceilingCars:schedule.theoreticalVehicleCount,minimumProven:schedule.theoreticalMinimumProven,optimal:schedule.optimization.stationSelectionOptimal};
 }
 function renderCrew(){
  roster.hidden=!schedule?.usedVehicleCount;if(roster.hidden)return;
  const options=crewOptions(),result=planCrewShifts({start:roster.querySelector('.fleet-start').value,serviceHours:options.serviceHours,maxShiftHours:options.maxShiftHours,used:schedule.usedVehicleCount,available:schedule.availableVehicleCount});
  staff.textContent=`每班在岗 ${schedule.usedVehicleCount} 辆，另有 ${result.reserve} 辆可备勤。共需 ${result.crewShifts} 个车组班次；行驶与停留以逐车时刻表为准。`;
  const rows=shiftTable.tBodies[0];rows.replaceChildren();
  result.shifts.forEach(({begin,end},index)=>{
   const row=rows.insertRow(),length=end-begin,clock=minute=>{const day=minute>=1440?'次日 ':'',value=minute%1440;return day+String(Math.floor(value/60)).padStart(2,'0')+':'+String(value%60).padStart(2,'0');};
   for(const value of [index+1,clock(begin),clock(end),Math.floor(length/60)+' 小时'+(length%60?' '+length%60+' 分':'')])row.insertCell().textContent=value;
  });
 }
 function explanationFor(event){
  if(event.kind==='transfer')return event.explanation.text;
  const value=event.explanation;
  return `${value.text} 覆盖 ${value.coveredCount} 个（权重 ${value.coveredWeight}，核心 ${value.coreCoveredCount}）；本节点首次服务 ${value.newlyCoveredCount} 个（权重 ${value.newlyCoveredWeight}）。${value.dataNote}`;
 }
 function renderTimetable(){
  eventRows.clear();activeRows.clear();scheduleList.replaceChildren();
  for(const vehicle of schedule.vehicles){
   const details=document.createElement('details');details.className='fleet-vehicle-schedule';details.open=schedule.vehicles.length===1;
   const summary=document.createElement('summary');summary.textContent=`${vehicle.id} · ${vehicle.presetId} · ${vehicle.events.length} 个连续节点`;details.append(summary);
   const table=document.createElement('table');table.className='task3-table fleet-timetable';table.setAttribute('aria-label',`${vehicle.id} 完整时刻表`);
   table.innerHTML='<thead><tr><th>序</th><th>状态</th><th>到达/开始</th><th>离开/结束</th><th>位置与路线</th><th>服务盲点</th><th>实际行驶</th><th>节点解释</th></tr></thead><tbody></tbody>';
   const tbody=table.tBodies[0];
   for(const event of vehicle.events){
    const row=tbody.insertRow();row.dataset.eventId=event.id;row.dataset.vehicleId=vehicle.id;eventRows.set(event.id,row);
    row.insertCell().textContent=event.sequence;row.insertCell().textContent=event.kind==='dwell'?'停留服务':'转移（不服务）';
    row.insertCell().textContent=fleetScheduleClock(schedule,event.startSecond);row.insertCell().textContent=fleetScheduleClock(schedule,event.endSecond);
    row.insertCell().textContent=event.kind==='dwell'?`${event.siteId} · ${positionText(event.position)}`:`${event.fromSiteId} → ${event.toSiteId} · ${event.route.kind} · ${positionText(event.fromPosition)} → ${positionText(event.toPosition)}`;
    const service=row.insertCell();service.textContent=event.kind==='dwell'?`${event.blindSampleIds.length} 个：${event.blindSampleIds.join('、')||'无'}；首次：${event.newlyCoveredBlindSampleIds.join('、')||'无'}`:'转移期间无驻点覆盖';
    row.insertCell().textContent=event.kind==='transfer'?`${event.distanceM.toFixed(3)} m / ${event.travelSeconds.toFixed(3)} s`:'0 m / 0 s';
    row.insertCell().textContent=explanationFor(event);
   }
   details.append(table);scheduleList.append(details);
  }
 }
 function renderResult(state,result){
  crewEditing=false;schedule=result;const {availableVehicleCount:available,usedVehicleCount:used,reserveVehicleCount:reserve,theoreticalVehicleCount:theory,coverage}=result;
  const requirement=result.theoreticalMinimumProven?`理论最少需要 ${theory} 辆`:`已找到使用 ${theory} 辆的可行驻点组合，最少车数尚未证明`;
  status.textContent=`${state.name} · 可用 ${available} 辆，使用 ${used} 辆，余量 ${reserve} 辆；${requirement}（仅可同时覆盖的原始盲点）。初始采样盲点 ${coverage.totalBlindCount} 个，本次排班至少服务 ${coverage.everCoveredCount} 个，从未服务 ${coverage.remainingSampleIds.length} 个。`;
  const details=[`当前状态：${{scheduled:'全部可服务盲点已排入至少一次停留',partial:'部分盲点仍未服务',infeasible:'当前输入不可行','no-vehicles':'零车辆，仅保留原盲点','no-blindspots':'当前工况零盲点'}[result.status]??result.status}。`,
   `峰值同时覆盖 ${coverage.peakCoveredCount} 个；逐时段覆盖、首次服务与剩余 ID 均由真实 schedule 重算。`,
   '路线是无道路数据时的直线几何代理，30 km/h 是通用排班假设；未使用或虚构人流、道路可达和现实管制数据。',
   `开源求解器 highs-js/HiGHS（MIT），highs@1.16.0，源码提交 ${result.optimization.sourceCommit}，包完整性 ${result.optimization.artifactIntegrity}；复现：${result.optimization.reproduce}。`,
   'HiGHS 只负责驻点组合；后续逐车路线是确定性启发式，未证明全局最优。',...result.infeasibleReasons];
  if(!result.optimization.stationSelectionOptimal)details.push('驻点求解达到时限，当前组合是已验证可行值，不称为最优。');
  if(basis?.message&&coverage.totalBlindCount>0)details.push(basis.message);
  reference.textContent=details.join(' ');reference.hidden=false;retry.hidden=true;
  renderTimetable();renderCrew();mapLayer.install(result);
  timeline.install(signature(state,available,crewOptions()),result);
  syncMainDemo();applyAnimationVisibility(!body.hidden&&visible());notify();
 }
 function failed(message){
  clearSchedule();stopBaseline();status.textContent=message;reference.hidden=true;retry.hidden=false;notify();
 }
 function prepare(state){
  if(baselineWorker)return;
  const instance=new Worker(new URL('./worker.js',import.meta.url),{type:'module'}),requestId=++requestSerial;baselineWorker=instance;
  instance.onmessage=({data})=>{
   if(instance!==baselineWorker||data.requestId&&data.requestId!==requestId)return;
   if(data.type==='error'){failed(data.message);return;}
   if(data.type==='mobile-progress'){
    const labels={search:'检查候选驻点', 'fine-search':'细查剩余采样点','area-search':'核验本次范围内的地表网格',select:'复核车载设备',recalculate:'复核覆盖矩阵'};
    status.textContent=(labels[data.value.stage]??'正在复核')+`（${data.value.completed}/${data.value.total}）`;return;
   }
   if(data.type==='fleet-baseline'){stopBaseline();basis=data.summary;refresh(true);}
  };
  instance.onerror=()=>{if(instance===baselineWorker)failed('当前方案的驻点复核失败。');};
  instance.postMessage({type:'fleet-baseline',requestId,...mobileInput(state.basePlan)});
 }
 function solve(state,available,options){
  const request={identity:{siteId:siteId(),runId:state.runId,planId:state.planId,conditionId:state.condition},available,blindSamples:state.blindSamples,
   beforeBlindCount:state.blindCount,startMinute:options.startMinute,serviceHours:options.serviceHours,dwellSeconds:FLEET_SCHEDULE_DEFAULTS.dwellSeconds,speedMps:FLEET_SCHEDULE_DEFAULTS.speedMps};
  if(!state.blindCount){try{renderResult(state,buildFleetSchedule(null,{...request,stations:[]}));}catch(error){failed(error.message);}return;}
  if(!basis){prepare(state);return;}
  if(basis.beforeBlindCount!==state.blindCount){failed('当前工况与驻点复核的盲点总数不一致，请重新生成方案。');return;}
  const covered=new Set((basis.selected??[]).flatMap(station=>station.coverSampleIds??[]));
  if(covered.size!==basis.beforeBlindCount-basis.afterBlindCount){failed('驻点完整覆盖清单与最终工况复核不一致，请重新核算移动补盲。');return;}
  const instance=new Worker(new URL('./fleet-worker.js',import.meta.url),{type:'module'}),requestId=++requestSerial;solveWorker=instance;
  instance.onmessage=({data})=>{
   if(instance!==solveWorker||data.requestId!==requestId)return;stopSolve();
   if(data.error){failed(data.error);return;}
   const result=data.result;
   if(result.identity.siteId!==request.identity.siteId||result.identity.runId!==request.identity.runId||result.identity.planId!==request.identity.planId||result.identity.conditionId!==request.identity.conditionId){failed('调度身份与当前方案不一致。');return;}
   renderResult(state,result);
  };
  instance.onerror=()=>{if(instance===solveWorker)failed('车辆调度求解器加载失败。');};
  instance.postMessage({type:'fleet-schedule',requestId,...request,stations:basis.selected??[]});
 }
 function refresh(force=false){
  const open=!body.hidden&&visible(),state=getState(),available=input.valueAsNumber;
  replay.refresh(open);
  if(!sameContext(state)||!state.fresh){
   crewEditing=false;mainDemo=false;clearSchedule();stopBaseline();basis=state.summary??null;context={...state,site:siteId()};
  }
  syncMainDemo();
  if(!open){
   crewEditing=false;stopSolve();stopBaseline();
   // 面板收起或离开警车模块只暂停面板内后台任务；同身份调度保留，
   // 主页面演示开启时地图与时间轴继续运行，关闭时仅隐藏动画层。
   applyAnimationVisibility(false);
   notify();
   return;
  }
  applyAnimationVisibility(true);
  if(!state.fresh){status.textContent=state.pending?'正在复核不限量警车部署，完成后可重新调度。':'请先用当前参数生成方案。';return;}
  if(!Number.isSafeInteger(available)||available<0){clearSchedule();status.textContent=input.value?'请输入非负整数。':'请输入可用警车数量。';return;}
  let options,nextSignature;
  try{options=crewOptions();nextSignature=signature(state,available,options);}catch(error){clearSchedule();status.textContent=error.message;return;}
  if(!force&&schedule&&lastSignature===nextSignature)return;
  if(lastSignature===nextSignature&&solveWorker)return;
  clearSchedule();lastSignature=nextSignature;retry.hidden=true;reference.hidden=true;
  status.textContent=state.blindCount?(basis?'正在生成限额车辆的停留、转移与覆盖时间表…':'正在准备当前方案的真实驻点与完整覆盖数据…'):'当前工况没有采样盲点，正在生成零需求调度。';
  timer=setTimeout(()=>{timer=null;try{solve(state,available,options);}catch(error){failed(error.message);}},180);
 }
 toggle.onclick=()=>{body.hidden=!body.hidden;toggle.setAttribute('aria-expanded',String(!body.hidden));refresh(false);if(!body.hidden)input.focus();};
 retry.onclick=()=>{basis=getState().summary??basis;refresh(true);};
 input.oninput=()=>{crewEditing=false;refresh(true);};
 roster.addEventListener('input',event=>{if(event.target.matches('.fleet-start,.fleet-hours,.fleet-shift-hours')){crewEditing=true;refresh(true);}});
 mainDemoInput.onchange=()=>{
  if(mainDemoInput.checked&&!canMainDemo()){mainDemoInput.checked=false;syncMainDemo();return;}
  mainDemo=mainDemoInput.checked;
  // 开启主页面演示时暂停冲突的威胁播放；关闭时只停止警车，不自动启动其它动画。
  if(mainDemo){
   pauseThreat?.();
   const positions=(schedule?.stations??[]).map(station=>station.position).filter(position=>Array.isArray(position));
   if(positions.length&&typeof focus==='function'){
    const xs=positions.map(position=>position[0]),zs=positions.map(position=>position[2]),ys=positions.map(position=>position[1]);
    const center=[(Math.min(...xs)+Math.max(...xs))/2,(Math.min(...ys)+Math.max(...ys))/2,(Math.min(...zs)+Math.max(...zs))/2];
    const span=Math.max(1200,Math.min(3000,Math.max(Math.max(...xs)-Math.min(...xs),Math.max(...zs)-Math.min(...zs))*2.4));
    focus(center,span);
   }
  }
  syncMainDemo();applyAnimationVisibility(!body.hidden&&visible());notify();
 };
 return {refresh,getEstimate,getSchedule:()=>schedule,isPlaying:()=>timeline.isPlaying(),update(stamp){timeline.update(stamp);replay.update(stamp);notify();},
  getDiagnostics:()=>({schema:schedule?.schema??null,status:schedule?.status??'empty',available:schedule?.availableVehicleCount??null,used:schedule?.usedVehicleCount??0,
   theoreticalVehicleCount:schedule?.theoreticalVehicleCount??null,reserve:schedule?.reserveVehicleCount??null,everCoveredCount:schedule?.coverage.everCoveredCount??0,
   remainingSampleIds:[...(schedule?.coverage.remainingSampleIds??[])],globalOptimalProven:schedule?.optimization.globalOptimalProven??false,
   identity:schedule?.identity??null,retained:!!schedule,
   mainDemo:{enabled:mainDemo,available:canMainDemo(),reason:mainDemoReason()},
   timeline:timeline.getState(),map:mapLayer.diagnostics(),workers:{baseline:!!baselineWorker,solve:!!solveWorker}})};
}
