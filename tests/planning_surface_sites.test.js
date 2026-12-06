import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createModel} from '../src/model.js';
import {createSceneQuery} from '../src/sensors/scene.js';
import {generateCandidates,generateSamples} from '../src/planning/optimizer.js';
import {generateCandidatesWithEquipment,runTask3Pipeline} from '../src/task3/pipeline.js';
import {TASK3_DEFAULT_SETTINGS} from '../src/task3/scope.js';
import {containsBuildingFootprint,createDeploymentExclusion} from '../src/task3/building-constraints.js';
import {siteAnalysisMetadata} from '../src/site-analysis.js';
import {museumLandmark} from '../src/landmarks.js';
import {emcAnalysis} from '../src/task3/emc.js';

const ring=points=>[...points,points[0]].map(([x,z])=>[x,0,z]);
const box=(id,x,z,w,h)=>({id,name:id,height:h,foundationDepth:0,rings:[ring([[x,z],[x+w,z],[x+w,z+w],[x,z+w]])]});
function scene(buildings){
 const city={buildings,metadata:{coreBuilding:buildings[0],origin:[0,0,0],sources:{fixture:'generated-metre-grid'}}};
 const terrain={positions:[-600,0,-600,600,0,-600,600,0,600,-600,0,600],indices:[0,2,1,0,3,2]};
 return {city,query:createSceneQuery(createModel(city,terrain))};
}
const bounds={west:-200,east:200,south:-200,north:200,core:[0,0,0]};
const settings={...TASK3_DEFAULT_SETTINGS,scope:'custom',scopeWidthM:400,scopeDepthM:400,spacing:100,heights:[30,60,200],siteSpacing:300,maxSites:48,maxDevices:4,budget:100};
const ordinary=(ctx,settingsOverride=settings)=>generateCandidatesWithEquipment(ctx.city,ctx.query,settingsOverride,{bounds},['radio-tdoa']).sites;

test('高楼、同格中等高度、凹形和带孔屋面均可获得本楼支承，两个入口采用同一批位置',()=>{
 const courtyard=box('courtyard',-130,-130,50,160);
 courtyard.rings.push(ring([[-120,-120],[-120,-90],[-90,-90],[-90,-120]]));
 const concave=box('L',-60,-130,50,22);
 concave.rings=[ring([[-60,-130],[-10,-130],[-10,-120],[-50,-120],[-50,-80],[-60,-80]])];
 const ctx=scene([courtyard,concave,box('middle',-5,-140,25,42),box('small',-45,-70,10,8)]);
 const sites=ordinary(ctx),roofs=sites.filter(s=>s.mountKind==='roof');
 assert.equal(roofs.length,4);
 for(const s of roofs)assert.equal(ctx.query.surfaceHitAt(s.position[0],s.position[2]).buildingId,s.buildingId);
 const legacy=generateCandidates(ctx.city,ctx.query,settings,{bounds});
 assert.deepEqual([...new Map(legacy.map(c=>[c.site.id,c.site])).values()],sites);
 const levels=sites.filter(s=>s.buildingId==='courtyard'&&s.mountKind==='facade');
 assert.equal(new Set(levels.map(s=>s.supportY)).size,2);
 for(const s of levels){
  assert.equal(containsBuildingFootprint(courtyard,s.position[0],s.position[2]),false);
  assert.ok(s.position[1]<courtyard.height);
  assert.ok(s.supportY>ctx.query.surfaceAt(s.position[0],s.position[2]));
  assert.equal(s.position[1]-s.supportY,2);
 }
});

test('小点位预算保留核心楼屋面、两个立面高度和地面，不让重复屋面抢占候选序列',()=>{
 const ctx=scene([box('core',-20,-20,40,90),box('east',70,-20,30,45),box('north',-20,70,30,55),box('far',60,60,20,35)]);
 const sites=ordinary(ctx,{...settings,maxSites:4,siteSpacing:300});
 assert.deepEqual(sites.map(s=>s.mountKind),['roof','facade','facade','ground']);
 const core=sites.filter(s=>s.buildingId==='core');
 assert.equal(core.length,3);assert.deepEqual(core.filter(s=>s.mountKind==='facade').map(s=>s.supportY),[30,60]);
 for(const site of core.filter(s=>s.mountKind==='facade')){
  assert.equal(site.supportSource,'height-fraction-proxy');assert.match(site.installation,/高度分位代理/);assert.match(site.installation,/不代表实际楼层/);
 }
 const dispersed=scene([box('core',-20,-20,40,90),box('other',140,140,40,90)]);
 const eight=ordinary(dispersed,{...settings,maxSites:8,siteSpacing:300});
 assert.deepEqual(eight.map(s=>s.mountKind),['roof','facade','facade','ground','roof','facade','facade','ground']);
 for(const id of ['core','other'])assert.deepEqual(eight.filter(s=>s.buildingId===id&&s.mountKind==='facade').map(s=>s.supportY),[30,60]);
});

test('有楼层字段时使用来源标高或楼层数，无字段才使用两个高度分位代理',()=>{
 const counted=box('core',-20,-20,40,90);counted.num_floors=9;
 const countedSites=ordinary(scene([counted]),{...settings,maxSites:16}).filter(s=>s.buildingId==='core'&&s.mountKind==='facade');
 assert.equal(countedSites.length,8);
 assert.deepEqual(countedSites.map(s=>s.floorNumber),[2,3,4,5,6,7,8,9]);
 assert.deepEqual(countedSites.map(s=>s.supportY),[10,20,30,40,50,60,70,80]);
 for(const site of countedSites){assert.equal(site.supportSource,'floor-count');assert.match(site.installation,/等层高折算/);assert.doesNotMatch(site.installation,/高度分位代理/);}
 const explicit=box('core',-20,-20,40,90);explicit.floorLevelsM=[12.5,37.5,72.5];
 const explicitSites=ordinary(scene([explicit]),{...settings,maxSites:8}).filter(s=>s.buildingId==='core'&&s.mountKind==='facade');
 assert.deepEqual(explicitSites.map(s=>s.supportY),[12.5,37.5,72.5]);
 for(const site of explicitSites){assert.equal(site.supportSource,'floor-levels');assert.match(site.installation,/源数据楼层相对标高/);}
});

test('多类装备与姿态共享同一真实点位，覆盖优化前的成本包含实际安装高度代理',()=>{
 const ctx=scene([box('core',-20,-20,40,90),box('other',80,-20,30,45)]);
 const {sites,candidates}=generateCandidatesWithEquipment(ctx.city,ctx.query,{...settings,maxSites:4},{bounds},['radar-03d','radio-tdoa','optical-nvt','acoustic-cry']);
 assert.equal(candidates.length,sites.length*6);
 assert.deepEqual([...new Set(candidates.map(c=>c.device.type))].sort(),['acoustic','optical','radar','radio']);
 for(const site of sites){
  const variants=candidates.filter(c=>c.site.id===site.id);assert.equal(variants.length,6);
  assert.equal(variants.filter(c=>c.device.type==='radar').length,3);
  for(const candidate of variants)assert.ok(Math.abs(candidate.cost-(settings.costs[candidate.device.type]+site.installationProxy*.2))<1e-12);
 }
 const coreCosts=candidates.filter(c=>c.site.buildingId==='core'&&c.device.type==='radio');
 assert.ok(Math.max(...coreCosts.map(c=>c.cost))>Math.min(...coreCosts.map(c=>c.cost)),'不同安装高度应进入相对成本比较');
});

test('禁部署同时约束屋面及向墙外偏移的安装点；开放地表仍可用，缺少地形无法入池',()=>{
 const ctx=scene([box('core',-20,-20,40,60)]),restricted={...settings,buildingExclusions:{buildingIds:['core']}};
 const allowed=ordinary(ctx),other=ordinary(ctx,restricted);
 assert.ok(allowed.some(s=>s.mountKind==='facade'));
 assert.ok(other.length&&other.every(s=>s.mountKind==='ground'));
 const guard=createDeploymentExclusion(ctx.city,restricted);
 for(const s of other)assert.equal(guard.blocked(s.position,s.buildingId),false);
 assert.throws(()=>ordinary({...ctx,query:{groundAt:()=>null,surfaceAt:()=>null}}),/没有可用部署候选点/);
});

test('核心禁用覆盖屋面、立面、地面与残余补点，且不删除建筑遮挡',()=>{
 const ctx=scene([box('core',-20,-20,40,60)]),guard=createDeploymentExclusion(ctx.city,{buildingExclusions:{buildingIds:['core']}});
 const before=ctx.query.trace([-100,30,0],[100,30,0]);
 const cases=[
  {mountKind:'roof',position:[0,62,0],buildingId:'core'},
  {mountKind:'facade',position:[0,22,-20.25],buildingId:'core'},
  {mountKind:'ground',position:[0,2,0],buildingId:'core'},
  {mountKind:'repair',position:[0,62,0],buildingId:'core'},
 ];
 for(const [index,site] of cases.entries()){
  assert.equal(guard.blocked(site.position,site.buildingId),true,site.mountKind);
  assert.throws(()=>guard.assertDevices([{id:`restricted-${index}`,position:site.position}],[site]),/禁部署/);
 }
 const after=ctx.query.trace([-100,30,0],[100,30,0]);
 assert.equal(after.blocked,true);assert.deepEqual(after,before);
});

test('开放空域、实体内部与建筑禁选分别判定',()=>{
 const ctx=scene([box('core',-65,-65,130,160)]);
 const sampling=generateSamples(ctx.city,ctx.query,settings,ctx.query.getDataBounds());
 assert.ok(sampling.excluded.insideBuildings>0);
 assert.ok(sampling.samples.some(p=>p.kind==='grid'&&ctx.query.surfaceHitAt(p.position[0],p.position[2]).buildingId===null));
 assert.ok(sampling.samples.some(p=>p.agl===200&&ctx.query.surfaceHitAt(p.position[0],p.position[2]).buildingId==='core'));
 const gapQuery={...ctx.query,surfaceAt:(x,z)=>x>0?null:ctx.query.surfaceAt(x,z)};
 const gap=generateSamples(ctx.city,gapQuery,settings,ctx.query.getDataBounds());
 assert.ok(gap.excluded.unknownSurface>0);
 assert.ok(gap.samples.every(s=>s.position[0]<=0));
 assert.deepEqual(sampling.samples,generateSamples(ctx.city,ctx.query,{...settings,buildingExclusions:{buildingIds:['core']}},ctx.query.getDataBounds()).samples);
});

test('完整流水线多轮核对核心可选、禁选、解除禁选、预算和覆盖回算',async t=>{
 const ctx=scene([box('core',-65,-65,130,160)]);
 const run=async(ids,width,overrides={},planTypes=['balanced'])=>runTask3Pipeline({...ctx,settings:{...settings,...overrides,scopeWidthM:width,scopeDepthM:width,buildingExclusions:{buildingIds:ids}},presetIds:['radar-03d','radio-tdoa','acoustic-cry'],planTypes,withThreatFrames:false});
 const a=await run([],400),b=await run(['core'],400),c=await run([],400),narrow=await run([],200),compact=await run([],200,{maxSites:4,maxDevices:2,budget:30});
 for(const result of [a,b,c,narrow,compact]){
  const {report,run}=result,plan=report.plans[0],core=report.siteScreening.coreBuildings[0];
  assert.deepEqual(report.siteScreening,run.siteScreening);
  assert.ok(plan.devices.length>0);assert.ok(plan.cost<=plan.budget+1e-9);assert.ok(plan.devices.length<=plan.maxDevices);
  assert.equal(plan.sites.length,plan.devices.length);assert.ok(Number.isInteger(report.siteScreening.repairSiteCount));assert.ok(core.repairSiteCount<=report.siteScreening.repairSiteCount);
  assert.equal(core.selectedHostCountByPlan[plan.id],plan.sites.filter(s=>s.buildingId==='core').length);
  for(const [index,metric] of plan.metrics.entries())assert.equal(metric.covered,plan.coverage[index].filter(count=>count>0).length);
  if(core.userExcluded){assert.equal(core.initialSiteCount,0);assert.equal(core.repairSiteCount,0);assert.ok(plan.sites.every(s=>s.buildingId!=='core'));}
  t.diagnostic(JSON.stringify({excluded:core.userExcluded,initial:report.siteScreening.initialCounts,repairs:report.siteScreening.repairSiteCount,selected:plan.sites.map(s=>s.mountKind)}));
 }
 assert.ok(a.report.siteScreening.coreBuildings[0].initialSiteCount>0);
 assert.equal(a.report.siteScreening.coreBuildings[0].selectedHostCountByPlan.balanced,0,'未禁核心只保证公平参算，不强制低效核心点入选');
 await assert.rejects(run(['core'],200),/没有可用部署候选点/);
 assert.ok(narrow.report.plans[0].sites.some(s=>s.buildingId==='core'&&s.mountKind==='facade'));
 assert.ok(compact.report.plans[0].sites.some(s=>s.buildingId==='core'),'核心点收益最高的小范围合成场景应能实际入选');
 assert.deepEqual(c.report.plans[0].sites,a.report.plans[0].sites,'解除禁选后同参数应恢复同一确定性结果');
 const baselines=await run([],200,{},null);
 assert.deepEqual(baselines.report.plans.map(plan=>plan.id),['economy','balanced','enhanced']);
 for(const plan of baselines.report.plans){assert.ok(plan.cost<=plan.budget+1e-9);assert.ok(plan.devices.length<=plan.maxDevices);assert.equal(plan.coverage.length,4);}
});

test('河南与无锡真实地图按核心组执行允许和禁用配对，覆盖预算与 EMC 均可回算',async t=>{
 const loads=[['河南',()=>{const city=JSON.parse(readFileSync(new URL('../public/data/city.json',import.meta.url))),terrain=JSON.parse(readFileSync(new URL('../public/data/terrain.json',import.meta.url)));return {city,terrain};}],['无锡',()=>{
  const data=JSON.parse(readFileSync(new URL('../public/data/sites/wuxi/wuxi-gba.json',import.meta.url))),meta=JSON.parse(readFileSync(new URL('../public/data/sites/wuxi/wuxi-gba-meta.json',import.meta.url))),city={metadata:siteAnalysisMetadata(meta,{label:'无锡',base:'wuxi-gba'}),buildings:data.buildings},[x0,x1,z0,z1]=meta.localBounds;
  return {city,terrain:{positions:[x0,0,z0,x1,0,z0,x1,0,z1,x0,0,z1],indices:[0,2,1,0,3,2]}};
 }]];
 for(const [name,load] of loads){
  const {city,terrain}=load(),query=createSceneQuery(createModel(city,terrain)),coreIds=museumLandmark(city).buildingIds;assert.ok(coreIds.length);
  for(const excluded of [false,true]){
   const runSettings={...TASK3_DEFAULT_SETTINGS,scope:'core',spacing:1000,heights:[30,60],siteSpacing:500,maxSites:16,maxDevices:4,budget:120,buildingExclusions:{buildingIds:excluded?coreIds.slice(0,1):[]}};
   const {report}=await runTask3Pipeline({city,query,settings:runSettings,presetIds:['radar-03d','radio-tdoa','optical-nvt','acoustic-cry'],planTypes:['balanced'],withThreatFrames:false}),plan=report.plans[0],core=report.siteScreening.coreBuildings,guard=createDeploymentExclusion(city,report.settings);
   guard.assertDevices(plan.devices,plan.sites);assert.ok(plan.cost<=plan.budget+1e-9);assert.ok(plan.devices.length<=plan.maxDevices);
   assert.deepEqual(plan.exclusionEvidence.buildingIds,guard.buildingIds);for(const device of plan.devices){const evidence=plan.exclusionEvidence.devices[device.id];assert.equal(evidence.checked,true);assert.equal(evidence.blocked,false);assert.deepEqual(evidence.position,device.position);}
   assert.ok(plan.metrics.every((m,i)=>m.covered===plan.coverage[i].filter(v=>v>0).length));assert.deepEqual(emcAnalysis(plan.devices).counts,report.emc[plan.id].counts);
   if(excluded)for(const row of core){assert.equal(row.initialSiteCount,0);assert.equal(row.repairSiteCount,0);assert.equal(row.selectedHostCountByPlan.balanced,0);}
   else{assert.ok(core.some(row=>row.initialSiteCount>0));for(const kind of ['roof','facade','ground'])assert.ok(report.siteScreening.initialCounts[kind]>0);}
   t.diagnostic(JSON.stringify({map:name,mode:excluded?'禁用核心':'允许核心',samples:report.sampling.samples.length,initial:report.siteScreening.initialCounts,coreInitial:core.map(row=>row.initialSiteCount),coreRepairs:core.map(row=>row.repairSiteCount),selectedCore:plan.sites.filter(site=>coreIds.includes(site.buildingId)).length,devices:plan.devices.length,cost:Number(plan.cost.toFixed(3)),budget:plan.budget,emc:report.emc[plan.id].counts,coverage:plan.metrics.map(m=>`${m.covered}/${m.total}`)}));
  }
 }
});
