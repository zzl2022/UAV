"""Build the flat terrain mesh for the Qingdao outline (land + 2 km sea band).

The ground is triangulated exactly along the simplified admin+sea boundary
using Shapely's constrained Delaunay triangulation (no rectangular ground
plane).  UVs map vertices onto the tianditu EPSG:4326 imagery bbox so the
texture lines up with the local transverse-Mercator building frame.
"""
from pathlib import Path
import argparse
import json

from pyproj import CRS, Transformer
from shapely import constrained_delaunay_triangles, make_valid
from shapely.geometry import Polygon, shape
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--extent', type=Path,
                        default=ROOT / 'artifacts/qingdao/qingdao-extent.geojson')
    parser.add_argument('--boundary-meta', type=Path,
                        default=ROOT / 'artifacts/qingdao/qingdao-boundary-meta.json')
    parser.add_argument('--imagery-meta', type=Path,
                        default=ROOT / 'artifacts/qingdao/imagery/qingdao-imagery.json')
    parser.add_argument('--out', type=Path,
                        default=ROOT / 'artifacts/qingdao/model/qingdao-terrain.json')
    args = parser.parse_args()

    boundary_meta = json.loads(args.boundary_meta.read_text(encoding='utf-8'))
    imagery_meta = json.loads(args.imagery_meta.read_text(encoding='utf-8'))
    west, south, east, north = imagery_meta['bbox']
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

    data = json.loads(args.extent.read_text(encoding='utf-8'))
    extent = make_valid(shape(data['features'][0]['geometry']))
    positions, uvs, indices = [], [], []
    vertex_index = {}
    placement = []

    def vertex_id(x, z):
        key = (round(x, 3), round(z, 3))
        if key in vertex_index:
            return vertex_index[key]
        index = len(positions) // 3
        lon, lat = to_geo.transform(origin_x + x, origin_y - z)
        u = (lon - west) / (east - west)
        v = (lat - south) / (north - south)
        positions.extend([round(x, 2), 0.0, round(z, 2)])
        uvs.extend([round(u, 7), round(v, 7)])
        vertex_index[key] = index
        placement.append([round(x, 2), round(z, 2)])
        return index

    triangles = 0
    for polygon in polygons_of(extent):
        local = Polygon(to_local_coords(polygon.exterior.coords),
                        [to_local_coords(ring.coords) for ring in polygon.interiors])
        local = make_valid(local)
        mesh = constrained_delaunay_triangles(local)
        for tri in polygons_of(mesh):
            pts = list(tri.exterior.coords)[:3]
            ids = [vertex_id(x, z) for x, z in pts]
            if len(set(ids)) < 3:
                continue
            indices.extend(ids)
            triangles += 1
    xs = [p[0] for p in placement]
    zs = [p[1] for p in placement]
    out = {
        'positions': positions,
        'indices': indices,
        'uvs': uvs,
        'vertexCount': len(placement),
        'triangleCount': triangles,
        'min': 0.0,
        'max': 0.0,
        'bounds': [min(xs), max(xs), min(zs), max(zs)],
        'source': 'DataV Qingdao boundary + 2 km seaward buffer; flat elevation',
        'imageryBbox': imagery_meta['bbox'],
        'imagery': imagery_meta['image'],
        'width': imagery_meta['width'],
        'height': imagery_meta['height'],
        'note': 'Flat polygon ground mesh (no DEM elevation); UVs map to the WGS84 imagery extent.',
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')),
                        encoding='utf-8')
    print(f'Wrote {args.out}: {len(placement)} vertices, {triangles} triangles, '
          f'bounds {out["bounds"]}, {args.out.stat().st_size:,} bytes')


if __name__ == '__main__':
    main()
