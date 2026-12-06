import test from 'node:test';
import assert from 'node:assert/strict';
import {readFleetHistory,fleetAt} from '../src/task3/fleet-history.js';
import {recordedConflict} from '../src/task3/route-review.js';
import {buildCustomRoute} from '../src/task3/threats.js';
import {createFleetVehicle} from '../src/task3/fleet-vehicle.js';
import {createSyntheticTask3Fixture} from './fixtures/task3-baseline.js';

const date=s=>'2017-01-01T12:00:'+s+'Z';
const point=(s,x)=>({time:date(s),position:[x,0,0]});
test('历史警车仅分配两种几何体，车轮共享资源，退出时各释放一次',()=>{
 const {car,dispose}=createFleetVehicle(),wheels=car.children.filter(c=>c.name==='车轮');
 assert.equal(wheels.length,4);assert.equal(new Set(wheels.map(c=>c.geometry)).size,1);
 for(const name of ['车身','驾驶室','设备支架','红灯','蓝灯'])assert.ok(car.getObjectByName(name));
 const shapes=new Set(car.children.map(c=>c.geometry)),materials=new Set(car.children.map(c=>c.material));
 assert.equal(shapes.size,2);const calls=new Map();
 for(const resource of [...shapes,...materials])resource.addEventListener('dispose',()=>calls.set(resource,(calls.get(resource)??0)+1));
 dispose();assert.equal(calls.size,shapes.size+materials.size);assert.ok([...calls.values()].every(n=>n===1));
});
const archive=()=>({schema:'fleet-history/1',site:'example',deidentified:true,shifts:[
 {vehicle:'A',start:date('00'),end:date('30'),segments:[[point('02',2),point('06',6)],[point('20',20)]]}
]});
test('Archived positions interpolate within a continuous segment and never across gaps',()=>{
 const [shift]=readFleetHistory(archive(),'example');
 assert.deepEqual(fleetAt(shift,Date.parse(date('04'))).position,[4,0,0]);
 for(const t of ['00','10','30'])assert.equal(fleetAt(shift,Date.parse(date(t))),null);
 assert.deepEqual(fleetAt(shift,Date.parse(date('20'))).position,[20,0,0]);
 assert.throws(()=>readFleetHistory(archive(),'another'));
 assert.throws(()=>readFleetHistory(archive(),'example',Date.parse(date('29'))));
 const bad=archive();bad.shifts[0].segments.reverse();assert.throws(()=>readFleetHistory(bad,'example'));
});

const flat={groundAt:()=>0,surfaceAt:()=>0,trace:()=>({blocked:false,known:true})};
test('归档三维节点、时间和地面须与保存记录一致，拒绝重排或静默改高',()=>{
 const nodes=[{id:'a',position:[0,8,0],groundM:0,aglM:8,timeS:3},{id:'b',position:[2,14,0],groundM:0,aglM:14,timeS:11}];
 const route={nodes,points:nodes.map(n=>({time:n.timeS,position:[...n.position]}))};
 const record={custom:true,routes:[route],frames:route.points.map(p=>({time:p.time,targets:[{position:p.position}]}))};
 assert.equal(recordedConflict(record,flat),'');
 nodes[1].aglM=13;assert.match(recordedConflict(record,flat),/第 2 个节点.*高度/);nodes[1].aglM=14;
 nodes[1].timeS=10;assert.match(recordedConflict(record,flat),/第 2 个节点.*采样/);nodes[1].timeS=11;
 record.frames[1].time=3;assert.match(recordedConflict(record,flat),/第 2 个记录帧时间/);
});
test('Flight review checks recorded poses, map coverage, segment intersection and both altitude boundaries',()=>{
 for(const aglM of [0,100]){
  const route=buildCustomRoute(flat,{waypoints:[[0,0],[24,0]],aglM,speedMps:1});
  const record={custom:true,routes:[route],frames:route.points.map(({position})=>({targets:[{position}]}))};
  assert.equal(recordedConflict(record,flat),'');
  assert.match(recordedConflict(record,{...flat,trace:()=>({blocked:true})}),/相交/);
  assert.match(recordedConflict(record,{...flat,groundAt:()=>null}),/地形|缺少/);
  record.frames[0].targets[0].position=[0,101,0];assert.match(recordedConflict(record,flat),/0–100/);
 }
});
test('合法自动绕行可归档播放，历史无节点修复、阻塞段和用户点重排仍被拒绝',()=>{
 const fixture=createSyntheticTask3Fixture(),route=buildCustomRoute(fixture.query,fixture.customRouteInput);
 assert.ok(route.repairs>0);const record={custom:true,routes:[route],frames:route.points.map(({position,time})=>({time,targets:[{position}]}))};
 assert.equal(recordedConflict(record,fixture.query),'');
 const legacy=structuredClone(record);delete legacy.routes[0].nodes;assert.match(recordedConflict(legacy,fixture.query),/无自动绕行节点/);
 const blocked=structuredClone(record);blocked.routes[0].blockedSegments=1;assert.match(recordedConflict(blocked,fixture.query),/相交航段/);
 const reordered=structuredClone(record);reordered.routes[0].waypoints.reverse();assert.match(recordedConflict(reordered,fixture.query),/用户路点/);
 const invalidSource=structuredClone(record);invalidSource.routes[0].nodes.find(node=>node.automatic).source='auto';assert.match(recordedConflict(invalidSource,fixture.query),/自动来源/);
});
