"""Fetch GlobalBuildingAtlas LoD1 features for every WFS cell touching a polygon.

The public GBA WFS rejects large bboxes (BBOX_TOO_LARGE), so this script splits
the polygon bbox into small WGS84 cells, skips cells that do not touch the
polygon, fetches the remaining cells with retries and caches each raw response
so an interrupted download can be resumed.

This is a data-preparation helper: it only stores GBA responses, it does not
clip or transform the features.
"""
from pathlib import Path
import argparse
import http.client
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from shapely.geometry import box, shape
from shapely.prepared import prep
from shapely.ops import unary_union
from shapely import make_valid

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://tubvsig-so2sat-vm1.srv.mwn.de'
LAYER = 'global3D:lod1_global'
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                  'AppleWebKit/537.36 Chrome/130 Safari/537.36',
    'Referer': BASE + '/',
}


def load_geometry(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if data.get('type') == 'FeatureCollection':
        geoms = [shape(f['geometry']) for f in data.get('features', [])]
    elif data.get('type') == 'Feature':
        geoms = [shape(data['geometry'])]
    else:
        geoms = [shape(data)]
    geoms = [make_valid(g) for g in geoms if g is not None and not g.is_empty]
    if not geoms:
        raise SystemExit(f'{path} 不包含有效多边形')
    return unary_union(geoms)


def fetch_cell(bbox, timeout=240, retries=4):
    last = None
    for attempt in range(retries):
        session = requests.Session()
        session.headers.update(HEADERS)
        try:
            session.get(BASE + '/', timeout=60).raise_for_status()
            token = session.get(BASE + '/viewer-session', timeout=60).json()['viewerSession']
            params = {
                'service': 'WFS', 'version': '2.0.0', 'request': 'GetFeature',
                'typeNames': LAYER, 'outputFormat': 'application/json',
                'srsName': 'EPSG:4326',
                'bbox': ','.join(f'{value:.6f}' for value in bbox) + ',EPSG:4326',
                'viewerSession': token,
            }
            response = session.get(BASE + '/geoserver/ows', params=params,
                                   timeout=timeout)
            if response.status_code == 200:
                payload = response.json()
                if payload.get('type') != 'FeatureCollection':
                    raise ValueError('响应不是 FeatureCollection')
                return payload
            if response.status_code == 400 and 'BBOX_TOO_LARGE' in response.text:
                raise BboxTooLarge(response.text[:120])
            if response.status_code in (429, 503):
                wait = response.headers.get('Retry-After')
                delay = float(wait) if wait and wait.replace('.', '', 1).isdigit() else (25 + 15 * attempt)
                last = RuntimeError(f'HTTP {response.status_code}')
                time.sleep(min(90, delay))
                continue
            response.raise_for_status()
        except BboxTooLarge:
            raise
        except (requests.RequestException, ValueError, KeyError,
                http.client.IncompleteRead, ConnectionError, OSError) as error:
            last = error
            time.sleep(min(20, 2 * (attempt + 1)))
    raise RuntimeError(f'GBA WFS failed for {bbox}: {last}')


class BboxTooLarge(RuntimeError):
    pass


def split_cell(bbox):
    west, south, east, north = bbox
    mx, my = (west + east) / 2, (south + north) / 2
    return [(west, south, mx, my), (mx, south, east, my),
            (west, my, mx, north), (mx, my, east, north)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boundary', type=Path, required=True,
                        help='GeoJSON polygon (city/land) used to select cells')
    parser.add_argument('--cell', type=float, default=0.05,
                        help='grid cell size in degrees (default 0.05)')
    parser.add_argument('--out-dir', type=Path, required=True)
    parser.add_argument('--workers', type=int, default=6)
    parser.add_argument('--delay', type=float, default=0.4,
                        help='delay after each WFS request in a worker')
    parser.add_argument('--timeout', type=float, default=240)
    parser.add_argument('--retries', type=int, default=4)
    parser.add_argument('--min-cell', type=float, default=0.0125,
                        help='stop splitting a BBOX_TOO_LARGE cell below this size')
    parser.add_argument('--max-depth', type=int, default=2)
    parser.add_argument('--refresh', action='store_true')
    parser.add_argument('--only', nargs=2, type=float, metavar=('I', 'J'),
                        help='fetch a single grid cell (for testing)')
    args = parser.parse_args()

    area = load_geometry(args.boundary)
    west, south, east, north = area.bounds
    cell = args.cell
    x0 = math.floor(west / cell) * cell
    y0 = math.floor(south / cell) * cell
    nx = math.ceil((east - x0) / cell)
    ny = math.ceil((north - y0) / cell)
    prepared = prep(area)
    cells = []
    for i in range(nx):
        for j in range(ny):
            bbox = (round(x0 + i * cell, 6), round(y0 + j * cell, 6),
                    round(x0 + (i + 1) * cell, 6), round(y0 + (j + 1) * cell, 6))
            if not prepared.intersects(box(*bbox)):
                continue
            if args.only and (i, j) != (int(args.only[0]), int(args.only[1])):
                continue
            cells.append((f'cell-{i}-{j}', bbox))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    plan = [{'name': name, 'bbox': bbox} for name, bbox in cells]
    (args.out_dir / 'cells-plan.json').write_text(
        json.dumps({'boundary': str(args.boundary), 'cell': cell,
                    'grid': [nx, ny], 'cells': plan}, ensure_ascii=False),
        encoding='utf-8')
    print(f'Polygon bbox {tuple(round(v, 4) for v in (west, south, east, north))}; '
          f'{nx}x{ny} grid, {len(cells)} cells touch the polygon', flush=True)

    def load_cell(name, bbox, depth=0):
        path = args.out_dir / (name + '.json')
        if path.exists() and not args.refresh:
            try:
                payload = json.loads(path.read_text(encoding='utf-8'))
                if payload.get('type') == 'FeatureCollection':
                    return name, len(payload.get('features', [])), 'cache'
            except (ValueError, UnicodeError):
                pass
        try:
            payload = fetch_cell(bbox, timeout=args.timeout, retries=args.retries)
        except BboxTooLarge:
            span = max(bbox[2] - bbox[0], bbox[3] - bbox[1])
            if depth >= args.max_depth or span / 2 < args.min_cell:
                raise
            features = []
            for index, sub in enumerate(split_cell(bbox)):
                sub_name = f'{name}-s{index}'
                _, count, state = load_cell(sub_name, sub, depth + 1)
                sub_path = args.out_dir / (sub_name + '.json')
                features.extend(json.loads(sub_path.read_text(encoding='utf-8')).get('features', []))
                print(f'  split {name} -> {sub_name}: {count} features', flush=True)
            payload = {'type': 'FeatureCollection', 'features': features}
        tmp = path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(payload, ensure_ascii=False,
                                  separators=(',', ':')), encoding='utf-8')
        tmp.replace(path)
        time.sleep(args.delay)
        return name, len(payload.get('features', [])), 'fetched'

    done, failed, total_features = 0, [], 0
    started = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(load_cell, name, bbox): (name, bbox)
                   for name, bbox in cells}
        for future in as_completed(futures):
            name, bbox = futures[future]
            done += 1
            try:
                _, count, state = future.result()
                total_features += count
                if state != 'cache' or done % 20 == 0 or done == len(cells):
                    print(f'[{done}/{len(cells)}] {name}: {count} features ({state}); '
                          f'elapsed {time.time() - started:.0f}s', flush=True)
            except Exception as error:
                failed.append({'name': name, 'bbox': bbox, 'error': str(error)})
                print(f'[{done}/{len(cells)}] {name} FAILED: {error}', flush=True)
    (args.out_dir / 'failures.json').write_text(
        json.dumps(failed, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Done: {done - len(failed)}/{len(cells)} cells, '
          f'{total_features} features, {len(failed)} failed, '
          f'{time.time() - started:.0f}s', flush=True)
    if failed:
        raise SystemExit(f'{len(failed)} cells failed; rerun to resume from cache')


if __name__ == '__main__':
    main()
