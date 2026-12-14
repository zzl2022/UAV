import {modelCost} from './scope.js';
// 警车移动雷达补盲：仅对当前方案做增量搜索与覆盖复核，不重跑候选生成、择优或威胁流水线。
// 车载只改变部署方式；雷达射频参数复用用户已选预设，挂载高度与地表代理假设显式记录。
import {createDevice,PRESETS} from '../sensors/presets.js';
import {resolveEquipmentProfiles,applyEquipmentProfile} from '../sensors/equipment-catalog.js';
import {evaluate,angles} from '../sensors/engine.js';
import {scenarios} from '../planning/optimizer.js';
import {classifyBlindSpots} from './blindspots.js';
import {emcAnalysis,emcVerdictText} from './emc.js';
import {coverageBands} from './coverage-figure.js';
import {EQUIPMENT_CHANNELS_GHZ} from './constants.js';
import {createDeploymentExclusion,createDeploymentExclusionEvidence} from './building-constraints.js';

export const MOBILE_REPAIR_LIMITS={maxAnchors:12,maxCandidates:144,maxDevices:Infinity,radiiM:[500,750,1000],directions:12,fineRadiusM:750,fineGridStepM:25,maxFineCandidatesPerAnchor:4096,maxFineCoveringPerAnchor:8,mountHeightM:2,surfaceToleranceM:0.5};
const GEOMETRIC=['近距盲区','超出标称距离','超出方位视场','超出俯仰视场'];
const ASSUMPTIONS=['警车仅作为部署方式，不改变装备文档中的雷达射频性能。',`车载雷达挂载高度 ${MOBILE_REPAIR_LIMITS.mountHeightM} m 为模型假设，非装备文档参数。`,'现有数据没有完整道路网；候选仅是地表几何代理，不代表已验证道路可达、停车或施工条件。','新增成本沿用任务三相对成本代理，非人民币报价；原方案比较排名不重算。'];

function coverageMetrics(coverage,samples,conditions){
 const n=samples.length,coreTotal=Math.max(1,samples.filter(p=>p.core).length);
 return coverage.map((counts,c)=>({condition:conditions[c].id,name:conditions[c].name,covered:counts.filter(x=>x>0).length,total:n,coverageRate:counts.filter(x=>x>0).length/n,blindRate:counts.filter(x=>!x).length/n,redundant:counts.filter(x=>x>1).length,coreCoverageRate:samples.reduce((sum,p,j)=>sum+(p.core&&counts[j]>0?1:0),0)/coreTotal,coreRedundantRate:samples.reduce((sum,p,j)=>sum+(p.core&&counts[j]>1?1:0),0)/coreTotal}));
}

function resultWithoutDevices(plan,summary){
 return {planId:plan.id,plan:{...structuredClone(plan),derivation:summary},blindspots:null,emc:null,summary};
}

function summarizeBase(plan,conditionId,blindIndices,samples,limits){
 return {type:'mobile-radar-repair',basePlanId:plan.id,conditionId,status:'pending',message:'',baseDeviceCount:plan.devices.length,addedDeviceCount:0,addedDeviceIds:[],baseCost:plan.cost,addedCost:0,totalCost:plan.cost,beforeBlindCount:blindIndices.length,afterBlindCount:blindIndices.length,coveredSampleIds:[],remainingSampleIds:blindIndices.map(j=>samples[j].id),selected:[],actions:[],radarPresetId:null,searchExhausted:false,stopReason:'not-started',remainingReason:'',search:{anchors:0,totalAnchors:blindIndices.length,validGroundCandidates:0,occupiedGroundRejections:0,evaluatedCandidates:0,coveringCandidates:0,coarseGroundCandidates:0,coarseCoveringCandidates:0,fineAnchors:0,fineGroundCandidates:0,fineEvaluatedCandidates:0,fineCoveringCandidates:0,fineRadiusM:limits?.fineRadiusM??MOBILE_REPAIR_LIMITS.fineRadiusM,fineGridStepM:limits?.fineGridStepM??MOBILE_REPAIR_LIMITS.fineGridStepM,emcRejectedCandidates:0},assumptions:[...ASSUMPTIONS],candidateMeaning:'真实地形上的开阔地表几何代理；未验证道路可达性。',originalComparisonUnchanged:true};
}

// UI 与测试共用的派生状态写回/恢复；快照保存原对象，重复取消不会累积移动设备。
export function applyMobileRepairResult(report,result){
 const index=report.plans.findIndex(p=>p.id===result.planId);if(index<0)throw Error(`找不到补盲方案 ${result.planId}`);
 const snapshot={planId:result.planId,index,plan:report.plans[index],blindspots:report.blindspots[result.planId],emc:report.emc[result.planId]};
 report.plans[index]=result.plan;
 if(result.blindspots)report.blindspots[result.planId]=result.blindspots;
 if(result.emc)report.emc[result.planId]=result.emc;
 report.mobileRepair=structuredClone(result.summary);
 return snapshot;
}

export function restoreMobileRepairSnapshot(report,snapshot){
 if(!snapshot)return;
 report.plans[snapshot.index]=snapshot.plan;report.blindspots[snapshot.planId]=snapshot.blindspots;report.emc[snapshot.planId]=snapshot.emc;
 if(report.mobileRepair?.basePlanId===snapshot.planId)delete report.mobileRepair;
}

export async function repairPlanWithMobileRadars({city,query,plan,sampling,equipment,equipmentSnapshot=null,settings,environment,target,conditionId='nominal',progress=()=>{},yieldTask=async()=>{},adapters={},limits=MOBILE_REPAIR_LIMITS}){
 limits={...MOBILE_REPAIR_LIMITS,...limits};
 if(!Number.isFinite(limits.fineGridStepM)||limits.fineGridStepM<=0||!Number.isSafeInteger(limits.maxFineCandidatesPerAnchor)||limits.maxFineCandidatesPerAnchor<1||!Number.isSafeInteger(limits.maxFineCoveringPerAnchor)||limits.maxFineCoveringPerAnchor<1)throw Error('补盲网格间距与候选批量须为正值。');
 if(limits.maxDevices!==Infinity&&(!Number.isSafeInteger(limits.maxDevices)||limits.maxDevices<0))throw Error('移动补盲设备计算上限须为非负整数或 Infinity。');
 const exclusion=createDeploymentExclusion(city,settings);exclusion.assertDevices(plan.devices,plan.sites);
 const equipmentProfiles=resolveEquipmentProfiles(equipmentSnapshot),evaluateSensor=adapters.evaluate??evaluate,analyzeEmc=adapters.emcAnalysis??emcAnalysis,classify=adapters.classifyBlindSpots??classifyBlindSpots;
 const conditions=scenarios(environment),conditionIndex=conditions.findIndex(c=>c.id===conditionId);if(conditionIndex<0)throw Error(`未知覆盖工况 ${conditionId}`);
 const samplesList=sampling.samples,n=samplesList.length;
 const coverageRow=plan.coverage?.[conditionIndex];
 if(!coverageRow||coverageRow.length!==n||!n||Array.from(coverageRow).some(v=>!Number.isSafeInteger(v)||v<0))throw Error('当前工况的覆盖数据与采样点不一致，请重新生成方案。');
 const blindIndices=Array.from(coverageRow,(count,j)=>count===0?j:-1).filter(j=>j>=0);
 const summary=summarizeBase(plan,conditionId,blindIndices,samplesList,limits),original=structuredClone(plan),originalEmc=analyzeEmc(plan.devices);
 const radarIds=[...new Set(equipment.filter(item=>PRESETS.find(p=>p.id===item.id)?.type==='radar').map(item=>item.id))];
 if(!blindIndices.length){summary.status='no-blindspots';summary.stopReason='no-blindspots';summary.message='当前工况没有采样盲点，无需部署移动雷达。';return resultWithoutDevices(plan,summary);}
 if(!radarIds.length){summary.status='no-radar';summary.stopReason='no-radar';summary.remainingReason='未选择雷达预设，未执行候选搜索。';summary.message='当前推演未选择雷达预设，未部署移动设备，原盲点全部保留。';return resultWithoutDevices(plan,summary);}
 for(const id of radarIds)if(!EQUIPMENT_CHANNELS_GHZ[id]?.length)throw Error(`装备 ${id} 缺少合法模型频道`);
 const bounds=sampling.bounds,bySampleId=new Map(samplesList.map((sample,j)=>[sample.id,j]));
 const allAnchors=[...blindIndices].sort((a,b)=>Number(Boolean(samplesList[b].core))-Number(Boolean(samplesList[a].core))||a-b);
 const anchors=allAnchors.slice(0,limits.maxAnchors);
 summary.search.anchors=anchors.length;
 const coarseCandidates=[],fullyEvaluated=new Set(),occupiedGround=new Set(),groundHeights=new Map();
 const groundKeyAt=position=>position[0].toFixed(3)+','+position[2].toFixed(3);
 for(const device of plan.devices)occupiedGround.add(groundKeyAt(device.position));
 let candidateCount=0;
 const addCandidate=(anchorIndex,x,z,searchPhase,presetId)=>{
  const anchor=samplesList[anchorIndex];
  if(x<bounds.west||x>=bounds.east||z<bounds.south||z>=bounds.north)return null;
  const groundKey=groundKeyAt([x,0,z]);
  if(occupiedGround.has(groundKey)){summary.search.occupiedGroundRejections++;return null;}
  if(!groundHeights.has(groundKey)){
   let heights=null;
   if(!exclusion.blocked([x,0,z])){
    const ground=query.groundAt(x,z),surface=query.surfaceAt(x,z);
    if(Number.isFinite(ground)&&Number.isFinite(surface)&&Math.abs(surface-ground)<=limits.surfaceToleranceM)heights={ground,surface};
   }
   groundHeights.set(groundKey,heights);
   if(heights){
    summary.search.validGroundCandidates++;
    if(searchPhase==='coarse-ring')summary.search.coarseGroundCandidates++;
    else if(searchPhase==='area-grid')summary.search.areaGroundCandidates++;
    else summary.search.fineGroundCandidates++;
   }
  }
  const heights=groundHeights.get(groundKey);if(!heights)return null;
  const {ground,surface}=heights;
  const position=[x,ground+limits.mountHeightM,z],direction=angles(position,anchor.position);
  const pitch=Math.max(-60,Math.min(0,direction.elevation-30)),key=groundKey+','+pitch.toFixed(4)+','+presetId;
  if(fullyEvaluated.has(key))return null;
  const device=applyEquipmentProfile(createDevice(presetId,`mobile-candidate-${++candidateCount}`,position),equipmentProfiles);
  device.parameters.pitch=pitch;device.parameters.frequencyGHz=EQUIPMENT_CHANNELS_GHZ[presetId][0];
  device.mobileRepair={platform:'police-car',deployment:'警车移动部署',mountHeightM:limits.mountHeightM,mountHeightSource:'模型假设',roadReachabilityVerified:false};
  const site={id:`mobile-candidate-site-${candidateCount}`,position:[...position],buildingId:null,name:'开阔地表几何代理点',installation:`警车移动部署（可移动雷达）；挂载高度 ${limits.mountHeightM} m`,deployment:'police-car',groundM:ground,surfaceM:surface,mountHeightM:limits.mountHeightM,mountHeightSource:'模型假设',installationProxy:1,roadReachabilityVerified:false};
  return {key,groundKey,device,site,anchorIndex,anchorSampleId:anchor.id,searchPhase,coverSampleIds:[]};
 };
 let stopped=false;
 for(const radius of limits.radiiM){
  if(stopped)break;
  for(const anchorIndex of anchors){
   if(stopped)break;
   const anchor=samplesList[anchorIndex];
   for(let a=0;a<limits.directions;a++){
    const angle=a/limits.directions*Math.PI*2,x=anchor.position[0]+radius*Math.cos(angle),z=anchor.position[2]+radius*Math.sin(angle);
    for(const presetId of radarIds){
     if(coarseCandidates.length>=limits.maxCandidates)break;
     const candidate=addCandidate(anchorIndex,x,z,'coarse-ring',presetId);
     if(candidate){coarseCandidates.push(candidate);fullyEvaluated.add(candidate.key);}
    }
    if(coarseCandidates.length>=limits.maxCandidates){stopped=true;break;}
   }
  }
 }
 const sampleCovered=async(device,j,condition)=>{
  const sample=samplesList[j],base={...target,position:sample.position},quick=evaluateSensor(device,base,environment,{known:true,blocked:false,buildingCount:0});
  if(quick.reasons.some(reason=>GEOMETRIC.includes(reason)))return false;
  const context=query.trace(device.position,sample.position),result=evaluateSensor(device,{...base,...condition.target},condition.environment,context);
  return result.status==='within-model'&&result.marginDb!==null&&result.marginDb>=settings.marginReserveDb;
 };
 const evaluateCandidate=async(candidate,indices,count=true)=>{
  if(count)summary.search.evaluatedCandidates++;
  for(const j of indices)if(await sampleCovered(candidate.device,j,conditions[conditionIndex]))candidate.coverSampleIds.push(samplesList[j].id);
 };
 const covering=[];
 for(let i=0;i<coarseCandidates.length;i++){
  const candidate=coarseCandidates[i];await evaluateCandidate(candidate,blindIndices);
  if(candidate.coverSampleIds.length)covering.push(candidate);
  progress({stage:'search',completed:i+1,total:coarseCandidates.length});if(i%4===3)await yieldTask();
 }
 summary.search.coveringCandidates=covering.length;summary.search.coarseCoveringCandidates=covering.length;
 const remaining=new Set(blindIndices.map(j=>samplesList[j].id)),selected=[],rejectedKeys=new Set(),devices=structuredClone(plan.devices);
 const steps=Math.floor(limits.fineRadiusM/limits.fineGridStepM),grid=[];
 for(let z=-steps;z<=steps;z++)for(let x=-steps;x<=steps;x++){
  const dx=x*limits.fineGridStepM,dz=z*limits.fineGridStepM;
  if(Math.hypot(dx,dz)<=limits.fineRadiusM)grid.push([dx,dz,'fine-grid']);
 }
 grid.sort((a,b)=>a[0]**2+a[1]**2-b[0]**2-b[1]**2);
 const rings=[];
 for(const radius of limits.radiiM)for(let a=0;a<limits.directions;a++){
  const angle=a*2*Math.PI/limits.directions;
  rings.push([radius*Math.cos(angle),radius*Math.sin(angle),'residual-ring']);
 }
 const offsetKey=([x,z])=>Math.round(x*1000)+','+Math.round(z*1000),ringKeys=new Set(rings.map(offsetKey));
 const offsets=[...rings,...grid.filter(point=>!ringKeys.has(offsetKey(point)))];
 // 粗筛只限制种子锚点；细搜上限仅是单批计算预算，偏移游标必须保留并在 EMC 拒绝后续搜。
 let anchorCursor=0,offsetCursor=0;
 const advanceAnchor=()=>{anchorCursor++;offsetCursor=0;};
 const checkPosition=async(anchorIndex,x,z,phase)=>{
  let evaluated=0,hits=0;
  for(const presetId of radarIds){
   const candidate=addCandidate(anchorIndex,x,z,phase,presetId);if(!candidate)continue;
   evaluated++;
   if(phase==='area-grid')summary.search.areaEvaluatedCandidates++;
   else summary.search.fineEvaluatedCandidates++;
   await evaluateCandidate(candidate,[anchorIndex]);
   if(candidate.coverSampleIds.length){
    await evaluateCandidate(candidate,blindIndices.filter(j=>j!==anchorIndex),false);
    fullyEvaluated.add(candidate.key);covering.push(candidate);hits++;
    if(phase==='area-grid')summary.search.areaCoveringCandidates++;
    else summary.search.fineCoveringCandidates++;
   }
  }
  return {evaluated,hits};
 };
 const searchFine=async()=>{
  while(anchorCursor<allAnchors.length&&!remaining.has(samplesList[allAnchors[anchorCursor]].id))advanceAnchor();
  if(anchorCursor===allAnchors.length)return false;
  const anchorIndex=allAnchors[anchorCursor],anchor=samplesList[anchorIndex];
  if(!offsetCursor)summary.search.fineAnchors++;
  let found=0,attempted=0;
  while(offsetCursor<offsets.length&&attempted<limits.maxFineCandidatesPerAnchor){
   const [dx,dz,phase]=offsets[offsetCursor++];
   if(offsetCursor%128===0){progress({stage:'fine-search',completed:offsetCursor,total:offsets.length});await yieldTask();}
   const {evaluated,hits}=await checkPosition(anchorIndex,anchor.position[0]+dx,anchor.position[2]+dz,phase);
   if(evaluated)attempted++;found+=hits;
   if(found>=limits.maxFineCoveringPerAnchor)break;
  }
  summary.search.coveringCandidates=covering.length;progress({stage:'fine-search',completed:offsetCursor,total:offsets.length});await yieldTask();
  if(offsetCursor===offsets.length)advanceAnchor();
  return true;
 };
 // A local search radius cannot establish that the rest of the sampled
 // map is unusable. Stream its cell centres, and resume after each batch.
 const step=limits.fineGridStepM,cols=Math.ceil((bounds.east-bounds.west)/step),rows=Math.ceil((bounds.north-bounds.south)/step);
 const maxRange=Math.max(...radarIds.map(id=>applyEquipmentProfile(createDevice(id,'range-check',[0,0,0]),equipmentProfiles).parameters.maxRange));
 let areaAnchor=0,cell=0;
 const areaExhausted=new Set();
 Object.assign(summary.search,{areaAnchors:0,areaGroundCandidates:0,areaEvaluatedCandidates:0,areaCoveringCandidates:0,areaExhaustedAnchors:0,areaColumns:cols,areaRows:rows,areaCells:cols*rows,maxRangeM:maxRange,bounds:{west:bounds.west,east:bounds.east,south:bounds.south,north:bounds.north}});
 const searchArea=async()=>{
  while(areaAnchor<allAnchors.length&&!remaining.has(samplesList[allAnchors[areaAnchor]].id)){areaAnchor++;cell=0;}
  if(areaAnchor===allAnchors.length)return false;
  const anchorIndex=allAnchors[areaAnchor],anchorSampleId=samplesList[anchorIndex].id,anchor=samplesList[anchorIndex].position;
  if(!cell)summary.search.areaAnchors++;
  const total=cols*rows;let found=0;
  while(cell<total&&found<limits.maxFineCoveringPerAnchor){
   const left=bounds.west+(cell%cols)*step,back=bounds.south+Math.floor(cell/cols)*step;
   const x=(left+Math.min(left+step,bounds.east))/2,z=(back+Math.min(back+step,bounds.north))/2;
   cell++;
   if(Math.hypot(x-anchor[0],z-anchor[2])<=maxRange)found+=(await checkPosition(anchorIndex,x,z,'area-grid')).hits;
   if(cell%128===0){progress({stage:'area-search',completed:cell,total});await yieldTask();}
  }
  summary.search.coveringCandidates=covering.length;
  if(cell===total){areaExhausted.add(anchorSampleId);summary.search.areaExhaustedAnchors=areaExhausted.size;areaAnchor++;cell=0;}
  return true;
 };
 const recordSearchOutcome=(remainingIds,finalRecheck=false)=>{
  const exhausted=remainingIds.length>0&&remainingIds.every(id=>areaExhausted.has(id));
  let stopReason='covered';
  if(remainingIds.length){
   if(finalRecheck&&!remaining.size)stopReason='final-recalculate';
   else if(remaining.size&&selected.length>=limits.maxDevices)stopReason='device-limit';
   else if(!exhausted)stopReason='search-incomplete';
   else if(!summary.search.validGroundCandidates)stopReason=summary.search.occupiedGroundRejections?'no-unoccupied-ground':'no-open-ground';
   else if(!summary.search.coveringCandidates)stopReason='no-covering-candidate';
   else if(!selected.length&&summary.search.emcRejectedCandidates)stopReason='emc-rejected';
   else stopReason='candidate-search-exhausted';
  }
  const reasons=[];
  if(remainingIds.length){
   if(exhausted)reasons.push(`已耗尽当前建模范围的 ${cols*rows} 个全域网格及剩余锚点的局部候选`);
   else if(stopReason==='device-limit')reasons.push('达到显式设备计算上限，搜索尚未耗尽，不能据此判定不可行');
   else if(stopReason==='final-recalculate')reasons.push('最终逐设备 EMC/覆盖复核产生剩余盲点，选择阶段结果不构成不可行证据');
   else reasons.push('候选搜索尚未耗尽，不能据此判定不可行');
   if(!summary.search.validGroundCandidates)reasons.push(summary.search.occupiedGroundRejections?'占用位置已跳过，且未找到其他开阔地表几何代理点':'未找到开阔地表几何代理点');
   else if(!summary.search.coveringCandidates)reasons.push('没有候选通过目标工况真实覆盖检查');
   if(summary.search.emcRejectedCandidates)reasons.push(`${summary.search.emcRejectedCandidates} 个覆盖候选因所有合法频道均新增 fail 级 EMC 冲突而被拒绝`);
  }
  Object.assign(summary,{searchExhausted:exhausted,stopReason,remainingReason:reasons.join('；')});
  summary.search.unsearchedRemainingSampleIds=remainingIds.filter(id=>!areaExhausted.has(id));
 };
 while(selected.length<limits.maxDevices&&remaining.size){
  const ranked=covering.filter(c=>!occupiedGround.has(c.groundKey)&&!rejectedKeys.has(c.key)).map(candidate=>({candidate,gain:candidate.coverSampleIds.filter(id=>remaining.has(id)).length})).filter(row=>row.gain>0).sort((a,b)=>b.gain-a.gain||b.candidate.coverSampleIds.length-a.candidate.coverSampleIds.length||a.candidate.key.localeCompare(b.candidate.key));
  if(!ranked.length){
   if(!await searchFine()&&!await searchArea())break;
   continue;
  }
  let chosen=null,emcRejected=0;
  const currentFail=analyzeEmc(devices).counts.fail;
  for(const {candidate} of ranked){
   const deviceId=`task3-mobile-${plan.id}-${selected.length+1}`;let legalChannel=false;
   const channels=EQUIPMENT_CHANNELS_GHZ[candidate.device.presetId];
   for(const frequencyGHz of channels){
    const device=structuredClone(candidate.device);device.id=deviceId;device.parameters.frequencyGHz=frequencyGHz;
    const emc=analyzeEmc([...devices,device]),introducesFail=emc.conflicts.some(c=>c.severity==='fail'&&(c.a===deviceId||c.b===deviceId));
    if(introducesFail||emc.counts.fail!==currentFail)continue;
    legalChannel=true;
    const newlyCoveredSampleIds=[];
    for(const id of candidate.coverSampleIds){
     if(remaining.has(id)&&await sampleCovered(device,bySampleId.get(id),conditions[conditionIndex]))newlyCoveredSampleIds.push(id);
    }
    if(newlyCoveredSampleIds.length){chosen={candidate,device,emc,deviceId,newlyCoveredSampleIds};break;}
   }
   if(chosen)break;
   rejectedKeys.add(candidate.key);
   if(!legalChannel){emcRejected++;summary.actions.push({step:summary.actions.length+1,action:'reject-candidate-emc',candidateId:candidate.device.id,candidateKey:candidate.key,anchorSampleId:candidate.anchorSampleId,position:[...candidate.device.position],attemptedFrequenciesGHz:[...channels],reason:'所有合法频道均会新增 fail 级 EMC 冲突'});}
  }
  summary.search.emcRejectedCandidates+=emcRejected;
  if(!chosen)continue;
  const {candidate,device,deviceId,newlyCoveredSampleIds}=chosen,site={...structuredClone(candidate.site),id:`mobile-site-${plan.id}-${selected.length+1}`};
  devices.push(device);selected.push({device,site,deviceId,anchorSampleId:candidate.anchorSampleId,searchPhase:candidate.searchPhase,newlyCoveredSampleIds});occupiedGround.add(candidate.groundKey);for(const id of newlyCoveredSampleIds)remaining.delete(id);
  summary.actions.push({step:summary.actions.length+1,action:'deploy-mobile-radar',deviceId,siteId:site.id,presetId:device.presetId,searchPhase:candidate.searchPhase,position:[...device.position],frequencyGHz:device.parameters.frequencyGHz,newlyCoveredSampleIds:[...newlyCoveredSampleIds],mountHeightM:limits.mountHeightM,mountHeightSource:'模型假设',roadReachabilityVerified:false,emcCounts:{...chosen.emc.counts}});
  progress({stage:'select',completed:selected.length,total:Math.min(limits.maxDevices,Math.max(1,covering.length))});await yieldTask();
 }
 if(!selected.length){
  recordSearchOutcome([...remaining]);
  summary.status=!summary.searchExhausted?'partial':summary.search.emcRejectedCandidates?'emc-unavailable':'no-candidate';
  summary.message=summary.status==='emc-unavailable'?'找到可覆盖候选，但合法频道均会新增 fail 级 EMC 冲突；未部署设备，原盲点全部保留。':summary.status==='no-candidate'?'没有找到同时满足开阔地表、真实覆盖与 EMC 要求的候选点；未部署设备，原盲点全部保留。':'本次计算停止时仍有盲点，未部署设备，原盲点全部保留；这不代表已证明不可行。';
  if(summary.remainingReason)summary.message+=` 搜索结论：${summary.remainingReason}。`;
  return resultWithoutDevices(plan,summary);
 }
 // 对原方案+全部移动设备逐设备、逐采样、逐工况重算；贡献与独立覆盖由同一矩阵得到。
 const finalEmc=analyzeEmc(devices),coverage=conditions.map(()=>new Uint16Array(n)),deviceCoverage=devices.map(()=>conditions.map(()=>new Uint8Array(n)));
 for(let k=0;k<devices.length;k++){
  const device=devices[k];
  for(let j=0;j<n;j++){
   const sample=samplesList[j],base={...target,position:sample.position},quick=evaluateSensor(device,base,environment,{known:true,blocked:false,buildingCount:0});
   if(quick.reasons.some(reason=>GEOMETRIC.includes(reason)))continue;
   const context=query.trace(device.position,sample.position);
   for(let c=0;c<conditions.length;c++){
    const condition=conditions[c],penalty=finalEmc.penalties[device.id]??0,result=evaluateSensor(device,{...base,...condition.target},{...condition.environment,cochannelDb:condition.environment.cochannelDb+penalty},context);
    if(result.status==='within-model'&&result.marginDb!==null&&result.marginDb>=settings.marginReserveDb){deviceCoverage[k][c][j]=1;coverage[c][j]++;}
   }
  }
  progress({stage:'recalculate',completed:k+1,total:devices.length});await yieldTask();
 }
 const addedIds=new Set(selected.map(item=>item.deviceId)),newFailCount=finalEmc.conflicts.filter(c=>c.severity==='fail'&&(addedIds.has(c.a)||addedIds.has(c.b))).length;
 if(newFailCount)throw Error('移动补盲 EMC 复核发现新增 fail，已停止生成派生方案');
 for(let c=0;c<conditions.length;c++)for(let j=0;j<n;j++)if(original.coverage[c][j]>0&&coverage[c][j]===0)throw Error('移动补盲覆盖复核异常：原已覆盖采样点发生回退');
 const coverageContributions=Object.fromEntries(devices.map((device,k)=>[device.id,conditions.map((condition,c)=>{
  let coveredSamples=0,independentSamples=0;for(let j=0;j<n;j++)if(deviceCoverage[k][c][j]){coveredSamples++;if(coverage[c][j]===1)independentSamples++;}
  return {condition:condition.id,coveredSamples,independentSamples};
 })]));
 const finalCoverage=coverage.map(row=>Array.from(row)),blindspots=[];
 for(let c=0;c<conditions.length;c++)blindspots.push(await classify({city,samples:samplesList,coverageRow:finalCoverage[c],devices,query,target,environment:conditions[c].environment,conditionId:conditions[c].id}));
 const coveredSampleIds=blindIndices.filter(j=>finalCoverage[conditionIndex][j]>0).map(j=>samplesList[j].id),remainingSampleIds=blindIndices.filter(j=>finalCoverage[conditionIndex][j]===0).map(j=>samplesList[j].id);
 recordSearchOutcome(remainingSampleIds,!remaining.size&&remainingSampleIds.length>0);
 // Compress equal visibility patterns. The resource estimate needs no sample IDs or positions.
 const signatures=new Map();
 for(const index of blindIndices){
  const cars=[];
  for(let k=0;k<selected.length;k++)if(deviceCoverage[plan.devices.length+k][conditionIndex][index])cars.push(k);
  const key=cars.join(',');
  if(!signatures.has(key))signatures.set(key,{cars,count:0});
  signatures.get(key).count++;
 }
 summary.coverageGroups=[...signatures.values()];
 const addedCost=selected.reduce((total,item)=>total+modelCost(settings,item.device)+0.2,0),sites=[...structuredClone(plan.sites),...selected.map(item=>item.site)];
 summary.radarPresetIds=[...new Set(selected.map(item=>item.device.presetId))];
 summary.radarPresetId=summary.radarPresetIds.length===1?summary.radarPresetIds[0]:null;
 Object.assign(summary,{status:remainingSampleIds.length?'partial':'covered',addedDeviceCount:selected.length,addedDeviceIds:selected.map(item=>item.deviceId),addedCost,totalCost:plan.cost+addedCost,afterBlindCount:remainingSampleIds.length,coveredSampleIds,remainingSampleIds,selected:selected.map((item,k)=>({deviceId:item.deviceId,siteId:item.site.id,presetId:item.device.presetId,position:[...item.device.position],frequencyGHz:item.device.parameters.frequencyGHz,anchorSampleId:item.anchorSampleId,searchPhase:item.searchPhase,newlyCoveredSampleIds:item.newlyCoveredSampleIds,coverSampleIds:blindIndices.filter(j=>deviceCoverage[plan.devices.length+k][conditionIndex][j]).map(j=>samplesList[j].id),mountHeightM:limits.mountHeightM,mountHeightSource:'模型假设',roadReachabilityVerified:false})),emc:{beforeCounts:{...originalEmc.counts},afterCounts:{...finalEmc.counts},newFailCount}});
 summary.message=`新增 ${selected.length} 台警车移动雷达。当前工况复核覆盖 ${coveredSampleIds.length}/${blindIndices.length} 个原始采样盲点。`+
  (remainingSampleIds.length?`仍有 ${remainingSampleIds.length} 个未覆盖。${summary.remainingReason?` 搜索结论：${summary.remainingReason}。`:''}`:'该工况采样盲点已全部覆盖。')+' 其余工况已同步重算。';
 const derivedPlan={...structuredClone(plan),devices,sites,exclusionEvidence:createDeploymentExclusionEvidence(devices,sites,exclusion),cost:plan.cost+addedCost,installationProxy:plan.installationProxy+selected.length,metrics:coverageMetrics(finalCoverage,samplesList,conditions),coverage:finalCoverage,coverageContributions,deployable:finalEmc.counts.fail===0,derivation:summary};
 derivedPlan.deviceBands=Object.fromEntries(devices.map((d,k)=>[d.id,coverageBands(d,samplesList,deviceCoverage[k])]));
 exclusion.assertDevices(devices,sites);
 const emc={...finalEmc,text:emcVerdictText(finalEmc),remediation:plan.emcRemediation??null,mobileRepair:{beforeCounts:{...originalEmc.counts},afterCounts:{...finalEmc.counts},newFailCount}};
 return {planId:plan.id,plan:derivedPlan,blindspots,emc,summary};
}
