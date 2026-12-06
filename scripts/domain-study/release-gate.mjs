import {readFile,writeFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
import path from 'node:path';

export const BASELINES=Object.freeze(['economy','balanced','enhanced']);
const FIELDS=['cost','elapsedMs','prediction','coverage','error','auditPoints'];
const COMPARISONS=[
 {field:'cost',code:'COST',strict:true,label:'相对成本'},
 {field:'elapsedMs',code:'DURATION',strict:true,label:'生成耗时'},
 {field:'error',code:'PREDICTION_MAE',strict:true,label:'预测 MAE'},
 {field:'coverage',code:'AUDIT_COVERAGE',strict:false,label:'独立审计覆盖率'},
];
const mean=values=>values.reduce((sum,value)=>sum+value,0)/values.length;
const median=values=>[...values].sort((a,b)=>a-b)[Math.floor(values.length/2)];
const keyOf=row=>`${row.seed}:${row.repeat}`;
const unique=values=>new Set(values).size===values.length;

export function evaluateReleaseGate(benchmark,candidate=benchmark?.candidate){
 const failures=[],rows=benchmark?.rows,protocol=benchmark?.protocol;
 const fail=(code,message,details={})=>failures.push({code,message,...details});
 const candidateValid=typeof candidate==='string'&&candidate.length>0&&!BASELINES.includes(candidate);
 if(!candidateValid)fail('CANDIDATE_INVALID','必须指定一个不同于三基准的候选方法。',{candidate:candidate??null});
 if(!protocol||protocol.schema!=='domain-study-release-protocol/1')fail('PROTOCOL_MISSING','缺少可机读的 domain-study-release-protocol/1 实验协议。');
 const split=protocol?.split;
 if(!split)fail('DATA_SPLIT_MISSING','缺少训练、调参与留出数据的拆分清单。');
 else{
  for(const role of ['training','tuning','holdout'])if(!Array.isArray(split[role])||split[role].some(value=>typeof value!=='string'||!value)||!unique(split[role]))fail('DATA_SPLIT_INVALID',`${role} 拆分必须是无重复、非空字符串组成的数组。`,{role});
  if(Array.isArray(split.training)&&!split.training.length)fail('DATA_SPLIT_MISSING','训练数据清单为空。',{role:'training'});
  if(Array.isArray(split.holdout)&&!split.holdout.length)fail('DATA_SPLIT_MISSING','留出数据清单为空，不能以开发集代替留出验收。',{role:'holdout'});
  if(['training','tuning','holdout'].every(role=>Array.isArray(split[role])))for(const [left,right] of [['training','holdout'],['tuning','holdout'],['training','tuning']]){
   const overlap=split[left].filter(value=>split[right].includes(value));
   if(overlap.length)fail('DATA_LEAKAGE',`数据泄漏：${left} 与 ${right} 共用 ${overlap.join('、')}。`,{left,right,overlap});
  }
 }
 if(protocol?.holdoutLabelsUsedForTraining!==false||protocol?.holdoutLabelsUsedForTuning!==false||protocol?.auditLabelsUsedForSelection!==false)fail('DATA_LEAKAGE','协议必须明确留出标签未参与训练/调参，且审计标签未参与方案选择。');
 if(protocol?.audit?.independentGrid!==true||protocol?.audit?.selectedBeforeAudit!==true||protocol?.audit?.sameGridAcrossMethods!==true)fail('AUDIT_PROTOCOL_INVALID','独立审计必须使用独立网格、在选案后执行，并对所有方法保持相同网格。');
 if(protocol?.timing?.clock!=='performance.now'||protocol?.timing?.sharedBaselinePrecomputationExcluded!==true||protocol?.timing?.auditExcluded!==true||protocol?.timing?.rotatingOrder!==true||!Number.isInteger(protocol?.timing?.repeats)||protocol.timing.repeats<1)fail('TIMING_PROTOCOL_INVALID','计时协议必须独立测量各方法、排除共享预处理与审计，并采用轮换顺序及明确的重复次数。');

 const summary={},comparisons={};
 if(!candidateValid)return {schema:'domain-study-release-gate/1',candidate:candidate??null,released:false,summary,comparisons,failures};
 if(!Array.isArray(rows)||!rows.length){
  fail('ROWS_MISSING','没有可评估的原始逐次测量。');
  return {schema:'domain-study-release-gate/1',candidate:candidate??null,released:false,summary,comparisons,failures};
 }
 const methods=[...BASELINES,...(typeof candidate==='string'&&!BASELINES.includes(candidate)?[candidate]:[])];
 const groups=new Map(methods.map(method=>[method,rows.filter(row=>row?.method===method)]));
 const expectedSeeds=protocol?.holdoutSeeds;
 if(!Array.isArray(expectedSeeds)||!expectedSeeds.length||expectedSeeds.some(seed=>!Number.isInteger(seed))||!unique(expectedSeeds))fail('HOLDOUT_SEEDS_INVALID','holdoutSeeds 必须是一组非空且不重复的整数。');
 const repeats=protocol?.timing?.repeats;
 const referenceKeys=Array.isArray(expectedSeeds)&&Number.isInteger(repeats)?expectedSeeds.flatMap(seed=>Array.from({length:repeats},(_,repeat)=>`${seed}:${repeat}`)):[];
 for(const [method,group] of groups){
  if(!group.length){fail('METHOD_MISSING',`方法 ${method} 没有测量记录。`,{method});continue;}
  const keys=group.map(keyOf);
  if(!unique(keys))fail('DUPLICATE_MEASUREMENT',`方法 ${method} 存在重复的 seed/repeat 记录。`,{method});
  if(referenceKeys.length){
   for(const key of referenceKeys.filter(key=>!keys.includes(key)))fail('PAIRED_MEASUREMENT_MISSING',`方法 ${method} 缺少配对记录 ${key}。`,{method,key});
   for(const key of keys.filter(key=>!referenceKeys.includes(key)))fail('UNDECLARED_MEASUREMENT',`方法 ${method} 包含协议未声明的留出记录 ${key}。`,{method,key});
  }
  for(const [index,row] of group.entries()){
   if(row?.feasible!==true)fail('LEGALITY_FAILED',`方法 ${method} 的记录 ${keyOf(row)} 未通过预算、设备、几何或 EMC 合法性检查。`,{method,key:keyOf(row)});
   for(const field of FIELDS)if(!Number.isFinite(row?.[field]))fail('METRIC_MISSING_OR_NAN',`方法 ${method} 的记录 ${keyOf(row)} 缺少有限数值 ${field}。`,{method,key:keyOf(row),field});
   if(Number.isFinite(row?.cost)&&row.cost<0)fail('METRIC_OUT_OF_RANGE',`方法 ${method} 的相对成本不能为负。`,{method,key:keyOf(row),field:'cost'});
   if(Number.isFinite(row?.elapsedMs)&&row.elapsedMs<=0)fail('METRIC_OUT_OF_RANGE',`方法 ${method} 的生成耗时必须大于零。`,{method,key:keyOf(row),field:'elapsedMs'});
   for(const field of ['prediction','coverage'])if(Number.isFinite(row?.[field])&&(row[field]<0||row[field]>1))fail('METRIC_OUT_OF_RANGE',`方法 ${method} 的 ${field} 必须位于 [0,1]。`,{method,key:keyOf(row),field});
   if(!Number.isInteger(row?.auditPoints)||row.auditPoints<=0)fail('AUDIT_POINTS_INVALID',`方法 ${method} 的审计样本数必须为正整数。`,{method,key:keyOf(row)});
   if(Number.isFinite(row?.prediction)&&Number.isFinite(row?.coverage)&&Number.isFinite(row?.error)&&Math.abs(row.error-Math.abs(row.prediction-row.coverage))>1e-12)fail('MAE_INCONSISTENT',`方法 ${method} 的 error 不等于 |prediction - coverage|。`,{method,key:keyOf(row)});
  }
 }
 for(const key of referenceKeys){
  const paired=methods.map(method=>groups.get(method).find(row=>keyOf(row)===key)).filter(Boolean);
  if(paired.length>1&&paired.some(row=>row.auditPoints!==paired[0].auditPoints))fail('AUDIT_GRID_MISMATCH',`配对记录 ${key} 的审计样本数不一致。`,{key});
 }
 const usable=methods.every(method=>{
  const group=groups.get(method);
  return group.length===referenceKeys.length&&referenceKeys.length>0&&group.every(row=>row.feasible===true&&FIELDS.every(field=>Number.isFinite(row[field]))&&Number.isInteger(row.auditPoints)&&row.auditPoints>0);
 });
 if(usable&&Array.isArray(expectedSeeds)){
  for(const method of methods){
   const group=groups.get(method),stats={feasible:group.length,requested:group.length};
   for(const field of ['cost','elapsedMs','coverage','error'])stats[field]=mean(expectedSeeds.map(seed=>median(group.filter(row=>row.seed===seed).map(row=>row[field]))));
   summary[method]=stats;
  }
  for(const baseline of BASELINES){
   const result={passed:true,metrics:{}};
   for(const {field,code,strict,label} of COMPARISONS){
    const candidateValue=summary[candidate][field],baselineValue=summary[baseline][field];
    const passed=strict?candidateValue<baselineValue:candidateValue>=baselineValue;
    const relation=candidateValue===baselineValue?'tie':candidateValue<baselineValue?'lower':'higher';
    result.metrics[field]={candidate:candidateValue,baseline:baselineValue,relation,passed};
    if(!passed){
     result.passed=false;
     const reason=relation==='tie'?(strict?'持平不属于严格改进':'覆盖率持平'):(strict?'未严格低于基准':'低于基准');
     fail(strict?`${code}_NOT_STRICTLY_LOWER`:`${code}_REGRESSED`,`${label}相对 ${baseline} ${reason}。`,{baseline,field,candidate:candidateValue,baselineValue,relation});
    }
   }
   for(const seed of expectedSeeds){
    const candidateCoverage=median(groups.get(candidate).filter(row=>row.seed===seed).map(row=>row.coverage));
    const baselineCoverage=median(groups.get(baseline).filter(row=>row.seed===seed).map(row=>row.coverage));
    if(candidateCoverage<baselineCoverage){
     result.passed=false;
     fail('AUDIT_COVERAGE_REGRESSED_BY_SEED',`留出布局 ${seed} 的独立审计覆盖率低于 ${baseline}。`,{baseline,seed,candidate:candidateCoverage,baselineValue:baselineCoverage});
    }
   }
   comparisons[baseline]=result;
  }
 }
 return {schema:'domain-study-release-gate/1',candidate:candidate??null,released:failures.length===0&&Object.values(comparisons).length===3&&Object.values(comparisons).every(result=>result.passed),summary,comparisons,failures};
}

async function main(){
 const args=process.argv.slice(2),option=name=>{const index=args.indexOf(name);return index>=0?args[index+1]:undefined;};
 const input=option('--input')??'artifacts/domain-study/confirmation.json';
 const benchmark=JSON.parse(await readFile(input,'utf8'));
 const candidate=option('--candidate')??benchmark.candidate??benchmark.candidates?.[0];
 const result=evaluateReleaseGate(benchmark,candidate);
 const output=option('--output')??`artifacts/domain-study/release-gate-${candidate??'unknown'}.json`;
 await writeFile(output,JSON.stringify({...result,input:path.normalize(input),trainingSeed:benchmark.protocol?.trainingSeed??null,modelSha256:benchmark.protocol?.modelSha256??null,hardware:benchmark.hardware,node:benchmark.node},null,2));
 console.log(JSON.stringify({candidate:result.candidate,released:result.released,failures:result.failures,output},null,2));
 if(!result.released)process.exitCode=1;
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href)await main();
