import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {createTiledSite} from './tiled-site.js';

const ROOT = '/artifacts/qingdao/model/';
const viewport = document.getElementById('viewport');
const select = document.getElementById('block-select');
const loadBtn = document.getElementById('load-block');
const resetBtn = document.getElementById('reset');
const statusEl = document.getElementById('status');
const statsEl = document.getElementById('stats');
const loadingEl = document.getElementById('loading');

const renderer = new THREE.WebGLRenderer({antialias: true, alpha: false});
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.setClearColor(0x061018, 1);
viewport.appendChild(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(42, window.innerWidth / window.innerHeight, 10, 2000000);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.08;
controls.maxPolarAngle = Math.PI * 0.495;
controls.minDistance = 200;
controls.maxDistance = 900000;
scene.add(new THREE.HemisphereLight(0xd9efff, 0x63757b, 2.0));
const sun = new THREE.DirectionalLight(0xffeed5, 2.4);
sun.position.set(-80000, 120000, 60000);
scene.add(sun);

let tiled = null;
let lastBlockLoadedId = null;
const setStatus = (text, error = false) => {
  statusEl.textContent = text;
  statusEl.style.color = error ? '#ff9bb0' : '#ffd783';
};
function updateStats() {
  if (!tiled) return;
  statsEl.textContent = `已加载 ${tiled.loadedCount}/${tiled.totalCount} 个区块 · 共 ${tiled.manifest.totalBuildings.toLocaleString()} 栋建筑`;
  loadingEl.hidden = !tiled.loadingId;
  loadingEl.textContent = tiled.loadingId ? `加载 ${tiled.loadingId}…` : '';
}
function viewForBox(box, top = false) {
  const center = box.getCenter(new THREE.Vector3());
  const size = box.getSize(new THREE.Vector3());
  const span = Math.max(size.x, size.z, size.y) || 1000;
  const position = center.clone().add(new THREE.Vector3(
    top ? 0 : span * 0.66 * 1.3,
    top ? span * 1.55 * 1.3 : span * 1.3,
    top ? 0.001 : span * 0.92 * 1.3));
  return {center, position};
}
function frameBox(box) {
  const view = viewForBox(box);
  controls.target.copy(view.center);
  camera.position.copy(view.position);
  controls.update();
}
function frameInitial() {
  const local = tiled.manifest.coreLocal ?? [0, 0];
  const center = new THREE.Vector3(local[0], 15, local[1]);
  controls.target.copy(center);
  camera.position.copy(center).add(new THREE.Vector3(320, 8000, 640));
  controls.update();
}
function frameBlock(block) {
  const [minX, maxX, minZ, maxZ] = block.localBounds;
  const center = new THREE.Vector3((minX + maxX) / 2, (block.terrainMin + block.terrainMax) / 2, (minZ + maxZ) / 2);
  const span = Math.max(block.tileSizeMeters || 16000, maxX - minX, maxZ - minZ);
  controls.target.copy(center);
  camera.position.copy(center).add(new THREE.Vector3(span * 0.2, span * 1.15, span * 0.35));
  controls.update();
}

async function init() {
  try {
    tiled = await createTiledSite({
      site: {root: ROOT, blocks: ROOT + 'blocks/manifest.json'},
      baseURL: location.origin,
      renderer,
      onBlockLoaded: block => {
        lastBlockLoadedId = block.id;
        updateStats();
        setStatus(`已加载 ${block.id}：${block.buildingCount.toLocaleString()} 栋，DEM ${block.terrainMin}–${block.terrainMax} m`);
      },
      onBlockError: (block, error) => setStatus(`区块 ${block.id} 加载失败：${error.message}`, true),
    });
    scene.add(tiled.group);
    await tiled.loadInitial();
    frameInitial();
    select.innerHTML = '';
    for (const block of [...tiled.blocks].sort((a, b) => b.buildingCount - a.buildingCount)) {
      const option = document.createElement('option');
      option.value = block.id;
      option.textContent = `${block.id} · ${block.buildingCount.toLocaleString()} 栋`;
      select.append(option);
    }
    select.value = tiled.coreBlockId;
    loadBtn.onclick = async () => {
      const block = tiled.blocks.find(item => item.id === select.value);
      if (!block) return;
      select.disabled = true;
      setStatus(`正在加载 ${block.id}…`);
      try {
        await tiled.loadBlockById(block.id);
        frameBlock(block);
        updateStats();
      } catch (error) {
        setStatus(`加载失败：${error.message}`, true);
      } finally {
        select.disabled = false;
      }
    };
    resetBtn.onclick = () => {
      frameBox(tiled.totalBounds);
      setStatus('全域视角：按摄像头由近及远逐步加载并保留已渲染区块。');
    };
    updateStats();
    setStatus('初始镜头位于奥林匹克帆船中心所在区块。');
  } catch (error) {
    console.error(error);
    setStatus(`初始化失败：${error.message}`, true);
  }
}

window.addEventListener('resize', () => {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
});

function animate() {
  requestAnimationFrame(animate);
  controls.update();
  if (tiled) {
    tiled.update(camera);
    updateStats();
  }
  renderer.render(scene, camera);
}
init();
animate();
