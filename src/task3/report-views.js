import * as THREE from 'three';
import {createDeviceEvidence} from './plan-export-payload.js';

const TYPE_LABELS={radar:'雷达',radio:'无线电侦测',optical:'光电',acoustic:'声学'};
const UP=new THREE.Vector3(0,1,0);

/** A recognizable equipment assembly. All resources are owned by the returned group. */
export function createReportInstrument(device){
 if(!device?.position?.every(Number.isFinite))throw Error('设备缺少可渲染的实际点位。');
 const root=new THREE.Group();root.name=`ReportEquipment_${device.id}`;
 const material={
  body:new THREE.MeshStandardMaterial({color:0xd9a34a,roughness:.48,metalness:.28}),
  light:new THREE.MeshStandardMaterial({color:0xe8edf0,roughness:.55,metalness:.18}),
  metal:new THREE.MeshStandardMaterial({color:0x52616b,roughness:.32,metalness:.72}),
  dark:new THREE.MeshStandardMaterial({color:0x17242c,roughness:.4,metalness:.55}),
  rubber:new THREE.MeshStandardMaterial({color:0x11181d,roughness:.9}),
  glass:new THREE.MeshStandardMaterial({color:0x5fc4da,emissive:0x123e4c,emissiveIntensity:.65,roughness:.12,metalness:.35}),
  status:new THREE.MeshStandardMaterial({color:device.covered===false?0xd55f67:0x24bda5,emissive:device.covered===false?0x4a1015:0x073f36,emissiveIntensity:.55,roughness:.35}),
 };
 function mesh(geometry,mat,parent=root,name='detail'){
  const item=new THREE.Mesh(geometry,mat);item.name=name;parent.add(item);return item;
 }
 function box(parent,name,size,position,mat=material.body){
  const item=mesh(new THREE.BoxGeometry(...size),mat,parent,name);item.position.set(...position);return item;
 }
 function cylinder(parent,name,radius,height,position,mat=material.metal,segments=20){
  const item=mesh(new THREE.CylinderGeometry(radius,radius,height,segments),mat,parent,name);item.position.set(...position);return item;
 }
 function sphere(parent,name,radius,position,mat=material.metal){
  const item=mesh(new THREE.SphereGeometry(radius,20,14),mat,parent,name);item.position.set(...position);return item;
 }
 function strut(parent,name,a,b,radius=.045,mat=material.metal){
  const start=new THREE.Vector3(...a),end=new THREE.Vector3(...b),delta=end.clone().sub(start);
  const item=mesh(new THREE.CylinderGeometry(radius,radius,delta.length(),10),mat,parent,name);
  item.position.copy(start).add(end).multiplyScalar(.5);item.quaternion.setFromUnitVectors(UP,delta.normalize());return item;
 }
 function cable(parent,points){
  const curve=new THREE.CatmullRomCurve3(points.map(p=>new THREE.Vector3(...p)));
  return mesh(new THREE.TubeGeometry(curve,20,.025,6,false),material.rubber,parent,'shielded_signal_cable');
 }
 // Anchor bolts, two-stage foundation, equipment cabinet, four legs and diagonal braces.
 box(root,'concrete_mounting_plinth',[3.2,.24,2.6],[0,.12,0],material.light);
 box(root,'steel_mounting_frame',[2.7,.16,2.15],[0,.34,0],material.dark);
 for(const x of [-1.35,1.35])for(const z of [-1.05,1.05]){
  cylinder(root,'anchor_bolt',.085,.14,[x,.31,z],material.metal,12);
  cylinder(root,'bolt_washer',.14,.025,[x,.25,z],material.dark,16);
 }
 for(const x of [-.78,.78])for(const z of [-.55,.55]){
  box(root,'support_leg',[.16,1.2,.16],[x,1.01,z],material.metal);
  strut(root,'diagonal_brace',[x,.43,z],[x*.35,1.62,z*.35],.04);
 }
 cylinder(root,'azimuth_pedestal',.32,1.65,[0,1.42,0],material.light,28);
 cylinder(root,'azimuth_bearing',.53,.18,[0,2.23,0],material.dark,32);
 cylinder(root,'bearing_trim',.56,.055,[0,2.34,0],material.status,32);
 box(root,'weatherproof_cabinet',[.72,.88,.58],[1.03,1.02,0],material.light);
 box(root,'cabinet_door',[.57,.67,.025],[1.03,1.03,-.304],material.metal);
 box(root,'cabinet_handle',[.04,.19,.055],[1.24,1.04,-.34],material.dark);
 for(const y of [.79,1.25])cylinder(root,'cabinet_hinge',.035,.13,[.77,y,-.33],material.dark,10);
 cable(root,[[1.02,1.38,.12],[.9,1.85,.2],[.42,2.05,.16],[.22,2.55,.05]]);
 if(device.mobileRepair||String(device.installation??'').includes('车'))for(const [x,z] of [[-1.8,-1.35],[1.8,-1.35],[-1.8,1.35],[1.8,1.35]]){
  strut(root,'mobile_outrigger',[Math.sign(x)*.8,.48,Math.sign(z)*.5],[x,.22,z],.075);
  cylinder(root,'outrigger_foot',.22,.08,[x,.08,z],material.dark,16);
 }
 const heading=new THREE.Group();heading.name='true_heading_assembly';heading.rotation.y=-THREE.MathUtils.degToRad(device.parameters?.heading??0);root.add(heading);
 const pitch=THREE.MathUtils.degToRad(device.parameters?.pitch??0);
 if(device.type==='radar'){
  box(heading,'radar_yoke_crossbeam',[3.15,.18,.34],[0,2.55,0],material.metal);
  for(const x of [-1.42,1.42]){
   box(heading,'radar_tilt_arm',[.18,1.42,.3],[x,3.08,0],material.light);
   const bearing=cylinder(heading,'radar_trunnion',.22,.2,[x,3.28,0],material.dark,24);bearing.rotation.z=Math.PI/2;
  }
  const head=new THREE.Group();head.name='radar_pitch_panel';head.position.y=3.28;head.rotation.x=pitch;heading.add(head);
  box(head,'radar_antenna_back',[2.92,1.78,.3],[0,0,0],material.body);
  box(head,'radar_rear_electronics',[1.42,1.12,.42],[0,0,.34],material.dark);
  for(const x of [-1.48,1.48])box(head,'antenna_side_frame',[.09,1.93,.42],[x,0,-.02],material.light);
  for(const y of [-.93,.93])box(head,'antenna_edge_frame',[3.04,.09,.42],[0,y,-.02],material.light);
  for(let i=0;i<13;i++)box(head,'radiating_slotted_element',[.055,1.64,.06],[-1.32+i*.22,0,-.19],i%2?material.dark:material.metal);
  for(let i=0;i<6;i++)box(head,'antenna_horizontal_lattice',[2.72,.035,.075],[0,-.72+i*.288,-.23],material.light);
  strut(head,'antenna_feed_support',[0,-.15,-.2],[0,-.15,-.95],.055,material.light);
  sphere(head,'antenna_feed_radome',.16,[0,-.15,-1],material.light);
  strut(heading,'pitch_actuator',[0,2.25,.38],[0,3.02,.68],.09,material.dark);
 }else if(device.type==='radio'){
  const head=new THREE.Group();head.name='tdoa_four_element_array';head.position.y=2.45;head.rotation.x=pitch;heading.add(head);
  box(head,'radio_crossarm',[2.8,.15,.24],[0,0,0],material.light);
  box(head,'radio_junction_unit',[.82,.42,.52],[0,-.3,.05],material.dark);
  for(const [index,x] of [-1.08,-.36,.36,1.08].entries()){
   cylinder(head,'antenna_insulator',.16,.3,[x,.21,0],material.rubber,20);
   cylinder(head,'tdoa_whip',.045,2.25,[x,1.46,0],material.metal,12);
   cylinder(head,'antenna_base_coil',.095,.42,[x,.55,0],material.dark,16);
   for(const y of [.92,1.7])box(head,'dipole_cross_element',[.58,.035,.035],[x,y,0],material.light);
   sphere(head,'antenna_tip',.075,[x,2.61,0],material.light);
   cable(head,[[x,.05,.08],[x*.8,-.18,.22],[0,-.3,.28]]);
  }
 }else if(device.type==='optical'){
  const head=new THREE.Group();head.name='optical_pan_tilt_head';head.position.y=2.9;head.rotation.x=pitch;heading.add(head);
  box(head,'optical_yoke_base',[1.75,.18,.8],[0,-.55,.05],material.metal);
  for(const x of [-.82,.82]){
   box(head,'optical_yoke_arm',[.16,1.15,.26],[x,-.05,0],material.light);
   const axle=cylinder(head,'optical_tilt_axle',.16,.2,[x,.05,-.1],material.dark,24);axle.rotation.z=Math.PI/2;
  }
  box(head,'dual_sensor_housing',[1.42,.92,1.38],[0,.05,-.18],material.light);
  box(head,'sun_shroud',[1.55,.12,1.52],[0,.57,-.22],material.body);
  for(const [x,r] of [[-.36,.29],[.38,.22]]){
   const barrel=cylinder(head,'optical_lens_barrel',r,.42,[x,.05,-.96],material.dark,32);barrel.rotation.x=Math.PI/2;
   const glass=cylinder(head,'coated_optical_lens',r*.78,.025,[x,.05,-.185-1],material.glass,32);glass.rotation.x=Math.PI/2;
   const ring=mesh(new THREE.TorusGeometry(r,.035,10,32),material.metal,head,'lens_bezel');ring.position.set(x,.05,-1.19);
  }
  sphere(head,'optical_status_led',.055,[.57,.35,-.89],material.status);
  box(head,'rear_service_panel',[.85,.55,.035],[0,.03,.53],material.metal);
  cable(head,[[.45,-.2,.48],[.7,-.52,.5],[.35,-.75,.2]]);
 }else{
  const head=new THREE.Group();head.name='acoustic_microphone_array';head.position.y=3.0;head.rotation.x=pitch;heading.add(head);
  box(head,'acoustic_array_back',[2.15,2.15,.22],[0,0,0],material.dark);
  for(const x of [-1.11,1.11])box(head,'acoustic_side_frame',[.09,2.28,.34],[x,0,-.01],material.light);
  for(const y of [-1.11,1.11])box(head,'acoustic_edge_frame',[2.28,.09,.34],[0,y,-.01],material.light);
  for(let row=0;row<4;row++)for(let col=0;col<4;col++){
   const x=-.75+col*.5,y=-.75+row*.5;
   const stem=cylinder(head,'microphone_capsule',.105,.22,[x,y,-.22],material.metal,16);stem.rotation.x=Math.PI/2;
   sphere(head,'microphone_windscreen',.13,[x,y,-.38],material.rubber);
  }
  sphere(head,'array_reference_camera',.19,[0,0,-.28],material.glass);
  cable(head,[[.75,-.85,.12],[1.0,-1.15,.18],[.4,-1.3,.1]]);
 }
 const statusRing=mesh(new THREE.TorusGeometry(2.22,.035,8,80),material.status,root,'coverage_state_ring');statusRing.rotation.x=-Math.PI/2;statusRing.position.y=.055;
 for(let i=0;i<16;i++){
  const a=i*Math.PI/8,tick=box(root,'coverage_state_tick',[.07,.045,i%4===0?.34:.18],[Math.sin(a)*2.22,.055,Math.cos(a)*2.22],material.status);tick.rotation.y=a;
 }
 const direction=new THREE.Group();direction.name='coverage_heading_indicator';direction.rotation.y=heading.rotation.y;root.add(direction);
 box(direction,'heading_shaft',[.09,.05,2.1],[0,.09,-3.0],material.status);
 const arrow=mesh(new THREE.ConeGeometry(.3,.72,3),material.status,direction,'heading_arrow');arrow.rotation.x=-Math.PI/2;arrow.position.set(0,.09,-4.3);
 root.position.fromArray(device.position);
 root.userData={deviceId:device.id,type:device.type,detail:'bolted plinth, braced support, equipment-specific head, true heading and coverage state',headingDeg:device.parameters?.heading??0,pitchDeg:device.parameters?.pitch??0};
 return root;
}

function disposeOwned(root){
 const geometries=new Set(),materials=new Set();
 root?.traverse(item=>{
  if(item.geometry)geometries.add(item.geometry);
  if(Array.isArray(item.material))for(const mat of item.material)materials.add(mat);
  else if(item.material)materials.add(item.material);
 });
 for(const geometry of geometries)geometry.dispose();
 for(const mat of materials)mat.dispose();
}

function cloneMap(model){
 if(!model?.ground||!model.buildings)throw Error('当前地图缺少建筑或地形，无法生成场景图。');
 const map=new THREE.Group();map.name='CurrentMapSharedResources';
 for(const original of [model.ground,model.buildings]){
  original.updateWorldMatrix(true,false);
  const copy=original.clone(true);copy.matrix.copy(original.matrixWorld);copy.matrixAutoUpdate=false;copy.visible=true;map.add(copy);
 }
 return map;
}

function lights(local){
 local.add(new THREE.HemisphereLight(0xffffff,0x85939d,2.1));
 const sun=new THREE.DirectionalLight(0xffefdd,2.4);sun.position.set(-80,150,90);local.add(sun);
 const fill=new THREE.DirectionalLight(0xb8d9ee,.8);fill.position.set(70,45,-80);local.add(fill);
}

function canvas2d(width,height){
 const canvas=document.createElement('canvas');canvas.width=width;canvas.height=height;
 const ctx=canvas.getContext('2d');if(!ctx)throw Error('浏览器无法创建报告图件画布。');
 return {canvas,ctx};
}

function annotateDevice(ctx,width,height,device){
 const heading=Number(device.parameters?.heading??0),pitch=Number(device.parameters?.pitch??0);
 const state=device.coverageText??(device.covered===false?'当前样本未覆盖':device.covered===true?'当前样本已覆盖':'当前方案在装 · 覆盖以二维实判图为准');
 ctx.fillStyle='rgba(12,27,36,.88)';ctx.fillRect(18,18,Math.min(width-36,650),100);
 ctx.fillStyle='#f3f7f8';ctx.font='bold 23px sans-serif';ctx.fillText(`${device.name??device.presetId??TYPE_LABELS[device.type]??'设备'} · ${device.id}`,32,48);
 ctx.font='16px sans-serif';ctx.fillStyle='#c8dce3';ctx.fillText(`E ${device.position[0].toFixed(1)} / U ${device.position[1].toFixed(1)} / N ${(-device.position[2]).toFixed(1)} m`,32,75);
 ctx.fillText(`方位 ${heading}° · 俯仰 ${pitch}° · ${state}`,32,101);
 ctx.fillStyle='rgba(255,255,255,.9)';ctx.fillRect(18,height-42,Math.min(width-36,610),26);
 ctx.fillStyle='#203943';ctx.font='14px sans-serif';ctx.fillText('当前建筑 / 地面 · 安装基座与支架 · 黄色设备本体 · 青色朝向与状态',30,height-23);
}

/** Detailed 3D evidence at the actual ENU position, with the current ground and buildings. */
export function captureReportView(options){
 if(options.device&&!options.device.position?.every(Number.isFinite))throw Error('设备或当前地图缺少可渲染的实际点位。');
 return captureSceneOrDevice(options);
}

// The implementation is split so both the legacy two-shot API and the three-evidence API share one scene setup.
function captureSceneOrDevice({model,renderer,scene,camera,device}){
 const local=new THREE.Scene();local.background=new THREE.Color(0xdce6ec);
 const map=cloneMap(model),equipment=device?createReportInstrument(device):null;local.add(map);lights(local);if(equipment)local.add(equipment);
 try{
  const source=renderer.domElement,aspect=source.width/source.height;let eye;
  if(device){
   const center=equipment.position.clone().add(new THREE.Vector3(0,2.25,0));eye=new THREE.PerspectiveCamera(39,aspect,.05,1000);
   eye.position.copy(center).add(new THREE.Vector3(10,7.5,13));eye.lookAt(center);
  }else{
   const bounds=new THREE.Box3().setFromObject(map),sphere=bounds.getBoundingSphere(new THREE.Sphere());
   if(!(sphere.radius>0&&Number.isFinite(sphere.radius)))throw Error('当前模型没有有效空间范围。');
   eye=new THREE.PerspectiveCamera(40,aspect,sphere.radius/80,sphere.radius*16);
   const distance=sphere.radius*3.1/Math.min(1,aspect);eye.far=distance+sphere.radius*3;eye.updateProjectionMatrix();
   eye.position.copy(sphere.center).addScaledVector(new THREE.Vector3(.65,1,.95).normalize(),distance);eye.lookAt(sphere.center);
  }
  renderer.render(local,eye);
  const scale=Math.min(1200/source.width,800/source.height),{canvas,ctx}=canvas2d(Math.max(2,Math.round(source.width*scale)),Math.max(2,Math.round(source.height*scale)));
  ctx.drawImage(source,0,0,canvas.width,canvas.height);
  if(device){annotateDevice(ctx,canvas.width,canvas.height,device);return canvas.toDataURL('image/jpeg',.88);}
  const {width,height}=canvas,pixels=ctx.getImageData(0,0,width,height).data;
  let left=width,right=-1,top=height,bottom=-1;
  for(let y=0;y<height;y++)for(let x=0;x<width;x++){
   const i=(y*width+x)*4;if(Math.abs(pixels[i]-pixels[0])<10&&Math.abs(pixels[i+1]-pixels[1])<10&&Math.abs(pixels[i+2]-pixels[2])<10)continue;
   left=Math.min(left,x);right=Math.max(right,x);top=Math.min(top,y);bottom=Math.max(bottom,y);
  }
  if(right<=left||bottom<=top)throw Error('当前场景图没有可辨识的地表内容。');
  const {canvas:crop,ctx:dest}=canvas2d(right-left+17,bottom-top+17);dest.fillStyle=`rgb(${pixels[0]},${pixels[1]},${pixels[2]})`;dest.fillRect(0,0,crop.width,crop.height);
  dest.drawImage(canvas,left,top,right-left+1,bottom-top+1,8,8,right-left+1,bottom-top+1);return crop.toDataURL('image/jpeg',.88);
 }finally{
  disposeOwned(equipment); // map clones deliberately share original geometry/materials and must not be disposed.
  renderer.render(scene,camera);
 }
}

export function captureDeviceViews({model,renderer,scene,camera,device}){
 if(!model?.ground||!model.buildings||!device.position?.every(Number.isFinite))throw Error('设备或当前地图缺少可渲染的实际点位。');
 const local=new THREE.Scene();local.background=new THREE.Color(0xdce6ec),map=cloneMap(model),equipment=createReportInstrument(device);local.add(map,equipment);lights(local);
 const source=renderer.domElement,eye=new THREE.PerspectiveCamera(40,source.width/source.height,.05,1000),center=equipment.position.clone().add(new THREE.Vector3(0,1.9,0));
 let canvas,ctx;
 function shot(offset,mark){
  eye.position.copy(center).add(offset);eye.lookAt(center);renderer.render(local,eye);
  const scale=Math.max(canvas.width/source.width,canvas.height/source.height),w=source.width*scale,h=source.height*scale,dx=(canvas.width-w)/2,dy=(canvas.height-h)/2;
  ctx.drawImage(source,dx,dy,w,h);
  if(mark){const projected=center.clone().project(eye),x=dx+(projected.x+1)*.5*source.width*scale,y=dy+(1-projected.y)*.5*source.height*scale;ctx.strokeStyle='#ffd270';ctx.lineWidth=3;ctx.beginPath();ctx.arc(x,y,11,0,Math.PI*2);ctx.stroke();}
  annotateDevice(ctx,canvas.width,canvas.height,device);return canvas.toDataURL('image/jpeg',.86);
 }
 try{
  ({canvas,ctx}=canvas2d(800,480));
  return {top:shot(new THREE.Vector3(0,70,.01),true),image:shot(new THREE.Vector3(10,7.5,13),false)};
 }finally{disposeOwned(equipment);renderer.render(scene,camera);}
}

function buildingsOf(model){
 if(!Array.isArray(model?.ranges))throw Error('当前地图缺少可用于平面证据图的建筑轮廓。');
 return model.ranges.map(range=>range.building).filter(Boolean);
}

function excludedIds(value){
 const source=Array.isArray(value)?value:value?.buildingIds??value?.ids??[];return new Set(source.map(String));
}

function worldPoint(point){
 if(!point||point.length<2)return null;
 const east=Number(point[0]),north=point.length>=3?-Number(point[2]):Number(point[1]);return Number.isFinite(east)&&Number.isFinite(north)?[east,north]:null;
}

function mapProjection(model,devices,{samples=[],core=null,coreRadiusM=0,width=1400,height=1100}={}){
 const buildings=buildingsOf(model),points=[];
 for(const building of buildings)for(const ring of building.rings??[])for(const point of ring){const p=worldPoint(point);if(p)points.push(p);}
 for(const device of devices){const p=worldPoint(device.position);if(p)points.push(p);}
 for(const sample of samples){const p=worldPoint(sample.position);if(p)points.push(p);}
 const center=worldPoint(core);if(center&&coreRadiusM>0)points.push([center[0]-coreRadiusM,center[1]],[center[0]+coreRadiusM,center[1]],[center[0],center[1]-coreRadiusM],[center[0],center[1]+coreRadiusM]);
 if(!points.length)throw Error('当前地图没有可绘制的建筑、设备或覆盖采样点。');
 let minE=Infinity,maxE=-Infinity,minN=Infinity,maxN=-Infinity;
 for(const [east,north] of points){minE=Math.min(minE,east);maxE=Math.max(maxE,east);minN=Math.min(minN,north);maxN=Math.max(maxN,north);}
 const span=Math.max(100,maxE-minE,maxN-minN)*1.1,cx=(minE+maxE)/2,cy=(minN+maxN)/2,scale=Math.min((width-90)/span,(height-190)/span);
 return {buildings,scale,project:(east,north)=>[width/2+(east-cx)*scale,(height-100)/2-(north-cy)*scale+15],center};
}

function drawMapBase(ctx,projection,exclusions){
 const {buildings,project}=projection;
 ctx.fillStyle='#f5f7fa';ctx.fillRect(0,0,ctx.canvas.width,ctx.canvas.height);
 for(const building of buildings){
  const ring=building.rings?.[0]??[];let started=false;ctx.beginPath();
  for(const raw of ring){const p=worldPoint(raw);if(!p)continue;const [x,y]=project(...p);if(started)ctx.lineTo(x,y);else{ctx.moveTo(x,y);started=true;}}
  if(!started)continue;ctx.closePath();ctx.fillStyle=exclusions.has(String(building.id))?'#d86b76':'#c8d0d7';ctx.fill();ctx.strokeStyle='rgba(63,78,90,.35)';ctx.lineWidth=1;ctx.stroke();
 }
}

function drawScaleNorth(ctx,projection){
 const {scale}=projection,width=ctx.canvas.width,height=ctx.canvas.height;
 const desired=145/Math.max(scale,1e-9),power=10**Math.floor(Math.log10(desired)),length=[1,2,5,10].map(v=>v*power).find(v=>v>=desired)??10*power,bar=length*scale,x=30,y=height-116;
 ctx.strokeStyle='#142b38';ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x+bar,y);ctx.moveTo(x,y-6);ctx.lineTo(x,y+6);ctx.moveTo(x+bar,y-6);ctx.lineTo(x+bar,y+6);ctx.stroke();ctx.font='15px sans-serif';ctx.fillStyle='#142b38';ctx.fillText(length>=1000?`${length/1000} km`:`${length} m`,x+bar+9,y+5);
 ctx.font='bold 18px sans-serif';ctx.fillText('北',width-58,39);ctx.beginPath();ctx.moveTo(width-49,83);ctx.lineTo(width-49,48);ctx.stroke();ctx.fillStyle='#142b38';ctx.beginPath();ctx.moveTo(width-49,38);ctx.lineTo(width-57,54);ctx.lineTo(width-41,54);ctx.closePath();ctx.fill();
}

function drawLegend(ctx,items){
 const y=ctx.canvas.height-65;ctx.fillStyle='#fff';ctx.fillRect(0,y-16,ctx.canvas.width,81);ctx.strokeStyle='#d0d5dd';ctx.beginPath();ctx.moveTo(0,y-16);ctx.lineTo(ctx.canvas.width,y-16);ctx.stroke();
 let x=24;ctx.font='16px sans-serif';for(const [color,label] of items){ctx.fillStyle=color;ctx.fillRect(x,y,18,14);ctx.fillStyle='#263c47';ctx.fillText(label,x+25,y+13);x+=35+ctx.measureText(label).width+28;}
}

function drawEvidenceTitle(ctx,title,device,conditionId,subtitle){
 ctx.fillStyle='rgba(255,255,255,.94)';ctx.fillRect(18,16,Math.min(ctx.canvas.width-100,790),66);ctx.fillStyle='#173544';ctx.font='bold 22px sans-serif';ctx.fillText(`${title} · ${device.name??device.id} · ${device.id}`,30,43);ctx.font='15px sans-serif';ctx.fillStyle='#4b626d';ctx.fillText(`工况 ${conditionId} · ${subtitle}`,30,68);
}

export function captureDeviceLayout({model,device,devices,buildingExclusions=[],core=null,coreRadiusM=0,conditionId=''}){
 if(!device?.position?.every(Number.isFinite)||!Array.isArray(devices)||!devices.some(item=>item.id===device.id))throw Error('部署平面图需要当前方案中的真实目标设备。');
 const {canvas,ctx}=canvas2d(1400,1100),projection=mapProjection(model,devices,{core,coreRadiusM,width:1400,height:1100}),exclusions=excludedIds(buildingExclusions);
 drawMapBase(ctx,projection,exclusions);
 if(projection.center&&coreRadiusM>0){const [x,y]=projection.project(...projection.center);ctx.strokeStyle='#1f6f8b';ctx.lineWidth=3;ctx.setLineDash([12,7]);ctx.beginPath();ctx.arc(x,y,coreRadiusM*projection.scale,0,Math.PI*2);ctx.stroke();ctx.setLineDash([]);ctx.fillStyle='#101828';ctx.fillRect(x-5,y-5,10,10);}
 for(const item of devices){
  const point=worldPoint(item.position);if(!point)continue;const [x,y]=projection.project(...point),selected=item.id===device.id,mobile=item.mobileRepair||String(item.installation??'').includes('车');
  if(selected){ctx.strokeStyle='#c62828';ctx.lineWidth=5;ctx.beginPath();ctx.arc(x,y,16,0,Math.PI*2);ctx.stroke();}
  ctx.fillStyle=selected?'#c62828':mobile?'#c27300':'#0b6b4f';ctx.strokeStyle='#fff';ctx.lineWidth=2;ctx.beginPath();ctx.arc(x,y,selected?9:6,0,Math.PI*2);ctx.fill();ctx.stroke();
  ctx.font=selected?'bold 17px sans-serif':'13px sans-serif';ctx.fillStyle='#172d38';ctx.fillText(item.code??item.id,x+11,y-10);
 }
 drawScaleNorth(ctx,projection);drawLegend(ctx,[['#0b6b4f','固定站'],['#c27300','车载站'],['#d86b76','禁部署建筑'],['#1f6f8b','核心统计圈'],['#c62828','目标设备']]);
 drawEvidenceTitle(ctx,'当前方案部署平面图',device,conditionId,'全部真实点位，红圈突出本设备');return canvas.toDataURL('image/jpeg',.9);
}

export function captureDeviceCoverage({model,device,samples,coverageMask,buildingExclusions=[],core=null,coreRadiusM=0,conditionId=''}){
 if(!device?.position?.every(Number.isFinite))throw Error('二维覆盖图需要设备真实点位。');
 if(!Array.isArray(samples)||!samples.length||(!Array.isArray(coverageMask)&&!ArrayBuffer.isView(coverageMask))||coverageMask.length!==samples.length)throw Error(`设备 ${device.id} 缺少与采样清单一一对应的真实覆盖掩膜。`);
 for(const value of coverageMask)if(![0,1,true,false].includes(value))throw Error(`设备 ${device.id} 的覆盖掩膜只能包含 0/1 实判结果。`);
 const {canvas,ctx}=canvas2d(1400,1100),projection=mapProjection(model,[device],{samples,core,coreRadiusM,width:1400,height:1100}),exclusions=excludedIds(buildingExclusions);
 drawMapBase(ctx,projection,exclusions);
 if(projection.center&&coreRadiusM>0){const [x,y]=projection.project(...projection.center);ctx.strokeStyle='#1f6f8b';ctx.lineWidth=2;ctx.setLineDash([10,6]);ctx.beginPath();ctx.arc(x,y,coreRadiusM*projection.scale,0,Math.PI*2);ctx.stroke();ctx.setLineDash([]);}
 const groups=new Map();samples.forEach((sample,index)=>{const point=worldPoint(sample.position);if(!point)throw Error(`覆盖采样 ${index} 缺少有效位置。`);const key=point.join(',');if(!groups.has(key))groups.set(key,[]);groups.get(key).push({sample,index,point});});
 const colors=['#11546c','#267c98','#69b2cd','#805aa5'];
 for(const entries of groups.values()){
  entries.sort((a,b)=>(a.sample.agl??0)-(b.sample.agl??0));entries.forEach(({sample,index,point},layer)=>{
   const [x,y]=projection.project(...point),hit=Boolean(coverageMask[index]),distance=Math.hypot(point[0]-device.position[0],point[1]+device.position[2]);
   ctx.strokeStyle=hit?colors[Math.min(3,Math.floor(distance/1000))]:'#7c858d';ctx.fillStyle=ctx.strokeStyle;ctx.lineWidth=2;ctx.beginPath();ctx.arc(x,y,4+layer*3,0,Math.PI*2);if(layer===0)ctx.fill();else ctx.stroke();
   if(!hit&&layer===0){ctx.strokeStyle='#fff';ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(x-3,y-3);ctx.lineTo(x+3,y+3);ctx.moveTo(x+3,y-3);ctx.lineTo(x-3,y+3);ctx.stroke();}
  });
 }
 const [x,y]=projection.project(device.position[0],-device.position[2]);ctx.fillStyle='#c62828';ctx.strokeStyle='#fff';ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(x,y-13);ctx.lineTo(x-11,y+9);ctx.lineTo(x+11,y+9);ctx.closePath();ctx.fill();ctx.stroke();ctx.font='bold 17px sans-serif';ctx.fillStyle='#a61b1b';ctx.fillText(`${device.name??device.id} / ${device.id}`,x+17,y-12);
 drawScaleNorth(ctx,projection);const covered=Array.from(coverageMask).filter(Boolean).length;
 drawLegend(ctx,[[colors[0],'实判覆盖 <1km'],[colors[1],'1–2km'],[colors[2],'2–3km'],[colors[3],'>3km'],['#7c858d','未覆盖 / 遮挡'],['#d86b76','禁部署建筑']]);
 drawEvidenceTitle(ctx,'单设备真实二维覆盖图',device,conditionId,`逐采样实判 ${covered}/${samples.length}；同心环区分高度层，非通用扇形`);return canvas.toDataURL('image/jpeg',.9);
}

/** Complete, identity-bound evidence for the new formal report UI integration. */
export function captureDeviceEvidence({model,renderer,scene,camera,device,devices,identity,samples,coverageMask,buildingExclusions=[],core=null,coreRadiusM=0}){
 if(!identity||identity.deviceId&&identity.deviceId!==device?.id)throw Error('三维证据身份与目标设备不一致。');
 const options={model,device,devices,buildingExclusions,core,coreRadiusM,conditionId:identity?.conditionId};
 const layout=captureDeviceLayout(options),coverage=captureDeviceCoverage({...options,samples,coverageMask});
 const covered=Array.from(coverageMask).filter(Boolean).length;
 const threeD=captureSceneOrDevice({model,renderer,scene,camera,device:{...device,coverageText:`当前工况实判覆盖 ${covered}/${samples.length} 个采样`}});
 return createDeviceEvidence({identity,deviceId:device.id,layout,coverage,threeD});
}

export async function capturePlatformPanel({element,identity,panel,title}){
 if(!element?.getBoundingClientRect)throw Error(`平台截图 ${panel} 缺少真实界面元素。`);
 const rect=element.getBoundingClientRect();if(rect.width<2||rect.height<2)throw Error(`平台截图 ${panel} 的界面不可见。`);
 const imported=await import('html2canvas/dist/html2canvas.esm.js');
 const html2canvas=typeof imported.default==='function'?imported.default:
  typeof imported.default?.default==='function'?imported.default.default:imported;
 if(typeof html2canvas!=='function')throw Error('DOM 截图模块未提供可调用函数。');
 const captured=await html2canvas(element,{backgroundColor:'#0b1b25',logging:false,useCORS:true,
  scale:Math.min(2,1600/Math.max(1,rect.width)),scrollX:0,scrollY:0});
 if(captured.width<2||captured.height<2)throw Error(`平台截图 ${panel} 没有有效像素。`);
 const pixels=captured.getContext('2d').getImageData(0,0,captured.width,captured.height).data,colors=new Set();
 for(let i=0;i<pixels.length;i+=64)colors.add(`${pixels[i]>>4},${pixels[i+1]>>4},${pixels[i+2]>>4}`);
 if(colors.size<2)throw Error(`平台截图 ${panel} 缺少可辨识的界面内容。`);
 const {canvas,ctx}=canvas2d(captured.width,captured.height+64);
 ctx.fillStyle='#102731';ctx.fillRect(0,0,canvas.width,64);ctx.fillStyle='#f3f8fa';ctx.font='bold 24px sans-serif';
 ctx.fillText(`${title} · ${identity.sceneName??identity.sceneId}`,22,28);
 ctx.font='16px sans-serif';ctx.fillStyle='#b8d2db';ctx.fillText(`${identity.planId} · ${identity.conditionId} · ${identity.runId}`,22,51);
 ctx.drawImage(captured,0,64);
 return {...identity,deviceId:null,kind:'platform',panel,title,image:canvas.toDataURL('image/jpeg',.9)};
}
