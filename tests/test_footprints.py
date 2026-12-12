import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
from pyproj import Transformer
import rasterio
from shapely import STRtree
from shapely.geometry import Polygon

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'public/data'
sys.path.insert(0, str(ROOT / 'scripts'))
from wuxi_footprints import polygon_from_building
from build_custom_site import copy_zhengzhou_imagery, zhengzhou_alignment


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


class FootprintTest(unittest.TestCase):
    def test_erqi_calibrated_outlines_match_geographic_controls_and_clear_neighbours(self):
        folder = DATA / 'sites/zhengzhou'
        recipe = read(folder / 'zhengzhou-alignment.json')
        city = read(folder / 'zhengzhou-gba.json')
        meta, buildings = city['metadata'], city['buildings']
        matrix = np.array(meta['ecefTransform']).reshape(4, 4, order='F')
        to_geo = Transformer.from_crs(4978, 4979, always_xy=True)
        indices = {b['id']: i for i, b in enumerate(buildings)}
        polygons = [polygon_from_building(b) for b in buildings]
        neighbours = STRtree(polygons)
        self.assertEqual(set(recipe['footprints']), set(meta['footprintAlignment']['buildingIds']))
        for key, outline in recipe['footprints'].items():
            i = indices[key]
            east, up, south = np.array(buildings[i]['rings'][0]).T
            xyz = matrix[:3, :3] @ np.stack([east, -south, up]) + matrix[:3, 3, None]
            lon, lat, _ = to_geo.transform(*xyz)
            # Ring Y is the level base of the extrusion, while X/Z follow the ground.
            np.testing.assert_allclose(np.column_stack([lon, lat]), [*outline, outline[0]], rtol=0, atol=2e-7)
        self.assertTrue(all(p.is_valid for p in polygons))

        def lonlat_ring(building):
            for ring in building['rings']:
                east, up, south = np.array(ring).T
                xyz = matrix[:3, :3] @ np.stack([east, -south, up]) + matrix[:3, 3, None]
                lon, lat, _ = to_geo.transform(*xyz)
                yield from zip(lon, lat)

        # The calibrated source-adjacency control only covers the original
        # Zhengzhou AOI.  GBA footprints added by the 1 km railway extension
        # may touch or slightly overlap; they are not part of this control.
        old = meta['extension']['originalBbox']
        original = set()
        for building in buildings:
            if building['id'].startswith('gba-'):
                continue
            if all(old[0] - 1e-9 <= lon <= old[2] + 1e-9
                   and old[1] - 1e-9 <= lat <= old[3] + 1e-9
                   for lon, lat in lonlat_ring(building)):
                original.add(building['id'])
        self.assertEqual(len(original), meta['extension']['originalBuildingCount'])
        touching = []
        for i, j in zip(*neighbours.query(polygons, predicate='intersects')):
            if i < j and buildings[i]['id'] in original and buildings[j]['id'] in original:
                self.assertEqual(polygons[i].intersection(polygons[j]).area, 0)
                touching.append(' '.join(sorted((buildings[i]['id'], buildings[j]['id']))))
        # Reference pairs were computed in the source SHP, inside the same AOI.
        source = recipe['sourceAdjacency']
        self.assertEqual(meta['sources'][meta['boundaryFile']], source['boundarySha256'])
        self.assertEqual(len(touching), source['pairs'])
        self.assertEqual(hashlib.sha256('\n'.join(sorted(touching)).encode()).hexdigest(), source['pairIdsSha256'])

    def test_erqi_reference_requires_matching_vectors_and_texture_extent(self):
        folder = DATA / 'sites/zhengzhou'
        meta = read(folder / 'zhengzhou-gba-meta.json')
        hashes = {Path(path).suffix: digest for path, digest in meta['sources'].items()
                  if path.startswith('建筑矢量/') and Path(path).suffix in {'.prj', '.dbf', '.shp'}}
        self.assertIsNotNone(zhengzhou_alignment(hashes))
        self.assertIsNone(zhengzhou_alignment({**hashes, '.dbf': ''}))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'imported-imagery.jpg'
            self.assertIsNone(copy_zhengzhou_imagery(output, {**meta, 'bbox': [112, 33, 114, 35]}))
            self.assertFalse(output.exists())
            image = copy_zhengzhou_imagery(output, meta)
            self.assertEqual(image['image'], output.name)
            self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(), meta['imagerySha256'])

    def test_wuxi_uses_separate_footprints_and_matching_glb(self):
        folder = DATA / 'sites/wuxi'
        model = read(folder / 'wuxi-gba.json')
        glb_meta = read(folder / 'wuxi-gba-meta.json')
        self.assertEqual(glb_meta['buildingCount'], len(model['buildings']))
        self.assertEqual(glb_meta['glb']['sha256'],
                         hashlib.sha256((folder / 'wuxi-gba.glb').read_bytes()).hexdigest())
        core = model['metadata']['coreBuilding']
        self.assertEqual(core['rings'], next(b['rings'] for b in model['buildings'] if b['id'] == core['id']))
        self.assertNotIn('gba-ours2-11755499-0', {b['id'] for b in model['buildings']})
        footprints = [polygon_from_building(building) for building in model['buildings']]
        self.assertTrue(all(p.is_valid for p in footprints))
        for i, j in zip(*STRtree(footprints).query(footprints, predicate='intersects')):
            if i < j:
                # Allow centimetre rounding at formerly crossing boundaries.
                self.assertLess(footprints[i].intersection(footprints[j]).area, 0.1)

    def test_wenbo_corridor_matches_image_and_enu_model(self):
        city = read(DATA / 'city.json')
        metadata = city['metadata']
        correction, = metadata['footprintCorrections']
        self.assertEqual(correction['sourceIndex'], 13492)
        building_id = f"{correction['sourceId']}-{correction['sourceIndex']}-0"
        corridor = next(b for b in city['buildings'] if b['id'] == building_id)
        feature = next(f for f in read(DATA / 'buildings.geojson')['features']
                       if f['properties']['source_index'] == correction['sourceIndex'])
        ring, = feature['geometry']['coordinates'][0]
        self.assertEqual(corridor['height'], 7)
        self.assertTrue(Polygon(ring).is_valid)
        photo = ROOT / '创意二文件/创意二数据集/区域数据/影像/raster.tif'
        with rasterio.open(photo) as image:
            x, y = zip(*[(~image.transform) @ tuple(point) for point in ring])
        self.assertAlmostEqual(min(x), 2865.0, delta=0.1)
        self.assertAlmostEqual(min(y), 1125.0, delta=0.1)
        self.assertAlmostEqual(max(x), 2888.1, delta=0.1)

        matrix = np.array(metadata['ecefTransform']).reshape(4, 4, order='F')
        lon, lat = zip(*ring)
        ecef = Transformer.from_crs(4979, 4978, always_xy=True)
        xyz = np.array(ecef.transform(lon, lat, np.full(len(ring), corridor['ground']))).T
        east, north, up = ((xyz - matrix[:3, 3]) @ matrix[:3, :3]).T
        np.testing.assert_allclose(corridor['rings'][0], np.column_stack((east, up, -north)), atol=0.001)
