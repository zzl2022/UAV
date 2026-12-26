"""Fetch 天地图 WMTS imagery for a north-up WGS84 bbox and resample it correctly.

The older ``fetch_tianditu_imagery.py`` crops Web-Mercator pixels directly to a
WGS84 bbox, which is fine for a small airport site but drifts by kilometres on
a whole-city extent.  This variant stitches ``img_w`` tiles and resamples the
mosaic through inverse Web-Mercator to a north-up EPSG:4326 grid so the JPEG
UVs line up with WGS84-derived local terrain meshes.

Reads ``TIANDITU_TK`` / ``VITE_TIANDITU_TK`` from the environment or .env.local.
"""
from pathlib import Path
import argparse
import hashlib
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
from PIL import Image
from pyproj import Geod
from rasterio.enums import Resampling
from rasterio.transform import from_bounds, from_origin
from rasterio.warp import reproject

from fetch_tianditu_imagery import TILE_SIZE, fetch_tile, get_tk, pixel

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bbox', type=float, nargs=4, required=True,
                        metavar=('WEST', 'SOUTH', 'EAST', 'NORTH'))
    parser.add_argument('--zoom', type=int, default=12)
    parser.add_argument('--max-size', type=int, default=6144)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--meta', type=Path, required=True)
    parser.add_argument('--name', default=None)
    args = parser.parse_args()
    if args.max_size < 1 or not 0 <= args.zoom <= 23:
        parser.error('invalid max size or zoom')
    west, south, east, north = args.bbox
    if not (-180 <= west < east <= 180 and -85.0511 <= south < north <= 85.0511):
        parser.error('extent falls outside the Web Mercator tile grid')
    tk = get_tk()

    px0, py0 = pixel(west, north, args.zoom)
    px1, py1 = pixel(east, south, args.zoom)
    x0, y0 = math.floor(px0 / TILE_SIZE), math.floor(py0 / TILE_SIZE)
    x1, y1 = math.ceil(px1 / TILE_SIZE) - 1, math.ceil(py1 / TILE_SIZE) - 1
    columns, rows = x1 - x0 + 1, y1 - y0 + 1
    print(f'{args.name or args.out.stem}: {columns}x{rows} = '
          f'{columns * rows} 天地图 tiles at z{args.zoom}', flush=True)
    gallery = Image.new('RGB', (columns * TILE_SIZE, rows * TILE_SIZE),
                        (24, 34, 38))
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(fetch_tile, tk, args.zoom, x, y): (x, y)
                   for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)}
        for index, future in enumerate(as_completed(futures), 1):
            x, y = futures[future]
            gallery.paste(future.result(), ((x - x0) * TILE_SIZE,
                                            (y - y0) * TILE_SIZE))
            if index % 64 == 0 or index == len(futures):
                print(f'  {index}/{len(futures)} tiles', flush=True)

    lon, lat = (west + east) / 2, (south + north) / 2
    geod = Geod(ellps='WGS84')
    span_x = geod.inv(west, lat, east, lat)[2]
    span_y = geod.inv(lon, south, lon, north)[2]
    scale = args.max_size / max(span_x, span_y)
    width = max(1, round(span_x * scale))
    height = max(1, round(span_y * scale))
    world_half = math.pi * 6378137
    resolution = 2 * world_half / (TILE_SIZE * 2 ** args.zoom)
    source_grid = from_origin(
        -world_half + x0 * TILE_SIZE * resolution,
        world_half - y0 * TILE_SIZE * resolution,
        resolution, resolution)
    target = np.empty((3, height, width), dtype=np.uint8)
    print(f'  reprojecting {gallery.size} Web-Mercator mosaic -> '
          f'{width}x{height} EPSG:4326', flush=True)
    reproject(source=np.moveaxis(np.asarray(gallery), 2, 0), destination=target,
              src_transform=source_grid, src_crs='EPSG:3857',
              dst_transform=from_bounds(west, south, east, north, width, height),
              dst_crs='EPSG:4326', resampling=Resampling.bilinear)
    image = Image.fromarray(np.moveaxis(target, 0, 2))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    image.save(args.out, quality=88, optimize=True, progressive=True)
    digest = hashlib.sha256(args.out.read_bytes()).hexdigest()
    meta = {
        'name': args.name or args.out.stem,
        'source': '天地图 WMTS imagery (img_w)',
        'sourceUrl': 'https://www.tianditu.gov.cn/',
        'attribution': '© 天地图（国家地理信息公共服务平台）',
        'license': '天地图服务条款；仅用于演示/研究，保留署名',
        'bbox': [round(west, 6), round(south, 6), round(east, 6), round(north, 6)],
        'center': [round(lon, 6), round(lat, 6)],
        'image': args.out.name,
        'width': width,
        'height': height,
        'validTexturePixels': width * height,
        'sha256': digest,
        'sourceCRS': 'EPSG:3857',
        'sourceZoom': args.zoom,
        'tileRange': [x0, y0, x1, y1],
        'sourceTiles': (x1 - x0 + 1) * (y1 - y0 + 1),
        'projection': 'EPSG:4326',
        'reprojected': 'Web Mercator tile mosaic area-resampled to north-up WGS84 grid',
    }
    args.meta.parent.mkdir(parents=True, exist_ok=True)
    args.meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n',
                         encoding='utf-8')
    print(f'Saved {width}x{height} imagery to {args.out} '
          f'({args.out.stat().st_size:,} bytes)', flush=True)


if __name__ == '__main__':
    main()
