import assert from 'node:assert/strict';
import test from 'node:test';
import * as THREE from 'three';

import {
  DEFAULT_PLAN_EXPORT_TIMEOUT_MS,
  DEVICE_EVIDENCE_KINDS,
  buildPlanExportPayload,
  createDeviceEvidence,
  downloadBlob,
  isPlanExportParamError,
  planExportFilename,
  planExportResponseFilename,
  briefPlanTitle,
  briefDocumentTitle,
  briefPlanDisplayName,
  orderedBriefPlanIds,
  selectBriefDevicePair,
  postPlanExport,
  probePlanExport,
  representativeDeviceIds,
  sceneIdFromHash,
  sceneIdFromSiteBase,
} from '../src/task3/plan-export-payload.js';
import {captureDeviceCoverage, captureReportView, createReportInstrument} from '../src/task3/report-views.js';
import {computeExportCoverageMasks,computeExportRadialCoverage,coverageHeightLayer} from '../src/task3/worker.js';
import {createDevice,DEFAULT_ENV,DEFAULT_TARGET} from '../src/sensors/presets.js';

const SITE_BASE = './data/sites/wuxi/wuxi-gba';

test('精简版下载使用服务端规范地名，历史或无效响应头保留安全后备名称',()=>{
 const name='杭州萧山机场区域反无装备优化部署方案（精简版）（均衡型）.pdf';
 const response=new Response('',{headers:{'Content-Disposition':"attachment; filename*=UTF-8''"+encodeURIComponent(name)}});
 assert.equal(planExportResponseFilename(response,'fallback.pdf'),name);
 assert.equal(planExportResponseFilename(new Response(''),'fallback.pdf'),'fallback.pdf');
 assert.equal(planExportResponseFilename(new Response('',{headers:{'Content-Disposition':"attachment; filename*=UTF-8''%GG.pdf"}}),'fallback.pdf'),'fallback.pdf');
});

test('精简版传递逐目标检出证据；完整版原有摘要与回放裁剪口径不变', async()=>{
 const evidence=[{id:'target-1',routeId:'target-1',firstDetectionTime:2,detectedFraction:.78,extra:'不传输'}];
 for(const kind of ['brief','full']){
  const payload={kind,templateVersion:kind==='brief'?'brief-v2.0':'integrated-v3.0',activePlanId:'balanced',selectedPlanIds:['balanced'],
   report:{plans:[{id:'balanced'}],threatsByPlan:{balanced:{single:{summary:{targetCount:1,meanDetectedFraction:.78},perTarget:evidence,frames:['不传输']}}}}};
  await withFetch(async(_url,init)=>{
   const record=JSON.parse(init.body).report.threatsByPlan.balanced.single;
   assert.equal(record.frames,undefined);
   if(kind==='brief')assert.deepEqual(record.perTarget,[{id:'target-1',routeId:'target-1',firstDetectionTime:2,detectedFraction:.78}]);
   else assert.equal(record.perTarget,undefined);
   return new Response('%PDF-1.7',{headers:{'X-Plan-Template':payload.templateVersion}});
  },()=>postPlanExport(payload))();
 }
});

function withFetch(implementation, run) {
  return async () => {
    const original = globalThis.fetch;
    globalThis.fetch = implementation;
    try {
      await run();
    } finally {
      globalThis.fetch = original;
    }
  };
}

test('buildPlanExportPayload 原样透传 report/run 与上下文字段', () => {
  const report = {sceneName: '无锡 · 市民中心', plans: [{id: 'balanced'}]};
  const run = {runId: 'run-1', tracks: []};
  const review = {book: {rules: []}, sceneName: '复核场景'};
  const payload = buildPlanExportPayload({
    report,
    run,
    activePlanId: 'balanced',
    conditionId: 'day-clear',
    review,
    sceneId: 'wuxi',
    sceneName: '无锡 · 市民中心',
    buildingExclusions: ['b-1', ' b-2 ', 'b-1', ''],
  });

  assert.equal(payload.kind, 'full');
  assert.equal(payload.schemaVersion, 'plan-export/2.0');
  assert.equal(payload.templateVersion, 'integrated-v3.0');
  assert.equal(buildPlanExportPayload({kind:'brief'}).templateVersion, 'brief-v2.0');
  assert.equal(payload.report, report);
  assert.equal(payload.run, run);
  assert.equal(payload.review, review);
  assert.equal(payload.activePlanId, 'balanced');
  assert.equal(payload.conditionId, 'day-clear');
  assert.equal(payload.sceneId, 'wuxi');
  assert.equal(payload.sceneName, '无锡 · 市民中心');
  assert.deepEqual(payload.buildingExclusions, ['b-1', 'b-2']);
  assert.equal(JSON.parse(JSON.stringify(payload)).report.plans.length, 1);
});

test('buildPlanExportPayload sceneName 按 sceneName → report → review 兜底', () => {
  const report = {sceneName: '报告场景'};
  assert.equal(buildPlanExportPayload({report, sceneName: '显式场景'}).sceneName, '显式场景');
  assert.equal(buildPlanExportPayload({report}).sceneName, '报告场景');
  assert.equal(
    buildPlanExportPayload({report: {sceneName: '  '}, review: {sceneName: '复核场景'}}).sceneName,
    '复核场景',
  );
  const empty = buildPlanExportPayload({report: {}, review: {}});
  assert.equal(empty.sceneName, null, '取不到场景名时传 null，不伪造');
});

test('buildPlanExportPayload sceneId 按参数 → report → hash → 站点 base 推断，取不到为 null', () => {
  assert.equal(
    buildPlanExportPayload({report: {sceneId: 'shenzhen'}, sceneId: 'wuxi', hash: '#site=hangzhou'}).sceneId,
    'wuxi',
  );
  assert.equal(buildPlanExportPayload({report: {sceneId: 'shenzhen'}}).sceneId, 'shenzhen');
  assert.equal(buildPlanExportPayload({hash: '#site=hangzhou'}).sceneId, 'hangzhou');
  assert.equal(buildPlanExportPayload({hash: '#/sites/daxing'}).sceneId, 'daxing');
  assert.equal(buildPlanExportPayload({siteBase: SITE_BASE}).sceneId, 'wuxi');
  const missing = buildPlanExportPayload({report: {}, hash: '#nothing-here'});
  assert.equal(missing.sceneId, null, '取不到场景标识时传 null，不伪造');
});

test('buildPlanExportPayload buildingExclusions 缺省从 report.settings 读取，否则空数组', () => {
  const report = {settings: {buildingExclusions: {sceneKey: 'wuxi', buildingIds: ['b-9', 'b-8']}}};
  assert.deepEqual(buildPlanExportPayload({report}).buildingExclusions, ['b-9', 'b-8']);
  assert.deepEqual(buildPlanExportPayload({report: {}, buildingExclusions: ['b-1']}).buildingExclusions, ['b-1']);
  assert.deepEqual(buildPlanExportPayload({}).buildingExclusions, []);
  assert.equal(buildPlanExportPayload({kind: 'brief'}).kind, 'brief');
  assert.equal(buildPlanExportPayload({kind: '其他'}).kind, 'full');
});

test('createDeviceEvidence 为每台设备建立带完整身份的 layout/coverage/3d 三图', () => {
  const identity={sceneId:'wuxi',runId:'run-1',planId:'balanced',conditionId:'nominal',sceneName:'无锡'};
  const image='data:image/jpeg;base64,AA==';
  const evidence=createDeviceEvidence({identity,deviceId:'dev-1',layout:image,coverage:{image},threeD:{image}});
  assert.deepEqual(Object.keys(evidence),DEVICE_EVIDENCE_KINDS);
  for(const [kind,capture] of Object.entries(evidence)){
    assert.equal(capture.kind,kind);
    assert.equal(capture.deviceId,'dev-1');
    assert.equal(capture.sceneId,'wuxi');
    assert.equal(capture.runId,'run-1');
    assert.equal(capture.planId,'balanced');
    assert.equal(capture.conditionId,'nominal');
  }
  const aliased=createDeviceEvidence({identity,deviceId:'dev-1',departure:image,coverage:image,'3d':image});
  assert.equal(aliased.layout.image,image);
  assert.throws(()=>createDeviceEvidence({identity,deviceId:'dev-1',layout:image,threeD:image}),/coverage/);
  assert.throws(()=>createDeviceEvidence({identity,deviceId:'dev-1',layout:{image,runId:'old'},coverage:image,threeD:image}),/身份不一致/);
  assert.throws(()=>createDeviceEvidence({identity,deviceId:'dev-1',layout:image,coverage:image,threeD:'data:image/png;base64,AA=='}),/JPEG/);
});

test('代表设备按当前工况真实贡献排序并优先选择不同类型',()=>{
  const plan={devices:[{id:'a',type:'radar'},{id:'b',type:'radar'},{id:'c',type:'radio'}],coverageContributions:{
    a:[{condition:'nominal',independentSamples:2,coveredSamples:4}],
    b:[{condition:'nominal',independentSamples:8,coveredSamples:9}],
    c:[{condition:'nominal',independentSamples:5,coveredSamples:7}],
  }};
  assert.deepEqual(representativeDeviceIds(plan,'nominal'),['b','c']);
  assert.deepEqual(representativeDeviceIds(plan,'nominal',['a']),['a']);
  assert.throws(()=>representativeDeviceIds(plan,'nominal',['a','missing']),/当前方案/);
});

test('导出掩膜逐点调用 query.trace/evaluate 并使用当前工况',async()=>{
  const device=createDevice('radio-tdoa','d1',[0,60,0]);
  const plan={id:'p1',devices:[device]},samples=[{position:[0,60,-1000]},{position:[0,60,-20000]}];
  let traces=0;const query={trace:()=>{traces++;return {blocked:false,buildingCount:0,clearance:0,known:true,sensorGround:0,targetGround:0};}};
  const input={plan,samples,settings:{marginReserveDb:3},environment:{...DEFAULT_ENV},target:{...DEFAULT_TARGET},
    deviceIds:['d1'],runId:'r1',reportRequestId:4};
  const nominal=await computeExportCoverageMasks({query,input:{...input,conditionId:'nominal',radial:false}});
  const silent=await computeExportCoverageMasks({query,input:{...input,conditionId:'silent',radial:false}});
  assert.equal(traces,4);assert.equal(nominal.sampleCount,2);assert.equal(nominal.masks.d1.length,2);
  assert.equal(nominal.masks.d1[0],1);assert.equal(nominal.masks.d1[1],0);assert.equal(silent.masks.d1[0],0);
  assert.equal(nominal.planId,'p1');assert.equal(nominal.runId,'r1');assert.equal(nominal.reportRequestId,4);
  assert.match(nominal.method,/query\.trace/);
});

test('连续径向覆盖逐点复用 query.trace/evaluate，保留建筑阴影并遵守真实视场',async()=>{
 const device=createDevice('radio-tdoa','d1',[0,60,0]);
 Object.assign(device.parameters,{maxRange:1200,azimuthFov:90,heading:90,minRange:0});
 const samples=[{position:[0,60,-1000],agl:60},{position:[0,60,1000],agl:60}];
 let traces=0;
 const query={groundAt:()=>0,surfaceAt:()=>0,trace:(from,to)=>{
  traces++;
  const east=to[0]-from[0],blocked=east>150&&east<450;
  return {blocked,buildingCount:blocked?1:0,clearance:blocked?0:10,known:true,sensorGround:0,targetGround:0,obstacleDistance:300};
 }};
 const input={plan:{id:'p1',devices:[device]},samples,settings:{marginReserveDb:3},
  environment:{...DEFAULT_ENV},target:{...DEFAULT_TARGET},conditionId:'nominal',deviceIds:['d1'],
  bounds:{west:-2000,east:2000,south:-2000,north:2000},runId:'r1',reportRequestId:1};
 const radial=await computeExportRadialCoverage({query,input});
 const meta=radial.devices.d1;
 assert.ok(traces>100,'径向射线必须逐点执行 query.trace/evaluate');
 assert.equal(radial.heightM,60);assert.equal(meta.fullCircle,false);assert.equal(meta.azimuthFovDeg,90);
 assert.ok(meta.rays.length>=45&&meta.rays.length<=53,'实际 90° 视场不应补成整圆');
 assert.ok(meta.rays.every(ray=>ray.azimuthDeg>=45-1e-6&&ray.azimuthDeg<=135+1e-6));
 assert.ok(!meta.rays.some(ray=>Math.abs(((ray.azimuthDeg-270+540)%360)-180)<1e-6),'视场外不得生成射线');
 const east=meta.rays.find(ray=>Math.abs(ray.azimuthDeg-90)<1e-6);
 assert.ok(east&&east.segments.length>=2,'建筑阻断必须形成多个连续覆盖区间');
 assert.ok(east.segments[0][0]>=0);
 assert.ok(east.segments[0][1]<=160&&east.segments[1][0]>=440,'遮挡区间应保持空白');
 assert.ok(east.segments.at(-1)[1]<=meta.maxRangeM+0.1);
 const shorter=structuredClone(device);shorter.parameters.maxRange=600;
 const changed=await computeExportRadialCoverage({query,input:{...input,plan:{id:'p1',devices:[shorter]}}});
 assert.ok(changed.devices.d1.maxRangeM<meta.maxRangeM,'真实能力变化必须改变径向边界');
 assert.deepEqual(coverageHeightLayer([{agl:30},{agl:100}]),{heightM:30,levels:[30,100],source:'采样最近层 30 m'});
 assert.equal(coverageHeightLayer([{agl:30},{agl:60},{agl:100}]).heightM,60);
 assert.equal(coverageHeightLayer([]).heightM,60);
});

test('精细报告设备具有类型特征、真实点位、安装细节与真实朝向', () => {
  for(const [type,feature] of [['radar','radiating_slotted_element'],['radio','tdoa_whip'],['optical','dual_sensor_housing'],['acoustic','microphone_capsule']]){
    const device={id:`${type}-1`,type,position:[120,62,-40],parameters:{heading:90,pitch:12}};
    const equipment=createReportInstrument(device),names=[];
    equipment.traverse(item=>{if(item.isMesh)names.push(item.name);});
    assert.ok(names.length>40,`${type} 不能只是少量几何图标`);
    for(const name of ['concrete_mounting_plinth','anchor_bolt','support_leg','weatherproof_cabinet','coverage_state_ring','heading_arrow',feature])assert.ok(names.includes(name),`${type} 缺少 ${name}`);
    assert.deepEqual(equipment.position.toArray(),device.position);
    assert.equal(equipment.userData.deviceId,device.id);
    assert.ok(Math.abs(equipment.getObjectByName('true_heading_assembly').rotation.y+Math.PI/2)<1e-9);
    const geometries=new Set(),materials=new Set();
    equipment.traverse(item=>{if(item.geometry)geometries.add(item.geometry);if(item.material)materials.add(item.material);});
    for(const geometry of geometries)geometry.dispose();for(const material of materials)material.dispose();
  }
});

test('二维覆盖捕获拒绝缺少真实掩膜时生成通用图', () => {
  const device={id:'dev-1',position:[0,60,0]};
  assert.throws(()=>captureDeviceCoverage({model:{},device,samples:[{position:[0,60,-100]}]}),/真实覆盖掩膜/);
});

test('三维捕获释放自有资源但不释放共享建筑/地面，并恢复主场景', () => {
  const originalDocument=globalThis.document;
  const context={fillRect(){},fillText(){},drawImage(){}};
  globalThis.document={createElement:()=>({width:0,height:0,getContext:()=>context,toDataURL:()=> 'data:image/jpeg;base64,AA=='})};
  const ground=new THREE.Mesh(new THREE.BoxGeometry(20,1,20),new THREE.MeshStandardMaterial());
  const buildings=new THREE.Mesh(new THREE.BoxGeometry(5,30,5),new THREE.MeshStandardMaterial());
  const scene=new THREE.Scene(),camera=new THREE.PerspectiveCamera(),calls=[];
  const renderer={domElement:{width:800,height:500},render:(target,eye)=>calls.push([target,eye])};
  let sharedDisposed=false;
  for(const mesh of [ground,buildings]){
    mesh.geometry.addEventListener('dispose',()=>{sharedDisposed=true;});
    mesh.material.addEventListener('dispose',()=>{sharedDisposed=true;});
  }
  try{
    const image=captureReportView({model:{ground,buildings},renderer,scene,camera,device:{id:'dev-1',type:'radar',position:[0,31,0],parameters:{heading:30}}});
    assert.match(image,/^data:image\/jpeg/);
    assert.equal(sharedDisposed,false);
    assert.equal(calls.length,2);
    assert.equal(calls[0][0]===scene,false);
    assert.deepEqual(calls[1],[scene,camera]);
  }finally{
    globalThis.document=originalDocument;
    for(const mesh of [ground,buildings]){mesh.geometry.dispose();mesh.material.dispose();}
  }
});

test('buildPlanExportPayload 未显式传 hash 时可从 location.hash 推断 sceneId', () => {
  const originalLocation = globalThis.location;
  globalThis.location = {hash: '#site=hangzhou'};
  try {
    assert.equal(buildPlanExportPayload({report: {}}).sceneId, 'hangzhou');
    assert.equal(buildPlanExportPayload({report: {}, hash: '#site=daxing'}).sceneId, 'daxing', '显式 hash 优先');
  } finally {
    globalThis.location = originalLocation;
  }
});

test('sceneIdFromSiteBase 只映射 public/data/sites 下的内置站点', () => {
  assert.equal(sceneIdFromSiteBase('./data/sites/wuxi/wuxi-gba'), 'wuxi');
  assert.equal(sceneIdFromSiteBase('/assets/data/sites/shenzhen/shenzhen-gba'), 'shenzhen');
  assert.equal(sceneIdFromSiteBase('./data/sites/'), null);
  assert.equal(sceneIdFromSiteBase('./data/custom-sites/my-site/my-site-gba'), null, '自定义站点不在后端站点目录内');
  assert.equal(sceneIdFromSiteBase(null), null);
  assert.equal(sceneIdFromHash('#site=wuxi'), 'wuxi');
  assert.equal(sceneIdFromHash('#/sites/wuxi'), 'wuxi');
  assert.equal(sceneIdFromHash('#foo'), null, '裸片段无法区分是否站点，不猜');
  assert.equal(sceneIdFromHash('#'), null);
});

test('selectBriefDevicePair 严格大于60°并按最大距离、距离和与 ID 决胜', () => {
  const core=[0,0,0];
  const devices=[
    {id:'A',type:'radar',position:[100,60,0]},
    {id:'B',type:'radio',position:[0,60,-120]},
    {id:'C',type:'optical',position:[-120,60,0]},
  ];
  const pair=selectBriefDevicePair({devices},core);
  assert.deepEqual(pair.deviceIds,['A','B']);
  assert.equal(pair.maxDistance,120);
  assert.equal(pair.distanceSum,220);
  assert.ok(pair.angleDeg>60);
  const exactly60=[devices[0],{id:'D',type:'radio',position:[50,60,-50*Math.sqrt(3)]}];
  assert.throws(()=>selectBriefDevicePair({devices:exactly60},core),/严格大于60/);
  assert.throws(()=>selectBriefDevicePair({devices:[devices[0],{...devices[1],type:'radar'}]},core),/合法设备对/);
  assert.throws(()=>selectBriefDevicePair({devices:[devices[0]]},core),/至少两台/);
});

test('planExportFilename 详细版与精简版共用含所选方案的动态标题', () => {
  assert.equal(
    planExportFilename({sceneName: '无锡 · 市民中心', planName:'均衡方案', kind: 'full'}),
    '无锡市市民中心区域反无装备优化部署方案（详细版）（均衡方案）.pdf',
  );
  const economy={id:'economy',name:'经济型 · 雷达+无线电'};
  assert.equal(planExportFilename({sceneName: '无锡 · 市民中心', plans:[economy], kind: 'full'}),
    '无锡市市民中心区域反无装备优化部署方案（详细版）（经济型）.pdf');
  assert.equal(planExportFilename({sceneName: '无锡 · 市民中心', plans:[economy], kind: 'brief'}),
    '无锡市市民中心区域反无装备优化部署方案（精简版）（经济型）.pdf');
  assert.equal(planExportFilename({sceneName: '复杂城市——无锡市市民中心', plans:[economy,{id:'custom',name:'自定义方案'}], kind: 'brief'}),
    '无锡市市民中心区域反无装备优化部署方案（精简版）（经济型、自定义方案）.pdf');
  assert.equal(planExportFilename({sceneName: '复杂城市——无锡市市民中心', plans:[economy,{id:'custom',name:'自定义方案'}], kind: 'full'}),
    '无锡市市民中心区域反无装备优化部署方案（详细版）（经济型、自定义方案）.pdf');
  assert.equal(planExportFilename({sceneName: '深圳市南山区', plans:[{id:'balanced'}], kind: 'brief'}),
    '深圳市南山区区域反无装备优化部署方案（精简版）（均衡型）.pdf');
  assert.equal(briefPlanTitle('深圳市南山区'), '深圳市南山区区域反无装备优化部署方案');
  assert.equal(briefDocumentTitle('无锡 · 市民中心',[economy,{id:'balanced'},{id:'enhanced'}]),
    '无锡市市民中心区域反无装备优化部署方案（精简版）（经济型、均衡型、增强型）');
  assert.throws(()=>planExportFilename({sceneName:'无锡',kind:'brief',plans:[]}),/1–3/);
  assert.equal(planExportFilename({sceneName: '  ..  '}), '..区域反无装备优化部署方案（详细版）（当前方案）.pdf');
  assert.equal(planExportFilename({sceneName:'NUL.txt'}), '_NUL.txt区域反无装备优化部署方案（详细版）（当前方案）.pdf');
  assert.equal(planExportFilename({sceneName:'🌍'.repeat(40)}), '🌍'.repeat(40)+'区域反无装备优化部署方案（详细版）（当前方案）.pdf');
});

test('精简版方案按对比表顺序输出 1/2/3 个模块并使用内置方案短名',()=>{
  const plans=[{id:'economy',name:'原始经济名'},{id:'balanced',name:'原始均衡名'},{id:'enhanced',name:'原始增强名'}];
  const rows=[{id:'balanced'},{id:'enhanced'},{id:'economy'}];
  const report={plans,comparison:{rows}};
  for(let count=1;count<=3;count++){
    const selected=new Set(plans.slice(0,count).map(plan=>plan.id));
    const ids=orderedBriefPlanIds(report,selected);
    assert.equal(ids.length,count);
    assert.deepEqual(ids,rows.filter(row=>selected.has(row.id)).map(row=>row.id));
    const title=briefDocumentTitle('测试场景',ids.map(id=>plans.find(plan=>plan.id===id)));
    assert.ok(title.endsWith(`（${ids.map(id=>briefPlanDisplayName({id})).join('、')}）`));
    assert.equal((title.match(/（精简版）/g)??[]).length,1);
  }
  assert.deepEqual(orderedBriefPlanIds(report,new Set()),[]);
});

test('正式导出拒绝错误版本、非 PDF 响应及断开的服务', async () => {
  const payload = buildPlanExportPayload();
  for (const [fetch, message] of [
    [async () => new Response('%PDF-1.4'), /模板版本/],
    [async () => new Response('<html>', {headers:{'X-Plan-Template':payload.templateVersion}}), /有效的 PDF/],
    [async () => {throw new TypeError('Failed to fetch');}, /无法连接后端排版服务/],
  ]) {
    await withFetch(fetch, () => assert.rejects(postPlanExport(payload), message))();
  }
});

test('正式请求只传当前方案的设备和评估，同时保留完整比较表', async () => {
  const plans = ['one','two'].map(id => ({id,name:id,devices:[{id:id+'-device'}],sites:[],metrics:[],cost:0}));
  const rows = plans.map(({id,name}) => ({id,name}));
  const report = {plans,conditions:[{id:'dry'}],comparison:{rows},sampling:{samples:[]},
    threatsByPlan:{one:{single:{summary:{targetCount:1},frames:['playback']}}},emc:{}};
  const payload = buildPlanExportPayload({report,activePlanId:'two',conditionId:'dry'});
  await withFetch(async (_url, init) => {
    const posted = JSON.parse(init.body).report;
    assert.deepEqual(posted.plans.map(p=>p.id),['two']);
    assert.equal(posted.plans[0].devices[0].id,'two-device');
    assert.equal(posted.plans[0].cost,0);
    assert.deepEqual(posted.threatsByPlan,{});
    assert.deepEqual(posted.comparison.rows,rows);
    assert.deepEqual(posted.sampling.samples,[]);
    return new Response('%PDF-1.7',{headers:{'X-Plan-Template':payload.templateVersion}});
  },()=>postPlanExport(payload))();
});

test('精简版正式请求保留全部勾选方案及各自 EMC、盲区和威胁摘要；完整版未勾选时回退当前方案', async () => {
  const plans=['economy','balanced','enhanced'].map(id=>({id,name:id,devices:[{id:id+'-device'}],sites:[],metrics:[],cost:1}));
  const report={plans,conditions:[{id:'nominal'}],comparison:{rows:plans.map(({id})=>({id}))},sampling:{samples:[{id:'s1'}]},
    emc:Object.fromEntries(plans.map(({id})=>[id,{verdict:'pass'}])),
    blindspots:Object.fromEntries(plans.map(({id})=>[id,[{conditionId:'nominal'}]])),
    threatsByPlan:Object.fromEntries(plans.map(({id})=>[id,{single:{summary:{targetCount:1},frames:['不得传输']}}]))};
  for(let count=1;count<=3;count++){
    const ids=plans.slice(0,count).map(plan=>plan.id),review={briefCoverageByPlan:Object.fromEntries(ids.map(id=>[id,{planId:id,masks:{}}]))};
    const payload=buildPlanExportPayload({report,run:{runId:'r1'},activePlanId:'balanced',conditionId:'nominal',kind:'brief',selectedPlanIds:ids,review});
    await withFetch(async(_url,init)=>{
      const posted=JSON.parse(init.body);
      assert.deepEqual(posted.selectedPlanIds,ids);
      assert.deepEqual(posted.report.plans.map(plan=>plan.id),ids);
      assert.deepEqual(Object.keys(posted.report.emc),ids);
      assert.deepEqual(Object.keys(posted.report.blindspots),ids);
      assert.deepEqual(Object.keys(posted.report.threatsByPlan),ids);
      for(const id of ids){
        assert.deepEqual(posted.report.threatsByPlan[id],{single:{summary:{targetCount:1}}});
        assert.equal(posted.review.briefCoverageByPlan[id].planId,id);
      }
      return new Response('%PDF-1.7',{headers:{'X-Plan-Template':payload.templateVersion}});
    },()=>postPlanExport(payload))();
  }
  const full=buildPlanExportPayload({report,activePlanId:'enhanced',conditionId:'nominal'});
  await withFetch(async(_url,init)=>{
    assert.deepEqual(JSON.parse(init.body).report.plans.map(plan=>plan.id),['enhanced']);
    return new Response('%PDF-1.7',{headers:{'X-Plan-Template':full.templateVersion}});
  },()=>postPlanExport(full))();
});

test('完整版正式请求保留全部勾选方案及各自 EMC、盲区、威胁摘要和逐方案排程', async () => {
  const plans=['economy','balanced','enhanced'].map(id=>({id,name:id,devices:[{id:id+'-device'}],sites:[],metrics:[],cost:1}));
  const report={plans,conditions:[{id:'nominal'}],comparison:{rows:plans.map(({id})=>({id}))},sampling:{samples:[{id:'s1'}]},
    emc:Object.fromEntries(plans.map(({id})=>[id,{verdict:'pass'}])),
    blindspots:Object.fromEntries(plans.map(({id})=>[id,[{conditionId:'nominal'}]])),
    threatsByPlan:Object.fromEntries(plans.map(({id})=>[id,{single:{summary:{targetCount:1},frames:['不得传输']}}]))};
  const ids=['balanced','economy'];
  const dailyByPlan={balanced:{schema:'fleet-schedule/1',identity:{runId:'r1',planId:'balanced',conditionId:'nominal'},vehicles:[]}};
  const payload=buildPlanExportPayload({report,run:{runId:'r1'},activePlanId:'enhanced',conditionId:'nominal',kind:'full',
    selectedPlanIds:ids,review:{dailyByPlan}});
  await withFetch(async(_url,init)=>{
    const posted=JSON.parse(init.body);
    assert.deepEqual(posted.selectedPlanIds,ids);
    assert.deepEqual(posted.report.plans.map(plan=>plan.id),ids);
    assert.deepEqual(Object.keys(posted.report.emc),ids);
    assert.deepEqual(Object.keys(posted.report.blindspots),ids);
    assert.deepEqual(Object.keys(posted.report.threatsByPlan),ids);
    assert.deepEqual(posted.review.dailyByPlan,dailyByPlan);
    for(const id of ids){
      assert.deepEqual(posted.report.threatsByPlan[id],{single:{summary:{targetCount:1}}});
    }
    return new Response('%PDF-1.7',{headers:{'X-Plan-Template':payload.templateVersion}});
  },()=>postPlanExport(payload))();
});

test('正式请求保留真实设备位置、姿态、逐设备覆盖和采样坐标', async () => {
  const device={id:'d1',name:'雷达',presetId:'radar-02c',type:'radar',position:[12,60,-30],parameters:{heading:45}};
  const report={plans:[{id:'one',devices:[device],sites:[],metrics:[],coverage:[[1]],coverageContributions:{d1:[{condition:'dry',coveredSamples:1}]}}],
    conditions:[{id:'dry'}],sampling:{bounds:{core:[0,0,0]},samples:[{id:'s1',position:[12,100,-30]}]}};
  const identity={sceneId:'wuxi',runId:'r1',planId:'one',conditionId:'dry'};
  const image='data:image/jpeg;base64,AA==';
  const review={deviceEvidence:{one:{d1:createDeviceEvidence({identity,deviceId:'d1',layout:image,coverage:image,threeD:image})}}};
  const payload=buildPlanExportPayload({report,run:{runId:'r1'},activePlanId:'one',conditionId:'dry',review});
  await withFetch(async (_url,init)=>{
    const posted=JSON.parse(init.body);
    assert.deepEqual(posted.report.plans[0].devices[0].position,[12,60,-30]);
    assert.equal(posted.report.plans[0].devices[0].parameters.heading,45);
    assert.equal(posted.report.plans[0].coverageContributions.d1[0].coveredSamples,1);
    assert.deepEqual(posted.report.sampling.samples[0].position,[12,100,-30]);
    assert.deepEqual(Object.keys(posted.review.deviceEvidence.one.d1),DEVICE_EVIDENCE_KINDS);
    return new Response('%PDF-1.7',{headers:{'X-Plan-Template':payload.templateVersion}});
  },()=>postPlanExport(payload))();
});

test(
  'postPlanExport 成功时返回 PDF Blob',
  withFetch(
    async (url, options) => {
      assert.equal(url, '/api/export/plan');
      assert.equal(options.method, 'POST');
      assert.equal(options.headers['Content-Type'], 'application/json');
      assert.deepEqual(JSON.parse(options.body), {kind: 'brief', sceneId: 'wuxi'});
      return {ok: true, status: 200, blob: async () => new Blob(['%PDF-1.4'], {type: 'application/pdf'})};
    },
    async () => {
      const blob = await postPlanExport({kind: 'brief', sceneId: 'wuxi'}, {timeoutMs: 50});
      assert.ok(blob instanceof Blob);
      assert.equal(await blob.text(), '%PDF-1.4');
    },
  ),
);

test(
  'postPlanExport 非 2xx 时读取 JSON 的 error 并抛错（400 参数错误）',
  withFetch(
    async () => ({
      ok: false,
      status: 400,
      json: async () => ({error: '缺少 report 字段。'}),
    }),
    async () => {
      await assert.rejects(postPlanExport({}, {timeoutMs: 50}), error => {
        assert.equal(error.message, '缺少 report 字段。');
        assert.equal(error.status, 400);
        assert.equal(isPlanExportParamError(error), true);
        return true;
      });
    },
  ),
);

test(
  'postPlanExport 5xx 或非 JSON 错误体时给出带状态码的中文错误',
  withFetch(
    async () => ({ok: false, status: 503, json: async () => { throw new SyntaxError('not json'); }}),
    async () => {
      await assert.rejects(postPlanExport({}), error => {
        assert.match(error.message, /HTTP 503/);
        assert.equal(error.status, 503);
        assert.equal(isPlanExportParamError(error), false);
        return true;
      });
    },
  ),
);

test(
  'postPlanExport 超时通过 AbortController 中断并标注超时',
  withFetch(
    (_url, options) =>
      new Promise((_resolve, reject) => {
        options.signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), {once: true});
      }),
    async () => {
      const started = Date.now();
      await assert.rejects(postPlanExport({}, {timeoutMs: 25}), error => {
        assert.equal(error.name, 'PlanExportTimeoutError');
        assert.equal(error.code, 'timeout');
        assert.equal(error.status, 0);
        assert.equal(isPlanExportParamError(error), false);
        return true;
      });
      assert.ok(Date.now() - started < 2000);
    },
  ),
);

test(
  'postPlanExport 外部 signal 取消时原样抛出 AbortError（不当作超时）',
  withFetch(
    (_url, options) =>
      new Promise((_resolve, reject) => {
        options.signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), {once: true});
      }),
    async () => {
      const controller = new AbortController();
      const pending = postPlanExport({}, {signal: controller.signal, timeoutMs: 5000});
      controller.abort();
      await assert.rejects(pending, error => {
        assert.equal(error.name, 'AbortError');
        assert.notEqual(error.code, 'timeout');
        return true;
      });
    },
  ),
);

test(
  'probePlanExport 后端健康且支持 word 转换时返回 true',
  withFetch(
    async url => {
      assert.equal(url, '/api/export/plan/health');
      return {ok: true, status: 200, json: async () => ({ok: true, converters: ['word', 'pdf']})};
    },
    async () => {
      assert.equal(await probePlanExport(), true);
    },
  ),
);

test(
  'probePlanExport 网络错误、非 2xx、ok 非 true、缺少 word 时都返回 false 不抛错',
  withFetch(
    async () => {
      throw new TypeError('fetch failed');
    },
    async () => {
      assert.equal(await probePlanExport(), false);
    },
  ),
);

test(
  'probePlanExport 对异常响应返回 false',
  withFetch(
    async () => ({ok: false, status: 404, json: async () => ({error: 'not found'})}),
    async () => {
      assert.equal(await probePlanExport(), false);
    },
  ),
);

test(
  'probePlanExport 接受 soffice 转换器（无 Word 时的 LibreOffice 降级）',
  withFetch(
    async () => ({ok: true, status: 200, json: async () => ({ok: true, docx: true, converters: ['soffice']})}),
    async () => {
      assert.equal(await probePlanExport(), true);
    },
  ),
);

test(
  'probePlanExport 拒绝未声明可用转换器（word/soffice）的后端',
  withFetch(
    async () => ({ok: true, status: 200, json: async () => ({ok: true, converters: ['latex']})}),
    async () => {
      assert.equal(await probePlanExport(), false);
    },
  ),
);

test(
  'probePlanExport 超时（AbortController）返回 false',
  withFetch(
    (_url, options) =>
      new Promise((_resolve, reject) => {
        options.signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), {once: true});
      }),
    async () => {
      const started = Date.now();
      assert.equal(await probePlanExport({timeoutMs: 20}), false);
      assert.ok(Date.now() - started < 2000);
    },
  ),
);

test('downloadBlob 创建对象 URL、触发下载并延迟释放', () => {
  const originalCreate = URL.createObjectURL;
  const originalRevoke = URL.revokeObjectURL;
  const originalDocument = globalThis.document;
  const originalSetTimeout = globalThis.setTimeout;
  const created = [];
  const revoked = [];
  const clicked = [];
  const anchors = [];
  globalThis.document = {
    createElement: tag => {
      const anchor = {tag, href: '', download: '', rel: '', click: () => clicked.push(anchor)};
      anchors.push(anchor);
      return anchor;
    },
  };
  URL.createObjectURL = blob => {
    created.push(blob);
    return 'blob:fake-url';
  };
  URL.revokeObjectURL = url => revoked.push(url);
  globalThis.setTimeout = (fn, ms) => {
    assert.equal(ms, 60000);
    fn();
    return 1;
  };
  try {
    const blob = new Blob(['pdf']);
    assert.equal(downloadBlob(blob, '方案.pdf'), 'blob:fake-url');
    assert.deepEqual(created, [blob]);
    assert.equal(anchors.length, 1);
    assert.equal(anchors[0].download, '方案.pdf');
    assert.equal(anchors[0].href, 'blob:fake-url');
    assert.deepEqual(clicked, [anchors[0]]);
    assert.deepEqual(revoked, ['blob:fake-url']);
  } finally {
    URL.createObjectURL = originalCreate;
    URL.revokeObjectURL = originalRevoke;
    globalThis.document = originalDocument;
    globalThis.setTimeout = originalSetTimeout;
  }
});

test('DEFAULT_PLAN_EXPORT_TIMEOUT_MS 与接口约定一致（3 分钟）', () => {
  assert.equal(DEFAULT_PLAN_EXPORT_TIMEOUT_MS, 180000);
});
