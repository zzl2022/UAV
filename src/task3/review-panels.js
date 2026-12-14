import {matchDeploymentRules} from './rule-matches.js';
import {matchDisplayRules} from './display-rules.js';
import {PRESETS,TYPES} from '../sensors/presets.js';
import {historicalEvidence} from './rule-evidence.js';
import {currentRuleRecords} from './rule-records.js';

function append(parent,tag,text){
 const node=document.createElement(tag);node.textContent=text;parent.append(node);return node;
}

const compactNames={
 'radio-tdoa':'X1B 无线电设备','radio-mini':'迷你型无线电设备','radio-x1c':'X1C 无线电设备',
 'radio-passive':'无源探测设备','optical-nvt':'951 双光谱光电','acoustic-cry':'8500 声学相机',
};
function modelLabel(preset,custom){
 if(custom&&custom!==preset?.name)return custom;
 return compactNames[preset?.id]??preset?.name??'型号未记录';
}

export function archivedDevices(review){
 const found=new Map();
 for(const entry of review.entries){
  if(entry.result!=='support')continue;
  for(const row of entry.rows){
   for(const id of row?.deviceIds??[]){
    if(typeof id!=='string'||!id.trim())continue;
    const preset=PRESETS.find(p=>('-'+id+'-').includes('-'+p.id+'-'));
    // Only merge identical records within a map and run. Test samples are not deployments.
    const key=JSON.stringify([entry.mapId,row.optimizationRunId,id]);
    found.set(key,{id,name:modelLabel(preset),location:entry.name});
   }
  }
 }
 return [...found.values()];
}

export function matchedDevices(record,plan,buildings,models){
 if(!plan)return [];
 const matches=new Set(record.deviceIds);
 return plan.devices.flatMap((device,i)=>{
  if(!matches.has(device.id))return [];
  const site=plan.sites?.[i]??device.deployment;
  const mobile=device.mobileRepair?.platform==='police-car'||site?.deployment==='police-car';
  const location=mobile?'警车（移动）':buildings.get(site?.buildingId)||site?.buildingName||
   (site?.buildingId!=null?(site.mountKind==='repair'?'未命名建筑':site.name||'未命名建筑'):
    site?.mountKind==='ground'?'地面':site?.name||'位置未记录');
  const preset=PRESETS.find(p=>p.id===device.presetId);
  const model=modelLabel(preset,models.get(device.presetId)??device.name??TYPES[device.type]);
  return [{id:device.id,name:'设备 '+(i+1)+' · '+model,location}];
 });
}

function deviceRows(container,rows,locationHeading,empty){
 if(!rows.length){append(container,'p',empty).className='hint';return;}
 const table=append(container,'table','');table.className='task3-table rule-device-table';
 const header=table.createTHead().insertRow();
 for(const title of ['设备名称',locationHeading])append(header,'th',title).scope='col';
 const body=table.createTBody();
 for(const item of rows){
  const tr=body.insertRow();tr.dataset.deviceId=item.id;
  tr.insertCell().textContent=item.name;tr.insertCell().textContent=item.location;
 }
}

export function renderRuleBook(pane,book,report,plan,previous,run=null,buildings=null){
 const expanded=new Set([...pane.querySelectorAll('.task3-rule details[open]')].map(el=>el.closest('section').dataset.ruleId));
 pane.replaceChildren();
 append(pane,'h3','通用规则');
 const rules=book.displayRules??book.acceptedRules;
 let historyNotice='生成方案后可查看本轮匹配的设备。';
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
 const buildingNames=new Map((buildings??[]).filter(item=>item?.id!=null).map(item=>[item.id,item.name]));
 const models=new Map(report?.equipment?.map(item=>[item.id,item.name]));
 if(view?.ambiguous)append(pane,'p','存在重复设备编号，已排除无法核对的记录。');
 for(const [index,record] of (view?.records??rows).entries()){
  const {rule,status='待推演'}=record;
  const section=append(pane,'section','');section.className='task3-rule';
  section.dataset.ruleStatus=status;section.dataset.ruleId=rule.id;
  append(section,'h4','规则 '+(index+1)+' · '+rule.condition);
  append(section,'p',rule.conclusion);
  const historical=archivedDevices(historicalEvidence(book,rule));
  const details=append(section,'details','');details.className='rule-history';
  append(details,'summary','历史匹配的设备（'+historical.length+'）');
  const reveal=()=>{
   if(!details.open||details.childElementCount>1)return;
   deviceRows(details,historical,'所属地图','支持该规则的历史记录中没有可核对的单台设备。');
  };
  details.ontoggle=reveal;
  if(expanded.has(rule.id)){details.open=true;reveal();}
  const current=matchedDevices(record,view?plan:null,buildingNames,models);
  const group=append(section,'div','');group.className='rule-current';
  append(group,'strong','本轮匹配的设备（'+current.length+'）');
  deviceRows(group,current,'布设建筑',view?(status==='已匹配'?'无可核对的设备。':status):historyNotice);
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
