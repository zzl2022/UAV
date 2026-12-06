import test from 'node:test';
import assert from 'node:assert/strict';
import {createDeploymentDocument,createDeploymentDocumentAll} from '../src/task3/deployment-doc.js';
import {buildBriefDocument,buildDocument} from '../src/task3/deployment-pdf.js';
import {coverageBands,pairedCoverageSvg} from '../src/task3/coverage-figure.js';

const forbiddenPdfText=/低空飞行活动较多|单站能看多远|TBD|TODO|待补充|示例数据|lorem ipsum|\bundefined\b|\bNaN\b/i;
function definitionFacts(definition){
 const texts=[],headings=[],images=[];
 const visit=node=>{
  if(Array.isArray(node)){for(const item of node)visit(item);return;}
  if(!node||typeof node!=='object')return;
  if(typeof node.image==='string')images.push(node);
  if(typeof node.text==='string'){
   texts.push(node.text);
   if(node.fontSize===14&&/^[一二三四五六七八]、/.test(node.text))headings.push(node.text);
  }else if(Array.isArray(node.text))visit(node.text);
  for(const [key,value] of Object.entries(node))if(!['text','footer','svg','image'].includes(key))visit(value);
 };
 visit(definition.content);
 return {text:texts.join('\n'),headings,images};
}

test('距离高度剖面使用本工况计数，保留边缘采样且不绘制示意圆环',()=>{
 const samples=[{position:[0,30,0],agl:30},{position:[8,60,0],agl:60}];
 const bins=coverageBands({position:[0,2,0]},samples,[[1,0],[0,1]]);
 assert.deepEqual(bins.heights,[30,60]);assert.equal(bins.totals[7],1);assert.equal(bins.hits[1][7],1);
 assert.notEqual(pairedCoverageSvg(bins,0),pairedCoverageSvg(bins,1));
 assert.doesNotMatch(pairedCoverageSvg(bins,0),/<ellipse/);
 assert.equal(pairedCoverageSvg(bins,2),null);assert.throws(()=>coverageBands({position:[0,0,0]},samples,[[1]]));
});

test('限额车辆数据须匹配运行、方案和工况；单设备方案不补造第二台',()=>{
 const {report,run,plan}=fixture();
 plan.devices=plan.devices.slice(0,1);
 const daily={runId:run.runId,planId:plan.id,conditionId:'nominal',available:0,used:0,total:2,covered:0};
 const make=values=>createDeploymentDocument({report,run,review:{daily:{...daily,...values}}});
 assert.equal(make({}).examples.length,1);assert.equal(make({}).daily.available,0);
 for(const values of [{runId:'old'},{planId:'other'},{conditionId:'silent'}])assert.equal(make(values).daily,null);
});

const rule={id:'R1',title:'真实统计规则',text:'夹缝阈值为 45 m。',evidence:{samples:8,runIds:'run-real-1、run-real-2',method:'两轮 nominal 夹缝宽度 P90'}};
test('手选截图不改变当前工况的典型设备，独立贡献最高者优先且第二台优先异类',()=>{
 const {report,run,plan}=fixture();
 plan.coverageContributions['device-4'][0]={condition:'nominal',independentSamples:9,coveredSamples:9};
 const m=createDeploymentDocument({report,run,review:{selection:{planId:plan.id,deviceIds:['device-3']}}});
 assert.deepEqual(m.examples.map(x=>x.deviceId),['device-3']);
 assert.deepEqual(m.typicalDevices.map(x=>x.deviceId),['device-4','device-2']);
 for(const x of m.typicalDevices){assert.equal(x.planId,plan.id);assert.equal(x.conditionId,'nominal');assert.equal(x.runId,run.runId);}
 for(const definition of [buildBriefDocument(m),buildDocument(m)])assert.match(definitionFacts(definition).text,/典型设备覆盖贡献/);
 plan.devices=plan.devices.slice(0,1);
 assert.equal(createDeploymentDocument({report,run}).typicalDevices.length,1);
});
function fixture(){
 const conditions=[{id:'nominal',name:'基线 · 发射'},{id:'silent',name:'无线电静默'}];
 const types=['radar','radio','acoustic','radar','radio','acoustic'];
 const devices=types.map((type,index)=>({id:`device-${index+1}`,presetId:type==='radar'?'radar-03d':type==='radio'?'radio-tdoa':'acoustic-cry',type,name:`型号-${index+1}`,position:[index*100-250,100+index*5,index*60-150],parameters:{pitch:-15,frequencyGHz:16}}));
 const sites=devices.map((device,index)=>({id:`site-${index+1}`,name:`真实建筑 ${index+1}`,position:[...device.position],installation:'屋顶上方 2 m；施工条件未实测'}));
 const metrics=conditions.map((condition,index)=>({condition:condition.id,name:condition.name,covered:10-index,total:12,coverageRate:(10-index)/12,blindRate:(2+index)/12,coreCoverageRate:0.9-index*0.1,coreRedundantRate:0.7-index*0.1}));
 const coverageContributions=Object.fromEntries(devices.map((device,index)=>[device.id,conditions.map(condition=>({condition:condition.id,coveredSamples:8-index,independentSamples:6-index}))]));
 const plan={id:'balanced',name:'均衡型 · 全类型',devices,sites,cost:88.5,typeCounts:{radar:2,radio:2,acoustic:2},metrics,coverageContributions};
 const report={createdAt:'2026-11-01T01:00:00.000Z',settings:{scope:'custom',scopeWidthM:2200,scopeDepthM:2100,spacing:500,siteSpacing:500,heights:[30,60,100],coreRadius:700,marginReserveDb:3},scope:{widthM:2200,depthM:2100,clipped:false,note:'仅使用真实 GIS/DEM。'},origin:[113.66,34.78,0],inputHashes:{'zheng_apart.shp':'abc123'},sampling:{bounds:{core:[0,80,0]},samples:Array.from({length:12},(_,index)=>({id:`sample-${index}`,core:index<4})),excluded:{outsideDem:0}},conditions,candidateCount:30,siteCount:10,plans:[plan],recommendedId:'balanced',scoring:{plans:[{id:'balanced',score:0.97,rank:1}]},emc:{balanced:{verdict:'pass',counts:{fail:0,warning:0}}},limitations:['覆盖率仅针对有效采样点。']};
 const run={runId:'run-current-real',createdAt:report.createdAt};
 return {report,run,plan};
}
const threatFixture=()=>({summary:{targetCount:8,meanFirstDetectionTime:5,meanDetectedFraction:0.8,minDetectedFraction:0.4,overflowEvents:0,overflowedTargets:0},perTarget:[{id:'t1',firstDetectionTime:2,detectedFraction:0.9,lossEvents:0}],config:{count:8,directions:8,azimuthsDeg:[0],aglM:[30],speedMps:15,simultaneous:false},text:'场景逐帧实判汇总'});

function richPdfModel(){
 const {report,run,plan}=fixture();
 report.sceneName='重建测试区';report.settings.buildingExclusions={buildingIds:['building-A']};
 const device={id:'mobile-1',presetId:'radar-03d',type:'radar',name:'车载雷达-A',position:[400,72,-200],parameters:{pitch:-30,frequencyGHz:16},mobileRepair:{platform:'police-car',roadReachabilityVerified:false}};
 plan.devices.push(device);plan.sites.push({id:'mobile-site',name:'地表候选点-A',position:[...device.position],installation:'警车移动部署'});
 plan.coverageContributions[device.id]=[{condition:'nominal',coveredSamples:10,independentSamples:9},{condition:'silent',coveredSamples:9,independentSamples:8}];
 plan.derivation={basePlanId:plan.id,conditionId:'nominal',status:'partial',addedDeviceCount:1,beforeBlindCount:4,afterBlindCount:2,baseCost:88.5,addedCost:4.2,totalCost:92.7,selected:[{deviceId:device.id,newlyCoveredSampleIds:['sample-1','sample-2']}],assumptions:['车载雷达挂载高度 3 m 为模型假设。','现有数据没有完整道路网，候选点不代表已验证道路可达。']};plan.cost=92.7;
 plan.exclusionEvidence={buildingIds:['building-A'],devices:Object.fromEntries(plan.devices.map((item,index)=>[item.id,{checked:true,blocked:false,position:[...item.position],siteId:plan.sites[index].id,buildingId:plan.sites[index].buildingId??null}]))};
 report.emc.balanced={verdict:'degraded',counts:{fail:0,warning:1},text:'电磁兼容校核降额：保留一项邻频提示。',source:'当前装备频段事实与工程阈值。',notes:['光电与声学设备不参与射频冲突判定。'],conflicts:[{a:'device-1',b:'device-2',kind:'adjacent-channel',severity:'warning',distanceM:120,recommendation:'按当前模型要求拉距或换频。'}],remediation:{status:'resolved',actions:[{step:1,action:'retune',deviceId:'device-1',reason:'解除初检同频严重冲突。'}],unresolved:[],before:{conflicts:[{a:'device-1',b:'device-2',kind:'co-channel',severity:'fail',distanceM:120,recommendation:'换频或拉距。'}]},warningReview:{before:{counts:{fail:0,warning:2}},after:{counts:{fail:0,warning:1}},reason:'完成换频后复算提示项。',actions:[{action:'retune',deviceId:'device-2',before:{frequencyGHz:16},after:{frequencyGHz:16.2}}]}}};
 const single=threatFixture(),swarm=threatFixture();swarm.summary={...swarm.summary,targetCount:2,meanDetectedFraction:0.65,minDetectedFraction:0.4,overflowEvents:7,overflowedTargets:2};swarm.perTarget=[{id:'t1',firstDetectionTime:2,detectedFraction:0.9,lossEvents:0},{id:'t2',firstDetectionTime:3,detectedFraction:0.4,lossEvents:1}];
 report.threatsByPlan={balanced:{single,swarm}};report.finalMobileThreatRevalidated={planId:plan.id,runId:run.runId,deviceIds:plan.devices.map(item=>item.id)};
 const acceptedRule={id:'R07',condition:'已启用建筑禁部署约束',conclusion:'最终设备点位应继续遵守当前禁部署清单。',validatedMapCount:4,limitations:['仅适用于具备同等建筑约束数据的场景。'],trigger:{}};
 return createDeploymentDocument({report,run,rules:[rule],generatedAt:'2026-11-01T02:00:00.000Z',review:{sceneName:'重建测试区',book:{createdAt:'2026-10-30T00:00:00.000Z',acceptedRules:[acceptedRule]},daily:{runId:run.runId,planId:plan.id,conditionId:'nominal',available:3,used:1,total:4,covered:2}}});
}

test('deployment doc: 当前范围、指标、规则和 3–5 个真实代表点保持一致',()=>{
 const {report,run,plan}=fixture(),model=createDeploymentDocument({report,run,rules:[rule],documentKind:'standard',generatedAt:'2026-11-01T02:00:00.000Z'});
 assert.equal(model.source.runId,run.runId);assert.equal(model.scope.widthM,2200);assert.equal(model.grid.spacingM,500);assert.equal(model.cases.length,4);
 for(const item of model.cases){const device=plan.devices.find(row=>row.id===item.deviceId);assert.ok(device);assert.deepEqual(item.position,device.position);assert.ok(item.reasons[0].includes(`${item.coveredSamples}/${item.totalSamples}`));}
 for(const [index,row] of model.metrics.conditions.entries()){const source=plan.metrics[index];for(const key of ['condition','name','covered','total','coverageRate','blindRate','coreCoverageRate','coreRedundantRate'])assert.equal(row[key],source[key],key);}
 assert.equal(model.rules[0].evidence.samples,8);assert.equal(model.mobileRepair.enabled,false);
 assert.equal(model.devices.length,plan.devices.length);assert.equal(model.comparison.rows.length,1);assert.equal(model.comparison.rows[0].selected,true);
 assert.equal(model.threats.available,false);assert.equal(model.coverage.core.sampleCount,4);assert.equal(model.emc.conflicts.length,0);
 const serialized=JSON.stringify(model);assert.ok(!/TBD|TODO|待补充|示例数据|lorem ipsum|\bundefined\b|\bNaN\b/i.test(serialized),'不得含占位值');
});

test('deployment doc: 当前选中而非推荐方案不会被替换成推荐指标',()=>{
 const {report,run,plan}=fixture(),other=structuredClone(plan);other.id='economy';other.name='经济型';other.devices=other.devices.slice(0,4);other.sites=other.sites.slice(0,4);other.cost=51.5;other.metrics=other.metrics.map(row=>({...row,covered:8,total:12,coverageRate:8/12,blindRate:4/12}));
 report.plans.push(other);report.emc.economy={verdict:'degraded',counts:{fail:0,warning:2}};report.scoring.plans.push({id:'economy',score:0.8,rank:2});
 const model=createDeploymentDocument({report,run,activePlanId:'economy',rules:[rule]});assert.equal(model.plan.id,'economy');assert.equal(model.plan.recommended,false);assert.equal(model.plan.deviceCount,4);assert.equal(model.metrics.conditions[0].covered,8);assert.equal(model.emc.verdict,'degraded');assert.equal(model.comparison.rows.find(row=>row.id==='economy').selected,true);
});

test('deployment doc: 移动派生状态与新增案例如实标注，未重算内容明确排除',()=>{
 const {report,run,plan}=fixture(),device={id:'mobile-1',presetId:'radar-03d',type:'radar',name:'03D',position:[400,72,-200],parameters:{pitch:-30,frequencyGHz:16},mobileRepair:{platform:'police-car',roadReachabilityVerified:false}};
 plan.devices.push(device);plan.sites.push({id:'mobile-site',name:'开阔地表几何代理点（未验证道路可达）',position:[...device.position],installation:'警车移动部署'});plan.coverageContributions[device.id]=[{condition:'nominal',coveredSamples:10,independentSamples:9},{condition:'silent',coveredSamples:9,independentSamples:8}];
 plan.derivation={basePlanId:'balanced',conditionId:'nominal',status:'partial',addedDeviceCount:1,selected:[{deviceId:device.id,newlyCoveredSampleIds:['sample-1','sample-2']}],assumptions:['挂载高度 2 m 为模型假设。']};
 const model=createDeploymentDocument({report,run,rules:[rule]});assert.equal(model.mobileRepair.enabled,true);assert.ok(model.cases.some(item=>item.deviceId===device.id&&item.mobile));assert.ok(model.limitations.some(item=>item.includes('威胁推演未对派生方案重算')));
});

test('deployment doc: 全部方案导出包含三套方案与逐方案威胁数据',()=>{
 const {report,run,plan}=fixture(),economy=structuredClone(plan),enhanced=structuredClone(plan);
 economy.id='economy';economy.name='经济型';economy.cost=51.5;enhanced.id='enhanced';enhanced.name='增强型';enhanced.cost=120;
 report.plans.push(economy,enhanced);report.emc.economy={verdict:'pass',counts:{fail:0,warning:0}};report.emc.enhanced={verdict:'degraded',counts:{fail:1,warning:0}};
 report.scoring.plans.push({id:'economy',score:0.9,rank:2},{id:'enhanced',score:0.8,rank:3});
 const threat=threatFixture();
 report.threatsByPlan=Object.fromEntries(report.plans.map(item=>[item.id,{single:threat,multi:threat,swarm:threat}]));
 const document=createDeploymentDocumentAll({report,run,activePlanId:'balanced'});
 assert.equal(document.documentKind,'all');assert.equal(document.plans.length,3);assert.deepEqual(document.plans.map(model=>model.plan.id),['balanced','economy','enhanced']);
 for(const model of document.plans){assert.equal(model.threats.available,true);assert.equal(model.threats.scenarios.length,3);assert.equal(model.devices.length,model.plan.deviceCount);}
 assert.equal(document.comparison.recommendedId,'balanced');assert.equal(document.comparison.rows.length,3);
 const serialized=JSON.stringify(document);assert.ok(!/TBD|TODO|待补充|示例数据|lorem ipsum|\bundefined\b|\bNaN\b/i.test(serialized),'不得含占位值');
});
test('代表设备按实际数量取值，核心区按每轮半径核算，错误方案的日常车辆核算不会混入',()=>{
 const {report,run,plan}=fixture();
 plan.devices=plan.devices.slice(0,1);
 plan.devices[0].position=[100,10,0];
 report.sampling.bounds.core=[0,0,0];
 report.settings.coreRadius=100;
 const input={report,run,review:{daily:{runId:run.runId,conditionId:'nominal',planId:'another-plan',available:9}}};
 const onBoundary=createDeploymentDocument(input);
 assert.equal(onBoundary.devices[0].inCore,true);
 assert.equal(onBoundary.examples.length,1);
 assert.equal(onBoundary.daily,null);
 const brief=definitionFacts(buildBriefDocument(onBoundary)).text;
 assert.ok(brief.includes('不补设第二台设备'));
 report.settings.coreRadius=99;
 assert.equal(createDeploymentDocument(input).devices[0].inCore,false);
});

const jpeg=label=>`data:image/jpeg;base64,${Buffer.from(label).toString('base64')}`;
test('设备案例图必须与当前场景、运行、方案、工况和设备全部匹配',()=>{
 const {report,run}=fixture(),model=createDeploymentDocument({report,run});
 const example=model.examples[0],image=jpeg('bound-view');
 const binding={image,runId:model.source.runId,sceneName:model.sceneName,planId:model.plan.id,deviceId:example.deviceId,conditionId:model.caseCondition.id};
 for(const build of [buildBriefDocument,buildDocument]){
  example.view=binding;
  assert.ok(definitionFacts(build(model)).images.some(node=>node.image===image));
  for(const field of ['runId','sceneName','planId','deviceId','conditionId']){
   example.view={...binding,[field]:'another'};
   assert.ok(!definitionFacts(build(model)).images.some(node=>node.image===image),field);
  }
 }
});
test('代表设备实时三维图按方案、设备与工况绑定，单设备不补造第二台',()=>{
 const {report,run,plan}=fixture();
 const mapViews={top:jpeg('top'),oblique:jpeg('oblique')};
 const deviceViews={balanced:{'device-1':jpeg('device-1'),'device-2':jpeg('device-2')}};
 const review={sceneName:'重建测试区',mapViews,deviceViews},model=createDeploymentDocument({report,run,review});
 assert.equal(model.examples.length,2);
 assert.deepEqual(model.examples.map(example=>example.view?.deviceId),['device-1','device-2']);
 assert.deepEqual(model.examples.map(example=>example.view?.planId),['balanced','balanced']);
 for(const example of model.examples){
  assert.equal(example.view.runId,run.runId);assert.equal(example.view.conditionId,'nominal');assert.equal(example.view.sceneName,'重建测试区');
 }
 const facts=definitionFacts(buildBriefDocument(model));
 assert.deepEqual(facts.images.map(node=>node.image),[mapViews.top,mapViews.oblique,...model.examples.map(example=>example.view.image)]);
 assert.ok(facts.text.includes('实时三维实景'));
 plan.devices=plan.devices.slice(0,1);plan.sites=plan.sites.slice(0,1);
 const single=createDeploymentDocument({report,run,review});
 assert.equal(single.examples.length,1);assert.equal(single.examples[0].deviceId,'device-1');assert.ok(single.examples[0].view);
 const singleFacts=definitionFacts(buildBriefDocument(single));
 assert.equal(singleFacts.images.length,3);assert.ok(singleFacts.text.includes('不补设第二台设备'));
 const bare=createDeploymentDocument({report,run,review:{sceneName:'重建测试区'}});
 assert.equal(bare.examples[0].view,null);assert.equal(definitionFacts(buildBriefDocument(bare)).images.length,0);
 assert.ok(definitionFacts(buildBriefDocument(bare)).text.includes('该记录未附实时三维实景截图'));
});

test('完整版每套方案只使用自己绑定的实时三维图，不串用其他方案截图',()=>{
 const {report,run,plan}=fixture();
 const economy=structuredClone(plan);economy.id='economy';economy.name='经济型';economy.cost=51.5;
 report.plans.push(economy);report.emc.economy={verdict:'pass',counts:{fail:0,warning:0}};report.scoring.plans.push({id:'economy',score:0.9,rank:2});
 const deviceViews={balanced:{'device-1':jpeg('b1'),'device-2':jpeg('b2')},economy:{'device-1':jpeg('e1'),'device-2':jpeg('e2')}};
 const document=createDeploymentDocumentAll({report,run,review:{sceneName:'重建测试区',deviceViews}});
 assert.equal(document.plans.length,2);
 for(const model of document.plans){
  assert.equal(model.examples.length,2);
  for(const example of model.examples){
   assert.equal(example.view.planId,model.plan.id);
   assert.equal(example.view.image,deviceViews[model.plan.id][example.view.deviceId]);
  }
 }
 const facts=definitionFacts(buildDocument(document.plans));
 for(const label of ['b1','b2','e1','e2'])assert.ok(facts.images.some(node=>node.image===jpeg(label)),label);
});

test('brief pdf: 四章、动态标题日期和当前模型数值稳定',()=>{
 const {report,run}=fixture(),generatedAt='2026-11-01T02:00:00.000Z';
 const model=createDeploymentDocument({report,run,generatedAt,review:{sceneName:'重建测试区'}}),definition=buildBriefDocument(model),facts=definitionFacts(definition);
 assert.equal(definition.pageSize,'A4');assert.equal(definition.defaultStyle.font,'NotoSansSC');assert.equal(definition.footer(2,5).text,'第 2 / 5 页');
 assert.equal(definition.info.title,'重建测试区区域低空防御装备部署方案（精简版）');
 assert.deepEqual(facts.headings,['一、部署方案概述','二、装备部署清单','三、关键点位展示','四、推演效果分析']);
 for(const expected of ['重建测试区区域低空防御装备部署方案','仿真推演与效果分析','2026年11月01日','东西 2200 米 × 南北 2100 米','500 米水平网格','30、60、100 米','12 个有效采样点','本方案共 6 台设备','相对成本为 88.5','基线 · 发射','无线电静默','运行编号　run-current-real'])assert.ok(facts.text.includes(expected),expected);
 assert.ok(facts.text.includes('未启用警车移动补盲'));assert.ok(facts.text.includes('该记录未附通用规则库'));assert.ok(facts.text.includes('未提供动态威胁场景验证结果'));
 assert.ok(!facts.text.includes('无锡市市民中心'));assert.ok(!facts.text.includes('2 公里'));assert.ok(!/共\s*30\s*台设备/.test(facts.text));assert.ok(!forbiddenPdfText.test(facts.text));
 const alternate=structuredClone(model);alternate.sceneName='滨江试验区';alternate.generatedAt='2027-02-03T04:05:06.000Z';alternate.source.runId='run-alternate';alternate.scope.widthM=1350;alternate.scope.depthM=1450;alternate.grid.spacingM=250;alternate.grid.heightsM=[45,90];alternate.grid.sampleCount=9;alternate.plan.cost=66.5;
 const alternateText=definitionFacts(buildBriefDocument(alternate)).text;
 for(const expected of ['滨江试验区区域低空防御装备部署方案','2027年02月03日','东西 1350 米 × 南北 1450 米','250 米水平网格','45、90 米','9 个有效采样点','相对成本为 66.5','运行编号　run-alternate'])assert.ok(alternateText.includes(expected),expected);
 assert.ok(!alternateText.includes('run-current-real'));assert.ok(!forbiddenPdfText.test(alternateText));
});

test('matchedRules 保留既有字段并附真实状态、runId 和逐设备证据',()=>{
 const model=richPdfModel(),matched=model.matchedRules.find(row=>row.id==='R07');
 for(const key of ['id','condition','conclusion','basis','deviceIds','validatedMaps','limitations'])assert.ok(Object.hasOwn(matched,key),key);
 assert.equal(matched.status,'已匹配');assert.equal(matched.runId,'run-current-real');assert.deepEqual(matched.caseRunIds,['run-current-real']);
 assert.equal(matched.deviceIds.length,new Set(matched.deviceIds).size);for(const id of matched.deviceIds)assert.match(matched.evidence[id],/禁部署索引验收/);
});

test('brief/full pdf: 三模块实质内容一致，完整版保持八章及逐条明细',()=>{
 const model=richPdfModel(),brief=definitionFacts(buildBriefDocument(model)),full=definitionFacts(buildDocument(model));
 assert.deepEqual(brief.headings,['一、部署方案概述','二、装备部署清单','三、关键点位展示','四、推演效果分析']);
 assert.deepEqual(full.headings,['一、部署方案设计','二、覆盖效果推演','三、多维度方案择优','四、多威胁场景鲁棒性验证','五、电磁兼容性校核','六、警车部署与资源评估','七、通用布设规则核验','八、必要假设与模型限制']);
 for(const expected of ['2.2 警车部署与资源评估','4.2 动态威胁验证','4.3 电磁兼容性校核','4.4 通用布设规则核验','4.5 适用限制','容量溢出按设备—目标—有效帧逐次计数','65.00%','网格间隙'])assert.ok(brief.text.includes(expected),expected);
 const mobile=model.devices.find(item=>item.mobile);
 const shared=[mobile.displayName,'新增覆盖采样点数','已在“基线 · 发射”工况下启用警车移动补盲','未覆盖采样点由 4 个降至 2 个，净减少 2 个','固定方案成本','车载增量成本','合计成本','4.2','92.7','限额车辆核算记录为可用 3 辆、使用 1 辆','道路与挂载假设：车载雷达挂载高度 3 m','校核结论：降额；严重冲突 0 项，提示冲突 1 项','邻频提示','按当前模型要求拉距或换频。','处置动作 1 项','提示级复核：提示项由 2 项变为 1 项','完成换频后复算提示项。','校核依据：当前装备频段事实与工程阈值。','R07　已启用建筑禁部署约束','最终设备点位应继续遵守当前禁部署清单。','本轮状态：已匹配；案例 runId：run-current-real。','核验依据：禁部署清单与最终验收快照一致；关联仅来自逐设备坐标、站点和 buildingId 的真实验收记录，不把清单非空粗匹配到全部设备。','验证地图数：4。','适用限制：仅适用于具备同等建筑约束数据的场景。','关联设备：','现场仍需频谱监测与实测复核。','溢出次数不能折算为全网失检目标数'];
 for(const expected of shared){
  assert.ok(brief.text.includes(expected),`精简版缺少：${expected}`);assert.ok(full.text.includes(expected),`完整版缺少：${expected}`);
 }
 for(const expected of ['t1','t2','失联次数','历史运行证据：8 个样本','盲区合计','综合得分'])assert.ok(full.text.includes(expected),`完整版逐条明细缺少：${expected}`);
 assert.ok(!forbiddenPdfText.test(brief.text));assert.ok(!forbiddenPdfText.test(full.text));
});
