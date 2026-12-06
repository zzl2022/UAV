// Validate the stored geometry itself. Some older custom records were automatically lifted.
export function recordedConflict(record,query){
 if(!record?.custom)return '';
 if(!query||['groundAt','surfaceAt','trace'].some(k=>typeof query[k]!=='function'))return '当前地图缺少校验所需的建筑或地形。';
 const route=record.routes?.[0];
 if(route?.blockedSegments>0)return '该历史轨迹包含相交航段。';
 if(route?.repairs>0&&!(route.kind==='custom'&&Array.isArray(route.nodes)&&route.nodes.some(node=>node?.automatic===true&&['auto-horizontal','auto-vertical'].includes(node.source))))return '该历史轨迹包含无自动绕行节点记录的抬升或修复。';
 // Legacy records may lack frame timestamps. Once a series carries time,
 // reject missing, negative or unordered timestamps rather than guessing.
 for(const [label,series] of [['采样点',route?.points],['记录帧',record.frames]]){
  if(!Array.isArray(series)||!series.length)return '缺少完整的自定义轨迹记录。';
  if(series.some(row=>!row||typeof row!=='object'))return '自定义轨迹的'+label+'记录不完整。';
  if(!series.some(row=>'time' in row))continue;
  for(let i=0;i<series.length;i++){
   const time=series[i]?.time;
   if(!Number.isFinite(time)||time<0||(i&&time<=series[i-1].time))return `第 ${i+1} 个${label}时间无效，相对时间须非负且严格递增。`;
  }
 }
 if(route?.nodes!==undefined){
  if(!Array.isArray(route.nodes)||route.nodes.length<2)return '历史记录缺少完整的三维节点。';
  let sampleIndex=0;
  const ids=new Set();
  for(const [index,node] of route.nodes.entries()){
   const label=`第 ${index+1} 个节点`;
   const validId=Number.isSafeInteger(node?.id)||(typeof node?.id==='string'&&node.id.trim().length>0);
   if(!validId||ids.has(node.id)||!Array.isArray(node.position)||node.position.length!==3||
      ![...node.position,node.timeS,node.groundM,node.aglM].every(Number.isFinite))return label+'的编号或三维记录无效。';
   ids.add(node.id);
   if(node.automatic&&(!['auto-horizontal','auto-vertical'].includes(node.source)||!Number.isFinite(node.clearanceM)||node.clearanceM<=0))return label+'的自动来源或安全净空记录无效。';
   if(node.timeS<0||(index&&node.timeS<=route.nodes[index-1].timeS))return label+'的相对时间无效。';
   const [x,y,z]=node.position,ground=query.groundAt(x,z);
   if(!Number.isFinite(ground)||Math.abs(ground-node.groundM)>.001||node.aglM<0||node.aglM>100||Math.abs(y-node.groundM-node.aglM)>.001)return label+'的地形或高度记录不一致。';
   while(sampleIndex<route.points.length&&route.points[sampleIndex].time<node.timeS)sampleIndex++;
   const sample=route.points[sampleIndex];
   if(sample?.time!==node.timeS||!Array.isArray(sample.position)||node.position.some((v,j)=>v!==sample.position[j]))return label+'与保存的采样时间或位置不一致。';
  }
  if(route.waypoints!==undefined){
   const users=route.nodes.filter(node=>node.source==='user');
   if(!Array.isArray(route.waypoints)||users.length!==route.waypoints.length)return '用户路点与三维节点数量或顺序不一致。';
   for(const [index,waypoint] of route.waypoints.entries()){
    const node=users[index];
    if(!Array.isArray(waypoint)||waypoint.length!==2||node.userIndex!==index+1||node.position[0]!==waypoint[0]||node.position[2]!==waypoint[1])return `第 ${index+1} 个用户路点顺序或坐标被改写。`;
    if(Array.isArray(route.waypointAglM)&&Math.abs(node.aglM-route.waypointAglM[index])>.001)return `第 ${index+1} 个用户路点高度被改写。`;
   }
  }
 }
 if(route?.speed!==undefined){
  if(!Number.isFinite(route.speed)||route.speed<=0)return '自定义轨迹速度无效。';
  let length=0;
  for(let i=1;i<route.points.length;i++){
   length+=Math.hypot(...route.points[i].position.map((value,index)=>value-route.points[i-1].position[index]));
   if(Math.abs(route.points[i].time-length/route.speed)>.001)return `第 ${i+1} 个采样点时间或速度不一致。`;
  }
  if(route.length!==undefined&&(!Number.isFinite(route.length)||Math.abs(route.length-length)>.001))return '自定义轨迹长度与采样记录不一致。';
  if(route.duration!==undefined&&(!Number.isFinite(route.duration)||Math.abs(route.duration-route.points.at(-1).time)>.001))return '自定义轨迹时长与采样记录不一致。';
 }
 const series=[route?.points?.map(p=>p.position),record.frames?.map(f=>f.targets?.[0]?.position)];
 for(const positions of series){
  if(!positions?.length)return '缺少完整的自定义轨迹记录。';
  for(let i=0;i<positions.length;i++){
   const end=positions[i],begin=i?positions[i-1]:end;
   if(!Array.isArray(end)||end.length!==3||!end.every(Number.isFinite))return '轨迹坐标不完整。';
   const steps=Math.max(1,Math.ceil(Math.hypot(end[0]-begin[0],end[2]-begin[2])/10));
   for(let j=i?1:0;j<=steps;j++){
    const t=j/steps,x=begin[0]+(end[0]-begin[0])*t,z=begin[2]+(end[2]-begin[2])*t;
    const y=begin[1]+(end[1]-begin[1])*t,ground=query.groundAt(x,z),surface=query.surfaceAt(x,z);
    if(!Number.isFinite(ground)||!Number.isFinite(surface))return '轨迹经过缺少地形或建筑数据的区域。';
    if(y-ground<-.001||y-ground>100.001)return `第 ${i||1} 段离地高度超出 0–100 米。`;
    if(surface>ground+.01&&y<=surface+.01)return `第 ${i||1} 段与建筑相交。`;
   }
   if(i){const hit=query.trace(begin,end);if(!hit||hit.blocked||hit.known===false)return `第 ${i} 段与模型相交或缺少地形。`;}
  }
 }
 return '';
}
