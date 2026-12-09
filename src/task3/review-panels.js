import {matchDeploymentRules} from './rule-matches.js';
import {matchDisplayRules} from './display-rules.js';
import {createDeviceDisplayMap} from './device-display.js';

function append(parent,tag,text){
 const node=document.createElement(tag);node.textContent=text;parent.append(node);return node;
}

export function renderRuleBook(pane,book,report,plan,previous,run=null,buildings=null){
 pane.replaceChildren();
 append(pane,'h3','通用规则');
 append(pane,'p',`${book.independentMaps} 张地图 · ${book.optimizationRuns} 次推演 · 更新于 ${book.createdAt.slice(0,10)}`);
 const rules=book.displayRules??book.acceptedRules;
 if(report?.plans.length>1){
  const label=append(pane,'label','查看本轮方案'),select=document.createElement('select');label.append(select);
  for(const p of report.plans)select.add(new Option(p.name,p.id,false,p.id===plan.id));
  select.onchange=()=>renderRuleBook(pane,book,report,report.plans.find(p=>p.id===select.value),previous,run,buildings);
 }
 const rows=report&&plan
  ?(book.displayRules?matchDisplayRules(rules,report,plan,run,buildings):matchDeploymentRules(rules,report,plan,previous,run))
  :rules.map(rule=>({rule,deviceIds:[]}));
 const uniqueDevices=new Map((plan?.devices??[]).filter(d=>d?.id).map(d=>[d.id,d]));
 const names=createDeviceDisplayMap([...uniqueDevices.values()]);
 append(pane,'p',plan?`当前方案：${plan.name} · ${uniqueDevices.size} 台有编号设备 · ${rows.filter(r=>r.applicableIds?.length).length} 条规则有适用设备 · ${rows.filter(r=>r.status==='已匹配').length} 条已匹配真实设备`:'完成当前参数的部署推演后，此处显示对应设备。');
 for(const {rule,deviceIds,applicableIds=[],basis,status='待推演',evidence={},runId=null,caseRunIds=[]} of rows){
  const section=document.createElement('section');section.className='task3-rule';section.dataset.ruleStatus=status;pane.append(section);
  append(section,'h4',`${rule.id} · ${rule.condition}`);
  append(section,'p',rule.conclusion);
  append(section,'p',report?(caseRunIds.length?`本轮状态：${status} · 案例 runId：${caseRunIds.join(' → ')}`:`本轮状态：${status} · 本轮 runId：${runId??'未记录'} · 未形成匹配案例`):'本轮状态：待推演 · 案例 runId：未生成');
  const records=rule.perMapEvidence??[];
  const columns=document.createElement('div');columns.className='rule-evidence-columns';section.append(columns);
  const details=document.createElement('details');columns.append(details);
  const history=document.createElement('details');columns.append(history);
  append(history,'summary',`历史仿真记录（${records.length}）`);
  if(records.length){
   const list=document.createElement('ul');history.append(list);
   for(const record of records){
    const result=record.eligible===false?'不适用':record.pass===true?'通过':record.pass===false?'未通过':'未记录结论';
    const item=append(list,'li',`${record.mapId} · ${result} · ${record.optimizationRunId??'缺少运行编号'}`);
    if(record.source)append(item,'small',` 来源：${record.deviceSource??record.source}`);
    if(record.testedPresets?.length)append(item,'small',' 核验型号：'+record.testedPresets.join('、'));
    if(record.testedSites?.length)append(item,'small',` 试验点位与型号（${record.testedSites.length} 组）：${record.testedSites.join('、')}`);
    const historical=Array.isArray(record.deviceIds)?new Set(record.deviceIds.filter(Boolean)):null;
    append(item,'small',historical?.size?`　${record.deviceEvidence??"归档设备"}（${historical.size} 台）：${[...historical].join("、")}`:'　未记录逐台设备 ID');
   }
  }else append(history,'p','规则库未收录历史仿真记录。');
  if(!report){append(details,'summary','本轮待推演');continue;}
  append(details,'summary',deviceIds.length?`已匹配 · 关联设备（${deviceIds.length}）`:status+' · 查看依据');
  append(details,'p',basis??'本轮未记录匹配依据。');
  const applicable=document.createElement('details');section.append(applicable);
  append(applicable,'summary',`按设备类型和配置适用（${applicableIds.length} 台）`);
  append(applicable,'p',applicableIds.length?applicableIds.map(id=>names.details(id).displayName+' · '+id).join('、'):'当前方案中没有该规则涉及的设备类型或型号。');
  if(deviceIds.length){
   const list=document.createElement('ul');details.append(list);
   for(const id of deviceIds){const d=names.details(id);append(list,'li',`${d.displayName} · ${d.modelName} · ${id} · ${evidence[id]??basis??'未记录逐设备依据'}`);}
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
