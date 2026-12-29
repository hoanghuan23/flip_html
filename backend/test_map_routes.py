"""Source validation, geocoding/cache, timeline and editorial render integration."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from map_routes import RouteError, prepare_routes, route_features, route_specs
from map_scene import MapDataError, map_payload, prepare_map_dataset, validate_map_script
from motion_canvas_motion import compile_scene


SOURCE = 'https://example.org/transport-plan'
CURRENT = 'Tuyến 1 đang vận hành, nối Trung Tâm qua Khu Đông tới Bến Sông.'
PATH = 'Tuyến 2 đi từ Khu Tây qua Trung Tâm tới Khu Nam.'
STAGE = 'Đến năm 2030, bổ sung tuyến 2.'
EXTENSION = 'Tuyến 2 mở rộng từ Khu Nam tới Cửa Biển.'
LATER = 'Đến năm 2035, kéo dài tuyến 2.'


def route_plan():
    return {'title': 'Mạng lưới theo giai đoạn',
            'research': {'status': 'sources_reported', 'sources': [
                {'title': 'Quy hoạch', 'url': SOURCE, 'claims': [CURRENT, PATH, STAGE, EXTENSION, LATER]}]},
            'map': {'dataset': 'demo-routes', 'region': 'Thành phố ví dụ', 'layout': 'editorial', 'header': 'THÀNH PHỐ',
                    'views': {'city': [105, 20, 106, 21]}, 'routes': [
                {'feature_id': 'line1', 'route_id': '1', 'label': 'Tuyến 1', 'year': 0, 'status': 'operating',
                 'color': '#159b89', 'source': SOURCE, 'path_quote': CURRENT, 'stage_quote': CURRENT,
                 'waypoints': ['Trung Tâm', 'Khu Đông', 'Bến Sông']},
                {'feature_id': 'line2_first', 'route_id': '2', 'label': 'Tuyến 2', 'year': 2030, 'status': 'planned',
                 'color': '#7650a8', 'source': SOURCE, 'path_quote': PATH, 'stage_quote': STAGE,
                 'waypoints': ['Khu Tây', 'Trung Tâm', 'Khu Nam']},
                {'feature_id': 'line2_extension', 'route_id': '2', 'label': 'Tuyến 2 mở rộng', 'year': 2035, 'status': 'planned',
                 'color': '#7650a8', 'source': SOURCE, 'path_quote': EXTENSION, 'stage_quote': LATER,
                 'waypoints': ['Khu Nam', 'Cửa Biển']}]},
            'phases': [{'id': i+1, 'name': 'Hiện trạng' if not stage else str(stage),
                        'duration': 2, 'view': 'city', 'map_stage': stage, 'show': [],
                        'map_card': {'kicker': 'HIỆN TRẠNG' if not stage else str(stage),
                                     'title': 'Mạng lưới các tuyến', 'body': 'Kết nối các khu vực đô thị.',
                                     'value': str(20 + i*10), 'unit': 'km theo quy hoạch'}}
                       for i, stage in enumerate((0, 2030, 2035))]}


def mock_network(url):
    if 'polygon_geojson' in url:
        return [{'boundingbox': ['20', '21', '105', '106']}]
    if 'overpass-api' in url:
        return {'elements': [{'type': 'way', 'id': 1, 'tags': {'highway': 'primary'},
                              'geometry': [{'lon': 105.1, 'lat': 20.2}, {'lon': 105.8, 'lat': 20.8}]}]}
    from urllib.parse import parse_qs, urlsplit
    query = parse_qs(urlsplit(url).query)['q'][0]
    names = ['Trung Tâm', 'Khu Đông', 'Bến Sông', 'Khu Tây', 'Khu Nam', 'Cửa Biển']
    index = next(i for i, name in enumerate(names) if query.startswith(name))
    coordinates = [(105.5, 20.5), (105.65, 20.6), (105.8, 20.7),
                   (105.2, 20.6), (105.5, 20.3), (105.7, 20.1)][index]
    return [{'lon': str(coordinates[0]), 'lat': str(coordinates[1]), 'display_name': query}]


class MapRouteTests(unittest.TestCase):
    def test_border_tail_draws_only_known_places_and_preserves_evidence_and_warnings(self):
        plan = route_plan()
        row = plan['map']['routes'][1]
        quote = PATH.rstrip('.') + ' tới giáp ranh Tỉnh A.'
        row.update(path_quote=quote, waypoints=['Khu Tây', 'Trung Tâm', 'Khu Nam', 'giáp ranh Tỉnh A'])
        plan['research']['sources'][0]['claims'].append(quote)
        before = copy.deepcopy(row)
        # A previously saved, incorrect province-centroid result must not be used.
        with tempfile.TemporaryDirectory() as folder, patch('map_scene._json_request', side_effect=mock_network) as net:
            root = Path(folder)
            (root / 'route-locations.json').write_text(json.dumps({
                'giáp ranh tỉnh a, thành phố ví dụ': {'coordinates': [110, 25]}}))
            prepare_map_dataset(plan, root)
            self.assertEqual(net.call_count, 8)  # No border or province-centroid lookup.
            self.assertEqual(row, before)
            props = route_features(plan['map'], plan['research'], root)[1]['properties']
            self.assertEqual(props['waypoints'], ['Khu Tây', 'Trung Tâm', 'Khu Nam'])
            self.assertEqual(props['source_waypoints'], before['waypoints'])
            self.assertEqual(props['unresolved_waypoints'], ['giáp ranh Tỉnh A'])
            self.assertEqual(props['path_quote'], quote)
            self.assertTrue(props['partial'])
            self.assertIn('chưa phải điểm cuối đã xác nhận', props['partial_note'])
            self.assertIn('giáp ranh Tỉnh A', props['partial_note'])
            feature = route_features(plan['map'], plan['research'], root)[1]
            self.assertEqual(len(feature['geometry']['coordinates']), 3)
            self.assertNotIn([110, 25], feature['geometry']['coordinates'])
            self.assertEqual(plan['warnings'], [props['partial_note']])
            self.assertEqual(map_payload(plan, plan['phases'][0], root)['route_notes'], [])
            payload = map_payload(plan, plan['phases'][1], root)
            self.assertEqual(payload['route_notes'], [props['partial_note']])
            self.assertIn('line2_first', payload['selected'])
            self.assertLess(payload['views']['city'][2], 110)
            self.assertLess(payload['views']['city'][3], 25)
            self.assertEqual(validate_map_script(plan, {'preset': {'presentation': 'map_v1'}}, root), [])
            prepare_map_dataset(plan, root)
            self.assertEqual(net.call_count, 8)
            self.assertEqual(plan['warnings'], [props['partial_note']])
            # A render worker must restore the warning from a prepared snapshot too.
            del plan['warnings']
            map_payload(plan, plan['phases'][1], root)
            self.assertEqual(plan['warnings'], [props['partial_note']])

    def test_border_tail_cannot_hide_an_interior_gap_or_a_route_with_one_known_place(self):
        for names in (['Khu Tây', 'giáp ranh Tỉnh A', 'Khu Nam'],
                      ['Khu Tây', 'giáp ranh Tỉnh A']):
            plan = route_plan()
            row = plan['map']['routes'][1]
            quote = 'Tuyến 2 đi từ ' + ' qua '.join(names) + '.'
            row.update(path_quote=quote, waypoints=names)
            plan['research']['sources'][0]['claims'].append(quote)
            with self.subTest(names=names), tempfile.TemporaryDirectory() as folder:
                network = Mock()
                with self.assertRaises(RouteError):
                    prepare_routes(plan['map'], plan['research'], Path(folder), network)
                network.assert_not_called()

    def test_ordinary_missing_endpoint_still_fails_without_truncating_the_route(self):
        from urllib.parse import parse_qs, urlsplit
        plan = route_plan()
        def missing_place(url):
            query = parse_qs(urlsplit(url).query)['q'][0]
            return [] if query.startswith('Cửa Biển') else mock_network(url)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaisesRegex(RouteError, 'Cửa Biển'):
                prepare_routes(plan['map'], plan['research'], root, missing_place)
            self.assertFalse((root / 'demo-routes.routes.json').exists())

    def test_place_name_starting_with_giap_is_not_treated_as_a_border_description(self):
        plan = route_plan()
        row = plan['map']['routes'][1]
        quote = 'Tuyến 2 đi từ Khu Tây tới Giáp Bát.'
        row.update(path_quote=quote, waypoints=['Khu Tây', 'Giáp Bát'])
        plan['map']['routes'] = [row]
        plan['research']['sources'][0]['claims'].append(quote)
        network = Mock(side_effect=[[{'lon': '105.2', 'lat': '20.6'}], [{'lon': '105.3', 'lat': '20.7'}]])
        with tempfile.TemporaryDirectory() as folder:
            features = prepare_routes(plan['map'], plan['research'], Path(folder), network)
        self.assertEqual(network.call_count, 2)
        self.assertEqual(features[0]['properties']['waypoints'], ['Khu Tây', 'Giáp Bát'])
        self.assertNotIn('partial', features[0]['properties'])

    def test_existing_complete_route_snapshots_remain_usable_without_repreparing(self):
        plan = route_plan()
        specs = route_specs(plan['map'], plan['research'])
        legacy_signature = hashlib.sha256(json.dumps(
            [specs, plan['map']['region'], plan['map']['dataset']],
            ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            features = prepare_routes(plan['map'], plan['research'], root, mock_network)
            target = root / 'demo-routes.routes.json'
            target.write_text(json.dumps({'signature': legacy_signature, 'features': features}))
            self.assertEqual(route_features(plan['map'], plan['research'], root), features)

    def test_source_order_years_color_and_provenance_are_checked_before_geocoding(self):
        source = route_plan()
        for defect in ('unknown_source', 'reversed_places', 'invented_year', 'different_color', 'duplicate_id', 'fake_quote'):
            plan = copy.deepcopy(source)
            row = plan['map']['routes'][1]
            if defect == 'unknown_source': row['source'] = 'https://fake.example/'
            elif defect == 'reversed_places': row['waypoints'].reverse()
            elif defect == 'invented_year': row['year'] = 2040
            elif defect == 'different_color': row['color'] = '#112233'
            elif defect == 'duplicate_id': row['feature_id'] = 'line1'
            else: row['path_quote'] = 'Khu Tây qua Trung Tâm tới địa danh chưa có.'
            with self.subTest(defect=defect), self.assertRaises(RouteError):
                route_specs(plan['map'], plan['research'])
        verified = copy.deepcopy(source)
        verified['research']['sources'][0]['retrieved_text'] = CURRENT
        with self.assertRaisesRegex(RouteError, 'nguyên văn'):
            route_specs(verified['map'], verified['research'])

    def test_geocodes_unique_places_once_and_reuses_prepared_snapshot_offline(self):
        plan = route_plan()
        with tempfile.TemporaryDirectory() as folder, patch('map_scene._json_request', side_effect=mock_network) as net:
            root = Path(folder)
            prepare_map_dataset(plan, root)
            count = net.call_count
            self.assertEqual(count, 8)  # base bbox + roads + six shared places, no station queries
            prepare_map_dataset(plan, root)
            self.assertEqual(net.call_count, count)
            self.assertEqual(validate_map_script(plan, {'preset': {'presentation': 'map_v1'}}, root), [])
            features = route_features(plan['map'], plan['research'], root)
            self.assertEqual(features[0]['geometry']['type'], 'LineString')
            self.assertEqual(features[0]['properties']['method'], 'source_waypoint_schematic')
            self.assertTrue(features[0]['properties']['illustrative'])
            self.assertTrue((root / 'demo-routes.routes.json').is_file())
            self.assertTrue((root / 'route-locations.json').is_file())
            plan['map']['routes'][1]['label'] = 'Tuyến 2 đổi nhãn'
            with self.assertRaisesRegex(RouteError, 'Chưa chuẩn bị'):
                route_features(plan['map'], plan['research'], root)
            prepare_map_dataset(plan, root)
            self.assertEqual(net.call_count, count)

    def test_reports_all_bad_routes_before_network_and_accepts_source_names_with_queries(self):
        plan = route_plan()
        # A shortened quote omits the start; a qualified geocoding name is not
        # verbatim evidence; prose can mention the destination before via points.
        plan['map']['routes'][0]['path_quote'] = 'tới Bến Sông.'
        plan['map']['routes'][1]['waypoints'][1] = 'Trung Tâm, Thành phố ví dụ'
        prose = 'Tuyến 2 nối Khu Nam với Cửa Biển, qua Khu Đông.'
        plan['research']['sources'][0]['claims'].append(prose)
        plan['map']['routes'][2].update(path_quote=prose, waypoints=['Khu Nam', 'Khu Đông', 'Cửa Biển'])
        context = {'preset': {'presentation': 'map_v1'}}
        with tempfile.TemporaryDirectory() as folder, patch('map_scene._json_request') as net:
            errors = validate_map_script(plan, context, cache=Path(folder))
            self.assertEqual(len(errors), 3, errors)
            for fid, error in zip(('line1', 'line2_first', 'line2_extension'), errors):
                self.assertTrue(error.startswith(fid + ':'), error)
            self.assertIn('query', errors[1])
            self.assertIn('hai đầu tuyến', errors[2])
            net.assert_not_called()
            self.assertEqual(list(Path(folder).iterdir()), [])
        plan['map']['routes'][0]['path_quote'] = CURRENT
        plan['map']['routes'][1]['waypoints'][1] = {
            'name': 'Trung Tâm', 'query': 'Trung Tâm, Thành phố ví dụ'}
        plan['map']['routes'][2]['waypoints'] = ['Khu Nam', 'Cửa Biển']
        with tempfile.TemporaryDirectory() as folder, patch('map_scene._json_request', side_effect=mock_network):
            self.assertEqual(validate_map_script(plan, context, cache=Path(folder)), [])
        specs = route_specs(plan['map'], plan['research'])
        self.assertEqual(specs['line2_first']['waypoints'][1], 'Trung Tâm')
        self.assertEqual(specs['line2_first']['queries'][1], 'Trung Tâm, Thành phố ví dụ')

    def test_stages_retain_prior_segments_without_revealing_future_extensions(self):
        plan = route_plan()
        with tempfile.TemporaryDirectory() as folder, patch('map_scene._json_request', side_effect=mock_network):
            root = Path(folder)
            prepare_map_dataset(plan, root)
            phases = [map_payload(plan, phase, root) for phase in plan['phases']]
        self.assertEqual(phases[0]['revealed'], ['line1'])
        self.assertEqual(phases[1]['retained'], ['line1'])
        self.assertEqual(phases[1]['revealed'], ['line2_first'])
        self.assertEqual(phases[2]['retained'], ['line1', 'line2_first'])
        self.assertEqual(phases[2]['revealed'], ['line2_extension'])
        self.assertEqual(phases[2]['selected'], ['line1', 'line2_first', 'line2_extension'])
        self.assertEqual(phases[1]['previous_view'], phases[0]['views']['city'])
        self.assertIn('center', phases[1]['views'])

    def test_planning_reports_map_preparation_failure_instead_of_deferring_it(self):
        plan = route_plan()
        message = 'Không tìm được bbox bản đồ cho khu vực đã yêu cầu.'
        with tempfile.TemporaryDirectory() as folder, patch(
                'map_scene.prepare_map_dataset', side_effect=MapDataError(message)):
            self.assertEqual(validate_map_script(plan, {'preset': {'presentation': 'map_v1'}},
                                                 cache=Path(folder)), [message])

    def test_invalid_timeline_and_invented_show_ids_are_reported_without_network(self):
        plan = route_plan()
        plan['phases'][1]['map_stage'] = 0
        plan['phases'][1]['show'] = [{'feature_id': 'line2_first'}]
        with patch('map_scene._json_request') as net:
            errors = validate_map_script(plan, {'preset': {'presentation': 'map_v1'}}, cache=Path('/tmp/not-used'))
        self.assertTrue(any('chưa thuộc' in error for error in errors))
        net.assert_not_called()
        plan['phases'][1].update(map_stage=2035, show=[])
        plan['phases'][2]['map_stage'] = 2030
        self.assertTrue(any('không được lùi' in error for error in
                            validate_map_script(plan, {'preset': {'presentation': 'map_v1'}})))

    def test_no_geocoding_result_never_turns_into_invented_coordinates(self):
        plan = route_plan()
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(RouteError, 'Không xác định được địa danh'):
                prepare_routes(plan['map'], plan['research'], Path(folder), lambda _: [])
            self.assertFalse((Path(folder) / 'demo-routes.routes.json').exists())

    def test_editorial_component_compiles_and_required_template_cannot_be_skipped(self):
        plan = route_plan()
        code = '''import {makeScene2D} from '@motion-canvas/2d';
import {createSignal} from '@motion-canvas/core';
import {MapStory,mapData} from '@flip/map';
export default makeScene2D(function* (view) {
 const progress=createSignal(0);
 view.add(<MapStory data={mapData} progress={progress}/>);
 yield* progress(1, 1);
});'''
        with tempfile.TemporaryDirectory() as folder, patch('map_scene._json_request', side_effect=mock_network):
            root = Path(folder)
            prepare_map_dataset(plan, root)
            data = map_payload(plan, plan['phases'][1], root)
            self.assertTrue(compile_scene(code, 2, root, map_data=data)['bundle'].startswith('assets/'))
            broken = code.replace('<MapStory data={mapData} progress={progress}/>', '<MapStory data={{...mapData}}/>')
            with self.assertRaisesRegex(ValueError, 'trusted mapData'):
                compile_scene(broken, 2, root, map_data=data)
