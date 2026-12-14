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

export const vehicleLabel=index=>'警车 '+String(index+1).padStart(2,'0');

// One screen-facing sprite keeps the text and car at the same aspect ratio at any zoom.
export function policeMarker(index=null){
 const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');
 const withLabel=index!==null;
 canvas.width=withLabel?480:192;canvas.height=withLabel?256:144;
 const texture=new THREE.CanvasTexture(canvas);
 texture.colorSpace=THREE.SRGBColorSpace;
 const marker=new THREE.Sprite(new THREE.SpriteMaterial({map:texture,depthTest:false,depthWrite:false,
  transparent:true,sizeAttenuation:false,toneMapped:false}));
 marker.renderOrder=68;
 const height=withLabel ? .067 : .038;
 marker.scale.set(height*canvas.width/canvas.height,height,1);
 marker.center.set(.5,72/canvas.height);
 const rect=(x,y,w,h,r,color)=>{
  ctx.fillStyle=color;ctx.beginPath();ctx.roundRect(x,y,w,h,r);ctx.fill();
 };
 let last=null;
 function draw(moving=false){
  if(last===moving)return;
  last=moving;
  ctx.clearRect(0,0,canvas.width,canvas.height);
  if(withLabel){
   rect(4,5,472,100,26,'#0b202ef5');
   ctx.lineWidth=4;ctx.strokeStyle=moving?'#56e7cd':'#91cef9';ctx.stroke();
   ctx.font='bold 46px "Microsoft YaHei", sans-serif';
   ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillStyle='#f3fbff';
   ctx.fillText(vehicleLabel(index)+(moving?' · 行驶中':' · 停留'),240,57);
  }
  ctx.save();ctx.translate(canvas.width/2,canvas.height-72);
  ctx.strokeStyle='#0c2238';ctx.lineWidth=9;ctx.lineJoin='round';
  ctx.fillStyle='#f6fbff';ctx.beginPath();ctx.moveTo(-76,32);ctx.lineTo(-76,-8);
  ctx.lineTo(-53,-18);ctx.lineTo(-32,-48);ctx.lineTo(28,-48);ctx.lineTo(53,-18);
  ctx.lineTo(78,-7);ctx.lineTo(78,32);ctx.closePath();ctx.fill();ctx.stroke();
  rect(-27,-64,27,15,5,'#ff4856');rect(1,-64,27,15,5,'#268bff');
  rect(-32,-39,26,22,4,'#183e64');rect(2,-39,28,22,4,'#183e64');
  rect(-72,0,146,15,2,'#186bca');rect(57,-5,17,13,4,'#ffdc75');
  for(const x of [-46,46]){
   rect(x-21,13,42,42,21,'#071b2e');rect(x-10,24,20,20,10,'#dbe9f6');
  }
  ctx.restore();texture.needsUpdate=true;
 }
 draw();
 return {marker,draw,dispose(){texture.dispose();marker.material.dispose();}};
}
