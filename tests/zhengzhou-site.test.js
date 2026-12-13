import test from 'node:test';
import assert from 'node:assert/strict';
import {existsSync, statSync, readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {loadSiteCity, siteAnalysisMetadata} from '../src/site-analysis.js';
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

test('铁路沿线——郑州站 JSON 模型包含建筑、地形、影像和默认核心组', () => {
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
  assert.equal(meta.name, '铁路沿线——郑州站');
  assert.equal(meta.coreName, '郑州站');
  assert.equal(meta.extension?.northMeters, 1000);
  assert.equal(meta.extension?.eastMeters, 1000);
  assert.ok(Array.isArray(meta.coreBuildings) && meta.coreBuildings.length > 1, 'railway core must select multiple actual buildings');
  assert.equal(meta.coreBuilding, null);
  assert.ok(meta.coreBuildings.some(core => core.id === 'gba-41046994'), 'core group must include the Zhengzhou Station building');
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

test('铁路沿线——郑州站默认核心组可用于任务三核心定位', () => {
  const data = JSON.parse(readFileSync(paths.data, 'utf8'));
  const meta = JSON.parse(readFileSync(paths.meta, 'utf8'));
  const site = {base: './data/sites/zhengzhou/zhengzhou-gba', label: '铁路沿线——郑州站', short: '郑州站', json: true};
  const city = {metadata: siteAnalysisMetadata(meta, site), buildings: data.buildings};
  const landmark = museumLandmark(city);
  assert.equal(landmark.name, '郑州站');
  assert.deepEqual(new Set(landmark.buildingIds), new Set(meta.coreBuildings.map(core => core.id)));
  assert.ok(landmark.position.every(Number.isFinite));
});


test('核心区域——郑州城铁交通学校共用郑州模型并以校园内多栋实际建筑为默认核心', () => {
  const schoolMetaPath = `${dir}zhengzhou-school-gba-meta.json`;
  assert.ok(existsSync(schoolMetaPath), `missing ${schoolMetaPath}`);
  const data = JSON.parse(readFileSync(paths.data, 'utf8'));
  const meta = JSON.parse(readFileSync(schoolMetaPath, 'utf8'));
  assert.equal(meta.name, '核心区域——郑州城铁交通学校');
  assert.equal(meta.coreName, '郑州城铁交通学校');
  assert.equal(meta.buildingCount, data.buildings.length);
  assert.deepEqual(meta.bbox, data.metadata.bbox);
  assert.equal(meta.imagerySha256, data.metadata.imagerySha256);
  assert.deepEqual(meta.terrain, data.metadata.terrain);
  assert.ok(meta.coreBuildings.length > 1, 'school core must select multiple buildings');
  assert.equal(meta.coreBuilding, null);
  const ids = new Set(data.buildings.map(building => building.id));
  for (const core of meta.coreBuildings) {
    assert.ok(ids.has(core.id), `core building ${core.id} must exist in the model`);
    assert.ok(core.rings?.[0]?.length >= 4);
    assert.ok(core.height > 0);
    assert.ok(core.rings[0].every(point => point.every(Number.isFinite)));
  }
  const site = {
    base: './data/sites/zhengzhou/zhengzhou-gba',
    meta: './data/sites/zhengzhou/zhengzhou-school-gba-meta.json',
    label: '核心区域——郑州城铁交通学校',
    short: '郑州城铁交通学校',
    json: true,
  };
  const city = {metadata: siteAnalysisMetadata(meta, site), buildings: data.buildings};
  const landmark = museumLandmark(city);
  assert.equal(landmark.name, '郑州城铁交通学校');
  assert.deepEqual(new Set(landmark.buildingIds), new Set(meta.coreBuildings.map(core => core.id)));
  assert.ok(landmark.position.every(Number.isFinite));
});


test('loadSiteCity uses the site-specific meta file instead of the shared base meta', async () => {
  const schoolMeta = JSON.parse(readFileSync(`${dir}zhengzhou-school-gba-meta.json`, 'utf8'));
  const data = JSON.parse(readFileSync(paths.data, 'utf8'));
  const terrain = JSON.parse(readFileSync(paths.terrain, 'utf8'));
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async url => {
    const text = String(url);
    const body = text.endsWith('zhengzhou-school-gba-meta.json') ? schoolMeta
      : text.endsWith('zhengzhou-gba.json') ? data
      : text.endsWith('zhengzhou-terrain.json') ? terrain
      : null;
    if (body === null) return new Response('not found', {status: 404});
    return new Response(JSON.stringify(body), {status: 200, headers: {'Content-Type': 'application/json'}});
  };
  try {
    const site = {
      base: './data/sites/zhengzhou/zhengzhou-gba',
      meta: './data/sites/zhengzhou/zhengzhou-school-gba-meta.json',
      label: '核心区域——郑州城铁交通学校',
      json: true,
    };
    const loaded = await loadSiteCity(site, 'http://local/');
    assert.equal(loaded.meta.coreName, '郑州城铁交通学校');
    assert.equal(loaded.city.metadata.coreName, '郑州城铁交通学校');
    assert.equal(loaded.city.metadata.coreBuildings.length, 39);
    assert.equal(loaded.city.buildings.length, data.buildings.length);
  } finally {
    globalThis.fetch = originalFetch;
  }
});


test('铁路沿线——郑州站以黄色京广/陇海线标出经郑州站的铁路', () => {
  const meta = JSON.parse(readFileSync(paths.meta, 'utf8'));
  assert.ok(Array.isArray(meta.railways) && meta.railways.length > 0);
  assert.ok(meta.railways.some(route => route.name === '京广线'));
  assert.ok(meta.railways.some(route => route.name === '陇海线'));
  for (const route of meta.railways) {
    assert.ok(route.points.length >= 4);
    for (const point of route.points) {
      assert.equal(point.length, 3);
      assert.ok(point.every(Number.isFinite));
    }
  }
  const station = meta.coreBuildings.find(core => core.id === 'gba-41046994');
  assert.ok(station);
  const ring = station.rings[0];
  const sx = ring.reduce((sum, point) => sum + point[0], 0) / ring.length;
  const sz = ring.reduce((sum, point) => sum + point[2], 0) / ring.length;
  const segmentDistance = (px, pz, ax, az, bx, bz) => {
    const dx = bx - ax, dz = bz - az;
    const length2 = dx * dx + dz * dz;
    const t = length2 ? Math.max(0, Math.min(1, ((px - ax) * dx + (pz - az) * dz) / length2)) : 0;
    return Math.hypot(px - (ax + t * dx), pz - (az + t * dz));
  };
  let nearest = Infinity;
  for (const route of meta.railways) {
    for (let i = 1; i < route.points.length; i++) {
      nearest = Math.min(nearest, segmentDistance(sx, sz,
        route.points[i - 1][0], route.points[i - 1][2], route.points[i][0], route.points[i][2]));
    }
  }
  assert.ok(nearest < 100, `railway must pass through Zhengzhou Station (nearest ${nearest.toFixed(1)} m)`);
  const schoolMeta = JSON.parse(readFileSync(`${dir}zhengzhou-school-gba-meta.json`, 'utf8'));
  assert.ok(!('railways' in schoolMeta), 'railway overlay belongs to the railway map only');
});
