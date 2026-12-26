import test from 'node:test';
import assert from 'node:assert/strict';
import {existsSync, readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {tiledAnalysisBounds} from '../src/site-analysis.js';

const root = fileURLToPath(new URL('../public/data/sites/qingdao/', import.meta.url));
const read = name => JSON.parse(readFileSync(root + name, 'utf8'));
const meta = read('qingdao-building-meta.json');
const blocks = read('blocks/manifest.json');
const dem = read('qingdao-dem.json');

test('青岛市 DEM 分块模型清单、核心与文件完整', () => {
  assert.equal(blocks.blockCount, 15);
  assert.equal(blocks.totalBuildings, 476172);
  assert.equal(meta.buildingCount, 476172);
  assert.equal(blocks.coreName, '青岛奥林匹克帆船中心');
  assert.equal(meta.coreName, '青岛奥林匹克帆船中心');
  assert.equal(blocks.coreBlock, 'tile-0-2-2');
  assert.equal(meta.coreBlock, 'tile-0-2-2');
  assert.equal(meta.coreBuildings.length, 4);
  assert.ok(meta.coreBuildings.some(b => b.id === 'gba-osm-201386392'));
  assert.ok(meta.coreBuildings.some(b => b.id === 'gba-osm-201386015'));
  assert.ok(meta.coreBuildings.some(b => b.id === 'gba-osm-201386390'));
  assert.ok(meta.coreBuildings.some(b => b.id === 'gba-osm-201386082'));
  assert.equal(meta.coreBuildings.filter(b => b.height > 0).length, 4);
  for (const block of blocks.blocks) {
    assert.ok(existsSync(root + block.terrainFile), `${block.id} terrain missing`);
    assert.ok(existsSync(root + block.imageryFile), `${block.id} imagery missing`);
    assert.ok(existsSync(root + block.imageryMeta), `${block.id} imagery meta missing`);
    if (block.buildingFile) assert.ok(existsSync(root + block.buildingFile), `${block.id} buildings missing`);
    assert.ok(block.terrainVertices > 0 && block.terrainTriangles > 0);
    assert.ok(block.bbox.length === 4 && block.bbox[0] < block.bbox[2] && block.bbox[1] < block.bbox[3]);
    assert.ok(Array.isArray(block.nominalBounds) && block.nominalBounds.length === 4);
  }
  const empty = blocks.blocks.find(b => b.id === 'tile-0-2-3');
  assert.ok(empty && empty.buildingCount === 0 && empty.terrainVertices > 0);
  assert.equal(meta.outline.seawardBufferMeters, 5000);
  const extent = read('qingdao-extent.geojson').features[0].geometry;
  const polygons = extent.type === 'MultiPolygon' ? extent.coordinates : [extent.coordinates];
  assert.ok(polygons.every(polygon => polygon.length === 1), 'extent must contain no interior holes');
});

test('青岛市 DEM 高程与建筑基底一致', () => {
  assert.ok(dem.elevationMax > 1000, `DEM max ${dem.elevationMax}`);
  assert.ok(dem.elevationMax < 1200, `DEM max should be cleaned: ${dem.elevationMax}`);
  assert.equal(dem.elevationMin, 0);
  assert.equal(meta.dem.spacingMeters, 250);
  assert.ok(meta.dem.buildingBaseElevationMax > 1000);
  const coreBlock = blocks.blocks.find(b => b.id === 'tile-0-2-2');
  assert.ok(coreBlock.terrainMax > 1000);
  for (const building of meta.coreBuildings) {
    assert.ok(building.ground > 0, `${building.id} ground`);
    assert.equal(building.rings[0][0][1], building.ground);
    assert.ok(building.foundationDepth >= 0);
  }
  assert.ok(existsSync(root + 'qingdao-terrain.json'));
  assert.ok(existsSync(root + 'qingdao-extent.geojson'));
});

test('任务三/规划按范围计算青岛市分析边界', () => {
  const core = tiledAnalysisBounds(meta, {scope: 'core'});
  const cb = meta.coreBuildings;
  const xs = cb.flatMap(b => b.rings[0].map(p => p[0]));
  const zs = cb.flatMap(b => b.rings[0].map(p => p[2]));
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2;
  const cz = (Math.min(...zs) + Math.max(...zs)) / 2;
  assert.ok(Math.abs((core.west + core.east) / 2 - cx) < 1e-6);
  assert.ok(Math.abs((core.south + core.north) / 2 - cz) < 1e-6);
  assert.equal(core.east - core.west, 2400);
  assert.equal(core.north - core.south, 2400);
  const custom = tiledAnalysisBounds(meta, {scope: 'custom', scopeWidthM: 5000, scopeDepthM: 3000});
  assert.equal(custom.east - custom.west, 5000);
  assert.equal(custom.north - custom.south, 3000);
  const route = tiledAnalysisBounds(meta, {scope: 'core'}, {waypoints: [[cx + 4000, 30, cz - 3000]]});
  assert.equal(route.east, cx + 4500);
  assert.equal(route.south, cz - 3500);
  assert.equal(route.north, cz + 1200);
  assert.equal(tiledAnalysisBounds(meta, {scope: 'city'}), null);
});
