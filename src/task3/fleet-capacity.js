// A group contains originally blind samples with the same visibility signature
// across jointly checked stationary vehicles. No coordinates are needed here.
function solveFleetModel(solver,lines,cars,limit){
 const solution=solver.solve(lines.join('\n'),{time_limit:5,mip_rel_gap:0,mip_abs_gap:0});
 const optimal=solution.Status==='Optimal';
 if(!optimal&&solution.Status!=='Time limit reached')throw Error('车辆资源模型求解失败：'+solution.Status);
 const values=cars.map(name=>solution.Columns?.[name]?.Primal);
 const integral=values.every(v=>Number.isFinite(v)&&Math.min(Math.abs(v),Math.abs(v-1))<1e-6);
 const indices=new Set();
 if(integral)values.forEach((v,i)=>{if(v>.5)indices.add(i);});
 if(optimal&&(!integral||indices.size>limit))throw Error('求解器返回的车辆数与限额不一致。');
 return {optimal,indices:integral&&indices.size<=limit?indices:null};
}

export function estimateFleetCoverage(solver,{available,totalCars,groups,beforeBlindCount}){
 if(!Number.isSafeInteger(available)||available<0||!Number.isSafeInteger(totalCars)||totalCars<0)throw Error('警车数量必须是非负整数。');
 if(!Array.isArray(groups)||groups.some(g=>!Number.isSafeInteger(g?.count)||g.count<=0||!Array.isArray(g.cars)||
  g.cars.some(i=>!Number.isSafeInteger(i)||i<0||i>=totalCars)||new Set(g.cars).size!==g.cars.length))throw Error('驻点覆盖矩阵无效，请重新核算。');
 const valid=groups.filter(g=>g.cars.length);
 const total=groups.reduce((sum,g)=>sum+g.count,0),reachable=valid.reduce((sum,g)=>sum+g.count,0);
 if(beforeBlindCount!==undefined&&beforeBlindCount!==total)throw Error('覆盖矩阵缺少初始采样盲点，请重新核算。');
 const cars=Array.from({length:totalCars},(_,i)=>'v'+i);
 const targetCars=g=>g.cars.map(i=>cars[i]);
 const coverageOf=indices=>valid.reduce((sum,g)=>sum+(g.cars.some(i=>indices.has(i))?g.count:0),0);
 // Minimize fleet size at the coverage ceiling. An unserved group remains
 // in the denominator and cannot make a partial result appear complete.
 let ceilingSelection=new Set(),minimumProven=false;
 for(const group of valid)for(const i of group.cars)ceilingSelection.add(i);
 if(!reachable){minimumProven=true;}
 else{
  const min=solveFleetModel(solver,['Minimize',' fleet: '+cars.join(' + '),'Subject To',
   ...valid.map((g,i)=>' g'+i+': '+targetCars(g).join(' + ')+' >= 1'),
   'Binary',...cars,'End'],cars,totalCars);
  if(min.indices&&coverageOf(min.indices)===reachable){ceilingSelection=min.indices;minimumProven=min.optimal;}
  else if(min.optimal)throw Error('最少车辆解未达到可覆盖采样点总数。');
 }
 const ceilingCars=ceilingSelection.size,result={total,reachable,ceilingCars,minimumProven};
 const finish=(selection,optimal)=>{
  const selectedVehicleIndices=[...selection].sort((a,b)=>a-b);
  return {...result,selectedVehicleIndices,covered:coverageOf(selection),used:selectedVehicleIndices.length,optimal};
 };
 if(!available||!reachable)return finish(new Set(),true);
 if(available>=ceilingCars)return finish(ceilingSelection,true);
 const limit=Math.min(available,totalCars);
 // One additional covered sample outweighs every possible vehicle saving.
 const score=valid.map((g,i)=>(limit+1)*g.count+' y'+i).join(' + ')+' - '+cars.join(' - ');
 const max=solveFleetModel(solver,['Maximize',' score: '+score,'Subject To',
  ' fleet: '+cars.join(' + ')+' <= '+limit,
  ...valid.map((g,i)=>' g'+i+': y'+i+' - '+targetCars(g).join(' - ')+' <= 0'),
  'Binary',...cars,...valid.map((_,i)=>'y'+i),'End'],cars,limit);
 let chosen=max.indices??new Set(),covered=coverageOf(chosen);
 if(!max.optimal&&!max.indices){
  // A time limit may leave no incumbent. Build and check a feasible subset
  // before reporting a lower bound. Do not derive coverage from the LP bound.
  const greedy=new Set();let pending=valid;
  while(greedy.size<limit&&pending.length){
   const gains=new Float64Array(totalCars);
   for(const g of pending)for(const i of g.cars)gains[i]+=g.count;
   let best=0;
   for(let i=1;i<gains.length;i++)if(gains[i]>gains[best])best=i;
   greedy.add(best);pending=pending.filter(g=>!g.cars.includes(best));
  }
  const gain=coverageOf(greedy);
  if(gain>covered||(gain===covered&&greedy.size<chosen.size)){chosen=greedy;covered=gain;}
 }
 // A smaller bounded solution can also improve the reference upper bound.
 if(covered===reachable){
  result.ceilingCars=Math.min(ceilingCars,chosen.size);
  if(max.optimal)result.minimumProven=true;
 }
 return finish(chosen,max.optimal||covered===reachable);
}
