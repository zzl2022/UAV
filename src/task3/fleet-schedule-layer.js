import * as THREE from 'three';
import {createFleetVehicle} from './fleet-vehicle.js';
import {fleetScheduleAt} from './fleet-schedule.js';

const COLORS=[0x69e2bd,0x70d6ff,0xffd783,0xb89aff,0xff9f5a,0xef8cff];

export function mountFleetScheduleLayer(scene){
 const root=new THREE.Group();root.name='Task3_Current_Fleet_Schedule';root.visible=false;scene.add(root);
 let schedule=null,views=[],covered=null,uncovered=null,serviceLines=null,lastState=null,resources=new Set();
 const track=resource=>{resources.add(resource);return resource;};
 const pointText=(ctx,text)=>{
  ctx.clearRect(0,0,512,128);ctx.fillStyle='rgba(10,29,39,.94)';ctx.fillRect(0,0,512,128);
  ctx.strokeStyle='#8dd8df';ctx.lineWidth=2;ctx.strokeRect(1,1,510,126);ctx.fillStyle='#f3fbff';ctx.font='36px sans-serif';ctx.textAlign='center';ctx.fillText(text,256,80,484);
 };
 function clear(){
  root.visible=false;lastState=null;
  for(const child of [...root.children]){if(child.isInstancedMesh)child.dispose();root.remove(child);}
  for(const view of views)view.carView.dispose();views=[];
  for(const resource of resources)resource.dispose();resources.clear();schedule=null;covered=null;uncovered=null;serviceLines=null;
 }
 function makeInstances(color){
  const mesh=new THREE.InstancedMesh(track(new THREE.SphereGeometry(12,7,5)),track(new THREE.MeshBasicMaterial({color,depthTest:false})),Math.max(1,schedule.blindSamples.length));
  mesh.count=0;mesh.frustumCulled=false;mesh.renderOrder=64;root.add(mesh);return mesh;
 }
 function install(next){
  clear();schedule=next;
  covered=makeInstances(0x69e2bd);uncovered=makeInstances(0xff675b);
  const stopById=new Map(schedule.vehicles.flatMap(vehicle=>vehicle.events.filter(event=>event.kind==='dwell').map(event=>[event.id,event])));
  const maxServiceLinks=Math.max(0,...schedule.coverage.intervals.map(row=>row.activeStops.reduce((sum,active)=>sum+(stopById.get(active.eventId)?.blindSampleIds.length??0),0)));
  const serviceGeometry=track(new THREE.BufferGeometry()),servicePositions=new THREE.Float32BufferAttribute(new Float32Array(Math.max(1,maxServiceLinks)*6),3);
  servicePositions.setUsage(THREE.DynamicDrawUsage);serviceGeometry.setAttribute('position',servicePositions);serviceGeometry.setDrawRange(0,0);
  serviceLines=new THREE.LineSegments(serviceGeometry,track(new THREE.LineBasicMaterial({color:0x8fffe0,transparent:true,opacity:.65,depthTest:false})));
  serviceLines.name='Current_Schedule_Service_Links';serviceLines.frustumCulled=false;serviceLines.renderOrder=63;root.add(serviceLines);
  const sampleById=new Map(schedule.blindSamples.map(sample=>[sample.id,sample]));
  schedule.vehicles.forEach((vehicle,index)=>{
   const color=COLORS[index%COLORS.length],carView=createFleetVehicle(`调度警车 ${vehicle.id}`),car=carView.car;car.name=`调度警车 ${vehicle.id}`;
   // 主地图是公里级视距，按调度示意放大车辆，并置顶绘制保证建筑遮挡下仍可辨。
   car.scale.setScalar(5);
   car.traverse(object=>{if(object.isMesh){object.renderOrder=65;object.material.depthTest=false;object.material.depthWrite=false;}});
   root.add(car);
   const future=[],completedPoints=[];
   for(const event of vehicle.events.filter(event=>event.kind==='transfer')){
    completedPoints.push(event.route.positions);
    for(let i=1;i<event.route.positions.length;i++)future.push(...event.route.positions[i-1],...event.route.positions[i]);
   }
   const futureGeometry=track(new THREE.BufferGeometry());futureGeometry.setAttribute('position',new THREE.Float32BufferAttribute(future,3));
   const futureLine=new THREE.LineSegments(futureGeometry,track(new THREE.LineBasicMaterial({color,transparent:true,opacity:.38,depthTest:false})));
   futureLine.name=`${vehicle.id}_Future_Routes`;futureLine.frustumCulled=false;futureLine.renderOrder=60;root.add(futureLine);
   const completedArray=new Float32Array(Math.max(2,completedPoints.reduce((sum,points)=>sum+points.length+1,0))*3);
   const completedGeometry=track(new THREE.BufferGeometry());completedGeometry.setAttribute('position',new THREE.BufferAttribute(completedArray,3));completedGeometry.setDrawRange(0,0);
   const completedLine=new THREE.Line(completedGeometry,track(new THREE.LineBasicMaterial({color,transparent:true,opacity:1,depthTest:false})));
   completedLine.name=`${vehicle.id}_Completed_Route`;completedLine.frustumCulled=false;completedLine.renderOrder=61;root.add(completedLine);
   const canvas=document.createElement('canvas');canvas.width=512;canvas.height=128;pointText(canvas.getContext('2d'),`${vehicle.id} · 停留`);
   const texture=track(new THREE.CanvasTexture(canvas)),label=new THREE.Sprite(track(new THREE.SpriteMaterial({map:texture,depthTest:false,transparent:true,sizeAttenuation:false})));
   // 标签跟随车辆；sizeAttenuation:false 保持屏幕尺寸，除以车辆缩放得到约 200×50 px。
   label.scale.set(.0267,.010,1);label.position.y=45+index*15;label.renderOrder=66;car.add(label);
   const ring=new THREE.Mesh(track(new THREE.RingGeometry(150,230,40)),track(new THREE.MeshBasicMaterial({color,side:THREE.DoubleSide,transparent:true,opacity:.85,depthTest:false})));
   ring.rotation.x=-Math.PI/2;ring.renderOrder=62;root.add(ring);
   // 独立的置顶信标与朝向箭头：即使车体被建筑或地形遮挡，主地图仍能看到车辆位置和朝向。
   const beacon=new THREE.Mesh(track(new THREE.SphereGeometry(60,14,10)),
    track(new THREE.MeshBasicMaterial({color,depthTest:false,depthWrite:false,transparent:true,opacity:.95})));
   beacon.name=`${vehicle.id}_Beacon`;beacon.renderOrder=67;root.add(beacon);
   const headingArrow=new THREE.Mesh(track(new THREE.ConeGeometry(34,360,4)),
    track(new THREE.MeshBasicMaterial({color:0xffffff,depthTest:false,depthWrite:false})));
   headingArrow.name=`${vehicle.id}_Heading`;headingArrow.rotation.x=Math.PI/2;headingArrow.renderOrder=68;root.add(headingArrow);
   views.push({vehicle,carView,car,canvas,texture,label,labelText:vehicle.id,ring,beacon,headingArrow,futureLine,completedLine,completedArray,completedPoints,routeCount:completedPoints.length,serviceLineCount:0,sampleById});
  });
  update(fleetScheduleAt(schedule,0));return root;
 }
 function updateCompleted(view,state,stateVehicle){
  const values=view.completedArray;let count=0;
  const add=position=>{if(count*3+2>=values.length)return;values[count*3]=position[0];values[count*3+1]=position[1]+.25;values[count*3+2]=position[2];count++;};
  for(const event of view.vehicle.events.filter(event=>event.kind==='transfer')){
   if(state.timeSecond>=event.arrivalSecond){for(const position of event.route.positions)add(position);continue;}
   if(state.timeSecond>event.departureSecond&&stateVehicle.eventId===event.id){
    let remaining=state.vehicles.find(item=>item.vehicleId===view.vehicle.id)?.progressM??0;add(event.route.positions[0]);
    for(let i=1;i<event.route.positions.length;i++){
     const a=event.route.positions[i-1],b=event.route.positions[i],length=Math.hypot(...b.map((v,k)=>v-a[k]));
     if(remaining>=length){add(b);remaining-=length;}else break;
    }
    add(state.vehicles.find(item=>item.vehicleId===view.vehicle.id).position);
   }
   break;
  }
  const geometry=view.completedLine.geometry;geometry.setDrawRange(0,count);geometry.attributes.position.needsUpdate=true;view.completedLine.visible=count>1;
 }
 function updateBlindStates(state){
  const coveredSet=new Set(state.coveredBlindSampleIds),matrix=new THREE.Matrix4();let coveredCount=0,uncoveredCount=0;
  for(const sample of schedule.blindSamples){
   const isCovered=coveredSet.has(sample.id),mesh=isCovered?covered:uncovered,index=isCovered?coveredCount++:uncoveredCount++;
   matrix.makeTranslation(sample.position[0],sample.position[1]+7,sample.position[2]);mesh.setMatrixAt(index,matrix);
  }
  covered.count=coveredCount;uncovered.count=uncoveredCount;covered.instanceMatrix.needsUpdate=true;uncovered.instanceMatrix.needsUpdate=true;
 }
 function updateServiceLines(state){
  const positions=[],sampleById=new Map(schedule.blindSamples.map(sample=>[sample.id,sample]));
  for(const vehicle of state.vehicles){
   if(vehicle.kind!=='dwell')continue;
   for(const id of vehicle.blindSampleIds){const sample=sampleById.get(id);if(sample)positions.push(...vehicle.sensorPosition,...sample.position);}
  }
  const attribute=serviceLines.geometry.attributes.position;attribute.array.set(positions);attribute.needsUpdate=true;serviceLines.geometry.setDrawRange(0,positions.length/3);serviceLines.visible=positions.length>0;
 }
 function update(state){
  if(!schedule||!state)return;const previous=lastState;lastState=state;
  const coverageKey=state.coveredBlindSampleIds.join('|'),previousCoverageKey=previous?.coveredBlindSampleIds.join('|');
  if(coverageKey!==previousCoverageKey)updateBlindStates(state);
  const stopKey=state.activeEventIds.join('|');if(stopKey!==previous?.activeEventIds.join('|'))updateServiceLines(state);
  for(const view of views){
   const stateVehicle=state.vehicles.find(vehicle=>vehicle.vehicleId===view.vehicle.id);if(!stateVehicle)continue;
   view.car.position.fromArray(stateVehicle.position);view.car.rotation.y=stateVehicle.headingRad;
   view.beacon.position.set(stateVehicle.position[0],stateVehicle.position[1]+40,stateVehicle.position[2]);
   view.headingArrow.position.set(stateVehicle.position[0],stateVehicle.position[1]+40,stateVehicle.position[2]);
   view.headingArrow.rotation.y=stateVehicle.headingRad;
   view.ring.visible=stateVehicle.kind==='dwell';if(view.ring.visible)view.ring.position.set(stateVehicle.position[0],stateVehicle.position[1]+.2,stateVehicle.position[2]);
   const text=`${stateVehicle.vehicleId} · ${stateVehicle.kind==='dwell'?'停留':'转移中'}`;
   if(text!==view.labelText){pointText(view.canvas.getContext('2d'),text);view.texture.needsUpdate=true;view.labelText=text;}
   updateCompleted(view,state,stateVehicle);
  }
 }
 function diagnostics(){
  return {layerName:root.name,visible:root.visible,vehicleCount:views.length,routeCount:views.reduce((sum,view)=>sum+view.routeCount,0),
   vehicles:views.map(view=>{const state=lastState?.vehicles.find(item=>item.vehicleId===view.vehicle.id);return {id:view.vehicle.id,name:view.car.name,position:view.car.position.toArray(),eventId:state?.eventId??null,kind:state?.kind??null,siteId:state?.siteId??null,headingRad:view.car.rotation.y,completedPoints:view.completedLine.geometry.drawRange.count};}),
   coveredBlindSampleIds:[...(lastState?.coveredBlindSampleIds??[])],uncoveredBlindSampleIds:[...(lastState?.uncoveredBlindSampleIds??[])],serviceLinkCount:serviceLines?serviceLines.geometry.drawRange.count/2:0};
 }
 return {install,clear,update,setOpen(value){root.visible=!!value&&!!schedule;},diagnostics,getSchedule:()=>schedule};
}
