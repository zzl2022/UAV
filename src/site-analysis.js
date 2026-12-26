// Shared adapter: turn a GBA site (JSON + meta) into the city/terrain shape
// used by the planning and task3 analysis pipelines.

export function enuToEcefMatrix(center){
 const lon=center[0]*Math.PI/180,lat=center[1]*Math.PI/180,h=0;
 const a=6378137,e2=6.6943799901413165e-3;
 const N=a/Math.sqrt(1-e2*Math.sin(lat)**2);
 const x=(N+h)*Math.cos(lat)*Math.cos(lon);
 const y=(N+h)*Math.cos(lat)*Math.sin(lon);
 const z=(N*(1-e2)+h)*Math.sin(lat);
 const east=[-Math.sin(lon),Math.cos(lon),0];
 const north=[-Math.sin(lat)*Math.cos(lon),-Math.sin(lat)*Math.sin(lon),Math.cos(lat)];
 const up=[Math.cos(lat)*Math.cos(lon),Math.cos(lat)*Math.sin(lon),Math.sin(lat)];
 return [east[0],east[1],east[2],0,north[0],north[1],north[2],0,up[0],up[1],up[2],0,x,y,z,1];
}

export function siteCoreBuildings(meta){
 if(Array.isArray(meta?.coreBuildings))return meta.coreBuildings;
 return meta?.coreBuilding?[meta.coreBuilding]:[];
}

export function coreFootprintBounds(cores){
 let west=Infinity,east=-Infinity,south=Infinity,north=-Infinity,bottom=Infinity,top=-Infinity;
 for(const building of cores){
  const ring=building.rings?.[0];
  if(!ring?.length)continue;
  const base=ring[0][1];
  bottom=Math.min(bottom,base);top=Math.max(top,base+Math.max(0,Number(building.height)||0));
  for(const [x,,z] of ring){
   west=Math.min(west,x);east=Math.max(east,x);south=Math.min(south,z);north=Math.max(north,z);
  }
 }
 if(!Number.isFinite(west))return null;
 return {west,east,south,north,x:(west+east)/2,z:(south+north)/2,bottom,top,
  size:Math.max(east-west,north-south,30)};
}

export function siteAnalysisMetadata(meta,site){
 const coreBuildings=siteCoreBuildings(meta),coreName=meta?.coreName??coreBuildings[0]?.name??null;
 if(meta?.custom||meta?.meshType==='json'){
  return {...meta,name:site?.label??meta.name,sourceFeatures:meta.buildingCount,coreBuildings,coreName};
 }
 const center=meta?.center??[0,0];
 return {
  name:site?.label??meta?.name??meta?.shortName??'站点场景',
  origin:[center[0],center[1],0],
  coordinateSystem:'local metric [east, up, -north]; site local_tmerc',
  ecefTransform:enuToEcefMatrix(center),
  sourceFeatures:meta?.buildingCount??0,
  minHeight:meta?.minHeight??0,
  maxHeight:meta?.maxHeight??0,
  sources:{site:meta?.rawSha256??meta?.name??site?.base??'site'},
  coreBuilding:meta?.coreBuilding??null,
  coreBuildings,coreName,
  terrain:{min:0,max:0,resolution:null,bounds:meta?.localBounds??null},
 };
}

// Scope bounds for a tiled city (e.g. Qingdao): task3/planning workers only load
// building blocks around the requested scope and keep the global DEM terrain.
export function tiledAnalysisBounds(meta,settings,input){
 const cores=siteCoreBuildings(meta),cb=coreFootprintBounds(cores);
 const inputCore=Array.isArray(input?.core)&&input.core.length>=2?input.core:null;
 const center=inputCore??(cb?[cb.x,cb.top,cb.z]:[0,0,0]);
 const scope=settings?.scope??(input?'custom':'core');
 if(scope==='city')return null;
 let width=2400,depth=2400;
 if(scope==='custom'){width=Number(settings?.scopeWidthM)||2400;depth=Number(settings?.scopeDepthM)||2400;}
 let west=center[0]-width/2,east=center[0]+width/2,south=center[2]-depth/2,north=center[2]+depth/2;
 const points=[];
 if(Array.isArray(input?.waypoints))for(const p of input.waypoints)if(Array.isArray(p)&&p.length>=2)points.push([p[0],p[2]]);
 for(const [x,z] of points){west=Math.min(west,x-500);east=Math.max(east,x+500);south=Math.min(south,z-500);north=Math.max(north,z+500);}
 return {west,east,south,north,core:[center[0],center[1]??0,center[2]],scope};
}

const tiledStatic=new Map();
function cachedJSON(url){
 if(!tiledStatic.has(url)){tiledStatic.set(url,fetch(url).then(response=>{if(!response.ok)throw Error(`站点数据加载失败：HTTP ${response.status}`);return response.json();}).catch(error=>{tiledStatic.delete(url);throw error;}));}
 return tiledStatic.get(url);
}
async function loadTiledCity(site,baseURL,{settings=null,input=null}={}){
 const root=new URL(site.root??'./',baseURL);
 const manifestURL=new URL(site.blocks,baseURL).href,metaURL=new URL(site.meta,baseURL).href,terrainURL=new URL(site.terrain,baseURL).href;
 const [manifest,meta,terrain]=await Promise.all([cachedJSON(manifestURL),cachedJSON(metaURL),cachedJSON(terrainURL)]);
 const bounds=tiledAnalysisBounds(meta,settings,input);
 const margin=2000;
 const expanded=bounds?{west:bounds.west-margin,east:bounds.east+margin,south:bounds.south-margin,north:bounds.north+margin}:null;
 const blocks=manifest.blocks.filter(block=>{
  if(!block.buildingFile||!block.buildingCount)return false;
  if(!expanded)return true;
  const [minX,maxX,minZ,maxZ]=block.nominalBounds;
  return !(maxX<expanded.west||minX>expanded.east||maxZ<expanded.south||minZ>expanded.north);
 });
 const payloads=await Promise.all(blocks.map(block=>fetch(new URL(block.buildingFile,root)).then(response=>{if(!response.ok)throw Error(`建筑明细加载失败：HTTP ${response.status}`);return response.json();})));
 const buildings=[];
 for(const payload of payloads)for(const building of payload.buildings??[]){
  if(!expanded){buildings.push(building);continue;}
  const ring=building.rings?.[0];if(!ring?.length)continue;
  let x=0,z=0;for(const point of ring){x+=point[0];z+=point[2];}x/=ring.length;z/=ring.length;
  if(x>=expanded.west&&x<=expanded.east&&z>=expanded.south&&z<=expanded.north)buildings.push(building);
 }
 if(!buildings.length)throw Error('选定范围内没有建筑数据');
 const metadata=siteAnalysisMetadata(meta,site);
 return {city:{metadata,buildings},terrain,meta,analysisBounds:bounds};
}

export async function loadSiteCity(site,baseURL,loadOptions={}){
 if(site?.tiled)return loadTiledCity(site,baseURL,loadOptions);
 const base=new URL(`${site.base}.json`,baseURL);
 const metaURL=new URL(site.meta??`${site.base}-meta.json`,baseURL);
 const options=site.custom?{cache:'no-store'}:undefined;
 const [meta,data]=await Promise.all([
  fetch(metaURL,options).then(response=>{if(!response.ok)throw Error(`站点元数据加载失败：HTTP ${response.status}`);return response.json();}),
  fetch(base,options).then(response=>{if(!response.ok)throw Error(`站点建筑数据加载失败：HTTP ${response.status}`);return response.json();}),
 ]);
 if(meta.custom||meta.meshType==='json'){
  if(!Array.isArray(data.buildings)||!data.buildings.length||data.buildings.length!==meta.buildingCount){
   throw Error('建筑明细数量与自定义模型不一致');
  }
  const terrainURL=new URL(`${site.base.replace(/-gba$/,'')}-terrain.json`,baseURL);
  const response=await fetch(terrainURL);
  if(!response.ok)throw Error(`自定义模型地形加载失败：HTTP ${response.status}`);
  const terrain=await response.json();
  if(!terrain.positions?.length||!terrain.indices?.length)throw Error('自定义模型缺少有效地形网格');
  return {city:{metadata:siteAnalysisMetadata(meta,site),buildings:data.buildings},terrain,meta};
 }
 const [x0,x1,z0,z1]=meta.localBounds;
 const terrain={
  positions:[x0,0,z0,x1,0,z0,x1,0,z1,x0,0,z1],
  indices:[0,2,1,0,3,2],
  uvs:[0,1,1,1,1,0,0,0],
  rows:1,cols:1,min:0,max:0,resolution:null,bounds:meta.localBounds,
 };
 return {city:{metadata:siteAnalysisMetadata(meta,site),buildings:data.buildings},terrain,meta};
}
