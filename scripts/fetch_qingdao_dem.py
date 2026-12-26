"""Fetch Terrarium (SRTM/NED) DEM tiles for the Qingdao extent and save GeoTIFF.

Terrarium tiles are 256x256 RGB PNGs where elevation in metres is
  (R * 256 + G + B / 256) - 32768.
The z12 mosaic is resampled (bilinear) to a north-up EPSG:4326 grid matching
the Tianditu imagery extent so terrain, buildings and imagery share UVs.
"""
from pathlib import Path
import argparse
import io
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_bounds, from_origin
from rasterio.warp import reproject
from PIL import Image
import requests

ROOT = Path(__file__).resolve().parents[1]
TERRARIUM = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'
HEADERS = {'User-Agent': 'Mozilla/5.0 UAV-CNBH/1.0'}


def pixel(lon, lat, zoom):
    n = 256 * 2 ** zoom
    x = (lon + 180.0) / 360.0 * n
    rad = math.radians(lat)
    y = (1 - math.log(math.tan(rad) + 1 / math.cos(rad)) / math.pi) / 2 * n
    return x, y


def decode_tile(data):
    image = Image.open(io.BytesIO(data)).convert('RGB')
    rgb = np.asarray(image).astype(np.float64)
    return rgb[..., 0] * 256.0 + rgb[..., 1] + rgb[..., 2] / 256.0 - 32768.0


def fetch_tile(cache, zoom, x, y):
    path = cache / f'{zoom}_{x}_{y}.png'
    if path.exists() and path.stat().st_size > 100:
        return path.read_bytes()
    last = None
    for attempt in range(4):
        try:
            response = requests.get(TERRARIUM.format(z=zoom, x=x, y=y),
                                    timeout=30, headers=HEADERS)
            response.raise_for_status()
            path.write_bytes(response.content)
            return response.content
        except Exception as error:
            last = error
            time.sleep(1 + attempt)
    raise RuntimeError(f'terrarium {zoom}/{x}/{y}: {last}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bbox', type=float, nargs=4,
                        default=[119.486712, 35.531013, 121.12237, 37.148842],
                        metavar=('WEST', 'SOUTH', 'EAST', 'NORTH'))
    parser.add_argument('--zoom', type=int, default=12)
    parser.add_argument('--width', type=int, default=5025)
    parser.add_argument('--height', type=int, default=6144)
    parser.add_argument('--tiles-dir', type=Path,
                        default=ROOT / 'artifacts/qingdao/dem/terrarium-12')
    parser.add_argument('--out', type=Path,
                        default=ROOT / 'artifacts/qingdao/model/qingdao-dem.tif')
    parser.add_argument('--meta', type=Path,
                        default=ROOT / 'artifacts/qingdao/model/qingdao-dem.json')
    args = parser.parse_args()
    west, south, east, north = args.bbox
    px0, py0 = pixel(west, north, args.zoom)
    px1, py1 = pixel(east, south, args.zoom)
    x0, y0 = math.floor(px0 / 256), math.floor(py0 / 256)
    x1, y1 = math.ceil(px1 / 256) - 1, math.ceil(py1 / 256) - 1
    cols, rows = x1 - x0 + 1, y1 - y0 + 1
    print(f'Fetching {cols}x{rows} = {cols * rows} Terrarium tiles at z{args.zoom}', flush=True)
    args.tiles_dir.mkdir(parents=True, exist_ok=True)
    gallery = np.zeros((rows * 256, cols * 256), dtype=np.float32)
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(fetch_tile, args.tiles_dir, args.zoom, x, y): (x, y)
                   for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)}
        for index, future in enumerate(as_completed(futures), 1):
            x, y = futures[future]
            elevation = decode_tile(future.result()).astype(np.float32)
            gallery[(y - y0) * 256:(y - y0 + 1) * 256,
                    (x - x0) * 256:(x - x0 + 1) * 256] = elevation
            if index % 64 == 0 or index == len(futures):
                print(f'  {index}/{len(futures)} tiles', flush=True)

    world_half = math.pi * 6378137
    resolution = 2 * world_half / (256 * 2 ** args.zoom)
    source_grid = from_origin(-world_half + x0 * 256 * resolution,
                              world_half - y0 * 256 * resolution,
                              resolution, resolution)
    target = np.zeros((args.height, args.width), dtype=np.float32)
    print('  reprojecting to EPSG:4326 WGS84 grid', flush=True)
    reproject(source=gallery, destination=target,
              src_transform=source_grid, src_crs='EPSG:3857',
              dst_transform=from_bounds(west, south, east, north, args.width, args.height),
              dst_crs='EPSG:4326', resampling=Resampling.bilinear)
    # Terrarium oceans are negative/zero; clamp to sea level. Remove isolated
    # SRTM/Terrarium spikes that jump hundreds of metres above their 3x3
    # neighbourhood (a few corrupted pixels exist near 119.76E, 36.03N).
    target = np.clip(target, 0.0, 3000.0)
    padded = np.pad(target, 1, mode='edge')
    neighbours = np.stack([
        padded[1 + dy:1 + dy + target.shape[0], 1 + dx:1 + dx + target.shape[1]]
        for dy in (-1, 0, 1) for dx in (-1, 0, 1)
    ])
    local_median = np.median(neighbours, axis=0)
    spikes = (target - local_median > 500.0) & (target > 800.0)
    if spikes.any():
        print(f'  replacing {int(spikes.sum())} isolated DEM spike pixels', flush=True)
        target[spikes] = local_median[spikes]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    profile = {
        'driver': 'GTiff', 'height': args.height, 'width': args.width, 'count': 1,
        'dtype': 'float32', 'crs': 'EPSG:4326',
        'transform': from_bounds(west, south, east, north, args.width, args.height),
        'nodata': -9999.0, 'compress': 'deflate', 'predictor': 2, 'tiled': True,
        'blockxsize': 256, 'blockysize': 256,
    }
    with rasterio.open(args.out, 'w', **profile) as dst:
        dst.write(target, 1)
    land = target[target > 0.5]
    meta = {
        'name': '青岛市 DEM（Terrarium / SRTM 30 m）',
        'source': 'Mapzen/Terrarium elevation tiles (SRTM/NED, NASA/USGS)',
        'sourceUrl': TERRARIUM.replace('{z}/{x}/{y}', ''),
        'attribution': 'SRTM / NASA, USGS; Terrarium tiles by Mapzen/AWS Open Data',
        'license': '公共领域地形数据；仅用于演示/研究',
        'bbox': [round(v, 6) for v in args.bbox],
        'width': args.width, 'height': args.height,
        'sourceZoom': args.zoom,
        'tileRange': [x0, y0, x1, y1],
        'tileCount': cols * rows,
        'elevationMin': round(float(target.min()), 2),
        'elevationMax': round(float(target.max()), 2),
        'landMax': round(float(land.max()), 2) if land.size else 0,
        'seaLevel': 0.0,
        'verticalUnit': 'metre (SRTM/EGM96-ish; not locally levelled)',
        'image': args.out.name,
        'sha256': None,
    }
    import hashlib
    meta['sha256'] = hashlib.sha256(args.out.read_bytes()).hexdigest()
    args.meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Saved {args.out} ({args.out.stat().st_size / 1024 / 1024:.1f} MB), '
          f'elevation {meta["elevationMin"]}–{meta["elevationMax"]} m, '
          f'land max {meta["landMax"]} m', flush=True)


if __name__ == '__main__':
    main()
