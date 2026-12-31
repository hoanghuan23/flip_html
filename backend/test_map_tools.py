import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs

from backend.agent import map_tools
from backend.agent.map_tools import MapTools, chain_ways, mercator, projector, road_key, valid_bbox
from backend.agent.tools import TOOLS

BBOX = [106.70, 10.765, 106.765, 10.805]


def basemap_meta(width=3840, height=2160, zoom=14.0):
    world = 512 * 2 ** zoom * 2
    cx, cy = mercator(106.7325, 10.785)
    return {'image': 'base-dark.png', 'width': width, 'height': height, 'theme': 'dark', 'zoom': zoom,
            'center': [106.7325, 10.785], 'bounds': BBOX,
            'projection': {'type': 'web-mercator', 'worldSize': world,
                           'origin': [cx * world - width / 2, cy * world - height / 2]},
            'attribution': map_tools.ATTRIBUTION}


def way(name, coords, highway='primary', oneway=None):
    tags = {'name': name, 'highway': highway}
    if oneway:
        tags['oneway'] = 'yes'
    return {'type': 'way', 'tags': tags, 'geometry': [{'lon': x, 'lat': y} for x, y in coords]}


class MapToolsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.workspace, self.cache = root / 'ws', root / 'cache'
        self.workspace.mkdir()
        self.tools = MapTools(self.workspace, self.cache)

    def tearDown(self):
        self.temporary.cleanup()

    def write_basemap(self):
        (self.workspace / 'maps').mkdir(exist_ok=True)
        (self.workspace / 'maps' / 'base-dark.png').write_bytes(b'png')
        (self.workspace / 'maps' / 'base-dark.png.json').write_text(json.dumps(basemap_meta()), encoding='utf-8')
        return 'maps/base-dark.png'

    def test_tools_are_offered_to_the_agent(self):
        self.assertTrue({'geocode_places', 'fetch_roads', 'bake_basemap', 'route_path', 'render_frames'} <= {tool['name'] for tool in TOOLS})

    def test_projection_puts_the_center_in_the_middle_of_the_image(self):
        x, y = projector(basemap_meta())(106.7325, 10.785)
        self.assertAlmostEqual(x, 1920, delta=.2)
        self.assertAlmostEqual(y, 1080, delta=.2)
        east, _ = projector(basemap_meta())(106.74, 10.785)
        self.assertGreater(east, x)

    def test_geocode_rejects_a_fallback_to_the_city(self):
        rows = [{'lat': '21.02', 'lon': '105.84', 'boundingbox': ['21', '21.1', '105.8', '105.9'],
                 'display_name': 'Hà Nội, Việt Nam', 'name': 'Hà Nội', 'type': 'administrative', 'category': 'boundary'}]
        with patch.object(map_tools, 'http_json', return_value=rows), patch.object(map_tools.time, 'sleep'):
            place = self.tools.call('geocode_places', {'names': ['Nhà thờ Lớn Hà Nội'], 'near': 'Hà Nội'})['places'][0]
        self.assertFalse(place['found'])
        self.assertIn('near', place['hint'])
        self.assertNotIn('lon', place)

    def test_route_goes_around_water_and_names_streets(self):
        # A square block: the short diagonal is a footway closed to walkers, so the route takes two sides.
        def ways(*rows):
            return {'elements': [{'type': 'way', 'nodes': nodes, 'tags': tags,
                                  'geometry': [{'lon': x, 'lat': y} for x, y in coords]}
                                 for nodes, coords, tags in rows]}
        a, b, c, d = [106.70, 10.77], [106.71, 10.77], [106.71, 10.78], [106.70, 10.78]
        data = ways(([1, 2], [a, b], {'highway': 'residential', 'name': 'Phố Nam'}),
                    ([2, 3], [b, c], {'highway': 'residential', 'name': 'Phố Đông'}),
                    ([1, 4], [a, d], {'highway': 'residential', 'name': 'Phố Tây', 'oneway': 'yes'}),
                    ([4, 3], [d, c], {'highway': 'residential', 'name': 'Phố Bắc', 'oneway': 'yes'}),
                    ([1, 3], [a, c], {'highway': 'footway', 'foot': 'no'}))
        basemap = self.write_basemap()
        with patch.object(map_tools, 'http_json', return_value=data) as http:
            foot = self.tools.call('route_path', {'waypoints': [a, c], 'basemap': basemap})
            # Driving back from c to a cannot use the one-way western and northern streets.
            drive = self.tools.call('route_path', {'waypoints': [c, a], 'mode': 'drive'})
        self.assertEqual(http.call_count, 1)  # one Overpass answer cached for both routes
        self.assertEqual([s['name'] for s in drive['streets']], ['Phố Đông', 'Phố Nam'])
        self.assertEqual(len(foot['streets']), 2)
        self.assertAlmostEqual(foot['length_km'], 2.2, delta=.1)
        route = json.loads((self.workspace / foot['path']).read_text(encoding='utf-8'))
        pixels = route['features'][0]['properties']['pixels']
        self.assertEqual(len(pixels), 3)
        self.assertEqual(foot['waypoint_pixels'][0], pixels[0])
        self.assertIn('mid_pixel', foot['streets'][0])
        with self.assertRaisesRegex(ValueError, 'cách đường gần nhất'):
            with patch.object(map_tools, 'http_json', return_value=data):
                self.tools.call('route_path', {'waypoints': [a, [106.705, 10.775]]})
        with self.assertRaisesRegex(ValueError, 'quá xa'):
            self.tools.call('route_path', {'waypoints': [a, [106.9, 10.9]]})

    def test_bbox_is_validated(self):
        self.assertEqual(valid_bbox(BBOX), BBOX)
        for bad in ([1, 2, 3], [106.8, 10.7, 106.7, 10.8], [100, 10, 102, 11], ['a', 1, 2, 3]):
            with self.assertRaises(ValueError):
                valid_bbox(bad)

    def test_geocode_converts_bbox_adds_pixels_and_caches(self):
        rows = [{'lon': '106.7158', 'lat': '10.7893', 'boundingbox': ['10.788', '10.790', '106.714', '106.717'],
                 'display_name': 'Cầu Thủ Thiêm, Thành phố Hồ Chí Minh', 'type': 'secondary'}]
        basemap = self.write_basemap()
        with patch.object(map_tools, 'http_json', side_effect=[rows, []]) as http, \
                patch.object(map_tools.time, 'sleep'):
            result = self.tools.geocode({'names': ['Cầu Thủ Thiêm', 'Nơi không có'], 'near': 'TP HCM',
                                         'basemap': basemap})
            again = self.tools.geocode({'names': ['Cầu Thủ Thiêm'], 'near': 'TP HCM'})
        self.assertEqual(http.call_count, 2)
        self.assertIn('Th%E1%BB%A7+Thi%C3%AAm%2C+TP+HCM', http.call_args_list[0].args[0])
        place = result['places'][0]
        self.assertEqual(place['bbox'], [106.714, 10.788, 106.717, 10.790])
        self.assertIn('x', place)
        self.assertEqual(result['places'][1], {'name': 'Nơi không có', 'found': False})
        self.assertEqual(again['places'][0]['lon'], 106.7158)

    def test_roads_match_exact_names_skip_links_and_keep_construction(self):
        data = {'elements': [
            way('Mai Chí Thọ', [(106.70, 10.77), (106.71, 10.775)], 'trunk', True),
            way('Mai Chí Thọ', [(106.71, 10.775), (106.72, 10.78)], 'trunk', True),
            way('Mai Chí Thọ', [(106.72, 10.78), (106.725, 10.79)], 'trunk_link', True),
            way('Đường Mai Chí Thọ', [(106.73, 10.78), (106.74, 10.785)], 'construction'),
            way('Hẻm 97 Mai Chí Thọ', [(106.70, 10.77), (106.70, 10.78)], 'residential'),
        ]}
        basemap = self.write_basemap()
        with patch.object(map_tools, 'http_json', return_value=data) as http:
            result = self.tools.roads({'names': ['Mai Chí Thọ', 'Trần Não'], 'bbox': BBOX, 'basemap': basemap})
        query = parse_qs(http.call_args.kwargs['data'].decode('ascii'))['data'][0]
        self.assertIn('(mai chí thọ|trần não)', query)
        road, missing = result['roads']
        self.assertEqual((road['parts'], road['construction_parts']), (2, 1))
        self.assertEqual(road['longest_parts'][0]['start'], [106.70, 10.77])
        self.assertEqual(road['longest_parts'][0]['end'], [106.72, 10.78])
        self.assertFalse(missing['found'])
        features = json.loads((self.workspace / result['path']).read_text(encoding='utf-8'))['features']
        self.assertEqual([f['properties']['status'] for f in features], ['open', 'construction'])
        self.assertEqual(len(features[0]['properties']['pixels']), 3)

    def test_divided_road_carriageways_are_not_joined_into_a_u_turn(self):
        north = ([[0, 1], [1, 1], [2, 1]], True)
        south = ([[2, 1], [1, 0], [0, 1]], True)  # opposite carriageway, shares both end nodes
        self.assertEqual(len(chain_ways([north, south])), 2)
        lines = chain_ways([north, ([[5, 5], [6, 6]], False), ([[7, 7], [6, 6]], False)])
        self.assertTrue([[5, 5], [6, 6], [7, 7]] in lines or [[7, 7], [6, 6], [5, 5]] in lines)
        self.assertEqual(len(chain_ways([north, ([[0, 1], [-1, 2]], True)])), 2)
        self.assertEqual(chain_ways([north, ([[2, 1], [3, 1]], True)])[0], [[0, 1], [1, 1], [2, 1], [3, 1]])
        self.assertEqual(len(chain_ways([([[0, 1], [1, 1]], True), ([[2, 2], [1, 1]], True)])), 2)
        self.assertEqual(road_key('  Đường   Mai Chí Thọ '), road_key('mai chí thọ'))

    def test_overpass_falls_back_to_the_next_mirror(self):
        with patch.object(map_tools, 'http_json', side_effect=[URLError('certificate has expired'),
                                                               {'elements': []}]) as http:
            self.assertEqual(map_tools.overpass('[out:json];'), {'elements': []})
        self.assertEqual(http.call_count, 2)
        with patch.object(map_tools, 'http_json', side_effect=URLError('down')):
            with self.assertRaisesRegex(ValueError, 'Overpass'):
                map_tools.overpass('[out:json];')

    def test_bake_runs_node_once_and_copies_the_cached_basemap(self):
        def fake_node(command, **kwargs):
            request = json.loads(Path(command[2]).read_text(encoding='utf-8'))
            self.assertEqual((request['bbox'], request['theme'], request['width']), (BBOX, 'light', 3840))
            Path(request['output']).write_bytes(b'png')
            Path(request['output'] + '.json').write_text(json.dumps({**basemap_meta(), 'fetched': 3, 'bytes': 9}),
                                                         encoding='utf-8')
        with patch.object(map_tools, 'chrome_path', return_value='chrome'), \
                patch.object(map_tools.shutil, 'which', return_value='node'), \
                patch.object(map_tools.subprocess, 'run', side_effect=fake_node) as run:
            first = self.tools.bake({'bbox': BBOX, 'theme': 'light', 'name': 'Thủ Thiêm!'})
            second = self.tools.bake({'bbox': BBOX, 'theme': 'light', 'name': 'other'})
        self.assertEqual(run.call_count, 1)
        self.assertEqual(first['path'], 'maps/th-thi-m-light.png')
        self.assertTrue((self.workspace / first['path']).is_file())
        self.assertNotIn('fetched', first)
        self.assertIn('projection', second)
        saved = json.loads((self.workspace / 'maps' / 'other-light.png.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['image'], 'other-light.png')
        with self.assertRaises(ValueError):
            self.tools.bake({'bbox': BBOX, 'theme': 'sepia'})

    def test_satellite_theme_is_accepted_and_offered(self):
        spec = next(tool for tool in TOOLS if tool['name'] == 'bake_basemap')
        self.assertIn('satellite', spec['inputSchema']['properties']['theme']['enum'])

        def fake_node(command, **kwargs):
            request = json.loads(Path(command[2]).read_text(encoding='utf-8'))
            self.assertEqual(request['theme'], 'satellite')
            Path(request['output']).write_bytes(b'png')
            Path(request['output'] + '.json').write_text(json.dumps(
                {**basemap_meta(), 'theme': 'satellite',
                 'attribution': 'Ảnh vệ tinh © Esri, Maxar, Earthstar Geographics'}), encoding='utf-8')
        with patch.object(map_tools, 'chrome_path', return_value='chrome'), \
                patch.object(map_tools.shutil, 'which', return_value='node'), \
                patch.object(map_tools.subprocess, 'run', side_effect=fake_node):
            result = self.tools.bake({'bbox': BBOX, 'theme': 'satellite', 'name': 'tt'})
        self.assertEqual(result['path'], 'maps/tt-satellite.png')
        self.assertIn('Esri', result['attribution'])

    def test_paths_stay_inside_the_workspace(self):
        with self.assertRaisesRegex(ValueError, 'workspace'):
            self.tools.geocode({'names': ['x'], 'basemap': '../../secret.png'})


if __name__ == '__main__':
    unittest.main()
