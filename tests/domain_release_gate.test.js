import test from 'node:test';
import assert from 'node:assert/strict';
import {evaluateReleaseGate,BASELINES} from '../scripts/domain-study/release-gate.mjs';

function benchmark(){
 const holdoutSeeds=[501,502],rows=[];
 const values={
  economy:{cost:90,elapsedMs:70,coverage:.90,error:.03},
  balanced:{cost:100,elapsedMs:80,coverage:.91,error:.025},
  enhanced:{cost:110,elapsedMs:90,coverage:.92,error:.02},
  calibrated:{cost:80,elapsedMs:60,coverage:.93,error:.01},
 };
 for(const seed of holdoutSeeds)for(let repeat=0;repeat<3;repeat++)for(const [method,value] of Object.entries(values))rows.push({
  method,seed,repeat,feasible:true,...value,elapsedMs:value.elapsedMs+repeat,prediction:value.coverage+value.error,auditPoints:140,
 });
 return {candidate:'calibrated',holdoutSeeds,rows,protocol:{
  schema:'domain-study-release-protocol/1',
  split:{training:['archive:train'],tuning:['synthetic:101'],holdout:holdoutSeeds.map(seed=>`synthetic:${seed}`)},
  holdoutSeeds,holdoutLabelsUsedForTraining:false,holdoutLabelsUsedForTuning:false,auditLabelsUsedForSelection:false,
  audit:{independentGrid:true,selectedBeforeAudit:true,sameGridAcrossMethods:true},
  timing:{clock:'performance.now',sharedBaselinePrecomputationExcluded:true,auditExcluded:true,rotatingOrder:true,repeats:3},
 }};
}
const codes=result=>new Set(result.failures.map(failure=>failure.code));

test('release gate: 只有成本、耗时、MAE 均严格低于三基准且覆盖与合法性通过才发布',()=>{
 const result=evaluateReleaseGate(benchmark());
 assert.equal(result.released,true,JSON.stringify(result.failures));
 assert.deepEqual(Object.keys(result.comparisons),BASELINES);
 assert.ok(Object.values(result.comparisons).every(comparison=>comparison.passed));
 assert.equal(result.summary.calibrated.elapsedMs,61);
});

test('release gate: 三项严格改进中的任一持平或变差均给出具体失败原因',()=>{
 for(const [field,code] of [['cost','COST_NOT_STRICTLY_LOWER'],['elapsedMs','DURATION_NOT_STRICTLY_LOWER'],['error','PREDICTION_MAE_NOT_STRICTLY_LOWER']]){
  const input=benchmark();
  for(const row of input.rows)if(row.method==='calibrated'){
   const baseline=input.rows.find(other=>other.method==='balanced'&&other.seed===row.seed&&other.repeat===row.repeat)[field];
   row[field]=baseline;
   if(field==='error')row.prediction=row.coverage+row.error;
  }
  const result=evaluateReleaseGate(input);
  assert.equal(result.released,false);assert.ok(codes(result).has(code));assert.equal(result.comparisons.balanced.metrics[field].relation,'tie');
 }
});

test('release gate: 审计覆盖下降、逐布局下降或非法结果均否决发布',()=>{
 const dropped=benchmark();
 for(const row of dropped.rows)if(row.method==='calibrated'){row.coverage=.89;row.prediction=row.coverage+row.error;}
 const result=evaluateReleaseGate(dropped);
 assert.equal(result.released,false);assert.ok(codes(result).has('AUDIT_COVERAGE_REGRESSED'));assert.ok(codes(result).has('AUDIT_COVERAGE_REGRESSED_BY_SEED'));
 const illegal=benchmark();illegal.rows.find(row=>row.method==='calibrated').feasible=false;
 const illegalResult=evaluateReleaseGate(illegal);assert.equal(illegalResult.released,false);assert.ok(codes(illegalResult).has('LEGALITY_FAILED'));assert.deepEqual(illegalResult.comparisons,{});
});

test('release gate: 缺值、NaN、错误 MAE 和缺失配对均失败且不会被当成零',()=>{
 for(const value of [undefined,NaN]){
  const input=benchmark();input.rows.find(row=>row.method==='calibrated').cost=value;
  const result=evaluateReleaseGate(input);assert.equal(result.released,false);assert.ok(codes(result).has('METRIC_MISSING_OR_NAN'));
 }
 const inconsistent=benchmark();inconsistent.rows.find(row=>row.method==='calibrated').error=.5;
 assert.ok(codes(evaluateReleaseGate(inconsistent)).has('MAE_INCONSISTENT'));
 const missing=benchmark();missing.rows.splice(missing.rows.findIndex(row=>row.method==='calibrated'),1);
 const result=evaluateReleaseGate(missing);assert.equal(result.released,false);assert.ok(codes(result).has('PAIRED_MEASUREMENT_MISSING'));
});

test('release gate: 训练/调参与留出相交或标签使用声明不清均按数据泄漏否决',()=>{
 const overlap=benchmark();overlap.protocol.split.tuning.push(overlap.protocol.split.holdout[0]);
 const overlapResult=evaluateReleaseGate(overlap);assert.equal(overlapResult.released,false);assert.ok(codes(overlapResult).has('DATA_LEAKAGE'));
 const labels=benchmark();labels.protocol.auditLabelsUsedForSelection=true;
 assert.ok(codes(evaluateReleaseGate(labels)).has('DATA_LEAKAGE'));
 const missing=benchmark();delete missing.protocol.split;
 const result=evaluateReleaseGate(missing);assert.equal(result.released,false);assert.ok(codes(result).has('DATA_SPLIT_MISSING'));
});

test('release gate: 缺原始记录、协议或合法候选名称时稳定失败而非抛异常',()=>{
 for(const input of [{},{...benchmark(),rows:[]},{...benchmark(),protocol:null}]){
  const result=evaluateReleaseGate(input,'calibrated');assert.equal(result.released,false);assert.ok(result.failures.length>0);
 }
 const result=evaluateReleaseGate(benchmark(),'balanced');assert.equal(result.released,false);assert.ok(codes(result).has('CANDIDATE_INVALID'));
});
