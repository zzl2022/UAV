// 任务三后台 Worker：加载城市/地形数据，执行完整流水线或当前方案的独立派生计算。
import {createModel} from '../model.js';
import {createSceneQuery} from '../sensors/scene.js';
import {runTask3Pipeline} from './pipeline.js';
import {repairPlanWithMobileRadars} from './mobile-repair.js';
import {buildCustomRoute,simulateThreat,threatSummaryText} from './threats.js';
import {recordedConflict} from './route-review.js';
import {loadSiteCity} from '../site-analysis.js';
import {evaluate,opticalFov} from '../sensors/engine.js';
import {scenarios} from '../planning/optimizer.js';
import {emcAnalysis} from './emc.js';
let city,query,sceneKey='recon';
const yieldTask=()=>new Promise(resolve=>setTimeout(resolve,0));

// 独立导出便于单元测试；input 全部可序列化，plan 必须来自发起请求时的当前方案快照。
export async function computeCustomSingleThreat({query,input,yieldTask=async()=>{}}){
 const {plan,waypoints,aglM,speedMps,target,environment,core,coreRadius=700,interval=2}=input??{};
 if(!plan||typeof plan.id!=='string'||!plan.id||!Array.isArray(plan.devices))throw Error('自定义威胁计算缺少当前方案及设备快照');
 const route=buildCustomRoute(query,{waypoints,aglM,speedMps,id:'single-custom'});
 const result=await simulateThreat({query,devices:plan.devices,routes:[route],target:{...target,emitting:true,count:1},environment,core,coreRadius,interval,simultaneous:false,yieldTask});
 const config={count:1,directions:1,azimuthsDeg:[],aglM:Array.isArray(aglM)?[...route.waypointAglM]:[aglM],waypointAglM:[...route.waypointAglM],speedMps,simultaneous:false,custom:true,waypoints:route.waypoints.map(p=>[...p])};
 const single={...result,custom:true,config,text:threatSummaryText(result)};
 const conflict=recordedConflict(single,query);if(conflict)throw Error(conflict+' 已阻止播放。');
 return {planId:plan.id,scenarioKey:'single',single};
}

export const RADIAL_COVERAGE = Object.freeze({angularStepDeg:1.8,radialStepM:20,bandsM:[1000,2000,3000],method:'evaluate+query.trace+current-emc/1'});

const finiteAgl=value=>typeof value==='number'&&Number.isFinite(value);
const roundTenth=value=>Math.round(value*10)/10;

// 图题与射线计算使用同一实际高度层：优先 60 m，否则取真实采样中最近层。
export function coverageHeightLayer(samples){
 const levels=[...new Set((samples??[]).map(sample=>sample?.agl).filter(finiteAgl).map(Number))].sort((a,b)=>a-b);
 if(!levels.length)return {heightM:60,levels:[],source:'默认 60 m（采样未记录 AGL）'};
 const exact=levels.find(value=>Math.abs(value-60)<1e-9);
 if(exact!==undefined)return {heightM:exact,levels,source:`采样高度层 ${exact} m`};
 const nearest=levels.reduce((best,value)=>Math.abs(value-60)<Math.abs(best-60)?value:best,levels[0]);
 return {heightM:nearest,levels,source:`采样最近层 ${nearest} m`};
}

function displayRadiusFor(device,samples){
 const east=device.position?.[0],z=device.position?.[2];
 let maximum=0;
 if(Number.isFinite(east)&&Number.isFinite(z))for(const sample of samples??[]){
  const p=sample?.position;
  if(Array.isArray(p)&&p.length===3&&p.every(Number.isFinite))maximum=Math.max(maximum,Math.hypot(p[0]-east,p[2]-z));
 }
 return Math.max(500,Math.ceil(maximum/500)*500);
}

function scopeReachFor(device,bounds){
 if(!bounds)return Infinity;
 const values=['west','east','south','north'].map(key=>Number(bounds[key]));
 if(values.some(value=>!Number.isFinite(value)))return Infinity;
 const east=device.position?.[0],z=device.position?.[2];
 if(!Number.isFinite(east)||!Number.isFinite(z))return Infinity;
 let maximum=0;
 for(const x of [values[0],values[1]])for(const zz of [values[2],values[3]])maximum=Math.max(maximum,Math.hypot(x-east,zz-z));
 return maximum;
}

// 只遍历设备真实水平视场；返回的角度是沿视场展开的连续值，跨 0° 时可为负或大于 360。
export function coverageRayAngles(device,target,step=RADIAL_COVERAGE.angularStepDeg){
 const parameters=device?.parameters??{};
 let fov=parameters.azimuthFov??360;
 if(device?.type==='optical'){
  try{fov=opticalFov(parameters,target?.opticalMode??'wide').horizontal;}
  catch{fov=parameters.azimuthFov??360;}
 }
 fov=Math.max(.1,Math.min(360,Number.isFinite(Number(fov))?Number(fov):360));
 const heading=((Number(parameters.heading)||0)%360+360)%360;
 if(fov>=360-1e-9){
  const count=Math.max(24,Math.round(360/step));
  return {fovDeg:360,fullCircle:true,stepDeg:360/count,angles:Array.from({length:count},(_,index)=>index*360/count)};
 }
 const start=heading-fov/2,end=heading+fov/2,count=Math.max(2,Math.floor(fov/step)+1),angles=[];
 for(let index=0;index<count;index++)angles.push(start+index*step);
 if(Math.abs(angles.at(-1)-end)>1e-6)angles.push(end);
 return {fovDeg:fov,fullCircle:false,stepDeg:step,angles};
}

function rayTargetState({query,device,target,environment,condition,margin,penalty,heightM,azimuthDeg,distanceM}){
 const east=device.position[0]+Math.sin(azimuthDeg*Math.PI/180)*distanceM;
 const z=device.position[2]-Math.cos(azimuthDeg*Math.PI/180)*distanceM;
 const ground=query.groundAt?.(east,z);
 if(!Number.isFinite(ground))return false;
 const surface=query.surfaceAt?.(east,z);
 const position=[east,ground+heightM,z];
 if(Number.isFinite(surface)&&position[1]<=surface+.1)return false;
 const context=query.trace(device.position,position);
 const result=evaluate(device,{...target,position,...condition.target},
  {...condition.environment,cochannelDb:(condition.environment.cochannelDb??0)+penalty},context);
 return result.status==='within-model'&&result.marginDb!==null&&result.marginDb>=margin;
}

// 真实径向射线：每条射线保存连续覆盖区间，允许建筑造成多个岛与间断。
export async function computeExportRadialCoverage({query,plan:planOption,input,yieldTask=async()=>{},progress=()=>{}}){
 const {plan:planFromInput,samples,settings,environment,target,conditionId,deviceIds}=input??{};
 const plan=planOption??planFromInput;
 if(!plan?.devices)throw Error('径向覆盖计算缺少当前方案设备');
 if(!Array.isArray(samples)||!samples.length)throw Error('径向覆盖计算缺少采样快照');
 const condition=scenarios(environment).find(item=>item.id===conditionId);
 if(!condition)throw Error(`当前运行不存在工况 ${conditionId}`);
 const margin=settings?.marginReserveDb;
 if(!Number.isFinite(margin))throw Error('当前运行缺少覆盖安全裕量');
 const emc=emcAnalysis(plan.devices),height=coverageHeightLayer(samples);
 const started=performance.now(),devices={};
 let completed=0,evaluations=0,rayCount=0;
 for(const deviceId of deviceIds){
  const device=plan.devices.find(item=>item.id===deviceId);
  if(!device)throw Error(`当前方案缺少代表设备 ${deviceId}`);
  const declaredMax=Number(device.parameters?.maxRange);
  const radius=Math.min(Number.isFinite(declaredMax)?declaredMax:Infinity,displayRadiusFor(device,samples),scopeReachFor(device,input.bounds));
  const maxRangeM=Math.max(RADIAL_COVERAGE.radialStepM,Math.floor(radius/RADIAL_COVERAGE.radialStepM)*RADIAL_COVERAGE.radialStepM);
  if(!(maxRangeM>0)||!Number.isFinite(maxRangeM))throw Error(`设备 ${deviceId} 没有可计算的径向范围`);
  const {angles,stepDeg,fullCircle,fovDeg}=coverageRayAngles(device,target);
  const penalty=emc.penalties[deviceId]??0;
  const rays=[];
  const estimatedTotal=angles.length*Math.ceil(maxRangeM/RADIAL_COVERAGE.radialStepM);
  let deviceCompleted=0;
  for(const azimuthDeg of angles){
   const cache=new Map();
   const coveredAt=async distance=>{
    const key=roundTenth(distance);
    if(!cache.has(key)){cache.set(key,rayTargetState({query,device,target,environment,condition,margin,penalty,heightM:height.heightM,azimuthDeg,distanceM:distance}));evaluations++;}
    completed++;deviceCompleted++;
    if(deviceCompleted%80===0){progress({stage:'export-radial',completed:deviceCompleted,total:estimatedTotal,deviceId});await yieldTask();}
    return cache.get(key);
   };
   const segments=[];
   let previous=0,state=await coveredAt(RADIAL_COVERAGE.radialStepM),start=state?0:null;
   let distance=RADIAL_COVERAGE.radialStepM;
   while(distance<maxRangeM-1e-9){
    previous=distance;distance=Math.min(maxRangeM,distance+RADIAL_COVERAGE.radialStepM);
    const next=await coveredAt(distance);
    if(next!==state){
     let low=previous,high=distance,lowState=state;
     for(let index=0;index<6;index++){
      const middle=(low+high)/2;
      if((await coveredAt(middle))===lowState)low=middle;else high=middle;
     }
     const boundary=roundTenth((low+high)/2);
     if(state)segments.push([roundTenth(start),boundary]);
     else start=boundary;
     state=next;
    }
   }
   if(state&&start!==null)segments.push([roundTenth(start),roundTenth(maxRangeM)]);
   rays.push({azimuthDeg:roundTenth(azimuthDeg),segments});rayCount++;
  }
  devices[deviceId]={deviceId,type:device.type,presetId:device.presetId??null,heightM:height.heightM,
   maxRangeM,azimuthFovDeg:roundTenth(fovDeg),headingDeg:roundTenth(Number(device.parameters?.heading)||0),
   fullCircle,angularStepDeg:roundTenth(stepDeg),radialStepM:RADIAL_COVERAGE.radialStepM,rays};
  progress({stage:'export-radial',completed:deviceCompleted,total:estimatedTotal,deviceId});
  await yieldTask();
 }
 return {method:RADIAL_COVERAGE.method,heightM:height.heightM,heightLevels:height.levels,heightSource:height.source,
  angularStepDeg:RADIAL_COVERAGE.angularStepDeg,radialStepM:RADIAL_COVERAGE.radialStepM,bandsM:[...RADIAL_COVERAGE.bandsM],
  elapsedMs:Math.round(performance.now()-started),evaluationCount:evaluations,rayCount,devices};
}

export async function computeExportCoverageMasks({query,input,city=null,yieldTask=async()=>{},progress=()=>{}}){
 const {plan,samples,settings,environment,target,conditionId,deviceIds,runId,reportRequestId}=input??{};
 if(!plan?.id||!Array.isArray(plan.devices)||!Array.isArray(samples)||!samples.length)throw Error('导出覆盖计算缺少当前方案或采样快照');
 if(!Array.isArray(deviceIds)||!deviceIds.length||deviceIds.length>2||new Set(deviceIds).size!==deviceIds.length)throw Error('导出覆盖计算需指定一至两台不同代表设备');
 if(!samples.every(sample=>Array.isArray(sample.position)&&sample.position.length===3&&sample.position.every(Number.isFinite)))throw Error('导出采样坐标无效');
 const condition=scenarios(environment).find(item=>item.id===conditionId);
 if(!condition)throw Error(`当前运行不存在工况 ${conditionId}`);
 const margin=settings?.marginReserveDb;if(!Number.isFinite(margin))throw Error('当前运行缺少覆盖安全裕量');
 const emc=emcAnalysis(plan.devices),masks={},total=deviceIds.length*samples.length;let completed=0;
 for(const deviceId of deviceIds){
  const device=plan.devices.find(item=>item.id===deviceId);if(!device)throw Error(`当前方案缺少代表设备 ${deviceId}`);
  const mask=new Uint8Array(samples.length),penalty=emc.penalties[deviceId]??0;
  for(const [index,sample] of samples.entries()){
   const context=query.trace(device.position,sample.position);
   const result=evaluate(device,{...target,position:sample.position,...condition.target},
    {...condition.environment,cochannelDb:(condition.environment.cochannelDb??0)+penalty},context);
   mask[index]=result.status==='within-model'&&result.marginDb!==null&&result.marginDb>=margin?1:0;
   completed++;if(completed%4===0){progress({stage:'export-coverage',completed,total});await yieldTask();}
  }
  masks[deviceId]=Array.from(mask);
 }
 progress({stage:'export-coverage',completed,total});
 const rays=input.radial===false?null:await computeExportRadialCoverage({query,plan,input,yieldTask,progress});
 const figurePoints=[...plan.devices.map(device=>device.position),...samples.map(sample=>sample.position)];
 let buildings=[];
 if(Array.isArray(city?.buildings)&&figurePoints.length){
  const pad=Math.max(250,Number(settings.spacing)||500);let west=Infinity,east=-Infinity,south=Infinity,north=-Infinity;
  for(const [x,,z] of figurePoints){west=Math.min(west,x);east=Math.max(east,x);south=Math.min(south,z);north=Math.max(north,z);}
  west-=pad;east+=pad;south-=pad;north+=pad;
  buildings=city.buildings.filter(building=>{
   const ring=building.rings?.[0];if(!ring?.length)return false;
   let minX=Infinity,maxX=-Infinity,minZ=Infinity,maxZ=-Infinity;
   for(const [x,,z] of ring){minX=Math.min(minX,x);maxX=Math.max(maxX,x);minZ=Math.min(minZ,z);maxZ=Math.max(maxZ,z);}
   return minX<=east&&maxX>=west&&minZ<=north&&maxZ>=south;
  });
 }
 return {planId:plan.id,conditionId,runId,reportRequestId,deviceIds:[...deviceIds],sampleCount:samples.length,masks,buildings,rays,
  coveredCounts:Object.fromEntries(deviceIds.map(id=>[id,masks[id].filter(Boolean).length])),emcCounts:{...emc.counts},method:'evaluate+query.trace+current-emc/1'};
}

function tiledSceneKey(site,settings,input){
 const s=settings??{};
 const core=Array.isArray(input?.core)?input.core.map(value=>Number.isFinite(Number(value))?Number(value).toFixed(0):'').join(','):'';
 const ways=Array.isArray(input?.waypoints)?JSON.stringify(input.waypoints.map(p=>[Number(p[0]).toFixed(0),Number(p[2]).toFixed(0)])):'';
 return `${site.id}|${s.scope??''}|${s.scopeWidthM??''}|${s.scopeDepthM??''}|${core}|${ways}`;
}
async function ensureScene(data){
 if(data.site){
  const settings=data.settings??data.input?.settings??null;
  const input=data.input??null;
  const key=data.site.tiled?tiledSceneKey(data.site,settings,input):(data.site.id??data.site.base);
  if(sceneKey===key)return;
  const {city:siteCity,terrain}=await loadSiteCity(data.site,data.baseURL,{settings,input});
  city=siteCity;query=createSceneQuery(createModel(city,terrain));sceneKey=key;return;
 }
 if(sceneKey==='recon'&&query)return;
 const read=async name=>{const r=await fetch(new URL(`data/${name}.json`,data.baseURL));if(!r.ok)throw Error('缺少预处理数据，请执行 npm run prepare:data');return r.json();};const terrain=await read('terrain');city=await read('city');query=createSceneQuery(createModel(city,terrain));sceneKey='recon';
}
if(typeof self!=='undefined')self.onmessage=async({data})=>{
 try{
  await ensureScene(data);
  const exclusions=(data.settings??data.input?.settings)?.buildingExclusions;
  if(exclusions&&exclusions.sceneKey!==(data.site?.id??'recon'))throw Error('建筑禁部署约束与当前地图不一致，请重新选择');
  const progress=value=>self.postMessage({type:'progress',requestId:data.requestId??null,value});
  if(data.type==='pipeline'){
   const {report,run}=await runTask3Pipeline({city,query,settings:data.settings,environment:data.environment,target:data.target,weights:data.weights,presetIds:data.presetIds,equipmentSnapshot:data.equipmentSnapshot,planTypes:data.planTypes,warningPlanIds:data.warningPlanIds,progress,yieldTask});
   report.sceneName=data.site?.label??report.sceneName;
   run.sceneName=report.sceneName;
   self.postMessage({type:'report',requestId:data.requestId,report,run});
  }else if(data.type==='mobile-repair'||data.type==='fleet-baseline'){
   const result=await repairPlanWithMobileRadars({city,query,...data.input,equipmentSnapshot:data.equipmentSnapshot??data.input.equipmentSnapshot,progress:value=>self.postMessage({type:'mobile-progress',requestId:data.requestId,value}),yieldTask});
   if(data.type==='fleet-baseline'){
    const {beforeBlindCount,afterBlindCount,addedDeviceCount,coverageGroups,message,status,stopReason,remainingReason,selected,remainingSampleIds,coveredSampleIds,assumptions,candidateMeaning}=result.summary;
    self.postMessage({type:'fleet-baseline',requestId:data.requestId??null,summary:{beforeBlindCount,afterBlindCount,addedDeviceCount,coverageGroups,message,status,stopReason,remainingReason,selected:selected??[],remainingSampleIds:remainingSampleIds??[],coveredSampleIds:coveredSampleIds??[],assumptions,candidateMeaning}});
   }else self.postMessage({type:'mobile-repair-result',requestId:data.requestId,result});
  }else if(data.type==='custom-single-threat'){
   const result=await computeCustomSingleThreat({query,input:data.input,yieldTask});
   self.postMessage({type:'custom-single-threat-result',requestId:data.requestId,reportRequestId:data.reportRequestId,sceneKey, result});
  }else if(data.type==='export-coverage'){
   const result=await computeExportCoverageMasks({query,city,input:data.input,yieldTask,progress:value=>self.postMessage({type:'export-coverage-progress',requestId:data.requestId,value})});
   self.postMessage({type:'export-coverage-result',requestId:data.requestId,sceneKey,result});
  }
 }catch(error){self.postMessage({type:'error',message:error.message,requestId:data.requestId??null,operation:data.type});}
};
// 取消由调用方 terminate Worker 并递增 requestId；响应同时携带 requestId/planId，旧请求与旧方案结果不得合并。
