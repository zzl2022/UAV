import test from 'node:test';
import assert from 'node:assert/strict';
import loadHighs from 'highs';
import {buildFleetSchedule,auditFleetSchedule,recalculateFleetSchedule,fleetScheduleAt,routeDistanceM,FLEET_SCHEDULE_SCHEMA} from '../src/task3/fleet-schedule.js';

const solver=await loadHighs();
const sample=(id,weight=1,core=false)=>({id,position:[0,30,0],weight,core});
const station=(index,coverSampleIds,presetId='radar-a',x=index*300)=>({siteId:`site-${index}`,deviceId:`device-${index}`,presetId,position:[x,2,0],mountHeightM:2,coverSampleIds,roadReachabilityVerified:false});
const identity={siteId:'real-site',runId:'run-1',planId:'balanced',conditionId:'nominal'};
const make=(available,overrides={})=>buildFleetSchedule(solver,{identity,available,blindSamples:[sample('a',3,true),sample('b'),sample('unreachable',2)],stations:[station(0,['a'],'radar-a',0),station(1,['b'],'radar-a',300)],serviceHours:2,dwellSeconds:1800,speedMps:10,...overrides});

test('一辆且小于理论需求时生成真实停留与转移，不瞬移、不重叠，逐时覆盖由 schedule 重算',()=>{
 const schedule=make(1);assert.equal(schedule.schema,FLEET_SCHEDULE_SCHEMA);assert.equal(schedule.theoreticalVehicleCount,2);assert.equal(schedule.usedVehicleCount,1);assert.equal(schedule.reserveVehicleCount,0);
 assert.equal(schedule.status,'partial');assert.deepEqual(new Set(schedule.coverage.everCoveredSampleIds),new Set(['a','b']));assert.deepEqual(schedule.coverage.remainingSampleIds,['unreachable']);
 assert.equal(schedule.coverage.peakCoveredCount,1,'一辆车先后服务不能冒充同时补足两个盲点');
 const transfers=schedule.vehicles[0].events.filter(event=>event.kind==='transfer');assert.ok(transfers.length>=1);
 for(const transfer of transfers){
  assert.equal(routeDistanceM(transfer.route),transfer.distanceM);assert.equal(transfer.travelSeconds,transfer.distanceM/schedule.parameters.speedMps);
  assert.equal(transfer.arrivalSecond-transfer.departureSecond,transfer.travelSeconds);assert.deepEqual(transfer.blindSampleIds,[]);assert.equal(transfer.route.roadDataUsed,false);
 }
 assert.deepEqual(auditFleetSchedule(schedule),[]);
 for(const row of schedule.coverage.intervals){
  const active=schedule.vehicles.flatMap(vehicle=>vehicle.events.filter(event=>event.kind==='dwell'&&event.arrivalSecond<row.endSecond&&row.startSecond<event.departureSecond));
  const expected=new Set(active.flatMap(event=>event.blindSampleIds));assert.deepEqual(new Set(row.coveredBlindSampleIds),expected);assert.equal(row.coveredCount,expected.size);
 }
 const serialized=JSON.parse(JSON.stringify(schedule));assert.deepEqual(recalculateFleetSchedule(serialized),schedule.coverage,'schedule 必须可序列化且统计可独立复算');
 assert.equal(schedule.optimization.globalOptimalProven,false);assert.equal(schedule.dataSources.roads.used,false);assert.equal(schedule.dataSources.demand.used,false);
});

test('统一时刻支持转移插值、结束边界和倒退定位，车辆与盲点状态来自同一状态快照',()=>{
 const schedule=make(1),transfer=schedule.vehicles[0].events.find(event=>event.kind==='transfer'),initial=fleetScheduleAt(schedule,0);
 const moving=fleetScheduleAt(schedule,transfer.departureSecond+transfer.travelSeconds/2),vehicle=moving.vehicles[0];
 assert.equal(vehicle.kind,'transfer');assert.deepEqual(vehicle.blindSampleIds,[]);assert.deepEqual(moving.coveredBlindSampleIds,[]);
 vehicle.position.forEach((value,index)=>assert.ok(Math.abs(value-(transfer.fromPosition[index]+transfer.toPosition[index])/2)<1e-8));
 const arrival=fleetScheduleAt(schedule,transfer.arrivalSecond);assert.equal(arrival.vehicles[0].kind,'dwell');assert.equal(arrival.vehicles[0].siteId,transfer.toSiteId);assert.equal(arrival.vehicles[0].blindSampleIds.length,1);
 const ended=fleetScheduleAt(schedule,schedule.durationSeconds);assert.equal(ended.vehicles[0].kind,'dwell');assert.equal(ended.timeSecond,schedule.durationSeconds);
 assert.deepEqual(fleetScheduleAt(schedule,0),initial);assert.deepEqual(fleetScheduleAt(schedule,-5),initial);assert.equal(fleetScheduleAt(schedule,Infinity).timeSecond,0);
});

test('零车辆、富余车辆、零盲点和无覆盖驻点分别返回明确边界且遵守硬约束',()=>{
 const zero=make(0);assert.equal(zero.status,'no-vehicles');assert.equal(zero.theoreticalVehicleCount,2);assert.equal(zero.vehicles.length,0);assert.equal(zero.coverage.intervals[0].coveredCount,0);assert.equal(zero.coverage.intervals[0].uncoveredBlindSampleIds.length,3);
 const spare=make(5);assert.equal(spare.usedVehicleCount,2);assert.equal(spare.reserveVehicleCount,3);assert.equal(spare.theoreticalVehicleCount,2);assert.ok(spare.vehicles.length<=spare.availableVehicleCount);assert.deepEqual(auditFleetSchedule(spare),[]);
 const empty=buildFleetSchedule(null,{identity,available:3,blindSamples:[],stations:[],beforeBlindCount:0,serviceHours:2});assert.equal(empty.status,'no-blindspots');assert.equal(empty.theoreticalVehicleCount,0);assert.equal(empty.usedVehicleCount,0);assert.equal(empty.reserveVehicleCount,3);assert.equal(empty.coverage.weightedTimeCoverageRatio,1);
 const impossible=make(1,{blindSamples:[sample('a')],stations:[],beforeBlindCount:1});assert.equal(impossible.status,'infeasible');assert.equal(impossible.usedVehicleCount,0);assert.match(impossible.infeasibleReasons.join(''),/没有任何/);
 for(const available of [-1,.5,NaN,Infinity])assert.throws(()=>make(available),/非负整数/);
});

test('覆盖统计不读取可被篡改的旧汇总，路线时间或同驻点重复占用会被审计拒绝',()=>{
 const schedule=make(1),actual=schedule.coverage.everCoveredCount;schedule.coverage.everCoveredCount=999;schedule.coverage.intervals[0].coveredCount=999;
 const recalculated=recalculateFleetSchedule(schedule);assert.equal(recalculated.everCoveredCount,actual);assert.notEqual(recalculated.intervals[0].coveredCount,999);
 const broken=make(1),transfer=broken.vehicles[0].events.find(event=>event.kind==='transfer');transfer.travelSeconds*=.5;assert.match(auditFleetSchedule(broken).join('；'),/行驶时间|到达时间/);assert.throws(()=>recalculateFleetSchedule(broken));
 const conflict=make(1),clone=structuredClone(conflict.vehicles[0]);clone.id='cloned-vehicle';for(const event of clone.events){event.vehicleId=clone.id;event.id='clone-'+event.id;}
 conflict.vehicles.push(clone);conflict.availableVehicleCount=2;conflict.usedVehicleCount=2;conflict.reserveVehicleCount=0;assert.match(auditFleetSchedule(conflict).join('；'),/同时占用/);
});

test('多车争夺后续驻点时保持无重叠预约，所有停留受单节点上限约束',()=>{
 const schedule=make(2,{blindSamples:[sample('a'),sample('b'),sample('c')],stations:[station(0,['a'],'radar-a',0),station(1,['b'],'radar-a',300),station(2,['c'],'radar-a',600)]});
 assert.equal(schedule.vehicles.length,2);assert.ok(schedule.vehicles.flatMap(vehicle=>vehicle.events).filter(event=>event.kind==='transfer').length>=1);
 assert.deepEqual(new Set(schedule.coverage.everCoveredSampleIds),new Set(['a','b','c']));assert.equal(schedule.status,'scheduled');assert.deepEqual(auditFleetSchedule(schedule),[]);
 const site2=schedule.vehicles.flatMap(vehicle=>vehicle.events).filter(event=>event.kind==='dwell'&&event.siteId==='site-2');assert.ok(site2.length>=1);
 for(const vehicle of schedule.vehicles){
  for(const event of vehicle.events.filter(event=>event.kind==='dwell'))assert.ok(event.endSecond-event.startSecond<=1800+1e-6);
  assert.equal(vehicle.events.at(-1).departureSecond,schedule.durationSeconds);
 }
});

test('路线只复用相同预设的覆盖结论；新增核心权重优先于更近的普通点',()=>{
 const incompatible=make(1,{blindSamples:[sample('a'),sample('b')],stations:[station(0,['a'],'radar-a',0),station(1,['b'],'radar-b',300)]});
 assert.equal(incompatible.vehicles[0].events.some(event=>event.kind==='transfer'),false);assert.equal(incompatible.coverage.everCoveredCount,1);assert.equal(incompatible.status,'partial');
 const weighted=make(1,{blindSamples:[sample('a'),sample('b'),sample('core',3,true),sample('near')],stations:[station(0,['a','b'],'radar-a',0),station(1,['core'],'radar-a',1000),station(2,['near'],'radar-a',10)],speedMps:100});
 const stops=weighted.vehicles[0].events.filter(event=>event.kind==='dwell');assert.equal(stops[0].siteId,'site-0');assert.equal(stops[1].siteId,'site-1');assert.equal(stops[1].explanation.newlyCoveredWeight,3);assert.equal(stops[1].explanation.coreCoveredCount,1);
 assert.match(stops[1].explanation.text,/新增核心加权收益/);assert.match(weighted.vehicles[0].events.find(event=>event.kind==='transfer').explanation.text,/无道路或实测人流/);
});

test('缺少最终完整覆盖或原始样本身份不一致时拒绝构造，不用 newlyCovered 冒充全部覆盖',()=>{
 const missing=station(0,['a']);delete missing.coverSampleIds;assert.throws(()=>make(1,{blindSamples:[sample('a')],stations:[missing]}),/coverSampleIds/);
 assert.throws(()=>make(1,{blindSamples:[sample('a')],stations:[station(0,['other'])]}),/覆盖 ID/);
 assert.throws(()=>make(1,{beforeBlindCount:99}),/原始覆盖矩阵/);
 const schedule=make(1);assert.equal(schedule.optimization.version,'1.16.0');assert.equal(schedule.optimization.sourceCommit,'873198322c76781c26066f6997c752ea13ff59ef');assert.equal(schedule.optimization.license,'MIT');assert.match(schedule.optimization.artifactIntegrity,/^sha512-/);assert.match(schedule.optimization.reproduce,/node --test/);
});

test('审计拒绝超过单节点停留上限的排程',()=>{
 const schedule=make(1);
 schedule.parameters.dwellSeconds=600;
 assert.match(auditFleetSchedule(schedule).join('；'),/停留超过单节点上限/);
 assert.throws(()=>recalculateFleetSchedule(schedule),/停留超过单节点上限/);
});
