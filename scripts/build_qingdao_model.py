"""Convert the cached Qingdao GBA cells into tiled, platform-ready building data.

The model outline is the city boundary plus a 2 km seaward coastal band (see
``qingdao_boundary.py``).  Every valid GBA LoD1 footprint is kept with its
original polygon, clipped to that outline and assigned to a local-metric tile;
dense tiles are split recursively (quadtree) until each leaf holds at most
about 5–10万 buildings.

Building coordinates stay in one shared local transverse-Mercator frame
([east, up, -north], metres, origin at Qingdao's bbox centre), so every tile
aligns with the shared terrain/imagery layer.

Outputs (under --out-dir):
  tiles/manifest.json
  tiles/<tile-id>.json              {metadata, buildings}
  qingdao-building-meta.json        shared frame/filter/source metadata
  qingdao-extent-local.json         outline rings in the local frame (for terrain)
"""
from pathlib import Path
import argparse
import json
import math
import shutil
import time

from pyproj import CRS, Transformer
from shapely import make_valid
from shapely.geometry import Polygon
from shapely.ops import transform, unary_union
from shapely.prepared import prep

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_META = ROOT / 'artifacts/qingdao/qingdao-boundary-meta.json'
DEFAULT_EXTENT = ROOT / 'artifacts/qingdao/qingdao-extent.geojson'
DEFAULT_CELLS = ROOT / 'artifacts/qingdao/gba/cells-0.05'
DEFAULT_OUT = ROOT / 'artifacts/qingdao/model'
MIN_HEIGHT = 3.0
MAX_HEIGHT = 300.0
MIN_AREA = 20.0


def polygons_of(geom):
    if geom is None or geom.is_empty:
        return []
    if geom.geom_type == 'Polygon':
        return [geom]
    if geom.geom_type == 'MultiPolygon':
        return list(geom.geoms)
    if hasattr(geom, 'geoms'):
        result = []
        for part in geom.geoms:
            result.extend(polygons_of(part))
        return result
    return []


def feature_key(feature):
    props = feature.get('properties') or {}
    ogc_fid = props.get('ogc_fid')
    if ogc_fid is not None:
        return (props.get('source'), ogc_fid)
    return (props.get('source'), props.get('id'),
            json.dumps(feature.get('geometry'), sort_keys=True))


def local_rings(poly, decimals=2):
    """Closed rings [[x, 0, z], ...] from a polygon already in the local frame."""
    rings = []
    for ring in (poly.exterior, *poly.interiors):
        coords = list(ring.coords)
        if len(coords) < 4:
            continue
        out = [[round(x, decimals), 0.0, round(z, decimals)] for x, z in coords]
        if len({(p[0], p[2]) for p in out[:-1]}) >= 3:
            rings.append(out)
    return rings


def centroid_of_rings(rings):
    pts = rings[0][:-1] or rings[0]
    xs = [p[0] for p in pts]
    zs = [p[2] for p in pts]
    return (sum(xs) / len(xs), sum(zs) / len(zs))


class TileWriter:
    """Lazily opened append-only JSONL writers for raw tiles."""

    def __init__(self, directory, tile_meters, origin, max_open=128):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.tile_meters = tile_meters
        self.origin = origin
        self.max_open = max_open
        self.handles = {}
        self.stats = {}

    def tile_id(self, x, z, level=0):
        size = self.tile_meters / (2 ** level)
        ix = math.floor((x - self.origin[0]) / size)
        iz = math.floor((z - self.origin[1]) / size)
        return level, ix, iz, f'tile-{level}-{ix}-{iz}'

    def path(self, tile_id):
        return self.directory / f'{tile_id}.jsonl'

    def write(self, level, ix, iz, tile_id, record):
        handle = self.handles.get(tile_id)
        if handle is None:
            if len(self.handles) >= self.max_open:
                old = next(iter(self.handles))
                self.handles.pop(old).close()
            handle = self.path(tile_id).open('a', encoding='utf-8')
            self.handles[tile_id] = handle
        handle.write(json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n')
        stat = self.stats.get(tile_id)
        h, cx, cz = record['height'], record['_cx'], record['_cz']
        if stat is None:
            self.stats[tile_id] = {'level': level, 'ix': ix, 'iz': iz,
                                   'count': 1, 'minHeight': h, 'maxHeight': h,
                                   'minX': cx, 'maxX': cx, 'minZ': cz, 'maxZ': cz}
        else:
            stat['count'] += 1
            stat['minHeight'] = min(stat['minHeight'], h)
            stat['maxHeight'] = max(stat['maxHeight'], h)
            stat['minX'] = min(stat['minX'], cx)
            stat['maxX'] = max(stat['maxX'], cx)
            stat['minZ'] = min(stat['minZ'], cz)
            stat['maxZ'] = max(stat['maxZ'], cz)

    def close(self):
        for handle in self.handles.values():
            handle.close()
        self.handles.clear()


def split_tiles(raw_dir, stats, tile_meters, origin, max_buildings, min_tile_meters=1500):
    """Split raw JSONL tiles quadtree-style until each leaf is <= max_buildings."""
    pending = [tid for tid, stat in stats.items() if stat['count'] > max_buildings]
    leaves = {tid for tid in stats if tid not in set(pending)}
    while pending:
        tid = pending.pop()
        path = raw_dir / f'{tid}.jsonl'
        stat = stats.get(tid, {})
        level = stat.get('level', 0)
        size = tile_meters / (2 ** level)
        lines = path.read_text(encoding='utf-8').splitlines()
        if len(lines) <= max_buildings or size / 2 < min_tile_meters:
            leaves.add(tid)
            continue
        children = {}
        for line in lines:
            record = json.loads(line)
            cx, cz = record['_cx'], record['_cz']
            child_level = level + 1
            child_size = size / 2
            cix = math.floor((cx - origin[0]) / child_size)
            ciz = math.floor((cz - origin[1]) / child_size)
            children.setdefault((cix, ciz), []).append(line)
        leaves.discard(tid)
        try:
            path.unlink()
        except OSError:
            pass
        for (cix, ciz), rows in sorted(children.items()):
            child_id = f'tile-{level + 1}-{cix}-{ciz}'
            child_path = raw_dir / f'{child_id}.jsonl'
            child_path.write_text('\n'.join(rows) + '\n', encoding='utf-8')
            stats[child_id] = {'level': level + 1, 'ix': cix, 'iz': ciz,
                               'count': len(rows)}
            if len(rows) > max_buildings:
                pending.append(child_id)
            else:
                leaves.add(child_id)
        print(f'  split {tid} ({len(lines)}) -> '
              f'{[len(v) for v in children.values()]}', flush=True)
    return sorted(leaves)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--meta', type=Path, default=DEFAULT_META)
    parser.add_argument('--extent', type=Path, default=DEFAULT_EXTENT)
    parser.add_argument('--cells-dir', type=Path, default=DEFAULT_CELLS)
    parser.add_argument('--out-dir', type=Path, default=DEFAULT_OUT)
    parser.add_argument('--tile-meters', type=float, default=16000)
    parser.add_argument('--max-buildings-per-tile', type=int, default=80000)
    parser.add_argument('--min-area', type=float, default=MIN_AREA)
    parser.add_argument('--dedupe-distance', type=float, default=1.5,
                        help='drop near-identical footprints (e.g. WFS/HF cell-boundary duplicates); 0 disables')
    parser.add_argument('--min-height', type=float, default=MIN_HEIGHT)
    parser.add_argument('--max-height', type=float, default=MAX_HEIGHT)
    args = parser.parse_args()

    boundary_meta = json.loads(args.meta.read_text(encoding='utf-8'))
    center = boundary_meta['center']
    crs = CRS.from_proj4(boundary_meta['crs'])
    to_local = Transformer.from_crs(4326, crs, always_xy=True)
    to_geo = Transformer.from_crs(crs, 4326, always_xy=True)
    origin_x, origin_y = to_local.transform(*center)

    def to_local_coords(coords):
        xs = [p[0] for p in coords]
        ys = [p[1] for p in coords]
        lx, ly = to_local.transform(xs, ys)
        return list(zip([x - origin_x for x in lx], [-(y - origin_y) for y in ly]))

    extent_wgs = make_valid(shape_from_file(args.extent))
    local_parts = [
        Polygon(to_local_coords(poly.exterior.coords),
                [to_local_coords(ring.coords) for ring in poly.interiors])
        for poly in polygons_of(extent_wgs)]
    extent_local = make_valid(unary_union(local_parts))
    prepared = prep(extent_local)
    minx, minz, maxx, maxz = extent_local.bounds
    tile_meters = args.tile_meters
    ox = math.floor(minx / tile_meters) * tile_meters
    oz = math.floor(minz / tile_meters) * tile_meters

    args.out_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = args.out_dir / '_tiles_raw'
    if raw_dir.exists():
        shutil.rmtree(raw_dir)
    writer = TileWriter(raw_dir, tile_meters, (ox, oz))

    cells = sorted(path for path in args.cells_dir.glob('cell-*.json')
                   if not path.name.endswith('.tmp'))
    print(f'Reading {len(cells)} raw GBA cell files...', flush=True)
    seen = set()
    counts = {'features': 0, 'duplicate': 0, 'badHeight': 0, 'badGeometry': 0,
              'outside': 0, 'smallArea': 0, 'clipped': 0, 'geomDuplicate': 0, 'kept': 0}
    dedupe_bucket = 4.0
    dedupe_grid = {}

    def geom_duplicate(cx, cz, area, height):
        bx, bz = int(math.floor(cx / dedupe_bucket)), int(math.floor(cz / dedupe_bucket))
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for item in dedupe_grid.get((bx + dx, bz + dz), ()):
                    if (math.hypot(cx - item[0], cz - item[1]) <= args.dedupe_distance
                            and abs(area - item[2]) <= max(5.0, item[2] * 0.05)
                            and abs(height - item[3]) <= max(0.2, item[3] * 0.10)):
                        return True
        return False

    def geom_remember(cx, cz, area, height):
        bx, bz = int(math.floor(cx / dedupe_bucket)), int(math.floor(cz / dedupe_bucket))
        dedupe_grid.setdefault((bx, bz), []).append((cx, cz, area, height))
    heights = []
    sources = {}
    started = time.time()
    for cell_index, path in enumerate(cells, 1):
        payload = json.loads(path.read_text(encoding='utf-8'))
        for feature in payload.get('features', []):
            counts['features'] += 1
            key = feature_key(feature)
            if key in seen:
                counts['duplicate'] += 1
                continue
            seen.add(key)
            props = feature.get('properties') or {}
            try:
                height = float(props.get('height'))
            except (TypeError, ValueError):
                counts['badHeight'] += 1
                continue
            if not math.isfinite(height) or not (args.min_height <= height <= args.max_height):
                counts['badHeight'] += 1
                continue
            geometry = feature.get('geometry') or {}
            if geometry.get('type') == 'Polygon':
                polygons = [geometry.get('coordinates') or []]
            elif geometry.get('type') == 'MultiPolygon':
                polygons = geometry.get('coordinates') or []
            else:
                counts['badGeometry'] += 1
                continue
            source = str(props.get('source') or 'unknown')
            source_id = str(props.get('ogc_fid') if props.get('ogc_fid') is not None
                            else props.get('id') or counts['features'])
            for part_index, polygon in enumerate(polygons):
                rings_wgs = [ring for ring in polygon if len(ring) >= 4]
                if not rings_wgs:
                    counts['badGeometry'] += 1
                    continue
                rings_local = [to_local_coords(ring) for ring in rings_wgs]
                try:
                    poly = Polygon(rings_local[0], rings_local[1:])
                    if not poly.is_valid:
                        poly = make_valid(poly)
                except Exception:
                    counts['badGeometry'] += 1
                    continue
                for candidate in polygons_of(poly):
                    if candidate.is_empty:
                        continue
                    if not prepared.intersects(candidate):
                        counts['outside'] += 1
                        continue
                    if candidate.area < args.min_area:
                        counts['smallArea'] += 1
                        continue
                    clipped = False
                    if not prepared.contains(candidate):
                        candidate = candidate.intersection(extent_local)
                        clipped = True
                        if candidate.is_empty:
                            counts['outside'] += 1
                            continue
                    parts = [part for part in polygons_of(candidate)
                             if part.area >= args.min_area]
                    if not parts:
                        counts['smallArea'] += 1
                        continue
                    if clipped:
                        counts['clipped'] += 1
                    for sub_index, part in enumerate(parts):
                        rings = local_rings(part)
                        if not rings:
                            counts['badGeometry'] += 1
                            continue
                        suffix = ''
                        if len(polygons) > 1:
                            suffix += f'-{part_index}'
                        if len(parts) > 1:
                            suffix += f'-p{sub_index}'
                        building_id = f'gba-{source}-{source_id}{suffix}'
                        cx, cz = centroid_of_rings(rings)
                        if args.dedupe_distance > 0:
                            if geom_duplicate(cx, cz, part.area, height):
                                counts['geomDuplicate'] += 1
                                continue
                            geom_remember(cx, cz, part.area, height)
                        level, ix, iz, tid = writer.tile_id(cx, cz)
                        record = {
                            'id': building_id,
                            'sourceId': source_id,
                            'source': source,
                            'name': f'GBA {source_id}',
                            'height': round(height, 2),
                            'heightSource': 'GBA LoD1 (3D-GloBFP/OSM)',
                            'ground': 0.0,
                            'foundation': 0.0,
                            'foundationDepth': 0.0,
                            'rings': rings,
                            '_cx': round(cx, 3),
                            '_cz': round(cz, 3),
                        }
                        writer.write(level, ix, iz, tid, record)
                        counts['kept'] += 1
                        heights.append(height)
                        sources[source] = sources.get(source, 0) + 1
            if cell_index % 20 == 0 and counts['features'] % 1 == 0:
                pass
        if cell_index % 20 == 0 or cell_index == len(cells):
            print(f'  {cell_index}/{len(cells)} cells; kept {counts["kept"]}, '
                  f'elapsed {time.time() - started:.0f}s', flush=True)
    writer.close()

    print(f'Splitting dense tiles (>{args.max_buildings_per_tile} buildings)...', flush=True)
    leaves = split_tiles(raw_dir, writer.stats, tile_meters, (ox, oz),
                         args.max_buildings_per_tile)
    tile_dir = args.out_dir / 'tiles'
    if tile_dir.exists():
        shutil.rmtree(tile_dir)
    tile_dir.mkdir(parents=True, exist_ok=True)
    manifest_tiles = []
    total = 0
    for tid in leaves:
        raw_path = raw_dir / f'{tid}.jsonl'
        if not raw_path.exists():
            continue
        lines = [line for line in raw_path.read_text(encoding='utf-8').splitlines()
                 if line.strip()]
        if not lines:
            continue
        stat = writer.stats[tid]
        level = stat['level']
        size = tile_meters / (2 ** level)
        tile_min_x = ox + stat['ix'] * size
        tile_min_z = oz + stat['iz'] * size
        buildings = []
        for line in lines:
            record = json.loads(line)
            record.pop('_cx', None)
            record.pop('_cz', None)
            buildings.append(record)
        min_h = min(b['height'] for b in buildings)
        max_h = max(b['height'] for b in buildings)
        min_x = min(p[0] for b in buildings for ring in b['rings'] for p in ring)
        max_x = max(p[0] for b in buildings for ring in b['rings'] for p in ring)
        min_z = min(p[2] for b in buildings for ring in b['rings'] for p in ring)
        max_z = max(p[2] for b in buildings for ring in b['rings'] for p in ring)
        geo_w, geo_s = to_geo.transform(origin_x + min_x, origin_y - max_z)
        geo_e, geo_n = to_geo.transform(origin_x + max_x, origin_y - min_z)
        meta = {
            'tileId': tid,
            'level': level,
            'tileSizeMeters': size,
            'unit': 'metres; local [east, up, -north]',
            'source': 'GlobalBuildingAtlas LoD1',
            'buildingCount': len(buildings),
            'minHeight': round(min_h, 2),
            'maxHeight': round(max_h, 2),
            'nominalBounds': [round(tile_min_x, 2), round(tile_min_x + size, 2),
                              round(tile_min_z, 2), round(tile_min_z + size, 2)],
            'localBounds': [round(min_x, 2), round(max_x, 2),
                            round(min_z, 2), round(max_z, 2)],
            'bbox': [round(geo_w, 6), round(geo_s, 6), round(geo_e, 6), round(geo_n, 6)],
        }
        payload = {'metadata': meta, 'buildings': buildings}
        tile_path = tile_dir / f'{tid}.json'
        tile_path.write_text(json.dumps(payload, ensure_ascii=False,
                                        separators=(',', ':')), encoding='utf-8')
        manifest_tiles.append({
            'id': tid, 'level': level, 'file': f'tiles/{tid}.json',
            'buildingCount': len(buildings),
            'minHeight': meta['minHeight'], 'maxHeight': meta['maxHeight'],
            'localBounds': meta['localBounds'], 'nominalBounds': meta['nominalBounds'],
            'bbox': meta['bbox'],
            'tileSizeMeters': size, 'bytes': tile_path.stat().st_size,
        })
        total += len(buildings)
        print(f'  wrote {tid}: {len(buildings)} buildings '
              f'({tile_path.stat().st_size / 1024 / 1024:.1f} MB)', flush=True)
    shutil.rmtree(raw_dir, ignore_errors=True)

    boundary_local = {
        'center': center,
        'crs': boundary_meta['crs'],
        'origin': [center[0], center[1], 0],
        'polygons': [[
            [list(p) for p in to_local_coords(poly.exterior.coords)],
            *[[list(p) for p in to_local_coords(ring.coords)] for ring in poly.interiors]
        ] for poly in polygons_of(extent_wgs)],
    }
    (args.out_dir / 'qingdao-extent-local.json').write_text(
        json.dumps(boundary_local, ensure_ascii=False, separators=(',', ':')),
        encoding='utf-8')
    building_meta = {
        'name': '青岛市 · 全市轮廓 · GBA LoD1',
        'meshType': 'json',
        'center': center,
        'bbox': boundary_meta['extentBounds'],
        'extentBounds': boundary_meta['extentBounds'],
        'adminBounds': boundary_meta['adminBounds'],
        'outline': {
            'source': boundary_meta['source'],
            'seawardBufferMeters': boundary_meta['bufferMeters'],
            'areaKm2': boundary_meta['extentAreaKm2'],
            'adminAreaKm2': boundary_meta['adminAreaKm2'],
            'seawardBufferAreaKm2': boundary_meta['seawardBufferAreaKm2'],
        },
        'source': 'GlobalBuildingAtlas LoD1 + DataV.GeoAtlas boundary',
        'sourceUrl': 'https://huggingface.co/datasets/zhu-xlab/GBA.LoD1',
        'license': 'CC BY-NC 4.0',
        'attribution': 'GlobalBuildingAtlas (TUM), 3D-GloBFP, © OpenStreetMap contributors',
        'buildingCount': total,
        'minHeight': round(min(heights), 2) if heights else 0,
        'maxHeight': round(max(heights), 2) if heights else 0,
        'baseElevation': 0,
        'metricProjection': 'local_tmerc',
        'coordinateSystem': f'local metric [east, up, -north]; origin at {center}; local_tmerc',
        'tileMeters': tile_meters,
        'tileCount': len(manifest_tiles),
        'filters': {'minHeight': args.min_height, 'maxHeight': args.max_height,
                    'minAreaMeters2': args.min_area},
        'counts': counts,
        'sourceCounts': sources,
        'heightSource': 'GBA LoD1 heights (3D-GloBFP/OSM fusion)',
        'limitations': [
            'GBA LoD1 is a model product; heights are not surveyed.',
            'License is CC BY-NC 4.0: non-commercial use with attribution.',
            'Base terrain is flat (no DEM); absolute elevations are not represented.',
            'City outline is administrative land plus a 2 km seaward coastal buffer.',
            'Full-detail data is split into tiles; a single merged mesh is not provided.',
        ],
    }
    (args.out_dir / 'qingdao-building-meta.json').write_text(
        json.dumps(building_meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    manifest = {
        'schema': 'uav-qingdao-tiles/1',
        'name': building_meta['name'],
        'center': center,
        'crs': boundary_meta['crs'],
        'tileMeters': tile_meters,
        'outlineFile': 'qingdao-extent-local.json',
        'buildingMeta': 'qingdao-building-meta.json',
        'totalBuildings': total,
        'tileCount': len(manifest_tiles),
        'tiles': manifest_tiles,
    }
    (tile_dir / 'manifest.json').write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    # Tile grid outlines clipped to the city+sea outline (for the local viewer).
    from shapely.geometry import box as _box
    grid_parts = []
    for tile in manifest_tiles:
        min_x, max_x, min_z, max_z = tile['nominalBounds']
        clipped = _box(min_x, min_z, max_x, max_z).intersection(extent_local)
        for poly in polygons_of(clipped):
            rings = [list(poly.exterior.coords)] + [list(r.coords) for r in poly.interiors]
            grid_parts.append({
                'tileId': tile['id'],
                'rings': [[[round(x, 2), round(z, 2)] for x, z in ring] for ring in rings],
            })
    (args.out_dir / 'qingdao-tile-grid.json').write_text(
        json.dumps({'lines': grid_parts}, ensure_ascii=False, separators=(',', ':')),
        encoding='utf-8')
    print(f'Done: {total} buildings in {len(manifest_tiles)} tiles; counts={counts}; '
          f'elapsed {time.time() - started:.0f}s', flush=True)


def shape_from_file(path):
    from shapely.geometry import shape
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if data.get('type') == 'FeatureCollection':
        return unary_union([shape(f['geometry']) for f in data['features']])
    if data.get('type') == 'Feature':
        return shape(data['geometry'])
    return shape(data)


if __name__ == '__main__':
    main()
