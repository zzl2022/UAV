import loadHighs from 'highs';
import runtimeURL from 'highs/runtime?url';
import {estimateFleetCoverage} from './fleet-capacity.js';
import {buildFleetSchedule} from './fleet-schedule.js';

self.onmessage=async({data})=>{
 try{
  const solver=await loadHighs({locateFile:()=>runtimeURL});
  if(data.type==='fleet-schedule')self.postMessage({type:'fleet-schedule-result',requestId:data.requestId,result:buildFleetSchedule(solver,data)});
  else self.postMessage({result:estimateFleetCoverage(solver,data)});
 }catch(error){self.postMessage({error:error.message,requestId:data.requestId??null});}
};
