// 任务三后台 Worker：加载城市/地形数据，执行完整流水线或当前方案的独立派生计算。
import {createModel} from '../model.js';
import {createSceneQuery} from '../sensors/scene.js';
import {runTask3Pipeline} from './pipeline.js';
import {repairPlanWithMobileRadars} from './mobile-repair.js';
import {buildCustomRoute,simulateThreat,threatSummaryText} from './threats.js';
import {recordedConflict} from './route-review.js';
import {loadSiteCity} from '../site-analysis.js';
import {evaluate} from '../sensors/engine.js';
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
 return {planId:plan.id,conditionId,runId,reportRequestId,deviceIds:[...deviceIds],sampleCount:samples.length,masks,buildings,
  coveredCounts:Object.fromEntries(deviceIds.map(id=>[id,masks[id].filter(Boolean).length])),emcCounts:{...emc.counts},method:'evaluate+query.trace+current-emc/1'};
}

async function ensureScene(data){
 if(data.site){
  if(sceneKey===data.site.base)return;
  const {city:siteCity,terrain}=await loadSiteCity(data.site,data.baseURL);
  city=siteCity;query=createSceneQuery(createModel(city,terrain));sceneKey=data.site.base;return;
 }
 if(sceneKey==='recon'&&query)return;
 const read=async name=>{const r=await fetch(new URL(`data/${name}.json`,data.baseURL));if(!r.ok)throw Error('缺少预处理数据，请执行 npm run prepare:data');return r.json();};const terrain=await read('terrain');city=await read('city');query=createSceneQuery(createModel(city,terrain));sceneKey='recon';
}
if(typeof self!=='undefined')self.onmessage=async({data})=>{
 try{
  await ensureScene(data);
  const exclusions=(data.settings??data.input?.settings)?.buildingExclusions;
  if(exclusions&&exclusions.sceneKey!==(data.site?.base??'recon'))throw Error('建筑禁部署约束与当前地图不一致，请重新选择');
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
