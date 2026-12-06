import {createModel} from '../../src/model.js';
import {createSceneQuery} from '../../src/sensors/scene.js';
import {createDevice,DEFAULT_ENV,DEFAULT_TARGET} from '../../src/sensors/presets.js';
import {METRIC_WEIGHTS} from '../../src/task3/constants.js';
import {TASK3_DEFAULT_SETTINGS} from '../../src/task3/scope.js';
import {extractRules} from '../../src/task3/rules.js';

export const TASK3_PLAN_TYPES=['economy','balanced','enhanced'];

// 与 scripts/task3-plan-pdf-browser.js 共用同一组真实地图输入口径；这里只保存路径和小参数，不复制模型数据。
export const REAL_MAP_FIXTURES=[
 {sceneId:'recon',sceneName:'河南博物院',cityPath:'public/data/city.json',terrainPath:'public/data/terrain.json',browserScript:'scripts/task3-plan-pdf-browser.js',scopeWidthM:1500,scopeDepthM:1000,spacing:500,planTypes:TASK3_PLAN_TYPES},
 {sceneId:'wuxi',sceneName:'无锡市市民中心',siteBase:'./data/sites/wuxi/wuxi-gba',browserScript:'scripts/task3-plan-pdf-browser.js',scopeWidthM:1600,scopeDepthM:1200,spacing:400,planTypes:TASK3_PLAN_TYPES},
];

const ring=points=>[...points,points[0]].map(([x,z])=>[x,0,z]);
const box=(id,name,x,z,width,height)=>({id,name,height,foundationDepth:0,rings:[ring([[x,z],[x+width,z],[x+width,z+width],[x,z+width]])]});

export function createSyntheticTask3Fixture(){
 const core=box('synthetic-core','合成核心楼',-40,-40,80,80);
 const annex=box('synthetic-annex','合成配楼',100,-30,60,40);
 const city={buildings:[core,annex],metadata:{coreBuilding:core,origin:[0,0,0],sources:{fixture:'task3-synthetic-baseline'}}};
 const terrain={positions:[-600,0,-600,600,0,-600,600,0,600,-600,0,600],indices:[0,2,1,0,3,2]};
 const query=createSceneQuery(createModel(city,terrain));
 const threatConfigs={
  single:{count:1,directions:1,azimuthsDeg:[0],aglM:[100],speedMps:100},
  multi:{count:2,directions:2,azimuthsDeg:[0,90],aglM:[100],speedMps:100},
  swarm:{count:3,directions:3,azimuthsDeg:[0,120,240],aglM:[100],speedMps:100},
 };
 const settings={...TASK3_DEFAULT_SETTINGS,scope:'custom',scopeWidthM:400,scopeDepthM:400,spacing:200,heights:[30,100],siteSpacing:300,maxSites:16,maxDevices:6,budget:180,coreRadius:300,threatConfigs};
 const environment={...DEFAULT_ENV},target={...DEFAULT_TARGET};
 return {
  city,terrain,query,settings,environment,target,
  pipelineInput:{city,query,settings,environment,target,weights:{...METRIC_WEIGHTS},presetIds:['radar-03d','radio-tdoa'],planTypes:[...TASK3_PLAN_TYPES],withThreatFrames:true},
  customRouteInput:{waypoints:[[-100,0],[180,0]],aglM:30,speedMps:15},
  deviceSets:{single:[createDevice('radio-tdoa','fixture-single',[0,110,-200])],multiple:[createDevice('radio-tdoa','fixture-radio',[0,110,-200]),createDevice('radar-03d','fixture-radar',[100,110,-200])]},
  finiteFleetInput:{available:1,totalCars:3,beforeBlindCount:3,groups:[{count:1,cars:[0,1]},{count:2,cars:[1,2]}]},
  reportContext:{sceneId:'synthetic',sceneName:'合成穿楼街区',conditionId:'nominal'},
 };
}

// 报告、规则、补盲和有限车辆输入都引用同一次真实流水线快照，不另造覆盖或检出结论。
export function createSyntheticReportFixture(fixture,{report,run}){
 const activePlanId=report.recommendedId,plan=report.plans.find(item=>item.id===activePlanId);
 const book=extractRules({runs:[run],report,city:fixture.city});
 const review={sceneName:fixture.reportContext.sceneName,book};
 return {
  report,run,review,rules:book,
  exportInput:{report,run,review,activePlanId,conditionId:fixture.reportContext.conditionId,...fixture.reportContext},
  mobileRepairInput:{city:fixture.city,query:fixture.query,plan,sampling:report.sampling,equipment:report.equipment,settings:report.settings,environment:report.environment,target:report.target,conditionId:fixture.reportContext.conditionId},
  finiteFleetInput:structuredClone(fixture.finiteFleetInput),
  customRouteInput:structuredClone(fixture.customRouteInput),
 };
}
