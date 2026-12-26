// Qingdao city tiled site: per-block DEM terrain + high-resolution imagery +
// full-detail GBA buildings, loaded progressively from the camera outward and
// retained once loaded.
import * as THREE from 'three';
import {buildCityGeometry, buildTerrainGeometry} from './model.js';

async function fetchJSON(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return response.json();
}

export async function createTiledSite({site, baseURL, renderer, onBlockLoaded, onBlockError}) {
  const root = new URL(site.root ?? './', baseURL);
  const manifestURL = new URL(site.blocks, baseURL);
  const manifest = await fetchJSON(manifestURL, {cache: 'no-store'});
  const blocks = manifest.blocks.map(block => {
    const [minX, maxX, minZ, maxZ] = block.localBounds;
    const minY = Math.min(0, Number(block.terrainMin) || 0) - 10;
    const maxY = Math.max(80, (Number(block.terrainMax) || 0) + (Number(block.maxHeight) || 0) + 20);
    const box = new THREE.Box3(
      new THREE.Vector3(minX, minY, minZ),
      new THREE.Vector3(maxX, maxY, maxZ));
    return {...block, box, state: 'idle', groundMesh: null, buildingMesh: null, ranges: []};
  });
  const coreBlockId = site.coreBlock ?? manifest.coreBlock ?? blocks[0]?.id;

  const group = new THREE.Group();
  group.name = 'Qingdao_Tiled_DEM';
  const terrainGroup = new THREE.Group();
  terrainGroup.name = 'Qingdao_Block_Terrain';
  const buildingsGroup = new THREE.Group();
  buildingsGroup.name = 'Qingdao_Block_Buildings';
  group.add(terrainGroup, buildingsGroup);

  const totalBounds = new THREE.Box3();
  for (const block of blocks) {
    if (!block.localBounds) continue;
    totalBounds.union(block.box);
  }

  // Hidden full-extent marker inside the site group: the HUD's group target
  // expands to this box, so the holographic square always frames the whole
  // Qingdao map (including the 5 km seaward band), even when only the core
  // block is rendered initially.
  {
    const {min, max} = totalBounds;
    const y = 0;
    const corners = [
      new THREE.Vector3(min.x, y, min.z), new THREE.Vector3(max.x, y, min.z),
      new THREE.Vector3(max.x, y, max.z), new THREE.Vector3(min.x, y, max.z),
    ];
    const points = [];
    for (let i = 0; i < 4; i++) points.push(corners[i], corners[(i + 1) % 4]);
    const boundsGeometry = new THREE.BufferGeometry().setFromPoints(points);
    boundsGeometry.computeBoundingBox();
    const boundsMarker = new THREE.LineSegments(
      boundsGeometry, new THREE.LineBasicMaterial({visible: false}));
    boundsMarker.name = 'Full_Extent_HudBounds';
    group.add(boundsMarker);
  }

  const layers = {buildings: true, terrain: true, imagery: true};
  const coreData = {terrain: null, buildings: []};
  let loadingId = null;
  let lastCheck = 0;
  let lastBlockLoaded = null;
  const failed = new Map();

  function applyBlockLayers(block) {
    if (block.groundMesh) {
      block.groundMesh.visible = layers.terrain;
      const texture = block.groundMesh.userData.textureMaterial;
      const plain = block.groundMesh.userData.plainMaterial;
      const material = layers.imagery && texture ? texture : plain;
      if (block.groundMesh.material !== material) block.groundMesh.material = material;
    }
    if (block.buildingMesh) block.buildingMesh.visible = layers.buildings;
  }

  function applyLayers(next = {}) {
    Object.assign(layers, next);
    for (const block of blocks) if (block.state === 'loaded') applyBlockLayers(block);
  }

  async function loadBlock(block) {
    if (!block || block.state === 'loading' || block.state === 'loaded') return;
    block.state = 'loading';
    loadingId = block.id;
    block.startedAt = performance.now();
    try {
      const [terrain, texture, buildingData] = await Promise.all([
        fetchJSON(new URL(block.terrainFile, root)),
        block.imageryFile
          ? new THREE.TextureLoader().loadAsync(new URL(block.imageryFile, root).href)
          : Promise.resolve(null),
        block.buildingFile
          ? fetchJSON(new URL(block.buildingFile, root))
          : Promise.resolve(null),
      ]);
      if (texture) {
        texture.colorSpace = THREE.SRGBColorSpace;
        texture.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
      }
      const groundGeometry = buildTerrainGeometry(terrain);
      groundGeometry.computeBoundingBox();
      const textureMaterial = texture ? new THREE.MeshBasicMaterial({map: texture, side: THREE.DoubleSide}) : null;
      const plainMaterial = new THREE.MeshStandardMaterial({color: 0x243d46, roughness: 1, side: THREE.DoubleSide});
      const groundMesh = new THREE.Mesh(groundGeometry, textureMaterial ?? plainMaterial);
      groundMesh.name = `Qingdao_Ground_${block.id}`;
      groundMesh.userData = {blockId: block.id, textureMaterial, plainMaterial, terrainMin: block.terrainMin, terrainMax: block.terrainMax};
      terrainGroup.add(groundMesh);

      let buildingMesh = null;
      let ranges = [];
      if (buildingData?.buildings?.length) {
        const built = buildCityGeometry(buildingData.buildings);
        ranges = built.ranges;
        buildingMesh = new THREE.Mesh(
          built.geometry,
          new THREE.MeshStandardMaterial({color: 0xc6ccd4, roughness: 0.95, side: THREE.DoubleSide}));
        buildingMesh.name = `Qingdao_Buildings_${block.id}`;
        buildingMesh.userData = {blockId: block.id, buildingCount: buildingData.buildings.length};
        buildingsGroup.add(buildingMesh);
      }
      block.groundMesh = groundMesh;
      block.buildingMesh = buildingMesh;
      block.ranges = ranges;
      block.state = 'loaded';
      block.loadedAt = performance.now();
      block.loadMs = Math.round(block.loadedAt - block.startedAt);
      if (block.id === coreBlockId) {
        coreData.terrain = terrain;
        coreData.buildings = buildingData?.buildings ?? [];
      }
      lastBlockLoaded = block.id;
      if (loadingId === block.id) loadingId = null;
      applyBlockLayers(block);
      onBlockLoaded?.(block);
    } catch (error) {
      block.state = 'idle';
      failed.set(block.id, (failed.get(block.id) || 0) + 1);
      onBlockError?.(block, error);
      console.warn(`青岛市瓦片 ${block.id} 加载失败`, error);
    } finally {
      if (loadingId === block.id) loadingId = null;
    }
  }

  async function loadBlockById(id) {
    const block = blocks.find(item => item.id === id);
    if (!block) throw new Error(`缺少青岛市瓦片 ${id}`);
    await loadBlock(block);
    if (block.state !== 'loaded') throw new Error(`青岛市瓦片 ${id} 加载失败`);
    return block;
  }

  async function loadInitial() {
    const block = blocks.find(item => item.id === coreBlockId) ?? blocks[0];
    if (!block) throw new Error('青岛市模型没有任何瓦片');
    await loadBlockById(block.id);
    return block;
  }

  const _corner = new THREE.Vector3();
  const _viewDir = new THREE.Vector3();
  const _ray = new THREE.Ray();

  // A block is visible when the camera is over it, the view-centre ray hits it,
  // or any of its 8 corners projects inside the viewport.  (Frustum.intersectsBox
  // gives false positives for these huge 48 km blocks next to a close camera.)
  function blockVisible(camera, block) {
    const box = block.box;
    const pos = camera.position;
    if (pos.x >= box.min.x && pos.x <= box.max.x && pos.z >= box.min.z && pos.z <= box.max.z) return true;
    camera.getWorldDirection(_viewDir);
    _ray.origin.copy(pos);
    _ray.direction.copy(_viewDir);
    if (_ray.intersectBox(box, _corner)) return true;
    for (const x of [box.min.x, box.max.x]) {
      for (const y of [box.min.y, box.max.y]) {
        for (const z of [box.min.z, box.max.z]) {
          _corner.set(x, y, z).project(camera);
          if (_corner.z >= -1 && _corner.z <= 1 &&
              Math.abs(_corner.x) <= 1.05 && Math.abs(_corner.y) <= 1.05) return true;
        }
      }
    }
    return false;
  }

  function update(camera) {
    if (!camera || loadingId) return;
    const now = performance.now();
    if (now - lastCheck < 140) return;
    lastCheck = now;
    camera.updateMatrixWorld();
    const candidates = [];
    for (const block of blocks) {
      if (block.state !== 'idle') continue;
      if (failed.has(block.id) && now - (block.failedAt ?? 0) < 8000) continue;
      if (!blockVisible(camera, block)) continue;
      const distance = block.box.distanceToPoint(camera.position);
      candidates.push({block, distance});
    }
    if (!candidates.length) return;
    candidates.sort((a, b) => a.distance - b.distance);
    const next = candidates[0];
    next.block.failedAt = now;
    loadBlock(next.block);
  }

  function findBlock(id) {
    return blocks.find(block => block.id === id) ?? null;
  }

  return {
    group, terrainGroup, buildingsGroup, manifest, meta: null,
    blocks, totalBounds, coreBlockId,
    get loadedCount() { return blocks.filter(block => block.state === 'loaded').length; },
    get totalCount() { return blocks.length; },
    get loadingId() { return loadingId; },
    get lastBlockLoaded() { return lastBlockLoaded; },
    get loadedBlockIds() { return blocks.filter(block => block.state === 'loaded').map(block => block.id); },
    getFailed() { return [...failed.entries()]; },
    loadBlockById, loadInitial, update, applyLayers,
    getCoreData() { return coreData; },
    getBlockBox(id) {
      const block = findBlock(id);
      return block ? block.box.clone() : null;
    },
    getBlockCenter(id) {
      const block = findBlock(id);
      if (!block) return null;
      const [minX, maxX, minZ, maxZ] = block.localBounds;
      return new THREE.Vector3((minX + maxX) / 2, (block.terrainMin + block.terrainMax) / 2, (minZ + maxZ) / 2);
    },
  };
}
