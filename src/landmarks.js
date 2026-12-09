import * as THREE from 'three';
import {coreFootprintBounds,siteCoreBuildings} from './site-analysis.js';

export function museumLandmark(city){
 const cores=siteCoreBuildings(city.metadata),bounds=coreFootprintBounds(cores);
 if(bounds){
  return {name:city.metadata.coreName??cores[0]?.name??'核心建筑',buildingIds:cores.map(core=>core.id),
   position:[bounds.x,bounds.top,bounds.z],source:'核心建筑元数据'};
 }
 if(city.metadata?.coreCleared)return null;
 if(city.metadata?.custom){
  const position=city.metadata.analysisAnchor;
  return position?.length===3?{name:'区域中心',buildingIds:[],position,source:'最接近 DEM 中心的有效地形采样点'}:null;
 }
 const core=city.metadata?.coreBuilding;
 if(core?.rings?.[0]?.length){
  const points=core.rings[0],xs=points.map(p=>p[0]),zs=points.map(p=>p[2]);
  return {name:core.name??core.shortName??'核心建筑',buildingIds:core.id?[core.id]:[],position:[(Math.min(...xs)+Math.max(...xs))/2,points[0][1]+(Number(core.height)||0),(Math.min(...zs)+Math.max(...zs))/2],source:'站点 coreBuilding 元数据'};
 }
 const buildings=city.buildings.filter(b=>b.name==='河南博物院');
 if(!buildings.length)return null;
 const main=buildings.reduce((a,b)=>b.height>a.height?b:a);
 const points=main.rings[0],xs=points.map(p=>p[0]),zs=points.map(p=>p[2]);
 return {name:'河南博物院',buildingIds:buildings.map(b=>b.id),position:[(Math.min(...xs)+Math.max(...xs))/2,points[0][1]+main.height,(Math.min(...zs)+Math.max(...zs))/2],source:'建筑 DBF.NAME 精确匹配；主楼取最高建筑'};
}

export function mountLandmarks({city,scene,camera,controls,viewport,tweenCamera}){
 let landmark=museumLandmark(city);
 const group=new THREE.Group();group.name='Henan_Museum_Landmark';
 scene.add(group);
 const label=document.createElement('button');label.id='museum-label';label.className='map-landmark';label.hidden=true;viewport.append(label);
 const focus=document.createElement('button');focus.id='museum-focus';focus.textContent='⌖ 定位核心建筑';viewport.parentElement.append(focus);
 const vector=new THREE.Vector3();
 let active=true;

 function clearHighlights(){
  for(const child of [...group.children]){
   child.geometry?.dispose();
   if(Array.isArray(child.material))child.material.forEach(material=>material.dispose());
   else child.material?.dispose();
   group.remove(child);
  }
 }
 function rebuild(){
  clearHighlights();
  landmark=museumLandmark(city);
  if(!landmark){group.visible=false;label.hidden=true;focus.hidden=true;return;}
  for(const building of city.buildings.filter(item=>landmark.buildingIds.includes(item.id))){
   const points=building.rings[0].map(p=>new THREE.Vector3(p[0],p[1]+building.height+0.4,p[2]));
   group.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(points),new THREE.LineBasicMaterial({color:0xffd783,depthTest:false,transparent:true,opacity:0.85})));
  }
  label.textContent=`⌖ ${landmark.name}`;
  label.title=landmark.name;
  focus.textContent=`⌖ 定位${landmark.name}`;
  setActive(active);
 }
 function locate(){
  if(!landmark)return;
  const p=new THREE.Vector3(...landmark.position);
  const position=p.clone().add(new THREE.Vector3(450,500,650));
  if(tweenCamera)tweenCamera(position,p,850);
  else{controls.target.copy(p);camera.position.copy(position);controls.update();}
 }
 label.onclick=locate;focus.onclick=locate;
 function setActive(value){
  active=value;
  const visible=value&&!!landmark;
  group.visible=visible;
  label.hidden=!visible;
  focus.hidden=!visible;
 }
 function update(){
  if(!active||!landmark){label.hidden=true;return;}
  camera.updateMatrixWorld();
  vector.fromArray(landmark.position);vector.y+=25;vector.project(camera);
  const visible=vector.z>=-1&&vector.z<=1&&Math.abs(vector.x)<0.95&&Math.abs(vector.y)<0.92;
  label.hidden=!visible;
  if(visible){label.style.left=`${(vector.x+1)/2*viewport.clientWidth}px`;label.style.top=`${(1-vector.y)/2*viewport.clientHeight}px`;}
 }
 rebuild();
 return {update,get landmark(){return landmark;},setActive,locate,refresh:rebuild};
}
