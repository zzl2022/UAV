import test from 'node:test';
import assert from 'node:assert/strict';
import {createDevice,DEFAULT_ENV,DEFAULT_TARGET} from '../src/sensors/presets.js';
import {EQUIPMENT_CHANNELS_GHZ} from '../src/task3/constants.js';
import {repairPlanWithMobileRadars,applyMobileRepairResult,restoreMobileRepairSnapshot,MOBILE_REPAIR_LIMITS} from '../src/task3/mobile-repair.js';

const equipment=[{id:'radar-03d',type:'radar'}];
const sample=(id,x,z)=>({id,position:[x,30,z],agl:30,core:true,weight:3});
const makeFixture=(samples,devices=[])=>({
 city:{buildings:[]},sampling:{samples,bounds:{west:-1500,east:1500,south:-1500,north:1500,core:[0,0,0]}},
 plan:{id:'balanced',name:'测试方案',devices,sites:devices.map((d,i)=>({id:`base-${i}`,position:[...d.position],installationProxy:1})),cost:devices.length*12,installationProxy:devices.length,coverage:Array.from({length:4},()=>samples.map(()=>0)),metrics:[],coverageContributions:{}},
});
const query={
 groundAt:()=>0,surfaceAt:(x,z)=>z>500?20:0,
 trace:()=>({known:true,blocked:false,buildingCount:0,sensorGround:0,targetGround:0}),
};
const adapters={
 evaluate(device,target){
  if(!device.mobileRepair)return {status:'out-of-model',marginDb:null,reasons:['超出标称距离']};
  const distance=Math.hypot(...device.position.map((value,index)=>value-target.position[index])),covered=distance<=220;
  return {status:covered?'within-model':'out-of-model',marginDb:covered?12:null,reasons:covered?[]:['超出标称距离']};
 },
 classifyBlindSpots({samples,coverageRow,conditionId}){
  const points=samples.flatMap((item,j)=>coverageRow[j]===0?[{sampleId:item.id,position:item.position,agl:item.agl,core:item.core,category:'other',cause:{reason:'测试'}}]:[]);
  return {conditionId,points,stats:{total:points.length,byCategory:{gap:0,corner:0,lowFacade:0,shadow:0,other:points.length}}};
 },
};
const run=fixture=>repairPlanWithMobileRadars({...fixture,query,equipment,settings:{marginReserveDb:3,costs:{radar:12}},environment:DEFAULT_ENV,target:DEFAULT_TARGET,conditionId:'nominal',adapters,limits:{...MOBILE_REPAIR_LIMITS,radiiM:[80,180,350]}});

test('移动补盲仅移除真实覆盖 sampleId，部分覆盖时保留其余盲点并重算全部工况贡献',async()=>{
 const fixture=makeFixture([sample('s-covered',0,0),sample('s-remaining',0,1000)]),original=structuredClone(fixture.plan),result=await run(fixture);
 assert.equal(result.summary.status,'partial');assert.deepEqual(result.summary.coveredSampleIds,['s-covered']);assert.deepEqual(result.summary.remainingSampleIds,['s-remaining']);
 assert.equal(result.summary.searchExhausted,true);assert.equal(result.summary.stopReason,'candidate-search-exhausted');assert.deepEqual(result.summary.search.unsearchedRemainingSampleIds,[]);assert.match(result.summary.remainingReason,/已耗尽/);
 assert.ok(result.summary.addedDeviceCount>0);assert.equal(result.summary.emc.newFailCount,0);assert.deepEqual(fixture.plan,original,'输入原方案不得被原地修改');
 for(let c=0;c<4;c++){
  assert.ok(result.plan.coverage[c][0]>0);assert.equal(result.plan.coverage[c][1],0);assert.equal(result.blindspots[c].stats.total,1);assert.deepEqual(result.blindspots[c].points.map(p=>p.sampleId),['s-remaining']);
  const mobile=result.plan.devices.find(d=>d.id===result.summary.addedDeviceIds[0]);assert.ok(mobile.mobileRepair);assert.equal(result.plan.coverageContributions[mobile.id][c].coveredSamples,1);
 }
 assert.equal(result.plan.cost,original.cost+result.summary.addedCost);assert.equal(result.summary.originalComparisonUnchanged,true);
 for(const [index,device] of result.plan.devices.entries()){
  const evidence=result.plan.exclusionEvidence.devices[device.id];assert.equal(evidence.checked,true);assert.equal(evidence.blocked,false);assert.deepEqual(evidence.position,device.position);assert.equal(evidence.siteId,result.plan.sites[index].id);
 }
});

test('移动补盲可全部覆盖当前盲点，且新增设备使用合法频道与地表假设记录',async()=>{
 const fixture=makeFixture([sample('s-a',-60,0),sample('s-b',60,0)]),result=await run(fixture);
 assert.equal(result.summary.status,'covered');assert.equal(result.summary.afterBlindCount,0);assert.deepEqual(new Set(result.summary.coveredSampleIds),new Set(['s-a','s-b']));
 for(const row of result.blindspots)assert.equal(row.stats.total,0);
 for(const device of result.plan.devices){
  assert.ok(EQUIPMENT_CHANNELS_GHZ[device.presetId].includes(device.parameters.frequencyGHz));assert.equal(device.mobileRepair.roadReachabilityVerified,false);assert.equal(device.mobileRepair.mountHeightM,2);assert.equal(device.mobileRepair.mountHeightSource,'模型假设');assert.equal(device.mobileRepair.deployment,'警车移动部署');
 }
 const site=result.plan.sites.at(-1);assert.equal(site.deployment,'police-car');assert.equal(site.groundM,site.surfaceM);assert.match(site.installation,/警车移动部署/);assert.match(site.installation,/挂载高度 2 m/);assert.doesNotMatch(site.installation,/不代表道路可达|模型假设/);
 const deployActions=result.summary.actions.filter(action=>action.action==='deploy-mobile-radar');assert.equal(deployActions.length,result.summary.addedDeviceCount);assert.deepEqual(new Set(deployActions.flatMap(action=>action.newlyCoveredSampleIds)),new Set(result.summary.coveredSampleIds));
 assert.deepEqual(new Set(result.summary.selected.flatMap(row=>row.coverSampleIds)),new Set(result.summary.coveredSampleIds),'每个驻点须保留最终复核的完整覆盖，供有限车辆调度复用');
 for(const row of result.summary.selected)assert.ok(row.newlyCoveredSampleIds.every(id=>row.coverSampleIds.includes(id)));
 for(const action of deployActions){assert.ok(EQUIPMENT_CHANNELS_GHZ[action.presetId].includes(action.frequencyGHz));assert.equal(action.mountHeightM,2);assert.equal(action.roadReachabilityVerified,false);assert.ok(action.deviceId);assert.ok(action.siteId);}
});

test('屋顶或无开阔地表候选时不生成虚假设备',async()=>{
 const fixture=makeFixture([sample('s-a',0,0)]),result=await repairPlanWithMobileRadars({...fixture,query:{...query,surfaceAt:()=>30},equipment,settings:{marginReserveDb:3,costs:{radar:12}},environment:DEFAULT_ENV,target:DEFAULT_TARGET,adapters});
 assert.equal(result.summary.status,'no-candidate');assert.equal(result.summary.search.validGroundCandidates,0);assert.equal(result.summary.searchExhausted,true);assert.equal(result.summary.stopReason,'no-open-ground');assert.equal(result.summary.addedDeviceCount,0);assert.equal(result.plan.devices.length,0);assert.deepEqual(result.plan.coverage,fixture.plan.coverage);assert.match(result.summary.message,/原盲点全部保留/);
});

test('未选雷达预设时明确提示且不搜索、不部署',async()=>{
 const fixture=makeFixture([sample('s-a',0,0)]);let queried=false;
 const result=await repairPlanWithMobileRadars({...fixture,query:{...query,groundAt(){queried=true;return 0;}},equipment:[{id:'optical-nvt',type:'optical'}],settings:{marginReserveDb:3,costs:{radar:12}},environment:DEFAULT_ENV,target:DEFAULT_TARGET,adapters});
 assert.equal(result.summary.status,'no-radar');assert.equal(result.summary.addedDeviceCount,0);assert.equal(queried,false);assert.match(result.summary.message,/未选择雷达预设/);assert.deepEqual(result.plan.coverage,fixture.plan.coverage);
});

test('候选会新增 EMC fail 时全部拒绝并保留盲点',async()=>{
 const channels=EQUIPMENT_CHANNELS_GHZ['radar-03d'],frequencies=[...channels,channels[0]],devices=frequencies.map((frequencyGHz,index)=>{const device=createDevice('radar-03d',`base-${index}`,[0,3,0]);device.parameters.frequencyGHz=frequencyGHz;return device;});
 const fixture=makeFixture([sample('s-a',0,0)],devices),result=await run(fixture);
 assert.equal(result.summary.status,'emc-unavailable');assert.ok(result.summary.search.emcRejectedCandidates>0);assert.equal(result.summary.searchExhausted,true);assert.equal(result.summary.stopReason,'emc-rejected');assert.deepEqual(result.summary.remainingSampleIds,['s-a']);assert.equal(result.summary.addedDeviceCount,0);assert.equal(result.plan.devices.length,devices.length);assert.deepEqual(result.plan.coverage,fixture.plan.coverage);assert.match(result.summary.message,/新增 fail/);
 const rejectActions=result.summary.actions.filter(action=>action.action==='reject-candidate-emc');assert.equal(rejectActions.length,result.summary.search.emcRejectedCandidates);assert.ok(rejectActions.every(action=>action.attemptedFrequenciesGHz.length===channels.length));
});

test('派生结果重复应用不叠加，取消后完整恢复原设备、盲点与 EMC',async()=>{
 const fixture=makeFixture([sample('s-a',0,0)]),result=await run(fixture),report={plans:[fixture.plan],blindspots:{balanced:[{conditionId:'nominal',points:[{sampleId:'s-a'}],stats:{total:1}}]},emc:{balanced:{verdict:'pass',counts:{fail:0,warning:0}}}},original=structuredClone(report);
 const snapshot=applyMobileRepairResult(report,result),derivedDeviceCount=report.plans[0].devices.length;applyMobileRepairResult(report,result);
 assert.equal(report.plans[0].devices.length,derivedDeviceCount);assert.ok(report.mobileRepair);
 restoreMobileRepairSnapshot(report,snapshot);assert.deepEqual(report,original);restoreMobileRepairSnapshot(report,snapshot);assert.deepEqual(report,original,'重复取消必须幂等');
});

test('粗筛只用一个锚点时，细搜仍可覆盖所有分离的采样点',async()=>{
 const fixture=makeFixture([sample('west',-1000,0),sample('east',1000,0)]);
 const result=await repairPlanWithMobileRadars({...fixture,query,equipment,settings:{marginReserveDb:3,costs:{radar:12}},environment:DEFAULT_ENV,target:DEFAULT_TARGET,adapters,
  limits:{...MOBILE_REPAIR_LIMITS,maxAnchors:1,radiiM:[],fineRadiusM:50}});
 assert.equal(result.summary.search.fineAnchors,2);
 assert.equal(result.summary.addedDeviceCount,2);
 assert.equal(result.summary.afterBlindCount,0);
});

test('首批细搜候选均不满足 EMC 时继续检查同一锚点剩余候选',async()=>{
 const fixture=makeFixture([sample('a',0,0)]);
 const emcAnalysis=devices=>{
  const conflicts=devices.filter(d=>d.position[0]<50).map(d=>({a:d.id,b:'fixed',severity:'fail'}));
  return {counts:{fail:conflicts.length,warning:0},penalties:{},conflicts,verdict:conflicts.length?'fail':'pass'};
 };
 const result=await repairPlanWithMobileRadars({...fixture,query,equipment,settings:{marginReserveDb:3,costs:{radar:12}},environment:DEFAULT_ENV,target:DEFAULT_TARGET,adapters:{...adapters,emcAnalysis},
  limits:{...MOBILE_REPAIR_LIMITS,radiiM:[],fineRadiusM:50,maxFineCoveringPerAnchor:1}});
 assert.ok(result.summary.search.emcRejectedCandidates>1);
 assert.equal(result.summary.afterBlindCount,0);assert.equal(result.summary.emc.newFailCount,0);
});

test('有采样但缺少当前工况计数时不能报告零盲区',async()=>{
 const fixture=makeFixture([sample('a',0,0)]);fixture.plan.coverage=[];
 await assert.rejects(run(fixture),/覆盖数据与采样点不一致/);
});

test('局部候选均无开阔地表时继续复核模型范围内其他网格',async()=>{
 const fixture=makeFixture([sample('a',0,0)]);
 fixture.sampling.bounds={west:-180,east:180,south:-80,north:80};
 const result=await repairPlanWithMobileRadars({...fixture,query:{...query,surfaceAt:x=>x>90?0:20},equipment,settings:{marginReserveDb:3,costs:{radar:12}},environment:DEFAULT_ENV,target:DEFAULT_TARGET,
  adapters,limits:{radiiM:[],fineRadiusM:25}});
 assert.equal(result.summary.afterBlindCount,0);
 assert.equal(result.summary.selected[0].searchPhase,'area-grid');
 assert.equal(result.summary.search.fineGroundCandidates,0);
 assert.ok(result.summary.search.areaGroundCandidates>0);
});

test('用户已选的不同雷达可分别覆盖各自有效的采样点，派生记录与实际设备对应',async()=>{
 const fixture=makeFixture([sample('a',-900,0),sample('b',900,0)]);
 const evaluate=(device,target)=>device.presetId===(target.position[0]<0?'radar-02c':'radar-03d')
  ?adapters.evaluate(device,target):{status:'out-of-model',marginDb:null,reasons:['超出标称距离']};
 const result=await repairPlanWithMobileRadars({...fixture,query,equipment:[...equipment,{id:'radar-02c',type:'radar'}],settings:{marginReserveDb:3,costs:{radar:12}},environment:DEFAULT_ENV,target:DEFAULT_TARGET,
  adapters:{...adapters,evaluate},limits:{...MOBILE_REPAIR_LIMITS,radiiM:[],fineRadiusM:50}});
 assert.equal(result.summary.afterBlindCount,0);assert.equal(result.summary.radarPresetId,null);
 assert.deepEqual(new Set(result.summary.radarPresetIds),new Set(['radar-02c','radar-03d']));
 for(const row of result.summary.selected)assert.equal(row.presetId,result.plan.devices.find(d=>d.id===row.deviceId).presetId);
});

test('超过旧车辆、锚点与粗候选上限时仍逐个搜索后续盲点且不重复占位',async()=>{
 const samples=Array.from({length:13},(_,index)=>sample(`s-${index}`,-3000+index*500,0));
 const fixture=makeFixture(samples);fixture.sampling.bounds={west:-3500,east:3500,south:-250,north:250,core:[0,0,0]};
 const emcAnalysis=devices=>({counts:{fail:0,warning:0},penalties:Object.fromEntries(devices.map(device=>[device.id,0])),conflicts:[],verdict:'pass'});
 const result=await repairPlanWithMobileRadars({...fixture,query,equipment,settings:{marginReserveDb:3,costs:{radar:12}},environment:DEFAULT_ENV,target:DEFAULT_TARGET,adapters:{...adapters,emcAnalysis},
  limits:{...MOBILE_REPAIR_LIMITS,maxAnchors:1,maxCandidates:1,maxFineCandidatesPerAnchor:1,maxFineCoveringPerAnchor:1,radiiM:[80],fineRadiusM:0}});
 assert.equal(result.summary.status,'covered');assert.equal(result.summary.addedDeviceCount,13);assert.equal(result.summary.search.anchors,1);
 assert.equal(result.summary.search.coarseGroundCandidates,1);assert.equal(result.summary.afterBlindCount,0);
 assert.equal(new Set(result.summary.selected.map(row=>row.position[0].toFixed(3)+','+row.position[2].toFixed(3))).size,13);
 assert.deepEqual(new Set(result.summary.coveredSampleIds),new Set(samples.map(item=>item.id)));
});

test('细搜单候选批次被 EMC 拒绝后保留偏移游标并继续使用后续局部候选',async()=>{
 const fixture=makeFixture([sample('a',0,0)]);
 const emcAnalysis=devices=>{
  const conflicts=devices.filter(device=>device.position[0]<50).map(device=>({a:device.id,b:'fixed',severity:'fail'}));
  return {counts:{fail:conflicts.length,warning:0},penalties:{},conflicts,verdict:conflicts.length?'fail':'pass'};
 };
 const result=await repairPlanWithMobileRadars({...fixture,query,equipment,settings:{marginReserveDb:3,costs:{radar:12}},environment:DEFAULT_ENV,target:DEFAULT_TARGET,adapters:{...adapters,emcAnalysis},
  limits:{...MOBILE_REPAIR_LIMITS,radiiM:[],fineRadiusM:50,maxFineCandidatesPerAnchor:1,maxFineCoveringPerAnchor:1}});
 assert.equal(result.summary.status,'covered');assert.equal(result.summary.selected[0].searchPhase,'fine-grid');
 assert.ok(result.summary.selected[0].position[0]>=50);assert.ok(result.summary.search.fineEvaluatedCandidates>1);assert.ok(result.summary.search.emcRejectedCandidates>1);
});

test('全部定义候选均无真实覆盖时返回不可覆盖证据与剩余 ID，而非部分搜索猜测',async()=>{
 const fixture=makeFixture([sample('a',0,0)]);fixture.sampling.bounds={west:-25,east:25,south:-25,north:25,core:[0,0,0]};
 const evaluate=()=>({status:'out-of-model',marginDb:null,reasons:['超出标称距离']});
 const result=await repairPlanWithMobileRadars({...fixture,query,equipment,settings:{marginReserveDb:3,costs:{radar:12}},environment:DEFAULT_ENV,target:DEFAULT_TARGET,
  adapters:{...adapters,evaluate},limits:{...MOBILE_REPAIR_LIMITS,radiiM:[],fineRadiusM:0,fineGridStepM:25}});
 assert.equal(result.summary.status,'no-candidate');assert.equal(result.summary.searchExhausted,true);assert.equal(result.summary.stopReason,'no-covering-candidate');
 assert.deepEqual(result.summary.remainingSampleIds,['a']);assert.deepEqual(result.summary.search.unsearchedRemainingSampleIds,[]);
 assert.match(result.summary.remainingReason,/没有候选通过目标工况真实覆盖检查/);assert.match(result.summary.message,/已耗尽/);assert.equal(result.summary.addedDeviceCount,0);
});

test('显式设备计算保护停止时保留部分结果但不能声称候选不可行或搜索耗尽',async()=>{
 const fixture=makeFixture([sample('a',0,0),sample('b',1000,0)]);
 const result=await repairPlanWithMobileRadars({...fixture,query,equipment,settings:{marginReserveDb:3,costs:{radar:12}},environment:DEFAULT_ENV,target:DEFAULT_TARGET,adapters,
  limits:{...MOBILE_REPAIR_LIMITS,radiiM:[80],maxCandidates:1,maxDevices:1}});
 assert.equal(result.summary.status,'partial');assert.equal(result.summary.addedDeviceCount,1);assert.deepEqual(result.summary.coveredSampleIds,['a']);assert.deepEqual(result.summary.remainingSampleIds,['b']);
 assert.equal(result.summary.searchExhausted,false);assert.equal(result.summary.stopReason,'device-limit');assert.deepEqual(result.summary.search.unsearchedRemainingSampleIds,['b']);assert.match(result.summary.message,/不能据此判定不可行/);
});

test('原方案已经占用的唯一候选位置不会再次部署移动雷达',async()=>{
 const base=createDevice('radar-03d','base',[0,3,0]),fixture=makeFixture([sample('a',0,0)],[base]);
 fixture.sampling.bounds={west:-10,east:10,south:-10,north:10,core:[0,0,0]};
 const result=await repairPlanWithMobileRadars({...fixture,query,equipment,settings:{marginReserveDb:3,costs:{radar:12}},environment:DEFAULT_ENV,target:DEFAULT_TARGET,adapters,
  limits:{...MOBILE_REPAIR_LIMITS,radiiM:[],fineRadiusM:0}});
 assert.equal(result.summary.status,'no-candidate');assert.equal(result.summary.searchExhausted,true);assert.equal(result.summary.stopReason,'no-unoccupied-ground');
 assert.ok(result.summary.search.occupiedGroundRejections>0);assert.equal(result.summary.addedDeviceCount,0);assert.equal(result.plan.devices.length,1);assert.deepEqual(result.plan.devices[0].position,[0,3,0]);
});
