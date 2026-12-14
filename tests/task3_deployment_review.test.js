import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import loadHighs from 'highs';
import {estimateFleetCoverage} from '../src/task3/fleet-capacity.js';
import {planCrewShifts,shiftClock} from '../src/task3/fleet-shifts.js';
import {shiftAt} from '../src/task3/fleet-playback-bar.js';
import {comparisonInputs,createRuleComparisonSnapshot,matchDeploymentRules} from '../src/task3/rule-matches.js';
import {renderRuleBook} from '../src/task3/review-panels.js';
import {createDevice,DEFAULT_ENV,DEFAULT_TARGET} from '../src/sensors/presets.js';
import {remediateEmcConflicts} from '../src/task3/pipeline.js';
import {generateSamples,DEFAULT_SETTINGS} from '../src/planning/optimizer.js';

const book=JSON.parse(readFileSync(new URL('../public/data/cross-map-deployment-rules.json',import.meta.url)));
const rule=id=>book.acceptedRules.find(row=>row.id===id);
const conditionIds=['nominal','silent','weather','interference'];
const report=()=>({settings:{...DEFAULT_SETTINGS,installationHeightM:2,budget:360,maxDevices:24},environment:{...DEFAULT_ENV},target:{...DEFAULT_TARGET},conditions:conditionIds.map(id=>({id,name:id})),origin:[0,0,0]});
function makePlan(){
 const devices=[createDevice('radio-x1c','rx',[0,0,0]),createDevice('radar-03d','tx',[30,0,0]),createDevice('acoustic-cry','ac',[10,0,0])];
 const values={rx:[12,0,8,10],tx:[10,9,8,7],ac:[6,5,4,6]};
 const coverageContributions=Object.fromEntries(devices.map(device=>[device.id,conditionIds.map((condition,index)=>({condition,coveredSamples:values[device.id][index],independentSamples:Math.min(2,values[device.id][index])}))]));
 const linkExamples=Object.fromEntries(devices.map((device,index)=>[device.id,[1,2].map(sample=>({condition:'nominal',sampleId:`s${sample}`,sampleIndex:sample-1,position:[sample,30,0],covered:true,status:'within-model',marginDb:20+index*5+sample,reasons:[]}))]));
 const metrics=conditionIds.map((condition,index)=>({condition,covered:[90,80,85,88][index],total:100,coverageRate:[.9,.8,.85,.88][index]}));
 return {id:'balanced',name:'均衡型',budget:100,maxDevices:3,cost:20,devices,sites:devices.map((device,index)=>({id:`site-${index}`,buildingId:`building-${index}`,position:[...device.position]})),metrics,coverageContributions,linkExamples};
}
function fixture(){const r=report(),p=makePlan();r.plans=[p];r.recommendedId=p.id;return {r,p,run:{runId:'run-current'}};}
const rows=(r,p,prior=null,run={runId:'run-current'})=>Object.fromEntries(matchDeploymentRules(book.acceptedRules,r,p,prior,run).map(row=>[row.rule.id,row]));
const ids=(r,p,prior=null)=>Object.fromEntries(Object.entries(rows(r,p,prior)).map(([id,row])=>[id,row.deviceIds]));
const snapshot=(r,id='run-base')=>createRuleComparisonSnapshot(r,{runId:id});
function setPairedField(r,id,value){const trigger=rule(id).trigger,[group,key]=trigger.field.split('.');r[group][key]=value;}
function acousticDelta(before,after){
 const sum=(environment,traffic)=>10*Math.log10([35,traffic,environment.constructionDb,environment.crowdDb,environment.windNoiseDb,environment.rainNoiseDb].reduce((total,value)=>total+10**(value/10),0));
 return sum(before,before.trafficDb)-sum(after,after.trafficDb);
}
function pairedFixture(id){
 const current=fixture(),base=fixture(),trigger=rule(id).trigger;
 setPairedField(base.r,id,trigger.from);setPairedField(current.r,id,trigger.to);
 const types=id==='R02'?['tx']:id==='R03'?['rx','tx']:['ac'];
 const expected=id==='R02'?10*Math.log10(trigger.to/trigger.from):id==='R03'?trigger.from-trigger.to:acousticDelta(base.r.environment,current.r.environment);
 for(const deviceId of types)for(const after of current.p.linkExamples[deviceId]){const before=base.p.linkExamples[deviceId].find(row=>row.sampleId===after.sampleId);after.marginDb=before.marginDb+expected;}
 return {current,base,prior:snapshot(base.r),expected};
}
function enableExclusion({r,p}){
 r.settings.buildingExclusions={buildingIds:['one']};
 p.exclusionEvidence={buildingIds:['one'],devices:Object.fromEntries(p.devices.map((device,index)=>[device.id,{checked:true,blocked:false,position:[...device.position],siteId:p.sites[index].id,buildingId:p.sites[index].buildingId}]))};
}
function threatFrame(count){
 const targets=Array.from({length:count},(_,index)=>({id:`target-${index}`,detectedBy:index<Math.min(15,count)?[{id:'rx'}]:[]}));
 return {time:8,targets,overflow:Array.from({length:Math.max(0,count-15)},(_,index)=>({deviceId:'rx',targetId:`target-${index+15}`}))};
}

test('R01：静默贡献正例、零贡献反例、缺贡献与无适用设备状态',()=>{
 const {r,p}=fixture();assert.deepEqual(ids(r,p).R01,['rx','tx','ac']);
 assert.match(rows(r,p).R01.evidence.rx,/12.*0/);assert.match(rows(r,p).R01.evidence.tx,/静默|silent/);
 const silent=r.conditions.find(condition=>condition.id==='silent');r.conditions=r.conditions.filter(condition=>condition.id!=='silent');
 assert.deepEqual(ids(r,p).R01,[]);assert.equal(rows(r,p).R01.status,'本轮未触发');r.conditions.push(silent);
 for(const device of p.devices)for(const contribution of p.coverageContributions[device.id])contribution.coveredSamples=0;
 assert.equal(rows(r,p).R01.status,'本轮未形成实际关联');
 const missing=fixture();delete missing.p.coverageContributions;assert.equal(rows(missing.r,missing.p).R01.status,'缺少设备证据');
 missing.p.devices=missing.p.devices.filter(device=>device.type!=='radio'&&device.type!=='radar'&&device.type!=='acoustic');assert.equal(rows(missing.r,missing.p).R01.status,'无适用设备');
});

for(const [id,expectedText] of [['R02','-10.000'],['R03','-15.000'],['R04','-31.588']]){
 test(`${id}：同图受控链路正例、错误裕量反例、缺对照及输入污染拒绝`,()=>{
  const {current,base,prior}=pairedFixture(id),applicable=id==='R02'?['tx']:id==='R03'?['rx','tx']:['ac'];
  const matched=rows(current.r,current.p,prior)[id];assert.deepEqual(matched.deviceIds,applicable);assert.equal(matched.status,'已匹配');assert.equal(matched.comparisonRunId,'run-base');
  assert.match(matched.evidence[applicable[0]],new RegExp(expectedText.replace('.','\\.')));assert.ok(!JSON.stringify(prior).includes('frames'));
  const wrong=pairedFixture(id);for(const deviceId of applicable)for(const example of wrong.current.p.linkExamples[deviceId])example.marginDb+=1;
  assert.equal(rows(wrong.current.r,wrong.current.p,wrong.prior)[id].status,'未复现规则结果');assert.deepEqual(rows(wrong.current.r,wrong.current.p,wrong.prior)[id].deviceIds,[]);
  assert.equal(rows(current.r,current.p)[id].status,'缺少对照运行');
  assert.equal(rows(current.r,current.p,comparisonInputs(base.r))[id].status,'缺少对照证据','旧输入快照不能冒充设备对照结果');
  const otherMap=structuredClone(prior);otherMap.origin=[1,0,0];otherMap.inputs.origin=[1,0,0];assert.equal(rows(current.r,current.p,otherMap)[id].status,'缺少对照运行');
  const changed=pairedFixture(id);changed.current.r.settings.spacing+=5;assert.equal(rows(changed.current.r,changed.current.p,changed.prior)[id].status,'缺少对照运行');
 });
}

test('R05：频段实判正例、非目标频率反例、缺链路与无 X1C 状态',()=>{
 const {r,p}=fixture();r.target.frequencyGHz=4.9;
 for(const example of p.linkExamples.rx){example.reasons=['目标信号不在接收频段'];example.marginDb=null;example.covered=false;}
 assert.deepEqual(ids(r,p).R05,['rx']);assert.match(rows(r,p).R05.evidence.rx,/接收频段/);
 r.target.frequencyGHz=2.4;assert.equal(rows(r,p).R05.status,'本轮未触发');r.target.frequencyGHz=4.9;
 for(const example of p.linkExamples.rx){example.reasons=[];example.marginDb=20;}
 assert.equal(rows(r,p).R05.status,'本轮未形成实际关联');
 const missing=fixture();missing.r.target.frequencyGHz=4.9;delete missing.p.linkExamples;assert.equal(rows(missing.r,missing.p).R05.status,'缺少设备证据');
 missing.p.devices=missing.p.devices.filter(device=>device.presetId!=='radio-x1c');assert.equal(rows(missing.r,missing.p).R05.status,'无适用设备');
});

test('R06：42 条真实帧链路正例、其他并发反例、缺帧及派生旧帧拒绝',()=>{
 const {r,p}=fixture();r.threatsByPlan={balanced:{swarm:{frames:[threatFrame(42)]}}};
 const matched=rows(r,p).R06;assert.deepEqual(matched.deviceIds,['rx']);assert.match(matched.evidence.rx,/42.*15.*27/);
 r.threatsByPlan.balanced.swarm.frames=[threatFrame(41)];assert.equal(rows(r,p).R06.status,'本轮未触发');
 const missing=fixture();assert.equal(rows(missing.r,missing.p).R06.status,'缺少真实帧');
 const derived=fixture();derived.p.derivation={addedDeviceIds:[],selected:[]};derived.r.threatsByPlan=structuredClone(r.threatsByPlan);assert.equal(rows(derived.r,derived.p).R06.status,'缺少派生方案真实帧');
 const incomplete=fixture();incomplete.r.threatsByPlan={balanced:{swarm:{frames:[{targets:Array.from({length:42},(_,index)=>({id:`t${index}`,detectedBy:[{id:'rx'}]})),overflow:[]}]}}};assert.equal(rows(incomplete.r,incomplete.p).R06.status,'真实帧容量证据不完整');
});

test('R07：最终禁部署验收正例、阻塞反例、缺验收与过期快照拒绝',()=>{
 const current=fixture();enableExclusion(current);const matched=rows(current.r,current.p).R07;assert.deepEqual(matched.deviceIds,['rx','tx','ac']);assert.match(matched.evidence.rx,/禁部署索引验收/);
 const blocked=fixture();enableExclusion(blocked);for(const record of Object.values(blocked.p.exclusionEvidence.devices))record.blocked=true;
 assert.equal(rows(blocked.r,blocked.p).R07.status,'禁部署复核未通过');assert.deepEqual(rows(blocked.r,blocked.p).R07.deviceIds,[]);
 const missing=fixture();missing.r.settings.buildingExclusions={buildingIds:['one']};assert.equal(rows(missing.r,missing.p).R07.status,'缺少设备证据');
 const stale=fixture();enableExclusion(stale);stale.p.exclusionEvidence.devices.rx.position=[999,0,0];assert.deepEqual(rows(stale.r,stale.p).R07.deviceIds,['tx','ac']);
 const off=fixture();assert.equal(rows(off.r,off.p).R07.status,'本轮未触发');off.r.settings.buildingExclusions={buildingIds:['one']};off.p.devices=[];assert.equal(rows(off.r,off.p).R07.status,'无适用设备');
});

test('R08：固定资源正例、超限反例、缺成本与移动增量隔离',()=>{
 const {r,p}=fixture();const matched=rows(r,p).R08;assert.deepEqual(matched.deviceIds,['rx','tx','ac']);assert.match(matched.basis,/设备 3\/3.*成本 20\/100/);
 const violation=fixture();violation.p.cost=101;assert.equal(rows(violation.r,violation.p).R08.status,'固定资源复核未通过');assert.deepEqual(rows(violation.r,violation.p).R08.deviceIds,[]);
 const missing=fixture();delete missing.p.cost;assert.equal(rows(missing.r,missing.p).R08.status,'缺少设备证据');
 const off=fixture();delete off.p.budget;delete off.p.maxDevices;delete off.r.settings.budget;delete off.r.settings.maxDevices;assert.equal(rows(off.r,off.p).R08.status,'本轮未触发');
 const derived=fixture(),mobile=createDevice('radar-03d','mobile',[100,2,100]);mobile.mobileRepair={platform:'police-car'};derived.p.devices.push(mobile);derived.p.cost=32;derived.p.derivation={baseDeviceCount:3,baseCost:20,addedDeviceIds:['mobile'],selected:[{deviceId:'mobile'}]};
 assert.deepEqual(rows(derived.r,derived.p).R08.deviceIds,['rx','tx','ac']);assert.ok(!rows(derived.r,derived.p).R08.applicableIds.includes('mobile'));
});

test('R09：组合覆盖下降正例、未下降反例、缺对照及同设备贡献要求',()=>{
 const current=fixture(),base=fixture(),t=rule('R09').trigger;
 Object.assign(current.r.target,t.target);Object.assign(current.r.environment,t.environment);for(const [key,[,to]] of Object.entries(t.resourceChanges))current.r.settings[key]=to;
 Object.assign(current.p,{budget:500,maxDevices:32,cost:30});Object.assign(base.p,{budget:360,maxDevices:24});
 current.p.metrics=conditionIds.map((condition,index)=>({condition,covered:[70,50,65,75][index],total:100,coverageRate:[.7,.5,.65,.75][index]}));
 current.p.coverageContributions.tx.find(row=>row.condition==='silent').coveredSamples=4;current.p.coverageContributions.ac.find(row=>row.condition==='silent').coveredSamples=2;
 const prior=snapshot(base.r),matched=rows(current.r,current.p,prior).R09;assert.deepEqual(matched.deviceIds,['tx','ac']);assert.equal(matched.comparisonRunId,'run-base');assert.match(matched.basis,/80\.0%.*50\.0%/);
 const negative=structuredClone(current);negative.p.metrics=base.p.metrics;assert.equal(rows(negative.r,negative.p,prior).R09.status,'未复现规则结果');
 assert.equal(rows(current.r,current.p).R09.status,'缺少对照运行');assert.equal(rows(current.r,current.p,comparisonInputs(base.r)).R09.status,'缺少对照证据');
 const otherMap=structuredClone(prior);otherMap.origin=[2,0,0];otherMap.inputs.origin=[2,0,0];assert.equal(rows(current.r,current.p,otherMap).R09.status,'缺少对照运行');
 const changed=structuredClone(current);changed.r.settings.spacing+=5;assert.equal(rows(changed.r,changed.p,prior).R09.status,'缺少对照运行');
});

test('关联数使用去重真实 ID，单条证据变化不污染固定资源清单',()=>{
 const {r,p}=fixture();p.devices=Array.from({length:28},(_,i)=>createDevice(i%2?'radar-03d':'radio-x1c','test-'+i,[i,0,0]));p.sites=p.devices.map(device=>({id:'site-'+device.id,buildingId:null,position:[...device.position]}));p.maxDevices=28;p.budget=100;p.cost=100;
 p.coverageContributions=Object.fromEntries(p.devices.map(device=>[device.id,conditionIds.map(condition=>({condition,coveredSamples:device.type==='radio'&&condition==='silent'?0:1,independentSamples:0}))]));
 p.linkExamples={};p.devices.push(structuredClone(p.devices[0]));
 const lookup=()=>rows(r,p),both=lookup();assert.equal(new Set(both.R01.deviceIds).size,28);assert.equal(new Set(both.R08.deviceIds).size,28);assert.notEqual(both.R01.evidence['test-1'],both.R08.evidence['test-1']);
 delete p.coverageContributions['test-1'];assert.equal(lookup().R01.deviceIds.length,27);assert.equal(lookup().R08.deviceIds.length,28);assert.equal(both.R02.status,'缺少对照运行');
});

test('规则面板仅展示两组设备，缺对照时不冒充本轮匹配',()=>{
 class FakeNode{
  constructor(tag){this.tagName=tag;this.children=[];this.dataset={};this.textContent='';this.className='';}
  append(...nodes){this.children.push(...nodes);}
  querySelectorAll(){return [];}
  child(tag){const node=new FakeNode(tag);this.append(node);return node;}
  createTHead(){return this.child('thead');}
  createTBody(){return this.child('tbody');}
  insertRow(){return this.child('tr');}
  insertCell(){return this.child('td');}
  replaceChildren(...nodes){this.children=[...nodes];}
 }
 const previousDocument=globalThis.document;globalThis.document={createElement:tag=>new FakeNode(tag)};
 try{
  const {r,p,run}=fixture(),pane=new FakeNode('div');
  const legacyBook=structuredClone(book);delete legacyBook.displayRules;
  renderRuleBook(pane,legacyBook,r,p,null,run);
  const sections=pane.children.filter(node=>node.className==='task3-rule');assert.equal(sections.length,9);
  const text=node=>[node.textContent,...node.children.map(text)].join('\n'),byId=id=>text(sections.find(node=>node.dataset.ruleId===id));
  for(const section of sections){
   assert.deepEqual(section.children.map(child=>child.tagName),['h4','p','details','div']);
   assert.equal(section.children[2].className,'rule-history');
   assert.equal(section.children[3].className,'rule-current');
   assert.doesNotMatch(text(section),/runId|适用名单|归档编号/);
  }
  assert.match(byId('R01'),/本轮匹配的设备（3）/);
  assert.match(byId('R01'),/布设建筑/);
  assert.match(byId('R02'),/本轮匹配的设备（0）/);
  assert.match(byId('R02'),/缺少对照运行/);
 }finally{if(previousDocument===undefined)delete globalThis.document;else globalThis.document=previousDocument;}
});

test('提示修复比较前后状态，并遵守预算；无合法方案时保留原提示',()=>{
 const devices=[createDevice('radar-03d','tx',[0,10,0]),createDevice('optical-nvt','op',[0,10,0])];
 const alt=createDevice('optical-nvt','alternative',[80,10,0]);
 const candidates=[...devices,alt].map((device,i)=>({device,site:{id:'site'+i,position:device.position},cost:i===2?2:1}));
 const args={devices,sites:candidates.slice(0,2).map(c=>c.site),indices:[0,1],candidates,severity:'warning'};
 const good=remediateEmcConflicts({...args,budget:3});
 assert.equal(good.before.counts.warning,1);assert.deepEqual(good.after.counts,{warning:0,fail:0});
 assert.equal(good.actions[0].replacementDeviceId,'alternative');assert.deepEqual(devices[1].position,[0,10,0]);
 const bad=remediateEmcConflicts({...args,budget:2});assert.equal(bad.status,'unresolved');assert.equal(bad.unresolved.length,1);
});

test('HiGHS 对重合覆盖去重，有限车辆、零辆、过量和非法数量均有明确结果',async()=>{
 const solver=await loadHighs(),groups=[{cars:[0],count:3},{cars:[1],count:2},{cars:[0,1],count:10},{cars:[],count:1}];
 const run=available=>estimateFleetCoverage(solver,{available,totalCars:2,groups});
 const shared={total:16,reachable:15,ceilingCars:2,minimumProven:true,optimal:true};
 assert.deepEqual(run(1),{...shared,covered:13,used:1,selectedVehicleIndices:[0]});assert.equal(run(2).covered,15);assert.equal(run(100).covered,15);
 assert.deepEqual(run(0),{...shared,covered:0,used:0,selectedVehicleIndices:[]});
 for(const n of [-1,Infinity,.5,NaN])assert.throws(()=>run(n));
});

test('驻点组合的覆盖上限和最小车数与穷举一致',async()=>{
 const solver=await loadHighs(),totalCars=5;
 const groups=[{cars:[0],count:4},{cars:[0,3,4],count:2},{cars:[1,3,4],count:5},{cars:[1,2],count:1},{cars:[],count:7}];
 const cases=Array.from({length:2**totalCars},(_,mask)=>({
  used:mask.toString(2).split('1').length-1,
  covered:groups.reduce((sum,g)=>sum+(g.cars.some(i=>mask&(1<<i))?g.count:0),0)
 })).sort((a,b)=>b.covered-a.covered||a.used-b.used);
 for(let available=0;available<=totalCars;available++){
  const result=estimateFleetCoverage(solver,{available,totalCars,groups,beforeBlindCount:19}),best=cases.find(c=>c.used<=available);
  assert.equal(new Set(result.selectedVehicleIndices).size,result.used);
  assert.equal(groups.reduce((n,g)=>n+(g.cars.some(i=>result.selectedVehicleIndices.includes(i))?g.count:0),0),result.covered);
  assert.equal(result.covered,best.covered);assert.equal(result.used,best.used);assert.equal(result.ceilingCars,cases[0].used);
 }
 assert.throws(()=>estimateFleetCoverage(solver,{available:1,totalCars,groups,beforeBlindCount:18}),/缺少初始采样/);
 assert.throws(()=>estimateFleetCoverage(solver,{available:1,totalCars,groups:[{cars:[5],count:1}]}),/矩阵无效/);
});

test('求解超时且无整数解时，得到复算过的可行值并保留未覆盖量',()=>{
 const solver={solve:()=>({Status:'Time limit reached',ObjectiveValue:100000,Columns:{v0:{Primal:.5},v1:{Primal:.5}}})};
 const result=estimateFleetCoverage(solver,{available:1,totalCars:2,groups:[{cars:[0],count:2},{cars:[1],count:4},{cars:[],count:3}]});
 assert.deepEqual(result,{covered:4,total:9,used:1,reachable:6,ceilingCars:2,minimumProven:false,optimal:false,selectedVehicleIndices:[1]});
});

test('限时求解返回真实可行索引，未被贪心方案或前 N 台替换',()=>{
 const groups=[{cars:[0],count:1},{cars:[1],count:3},{cars:[2],count:5}];
 const solver={solve:model=>({Status:'Time limit reached',Columns:Object.fromEntries([0,1,2].map(i=>['v'+i,{Primal:model.startsWith('Minimize')?1:Number(i===1)}]))})};
 const r=estimateFleetCoverage(solver,{available:1,totalCars:3,groups});
 assert.deepEqual(r.selectedVehicleIndices,[1]);assert.equal(r.covered,3);
});

test('值守班次连续跨日，工时受限，人员需求按车组班次计',()=>{
 const plan=planCrewShifts({start:'23:30',serviceHours:9,maxShiftHours:8,available:3,used:2});
 assert.equal(plan.reserve,1);assert.equal(plan.crewShifts,4);
 assert.deepEqual(plan.shifts,[{begin:1410,end:1680},{begin:1680,end:1950}]);
 assert.equal(shiftClock(1680),'次日 04:00');
 assert.deepEqual(planCrewShifts({start:'08:00',serviceHours:24,maxShiftHours:8,available:0,used:0}).shifts,[]);
 assert.throws(()=>planCrewShifts({start:'25:00',serviceHours:9,maxShiftHours:8,available:3,used:2}),/接班时间/);
});

test('班次时间轴支持逆向定位、交接时刻和截止帧',()=>{
 const {shifts}=planCrewShifts({start:'23:30',serviceHours:9,maxShiftHours:8,used:2,available:3});
 const half=4.5*3600;
 assert.equal(shiftAt(shifts,half).index,1);assert.equal(shiftAt(shifts,half-1).next,1680);
 assert.equal(shiftAt(shifts,0).index,0);assert.equal(shiftAt(shifts,9*3600+1).ended,true);assert.equal(shiftAt([],10),null);
});

test('精细网格在读取地表前拒绝过大的采样矩阵',()=>{
 const coreBuilding={rings:[[[0,0,0],[1,0,1]]]},city={metadata:{coreBuilding},buildings:[]};
 assert.throws(()=>generateSamples(city,{},{...DEFAULT_SETTINGS,scope:'custom',spacing:50,scopeWidthM:30000,scopeDepthM:30000}),/50000/);
});
