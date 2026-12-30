import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from map_scene import acquire_dataset, load_dataset, map_payload, validate_map_script
from motion_canvas_motion import compile_scene
from render_style import load_render_style


def script():
    return {
        'map': {
            'dataset': 'hanoi-center',
            'source': 'GeoJSON map dataset',
            'views': {'city': [105.78, 20.98, 105.92, 21.09]},
        },
        'phases': [{'id': 1, 'view': 'city', 'show': [
            {'feature_id': 'zone_stage_1', 'effect': 'draw_outline', 'at': .8},
        ]}],
    }


class MapSceneTests(unittest.TestCase):
    def test_editorial_payload_carries_one_global_camera_timeline(self):
        plan = script()
        plan['map']['layout'] = 'editorial'
        plan['phases'] = [
            {'id': 1, 'duration': 2, 'view': 'city', 'show': []},
            {'id': 2, 'duration': 3, 'view': 'city', 'show': []},
        ]
        first = map_payload(plan, plan['phases'][0])
        second = map_payload(plan, plan['phases'][1])
        self.assertEqual(first['global_start'], 0)
        self.assertEqual(second['global_start'], 2)
        self.assertEqual([(row['start'], row['end']) for row in first['camera_timeline']], [(0, 2), (2, 5)])
        self.assertEqual(first['camera_timeline'], second['camera_timeline'])

    def test_editorial_layers_persist_by_default(self):
        plan = script()
        plan['map']['layout'] = 'editorial'
        plan['phases'] = [
            {'id': 1, 'duration': 2, 'view': 'city', 'show': [{'feature_id': 'zone_stage_1'}]},
            {'id': 2, 'duration': 2, 'view': 'city', 'show': []},
        ]
        second = map_payload(plan, plan['phases'][1])
        self.assertIn('zone_stage_1', second['selected'])

    def test_hanoi_policy_uses_sourced_zones_and_rejects_sample_polygons(self):
        context = load_render_style('animated-map-infographics-2d')
        plan = script()
        self.assertTrue(validate_map_script(plan, context, require_sourced=True))
        plan['map']['dataset'] = 'hanoi-lez'
        plan['phases'][0]['show'] = [{'feature_id': fid} for fid in
                                     ('zone_stage_1', 'zone_stage_2', 'zone_stage_3', 'ring_1')]
        self.assertEqual(validate_map_script(plan, context, require_sourced=True), [])
        self.assertIn('3273', map_payload(plan, plan['phases'][0])['source'])

    def test_missing_dataset_is_fetched_from_region_and_cached(self):
        plan = {'dataset': 'demo-region', 'region': 'Demo Region'}
        search = [{'boundingbox': ['20.0', '21.0', '105.0', '106.0']}]
        overpass = {'elements': [{'type': 'way', 'id': 7, 'tags': {'highway': 'primary'},
                                 'geometry': [{'lon': 105.1, 'lat': 20.1}, {'lon': 105.2, 'lat': 20.2}]}]}
        with tempfile.TemporaryDirectory() as directory, patch('map_scene._json_request', side_effect=[search, overpass]):
            path = acquire_dataset(plan, Path(directory))
            self.assertTrue(path.is_file())
            self.assertEqual(load_dataset('demo-region', Path(directory))[1]['osm_way_7']['properties']['role'], 'roads')

    def test_region_only_map_is_prepared_before_loading_generic_dataset(self):
        context = load_render_style('animated-map-infographics-2d')
        plan = {'map': {'dataset': 'osm', 'region': 'Demo Region',
                        'source': 'OpenStreetMap', 'views': {'city': [0, 0, 0, 0]}},
                'phases': [{'id': 1, 'view': 'city', 'show': []}]}
        search = [{'boundingbox': ['20.0', '21.0', '105.0', '106.0']}]
        overpass = {'elements': [{'type': 'way', 'id': 8, 'tags': {'highway': 'primary'},
                                 'geometry': [{'lon': 105.1, 'lat': 20.1}, {'lon': 105.2, 'lat': 20.2}]}]}
        with tempfile.TemporaryDirectory() as directory, patch(
                'map_scene._json_request', side_effect=[search, overpass]):
            errors = validate_map_script(plan, context, cache=Path(directory))
            self.assertEqual(errors, [])
            self.assertTrue((Path(directory) / 'osm.geojson').is_file())
            self.assertNotEqual(plan['map']['views']['city'], [0, 0, 0, 0])

    def test_dataset_and_feature_ids_are_validated(self):
        context = load_render_style('animated-map-infographics-2d')
        self.assertEqual(validate_map_script(script(), context), [])
        self.assertIn('zone_stage_1', {row['properties']['feature_id'] for row in load_dataset('hanoi-center')[0]['features']})
        broken = script()
        broken['phases'][0]['show'][0]['feature_id'] = 'missing'
        self.assertTrue(validate_map_script(broken, context))

    def test_same_payload_compiles_map_components(self):
        load_render_style('animated-map-infographics-2d')
        data = map_payload(script(), script()['phases'][0])
        code = '''import {makeScene2D} from "@motion-canvas/2d";
import {MapBase,MapFeature,mapData} from "@flip/map";
export default makeScene2D(function* (view) {
  view.add(<MapBase data={mapData}/>);
  view.add(<MapFeature data={mapData} featureId="zone_stage_1"/>);
});'''
        with tempfile.TemporaryDirectory() as directory:
            result = compile_scene(code, 1, Path(directory), map_data=data)
        self.assertTrue(result['bundle'].startswith('assets/motion-canvas-'))


if __name__ == '__main__':
    unittest.main()
