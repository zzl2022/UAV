// Closed, de-identified trips use the site's existing local metre coordinates.
export function readFleetHistory(data, site, now=Date.now()){
 if(data?.schema!=='fleet-history/1'||data.site!==site||data.deidentified!==true||!Array.isArray(data.shifts))
  throw Error('需要与当前地图匹配的脱敏历史班次文件。');
 const time=value=>typeof value==='string'&&/(?:Z|[+-]\d\d:\d\d)$/.test(value)?Date.parse(value):NaN;
 return data.shifts.map((shift,i)=>{
  const start=time(shift.start),end=time(shift.end);
  if(!shift.vehicle||![start,end].every(Number.isFinite)||end<=start||end>=now)
   throw Error(`第 ${i+1} 个班次缺少车辆代号或有效的历史起止时间。`);
  if(!Array.isArray(shift.segments))throw Error('历史定位需按连续记录分段，缺失时使用空数组。');
  let previous=-Infinity;
  const segments=shift.segments.map(segment=>{
   if(!Array.isArray(segment)||!segment.length)throw Error('定位段为空。');
   return segment.map(row=>{
    const t=time(row.time);
    if(!Number.isFinite(t)||t<start||t>end||t<=previous||!Array.isArray(row.position)||row.position.length!==3||!row.position.every(Number.isFinite))
     throw Error('定位点的时间、顺序或三维坐标无效。');
    previous=t;return {t,position:row.position,label:String(row.label??'')};
   });
  });
  return {vehicle:String(shift.vehicle),start,end,segments};
 }).sort((a,b)=>a.start-b.start);
}

export function fleetAt(shift,time){
 for(const segment of shift.segments){
  if(time<segment[0].t||time>segment.at(-1).t)continue;
  let left=0,right=segment.length;
  while(left+1<right){const mid=Math.floor((left+right)/2);if(segment[mid].t<=time)left=mid;else right=mid;}
  const a=segment[left],b=segment[left+1],fraction=b?(time-a.t)/(b.t-a.t):0;
  return {segment,left,label:a.label,position:b?a.position.map((v,i)=>v+(b.position[i]-v)*fraction):a.position};
 }
 return null;
}
