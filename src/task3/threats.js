// 任务三 · 三类威胁场景鲁棒性验证：径向入侵航路生成 + 逐帧推演。
// 检出判定完全复用 sensors/engine.js 的 evaluate 与 scene.js 的 query.trace，不伪造检出；
// 帧结构、快判/实判两级模式与 AlarmTracker 用法沿用 planning/flight.js。
import {evaluate} from '../sensors/engine.js';
import {emcCheck} from '../planning/optimizer.js';
import {interpolateRoute,AlarmTracker} from '../planning/flight.js';
import {DEFAULT_THREAT_CONFIGS,THREAT_CONFIG_LIMITS} from './constants.js';
const DEG=Math.PI/180,STEP=20,CLEARANCE=25;
const GEOMETRY_FAIL=['近距盲区','超出标称距离','超出方位视场','超出俯仰视场','目标无线电静默','目标信号不在接收频段'];

// 默认径向场景使用坡度包络。手绘轨迹单独校验，不移动用户的点。
function finalizeRoute(query,positions,speedMps,startDelayS){
 const slopeEnvelope=()=>{
  for(let i=1;i<positions.length;i++){const d=Math.hypot(positions[i][0]-positions[i-1][0],positions[i][2]-positions[i-1][2]);positions[i][1]=Math.max(positions[i][1],positions[i-1][1]-d/3);}
  for(let i=positions.length-2;i>=0;i--){const d=Math.hypot(positions[i][0]-positions[i+1][0],positions[i][2]-positions[i+1][2]);positions[i][1]=Math.max(positions[i][1],positions[i+1][1]-d/3);}
 };
 let repairs=0;slopeEnvelope();
 for(let pass=0;pass<3;pass++){let changed=false;
  for(let i=1;i<positions.length;i++){const r=query.trace(positions[i-1],positions[i]);if(r.blocked){const lift=Math.max(5,r.clearance+CLEARANCE);positions[i-1][1]+=lift;positions[i][1]+=lift;changed=true;repairs++;}}
  if(!changed)break;slopeEnvelope();
 }
 let blockedSegments=0;for(let i=1;i<positions.length;i++)if(query.trace(positions[i-1],positions[i]).blocked)blockedSegments++;
 let length=0;const points=positions.map((position,i)=>{if(i)length+=Math.hypot(...position.map((v,k)=>v-positions[i-1][k]));return {position,time:startDelayS+length/speedMps};});
 return {points,duration:points.at(-1).time,length,repairs,blockedSegments};
}

const LAUNCH_BUFFER_M=1000;
function distanceToBounds(x,z,bounds){
 return Math.hypot(Math.max(bounds.west-x,0,x-bounds.east),Math.max(bounds.south-z,0,z-bounds.north));
}
function rayExit(core,dx,dz,bounds){
 let edge=Infinity;
 if(dx>1e-9)edge=Math.min(edge,(bounds.east-core[0])/dx);if(dx<-1e-9)edge=Math.min(edge,(bounds.west-core[0])/dx);
 if(dz>1e-9)edge=Math.min(edge,(bounds.north-core[2])/dz);if(dz<-1e-9)edge=Math.min(edge,(bounds.south-core[2])/dz);
 return edge;
}
// 来向角为核心指向起点的方位角（北 0°，顺时针）；自动航线穿过核心至起点的对称位置。
export function buildRadialRoute(query,bounds,{azimuthDeg,aglM,speedMps,id,startDelayS=0}){
 const core=bounds.core,a=azimuthDeg*DEG,dx=Math.sin(a),dz=-Math.cos(a);
 const edge=rayExit(core,dx,dz,bounds);
 if(!Number.isFinite(edge)||edge<=0)throw Error('核心区不在 bounds 内，无法生成径向航路');
 // 按到矩形范围的最短水平距离求 1 km 外扩，斜向和非正方形范围也采用同一口径。
 const cornerRadius=Math.hypot(Math.max(Math.abs(bounds.west-core[0]),Math.abs(bounds.east-core[0])),Math.max(Math.abs(bounds.south-core[2]),Math.abs(bounds.north-core[2])));
 let low=edge,high=cornerRadius+LAUNCH_BUFFER_M;
 for(let i=0;i<60;i++){const middle=(low+high)/2;if(distanceToBounds(core[0]+dx*middle,core[2]+dz*middle,bounds)<LAUNCH_BUFFER_M)low=middle;else high=middle;}
 const requestedRadius=high,mapBounds=query.getDataBounds?.()?.dem;
 if(mapBounds&&(core[0]<mapBounds.west||core[0]>mapBounds.east||core[2]<mapBounds.south||core[2]>mapBounds.north))throw Error('核心目标不在有效地图范围内，无法生成自动航线');
 const startRadius=Math.min(requestedRadius,mapBounds?rayExit(core,dx,dz,mapBounds):Infinity);
 const endRadius=Math.min(startRadius,mapBounds?rayExit(core,-dx,-dz,mapBounds):Infinity);
 const positions=[];let skipped=0;
 const append=radius=>{
  const x=core[0]+dx*radius,z=core[2]+dz*radius,ground=query.groundAt(x,z);
  if(!Number.isFinite(ground)){skipped++;return;}
  const surface=query.surfaceAt(x,z);
  positions.push([x,Math.max(ground+aglM,(surface??ground)+CLEARANCE),z]);
 };
 // 分成入场、离场两段采样，保证核心点本身也在航线上；地图不足时仅截断越界部分。
 const incoming=Math.max(1,Math.ceil(startRadius/STEP)),outgoing=Math.max(1,Math.ceil(endRadius/STEP));
 for(let i=0;i<incoming;i++)append(startRadius*(1-i/incoming));
 append(0);
 for(let i=1;i<=outgoing;i++)if(endRadius>0)append(-endRadius*i/outgoing);
 if(positions.length<2)throw Error(`径向航路 ${id} 全段无有效地形点（跳过 ${skipped} 点）`);
 return {id,azimuthDeg,...finalizeRoute(query,positions,speedMps,startDelayS),speed:speedMps,aglM,startDelayS,skipped,launch:{requestedBufferM:LAUNCH_BUFFER_M,actualBufferM:distanceToBounds(positions[0][0],positions[0][2],bounds),clippedByMap:startRadius<requestedRadius-1e-6,startRadiusM:startRadius,endRadiusM:endRadius},notes:'按来向角直线穿越核心至对称位置；起点距部署范围 1000 m，起终点受有效地图边界限制；高程取 max(地面+agl, 表面+25)，坡度包络 ±1/3，建筑阻挡抬升；不是真实导航方案。'};
}

// 自定义路线采用有限网格：先找同一高度剖面上的水平绕行，再允许在 0–100 m AGL 内爬升/下降。
const CUSTOM_GRID=20,CUSTOM_DETOUR=240,CUSTOM_CLEARANCE=1,CUSTOM_MAX_STATES=120000;
const customDistance=(a,b)=>Math.hypot(...a.map((value,index)=>value-b[index]));
function customPositionConflict(query,position,clearance=CUSTOM_CLEARANCE){
 const [x,y,z]=position,ground=query.groundAt(x,z),surface=query.surfaceAt(x,z);
 if(!Number.isFinite(ground))return '缺少有效地形高程';
 if(!Number.isFinite(surface))return '缺少有效表面高程';
 if(y-ground<-.001||y-ground>100.001)return '离地高度超出 0–100 米';
 if(surface>ground+.01&&y<surface+clearance-.001)return '与建筑相交或安全净空不足';
 return '';
}
function customSegmentConflict(query,a,b){
 const steps=Math.max(1,Math.ceil(customDistance(a,b)/(STEP/2)));
 for(let i=0;i<=steps;i++){
  const t=i/steps,position=a.map((value,index)=>value+(b[index]-value)*t),conflict=customPositionConflict(query,position);
  if(conflict)return conflict;
 }
 const hit=query.trace(a,b);
 return !hit||hit.blocked||hit.known===false?'与地图模型相交或缺少地形':'';
}
function customAxis(a,b){
 const low=Math.min(a,b)-CUSTOM_DETOUR,high=Math.max(a,b)+CUSTOM_DETOUR,values=[low,a,b,high];
 for(let value=Math.ceil(low/CUSTOM_GRID)*CUSTOM_GRID;value<high;value+=CUSTOM_GRID)values.push(value);
 return values.sort((x,y)=>x-y).filter((value,index,array)=>!index||value!==array[index-1]);
}
function customGridSearch(query,start,end,startAgl,endAgl,vertical,segmentIndex){
 const xs=customAxis(start[0],end[0]),zs=customAxis(start[2],end[2]);
 const levels=vertical?[...Array.from({length:11},(_,index)=>index*10),startAgl,endAgl].sort((a,b)=>a-b).filter((value,index,array)=>!index||Math.abs(value-array[index-1])>1e-8):[null];
 if(xs.length*zs.length*levels.length>CUSTOM_MAX_STATES)throw Error(`第 ${segmentIndex} 段超出 ${CUSTOM_MAX_STATES} 状态的有界搜索上限`);
 const startKey=`${xs.indexOf(start[0])},${zs.indexOf(start[2])},${vertical?levels.findIndex(value=>Math.abs(value-startAgl)<1e-8):0}`;
 const endKey=`${xs.indexOf(end[0])},${zs.indexOf(end[2])},${vertical?levels.findIndex(value=>Math.abs(value-endAgl)<1e-8):0}`;
 const states=new Map(),validity=new Map();
 function state(key){
  if(states.has(key))return states.get(key);
  const [ix,iz,il]=key.split(',').map(Number),x=xs[ix],z=zs[iz],ground=query.groundAt(x,z);
  let agl=levels[il];
  if(!vertical){const dx=end[0]-start[0],dz=end[2]-start[2],scale=dx*dx+dz*dz,t=scale?Math.max(0,Math.min(1,((x-start[0])*dx+(z-start[2])*dz)/scale)):0;agl=startAgl+(endAgl-startAgl)*t;}
  const value={key,ix,iz,il,position:[x,ground+agl,z]};states.set(key,value);return value;
 }
 function valid(key){
  if(!validity.has(key))validity.set(key,!customPositionConflict(query,state(key).position));
  return validity.get(key);
 }
 if(!valid(startKey)||!valid(endKey))return null;
 const offsets=vertical?[[1,0,0],[0,1,0],[-1,0,0],[0,-1,0],[1,1,0],[1,-1,0],[-1,1,0],[-1,-1,0],[0,0,1],[0,0,-1]]:[[1,0],[0,1],[-1,0],[0,-1],[1,1],[1,-1],[-1,1],[-1,-1]];
 const goal=state(endKey),heuristic=key=>{const current=state(key),horizontal=Math.hypot(current.position[0]-goal.position[0],current.position[2]-goal.position[2]),rise=Math.abs(current.position[1]-goal.position[1]);return vertical?horizontal+rise:Math.hypot(horizontal,rise);};
 const open=new Set([startKey]),closed=new Set(),scores=new Map([[startKey,0]]),parents=new Map();
 while(open.size){
  let currentKey=null,bestF=Infinity,bestH=Infinity;
  for(const key of open){const h=heuristic(key),f=scores.get(key)+h;if(f<bestF||(f===bestF&&(h<bestH||(h===bestH&&key<currentKey)))){currentKey=key;bestF=f;bestH=h;}}
  if(currentKey===endKey){const keys=[currentKey];while(parents.has(keys[0]))keys.unshift(parents.get(keys[0]));return keys.map(key=>state(key).position);}
  open.delete(currentKey);closed.add(currentKey);const current=state(currentKey);
  for(const [dx,dz,dl=0] of offsets){
   const ix=current.ix+dx,iz=current.iz+dz,il=current.il+dl;
   if(ix<0||iz<0||il<0||ix>=xs.length||iz>=zs.length||il>=levels.length)continue;
   const key=`${ix},${iz},${il}`;if(closed.has(key)||!valid(key))continue;
   const next=state(key);if(customSegmentConflict(query,current.position,next.position))continue;
   const horizontal=Math.hypot(next.position[0]-current.position[0],next.position[2]-current.position[2]),rise=Math.abs(next.position[1]-current.position[1]);
   const score=scores.get(currentKey)+(vertical?horizontal+3*rise:customDistance(current.position,next.position));
   if(score<(scores.get(key)??Infinity)){scores.set(key,score);parents.set(key,currentKey);open.add(key);}
  }
 }
 return null;
}
function compressCustomPath(path){
 if(path.length<3)return path;
 const result=[path[0]];
 for(let i=1;i<path.length-1;i++){
  const a=result.at(-1),b=path[i],c=path[i+1],ab=b.map((value,index)=>value-a[index]),bc=c.map((value,index)=>value-b[index]);
  const cross=Math.hypot(ab[1]*bc[2]-ab[2]*bc[1],ab[2]*bc[0]-ab[0]*bc[2],ab[0]*bc[1]-ab[1]*bc[0]),dot=ab.reduce((sum,value,index)=>sum+value*bc[index],0);
  if(cross>1e-7||dot<=0)result.push(b);
 }
 result.push(path.at(-1));return result;
}
// 用户路点接受 [x,z] 或 [x,y,z]；输入 y 不参与飞行高度。aglM 可为旧版单值或逐节点数组。
export function buildCustomRoute(query,{waypoints,aglM,speedMps,id='single-custom'}){
 const limits=THREAT_CONFIG_LIMITS;
 if(!Number.isFinite(speedMps)||speedMps<=0||speedMps>limits.maxSpeedMps)throw Error(`自定义折线速度必须是 (0,${limits.maxSpeedMps}] 米/秒内的有限数值`);
 if(!Array.isArray(waypoints)||waypoints.length<2)throw Error('自定义折线至少需要两个不同有效路点');
 const heights=Array.isArray(aglM)?(aglM.length===1?Array(waypoints.length).fill(aglM[0]):[...aglM]):Array(waypoints.length).fill(aglM);
 if(heights.length!==waypoints.length)throw Error('自定义折线逐节点离地高度数量必须与路点数量一致');
 const normalized=waypoints.map((point,i)=>{
  if(!Array.isArray(point)||![2,3].includes(point.length)||point.some(v=>!Number.isFinite(v)))throw Error(`自定义折线路点 ${i+1} 必须是 [x,z] 或 [x,y,z] 有限数值数组`);
  if(!Number.isFinite(heights[i])||heights[i]<0||heights[i]>100)throw Error(`自定义折线路点 ${i+1} 离地高度必须是 [0,100] 米内的有限数值`);
  return point.length===2?[point[0],point[1]]:[point[0],point[2]];
 });
 const ordered=[],orderedHeights=[];
 for(const [index,point] of normalized.entries()){
  if(ordered.length&&point[0]===ordered.at(-1)[0]&&point[1]===ordered.at(-1)[1]){
   if(heights[index]!==orderedHeights.at(-1))throw Error(`自定义折线路点 ${index+1} 与前一节点水平位置重复但离地高度不同`);
   continue;
  }
  ordered.push(point);orderedHeights.push(heights[index]);
 }
 if(ordered.length<2)throw Error('自定义折线至少需要两个不同有效路点');
 const positions=ordered.map(([x,z],index)=>{
  const ground=query.groundAt(x,z);if(!Number.isFinite(ground))throw Error(`自定义折线路点 ${index+1} 无有效地形高程`);
  return [x,ground+orderedHeights[index],z];
 });
 const paths=[];let repairs=0;
 for(let i=1;i<positions.length;i++){
  const start=positions[i-1],end=positions[i],startConflict=customPositionConflict(query,start),endConflict=customPositionConflict(query,end);
  if(startConflict||endConflict)throw Error(`第 ${i} 段${startConflict?'起点':'终点'}不可行：${startConflict||endConflict}`);
  const direct=customSegmentConflict(query,start,end);let path=[start,end],source=null;
  if(direct){
   path=customGridSearch(query,start,end,orderedHeights[i-1],orderedHeights[i],false,i);source='auto-horizontal';
   if(!path){path=customGridSearch(query,start,end,orderedHeights[i-1],orderedHeights[i],true,i);source='auto-vertical';}
   if(!path)throw Error(`第 ${i} 段不可行：水平 ±${CUSTOM_DETOUR} 米、${CUSTOM_GRID} 米网格及 0–100 米离地高度的有界搜索未找到路径（${direct}）`);
   path=compressCustomPath(path);repairs++;
  }
  paths.push({path,source,segmentIndex:i});
 }
 const nodes=[];
 for(const {path,source,segmentIndex} of paths)for(const [index,position] of path.entries()){
  const first=index===0,last=index===path.length-1;if(first&&segmentIndex>1)continue;
  const userIndex=first?segmentIndex-1:last?segmentIndex:null,[x,y,z]=position,groundM=query.groundAt(x,z);
  nodes.push({id:userIndex===null?`auto-${segmentIndex}-${index}`:`user-${userIndex+1}`,source:userIndex===null?source:'user',automatic:userIndex===null,...(userIndex===null?{segmentIndex,clearanceM:CUSTOM_CLEARANCE}:{userIndex:userIndex+1}),position:[...position],groundM,aglM:y-groundM,timeS:0});
 }
 let length=0;const points=[{position:[...nodes[0].position],time:0,nodeId:nodes[0].id}];
 for(let i=1;i<nodes.length;i++){
  const previous=nodes[i-1].position,node=nodes[i],steps=Math.max(1,Math.ceil(customDistance(previous,node.position)/STEP));
  for(let j=1;j<=steps;j++){
   const position=j===steps?[...node.position]:previous.map((value,index)=>value+(node.position[index]-value)*j/steps),last=points.at(-1).position;
   const conflict=customSegmentConflict(query,last,position);if(conflict)throw Error(`第 ${node.segmentIndex??Math.min(i,nodes.length-1)} 段最终采样不可行：${conflict}`);
   length+=customDistance(last,position);points.push({position,time:length/speedMps,...(j===steps?{nodeId:node.id}:{})});
  }
  node.timeS=points.at(-1).time;
 }
 return {id,kind:'custom',azimuthDeg:null,waypoints:ordered,waypointAglM:orderedHeights,nodes,points,length,duration:points.at(-1).time,repairs,blockedSegments:0,speed:speedMps,startDelayS:0,aglM:Array.isArray(aglM)?[...orderedHeights]:orderedHeights[0],skipped:0,geometryVerified:true,avoidance:{horizontalFirst:true,gridM:CUSTOM_GRID,detourM:CUSTOM_DETOUR,clearanceM:CUSTOM_CLEARANCE,maxStates:CUSTOM_MAX_STATES},notes:'保留用户路点顺序和逐节点离地高度；穿楼段先水平绕行，再在 0–100 m AGL 内垂直越障；自动点、全部采样段、长度和时间均按当前 query 复核。'};
}

// 规范化单个场景配置；缺省字段继承默认值，返回的新对象和数组可直接 JSON 序列化。
export function normalizeThreatConfig(scenarioKey,config={}){
 const defaults=Object.hasOwn(DEFAULT_THREAT_CONFIGS,scenarioKey)?DEFAULT_THREAT_CONFIGS[scenarioKey]:null;if(!defaults)throw Error(`未知威胁场景 ${scenarioKey}`);
 if(!config||typeof config!=='object'||Array.isArray(config))throw Error(`威胁场景 ${scenarioKey} 配置必须是对象`);
 const s={...defaults,...config},l=THREAT_CONFIG_LIMITS;
 if(scenarioKey==='single'&&(s.count!==1||s.directions!==1||!Array.isArray(s.azimuthsDeg)||s.azimuthsDeg.length!==1||!Array.isArray(s.aglM)||s.aglM.length!==1))throw Error('单机单点入侵只能设置 1 架目标、1 个来向和1个离地高度');
 if(!Number.isInteger(s.count)||s.count<l.minCount||s.count>l.maxCount)throw Error(`威胁场景 ${scenarioKey} 数量必须是 ${l.minCount}–${l.maxCount} 的整数`);
 if(!Number.isInteger(s.directions)||s.directions<l.minDirections||s.directions>l.maxDirections||s.directions>s.count)throw Error(`威胁场景 ${scenarioKey} 方位数必须是 ${l.minDirections}–${l.maxDirections} 且不超过总数量的整数`);
 if(!Array.isArray(s.azimuthsDeg)||s.azimuthsDeg.length!==s.directions)throw Error(`威胁场景 ${scenarioKey} 必须提供与方位数一致的攻击来向方位角数组`);
 for(const azimuth of s.azimuthsDeg)if(!Number.isFinite(azimuth)||azimuth<0||azimuth>=360)throw Error(`威胁场景 ${scenarioKey} 方位角必须是 [0,360) 内的有限数值`);
 if(!Array.isArray(s.aglM)||!s.aglM.length)throw Error(`威胁场景 ${scenarioKey} 至少需要一个离地高度`);
 for(const agl of s.aglM)if(!Number.isFinite(agl)||agl<=0||agl>l.maxAglM)throw Error(`威胁场景 ${scenarioKey} 离地高度必须是 (0,${l.maxAglM}] 米内的有限数值`);
 if(!Number.isFinite(s.speedMps)||s.speedMps<=0||s.speedMps>l.maxSpeedMps)throw Error(`威胁场景 ${scenarioKey} 速度必须是 (0,${l.maxSpeedMps}] 米/秒内的有限数值`);
 return {count:s.count,directions:s.directions,azimuthsDeg:s.azimuthsDeg.map(a=>Object.is(a,-0)?0:a),aglM:[...s.aglM],speedMps:s.speedMps,simultaneous:defaults.simultaneous};
}

// 总架数均分到各方位，余数从第一个方位依次加一；所有自动航线穿越核心，蜂群按方向内 2 秒错峰。
export function buildThreatRoutes(query,bounds,scenarioKey,config){
 const s=normalizeThreatConfig(scenarioKey,config),routes=[];
 const base=Math.floor(s.count/s.directions),remainder=s.count%s.directions;
 for(let d=0;d<s.directions;d++){
  const directionCount=base+(d<remainder?1:0);
  for(let k=0;k<directionCount;k++){
   const swarm=scenarioKey==='swarm';
   routes.push(buildRadialRoute(query,bounds,{azimuthDeg:s.azimuthsDeg[d],aglM:s.aglM[(d+k)%s.aglM.length],speedMps:s.speedMps,id:`${scenarioKey}-${d+1}-${k+1}`,startDelayS:swarm?k*2:0}));
  }
 }
 return routes;
}

// 逐帧推演：每帧对在场目标 × 设备先无遮挡快判、再 trace 实判；设备容量按 marginDb 降序截取，溢出如实记录。
export async function simulateThreat({query,devices,routes,target,environment,core,coreRadius=700,interval=2,simultaneous=false,progress=()=>{},yieldTask=async()=>{},sharedTraceCache=null}){
 const emc=emcCheck(devices),envs=devices.map(d=>({...environment,cochannelDb:environment.cochannelDb+(emc.penalties[d.id]??0)}));
 const cache=new Map(),frames=[],trackers=new Map(routes.map(r=>[r.id,new AlarmTracker()])),stats=new Map(routes.map(r=>[r.id,{active:0,detected:0,first:null}]));
 const performanceStats={routes:routes.length,deviceTargetPairs:0,traceRequests:0,traceCalls:0,evaluateCalls:0};
 const jobs=[];
 if(simultaneous){const t0=Math.min(...routes.map(r=>r.points[0].time)),t1=Math.max(...routes.map(r=>r.duration));for(let t=t0;t<t1;t+=interval)jobs.push({time:t});jobs.push({time:t1});}
 else for(const route of routes){
  if(route.kind==='custom'){
   // 自定义帧必须包含每个已验证采样点，避免常规帧跨过绕行拐点后直线穿楼。
   const times=[];for(let t=route.points[0].time;t<route.duration;t+=interval)times.push(t);times.push(...route.points.map(point=>point.time),route.duration);
   const orderedTimes=times.sort((a,b)=>a-b).filter((time,index,array)=>!index||time>array[index-1]);for(const time of orderedTimes)jobs.push({time,route});
  }else{for(let t=route.points[0].time;t<route.duration;t+=interval)jobs.push({time:t,route});jobs.push({time:route.duration,route});}
 }
 for(const [index,job] of jobs.entries()){
  const active=(job.route?[job.route]:routes).filter(r=>job.time>=r.points[0].time-1e-9&&job.time<=r.duration+1e-9);
  const pairs=[],targets=new Map();
  for(const route of active){
   const time=Math.min(route.duration,Math.max(route.points[0].time,job.time)),position=interpolateRoute(route,time);
   const pointIndex=Math.max(0,Math.min(route.points.length-1,Math.round((time-route.startDelayS)/Math.max(1e-9,route.duration-route.startDelayS)*(route.points.length-1))));
   const entry={id:route.id,routeId:route.id,azimuthDeg:route.azimuthDeg,position,insideCore:Math.hypot(position[0]-core[0],position[2]-core[2])<=coreRadius,detectedBy:[]};
   targets.set(route.id,entry);
   for(const [di,device] of devices.entries()){
    performanceStats.deviceTargetPairs++;performanceStats.evaluateCalls++;
    const t={...target,count:1,position},base=evaluate(device,t,envs[di],{known:true,blocked:false,buildingCount:0});
    const fail=base.reasons.some(r=>GEOMETRY_FAIL.includes(r));
    let context={known:true,blocked:false,buildingCount:0};
    if(!fail){
     performanceStats.traceRequests++;
     const pointKey=route.kind==='custom'?time:pointIndex,key=JSON.stringify([device.id,route.id,pointKey]);
     if(!cache.has(key)){
      // 本地方案键保持既有逐帧口径；共享键再绑定真实端点，避免跨方案同 ID 的不同几何互相污染。
      // sharedTraceCache 仅可在同一 query 的静态地图几何间共享，环境/工况不参与射线缓存键。
      const sharedKey=JSON.stringify([device.id,device.position,route.id,pointKey,position]);
      if(sharedTraceCache?.has(sharedKey))cache.set(key,sharedTraceCache.get(sharedKey));
      else{performanceStats.traceCalls++;const traced=query.trace(device.position,position);cache.set(key,traced);sharedTraceCache?.set(sharedKey,traced);}
     }
     context=cache.get(key);
    }
    let result=base;if(!fail){performanceStats.evaluateCalls++;result=evaluate(device,t,envs[di],context);}
    if(result.status==='within-model'&&result.eligible)pairs.push({device,di,targetId:route.id,marginDb:result.marginDb});
   }
  }
  const overflow=[];
  for(const [di,device] of devices.entries()){
   const list=pairs.filter(p=>p.di===di).sort((a,b)=>b.marginDb-a.marginDb);
   for(const [rank,p] of list.entries()){
    if(rank<device.parameters.capacity)targets.get(p.targetId).detectedBy.push({id:device.id,type:device.type,marginDb:p.marginDb});
    else overflow.push({deviceId:device.id,targetId:p.targetId,marginDb:p.marginDb});
   }
  }
  const frame={time:job.time,targets:[...targets.values()],overflow};frames.push(frame);
  for(const t of frame.targets){
   const st=stats.get(t.id);st.active++;if(t.detectedBy.length){st.detected++;if(st.first===null)st.first=job.time-routes.find(r=>r.id===t.id).startDelayS;}
   trackers.get(t.id).accept({time:job.time,detections:t.detectedBy,insideCore:t.insideCore});
  }
  if(index%12===0){progress({stage:'threats',completed:index,total:jobs.length});await yieldTask();}
 }
 const perTarget=routes.map(r=>{const st=stats.get(r.id);return {routeId:r.id,id:r.id,firstDetectionTime:st.first,detectedFraction:st.active?st.detected/st.active:0,lossEvents:trackers.get(r.id).events.filter(e=>e.kind==='lost').length};});
 const firsts=perTarget.map(p=>p.firstDetectionTime).filter(v=>v!==null),fractions=perTarget.map(p=>p.detectedFraction);
 const overflowed=new Set(frames.flatMap(f=>f.overflow.map(o=>o.targetId)));
 const summary={
  targetCount:routes.length,
  detectedTargetCount:firsts.length,
  targetDetectionRate:routes.length?firsts.length/routes.length:null,
  meanFirstDetectionTime:firsts.length?firsts.reduce((a,b)=>a+b,0)/firsts.length:null,
  meanDetectedFraction:fractions.reduce((a,b)=>a+b,0)/Math.max(1,fractions.length),
  minDetectedFraction:Math.min(...fractions),
  framesWithAllDetected:frames.filter(f=>f.targets.length&&f.targets.every(t=>t.detectedBy.length)).length,
  totalFrames:frames.length,
  overflowEvents:frames.reduce((s,f)=>s+f.overflow.length,0),
  overflowedTargets:overflowed.size,
 };
 const performance={...performanceStats,frames:frames.length};
 return {routes,interval,frames,perTarget,summary,notes:'检出全部来自 sensors/engine.js 对 query.trace 实测几何的判定；设备并发容量按帧截取，溢出与漏探如实计数；首报时间以各目标起飞时刻为基准。',performance};
}

export function threatSummaryText(result){
 const s=result.summary,detected=result.perTarget.filter(p=>p.firstDetectionTime!==null).length;
 const mean=s.meanFirstDetectionTime===null?'—':`${s.meanFirstDetectionTime.toFixed(1)} s`;
 const base=`共推演 ${s.targetCount} 架入侵目标，${detected} 架被真实检出（平均首报 ${mean}，平均检出占比 ${(s.meanDetectedFraction*100).toFixed(1)}%，最低 ${(s.minDetectedFraction*100).toFixed(1)}%）`;
 return s.overflowEvents?base+`；设备容量溢出 ${s.overflowEvents} 架次，涉及 ${s.overflowedTargets} 架目标漏探。`:base+'；未发生容量溢出。';
}
