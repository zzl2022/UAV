import {DEFAULT_ENV,DEFAULT_TARGET} from '../sensors/presets.js';
import {scenarios} from '../planning/optimizer.js';

// Keep the preceding run's inputs for controlled comparisons, without retaining its frames or mesh data.
export function comparisonInputs(report){
 if(!report)return null;
 const {settings,environment,target,weights,equipment,equipmentSnapshot,origin,inputHashes}=report;
 return structuredClone({settings,environment,target,weights,equipment,equipmentSnapshot,origin,inputHashes});
}

// A compact, run-bound comparison record. Large sampling, blind-spot and threat-frame arrays are deliberately excluded.
export function createRuleComparisonSnapshot(report,run){
 if(!report||typeof run?.runId!=='string'||!run.runId||!Array.isArray(report.plans))return null;
 return {schema:'task3-rule-comparison/1',runId:run.runId,origin:structuredClone(report.origin??null),inputs:comparisonInputs(report),plans:report.plans.filter(plan=>!plan.derivation).map(plan=>({
  id:plan.id,cost:plan.cost??null,budget:plan.budget??null,maxDevices:plan.maxDevices??null,
  devices:(plan.devices??[]).map(device=>({id:device.id,type:device.type,presetId:device.presetId})),
  metrics:(plan.metrics??[]).map(row=>({condition:row.condition,covered:row.covered,total:row.total,coverageRate:row.coverageRate})),
  coverageContributions:structuredClone(plan.coverageContributions??{}),
  linkExamples:Object.fromEntries((plan.devices??[]).map(device=>[device.id,(plan.linkExamples?.[device.id]??[]).map(row=>({
   condition:row.condition,sampleId:row.sampleId??null,sampleIndex:row.sampleIndex??null,position:row.position?[...row.position]:null,
   covered:row.covered,marginDb:row.marginDb??null,status:row.status??null,reasons:[...(row.reasons??[])],
  }))])),
 }))};
}

function equal(a,b){
 if(a===b)return true;
 if(!a||!b||typeof a!=='object'||typeof b!=='object')return false;
 const keys=Object.keys(a);
 return keys.length===Object.keys(b).length&&keys.every(k=>Object.hasOwn(b,k)&&equal(a[k],b[k]));
}
const uniqueIds=devices=>[...new Set(devices.map(device=>device?.id).filter(id=>typeof id==='string'&&id))];
const realDevices=plan=>{const byId=new Map();for(const device of plan.devices??[])if(typeof device?.id==='string'&&device.id&&!byId.has(device.id))byId.set(device.id,device);return [...byId.values()];};
const inputsOf=record=>record?.inputs??record;
const planOf=(record,id)=>record?.plans?.find(plan=>plan.id===id)??null;
const controlled=record=>record?.schema==='task3-rule-comparison/1'&&typeof record.runId==='string'&&record.runId&&Array.isArray(record.plans);
const contribution=(plan,id,condition)=>plan?.coverageContributions?.[id]?.find(row=>row.condition===condition);
const finiteContribution=row=>row&&Number.isSafeInteger(row.coveredSamples)&&row.coveredSamples>=0;

function paired(trigger,previous,current){
 if(!previous)return false;
 const [group,key]=trigger.field.split('.');
 if(previous[group]?.[key]!==trigger.from||current[group]?.[key]!==trigger.to)return false;
 return equal({...previous,[group]:{...previous[group],[key]:trigger.to}},current);
}

function combinationMatches(t,prior,current){
 if(!Object.keys(t.environment).every(k=>prior.environment[k]===DEFAULT_ENV[k])||
    !Object.keys(t.target).every(k=>prior.target[k]===DEFAULT_TARGET[k]))return false;
 if(!Object.entries(t.resourceChanges).every(([k,[from]])=>(prior.settings[k]??(k==='installationHeightM'?2:undefined))===from))return false;
 const variant=structuredClone(prior);
 Object.assign(variant.target,t.target);Object.assign(variant.environment,t.environment);
 for(const [key,[,to]] of Object.entries(t.resourceChanges))variant.settings[key]=to;
 return equal(variant,current);
}

function sameLink(a,b){
 if(a.condition!==b.condition)return false;
 if(a.sampleId!==null&&b.sampleId!==null)return a.sampleId===b.sampleId&&(!a.position||!b.position||equal(a.position,b.position));
 return a.sampleIndex!==null&&a.sampleIndex===b.sampleIndex&&(!a.position||!b.position||equal(a.position,b.position));
}
function powerSumDb(values){return 10*Math.log10(values.reduce((sum,value)=>sum+10**(value/10),0));}
function acousticMarginDelta(device,before,after){
 const values=environment=>[device.parameters?.referenceNoiseDb??35,environment.trafficDb,environment.constructionDb,environment.crowdDb,environment.windNoiseDb,environment.rainNoiseDb];
 return powerSumDb(values(before))-powerSumDb(values(after));
}
function pairedMarginCase(rule,previous,current,device,previousInputs,currentInputs){
 const priorDevice=previous?.devices?.find(item=>item.id===device.id&&item.type===device.type&&item.presetId===device.presetId);
 if(!priorDevice)return {comparable:false};
 const beforeRows=previous.linkExamples?.[device.id]??[],afterRows=current.linkExamples?.[device.id]??[];let comparable=false;
 for(const after of afterRows){
  const before=beforeRows.find(row=>sameLink(row,after));
  if(!before||!Number.isFinite(before.marginDb)||!Number.isFinite(after.marginDb))continue;
  comparable=true;
  const delta=after.marginDb-before.marginDb,t=rule.trigger;
  const expected=rule.id==='R02'?10*Math.log10(t.to/t.from):rule.id==='R03'?t.from-t.to:acousticMarginDelta(device,previousInputs.environment,currentInputs.environment);
  if(Math.abs(delta-expected)<=1e-6)return {comparable:true,matched:true,before,after,delta,expected};
 }
 return {comparable};
}

function concurrentCases(report,plan,count,devices){
 const radios=new Map(devices.filter(device=>device.type==='radio').map(device=>[device.id,device])),cases=new Map(),incomplete=new Set();let frameCount=0;
 if(plan.derivation)return {cases,incomplete,frameCount,derived:true};
 const source=report.threatsByPlan?.[plan.id]??(plan.id===report.recommendedId?report.threats:null)??{};
 for(const [scenarioKey,scenario] of Object.entries(source))for(const [frameIndex,frame] of (scenario.frames??[]).entries()){
  if(!Array.isArray(frame.targets))continue;frameCount++;
  const loads=new Map(),targetIds=new Map(frame.targets.map((target,index)=>[target.id??index,target.id??index]));
  function add(id,target){if(!radios.has(id)||target===undefined||target===null)return;if(!loads.has(id))loads.set(id,new Set());loads.get(id).add(target);}
  for(const [index,target] of frame.targets.entries())for(const node of target.detectedBy??[])add(node.id,target.id??index);
  for(const entry of frame.overflow??[])if(targetIds.has(entry.targetId)||frame.targets.length===0)add(entry.deviceId,entry.targetId);
  for(const [id,targets] of loads){
   if(targets.size!==count)continue;
   const device=radios.get(id),capacity=device.parameters?.capacity,overflow=new Set((frame.overflow??[]).filter(entry=>entry.deviceId===id).map(entry=>entry.targetId)).size;
   const record={scenarioKey,frameIndex,time:frame.time,visible:targets.size,capacity,overflow,expectedOverflow:Number.isFinite(capacity)?Math.max(0,targets.size-capacity):null};
   if(record.expectedOverflow!==null&&overflow===record.expectedOverflow){if(!cases.has(id))cases.set(id,record);}else incomplete.add(id);
  }
 }
 return {cases,incomplete,frameCount,derived:false};
}

function metricMap(plan){
 const rows=(plan?.metrics??[]).filter(row=>typeof row.condition==='string'&&Number.isFinite(row.coverageRate));
 return rows.length?new Map(rows.map(row=>[row.condition,row])):null;
}
function worstMetric(plan){
 const metrics=metricMap(plan);if(!metrics)return null;
 return [...metrics.values()].sort((a,b)=>a.coverageRate-b.coverageRate||a.condition.localeCompare(b.condition))[0];
}

function exclusionRecordMatches(record,device,site){
 return record?.checked===true&&record.blocked===false&&equal(record.position,device.position)&&
  (site?.id===undefined||record.siteId===site.id)&&equal(record.buildingId??null,site?.buildingId??null);
}

export function matchDeploymentRules(rules,report,plan,baselines=null,run=null){
 const current=comparisonInputs(report),devices=realDevices(plan),conditions=scenarios(report.environment),currentRunId=typeof run?.runId==='string'?run.runId:(typeof report.runId==='string'?report.runId:null);
 const history=Array.isArray(baselines)?baselines:baselines?[baselines]:[];
 return rules.map(rule=>{
  const t=rule.trigger;let previous=null,matched=[],evidence={},basis='本次结果未满足完整触发条件。',status='',triggered=false,missingEvidence=false,invalidEvidence=false;
  const appliesTo=device=>{
   if(rule.id==='R02')return device.type==='radar';
   if(rule.id==='R03')return ['radar','radio'].includes(device.type);
   if(rule.id==='R04')return device.type==='acoustic';
   if(rule.id==='R05')return device.presetId===t.all[1].value;
   if(rule.id==='R06')return device.type==='radio';
   if(rule.id==='R08')return !device.mobileRepair&&!new Set(plan.derivation?.addedDeviceIds??plan.derivation?.selected?.map(row=>row.deviceId)??[]).has(device.id);
   return true;
  };
  const applicable=devices.filter(appliesTo),applicableIds=uniqueIds(applicable);
  switch(rule.id){
   case 'R01':{
    const silent=conditions.find(condition=>condition.target.emitting===false&&report.conditions.some(row=>row.id===condition.id)),nominal=conditions[0];
    if(!silent)break;triggered=true;let rows=0;
    for(const device of applicable){
     const before=contribution(plan,device.id,nominal.id),after=contribution(plan,device.id,silent.id);
     if(finiteContribution(before))rows++;if(finiteContribution(after))rows++;
     if(device.type==='radio'&&finiteContribution(before)&&finiteContribution(after)&&before.coveredSamples>0&&after.coveredSamples===0){
      matched.push(device);evidence[device.id]=`${nominal.name}实际覆盖 ${before.coveredSamples} 个采样，${silent.name}降为 0；按本轮逐设备贡献记录认定静默失效。`;
     }else if(device.type!=='radio'&&finiteContribution(after)&&after.coveredSamples>0){
      matched.push(device);evidence[device.id]=`${silent.name}实际覆盖 ${after.coveredSamples} 个采样，其中独立覆盖 ${after.independentSamples??'未记录'} 个；是不依赖目标发射的现有冗余链路。`;
     }
    }
    if(!matched.length)missingEvidence=rows===0;
    basis=`${silent.name}按同方案逐设备 coverageContributions 核对；无线电须有发射到静默的实际损失，其他类型须有静默工况实际覆盖。`;
    break;
   }
   case 'R02':case 'R03':case 'R04':{
    previous=history.find(prior=>paired(t,inputsOf(prior),current))??null;if(!previous)break;triggered=true;
    const beforePlan=planOf(previous,plan.id);basis='找到同地图、仅指定字段变化的输入，但缺少绑定 runId 的前后方案链路证据。';
    if(plan.derivation||!controlled(previous)||!beforePlan){missingEvidence=true;break;}
    let comparable=false;
    for(const device of applicable){
     const result=pairedMarginCase(rule,beforePlan,plan,device,inputsOf(previous),current);if(result.comparable)comparable=true;if(!result.matched)continue;
     matched.push(device);const sample=result.after.sampleId??`采样索引 ${result.after.sampleIndex}`;
     evidence[device.id]=`${previous.runId} → ${currentRunId??'当前轮'}，${result.after.condition} / ${sample}：链路裕量 ${result.before.marginDb.toFixed(3)} → ${result.after.marginDb.toFixed(3)} dB，变化 ${result.delta.toFixed(3)} dB（规则模型预期 ${result.expected.toFixed(3)} dB）。`;
    }
    if(!matched.length){if(comparable)invalidEvidence=true;else missingEvidence=true;}
    basis=`同地图受控对照 ${previous.runId} → ${currentRunId??'当前轮'}，除 ${t.field} 从 ${t.from} 变为 ${t.to} ${t.unit} 外输入一致；逐设备使用相同工况、相同采样 ID/位置的实测链路裕量。`;
    break;
   }
   case 'R05':{
    if(current.target.frequencyGHz!==t.all[0].value)break;triggered=true;let rows=0;
    for(const device of applicable){
     const examples=plan.linkExamples?.[device.id]??[];rows+=examples.length;
     const example=examples.find(row=>row.reasons?.includes('目标信号不在接收频段')&&row.marginDb===null);
     if(!example)continue;matched.push(device);evidence[device.id]=`${example.condition} / ${example.sampleId??`采样索引 ${example.sampleIndex}`} 实判“目标信号不在接收频段”，有效裕量为空；目标 ${current.target.frequencyGHz} GHz 不在 X1C 既有离散频点容差内。`;
    }
    if(!matched.length)missingEvidence=rows===0;
    basis='仅关联当前方案中留有“目标信号不在接收频段”实判的 X1C 设备，不以预设名称代替链路证据。';
    break;
   }
   case 'R06':{
    const result=concurrentCases(report,plan,t.value,applicable);triggered=result.cases.size>0||result.incomplete.size>0;
    if(result.derived){status='缺少派生方案真实帧';basis='移动补盲派生方案不得复用固定方案旧威胁帧；需对最终设备组合重新推演后再判定并发。';break;}
    if(!result.frameCount){status='缺少真实帧';basis='当前方案没有可用于并发核对的逐帧威胁记录。';break;}
    for(const device of applicable){
     const record=result.cases.get(device.id);if(!record)continue;matched.push(device);
     evidence[device.id]=`${record.scenarioKey} 第 ${record.frameIndex+1} 帧（t=${Number.isFinite(record.time)?record.time:'未记录'} s）：${record.visible} 条不同目标有效链路，设备容量 ${record.capacity}，同帧实际溢出 ${record.overflow}（应为 ${record.expectedOverflow}）。`;
    }
    if(!matched.length&&result.incomplete.size){status='真实帧容量证据不完整';triggered=true;}
    basis='按同一真实帧逐设备合并 detectedBy 与 overflow 的不同目标 ID，并核对容量对应的实际溢出；目标总数或预设数量不替代有效链路。';
    break;
   }
   case 'R07':{
    const ids=current.settings.buildingExclusions?.buildingIds??[];if(!ids.length)break;triggered=true;
    const audit=plan.exclusionEvidence,auditIds=audit?.buildingIds??[],sameSet=ids.length===auditIds.length&&ids.every(id=>auditIds.includes(id));let blocked=false,records=0;
    for(const device of applicable){
     const site=plan.sites?.[devices.indexOf(device)],record=audit?.devices?.[device.id];if(record)records++;if(record?.blocked===true)blocked=true;
     if(!sameSet||!exclusionRecordMatches(record,device,site))continue;matched.push(device);
     evidence[device.id]=`最终坐标 (${device.position.map(value=>Number(value).toFixed(1)).join(', ')}) m、站点 ${site?.id??record.siteId??'未记录'} 已通过本轮禁部署索引验收；不位于 ${ids.length} 个禁部署建筑连通单元内。`;
    }
    if(!matched.length){if(blocked)status='禁部署复核未通过';else missingEvidence=true;}
    else if(records<applicable.length||!sameSet)missingEvidence=false;
    basis=sameSet?`禁部署清单与最终验收快照一致；关联仅来自逐设备坐标、站点和 buildingId 的真实验收记录，不把清单非空粗匹配到全部设备。`:'禁部署清单已变化或验收快照不属于本轮，不能沿用旧关联。';
    break;
   }
   case 'R08':{
    const policy=plan.optimizationTrace?.policy??{},maxDevices=plan.maxDevices??policy.maxDevices??current.settings.maxDevices,budget=plan.budget??policy.budget??current.settings.budget,typeLimits=policy.typeLimits??current.settings.typeLimits;
    const limitedTypes=Object.entries(typeLimits??{}).filter(([,limit])=>Number.isFinite(limit));
    if(!Number.isFinite(maxDevices)&&!Number.isFinite(budget)&&!limitedTypes.length)break;triggered=true;
    const derived=plan.derivation,fixedCount=derived?.baseDeviceCount??applicable.length,cost=derived?derived.baseCost:plan.cost,counts={};
    for(const device of applicable)counts[device.type]=(counts[device.type]??0)+1;
    const incomplete=!Number.isSafeInteger(fixedCount)||fixedCount!==applicable.length||(Number.isFinite(budget)&&!Number.isFinite(cost));
    const violations=[];if(Number.isFinite(maxDevices)&&fixedCount>maxDevices)violations.push(`设备 ${fixedCount}/${maxDevices}`);if(Number.isFinite(budget)&&Number.isFinite(cost)&&cost>budget+1e-9)violations.push(`成本 ${cost}/${budget}`);
    for(const [type,limit] of limitedTypes)if((counts[type]??0)>limit)violations.push(`${type} ${counts[type]??0}/${limit}`);
    if(incomplete){missingEvidence=true;basis='固定方案实际数量或成本未完整记录，不能宣称资源上限已复核。';break;}
    if(violations.length){status='固定资源复核未通过';basis=violations.join('；')+'，超出已配置硬约束。';break;}
    matched=applicable;const mobileExcluded=devices.length-applicable.length;
    basis=`固定资源台账：设备 ${fixedCount}/${Number.isFinite(maxDevices)?maxDevices:'—'}，成本 ${Number.isFinite(cost)?cost:'—'}/${Number.isFinite(budget)?budget:'—'} 相对单位${limitedTypes.length?`，分类上限 ${limitedTypes.map(([type,limit])=>`${type} ${counts[type]??0}/${limit}`).join('、')}`:''}；后加警车 ${mobileExcluded} 台单独核算。`;
    for(const [index,device] of applicable.entries()){
     const selection=plan.decisionEvidence?.[device.id]?.selection?.event,actualCost=plan.decisionEvidence?.[device.id]?.finalCandidate?.cost??selection?.cost;
     evidence[device.id]=`固定设备第 ${index+1}/${fixedCount} 台，纳入上述实际数量、成本与分类上限复核${Number.isFinite(actualCost)?`；真实候选成本 ${actualCost} 相对单位`:''}。${device.mobileRepair?'':'不计入后加警车资源。'}`;
    }
    break;
   }
   case 'R09':{
    previous=history.find(prior=>combinationMatches(t,inputsOf(prior),current))??null;if(!previous)break;triggered=true;
    const beforePlan=planOf(previous,plan.id),beforeWorst=worstMetric(beforePlan),afterWorst=worstMetric(plan),beforeMetrics=metricMap(beforePlan),afterMetrics=metricMap(plan);
    basis='找到组合工况输入对照，但缺少绑定 runId 的同方案覆盖结果。';
    if(plan.derivation||!controlled(previous)||!beforePlan||!beforeWorst||!afterWorst||!beforeMetrics||!afterMetrics||beforeMetrics.size!==afterMetrics.size||[...beforeMetrics.keys()].some(id=>!afterMetrics.has(id))){missingEvidence=true;break;}
    basis=`同地图受控组合对照 ${previous.runId} → ${currentRunId??'当前轮'}：最弱工况覆盖率 ${(beforeWorst.coverageRate*100).toFixed(1)}% → ${(afterWorst.coverageRate*100).toFixed(1)}%，设备数 ${beforePlan.devices?.length??'—'} → ${devices.length}，成本 ${beforePlan.cost??'—'} → ${plan.cost??'—'}。`;
    if(afterWorst.coverageRate>=beforeWorst.coverageRate-1e-12){invalidEvidence=true;break;}
    for(const device of applicable){
     const priorDevice=beforePlan.devices?.find(item=>item.id===device.id&&item.type===device.type&&item.presetId===device.presetId);if(!priorDevice)continue;
     const before=contribution(beforePlan,device.id,afterWorst.condition),after=contribution(plan,device.id,afterWorst.condition);
     if(!finiteContribution(before)||!finiteContribution(after)||after.coveredSamples>=before.coveredSamples)continue;
     matched.push(device);evidence[device.id]=`组合工况最弱项 ${afterWorst.condition}：同设备实际覆盖采样 ${before.coveredSamples} → ${after.coveredSamples}（减少 ${before.coveredSamples-after.coveredSamples}）；与方案最弱覆盖率下降共同核验。`;
    }
    if(!matched.length)missingEvidence=true;
    break;
   }
  }
  const deviceIds=uniqueIds(matched).filter(id=>applicableIds.includes(id));
  if(!status){
   if(deviceIds.length)status='已匹配';
   else if(['R02','R03','R04','R09'].includes(rule.id)&&!previous)status='缺少对照运行';
   else if(!triggered)status='本轮未触发';
   else if(!applicableIds.length)status='无适用设备';
   else if(invalidEvidence)status='未复现规则结果';
   else status=missingEvidence?(['R02','R03','R04','R09'].includes(rule.id)?'缺少对照证据':'缺少设备证据'):'本轮未形成实际关联';
  }
  if(deviceIds.length&&missingEvidence)basis+=' 其余适用设备未形成有效关联，未计入关联数。';
  const comparisonRunId=controlled(previous)?previous.runId:null;
  return {rule,deviceIds,applicableIds,basis,status,evidence:Object.fromEntries(deviceIds.map(id=>[id,evidence[id]??basis])),triggered,runId:currentRunId,comparisonRunId,caseRunIds:deviceIds.length?[...new Set([comparisonRunId,currentRunId].filter(Boolean))]:[]};
 });
}
