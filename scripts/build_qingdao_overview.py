"""Build a lightweight whole-city overview from the full-detail Qingdao tiles.

Each occupied grid cell becomes one box whose footprint area equals the summed
building footprint area (capped at the cell size) and whose height is the
footprint-area-weighted mean building height.  This is only an overview aid
for the local viewer; the authoritative full-detail footprints stay in tiles/.
"""
from pathlib import Path
import argparse
import json
import math
import time

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = ROOT / 'artifacts/qingdao/model'


def ring_area(ring):
    return abs(sum(ring[i][0] * ring[(i + 1) % len(ring)][2]
                   - ring[(i + 1) % len(ring)][0] * ring[i][2]
                   for i in range(len(ring))) / 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-dir', type=Path, default=DEFAULT_MODEL)
    parser.add_argument('--grid-meters', type=float, default=500)
    args = parser.parse_args()
    manifest = json.loads((args.model_dir / 'tiles/manifest.json').read_text(encoding='utf-8'))
    cells = {}
    total = 0
    started = time.time()
    for index, tile in enumerate(manifest['tiles'], 1):
        payload = json.loads((args.model_dir / tile['file']).read_text(encoding='utf-8'))
        for building in payload['buildings']:
            ring = building['rings'][0]
            area = max(1.0, ring_area(ring[:-1] if ring[0] == ring[-1] else ring))
            xs = [p[0] for p in ring]
            zs = [p[2] for p in ring]
            cx = sum(xs) / len(xs)
            cz = sum(zs) / len(zs)
            h = building['height']
            ix = math.floor(cx / args.grid_meters)
            iz = math.floor(cz / args.grid_meters)
            cell = cells.get((ix, iz))
            if cell is None:
                cells[(ix, iz)] = {'area': area, 'hArea': area * h, 'sx': area * cx,
                                   'sz': area * cz, 'maxH': h, 'count': 1}
            else:
                cell['area'] += area
                cell['hArea'] += area * h
                cell['sx'] += area * cx
                cell['sz'] += area * cz
                cell['maxH'] = max(cell['maxH'], h)
                cell['count'] += 1
            total += 1
        if index % 10 == 0 or index == len(manifest['tiles']):
            print(f'  {index}/{len(manifest["tiles"])} tiles; {total} buildings; '
                  f'{len(cells)} cells; {time.time() - started:.0f}s', flush=True)
    boxes = []
    for (ix, iz), cell in sorted(cells.items()):
        area = cell['area']
        side = min(args.grid_meters * 0.92, max(20.0, math.sqrt(area)))
        boxes.append({
            'x': round(cell['sx'] / area, 2),
            'z': round(cell['sz'] / area, 2),
            'w': round(side, 2),
            'd': round(side, 2),
            'h': round(cell['hArea'] / area, 2),
            'maxH': round(cell['maxH'], 2),
            'count': cell['count'],
        })
    out = {
        'source': 'Derived from full GBA tiles for overview display only',
        'gridMeters': args.grid_meters,
        'boxCount': len(boxes),
        'buildingCount': total,
        'note': 'Box footprint side = sqrt(sum footprint area), capped at 0.92*grid; height = area-weighted mean height.',
        'boxes': boxes,
    }
    path = args.model_dir / 'qingdao-overview.json'
    path.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')),
                    encoding='utf-8')
    print(f'Wrote {path}: {len(boxes)} boxes from {total} buildings, '
          f'{path.stat().st_size:,} bytes')


if __name__ == '__main__':
    main()
