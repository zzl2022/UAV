"""Fetch clear (z13) 天地图 imagery for each Qingdao DEM block.

Each block's WGS84 bbox (the tight bbox of its terrain vertices) is resampled
from a z13 天地图 img_w Web-Mercator mosaic to a north-up EPSG:4326 texture at
approximately the native z13 resolution (about 15.4 m/px at Qingdao's latitude,
2x finer than the previous whole-city z12 image).  Tiles are cached by x/y so
block borders share downloads.
"""
from pathlib import Path
import argparse
import hashlib
import io
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import requests
from PIL import Image
from pyproj import Geod
from rasterio.enums import Resampling
from rasterio.transform import from_bounds, from_origin
from rasterio.warp import reproject

from fetch_tianditu_imagery import TILE_SIZE, get_tk, pixel

ROOT = Path(__file__).resolve().parents[1]
HEADERS = {'User-Agent': 'Mozilla/5.0 UAV-CNBH/1.0'}


def tile_pixel(lon, lat, zoom):
    return pixel(lon, lat, zoom)


def fetch_tile(cache, tk, zoom, x, y):
    path = cache / f'{zoom}_{x}_{y}.jpg'
    if path.exists() and path.stat().st_size > 200:
        return path.read_bytes()
    url = (f'https://t{x % 8}.tianditu.gov.cn/img_w/wmts?'
           f'SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=img'
           f'&STYLE=default&TILEMATRIXSET=w&FORMAT=tiles'
           f'&TILEMATRIX={zoom}&TILEROW={y}&TILECOL={x}&tk={tk}')
    last = None
    for attempt in range(4):
        try:
            response = requests.get(url, timeout=30, headers=HEADERS)
            response.raise_for_status()
            path.write_bytes(response.content)
            return response.content
        except Exception as error:
            last = error
            time.sleep(1 + attempt)
    raise RuntimeError(f'tianditu {zoom}/{x}/{y}: {last}')


def tile_range(bbox, zoom):
    west, south, east, north = bbox
    px0, py0 = pixel(west, north, zoom)
    px1, py1 = pixel(east, south, zoom)
    x0, y0 = math.floor(px0 / TILE_SIZE), math.floor(py0 / TILE_SIZE)
    x1, y1 = math.ceil(px1 / TILE_SIZE) - 1, math.ceil(py1 / TILE_SIZE) - 1
    return x0, y0, x1, y1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-dir', type=Path,
                        default=ROOT / 'artifacts/qingdao/model')
    parser.add_argument('--zoom', type=int, default=13)
    parser.add_argument('--max-size', type=int, default=4096)
    parser.add_argument('--tiles-dir', type=Path,
                        default=ROOT / 'artifacts/qingdao/imagery/tianditu-13')
    parser.add_argument('--skip-existing', action='store_true')
    args = parser.parse_args()
    manifest = json.loads((args.model_dir / 'blocks/manifest.json').read_text(encoding='utf-8'))
    tk = get_tk()
    args.tiles_dir.mkdir(parents=True, exist_ok=True)

    blocks = [b for b in manifest['blocks'] if b.get('bbox') and b.get('terrainVertices', 0) > 0]
    needed = {}
    for block in blocks:
        x0, y0, x1, y1 = tile_range(block['bbox'], args.zoom)
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                needed.setdefault((x, y), set()).add(block['id'])
    print(f'{len(blocks)} blocks need {len(needed)} unique z{args.zoom} 天地图 tiles', flush=True)
    failures = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(fetch_tile, args.tiles_dir, tk, args.zoom, x, y): (x, y)
                   for (x, y) in sorted(needed)}
        for index, future in enumerate(as_completed(futures), 1):
            x, y = futures[future]
            try:
                future.result()
            except Exception as error:
                failures.append((x, y, str(error)))
                print(f'  tile {x},{y} FAILED: {error}', flush=True)
            if index % 64 == 0 or index == len(futures):
                print(f'  {index}/{len(futures)} tiles', flush=True)
    if failures:
        raise SystemExit(f'{len(failures)} tiles failed; rerun to resume from cache')

    geod = Geod(ellps='WGS84')
    world_half = math.pi * 6378137
    resolution_merc = 2 * world_half / (TILE_SIZE * 2 ** args.zoom)
    total_bytes = 0
    for index, block in enumerate(blocks, 1):
        out = args.model_dir / block['imageryFile']
        meta_path = args.model_dir / block['imageryMeta']
        if args.skip_existing and out.exists() and meta_path.exists():
            continue
        west, south, east, north = block['bbox']
        x0, y0, x1, y1 = tile_range(block['bbox'], args.zoom)
        cols, rows = x1 - x0 + 1, y1 - y0 + 1
        gallery = Image.new('RGB', (cols * TILE_SIZE, rows * TILE_SIZE), (24, 34, 38))
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                data = (args.tiles_dir / f'{args.zoom}_{x}_{y}.jpg').read_bytes()
                gallery.paste(Image.open(io.BytesIO(data)).convert('RGB'),
                              ((x - x0) * TILE_SIZE, (y - y0) * TILE_SIZE))
        lon, lat = (west + east) / 2, (south + north) / 2
        span_x = geod.inv(west, lat, east, lat)[2]
        span_y = geod.inv(lon, south, lon, north)[2]
        # native z13 ground resolution at the block centre latitude
        native_res = (2 * math.pi * 6378137 / (TILE_SIZE * 2 ** args.zoom)) * math.cos(math.radians(lat))
        width = max(1, round(span_x / native_res))
        height = max(1, round(span_y / native_res))
        scale = min(1.0, args.max_size / max(width, height))
        width, height = max(1, round(width * scale)), max(1, round(height * scale))
        source_grid = from_origin(
            -world_half + x0 * TILE_SIZE * resolution_merc,
            world_half - y0 * TILE_SIZE * resolution_merc,
            resolution_merc, resolution_merc)
        target = np.empty((3, height, width), dtype=np.uint8)
        reproject(source=np.moveaxis(np.asarray(gallery), 2, 0), destination=target,
                  src_transform=source_grid, src_crs='EPSG:3857',
                  dst_transform=from_bounds(west, south, east, north, width, height),
                  dst_crs='EPSG:4326', resampling=Resampling.bilinear)
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(np.moveaxis(target, 0, 2)).save(
            out, quality=88, optimize=True, progressive=True)
        digest = hashlib.sha256(out.read_bytes()).hexdigest()
        meta = {
            'name': f'{manifest["name"]} · {block["id"]}',
            'blockId': block['id'],
            'source': '天地图 WMTS imagery (img_w)',
            'sourceUrl': 'https://www.tianditu.gov.cn/',
            'attribution': '© 天地图（国家地理信息公共服务平台）',
            'license': '天地图服务条款；仅用于演示/研究，保留署名',
            'bbox': block['bbox'],
            'image': out.name,
            'width': width, 'height': height,
            'nativeResolutionMeters': round(native_res, 2),
            'sourceCRS': 'EPSG:3857', 'sourceZoom': args.zoom,
            'tileRange': [x0, y0, x1, y1],
            'sourceTiles': cols * rows,
            'projection': 'EPSG:4326',
            'sha256': digest,
            'reprojected': 'z13 Web Mercator tiles resampled to north-up WGS84 block grid',
        }
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n',
                             encoding='utf-8')
        total_bytes += out.stat().st_size
        print(f'  [{index}/{len(blocks)}] {block["id"]}: {cols}x{rows} tiles -> '
              f'{width}x{height} ({out.stat().st_size / 1024:.0f} KB)', flush=True)
    print(f'Done: {total_bytes / 1024 / 1024:.1f} MB block imagery', flush=True)


if __name__ == '__main__':
    main()
