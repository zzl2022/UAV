// 用法：node scripts/task3-performance-baseline.js [--repeats=7]
// 仅当前测量来自本进程；Task 1 / Task 9 历史事实按已执行代理记录转录，不生成伪原始日志。
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdir,readFile,writeFile} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {performance} from 'node:perf_hooks';
import {fileURLToPath} from 'node:url';
import {simulateThreat} from '../src/task3/threats.js';
import {createSyntheticTask3Fixture} from '../tests/fixtures/task3-baseline.js';

const ROOT=fileURLToPath(new URL('../',import.meta.url));
const OUTPUT=path.join(ROOT,'artifacts','task3','baseline','records.json');
const repeatArgument=process.argv.find(argument=>argument.startsWith('--repeats='));
const repeats=repeatArgument?Number(repeatArgument.split('=')[1]):7;
if(!Number.isInteger(repeats)||repeats<1||repeats>50)throw Error('--repeats 必须是 1–50 的整数');

const HISTORICAL={
 task1PreChange:{
  source:'historical-agent-record',
  provenance:'已执行代理记录，由 Task 11 实施委托转录；原始日志未提供，不补造执行时间、逐条输出或日志路径。',
  rawLogsAvailable:false,
  checks:[
   {name:'修改前 Node 完整单测',command:'npm test',status:'passed',passed:267,total:267},
   {name:'修改前构建',command:'npm run build',status:'passed'},
   {name:'修改前任务三相关后端测试',command:null,status:'passed',passed:39,total:39,scope:'历史代理报告的任务三相关 pytest 口径'},
   {name:'修改前自定义路线浏览器验证',command:null,status:'failed',failureReasons:['旧浏览器权限提示','8765 端口连接拒绝'],classification:'基线环境／启动失败，不记为算法回归'},
  ],
 },
 task9Optimization:{
  source:'historical-agent-record',
  provenance:'Task 9 已执行代理的历史实测摘要；原始逐次日志未提供。',
  rawLogsAvailable:false,
  queryTraceCalls:{before:1288,after:1024},
  threatTraceCalls:{before:528,after:264},
  durationMs:null,
  durationFinding:'历史实测没有稳定耗时改善证据；不补造逐次耗时，也不宣称耗时提升。',
 },
};

const fixture=createSyntheticTask3Fixture();
const devices=fixture.deviceSets.single.map(device=>({...device,id:'baseline:radio',parameters:{...device.parameters,capacity:1}}));
const routes=['a','b'].map(suffix=>({
 id:`baseline:route:${suffix}`,azimuthDeg:90,startDelayS:0,duration:4,
 points:[
  {position:[-100,100,0],time:0},
  {position:[0,100,0],time:2},
  {position:[100,100,0],time:4},
 ],
}));
const input={devices,routes,target:fixture.target,environment:fixture.environment,core:[0,0,0],interval:2,simultaneous:true};
const sha256=value=>createHash('sha256').update(JSON.stringify(value)).digest('hex');
const withoutPerformance=({performance:stats,...result})=>result;
const round=value=>Math.round(value*1000)/1000;
const median=values=>{
 const ordered=[...values].sort((a,b)=>a-b),middle=Math.floor(ordered.length/2);
 return ordered.length%2?ordered[middle]:(ordered[middle-1]+ordered[middle])/2;
};

async function measure(sharedTraceCacheEnabled){
 let traceCalls=0;
 const query={...fixture.query,trace(a,b){traceCalls++;return fixture.query.trace(a,b);}};
 const sharedTraceCache=sharedTraceCacheEnabled?new Map():null;
 const common={...input,query,sharedTraceCache};
 const results=[];
 const started=performance.now();
 for(let index=0;index<2;index++)results.push(await simulateThreat({...common,devices:structuredClone(devices)}));
 const durationMs=round(performance.now()-started);
 const reportedTraceCalls=results.reduce((sum,result)=>sum+result.performance.traceCalls,0);
 assert.equal(traceCalls,reportedTraceCalls,'performance.traceCalls 必须等于真实 query.trace 调用');
 if(sharedTraceCacheEnabled)assert.equal(sharedTraceCache.size,traceCalls,'共享缓存项数必须等于真实射线调用数');
 const comparable=results.map(withoutPerformance);
 assert.deepEqual(comparable[0],comparable[1],'相同输入的两次结果必须一致');
 return {
  comparable,
  measurement:{
   durationMs,traceCalls,reportedTraceCalls,
   routes:results.reduce((sum,result)=>sum+result.performance.routes,0),
   frames:results.reduce((sum,result)=>sum+result.performance.frames,0),
   traceRequests:results.reduce((sum,result)=>sum+result.performance.traceRequests,0),
   deviceTargetPairs:results.reduce((sum,result)=>sum+result.performance.deviceTargetPairs,0),
   evaluateCalls:results.reduce((sum,result)=>sum+result.performance.evaluateCalls,0),
   sharedCacheEntries:sharedTraceCache?.size??0,
   resultHashes:comparable.map(sha256),resultHash:sha256(comparable),
  },
 };
}

// 预热不计入记录；两种模式使用相同路线、设备、环境、目标和采样时序。
await measure(false);
await measure(true);
const rows={withoutShared:[],withShared:[]};
let expected=null;
for(let repeat=0;repeat<repeats;repeat++){
 const modes=repeat%2?['withShared','withoutShared']:['withoutShared','withShared'];
 for(const [order,mode] of modes.entries()){
  const {comparable,measurement}=await measure(mode==='withShared');
  if(expected===null)expected=comparable;
  const equivalent=JSON.stringify(comparable)===JSON.stringify(expected);
  assert.deepEqual(comparable,expected,'有无共享缓存的帧、检出、容量溢出和汇总必须完全一致');
  rows[mode].push({repeat:repeat+1,executionOrder:order+1,...measurement,equivalentToWithoutShared:equivalent});
 }
}

function summarize(group){
 const durations=group.map(row=>row.durationMs);
 return {
  repetitions:group.length,
  durationMs:{min:Math.min(...durations),median:round(median(durations)),mean:round(durations.reduce((a,b)=>a+b,0)/durations.length),max:Math.max(...durations)},
  traceCalls:group[0].traceCalls,routes:group[0].routes,frames:group[0].frames,
  resultHash:group[0].resultHash,allResultsEquivalent:group.every(row=>row.equivalentToWithoutShared),
 };
}
const summary={withoutShared:summarize(rows.withoutShared),withShared:summarize(rows.withShared)};
assert.equal(summary.withoutShared.resultHash,summary.withShared.resultHash);
assert.ok(summary.withShared.traceCalls<summary.withoutShared.traceCalls,'本夹具的第二次相同输入应命中共享缓存');
const pairedSharedFasterCount=rows.withShared.filter((row,index)=>row.durationMs<rows.withoutShared[index].durationMs).length;
const medianDurationDeltaMs=round(summary.withShared.durationMs.median-summary.withoutShared.durationMs.median);

let existing={};
try{existing=JSON.parse(await readFile(OUTPUT,'utf8'));}
catch(error){if(error.code!=='ENOENT')throw error;}
const records={
 ...existing,
 schemaVersion:'task3-baseline-records/1.0',
 task1PreChange:existing.task1PreChange??HISTORICAL.task1PreChange,
 task9Optimization:existing.task9Optimization??HISTORICAL.task9Optimization,
 currentPerformance:{
  source:'current-execution',
  generatedAt:new Date().toISOString(),
  command:`node scripts/task3-performance-baseline.js --repeats=${repeats}`,
  script:'scripts/task3-performance-baseline.js',
  environment:{
   nodeVersion:process.version,v8Version:process.versions.v8,
   platform:process.platform,architecture:process.arch,osRelease:os.release(),
   cpuModel:os.cpus()[0]?.model??'unknown',logicalCpuCount:os.cpus().length,
  },
  input:{
   fixture:'createSyntheticTask3Fixture',fixtureSource:'tests/fixtures/task3-baseline.js',
   inputSha256:sha256(input),devices:devices.length,routesPerSimulation:routes.length,
   pointsPerRoute:routes[0].points.length,simulationsPerModeAndRepetition:2,
   intervalSeconds:input.interval,simultaneous:input.simultaneous,repetitions:repeats,
   executionOrder:'两种模式逐轮交替先后执行；每轮每种模式均运行两次相同输入',
  },
  hash:{algorithm:'sha256',performanceFieldExcluded:true,scope:'两次 simulateThreat 的 routes、frames、perTarget、summary 等非 performance 结果'},
  measurements:rows,
  summary,
  comparison:{
   traceCallReduction:summary.withoutShared.traceCalls-summary.withShared.traceCalls,
   medianDurationDeltaMs,
   pairedSharedFasterCount,
   pairedRepetitions:repeats,
   resultEquivalent:true,
   timingConclusion:'耗时仅为当前机器、当前进程的重复观测；结合逐轮数据判断是否波动，不由此宣称跨环境稳定提升。',
  },
 },
};
await mkdir(path.dirname(OUTPUT),{recursive:true});
await writeFile(OUTPUT,JSON.stringify(records,null,2)+'\n','utf8');
console.log(JSON.stringify({output:path.relative(ROOT,OUTPUT),summary,comparison:records.currentPerformance.comparison},null,2));
