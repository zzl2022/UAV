import {estimateFleetCoverage} from './fleet-capacity.js';

export const FLEET_SCHEDULE_SCHEMA='fleet-schedule/1';
export const FLEET_SCHEDULE_DEFAULTS={dwellSeconds:7200,speedMps:30/3.6};
export const FLEET_SOLVER_PROVENANCE={
 package:'highs',version:'1.16.0',license:'MIT',
 wrapperRepository:'https://github.com/lovasoa/highs-js',solverRepository:'https://github.com/ERGO-Code/HiGHS',
 sourceCommit:'873198322c76781c26066f6997c752ea13ff59ef',sourceURL:'https://github.com/lovasoa/highs-js/commit/873198322c76781c26066f6997c752ea13ff59ef',
 artifactIntegrity:'sha512-Xo6becljpv6y1lYKwAOtqv6YDtCKxXWk/84Ik5dnol2BBqNv3T4wShd93a9Tv6vdMoY9Pn8y4zJ5yj3idRrY4g==',
 reproduce:'npm ci && node --test tests/task3_fleet_schedule.test.js'
};
const EPS=1e-6;
const unique=values=>[...new Set(values)];
const near=(a,b)=>Math.abs(a-b)<=EPS*Math.max(1,Math.abs(a),Math.abs(b));
const positionValid=p=>Array.isArray(p)&&p.length===3&&p.every(Number.isFinite);
const sampleWeight=sample=>sample.weight;

export function routeDistanceM(route){
 if(!route||!Array.isArray(route.positions)||route.positions.length<2||route.positions.some(p=>!positionValid(p)))return NaN;
 let distance=0;
 for(let i=1;i<route.positions.length;i++)distance+=Math.hypot(...route.positions[i].map((v,k)=>v-route.positions[i-1][k]));
 return distance;
}

function normalizeInput({blindSamples,stations}){
 if(!Array.isArray(blindSamples)||!Array.isArray(stations))throw Error('调度缺少原始盲点或移动驻点数据。');
 const samples=blindSamples.map((sample,index)=>{
  if(!sample||typeof sample.id!=='string'||!sample.id||!positionValid(sample.position)||!Number.isFinite(sample.weight)||sample.weight<=0)
   throw Error(`第 ${index+1} 个原始盲点缺少有效 ID、位置或核心权重。`);
  return {id:sample.id,position:[...sample.position],core:!!sample.core,weight:sample.weight};
 });
 if(new Set(samples.map(sample=>sample.id)).size!==samples.length)throw Error('原始盲点 ID 必须唯一。');
 const sampleIds=new Set(samples.map(sample=>sample.id)),sampleOrder=new Map(samples.map((sample,index)=>[sample.id,index]));
 const stops=stations.map((station,index)=>{
  if(!station||typeof station.siteId!=='string'||!station.siteId||typeof station.deviceId!=='string'||!station.deviceId||typeof station.presetId!=='string'||!station.presetId||!positionValid(station.position))
   throw Error(`第 ${index+1} 个移动驻点缺少真实站点、设备、预设或位置。`);
  if(!Array.isArray(station.coverSampleIds))throw Error(`移动驻点 ${station.siteId} 缺少最终复核的 coverSampleIds，请重新核算移动补盲。`);
  if(new Set(station.coverSampleIds).size!==station.coverSampleIds.length||station.coverSampleIds.some(id=>!sampleIds.has(id)))
   throw Error(`移动驻点 ${station.siteId} 的覆盖 ID 与当前原始盲点不一致。`);
  const mountHeightM=station.mountHeightM??2;
  if(!Number.isFinite(mountHeightM)||mountHeightM<0)throw Error('车载挂载高度无效。');
  const vehiclePosition=[station.position[0],station.position[1]-mountHeightM,station.position[2]];
  return {siteId:station.siteId,deviceId:station.deviceId,presetId:station.presetId,position:[...station.position],vehiclePosition,
   frequencyGHz:station.frequencyGHz??null,mountHeightM,searchPhase:station.searchPhase??null,anchorSampleId:station.anchorSampleId??null,
   roadReachabilityVerified:station.roadReachabilityVerified===true,
   coverSampleIds:[...station.coverSampleIds].sort((a,b)=>sampleOrder.get(a)-sampleOrder.get(b))};
 });
 if(new Set(stops.map(stop=>stop.siteId)).size!==stops.length||new Set(stops.map(stop=>stop.deviceId)).size!==stops.length)
  throw Error('移动驻点与来源设备 ID 必须分别唯一。');
 return {samples,stops};
}

function makeGroups(samples,stops){
 const groups=new Map();
 samples.forEach((sample,index)=>{
  const cars=[];stops.forEach((stop,car)=>{if(stop.coverSampleIds.includes(sample.id))cars.push(car);});
  const key=cars.join(',');if(!groups.has(key))groups.set(key,{cars,count:0,sampleIds:[]});
  const group=groups.get(key);group.count++;group.sampleIds.push(sample.id);
 });
 return [...groups.values()];
}

function emptyAllocation(total){
 return {total,reachable:0,ceilingCars:0,minimumProven:true,selectedVehicleIndices:[],covered:0,used:0,optimal:true};
}

function overlaps(aStart,aEnd,bStart,bEnd){return aStart<bEnd-EPS&&bStart<aEnd-EPS;}

export function buildFleetSchedule(solver,input){
 const {identity={},available,beforeBlindCount=input.blindSamples?.length,startMinute=480,serviceHours=8,
  dwellSeconds=FLEET_SCHEDULE_DEFAULTS.dwellSeconds,speedMps=FLEET_SCHEDULE_DEFAULTS.speedMps}=input??{};
 if(!Number.isSafeInteger(available)||available<0)throw Error('可用警车数量必须是非负整数。');
 if(!Number.isSafeInteger(startMinute)||startMinute<0||startMinute>=1440)throw Error('调度开始时间无效。');
 if(!Number.isSafeInteger(serviceHours)||serviceHours<1||serviceHours>24)throw Error('连续服务时长应为 1 至 24 的整小时数。');
 const durationSeconds=serviceHours*3600;
 if(!Number.isFinite(dwellSeconds)||dwellSeconds<=0||dwellSeconds>durationSeconds||!Number.isFinite(speedMps)||speedMps<=0)throw Error('停留时隙与车速必须为有效正数。');
 const {samples,stops}=normalizeInput(input??{});
 if(beforeBlindCount!==samples.length)throw Error('调度盲点与当前工况原始覆盖矩阵不一致。');
 const groups=makeGroups(samples,stops);
 const allocation=!samples.length?emptyAllocation(0):estimateFleetCoverage(solver,{available,totalCars:stops.length,groups,beforeBlindCount:samples.length});
 const schedule={
  schema:FLEET_SCHEDULE_SCHEMA,identity:{siteId:identity.siteId??null,runId:identity.runId??null,planId:identity.planId??null,conditionId:identity.conditionId??null},
  status:'scheduled',availableVehicleCount:available,usedVehicleCount:allocation.used,reserveVehicleCount:available-allocation.used,
  theoreticalVehicleCount:allocation.ceilingCars,theoreticalMinimumProven:allocation.minimumProven,
  theoreticalScope:'覆盖全部可由已复核驻点服务的原始采样盲点；不是连续空间无死角证明',
  parameters:{startMinute,serviceHours,dwellSeconds,speedMps},durationSeconds,blindSamples:samples,stations:stops,vehicles:[],
  dataSources:{
   sites:'mobile-repair.summary.selected：当前方案、当前工况经地形/覆盖/EMC 复核的移动驻点',
   coverage:'mobile-repair 最终逐设备覆盖矩阵对应的 selected.coverSampleIds；调度统计由本 schedule 的停留事件重新计算',
   roads:{status:'unavailable',used:false,routeKind:'straight-line-geometric-proxy',note:'当前输入没有道路网与可达性数据；路线仅是车辆地表位置的直线几何代理，不代表道路可通行。'},
   travelTime:{source:'generic-scheduling-assumption',speedMps,note:`按 ${speedMps.toFixed(3)} m/s（30 km/h 通用排班假设）由路线几何长度计算，不是实测路况。`},
   demand:{status:'unavailable',used:false,note:'未提供分时段人流或出行实测；目标仅使用原始盲点核心权重，不生成人流结论。'},
   serviceWindows:{source:'deterministic-generic-slots',dwellSeconds,note:'停留时隙为单节点停留上限，用于方案内比较，不是现实勤务时间窗或许可。'}
  },
  optimization:{
   ...FLEET_SOLVER_PROVENANCE,stationSelectionOptimal:allocation.optimal,stationSelectionStatus:allocation.optimal?'optimal':'feasible-not-proven-optimal',
   routeMethod:'deterministic-time-slot-greedy',globalOptimalProven:false,
   note:'HiGHS 仅求解同时驻点覆盖与理论车数；逐车后续路线由确定性候选时隙构造。即使驻点模型最优，也不代表时空路线全局最优。'
  },
  assumptions:[
   '每辆车从排班开始即位于其首个复核驻点；未知的历史到场过程不伪造成已计算路线。',
   '车辆只转移到与自身雷达预设一致的复核驻点，不借用其他预设的覆盖结论。',
   '同一驻点同一时间最多停留一辆车；转移期间不提供驻点覆盖。',
   '单节点停留不超过设定上限；无新增覆盖时在兼容驻点间轮换或分段重复驻守，不把一个驻点延长到排班结束。',
   '全部覆盖量均指当前方案的原始采样盲点，不代表连续空间无死角。'
  ],infeasibleReasons:[]
 };
 const bySample=new Map(samples.map(sample=>[sample.id,sample])),served=new Set(),reservations=new Map(stops.map(stop=>[stop.siteId,[]]));
 const totalWeight=ids=>ids.reduce((sum,id)=>sum+(bySample.get(id)?.weight??0),0);
 const addStop=(vehicle,station,start,end,initial,candidateCount=0)=>{
  const newly=served?station.coverSampleIds.filter(id=>!served.has(id)):[];
  const coreCount=station.coverSampleIds.filter(id=>bySample.get(id)?.core).length;
  const stop={id:`${vehicle.id}-stop-${vehicle.events.filter(event=>event.kind==='dwell').length+1}`,kind:'dwell',vehicleId:vehicle.id,
   sequence:vehicle.events.length+1,siteId:station.siteId,sourceDeviceId:station.deviceId,presetId:station.presetId,
   position:[...station.vehiclePosition],sensorPosition:[...station.position],arrivalSecond:start,departureSecond:end,startSecond:start,endSecond:end,
   travelSeconds:0,blindSampleIds:[...station.coverSampleIds],newlyCoveredBlindSampleIds:[...newly],route:null,
   explanation:{source:'mobile-repair-final-coverage',coveredCount:station.coverSampleIds.length,coveredWeight:totalWeight(station.coverSampleIds),
    coreCoveredCount:coreCount,newlyCoveredCount:newly.length,newlyCoveredWeight:totalWeight(newly),candidateCount,
    serviceWindowSource:'deterministic-generic-slots',
    text:initial?'排班开始即位于该真实复核驻点；覆盖清单来自该驻点最终 coverSampleIds。':newly.length?`在 ${candidateCount} 个兼容且不冲突的候选中，按新增核心加权收益、转移耗时和站点 ID 确定性选择。`:'无新增覆盖候选时，按轮换规则继续驻守或转移至兼容驻点。',
    dataNote:'服务窗为通用排班时隙；没有人流实测或现实管制含义。'}};
  vehicle.events.push(stop);reservations.get(station.siteId).push(stop);for(const id of station.coverSampleIds)served.add(id);return stop;
 };
 allocation.selectedVehicleIndices.forEach((stationIndex,index)=>{
  const station=stops[stationIndex],vehicle={id:`fleet-vehicle-${index+1}`,sourceDeviceId:station.deviceId,presetId:station.presetId,events:[]};
  schedule.vehicles.push(vehicle);addStop(vehicle,station,0,Math.min(dwellSeconds,durationSeconds),true);
 });
 let guard=0;
 while(schedule.vehicles.some(vehicle=>vehicle.events.at(-1).departureSecond<durationSeconds-EPS)){
  if(++guard>stops.length*samples.length*1000+10000)throw Error('调度状态推进异常，已停止生成。');
  const active=schedule.vehicles.filter(vehicle=>vehicle.events.at(-1).departureSecond<durationSeconds-EPS)
   .sort((a,b)=>a.events.at(-1).departureSecond-b.events.at(-1).departureSecond||a.id.localeCompare(b.id));
  const vehicle=active[0],current=vehicle.events.at(-1),from=stops.find(stop=>stop.siteId===current.siteId),depart=current.departureSecond;
  const candidates=[];
  for(const target of stops){
   if(target.siteId===from.siteId||target.presetId!==vehicle.presetId)continue;
   const route={kind:'straight-line-geometric-proxy',positions:[[...current.position],[...target.vehiclePosition]],roadDataUsed:false,source:'geometry-only'};
   const distanceM=routeDistanceM(route);if(!(distanceM>EPS))continue;
   const travelSeconds=distanceM/speedMps,arrival=depart+travelSeconds,end=arrival+dwellSeconds;
   if(end>durationSeconds+EPS)continue;
   const booked=reservations.get(target.siteId);
   if(booked.some(stop=>overlaps(arrival,end,stop.arrivalSecond,stop.departureSecond)))continue;
   const newly=target.coverSampleIds.filter(id=>!served.has(id));
   candidates.push({target,route,distanceM,travelSeconds,arrival,end,newly,newWeight:totalWeight(newly),coreGain:newly.filter(id=>bySample.get(id)?.core).length,totalWeight:totalWeight(target.coverSampleIds)});
  }
  candidates.sort((a,b)=>b.newWeight-a.newWeight||b.coreGain-a.coreGain||b.newly.length-a.newly.length||b.totalWeight-a.totalWeight||a.travelSeconds-b.travelSeconds||a.target.siteId.localeCompare(b.target.siteId));
  const feasible=candidates.filter(candidate=>candidate.newly.length),chosen=feasible[0]??candidates[0];
  if(!chosen){
   const start=current.departureSecond,end=Math.min(start+dwellSeconds,durationSeconds);
   if(end>start+EPS)addStop(vehicle,from,start,end,false,0);
   else{current.departureSecond=durationSeconds;current.endSecond=durationSeconds;}
   continue;
  }
  const transfer={id:`${vehicle.id}-transfer-${vehicle.events.filter(event=>event.kind==='transfer').length+1}`,kind:'transfer',vehicleId:vehicle.id,
   sequence:vehicle.events.length+1,fromSiteId:from.siteId,toSiteId:chosen.target.siteId,fromPosition:[...current.position],toPosition:[...chosen.target.vehiclePosition],
   departureSecond:depart,arrivalSecond:chosen.arrival,startSecond:depart,endSecond:chosen.arrival,
   travelSeconds:chosen.travelSeconds,distanceM:chosen.distanceM,blindSampleIds:[],route:chosen.route,
   explanation:{source:'geometry-and-generic-speed',distanceM:chosen.distanceM,speedMps,travelSeconds:chosen.travelSeconds,
    newCoverageWeight:chosen.newWeight,candidateCount:candidates.length,roadDataUsed:false,
    text:`从 ${from.siteId} 到 ${chosen.target.siteId}：几何代理路线 ${chosen.distanceM.toFixed(3)} m，按 ${speedMps.toFixed(3)} m/s 计算 ${chosen.travelSeconds.toFixed(3)} s；无道路或实测人流数据。`}};
  vehicle.events.push(transfer);addStop(vehicle,chosen.target,chosen.arrival,chosen.end,false,candidates.length);
 }
 const reachable=samples.filter(sample=>stops.some(stop=>stop.coverSampleIds.includes(sample.id))).map(sample=>sample.id);
 if(!samples.length)schedule.status='no-blindspots';
 else if(!available)schedule.status='no-vehicles';
 else if(!reachable.length){schedule.status='infeasible';schedule.infeasibleReasons.push('当前原始盲点没有任何通过最终覆盖复核的移动驻点。');}
 else if(!schedule.vehicles.length){schedule.status='infeasible';schedule.infeasibleReasons.push('车辆数或兼容驻点不足，无法形成停留。');}
 schedule.coverage=recalculateFleetSchedule(schedule);
 if(schedule.coverage.remainingSampleIds.length&&schedule.status==='scheduled')schedule.status='partial';
 if(reachable.length!==samples.length)schedule.infeasibleReasons.push(`${samples.length-reachable.length} 个原始盲点不在任何复核驻点的真实覆盖清单中，时间调度不能消除。`);
 const errors=auditFleetSchedule(schedule);if(errors.length)throw Error('生成的车辆调度未通过一致性校验：'+errors.join('；'));
 return schedule;
}

export function auditFleetSchedule(schedule){
 const errors=[];
 if(schedule?.schema!==FLEET_SCHEDULE_SCHEMA)return ['调度 schema 不兼容'];
 const available=schedule.availableVehicleCount,duration=schedule.durationSeconds,speed=schedule.parameters?.speedMps,dwell=schedule.parameters?.dwellSeconds;
 if(!Number.isSafeInteger(available)||available<0)return ['可用车数不是非负整数'];
 if(!Array.isArray(schedule.vehicles)||schedule.vehicles.length>available)return ['实际车辆超过用户硬约束'];
 if(schedule.usedVehicleCount!==schedule.vehicles.length||schedule.reserveVehicleCount!==available-schedule.vehicles.length)errors.push('实际车数或余量不一致');
 const stationById=new Map((schedule.stations??[]).map(station=>[station.siteId,station])),sampleById=new Map((schedule.blindSamples??[]).map(sample=>[sample.id,sample]));
 const vehicleIds=new Set(),eventIds=new Set(),allStops=[];
 for(const vehicle of schedule.vehicles??[]){
  if(!vehicle.id||vehicleIds.has(vehicle.id))errors.push('车辆 ID 缺失或重复');vehicleIds.add(vehicle.id);
  let previousEnd=0;
  vehicle.events?.forEach((event,index)=>{
   if(!event.id||eventIds.has(event.id))errors.push(`${vehicle.id} 的事件 ID 缺失或重复`);eventIds.add(event.id);
   if(event.vehicleId!==vehicle.id||event.sequence!==index+1||!Number.isFinite(event.startSecond)||!Number.isFinite(event.endSecond)||!near(event.startSecond,previousEnd))errors.push(`${vehicle.id} 的事件顺序或时间不连贯`);
   if(event.endSecond<event.startSecond-EPS||event.startSecond<-EPS||event.endSecond>duration+EPS)errors.push(`${vehicle.id} 存在时间重叠或越界`);
   previousEnd=event.endSecond;
   if(event.kind==='dwell'){
    const station=stationById.get(event.siteId);allStops.push(event);
    if(!station||station.presetId!==vehicle.presetId||!positionValid(event.position)||event.position.some((v,k)=>!near(v,station.vehiclePosition[k])))errors.push(`${event.id} 的驻点、预设或位置不合法`);
    if(!near(event.arrivalSecond,event.startSecond)||!near(event.departureSecond,event.endSecond)||event.endSecond<=event.startSecond)errors.push(`${event.id} 的到达/离开时间无效`);
    if(!Number.isFinite(dwell)||dwell<=0||event.endSecond-event.startSecond>dwell+EPS)errors.push(`${event.id} 的停留超过单节点上限`);
    if(!Array.isArray(event.blindSampleIds)||event.blindSampleIds.some(id=>!sampleById.has(id))||!station||JSON.stringify(event.blindSampleIds)!==JSON.stringify(station.coverSampleIds))errors.push(`${event.id} 的服务盲点与最终驻点覆盖不一致`);
   }else if(event.kind==='transfer'){
    const distance=routeDistanceM(event.route),from=stationById.get(event.fromSiteId),to=stationById.get(event.toSiteId);
    if(!from||!to||from.presetId!==vehicle.presetId||to.presetId!==vehicle.presetId)errors.push(`${event.id} 的路线端点或预设不合法`);
    if(!near(event.departureSecond,event.startSecond)||!near(event.arrivalSecond,event.endSecond)||!near(distance,event.distanceM)||!near(event.travelSeconds,distance/speed)||!near(event.travelSeconds,event.endSecond-event.startSecond))errors.push(`${event.id} 的路线距离、行驶时间或到达时间不一致`);
    if(distance>EPS&&event.endSecond<=event.startSecond)errors.push(`${event.id} 存在瞬移`);
   }else errors.push(`${vehicle.id} 包含未知事件类型`);
  });
  if(vehicle.events?.length&&!near(previousEnd,duration))errors.push(`${vehicle.id} 未覆盖完整排班时段`);
 }
 for(const [siteId] of stationById){
  const stops=allStops.filter(stop=>stop.siteId===siteId).sort((a,b)=>a.arrivalSecond-b.arrivalSecond);
  for(let i=1;i<stops.length;i++)if(overlaps(stops[i-1].arrivalSecond,stops[i-1].departureSecond,stops[i].arrivalSecond,stops[i].departureSecond))errors.push(`驻点 ${siteId} 被多车同时占用`);
 }
 return unique(errors);
}

export function recalculateFleetSchedule(schedule){
 const errors=auditFleetSchedule(schedule);if(errors.length)throw Error(errors.join('；'));
 const samples=schedule.blindSamples,byId=new Map(samples.map(sample=>[sample.id,sample])),allIds=samples.map(sample=>sample.id);
 const stops=schedule.vehicles.flatMap(vehicle=>vehicle.events.filter(event=>event.kind==='dwell'));
 const boundaries=unique([0,schedule.durationSeconds,...stops.flatMap(stop=>[stop.arrivalSecond,stop.departureSecond])]).sort((a,b)=>a-b);
 const intervals=[],sampleCoverageSeconds=Object.fromEntries(allIds.map(id=>[id,0]));let weightedCoveredSeconds=0;
 const totalWeight=samples.reduce((sum,sample)=>sum+sample.weight,0);
 for(let i=0;i+1<boundaries.length;i++){
  const startSecond=boundaries[i],endSecond=boundaries[i+1];if(endSecond-startSecond<EPS)continue;
  const middle=(startSecond+endSecond)/2,activeStops=stops.filter(stop=>stop.arrivalSecond<=middle+EPS&&stop.departureSecond>middle+EPS);
  const coveredBlindSampleIds=allIds.filter(id=>activeStops.some(stop=>stop.blindSampleIds.includes(id))),uncoveredBlindSampleIds=allIds.filter(id=>!coveredBlindSampleIds.includes(id));
  const weighted=coveredBlindSampleIds.reduce((sum,id)=>sum+byId.get(id).weight,0),length=endSecond-startSecond;
  for(const id of coveredBlindSampleIds)sampleCoverageSeconds[id]+=length;
  weightedCoveredSeconds+=weighted*length;
  intervals.push({startSecond,endSecond,coveredBlindSampleIds,uncoveredBlindSampleIds,coveredCount:coveredBlindSampleIds.length,
   weightedCovered:weighted,activeStops:activeStops.map(stop=>({vehicleId:stop.vehicleId,siteId:stop.siteId,eventId:stop.id}))});
 }
 const everCoveredSampleIds=allIds.filter(id=>stops.some(stop=>stop.blindSampleIds.includes(id))),remainingSampleIds=allIds.filter(id=>!everCoveredSampleIds.includes(id));
 return {totalBlindCount:allIds.length,everCoveredSampleIds,remainingSampleIds,everCoveredCount:everCoveredSampleIds.length,
  peakCoveredCount:intervals.reduce((max,row)=>Math.max(max,row.coveredCount),0),minCoveredCount:intervals.reduce((min,row)=>Math.min(min,row.coveredCount),allIds.length),
  sampleCoverageSeconds,weightedTimeCoverageRatio:totalWeight?weightedCoveredSeconds/(totalWeight*schedule.durationSeconds):1,intervals};
}

function routePosition(route,fraction){
 const total=routeDistanceM(route);if(!(total>0))return [...route.positions[0]];
 let target=Math.max(0,Math.min(1,fraction))*total;
 for(let i=1;i<route.positions.length;i++){
  const a=route.positions[i-1],b=route.positions[i],length=Math.hypot(...b.map((v,k)=>v-a[k]));
  if(target<=length||i===route.positions.length-1){const f=length?Math.min(1,target/length):0;return a.map((v,k)=>v+(b[k]-v)*f);}
  target-=length;
 }
 return [...route.positions.at(-1)];
}

export function fleetScheduleAt(schedule,timeSecond){
 const time=Math.max(0,Math.min(schedule.durationSeconds,Number.isFinite(timeSecond)?timeSecond:0));
 const vehicles=schedule.vehicles.map(vehicle=>{
  const index=vehicle.events.findIndex(event=>time>=event.startSecond-EPS&&(time<event.endSecond-EPS||near(event.endSecond,schedule.durationSeconds)&&near(time,schedule.durationSeconds)));
  const eventIndex=index<0?vehicle.events.length-1:index,event=vehicle.events[eventIndex];
  let position=[...event.position??event.fromPosition],headingRad=0,progressM=0;
  if(event.kind==='transfer'){
   const fraction=event.travelSeconds?Math.max(0,Math.min(1,(time-event.departureSecond)/event.travelSeconds)):1;
   position=routePosition(event.route,fraction);progressM=event.distanceM*fraction;
   headingRad=Math.atan2(event.toPosition[0]-event.fromPosition[0],event.toPosition[2]-event.fromPosition[2]);
  }else{
   const previous=vehicle.events.slice(0,eventIndex).reverse().find(item=>item.kind==='transfer');
   if(previous)headingRad=Math.atan2(previous.toPosition[0]-previous.fromPosition[0],previous.toPosition[2]-previous.fromPosition[2]);
  }
  return {vehicleId:vehicle.id,eventId:event.id,eventIndex,kind:event.kind,siteId:event.siteId??null,toSiteId:event.toSiteId??null,
   position,headingRad,progressM,blindSampleIds:event.kind==='dwell'?[...event.blindSampleIds]:[],sensorPosition:event.kind==='dwell'?[...event.sensorPosition]:null};
 });
 const covered=new Set(vehicles.flatMap(vehicle=>vehicle.blindSampleIds)),coveredBlindSampleIds=schedule.blindSamples.map(sample=>sample.id).filter(id=>covered.has(id));
 return {timeSecond:time,vehicles,coveredBlindSampleIds,uncoveredBlindSampleIds:schedule.blindSamples.map(sample=>sample.id).filter(id=>!covered.has(id)),
  activeEventIds:vehicles.map(vehicle=>vehicle.eventId),movingVehicleCount:vehicles.filter(vehicle=>vehicle.kind==='transfer').length};
}

export function fleetScheduleClock(schedule,second){
 const total=schedule.parameters.startMinute*60+Math.max(0,second),day=Math.floor(total/86400),inDay=((total%86400)+86400)%86400;
 const h=Math.floor(inDay/3600),m=Math.floor(inDay/60)%60,s=Math.floor(inDay%60);
 return `${day?'次日 ':''}${String(h).padStart(2,'0')}:${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}`;
}
