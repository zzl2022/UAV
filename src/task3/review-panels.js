import {matchDeploymentRules} from './rule-matches.js';
import {matchDisplayRules} from './display-rules.js';
import {createDeviceDisplayMap} from './device-display.js';
import {historicalEvidence} from './rule-evidence.js';
import {currentRuleRecords} from './rule-records.js';

function append(parent,tag,text){
 const node=document.createElement(tag);node.textContent=text;parent.append(node);return node;
}

const historyLabels={support:'支持',disagree:'结果不同',excluded:'不适用',unknown:'记录不全'};
function renderHistory(history,review){
 append(history,'summary','逐图记录（'+review.entries.length+'）');
 if(review.note)append(history,'p',review.note);
 if(!review.entries.length){append(history,'p','没有可查看的历史记录。');return;}
 const list=document.createElement('ul');history.append(list);
 for(const {name,result,rows} of review.entries){
  const item=append(list,'li',name+' · '+historyLabels[result]);
  rows.forEach((row,i)=>{
   const prefix=rows.length>1?(review.references[i]?.id??'来源未记录')+' · ':'';
   if(!row){append(item,'small',prefix+'记录缺失或重复');return;}
   const sample=Number.isInteger(row.samples)?row.samples+' 个样本 · ':'';
   append(item,'small',prefix+sample+'归档编号 '+(row.optimizationRunId||'未记录'));
   if(row.source||row.deviceIds?.length||row.testedPresets?.length||row.testedSites?.length){
    const trace=append(item,'details','');append(trace,'summary','查看原始记录');
    if(row.source)append(trace,'small','来源 '+(row.deviceSource??row.source));
    if(row.testedPresets?.length)append(trace,'small','核验型号 '+row.testedPresets.join('、'));
    if(row.testedSites?.length)append(trace,'small','试验点位与型号（'+row.testedSites.length+' 组）'+row.testedSites.join('、'));
    const deviceIds=[...new Set((row.deviceIds??[]).filter(Boolean))];
    if(deviceIds.length)append(trace,'small',(row.deviceEvidence??'归档设备')+'（'+deviceIds.length+' 台）'+deviceIds.join('、'));
   }
  });
 }
}

export function renderRuleBook(pane,book,report,plan,previous,run=null,buildings=null){
 pane.replaceChildren();
 append(pane,'h3','通用规则');
 const intro=append(pane,'div','');intro.className='rule-study';
 const figures=[[book.independentMaps,'张地图'],[book.configurationCountPerMap,'组配置 / 图'],[book.optimizationRuns,'次推演'],[book.planCount,'套方案']];
 const totals=append(intro,'div','');totals.className='rule-totals';
 for(const [value,unit] of figures){
  if(!Number.isInteger(value))continue;
  const item=append(totals,'span','');append(item,'strong',String(value));append(item,'span',unit);
 }
 append(intro,'p','同一轮生成的多套方案只算一次推演。结论是否普遍，要看换张地图后结果是否一致。');
 const dates=[];
 if(book.createdAt)dates.push('推演归档 '+String(book.createdAt).slice(0,10));
 if(book.displayRules&&book.displayRuleGeneration?.generatedAt)dates.push('规则整理 '+String(book.displayRuleGeneration.generatedAt).slice(0,10));
 if(dates.length)append(intro,'small',dates.join(' · '));
 const rules=book.displayRules??book.acceptedRules;
 let historyNotice='当前显示历史结果。完成推演后，可对照本轮方案。';
 if(report){
  const selected=report.plans?.filter(p=>p.id===plan?.id)??[];
  if(selected.length!==1||run?.runId&&report.runId&&run.runId!==report.runId){
   historyNotice='方案或轮次无法核对，当前只显示历史结果。';
   report=null;plan=null;
  }else plan=selected[0];
 }
 if(report?.plans.length>1){
  const label=append(pane,'label','查看本轮方案'),select=document.createElement('select');label.append(select);
  for(const p of report.plans)select.add(new Option(p.name,p.id,false,p.id===plan.id));
  select.onchange=()=>renderRuleBook(pane,book,report,report.plans.find(p=>p.id===select.value),previous,run,buildings);
 }
 const rows=report&&plan
  ?(book.displayRules?matchDisplayRules(rules,report,plan,run,buildings):matchDeploymentRules(rules,report,plan,previous,run))
  :rules.map(rule=>({rule,deviceIds:[]}));
 const view=report?currentRuleRecords(rows,plan,run?.runId??report.runId??null):null;
 const names=createDeviceDisplayMap(view?.devices??[]);
 if(view){
  const summary=append(pane,'div','');summary.className='rule-record-summary';
  append(summary,'strong',`${plan.name}共 ${view.devices.length} 台设备，${view.linkedRules} 条规则有本轮关联。`);
  append(summary,'p',`其中 ${view.individualRules} 条有单台说明，共涉及 ${view.individualDevices} 台设备。同一台只计一次。`);
  append(summary,'small','适用名单只说明检查范围。各条按记录分别统计，可能重叠，也可能为空。');
  if(view.ambiguous)append(summary,'p',`有 ${view.ambiguous} 个设备编号重复，相关记录暂不计入关联。`);
 }else append(pane,'p',historyNotice);
 for(const {rule,deviceIds,individualIds=[],applicableIds=[],basis,status='待推演',evidence={},runId=null,caseRunIds=[]} of view?.records??rows){
  const section=document.createElement('section');section.className='task3-rule';section.dataset.ruleStatus=status;pane.append(section);
  append(section,'h4',`${rule.id} · ${rule.condition}`);
  const review=historicalEvidence(book,rule);
  const line=append(section,'div','');line.className='rule-study-result';
  line.dataset.mixed=String(review.counts.disagree>0);
  append(line,'strong',review.label);
  append(line,'span',review.summary);
  append(section,'p',rule.conclusion);
  if(report)append(section,'p',caseRunIds.length?`本轮状态：${status} · 案例 runId：${caseRunIds.join(' → ')}`:`本轮状态：${status} · 本轮 runId：${runId??'未记录'} · 未形成匹配案例`);
  const columns=document.createElement('div');columns.className='rule-evidence-columns';section.append(columns);
  const details=document.createElement('details');columns.append(details);
  const history=document.createElement('details');columns.append(history);
  renderHistory(history,review);
  if(!report){append(details,'summary','如何理解这组数据');append(details,'p','一张图只计一次。缺少适用样本的地图单列，既不算支持，也不算反例。');continue;}
  append(details,'summary',deviceIds.length?`关联设备（${deviceIds.length}） · 有单台说明 ${individualIds.length} 台`:status+' · 查看依据');
  append(details,'p',basis??'本轮未记录匹配依据。');
  const applicable=document.createElement('details');section.append(applicable);
  append(applicable,'summary',`按设备类型和配置适用（${applicableIds.length} 台） · 仅列检查范围`);
  append(applicable,'p',applicableIds.length?applicableIds.map(id=>names.details(id).displayName+' · '+id).join('、'):'没有可核对的适用设备记录。');
  if(deviceIds.length){
   const list=document.createElement('ul');details.append(list);
   const individual=new Set(individualIds);
   for(const id of deviceIds){const d=names.details(id);append(list,'li',`${d.displayName} · ${d.modelName} · ${id} · ${individual.has(id)?evidence[id]:'无单台说明，仅列入关联名单'}`);}
  }else append(details,'p','本轮关联设备为 0；此状态不构成已验证案例。');
 }
}

export function renderEmcReview(box,emc,kinds,display){
 const initial=emc.remediation?.before?.conflicts??[],severe=[...initial,...emc.conflicts].filter(c=>c.severity==='fail');
 append(box,'h4','严重问题与处置');
 if(!severe.length)append(box,'p','本次部署过程未发现严重问题。');
 for(const kind of new Set(severe.map(c=>c.kind))){
  const before=initial.filter(c=>c.severity==='fail'&&c.kind===kind),after=emc.conflicts.filter(c=>c.severity==='fail'&&c.kind===kind);
  append(box,'p',`${kinds[kind]??kind} · 初检 ${before.length} 项，当前 ${after.length} 项。处置建议：${[...new Set([...before,...after].map(c=>c.recommendation))].join('；')}。`);
 }
 const review=emc.remediation?.warningReview;
 if(!review)return;
 append(box,'h4','提示修复前后对比');
 append(box,'p',`提示 ${review.before.counts.warning} → ${review.after.counts.warning} 项，严重 ${review.before.counts.fail} → ${review.after.counts.fail} 项。`);
 if(review.actions.length){
  const table=document.createElement('table');table.className='task3-table';box.append(table);
  const header=table.createTHead().insertRow();for(const heading of ['调整设备','调整前','调整后'])append(header,'th',heading);
  const body=table.createTBody();
  for(const a of review.actions){
   const tr=body.insertRow(),retune=a.action==='retune';
   append(tr,'td',display.nameOf(a.replacementDeviceId??a.deviceId));
   for(const state of [a.before,a.after])append(tr,'td',retune?`${state.frequencyGHz} GHz`:`${state.siteId} · ${state.position.map(x=>x.toFixed(1)).join(', ')} m`);
  }
 }
 if(review.reason)append(box,'p',review.reason);
}
