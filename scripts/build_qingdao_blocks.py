"""Build DEM terrain blocks and DEM-elevated building tiles for Qingdao.

Outputs (under the model directory):
  blocks/<block-id>/terrain.json   per-block DEM ground mesh clipped to the outline
  blocks/manifest.json             48 km block index (terrain + buildings + WGS84 bbox)
  qingdao-terrain.json             global DEM mesh for analysis/workers
  tiles/tile-*.json                building tiles updated with DEM base elevation
  qingdao-building-meta.json       updated DEM/core metadata

The 48 km block partition matches the existing building tiles (tile-0-ix-iz);
one extra terrain-only block covers the small seaward outline cell with no GBA
buildings.  All blocks share one local transverse-Mercator frame and one global
250 m terrain grid, so adjacent block meshes meet without cracks.
"""
from pathlib import Path
import argparse
import json
import math
import time

import numpy as np
import rasterio
from pyproj import CRS, Transformer
from shapely import contains_xy
from shapely.geometry import Polygon, box as shapely_box
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = ROOT / 'artifacts/qingdao/model'
CORE_IDS = [
    'gba-osm-201386392',  # 青岛国际会议中心（主会场）
    'gba-osm-201386015',  # 奥帆博物馆
    'gba-osm-201386390',  # 青岛奥帆中心大剧院
    'gba-osm-201386082',  # 青岛国际游艇俱乐部
]
CORE_MAIN_ID = 'gba-osm-201386392'
CORE_NAME = '青岛奥林匹克帆船中心'
TILE_METERS = 48000.0


def polygons_of(geom):
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == 'Polygon':
        return [geom]
    if geom.geom_type == 'MultiPolygon':
        return list(geom.geoms)
    if hasattr(geom, 'geoms'):
        out = []
        for part in geom.geoms:
            out.extend(polygons_of(part))
        return out
    return []


class DemSampler:
    def __init__(self, path, bounds):
        self.bounds = bounds
        with rasterio.open(path) as ds:
            self.data = ds.read(1).astype(np.float64)
        self.north = bounds[3]
        self.south = bounds[1]
        self.west = bounds[0]
        self.east = bounds[2]
        self.height, self.width = self.data.shape

    def sample_lonlat(self, lon, lat):
        lon = np.asarray(lon, dtype=np.float64)
        lat = np.asarray(lat, dtype=np.float64)
        fx = (lon - self.west) / (self.east - self.west) * self.width - 0.5
        fy = (self.north - lat) / (self.north - self.south) * self.height - 0.5
        ix = np.floor(fx).astype(np.int64)
        iy = np.floor(fy).astype(np.int64)
        tx = np.clip(fx - ix, 0.0, 1.0)
        ty = np.clip(fy - iy, 0.0, 1.0)
        x0 = np.clip(ix, 0, self.width - 1)
        y0 = np.clip(iy, 0, self.height - 1)
        x1 = np.clip(ix + 1, 0, self.width - 1)
        y1 = np.clip(iy + 1, 0, self.height - 1)
        v00 = self.data[y0, x0]
        v10 = self.data[y0, x1]
        v01 = self.data[y1, x0]
        v11 = self.data[y1, x1]
        return (v00 * (1 - tx) * (1 - ty) + v10 * tx * (1 - ty)
                + v01 * (1 - tx) * ty + v11 * tx * ty)


def ring_area(points):
    return abs(sum(points[i][0] * points[(i + 1) % len(points)][2]
                   - points[(i + 1) % len(points)][0] * points[i][2]
                   for i in range(len(points))) / 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-dir', type=Path, default=DEFAULT_MODEL)
    parser.add_argument('--spacing', type=float, default=250.0)
    parser.add_argument('--tile-meters', type=float, default=TILE_METERS)
    parser.add_argument('--skip-buildings', action='store_true')
    args = parser.parse_args()
    model = args.model_dir
    boundary_meta = json.loads((model / 'qingdao-boundary-meta.json').read_text(encoding='utf-8'))
    imagery_meta = json.loads((model / 'qingdao-imagery.json').read_text(encoding='utf-8'))
    dem_meta = json.loads((model / 'qingdao-dem.json').read_text(encoding='utf-8'))
    center = boundary_meta['center']
    crs = CRS.from_proj4(boundary_meta['crs'])
    to_local = Transformer.from_crs(4326, crs, always_xy=True)
    to_geo = Transformer.from_crs(crs, 4326, always_xy=True)
    origin_x, origin_y = to_local.transform(*center)

    extent_data = json.loads((model / 'qingdao-extent-local.json').read_text(encoding='utf-8'))
    extent_polys = []
    for rings in extent_data['polygons']:
        extent_polys.append(Polygon(rings[0], rings[1:]))
    extent_local = unary_union(extent_polys)
    minx, minz, maxx, maxz = extent_local.bounds

    dem = DemSampler(model / 'qingdao-dem.tif', dem_meta['bbox'])

    # ---------------------------------------------------------------- buildings
    manifest = json.loads((model / 'tiles/manifest.json').read_text(encoding='utf-8'))
    building_tiles = {tile['id']: tile for tile in manifest['tiles']}
    building_meta = json.loads((model / 'qingdao-building-meta.json').read_text(encoding='utf-8'))
    core_buildings = {}
    if not args.skip_buildings:
        started = time.time()
        total = 0
        elev_min, elev_max = 1e9, -1e9
        for index, tile in enumerate(manifest['tiles'], 1):
            path = model / tile['file']
            payload = json.loads(path.read_text(encoding='utf-8'))
            buildings = payload['buildings']
            xs, zs, owners = [], [], []
            for b_index, building in enumerate(buildings):
                for ring in building['rings']:
                    for point in ring:
                        xs.append(point[0])
                        zs.append(point[2])
                        owners.append(b_index)
            xs = np.asarray(xs, dtype=np.float64)
            zs = np.asarray(zs, dtype=np.float64)
            owners = np.asarray(owners, dtype=np.int64)
            lx, ly = to_geo.transform(origin_x + xs, origin_y - zs)
            elevations = dem.sample_lonlat(lx, ly)
            base = np.full(len(buildings), -1e9, dtype=np.float64)
            foot = np.full(len(buildings), 1e9, dtype=np.float64)
            np.maximum.at(base, owners, elevations)
            np.minimum.at(foot, owners, elevations)
            base = np.round(base, 2)
            foot = np.round(foot, 2)
            for b_index, building in enumerate(buildings):
                b = float(base[b_index])
                f = float(foot[b_index])
                building['ground'] = b
                building['foundation'] = f
                building['foundationDepth'] = round(b - f, 2)
                for ring in building['rings']:
                    for point in ring:
                        point[1] = b
                if building['id'] in CORE_IDS:
                    core_buildings[building['id']] = building
            elev_min = min(elev_min, float(base.min()))
            elev_max = max(elev_max, float(base.max()))
            total += len(buildings)
            path.write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':')),
                            encoding='utf-8')
            if index % 4 == 0 or index == len(manifest['tiles']):
                print(f'  elevated {index}/{len(manifest["tiles"])} tiles, {total:,} buildings, '
                      f'{time.time() - started:.0f}s', flush=True)
        print(f'Building base elevation range: {elev_min:.2f}..{elev_max:.2f} m', flush=True)
    else:
        for tile in manifest['tiles']:
            payload = json.loads((model / tile['file']).read_text(encoding='utf-8'))
            for b in payload['buildings']:
                if b['id'] in CORE_IDS:
                    core_buildings[b['id']] = b

    # ------------------------------------------------------------- terrain grid
    spacing = args.spacing
    gx0 = math.floor(minx / spacing) * spacing
    gz0 = math.floor(minz / spacing) * spacing
    nx = int(math.ceil((maxx - gx0) / spacing)) + 1
    nz = int(math.ceil((maxz - gz0) / spacing)) + 1
    gx = gx0 + np.arange(nx) * spacing
    gz = gz0 + np.arange(nz) * spacing
    print(f'Terrain grid {nx}x{nz} = {nx * nz:,} vertices at {spacing:g} m', flush=True)

    # Cell centres decide which cells belong to the outline and to which block.
    cx = gx[:-1] + spacing / 2
    cz = gz[:-1] + spacing / 2
    CX, CZ = np.meshgrid(cx, cz, indexing='xy')  # shape (nz-1, nx-1)
    inside = contains_xy(extent_local, CX, CZ)
    print(f'  cells inside outline: {int(inside.sum()):,}', flush=True)

    # Elevation for every grid vertex (bilinear on DEM).
    GX, GZ = np.meshgrid(gx, gz, indexing='xy')
    glon, glat = to_geo.transform(origin_x + GX, origin_y - GZ)
    GELEV = dem.sample_lonlat(glon, glat)
    GELEV = np.clip(GELEV, 0.0, 3000.0)

    tile_m = args.tile_meters
    ox = math.floor(minx / tile_m) * tile_m
    oz = math.floor(minz / tile_m) * tile_m

    # Enumerate 48 km blocks intersecting the outline.
    block_ids = {}
    for ix in range(math.floor((minx - ox) / tile_m), math.floor((maxx - ox) / tile_m) + 1):
        for iz in range(math.floor((minz - oz) / tile_m), math.floor((maxz - oz) / tile_m) + 1):
            rect = shapely_box(ox + ix * tile_m, oz + iz * tile_m,
                               ox + (ix + 1) * tile_m, oz + (iz + 1) * tile_m)
            inter = extent_local.intersection(rect)
            if inter.is_empty or inter.area < 1000.0:
                continue
            tid = f'tile-0-{ix}-{iz}'
            block_ids[(ix, iz)] = {
                'id': tid, 'ix': ix, 'iz': iz,
                'nominalBounds': [ox + ix * tile_m, ox + (ix + 1) * tile_m,
                                  oz + iz * tile_m, oz + (iz + 1) * tile_m],
                'extentAreaKm2': round(inter.area / 1e6, 3),
            }
    print(f'Blocks intersecting outline: {len(block_ids)}', flush=True)

    # Assign each inside cell to a block using its centre.
    cell_block = {}
    for (iy, ix_c) in zip(*np.nonzero(inside)):
        c_x = cx[ix_c]
        c_z = cz[iy]
        b_ix = math.floor((c_x - ox) / tile_m)
        b_iz = math.floor((c_z - oz) / tile_m)
        bid = f'tile-0-{b_ix}-{b_iz}'
        if bid not in {v['id'] for v in block_ids.values()}:
            continue
        cell_block.setdefault(bid, []).append((ix_c, iy))

    blocks_dir = model / 'blocks'
    if blocks_dir.exists():
        import shutil
        shutil.rmtree(blocks_dir)
    blocks_dir.mkdir(parents=True, exist_ok=True)

    # Global mesh and per-block meshes.
    global_pos, global_uv, global_idx = [], [], []
    global_vmap = {}
    global_imagery = dem_meta['bbox']
    gw, gs, ge, gn = global_imagery

    def lonlat_to_bbox(lon, lat, bbox):
        w, s, e, n = bbox
        return (lon - w) / (e - w), (lat - s) / (n - s)

    block_manifest = []
    for info in sorted(block_ids.values(), key=lambda v: v['id']):
        bid = info['id']
        cells = cell_block.get(bid, [])
        vertex_map = {}
        positions, uvs, indices = [], [], []
        vlon, vlat = [], []
        # first pass: collect vertices and geographic bounds
        pts = {}
        for (ix_c, iy) in cells:
            for dx in (0, 1):
                for dy in (0, 1):
                    key = (ix_c + dx, iy + dy)
                    if key not in pts:
                        pts[key] = (float(gx[key[0]]), float(gz[key[1]]),
                                    float(GELEV[key[1], key[0]]))
        local_bounds = [min(v[0] for v in pts.values()), max(v[0] for v in pts.values()),
                        min(v[1] for v in pts.values()), max(v[1] for v in pts.values())] if pts else [0, 0, 0, 0]
        if pts:
            xs_p = np.array([p[0] for p in pts.values()])
            zs_p = np.array([p[1] for p in pts.values()])
            plon, plat = to_geo.transform(origin_x + xs_p, origin_y - zs_p)
            pad = 0.0005
            bbox = [round(float(plon.min()) - pad, 6), round(float(plat.min()) - pad, 6),
                    round(float(plon.max()) + pad, 6), round(float(plat.max()) + pad, 6)]
        else:
            bbox = None
        for (ix_c, iy) in cells:
            corners = [(ix_c, iy), (ix_c + 1, iy), (ix_c, iy + 1), (ix_c + 1, iy + 1)]
            ids = []
            for key in corners:
                if key not in vertex_map:
                    x, z, y = pts[key]
                    lon, lat = to_geo.transform(origin_x + x, origin_y - z)
                    u, v = lonlat_to_bbox(lon, lat, bbox)
                    vertex_map[key] = len(positions) // 3
                    positions.extend([round(x, 2), round(y, 2), round(z, 2)])
                    uvs.extend([round(max(0.0, min(1.0, u)), 7), round(max(0.0, min(1.0, v)), 7)])
                    vlon.append(lon)
                    vlat.append(lat)
                ids.append(vertex_map[key])
            a, b, c, d = ids
            # two triangles, consistent winding
            indices.extend((a, c, b, b, c, d))
        block_dir = blocks_dir / bid
        block_dir.mkdir(parents=True, exist_ok=True)
        terrain = {
            'positions': positions, 'uvs': uvs, 'indices': indices,
            'vertexCount': len(positions) // 3, 'triangleCount': len(indices) // 3,
            'bounds': local_bounds,
            'bbox': bbox,
            'min': round(float(min([p[1] for p in zip(*[iter(positions)] * 3)] or [0])), 2) if positions else 0,
            'max': round(float(max([p[1] for p in zip(*[iter(positions)] * 3)] or [0])), 2) if positions else 0,
            'source': 'Terrarium SRTM 30 m DEM + DataV outline; 250 m grid',
        }
        (block_dir / 'terrain.json').write_text(
            json.dumps(terrain, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        # add to global mesh (deduplicated)
        for k, (x, z, y) in pts.items():
            pass
        # global mesh built separately below from all cells, not here

        tile = building_tiles.get(bid)
        block_item = {
            'id': bid,
            'level': 0,
            'tileSizeMeters': tile_m,
            'nominalBounds': info['nominalBounds'],
            'localBounds': local_bounds,
            'bbox': bbox,
            'extentAreaKm2': info['extentAreaKm2'],
            'terrainAreaKm2': round(len(cells) * spacing * spacing / 1e6, 3),
            'terrainFile': f'blocks/{bid}/terrain.json',
            'terrainVertices': len(positions) // 3,
            'terrainTriangles': len(indices) // 3,
            'terrainMin': terrain['min'], 'terrainMax': terrain['max'],
            'imageryFile': f'blocks/{bid}/imagery.jpg',
            'imageryMeta': f'blocks/{bid}/imagery.json',
            'buildingFile': tile['file'] if tile else None,
            'buildingCount': tile['buildingCount'] if tile else 0,
            'minHeight': tile['minHeight'] if tile else 0,
            'maxHeight': tile['maxHeight'] if tile else 0,
            'tileBytes': tile.get('bytes', 0) if tile else 0,
        }
        block_manifest.append(block_item)
        print(f'  {bid}: terrain {len(positions)//3:,} verts / {len(indices)//3:,} tris '
              f'(elev {terrain["min"]}–{terrain["max"]} m), '
              f'buildings {block_item["buildingCount"]:,}', flush=True)

    # Global terrain mesh (same cells, global UVs) for worker analysis.
    g_vertex = {}
    for info in sorted(block_ids.values(), key=lambda v: v['id']):
        bid = info['id']
        for (ix_c, iy) in cell_block.get(bid, []):
            corners = [(ix_c, iy), (ix_c + 1, iy), (ix_c, iy + 1), (ix_c + 1, iy + 1)]
            ids = []
            for key in corners:
                if key not in g_vertex:
                    x, z, y = float(gx[key[0]]), float(gz[key[1]]), float(GELEV[key[1], key[0]])
                    lon, lat = to_geo.transform(origin_x + x, origin_y - z)
                    u, v = lonlat_to_bbox(lon, lat, global_imagery)
                    g_vertex[key] = len(global_pos) // 3
                    global_pos.extend([round(x, 2), round(y, 2), round(z, 2)])
                    global_uv.extend([round(max(0.0, min(1.0, u)), 7), round(max(0.0, min(1.0, v)), 7)])
                ids.append(g_vertex[key])
            a, b, c, d = ids
            global_idx.extend((a, c, b, b, c, d))
    global_terrain = {
        'positions': global_pos, 'uvs': global_uv, 'indices': global_idx,
        'vertexCount': len(global_pos) // 3, 'triangleCount': len(global_idx) // 3,
        'bounds': [round(minx, 2), round(maxx, 2), round(minz, 2), round(maxz, 2)],
        'min': 0.0, 'max': round(float(GELEV.max()), 2),
        'source': 'Terrarium SRTM 30 m DEM + DataV outline; 250 m grid',
        'spacingMeters': spacing,
    }
    (model / 'qingdao-terrain.json').write_text(
        json.dumps(global_terrain, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(f'Global terrain: {global_terrain["vertexCount"]:,} verts / '
          f'{global_terrain["triangleCount"]:,} tris', flush=True)

    block_manifest_data = {
        'schema': 'uav-qingdao-blocks/1',
        'name': building_meta.get('name', '青岛市 · 全市轮廓 · GBA LoD1'),
        'center': center,
        'crs': boundary_meta['crs'],
        'tileMeters': tile_m,
        'terrainSpacingMeters': spacing,
        'outlineFile': 'qingdao-extent-local.json',
        'buildingMeta': 'qingdao-building-meta.json',
        'demMeta': 'qingdao-dem.json',
        'blockCount': len(block_manifest),
        'totalBuildings': sum(b['buildingCount'] for b in block_manifest),
        'minHeight': building_meta['minHeight'], 'maxHeight': building_meta['maxHeight'],
        'coreName': CORE_NAME,
        'coreMainId': CORE_MAIN_ID,
        'coreBlock': None,
        'blocks': block_manifest,
    }
    # Core block is the 48 km block containing the Olympic Sailing Center core buildings.
    if core_buildings:
        ring = core_buildings[CORE_MAIN_ID]['rings'][0]
        cx_core = sum(p[0] for p in ring[:-1]) / (len(ring) - 1)
        cz_core = sum(p[2] for p in ring[:-1]) / (len(ring) - 1)
        b_ix = math.floor((cx_core - ox) / tile_m)
        b_iz = math.floor((cz_core - oz) / tile_m)
        core_block = f'tile-0-{b_ix}-{b_iz}'
        block_manifest_data['coreBlock'] = core_block
        block_manifest_data['coreLocal'] = [round(cx_core, 2), round(cz_core, 2)]
    (blocks_dir / 'manifest.json').write_text(
        json.dumps(block_manifest_data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    # Update building metadata with DEM, blocks and default core.
    # Platform/site-analysis metadata: local ENU origin + ECEF frame for telemetry.
    lon0, lat0 = math.radians(center[0]), math.radians(center[1])
    a, e2 = 6378137.0, 6.6943799901413165e-3
    n_radius = a / math.sqrt(1 - e2 * math.sin(lat0) ** 2)
    ex = n_radius * math.cos(lat0) * math.cos(lon0)
    ey = n_radius * math.cos(lat0) * math.sin(lon0)
    ez = n_radius * (1 - e2) * math.sin(lat0)
    east = [-math.sin(lon0), math.cos(lon0), 0.0]
    north = [-math.sin(lat0) * math.cos(lon0), -math.sin(lat0) * math.sin(lon0), math.cos(lat0)]
    up = [math.cos(lat0) * math.cos(lon0), math.cos(lat0) * math.sin(lon0), math.sin(lat0)]
    building_meta['origin'] = [center[0], center[1], 0]
    building_meta['ecefTransform'] = [
        east[0], east[1], east[2], 0, north[0], north[1], north[2], 0,
        up[0], up[1], up[2], 0, ex, ey, ez, 1]
    building_meta['localBounds'] = global_terrain['bounds']
    building_meta['terrain'] = {
        'min': 0.0, 'max': global_terrain['max'], 'resolution': spacing,
        'bounds': global_terrain['bounds'], 'source': 'Terrarium/SRTM 30 m DEM, 250 m mesh',
    }
    building_meta['dem'] = {
        'file': 'qingdao-dem.tif', 'meta': 'qingdao-dem.json',
        'source': 'Terrarium / SRTM 30 m', 'spacingMeters': spacing,
        'elevationMin': 0.0, 'elevationMax': round(float(GELEV.max()), 2),
        'buildingBaseElevationMin': None if args.skip_buildings else round(elev_min, 2),
        'buildingBaseElevationMax': None if args.skip_buildings else round(elev_max, 2),
    }
    building_meta['blocksManifest'] = 'blocks/manifest.json'
    building_meta['blockCount'] = len(block_manifest)
    building_meta['terrainModel'] = 'DEM 地形网格（250 m 网格，Terrarium/SRTM 30 m）'
    if core_buildings:
        ordered = [core_buildings[i] for i in CORE_IDS if i in core_buildings]
        building_meta['coreName'] = CORE_NAME
        building_meta['coreBuildings'] = ordered
        building_meta['coreBuilding'] = core_buildings[CORE_MAIN_ID]
        building_meta['coreCleared'] = False
        building_meta['coreBlock'] = block_manifest_data.get('coreBlock')
        building_meta['coreLocal'] = block_manifest_data.get('coreLocal')
    building_meta['limitations'] = [
        'GBA LoD1 is a model product; heights are not surveyed.',
        'License is CC BY-NC 4.0: non-commercial use with attribution.',
        'Terrain uses Terrarium/SRTM 30 m DEM resampled to a 250 m mesh; not a survey DEM.',
        'City outline is administrative land plus a 5 km seaward coastal buffer with enclosed sea holes filled.',
        'Full-detail data is split into 48 km blocks; images are 天地图 z13 per block.',
    ]
    (model / 'qingdao-building-meta.json').write_text(
        json.dumps(building_meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Done: {len(block_manifest)} blocks; core block {block_manifest_data.get("coreBlock")}', flush=True)


if __name__ == '__main__':
    main()
