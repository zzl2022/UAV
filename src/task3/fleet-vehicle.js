import * as THREE from 'three';

// Model axes are +Z forward, +Y up. All body panels use one unit box.
export function createFleetVehicle(name='历史警车'){
 const car=new THREE.Group();car.name=name;
 const box=new THREE.BoxGeometry(),tire=new THREE.CylinderGeometry(.36,.36,.22,12);
 const palette=new Map();
 function part(name,geometry,color,x,y,z,sx=1,sy=1,sz=1){
  if(!palette.has(color))palette.set(color,new THREE.MeshBasicMaterial({color}));
  const mesh=new THREE.Mesh(geometry,palette.get(color));mesh.name=name;
  mesh.position.set(x,y,z);mesh.scale.set(sx,sy,sz);car.add(mesh);return mesh;
 }
 part('车身',box,0xe8ebeb,0,.77,0,1.88,.79,4.65);
 part('警务蓝侧带',box,0x24558f,0,.82,0,1.90,.19,4.4);
 part('驾驶室',box,0x354e61,0,1.39,-.1,1.62,.63,2.35);
 part('车顶',box,0xf2f4f3,0,1.73,-.1,1.67,.1,2.4);
 for(const x of [-.93,.93])for(const z of [-1.43,1.43])part('车轮',tire,0x24282b,x,.36,z).rotation.z=Math.PI/2;
 part('设备支架',box,0x344958,0,1.88,-.56,1.18,.19,.49);
 part('红灯',box,0xe54154,-.36,1.91,.63,.69,.19,.3);
 part('蓝灯',box,0x388fe7,.36,1.91,.63,.69,.19,.3);
 return {car,dispose(){box.dispose();tire.dispose();for(const m of palette.values())m.dispose();}};
}
