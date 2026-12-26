"""Build the Qingdao model outline: city land plus a 2 km seaward coastal band.

Boundaries come from the public DataV.GeoAtlas district polygons (370200_full
and the neighbouring Yantai/Weifang/Rizhao city polygons).  The seaward band is
computed in a local transverse-Mercator frame centred on Qingdao:

    extent = qingdao_land U ((buffer(qingdao_land, 2000 m) - qingdao_land)
                             - neighbour_land)

so the 2 km buffer only grows into the sea, not into neighbouring cities.
"""
from pathlib import Path
import argparse
import json
import math

import requests
from pyproj import CRS, Transformer
from shapely import make_valid
from shapely.geometry import Polygon, mapping, shape
from shapely.ops import transform, unary_union

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = ROOT / 'artifacts/qingdao/boundary'
CODES = {
    '370200': '青岛市',
    '370600': '烟台市',
    '370700': '潍坊市',
    '371100': '日照市',
}
DATAV = 'https://geo.datav.aliyun.com/areas_v3/bound/{code}_full.json'


def load_city(directory, code):
    path = directory / f'{code}_full.json'
    if not path.exists():
        directory.mkdir(parents=True, exist_ok=True)
        response = requests.get(DATAV.format(code=code), timeout=60,
                                headers={'User-Agent': 'Mozilla/5.0 UAV-CNBH/1.0'})
        response.raise_for_status()
        path.write_bytes(response.content)
    data = json.loads(path.read_text(encoding='utf-8'))
    parts = [make_valid(shape(feature['geometry'])) for feature in data['features']]
    return unary_union([part for part in parts if not part.is_empty]), data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boundary-dir', type=Path, default=DEFAULT_DIR)
    parser.add_argument('--buffer-meters', type=float, default=5000)
    parser.add_argument('--fill-holes', action='store_true', default=True,
                        help='fill sea/bay areas enclosed by the buffered outline')
    parser.add_argument('--simplify-meters', type=float, default=20)
    parser.add_argument('--out-prefix', type=Path,
                        default=ROOT / 'artifacts/qingdao/qingdao')
    args = parser.parse_args()

    qingdao, raw = load_city(args.boundary_dir, '370200')
    neighbours = unary_union([load_city(args.boundary_dir, code)[0]
                              for code in ('370600', '370700', '371100')])
    west, south, east, north = qingdao.bounds
    center = [round((west + east) / 2, 6), round((south + north) / 2, 6)]
    crs = CRS.from_proj4(
        f'+proj=tmerc +lat_0={center[1]} +lon_0={center[0]} '
        f'+k=1 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs')
    to_metric = Transformer.from_crs(4326, crs, always_xy=True)
    to_geo = Transformer.from_crs(crs, 4326, always_xy=True)
    qingdao_m = transform(to_metric.transform, qingdao)
    neighbours_m = transform(to_metric.transform, neighbours)
    buffered = qingdao_m.buffer(args.buffer_meters, quad_segs=12)
    seaward = buffered.difference(qingdao_m).difference(neighbours_m)
    extent_m = unary_union([qingdao_m, seaward])
    holes = [Polygon(ring) for geom in (extent_m.geoms if extent_m.geom_type == 'MultiPolygon' else [extent_m])
             for ring in geom.interiors]
    filled_holes_km2 = round(sum(hole.area for hole in holes) / 1e6, 2)
    if args.fill_holes and holes:
        # Remove interior rings: sea/bay areas fully enclosed by the buffered
        # outline (e.g. the inner part of Jiaozhou Bay) are part of the model,
        # not holes.
        shells = []
        for geom in (extent_m.geoms if extent_m.geom_type == 'MultiPolygon' else [extent_m]):
            shells.append(Polygon(geom.exterior))
        extent_m = unary_union(shells)
    if args.simplify_meters:
        extent_m = extent_m.simplify(args.simplify_meters, preserve_topology=True)
        shells = [Polygon(geom.exterior) for geom in (extent_m.geoms if extent_m.geom_type == 'MultiPolygon' else [extent_m])]
        extent_m = unary_union(shells)
    seaward = extent_m.difference(qingdao_m)
    extent = transform(to_geo.transform, extent_m)
    extent = make_valid(extent)
    ew, es, ee, en = extent.bounds
    parts = list(extent.geoms) if extent.geom_type == 'MultiPolygon' else [extent]
    admin_parts = list(qingdao.geoms) if qingdao.geom_type == 'MultiPolygon' else [qingdao]
    meta = {
        'name': '青岛市',
        'source': 'DataV.GeoAtlas district boundaries 370200/370600/370700/371100',
        'sourceUrl': 'https://geo.datav.aliyun.com/areas_v3/bound/{code}_full.json',
        'license': '公开行政区划边界数据，仅用于演示/研究',
        'bufferMeters': args.buffer_meters,
        'center': center,
        'crs': crs.to_proj4(),
        'adminBounds': [round(v, 6) for v in qingdao.bounds],
        'extentBounds': [round(v, 6) for v in extent.bounds],
        'adminAreaKm2': round(qingdao_m.area / 1e6, 2),
        'seawardBufferAreaKm2': round(seaward.area / 1e6, 2),
        'filledEnclosedWaterKm2': filled_holes_km2,
        'fillHoles': bool(args.fill_holes),
        'extentAreaKm2': round(extent_m.area / 1e6, 2),
        'adminParts': len(admin_parts),
        'extentParts': len(parts),
        'adminVertices': sum(len(ring.coords) for part in admin_parts
                             for ring in (part.exterior, *part.interiors)),
        'extentVertices': sum(len(ring.coords) for part in parts
                              for ring in (part.exterior, *part.interiors)),
        'districts': [feature['properties'].get('name') for feature in raw['features']],
        'simplifyMeters': args.simplify_meters,
    }
    args.out_prefix.parent.mkdir(parents=True, exist_ok=True)
    args.out_prefix.with_name(args.out_prefix.name + '-admin.geojson').write_text(
        json.dumps({'type': 'FeatureCollection', 'features': [
            {'type': 'Feature', 'properties': {'name': '青岛市', 'role': 'admin'},
             'geometry': mapping(qingdao)}]}, ensure_ascii=False, separators=(',', ':')),
        encoding='utf-8')
    args.out_prefix.with_name(args.out_prefix.name + '-extent.geojson').write_text(
        json.dumps({'type': 'FeatureCollection', 'features': [
            {'type': 'Feature', 'properties': {'name': '青岛市陆域+沿海2km'},
             'geometry': mapping(extent)}]}, ensure_ascii=False, separators=(',', ':')),
        encoding='utf-8')
    args.out_prefix.with_name(args.out_prefix.name + '-boundary-meta.json').write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    print(f'Wrote {args.out_prefix.name}-admin.geojson / -extent.geojson / -boundary-meta.json')


if __name__ == '__main__':
    main()
