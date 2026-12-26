"""Fill missing Qingdao GBA cells from the official HuggingFace GBA.LoD1 tiles.

The public TUM WFS occasionally rate-limits / times out; the eastern Qingdao
cells (all east of 120°E) can be recovered from the 5° GBA tiles:
  LoD1/asiaeast/e120_n40_e125_n35.json          (id -> height,var)
  Polygon/asiaeast/e120_n40_e125_n35.geojson    (non-ODbL polygons, EPSG:3857)
  GBA.ODbLPolygon/asiaeast/e120_n40_e125_n35.geojson (OSM polygons, EPSG:3857)

Only features intersecting the missing WFS cells are converted to WGS84 and
written as WFS-compatible cell JSON files, with unique hf-* OGC ids.
"""
from pathlib import Path
import argparse
import json
import math
import time

from pyproj import Transformer
from shapely.geometry import shape, box

ROOT = Path(__file__).resolve().parents[1]


def transform_coords(coords, fn):
    if coords and isinstance(coords[0], (int, float)):
        return fn(coords[0], coords[1])
    return [transform_coords(item, fn) for item in coords]


def transform_geometry(geometry, to_wgs):
    def ring(ring):
        xs = [p[0] for p in ring]
        ys = [p[1] for p in ring]
        lx, ly = to_wgs.transform(xs, ys)
        return [[round(x, 7), round(y, 7)] for x, y in zip(lx, ly)]

    if geometry['type'] == 'Polygon':
        return {'type': 'Polygon', 'coordinates': [ring(r) for r in geometry['coordinates']]}
    if geometry['type'] == 'MultiPolygon':
        return {'type': 'MultiPolygon',
                'coordinates': [[ring(r) for r in poly] for poly in geometry['coordinates']]}
    raise ValueError(geometry['type'])


def bbox_of_coords(geometry):
    xs, ys = [], []

    def walk(coords):
        if coords and isinstance(coords[0], (int, float)):
            xs.append(coords[0])
            ys.append(coords[1])
        else:
            for item in coords:
                walk(item)
    walk(geometry['coordinates'])
    return min(xs), min(ys), max(xs), max(ys)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path,
                        default=ROOT / 'artifacts/qingdao/gba/cells-0.05/cells-plan.json')
    parser.add_argument('--cells-dir', type=Path,
                        default=ROOT / 'artifacts/qingdao/gba/cells-0.05')
    parser.add_argument('--heights', type=Path,
                        default=ROOT / 'artifacts/qingdao/hf/lod1_e120_n40_e125_n35.json')
    parser.add_argument('--polygon', type=Path,
                        default=ROOT / 'artifacts/qingdao/hf/polygon_e120_n40_e125_n35.geojson')
    parser.add_argument('--odbl', type=Path,
                        default=ROOT / 'artifacts/qingdao/hf/odbl_e120_n40_e125_n35.geojson')
    parser.add_argument('--sources', nargs='*', default=None,
                        help='limit sources (default: all feature sources present)')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()

    plan = json.loads(args.plan.read_text(encoding='utf-8'))
    missing = []
    for cell in plan['cells']:
        if not (args.cells_dir / (cell['name'] + '.json')).exists():
            missing.append(cell)
    print(f'Missing cells: {len(missing)}', flush=True)
    if not missing:
        return
    t0 = time.time()
    heights_raw = json.loads(args.heights.read_text(encoding='utf-8'))
    heights = {key: item.get('height') for key, item in heights_raw.items()}
    print(f'Loaded {len(heights):,} heights in {time.time() - t0:.1f}s', flush=True)

    to_wgs = Transformer.from_crs(3857, 4326, always_xy=True)
    cell_features = {cell['name']: [] for cell in missing}
    seen = set()
    stats = {'features': 0, 'outside': 0, 'no_height': 0, 'bad_geometry': 0,
             'duplicate': 0, 'kept': 0, 'by_source': {}}

    def process_file(path):
        if not path.exists():
            print(f'  (skip missing file {path})', flush=True)
            return
        print(f'Scanning {path.name} ({path.stat().st_size / 1024 / 1024:.0f} MB)…', flush=True)
        with path.open('r', encoding='utf-8') as stream:
            for line_no, line in enumerate(stream, 1):
                if not line.startswith('{'):
                    continue
                if '"type": "Feature"' not in line and '"type":"Feature"' not in line:
                    continue
                if '"region": "CHN"' not in line and '"region":"CHN"' not in line:
                    continue
                try:
                    feature = json.loads(line.rstrip().rstrip(','))
                except ValueError:
                    continue
                if feature.get('type') != 'Feature':
                    continue
                props = feature.get('properties') or {}
                source = props.get('source')
                if args.sources and source not in args.sources:
                    continue
                feature_id = props.get('id')
                if not source or feature_id is None:
                    continue
                key = (source, feature_id)
                if key in seen:
                    stats['duplicate'] += 1
                    continue
                seen.add(key)
                stats['features'] += 1
                stats['by_source'][source] = stats['by_source'].get(source, 0) + 1
                region = props.get('region') or 'CHN'
                height = heights.get(f'{source}{feature_id}{region}')
                if height is None:
                    stats['no_height'] += 1
                    continue
                try:
                    geometry = transform_geometry(feature['geometry'], to_wgs)
                except (ValueError, KeyError, TypeError):
                    stats['bad_geometry'] += 1
                    continue
                minx, miny, maxx, maxy = bbox_of_coords(geometry)
                hits = [cell for cell in missing
                        if not (maxx < cell['bbox'][0] or minx > cell['bbox'][2]
                                or maxy < cell['bbox'][1] or miny > cell['bbox'][3])]
                if not hits:
                    stats['outside'] += 1
                    continue
                out_feature = {
                    'type': 'Feature',
                    'properties': {
                        'ogc_fid': f'hf-{source}-{feature_id}',
                        'source': source,
                        'id': feature_id,
                        'height': height,
                        'var': props.get('var'),
                        'region': region,
                    },
                    'geometry': geometry,
                }
                for cell in hits:
                    cell_features[cell['name']].append(out_feature)
                stats['kept'] += 1
                if stats['kept'] % 5000 == 0:
                    print(f'  kept {stats["kept"]:,} features; {time.time() - t0:.0f}s', flush=True)
                if line_no % 500000 == 0:
                    print(f'  line {line_no:,}; {time.time() - t0:.0f}s', flush=True)

    process_file(args.polygon)
    process_file(args.odbl)
    print(f'Stats: {stats}; elapsed {time.time() - t0:.0f}s', flush=True)
    if args.dry_run:
        print('Dry run: not writing cell files.')
        return
    for name, features in cell_features.items():
        if not features:
            continue
        payload = {'type': 'FeatureCollection', 'features': features}
        (args.cells_dir / (name + '.json')).write_text(
            json.dumps(payload, ensure_ascii=False, separators=(',', ':')),
            encoding='utf-8')
        print(f'  wrote {name}: {len(features)} features', flush=True)
    print(f'Wrote {sum(1 for v in cell_features.values() if v)} missing cells; '
          f'{stats["kept"]} HF features', flush=True)


if __name__ == '__main__':
    main()
