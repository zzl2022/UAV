import {scenarios} from '../planning/optimizer.js';

// 页面展示用 9 条规则的单次推演匹配。
// R1–R3 为补充 252 轮历史数据得到的描述性详细规则；R4–R9 为原跨图规则的合并摘要。

const uniqueIds=devices=>[...new Set(devices.map(device=>device?.id).filter(id=>typeof id==='string'&&id))];
const realDevices=plan=>{
 const byId=new Map();
 for(const device of plan?.devices??[])if(typeof device?.id==='string'&&device.id&&!byId.has(device.id))byId.set(device.id,device);
 return [...byId.values()];
};
const finite=value=>typeof value==='number'&&Number.isFinite(value);
const contribution=(plan,id,condition)=>plan?.coverageContributions?.[id]?.find(row=>row.condition===condition);
const finiteContribution=row=>row&&Number.isSafeInteger(row.coveredSamples)&&row.coveredSamples>=0;
const metricMap=plan=>{
 const rows=(plan?.metrics??[]).filter(row=>typeof row.condition==='string'&&finite(row.coverageRate));
 return rows.length?new Map(rows.map(row=>[row.condition,row])):null;
};
const worstMetric=plan=>{
 const metrics=metricMap(plan);if(!metrics)return null;
 return [...metrics.values()].sort((a,b)=>a.coverageRate-b.coverageRate||a.condition.localeCompare(b.condition))[0];
};
const nominalPoints=(report,planId)=>{
 const rows=report?.blindspots?.[planId]??[];
 const nominal=rows.find(row=>row.conditionId==='nominal')??rows[0];
 return nominal?.points??[];
};
const heightMap=buildings=>{
 const entries=buildings instanceof Map?buildings:new Map((buildings??[]).map(building=>[building?.id,building?.height]));
 return entries;
};
const horizontal=(a,b)=>Math.hypot(a[0]-b[0],a[2]-b[2]);
const near=(point,device,radiusM)=>horizontal(point.position??point,device.position)<=radiusM;
const p80=values=>{
 const sorted=[...values].filter(finite).sort((a,b)=>a-b);
 return sorted.length?sorted[Math.min(sorted.length-1,Math.floor(.8*sorted.length))]:null;
};
const mean=values=>values.length?values.reduce((sum,value)=>sum+value,0)/values.length:null;
const radioTypes=new Set(['radio']);
const sensorTypes=new Set(['radar','optical','acoustic']);
const R2_LOW_AGL_M=20,R2_MID_AGL_M=45,R2_MID_TOLERANCE_M=5;
const C01_FIELD_LABELS={maxDevices:'设备上限',budget:'预算',installationHeightM:'架设高度'};

function radioBandExample(plan,device){
 return (plan?.linkExamples?.[device.id]??[]).find(row=>
  row?.reasons?.includes('目标信号不在接收频段')&&row.marginDb===null);
}

function capacityCases(report,plan,device){
 const source=report?.threatsByPlan?.[plan?.id]??(plan?.id===report?.recommendedId?report?.threats:null)??{};
 const cases=[];
 for(const [scenarioKey,scenario] of Object.entries(source)){
  for(const [frameIndex,frame] of (scenario?.frames??[]).entries()){
   if(!Array.isArray(frame?.targets))continue;
   const targets=new Set(),overflow=new Set();
   for(const [index,target] of frame.targets.entries()){
    if((target?.detectedBy??[]).some(node=>node.id===device.id))targets.add(target.id??index);
   }
   for(const entry of frame.overflow??[])if(entry.deviceId===device.id)overflow.add(entry.targetId);
   const capacity=device.parameters?.capacity;
   if(targets.size&&(overflow.size||(finite(capacity)&&targets.size>capacity))){
    cases.push({scenarioKey,frameIndex,time:frame.time,visible:targets.size,
     capacity:finite(capacity)?capacity:null,overflow:overflow.size});
   }
  }
 }
 return cases;
}

function c01Missing(rule,report){
 const settings=report?.settings??{},missing=[];
 for(const key of Object.keys(rule?.trigger?.resourceChanges??{}))if(settings[key]===undefined)missing.push(C01_FIELD_LABELS[key]??key);
 return missing;
}

function c01Matches(rule,report){
 const trigger=rule?.trigger??{};
 const environment=report?.environment??{},target=report?.target??{},settings=report?.settings??{};
 const equal=(a,b)=>finite(a)&&finite(b)?Math.abs(a-b)<=1e-9:a===b;
 for(const [key,value] of Object.entries(trigger.environment??{}))if(!equal(environment[key],value))return false;
 for(const [key,value] of Object.entries(trigger.target??{}))if(!equal(target[key],value))return false;
 for(const [key,[,to]] of Object.entries(trigger.resourceChanges??{}))if(!equal(settings[key],to))return false;
 return true;
}

function result(rule,{matched=[],applicable=[],basis='',status='',evidence={},triggered=false,runId=null}){
 const deviceIds=uniqueIds(matched).filter(id=>uniqueIds(applicable).includes(id));
 const finalStatus=status||(deviceIds.length?'已匹配':triggered?'本轮未形成实际关联':'本轮未触发');
 const values=Object.fromEntries(deviceIds.map(id=>[id,evidence[id]??basis]));
 return {rule,deviceIds,applicableIds:uniqueIds(applicable),basis,status:finalStatus,evidence:values,
  triggered,runId,comparisonRunId:null,caseRunIds:deviceIds.length&&runId?[runId]:[]};
}

function matchGap(rule,report,plan,devices,buildings,runId){
 const points=nominalPoints(report,plan.id);
 const gaps=points.filter(point=>point.category==='gap'&&finite(point.cause?.gapWidthM));
 const applicable=devices.filter(device=>sensorTypes.has(device.type));
 if(!gaps.length)return result(rule,{applicable,basis:'当前工况没有楼栋夹缝类盲点。',runId});
 const heights=heightMap(buildings);
 if(!heights.size)return result(rule,{applicable,basis:'当前场景没有可用的建筑高度数据，无法核算间距/高差。',status:'缺少建筑高度证据',runId});
 const qualifying=gaps.filter(point=>{
  const ids=point.cause?.buildingIds??[];
  if(ids.length<2)return false;
  const values=ids.slice(0,2).map(id=>heights.get(id)).filter(finite);
  return values.length>=2&&point.cause.gapWidthM<=55&&Math.abs(values[0]-values[1])>=15;
 });
 if(!qualifying.length)return result(rule,{applicable,basis:'夹缝盲点未达到55米/15米的详细规则阈值。',runId});
 const matched=[],evidence={};
 for(const device of applicable){
  const point=qualifying.find(item=>near(item,device,300));
  if(!point)continue;
  const values=(point.cause.buildingIds??[]).slice(0,2).map(id=>heights.get(id)).filter(finite);
  matched.push(device);
  evidence[device.id]=`夹缝宽 ${point.cause.gapWidthM.toFixed(1)} 米、两侧高差 ${Math.abs(values[0]-values[1]).toFixed(1)} 米；设备距盲点 ${horizontal(point.position,device.position).toFixed(1)} 米。`;
 }
 return result(rule,{matched,applicable,basis:'按当前nominal工况夹缝盲点的间距、建筑高差和设备距离匹配。',evidence,triggered:true,runId});
}

function matchLowAltitude(rule,report,plan,devices,run,runId){
 const points=nominalPoints(report,plan.id);
 const low=points.filter(point=>finite(point.agl)&&point.agl<=20);
 const radars=devices.filter(device=>device.type==='radar');
 const distances=[];
 for(const point of low){
  if(!Array.isArray(point.position)||!radars.length)continue;
  distances.push(Math.min(...radars.map(radar=>horizontal(point.position,radar.position))));
 }
 const perHeight=(run?.rulesInput?.perHeightBlind??[]).filter(row=>finite(row?.height));
 // R2 的阈值来自 20 米低空层与 45 米中层的历史统计，不能拿任意两层冒充。
 const lowRow=perHeight.filter(row=>row.height<=R2_LOW_AGL_M).sort((a,b)=>b.height-a.height)[0]??null;
 const midRow=perHeight.filter(row=>Math.abs(row.height-R2_MID_AGL_M)<=R2_MID_TOLERANCE_M)
  .sort((a,b)=>Math.abs(a.height-R2_MID_AGL_M)-Math.abs(b.height-R2_MID_AGL_M))[0]??null;
 let ratio=null;
 if(lowRow?.validGridCells&&midRow?.validGridCells&&midRow.blindGridCells>0){
  ratio=(lowRow.blindGridCells/lowRow.validGridCells)/(midRow.blindGridCells/midRow.validGridCells);
 }
 const missingLayers=!lowRow||!midRow;
 const heightsText=perHeight.length?[...new Set(perHeight.map(row=>row.height))].sort((a,b)=>a-b).map(value=>`${value}米`).join('/'):'未记录';
 const layerText=`${lowRow?`${lowRow.height}米`:'未记录'}/${midRow?`${midRow.height}米`:'未记录'}`;
 const distance=p80(distances);
 const triggered=(ratio!==null&&ratio>=2.7)||(distance!==null&&distance>=632);
 const applicable=devices.filter(device=>sensorTypes.has(device.type));
 if(!triggered){
  if(missingLayers)return result(rule,{applicable,status:'缺少20/45米采样层',runId,
   basis:`当前采样高度为 ${heightsText}，不含≤20米低空层与45米中层，无法按R2历史口径复核；不会用其他高度层替代。`});
  return result(rule,{applicable,basis:'当前低空层盲区率比和低空盲点到雷达距离均未达到规则阈值。',runId});
 }
 const matched=[],evidence={};
 for(const device of devices.filter(item=>item.type==='radar')){
  matched.push(device);
  evidence[device.id]=`低空/中层盲区率比 ${ratio===null?'未记录':ratio.toFixed(2)}（实际层 ${layerText}）；低空盲点到最近雷达P80 ${distance===null?'未记录':distance.toFixed(1)} 米。`;
 }
 for(const device of applicable.filter(item=>item.type==='optical'||item.type==='acoustic')){
  const point=low.find(item=>near(item,device,500));
  if(!point)continue;
  matched.push(device);
  evidence[device.id]=`距低空盲点 ${horizontal(point.position,device.position).toFixed(1)} 米；低空/中层盲区率比 ${ratio===null?'未记录':ratio.toFixed(2)}（实际层 ${layerText}）。`;
 }
 return result(rule,{matched,applicable,basis:`按 ${layerText} 分层盲区率、低空盲点到雷达距离和低空通道设备位置匹配。`,evidence,triggered:true,runId});
}

function matchShadow(rule,report,plan,devices,runId){
 const points=nominalPoints(report,plan.id);
 const shadows=points.filter(point=>point.category==='shadow'&&finite(point.cause?.blockerDistanceM)&&point.cause.blockerDistanceM<=80);
 const applicable=devices.filter(device=>sensorTypes.has(device.type));
 if(!shadows.length)return result(rule,{applicable,basis:'当前工况没有遮挡距离不超过80米的建筑背面阴影盲点。',runId});
 const matched=[],evidence={};
 for(const device of applicable){
  const point=shadows.find(item=>near(item,device,300));
  if(!point)continue;
  matched.push(device);
  evidence[device.id]=`遮挡建筑距盲点 ${point.cause.blockerDistanceM.toFixed(1)} 米；设备距盲点 ${horizontal(point.position,device.position).toFixed(1)} 米。`;
 }
 return result(rule,{matched,applicable,basis:'按当前nominal工况阴影盲点的遮挡距离和设备位置匹配。',evidence,triggered:true,runId});
}

function matchRadioLink(rule,report,plan,devices,runId){
 const conditions=scenarios(report.environment??{});
 const silent=conditions.find(condition=>condition.target.emitting===false);
 const nominal=conditions[0];
 const applicable=devices;
 if(!silent)return result(rule,{applicable,basis:'当前结果没有无线电静默工况。',runId});
 const matched=[],evidence={};
 for(const device of devices){
  const band=radioBandExample(plan,device);
  const before=contribution(plan,device.id,nominal.id);
  const after=contribution(plan,device.id,silent.id);
  if(device.type==='radio'&&finiteContribution(before)&&finiteContribution(after)&&before.coveredSamples>0&&after.coveredSamples===0){
   matched.push(device);evidence[device.id]=`${nominal.name}覆盖 ${before.coveredSamples} 个采样，${silent.name}降为 0。`;
  }else if(device.type!=='radio'&&finiteContribution(after)&&after.coveredSamples>0){
   matched.push(device);evidence[device.id]=`${silent.name}仍覆盖 ${after.coveredSamples} 个采样。`;
  }else if(band){
   matched.push(device);evidence[device.id]=`${band.condition} / ${band.sampleId??`采样索引 ${band.sampleIndex}`} 实判目标信号不在接收频段。`;
  }
 }
 return result(rule,{matched,applicable,basis:'按静默工况逐设备覆盖贡献和频段实判匹配。',evidence,triggered:true,runId});
}

function matchLinkMargin(rule,report,plan,devices,runId){
 const rcs=report.target?.rcs,emNoise=report.environment?.emNoiseDb;
 const triggered=(finite(rcs)&&rcs<=0.001)||(finite(emNoise)&&emNoise>=15);
 const applicable=devices.filter(device=>device.type==='radar'||device.type==='radio');
 if(!triggered)return result(rule,{applicable,basis:'当前目标RCS和电磁底噪均未达到规则阈值。',runId});
 const matched=[],evidence={};
 for(const device of applicable){
  const rows=plan.linkExamples?.[device.id]??[];
  const row=rows.find(item=>finite(item.marginDb));
  if(!row)continue;
  matched.push(device);
  evidence[device.id]=`${row.condition} / ${row.sampleId??`采样索引 ${row.sampleIndex}`} 当前链路裕量 ${row.marginDb.toFixed(3)} dB；RCS ${finite(rcs)?rcs:'未记录'} m²，底噪 ${finite(emNoise)?emNoise:'未记录'} dB。`;
 }
 return result(rule,{matched,applicable,basis:'按当前目标RCS、电磁底噪和链路裕量匹配；不宣称历史成对下降。',evidence,triggered:true,runId});
}

function matchAcousticNoise(rule,report,plan,devices,runId){
 const traffic=report.environment?.trafficDb;
 const triggered=finite(traffic)&&traffic>=70;
 const applicable=devices.filter(device=>device.type==='acoustic');
 if(!triggered)return result(rule,{applicable,basis:'当前交通背景声未达到70 dB SPL。',runId});
 const matched=[],evidence={};
 for(const device of applicable){
  const row=(plan.linkExamples?.[device.id]??[]).find(item=>finite(item.marginDb));
  if(!row)continue;
  matched.push(device);
  evidence[device.id]=`${row.condition} / ${row.sampleId??`采样索引 ${row.sampleIndex}`} 当前声学链路裕量 ${row.marginDb.toFixed(3)} dB；交通声 ${traffic} dB。`;
 }
 return result(rule,{matched,applicable,basis:'按当前交通背景声和声学链路裕量匹配。',evidence,triggered:true,runId});
}

function matchCapacity(rule,report,plan,devices,runId){
 const applicable=devices.filter(device=>radioTypes.has(device.type));
 if(plan.derivation)return result(rule,{applicable,basis:'移动补盲派生方案不得复用固定方案旧威胁帧。',status:'缺少派生方案真实帧',runId});
 const source=report.threatsByPlan?.[plan.id]??(plan.id===report.recommendedId?report.threats:null)??{};
 if(!Object.values(source).some(scenario=>Array.isArray(scenario?.frames)&&scenario.frames.length)){
  return result(rule,{applicable,basis:'当前方案没有可用于并发核对的逐帧威胁记录。',status:'缺少真实帧',runId});
 }
 const matched=[],evidence={};
 for(const device of applicable){
  const caseRecord=capacityCases(report,plan,device)[0];
  if(!caseRecord)continue;
  matched.push(device);
  evidence[device.id]=`${caseRecord.scenarioKey} 第 ${caseRecord.frameIndex+1} 帧：${caseRecord.visible} 条不同目标有效链路，容量 ${caseRecord.capacity??'未记录'}，同帧溢出 ${caseRecord.overflow}。`;
 }
 return result(rule,{matched,applicable,basis:'按同一真实帧逐设备合并 detectedBy 与 overflow 的不同目标 ID。',evidence,triggered:true,runId});
}

function exclusionRecordMatches(record,device,site){
 return record?.checked===true&&record.blocked===false&&
  Array.isArray(record.position)&&Array.isArray(device.position)&&
  record.position.length===device.position.length&&record.position.every((value,index)=>value===device.position[index])&&
  (site?.id===undefined||record.siteId===site.id)&&(record.buildingId??null)===(site?.buildingId??null);
}

function matchHardConstraints(rule,report,plan,devices,runId){
 const exclusions=report.settings?.buildingExclusions?.buildingIds??[];
 const policy=plan.optimizationTrace?.policy??{};
 const maxDevices=plan.maxDevices??policy.maxDevices??report.settings?.maxDevices;
 const budget=plan.budget??policy.budget??report.settings?.budget;
 const typeLimits=policy.typeLimits??report.settings?.typeLimits??{};
 const limitedTypes=Object.entries(typeLimits).filter(([,limit])=>finite(limit));
 const triggered=exclusions.length>0||finite(maxDevices)||finite(budget)||limitedTypes.length>0;
 const derivedIds=new Set(plan.derivation?.addedDeviceIds??plan.derivation?.selected?.map(row=>row.deviceId)??[]);
 const applicable=devices.filter(device=>!device.mobileRepair&&!derivedIds.has(device.id));
 if(!triggered)return result(rule,{applicable,basis:'当前没有禁部署清单或资源上限。',runId});
 if(limitedTypes.length||finite(maxDevices)||finite(budget)){
  const counts={};for(const device of applicable)counts[device.type]=(counts[device.type]??0)+1;
  const violations=[];
  if(finite(maxDevices)&&applicable.length>maxDevices)violations.push(`设备 ${applicable.length}/${maxDevices}`);
  if(finite(budget)&&finite(plan.cost)&&plan.cost>budget+1e-9)violations.push(`成本 ${plan.cost}/${budget}`);
  for(const [type,limit] of limitedTypes)if((counts[type]??0)>limit)violations.push(`${type} ${counts[type]??0}/${limit}`);
  if(violations.length)return result(rule,{applicable,basis:violations.join('；'),status:'固定资源复核未通过',runId});
 }
 const audit=plan.exclusionEvidence,auditIds=audit?.buildingIds??[];
 const sameSet=!exclusions.length||(exclusions.length===auditIds.length&&exclusions.every(id=>auditIds.includes(id)));
 if(exclusions.length&&!sameSet)return result(rule,{applicable,basis:'禁部署清单已变化，不能沿用旧验收快照。',status:'缺少设备证据',runId});
 const matched=[],evidence={};
 for(const device of applicable){
  const index=devices.indexOf(device),site=plan.sites?.[index];
  if(exclusions.length){
   const record=audit?.devices?.[device.id];
   if(!exclusionRecordMatches(record,device,site))continue;
  }
  matched.push(device);
  evidence[device.id]=exclusions.length
   ?`最终坐标、站点 ${site?.id??'未记录'} 与禁部署索引验收一致。`
   :`固定资源台账：设备 ${applicable.length}${finite(maxDevices)?`/${maxDevices}`:''}，成本 ${finite(plan.cost)?plan.cost:'未记录'}${finite(budget)?`/${budget}`:''}。`;
 }
 return result(rule,{matched,applicable,basis:exclusions.length?'按逐设备禁部署索引与最终坐标验收。':'按固定设备数量、成本和分类上限复核。',evidence,triggered:true,runId});
}

function matchCombined(rule,report,plan,devices,runId){
 const missing=c01Missing(rule,report);
 if(missing.length)return result(rule,{applicable:devices,basis:`当前设置缺少${missing.join('、')}，无法按C01组合工况匹配。`,status:'缺少C01设置',runId});
 if(!c01Matches(rule,report))return result(rule,{applicable:devices,basis:'当前输入未同时满足C01组合条件。',runId});
 const worst=worstMetric(plan);
 if(!worst)return result(rule,{applicable:devices,basis:'当前报告缺少可比较的工况覆盖指标。',status:'缺少设备证据',runId});
 const matched=[],evidence={};
 for(const device of devices){
  const row=contribution(plan,device.id,worst.condition);
  if(!finiteContribution(row))continue;
  matched.push(device);
  evidence[device.id]=`最弱工况 ${worst.condition}：当前覆盖 ${row.coveredSamples} 个采样；无历史基线时不宣称下降幅度。`;
 }
 return result(rule,{matched,applicable:devices,basis:`当前为C01组合工况；最弱工况 ${worst.condition} 覆盖 ${(worst.coverageRate*100).toFixed(1)}%，仅列当前证据。`,evidence,triggered:true,runId});
}

export function matchDisplayRules(rules,report,plan,run=null,buildings=null){
 const devices=realDevices(plan),runId=typeof run?.runId==='string'?run.runId:(typeof report?.runId==='string'?report.runId:null);
 return rules.map(rule=>{
  switch(rule.id){
   case 'R1':return matchGap(rule,report,plan,devices,buildings,runId);
   case 'R2':return matchLowAltitude(rule,report,plan,devices,run,runId);
   case 'R3':return matchShadow(rule,report,plan,devices,runId);
   case 'R4':return matchRadioLink(rule,report,plan,devices,runId);
   case 'R5':return matchLinkMargin(rule,report,plan,devices,runId);
   case 'R6':return matchAcousticNoise(rule,report,plan,devices,runId);
   case 'R7':return matchCapacity(rule,report,plan,devices,runId);
   case 'R8':return matchHardConstraints(rule,report,plan,devices,runId);
   case 'R9':return matchCombined(rule,report,plan,devices,runId);
   default:return result(rule,{applicable:devices,basis:'未知展示规则编号。',status:'本轮未触发',runId});
  }
 });
}
