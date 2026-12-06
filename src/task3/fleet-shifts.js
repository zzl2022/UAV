// Stationary relief: the vehicle stays on duty across a crew change. This
// workload estimate does not need site coordinates or assumed travel times.
export function planCrewShifts({start,serviceHours,maxShiftHours,used,available}){
 if(!/^([01]\d|2[0-3]):[0-5]\d$/.test(start))throw Error('请输入有效的接班时间。');
 if(![serviceHours,maxShiftHours].every(n=>Number.isInteger(n)&&n>=1&&n<=24))throw Error('服务时长和每班上限应为 1 至 24 的整小时数。');
 if(!Number.isSafeInteger(available)||!Number.isSafeInteger(used)||used<0||available<used)throw Error('排班车辆数量无效。');
 const [h,m]=start.split(':').map(Number),begin=h*60+m,duration=serviceHours*60;
 const count=used?Math.ceil(serviceHours/maxShiftHours):0,shifts=[];
 for(let i=0;i<count;i++){
  // Spread the last short shift across the day, to within one minute.
  shifts.push({begin:begin+Math.floor(i*duration/count),end:begin+Math.floor((i+1)*duration/count)});
 }
 return {shifts,crewShifts:used*count,reserve:available-used};
}

export function shiftClock(minute){
 const time=minute%1440;
 return (minute>=1440?'次日 ':'')+String(Math.floor(time/60)).padStart(2,'0')+':'+String(time%60).padStart(2,'0');
}
