"""Offline regression cases for the Animated Map planning and frame-repair pipeline."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from cartoon_review import review_plan, review_scene
from map_boundaries import BoundaryError
from map_scene import acquire_dataset, map_payload, validate_map_script
import motion_canvas_motion as mc


MAP = {'preset': {'presentation': 'map_v1'}}
QUOTE = 'Phố Bạch Mai – Đường A – Phố B – Phố C'


def plan():
    return {'map': {'dataset': 'test-block', 'region': 'Example City',
                    'boundaries': [{'feature_id': 'block', 'source': 'input', 'streets': QUOTE}],
                    'views': {'city': [105, 20, 106, 21]}},
            'phases': [{'id': 1, 'duration': 6, 'description': 'Cảnh báo khi xe đến ranh giới',
                        'show': [{'feature_id': 'block', 'at': 3}],
                        'actions': [{'target': 'scooter', 'start': 1, 'end': 3, 'type': 'move'}]}]}


def street_data():
    nodes = {1: (105.1, 20.1), 2: (105.3, 20.1), 3: (105.3, 20.3), 4: (105.1, 20.3),
             5: (105.2, 20.12), 6: (105.2, 20.18), 7: (105.4, 20.2)}
    ways = [('Bạch Mai', [1, 5]), ('Bạch Mai', [2, 5]), ('Đường A', [2, 3]),
            ('Phố B', [3, 4]), ('C', [1, 4]), ('Kênh', [5, 6])]
    return {'elements': [
        {'type': 'way', 'id': i+1, 'nodes': ids, 'tags': {
            'name': name, **({'waterway': 'river'} if name == 'Kênh' else {'highway': 'residential'})},
         'geometry': [{'lon': nodes[n][0], 'lat': nodes[n][1]} for n in ids]}
        for i, (name, ids) in enumerate(ways)]}


def fetch(script, directory, ways):
    search = [{'boundingbox': ['20', '21', '105', '106']}]
    with patch('map_scene._json_request', side_effect=[search, ways]):
        return acquire_dataset(script['map'], Path(directory))


class MapBoundaryTests(unittest.TestCase):
    def test_source_link_in_visual_brief_is_researched_before_planning(self):
        from backend.test_analysis import classification, generated, research
        import plant_kurzge as planner
        url = 'https://example.org/annex'
        draft = generated('visual_script')
        draft['map'] = plan()['map']
        draft['map']['boundaries'][0]['source'] = url
        draft['phases'][0]['show'] = [{'feature_id': 'block'}]
        source = {'url': url, 'title': 'Phụ lục', 'claims': [QUOTE]}
        with patch.object(planner, 'request_text', side_effect=[
                classification('visual_script'), research(sources=[source]), json.dumps(draft)]) as ask:
            result = planner.generate_script('Vẽ ranh giới khu vực theo phụ lục ' + url, style_context=MAP)
        self.assertEqual(ask.call_count, 3)
        self.assertIn('claims', ask.call_args_list[1].args[0])
        self.assertIn('map.boundaries', ask.call_args.args[0])
        self.assertIn(QUOTE, ask.call_args.args[0])
        self.assertEqual(result['map']['boundaries'][0]['source'], url)

    def test_local_preview_uses_bundled_dataset_without_network(self):
        with tempfile.TemporaryDirectory() as folder, patch('map_scene._json_request') as network:
            path = acquire_dataset({'dataset': 'hanoi-lez'}, Path(folder) / 'maps')
            self.assertIn('3273', path.read_text(encoding='utf-8'))
            network.assert_not_called()

    def test_quoted_streets_are_stitched_by_node_and_preserve_split_ways(self):
        script = plan()
        self.assertEqual(validate_map_script(script, MAP, original='Đường bao: ' + QUOTE), [])
        with tempfile.TemporaryDirectory() as folder:
            path = fetch(script, folder, street_data())
            self.assertEqual(validate_map_script(script, MAP, Path(folder)), [])
            data = map_payload(script, script['phases'][0], Path(folder))
            zone = data['features'][-1]
            ring, = zone['geometry']['coordinates']
            self.assertEqual(ring[0], ring[-1])
            self.assertEqual(len(ring), 6)
            self.assertEqual(zone['properties']['legs'][0], [[105.1, 20.1], [105.2, 20.12], [105.3, 20.1]])
            self.assertEqual(data['boundaries'][0]['streets'], QUOTE)
            self.assertNotIn('legs', data['boundaries'][0])
            self.assertNotIn('block', path.read_text(encoding='utf-8'))

    def test_unsubstantiated_or_fabricated_list_is_rejected_before_lookup(self):
        script = plan()
        self.assertTrue(validate_map_script(script, MAP, original='Phố Bạch Mai'))
        spec = script['map']['boundaries'][0]
        spec['source'] = 'https://example.org/report'
        self.assertTrue(validate_map_script(script, MAP))
        script['research'] = {'sources': [{'url': spec['source'], 'claims': ['Đường bao: ' + QUOTE]}]}
        self.assertEqual(validate_map_script(script, MAP), [])
        spec['streets'] = 'A, B, C'
        self.assertTrue(validate_map_script(script, MAP))

    def test_no_bridge_across_missing_street_grade_separation_or_ambiguous_route(self):
        for case in ('missing', 'bridge', 'parallel', 'crossing'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as folder:
                script = plan()
                data = street_data()
                rows = data['elements']
                if case == 'missing':
                    rows.pop(2)
                elif case == 'bridge':
                    rows[2]['nodes'][0] = 999  # Same pixels, different OSM node.
                elif case == 'parallel':
                    rows.append({**rows[0], 'id': 15, 'nodes': [1, 2],
                                 'geometry': [rows[0]['geometry'][0], rows[1]['geometry'][0]]})
                else:
                    for row in rows:
                        for n, xy in zip(row['nodes'], row['geometry']):
                            if n == 5:
                                xy['lat'] = 20.4
                fetch(script, folder, data)
                self.assertTrue(validate_map_script(script, MAP, Path(folder)))
                with self.assertRaises(BoundaryError):
                    map_payload(script, script['phases'][0], Path(folder))


class MapFrameTests(unittest.TestCase):
    def test_vehicle_follows_bend_on_real_rendered_frames(self):
        script = plan()
        phase = script['phases'][0]
        phase.update(duration=1, name='Đường bao')
        phase['show'][0]['at'] = .8
        phase['actions'][0].update(start=0, end=.8)
        code = """import {makeScene2D, Circle} from '@motion-canvas/2d';
import {createSignal, linear} from '@motion-canvas/core';
import {MapBase, MapFeature, mapData, streetPoint} from '@flip/map';
export default makeScene2D(function* (view) {
  const progress = createSignal(0);
  view.add(<MapBase data={mapData}/>);
  view.add(<MapFeature data={mapData} featureId="block"/>);
  view.add(<Circle key="scooter" width={44} height={44} fill="#ff0000"
    position={() => streetPoint(mapData, 'block', 0, progress())}/>);
  yield* progress(1, 1, linear);
});"""
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            fetch(script, tmp, street_data())
            data = map_payload(script, phase, output)
            built = mc.compile_scene(code, 1, output, code_only=True, map_data=data)
            html = mc.scene_page(phase, built['bundle'], 'test')
            visual = review_plan(script, 1, MAP)
            result = mc.check_page(html, phase, output, review_dir=output / 'checks', visual_review=visual)
            self.assertEqual(result['mapReview']['status'], 'needs_review')
            frames = {row['t']: row['file'] for row in result['reviewFrames']}
            self.assertTrue(set(visual['times']).issubset(frames))
            # The middle OSM node is 0.02 degrees north of the endpoint chord.
            with Image.open(output / frames[.5]) as frame:
                red, green, blue = frame.convert('RGB').getpixel((round(960-.3*1080*.9367), round(540+.38*1080)))
                self.assertGreater(red, max(green, blue) + 100)

    def test_rendered_board_drives_repair_and_reinspection(self):
        script = plan()
        visual = review_plan(script, 1, MAP)
        self.assertIn(2.65, visual['times'])
        self.assertIn(3.15, visual['times'])
        self.assertIn('scooter', visual['instructions'])
        self.assertIn('block', visual['instructions'])
        self.assertIsNone(review_plan(script, 1, {}))
        failed = {'passed': False, 'summary': 'Xe lệch tuyến', 'issues': [
            {'target': 'scooter', 'severity': 'error', 'detail': '3s: sửa hướng xe, dời cảnh báo lên trên.'}]}
        passed = {'passed': True, 'summary': 'Đạt', 'issues': []}
        with tempfile.TemporaryDirectory() as tmp, patch('motion_canvas_motion.reference_options',
                                                        return_value={'supported': True}):
            root = Path(tmp)
            (root / 'prompts').mkdir()
            request = Mock(side_effect=[json.dumps({'code': 'bad'}), json.dumps(failed),
                                        json.dumps({'code': 'fixed'}), json.dumps(passed)])

            def verify(code, checks, contact_plan, name):
                folder = root / name
                folder.mkdir()
                frames = []
                for i, t in enumerate(visual['times']):
                    path = folder / f'{i}.png'
                    Image.new('RGB', (100, 60), (20*i, 80, 90)).save(path)
                    frames.append({'t': t, 'file': str(path.relative_to(root))})
                report = {'reviewFrames': frames}
                review_scene(root, folder, report, visual, None, request)
                return report

            code, report = mc.recover_scene(script['phases'][0], 1, 'Render map', [], [], None, request,
                                         lambda code: code, verify, root, lambda stage: None)
            self.assertEqual(code, 'fixed')
            self.assertIn('sửa hướng xe', request.call_args_list[2].args[0])
            self.assertTrue(request.call_args_list[2].kwargs['reference_images'])
            self.assertEqual(report['mapReview']['status'], 'passed')
            self.assertTrue((root / 'attempt_2/map-review.json').is_file())

    def test_unavailable_vision_never_reports_passed(self):
        visual = review_plan(plan(), 1, MAP)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            Image.new('RGB', (50, 50), 'white').save(root / 'frame.png')
            report = {'reviewFrames': [{'file': 'frame.png', 't': t} for t in visual['times']]}
            review_scene(root, root, report, visual, None, None)
            self.assertEqual(report['mapReview']['status'], 'needs_review')
            self.assertTrue((root / 'map-review.png').is_file())

