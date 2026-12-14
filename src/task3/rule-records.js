// Presentation only. The original result and the historical study stay unchanged.
const hasText=value=>typeof value==='string'&&value.trim().length>0;
const idsIn=(ids,allowed)=>[...new Set(Array.isArray(ids)?ids:[])].filter(id=>allowed.has(id));

export function currentRuleRecords(rows,plan,runId){
 const devices=new Map(),ambiguous=new Set();
 for(const device of plan.devices??[]){
  if(!hasText(device?.id))continue;
  if(devices.has(device.id))ambiguous.add(device.id);
  else devices.set(device.id,device);
 }
 const allowed=new Set([...devices.keys()].filter(id=>!ambiguous.has(id)));
 const records=rows.map(row=>{
  const applicableIds=idsIn(row.applicableIds,allowed);
  const cases=Array.isArray(row.caseRunIds)?row.caseRunIds:[];
  const stale=(row.planId!=null&&row.planId!==plan.id)||row.runId!==runId;
  const unlinked=row.status==='已匹配'&&(!hasText(runId)||cases.at(-1)!==runId);
  if(stale||unlinked){
   return {rule:row.rule,runId,status:'记录待核对',deviceIds:[],applicableIds:[],caseRunIds:[],
    basis:'找不到与本轮方案一致的记录，本条暂不计入统计。',individualIds:[]};
  }
  const deviceIds=row.status==='已匹配'?idsIn(row.deviceIds,new Set(applicableIds)):[];
  // The source may repeat one shared explanation under every ID.
  const individualIds=deviceIds.filter(id=>{
   const value=row.evidence?.[id];
   return hasText(value)&&value.trim()!==row.basis?.trim();
  });
  const status=row.status==='已匹配'&&!deviceIds.length?'记录待核对':row.status;
  return {...row,status,deviceIds,applicableIds,individualIds,caseRunIds:deviceIds.length?cases:[]};
 });
 return {devices:[...devices.values()],ambiguous:ambiguous.size,records,
  linkedRules:records.filter(r=>r.deviceIds.length).length,
  individualRules:records.filter(r=>r.individualIds.length).length,
  individualDevices:new Set(records.flatMap(r=>r.individualIds)).size};
}
