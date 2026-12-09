import * as THREE from 'three';

// Simplified police-car icon for the km-scale map. +Z forward, +Y up.
export function createFleetVehicle(name='调度警车'){
 const car=new THREE.Group();car.name=name;
 const box=new THREE.BoxGeometry();
 const palette=new Map();
 function part(name,color,x,y,z,sx,sy,sz){
  if(!palette.has(color))palette.set(color,new THREE.MeshBasicMaterial({color,depthTest:false,depthWrite:false,toneMapped:false}));
  const mesh=new THREE.Mesh(box,palette.get(color));mesh.name=name;
  mesh.position.set(x,y,z);mesh.scale.set(sx,sy,sz);car.add(mesh);return mesh;
 }
 part('车身',0xe8ebeb,0,.55,0,1.7,.6,3.8);
 part('驾驶室',0x24558f,0,1.02,-.15,1.35,.5,1.9);
 part('车顶灯座',0xf2f4f3,0,1.34,-.15,1.05,.08,.9);
 part('红灯',0xe54154,-.24,1.4,-.15,.4,.14,.24);
 part('蓝灯',0x388fe7,.24,1.4,-.15,.4,.14,.24);
 return {car,dispose(){box.dispose();for(const material of palette.values())material.dispose();}};
}
