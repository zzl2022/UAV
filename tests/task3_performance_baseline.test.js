import test from 'node:test';
import assert from 'node:assert/strict';
import {PIPELINE_STAGES,runTask3Pipeline} from '../src/task3/pipeline.js';
import {buildCustomRoute,simulateThreat} from '../src/task3/threats.js';
import {validateRun} from '../src/task3/runs.js';
import {buildPlanExportPayload} from '../src/task3/plan-export-payload.js';
import {createSyntheticReportFixture,createSyntheticTask3Fixture,REAL_MAP_FIXTURES,TASK3_PLAN_TYPES} from './fixtures/task3-baseline.js';

let baselinePromise;
function baseline(){
 if(!baselinePromise){
  const fixture=createSyntheticTask3Fixture();
  baselinePromise=runTask3Pipeline(fixture.pipelineInput).then(result=>({fixture,result}));
 }
 return baselinePromise;
}

test('Task 1 夹具复用真实地图口径并提供轻量合成几何、穿楼段和有限车辆输入',()=>{
 assert.deepEqual(REAL_MAP_FIXTURES.map(item=>item.sceneId),['recon','wuxi']);
 for(const item of REAL_MAP_FIXTURES){
  assert.equal(item.browserScript,'scripts/task3-plan-pdf-browser.js');
  assert.deepEqual(item.planTypes,TASK3_PLAN_TYPES);
  assert.ok(item.spacing>0&&item.scopeWidthM>0&&item.scopeDepthM>0);
 }
 const fixture=createSyntheticTask3Fixture();
 assert.equal(fixture.deviceSets.single.length,1);assert.ok(fixture.deviceSets.multiple.length>1);
 assert.deepEqual(fixture.pipelineInput.planTypes,TASK3_PLAN_TYPES);
 assert.deepEqual(Object.keys(fixture.settings.threatConfigs),['single','multi','swarm']);
 assert.ok(fixture.finiteFleetInput.available<fixture.finiteFleetInput.totalCars);
 assert.equal(fixture.query.trace([-100,30,0],[100,30,0]).blocked,true);
 const route=buildCustomRoute(fixture.query,fixture.customRouteInput);
 assert.equal(route.kind,'custom');assert.ok(route.repairs>0);assert.equal(route.blockedSegments,0);assert.ok(route.nodes.some(node=>node.automatic));
 assert.equal(route.duration,route.length/route.speed);assert.equal(route.points.at(-1).time,route.duration);
 assert.deepEqual(JSON.parse(JSON.stringify(fixture.pipelineInput.settings)),fixture.pipelineInput.settings);
});

test('威胁性能统计记录真实调用且剔除统计后原有结果完全一致',async()=>{
 const fixture=createSyntheticTask3Fixture();
 const routes=[{id:'manual',azimuthDeg:90,startDelayS:0,duration:4,points:[{position:[-100,100,0],time:0},{position:[100,100,0],time:4}]}];
 let actualTraceCalls=0;
 const query={...fixture.query,trace(a,b){actualTraceCalls++;return fixture.query.trace(a,b);}};
 const input={query,devices:fixture.deviceSets.single,routes,target:fixture.target,environment:fixture.environment,core:[0,0,0],interval:2};
 const first=await simulateThreat(input),second=await simulateThreat(input);
 const withoutPerformance=({performance,...result})=>result;
 assert.deepEqual(withoutPerformance(first),withoutPerformance(second));
 assert.deepEqual(first.performance,{routes:1,frames:3,deviceTargetPairs:3,traceRequests:3,traceCalls:2,evaluateCalls:6});
 assert.equal(actualTraceCalls,first.performance.traceCalls+second.performance.traceCalls);
 assert.equal(first.summary.totalFrames,first.frames.length);
 assert.ok(JSON.stringify(first.performance));
 const multiple=await simulateThreat({...input,query:fixture.query,devices:fixture.deviceSets.multiple});
 assert.equal(multiple.performance.deviceTargetPairs,6);
 assert.equal(multiple.performance.traceRequests,3,'被既有几何快判排除的设备不得发起射线');
 assert.equal(multiple.performance.traceCalls,2);
 assert.equal(multiple.performance.evaluateCalls,9,'无线电两次实判，雷达仅一次快判');
});

test('跨方案静态射线共享保持帧、容量溢出和汇总一致，环境变化不触发重复几何查询',async()=>{
 const fixture=createSyntheticTask3Fixture(),routes=['a','b'].map(suffix=>({id:`shared:route:${suffix}`,azimuthDeg:90,startDelayS:0,duration:4,points:[{position:[-100,100,0],time:0},{position:[100,100,0],time:4}]}));
 const devices=fixture.deviceSets.single.map(device=>({...device,id:'shared:device',parameters:{...device.parameters,capacity:1}})),changedEnvironment={...fixture.environment,cochannelDb:fixture.environment.cochannelDb+5};
 async function run(shared){
  let actualTraceCalls=0;const query={...fixture.query,trace(a,b){actualTraceCalls++;return fixture.query.trace(a,b);}},sharedTraceCache=shared?new Map():null;
  const input={query,routes,target:fixture.target,core:[0,0,0],interval:2,simultaneous:true,sharedTraceCache};
  const first=await simulateThreat({...input,devices:structuredClone(devices),environment:fixture.environment});
  const second=await simulateThreat({...input,devices:structuredClone(devices),environment:changedEnvironment});
  return {first,second,actualTraceCalls,sharedTraceCache};
 }
 const before=await run(false),after=await run(true),withoutPerformance=({performance,...result})=>result;
 assert.deepEqual(withoutPerformance(after.first),withoutPerformance(before.first));
 assert.deepEqual(withoutPerformance(after.second),withoutPerformance(before.second));
 for(const result of ['first','second']){
  for(const name of ['routes','frames','deviceTargetPairs','traceRequests','evaluateCalls'])assert.equal(after[result].performance[name],before[result].performance[name]);
 }
 assert.equal(after.first.performance.traceCalls,before.first.performance.traceCalls);
 assert.equal(after.second.performance.traceCalls,0,'相同静态几何即使环境变化也应命中共享缓存');
 assert.ok(after.first.summary.overflowEvents>0,'测试必须覆盖非空容量溢出');
 assert.ok(after.actualTraceCalls<=before.actualTraceCalls/2);
 assert.equal(after.actualTraceCalls,after.first.performance.traceCalls+after.second.performance.traceCalls,'traceCalls 必须等于真实 query.trace 调用');
 assert.equal(after.sharedTraceCache.size,after.actualTraceCalls);
});

test('共享射线键不会被同 ID 的不同设备位置、路线或采样点几何污染',async()=>{
 const fixture=createSyntheticTask3Fixture(),device={...fixture.deviceSets.single[0],id:'same:device'},route={id:'same:route',azimuthDeg:90,startDelayS:0,duration:4,points:[{position:[-100,100,0],time:0},{position:[100,100,0],time:4}]};
 const sharedTraceCache=new Map(),query=fixture.query,input={query,target:fixture.target,environment:fixture.environment,core:[0,0,0],interval:2};
 const first=await simulateThreat({...input,devices:[device],routes:[route],sharedTraceCache});
 const movedDevice=structuredClone(device);movedDevice.position=[20,110,-200];
 const moved=await simulateThreat({...input,devices:[movedDevice],routes:[route],sharedTraceCache}),movedReference=await simulateThreat({...input,devices:[movedDevice],routes:[route]});
 const shiftedRoute={...route,points:route.points.map(point=>({...point,position:[point.position[0],point.position[1],point.position[2]+50]}))};
 const shifted=await simulateThreat({...input,devices:[device],routes:[shiftedRoute],sharedTraceCache}),shiftedReference=await simulateThreat({...input,devices:[device],routes:[shiftedRoute]});
 const withoutPerformance=({performance,...result})=>result;
 assert.deepEqual(withoutPerformance(moved),withoutPerformance(movedReference));assert.deepEqual(withoutPerformance(shifted),withoutPerformance(shiftedReference));
 assert.ok(moved.performance.traceCalls>0&&shifted.performance.traceCalls>0,'同 ID 的新端点几何不得误用旧缓存');
 assert.equal(moved.performance.traceCalls,movedReference.performance.traceCalls);assert.equal(shifted.performance.traceCalls,shiftedReference.performance.traceCalls);
 assert.equal(sharedTraceCache.size,first.performance.traceCalls+moved.performance.traceCalls+shifted.performance.traceCalls);
});

test('流水线五阶段耗时可序列化，威胁汇总与三方案原结果口径一致',async()=>{
 const {result:{report,run}}=await baseline();
 assert.deepEqual(report.plans.map(plan=>plan.id),TASK3_PLAN_TYPES);
 assert.ok(report.sampling.samples.length>0&&report.candidateCount>0&&report.siteCount>0);
 assert.equal(report.conditions.length,4);assert.ok(run.rulesInput.candidateStats.length>0);
 assert.ok(report.plans.some(plan=>plan.devices.length>1));
 const stages=report.performance?.stages;
 assert.deepEqual(Object.keys(stages??{}),PIPELINE_STAGES);
 for(const id of PIPELINE_STAGES)assert.ok(Number.isFinite(stages[id].durationMs)&&stages[id].durationMs>=0,`${id} durationMs`);
 const allThreats=Object.values(report.threatsByPlan).flatMap(byScenario=>Object.values(byScenario));
 assert.equal(allThreats.length,9);
 assert.equal(stages.threats.routes,allThreats.reduce((sum,item)=>sum+item.summary.targetCount,0));
 assert.equal(stages.threats.frames,allThreats.reduce((sum,item)=>sum+item.summary.totalFrames,0));
 assert.ok(stages.threats.deviceTargetPairs>0&&stages.threats.traceRequests>0&&stages.threats.traceCalls>0&&stages.threats.evaluateCalls>0);
 assert.ok(stages.threats.traceCalls<=stages.threats.traceRequests);
 assert.ok(stages.threats.traceCalls<stages.threats.traceRequests/2,'三方案间必须复用相同设备/路线/点的静态射线');
 assert.ok(stages.threats.evaluateCalls>=stages.threats.deviceTargetPairs);
 for(const threat of allThreats){
  assert.ok(threat.routes.length>0&&threat.frames.length===threat.summary.totalFrames);
  assert.equal(Object.hasOwn(threat,'performance'),false,'原威胁记录不新增重复的逐方案统计字段');
 }
 assert.deepEqual(JSON.parse(JSON.stringify(report.performance)),report.performance);
 assert.deepEqual(run.performance,report.performance);validateRun(run);
});

test('合成报告夹具共享三方案、采样、设备、工况、规则与移动补盲快照',async()=>{
 const {fixture,result}=await baseline(),bundle=createSyntheticReportFixture(fixture,result);
 const payload=buildPlanExportPayload(bundle.exportInput);
 assert.equal(payload.report,result.report);assert.equal(payload.run,result.run);
 assert.equal(payload.activePlanId,result.report.recommendedId);assert.equal(payload.conditionId,'nominal');
 assert.equal(payload.sceneId,'synthetic');assert.equal(payload.report.plans.length,3);
 assert.equal(bundle.mobileRepairInput.plan.id,payload.activePlanId);
 assert.equal(bundle.mobileRepairInput.sampling,result.report.sampling);
 assert.equal(bundle.rules.stats.runIds[0],result.run.runId);
 assert.deepEqual(bundle.finiteFleetInput,fixture.finiteFleetInput);
 assert.deepEqual(bundle.customRouteInput,fixture.customRouteInput);
 assert.ok(JSON.stringify(payload));
});
