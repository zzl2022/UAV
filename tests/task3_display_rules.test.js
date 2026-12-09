import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {matchDisplayRules} from '../src/task3/display-rules.js';
import {createDevice,DEFAULT_ENV,DEFAULT_TARGET} from '../src/sensors/presets.js';

const book=JSON.parse(readFileSync(new URL('../public/data/cross-map-deployment-rules.json',import.meta.url)));
const rules=book.displayRules;
const conditions=['nominal','silent','weather','interference'];

function makeFixture(){
 const devices=[
  createDevice('radar-03d','radar',[0,10,0]),
  createDevice('optical-nvt','optical',[30,10,0]),
  createDevice('acoustic-cry','acoustic',[10,10,0]),
  createDevice('radio-x1c','radio',[20,10,0]),
 ];
 const values={
  radar:[10,9,8,7],
  optical:[8,8,7,6],
  acoustic:[5,5,4,4],
  radio:[12,0,10,8],
 };
 const coverageContributions=Object.fromEntries(devices.map(device=>[device.id,
  conditions.map((condition,index)=>({condition,coveredSamples:values[device.id][index],independentSamples:1}))]));
 const linkExamples=Object.fromEntries(devices.map((device,index)=>[device.id,[
  {condition:'nominal',sampleId:'s1',sampleIndex:0,position:[1,30,0],covered:true,status:'within-model',marginDb:20+index,reasons:[]},
  ...(device.type==='radio'?[{condition:'nominal',sampleId:'s2',sampleIndex:1,position:[2,30,0],covered:false,status:'out-of-band',marginDb:null,reasons:['目标信号不在接收频段']}]:[]),
 ]]));
 const metrics=conditions.map((condition,index)=>({condition,covered:[90,80,85,88][index],total:100,coverageRate:[.9,.8,.85,.88][index]}));
 const plan={
  id:'balanced',name:'均衡型',cost:20,budget:100,maxDevices:4,devices,
  sites:devices.map((device,index)=>({id:`site-${index}`,buildingId:`building-${index}`,position:[...device.position]})),
  metrics,coverageContributions,linkExamples,
 };
 const report={
  settings:{budget:100,maxDevices:4,installationHeightM:2,buildingExclusions:{buildingIds:[]}},
  environment:{...DEFAULT_ENV,trafficDb:35,emNoiseDb:0},
  target:{...DEFAULT_TARGET,emitting:true,rcs:.01,size:.5,sourceDb:90,frequencyGHz:2.4},
  conditions:conditions.map(id=>({id,name:id})),
  plans:[plan],recommendedId:plan.id,
  blindspots:{balanced:[{conditionId:'nominal',stats:{total:2,byCategory:{gap:1,shadow:1}},points:[
   {sampleId:'gap',position:[0,0,0],agl:20,core:true,category:'gap',cause:{gapWidthM:40,buildingIds:['b1','b2']}},
   {sampleId:'shadow',position:[50,0,0],agl:20,core:false,category:'shadow',cause:{blockerDistanceM:60}},
  ]}]},
  threatsByPlan:{balanced:{swarm:{frames:[{
   time:8,
   targets:Array.from({length:20},(_,index)=>({id:`t${index}`,detectedBy:index<16?[{id:'radio'}]:[]})),
   overflow:[{deviceId:'radio',targetId:'t16'}],
  }]}}},
 };
 const run={runId:'run-test',rulesInput:{perHeightBlind:[
  {height:20,validGridCells:100,blindGridCells:20},
  {height:45,validGridCells:100,blindGridCells:5},
 ]}};
 const buildings=[{id:'b1',height:40},{id:'b2',height:10}];
 return {report,plan,run,buildings};
}

const statusOf=(rows,id)=>rows.find(row=>row.rule.id===id).status;

test('展示规则：单次推演可匹配详细规则与精简规则',()=>{
 const {report,plan,run,buildings}=makeFixture();
 const rows=matchDisplayRules(rules,report,plan,run,buildings);
 assert.equal(rows.length,9);
 assert.deepEqual(rows.map(row=>row.rule.id),['R1','R2','R3','R4','R5','R6','R7','R8','R9']);
 for(const id of ['R1','R2','R3','R4','R7','R8'])assert.equal(statusOf(rows,id),'已匹配',`${id} 应匹配`);
 for(const id of ['R5','R6','R9'])assert.equal(statusOf(rows,id),'本轮未触发',`${id} 默认不应触发`);
 assert.deepEqual(rows.find(row=>row.rule.id==='R1').deviceIds.sort(),['acoustic','optical','radar']);
 assert.deepEqual(rows.find(row=>row.rule.id==='R7').deviceIds,['radio']);
});

test('展示规则：小目标、强噪声和组合工况可分别触发',()=>{
 const base=makeFixture();
 const small=structuredClone(base);small.report.target.rcs=.001;
 assert.equal(statusOf(matchDisplayRules(rules,small.report,small.plan,small.run,small.buildings),'R5'),'已匹配');

 const noisy=structuredClone(base);noisy.report.environment.trafficDb=70;
 assert.equal(statusOf(matchDisplayRules(rules,noisy.report,noisy.plan,noisy.run,noisy.buildings),'R6'),'已匹配');

 const combined=structuredClone(base);
 Object.assign(combined.report.environment,{rainMmH:45,visibilityKm:.5,illuminanceLux:.05,trafficDb:70,emNoiseDb:15});
 Object.assign(combined.report.target,{rcs:.001,size:.2,sourceDb:85});
 Object.assign(combined.report.settings,{maxDevices:32,budget:500,installationHeightM:8});
 assert.equal(statusOf(matchDisplayRules(rules,combined.report,combined.plan,combined.run,combined.buildings),'R9'),'已匹配');

 const noHeight=structuredClone(combined);
 delete noHeight.report.settings.installationHeightM;
 assert.equal(statusOf(matchDisplayRules(rules,noHeight.report,noHeight.plan,noHeight.run,noHeight.buildings),'R9'),'缺少C01设置');
});

test('展示规则：采样层不含20/45米时 R2 不拿其他高度层替代',()=>{
 const {report,plan,run,buildings}=makeFixture();
 run.rulesInput.perHeightBlind=[
  {height:30,validGridCells:100,blindGridCells:20},
  {height:60,validGridCells:100,blindGridCells:2},
 ];
 for(const point of report.blindspots.balanced[0].points)point.agl=30;
 const rows=matchDisplayRules(rules,report,plan,run,buildings);
 assert.equal(statusOf(rows,'R2'),'缺少20/45米采样层');
});

test('展示规则：缺少建筑高度时 R1 如实标记证据不足',()=>{
 const {report,plan,run}=makeFixture();
 const rows=matchDisplayRules(rules,report,plan,run,[]);
 assert.equal(statusOf(rows,'R1'),'缺少建筑高度证据');
});
