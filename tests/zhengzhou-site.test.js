import test from 'node:test';
import assert from 'node:assert/strict';
import {existsSync, statSync, readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {siteAnalysisMetadata} from '../src/site-analysis.js';
import {museumLandmark} from '../src/landmarks.js';

const root = fileURLToPath(new URL('../', import.meta.url));
const dir = `${root}public/data/sites/zhengzhou/`;
const paths = {
  data: `${dir}zhengzhou-gba.json`,
  meta: `${dir}zhengzhou-gba-meta.json`,
  terrain: `${dir}zhengzhou-terrain.json`,
  imagery: `${dir}zhengzhou-imagery.jpg`,
  imageryMeta: `${dir}zhengzhou-imagery.json`,
};

test('铁路沿线——郑州二七区 JSON 模型包含建筑、地形、影像和默认核心组', () => {
  for (const path of Object.values(paths)) assert.ok(existsSync(path), `missing ${path}`);
  const data = JSON.parse(readFileSync(paths.data, 'utf8'));
  const meta = JSON.parse(readFileSync(paths.meta, 'utf8'));
  const terrain = JSON.parse(readFileSync(paths.terrain, 'utf8'));
  const imagery = JSON.parse(readFileSync(paths.imageryMeta, 'utf8'));

  assert.equal(meta.custom, false);
  assert.equal(meta.meshType, 'json');
  assert.deepEqual(data.metadata, meta);
  assert.equal(meta.imageryStatus, 'ready');
  assert.equal(imagery.projection, 'EPSG:4326');
  assert.deepEqual(imagery.bbox, meta.bbox);
  assert.equal(imagery.sha256, meta.imagerySha256);
  assert.deepEqual(siteAnalysisMetadata(meta, {json: true}).terrain, meta.terrain);
  assert.equal(meta.buildingCount, data.buildings.length);
  assert.ok(data.buildings.length > 20000);
  assert.equal(meta.name, '铁路沿线——郑州二七区');
  assert.equal(meta.coreName, '郑州站');
  assert.equal(meta.extension?.northMeters, 1000);
  assert.equal(meta.extension?.eastMeters, 1000);
  assert.ok(Array.isArray(meta.coreBuildings) && meta.coreBuildings.length >= 1);
  assert.ok(meta.coreBuildings.some(core => core.id === 'gba-41046994'), 'default core must be the Zhengzhou Station building');
  const ids = new Set(data.buildings.map(building => building.id));
  for (const core of meta.coreBuildings) {
    assert.ok(ids.has(core.id), `core building ${core.id} must exist`);
    assert.ok(core.rings?.[0]?.length >= 4);
  }
  assert.ok(Array.isArray(terrain.positions) && terrain.positions.length > 0);
  assert.ok(Array.isArray(terrain.indices) && terrain.indices.length > 0);
  assert.equal(terrain.bounds.length, 4);

  const [iw, is, ie, inn] = imagery.bbox;
  const [bw, bs, be, bn] = meta.bbox;
  assert.ok(iw <= bw + 1e-6 && is <= bs + 1e-6 && ie >= be - 1e-6 && inn >= bn - 1e-6, 'imagery must cover the model bbox');
  assert.ok(statSync(paths.imagery).size > 100000);
  assert.ok(imagery.width >= 2048 && imagery.height >= 2048);
});

test('铁路沿线——郑州二七区默认核心组可用于任务三核心定位', () => {
  const data = JSON.parse(readFileSync(paths.data, 'utf8'));
  const meta = JSON.parse(readFileSync(paths.meta, 'utf8'));
  const site = {base: './data/sites/zhengzhou/zhengzhou-gba', label: '铁路沿线——郑州二七区', short: '郑州二七区', json: true};
  const city = {metadata: siteAnalysisMetadata(meta, site), buildings: data.buildings};
  const landmark = museumLandmark(city);
  assert.equal(landmark.name, '郑州站');
  assert.deepEqual(new Set(landmark.buildingIds), new Set(meta.coreBuildings.map(core => core.id)));
  assert.ok(landmark.position.every(Number.isFinite));
});
