"""3D schema, real GLB/WebGL, immutable publication, audio cues and phase edits."""
import copy
import hashlib
import io
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid
import wave

from fastapi.testclient import TestClient
from PIL import Image

import plant_kurzge as planner
import three_motion as three
from three_schema import VERSION, Screenplay, catalog_snapshot, validate_script
from diesel_demo import demo_script
from backend.output_paths import resolve_output
from backend.app import create_app
from backend.graphics import completed_snapshot
from backend.models import GraphicsRequest
from backend.narration import prepare_narration
from backend.phase_edits import EditMessage, EditRevision, OpenEdit, PhaseEditManager, read_json, write_json
from backend.phase_edit_worker import execute
from render_engines import engine_for_context
from render_style import load_render_context, script_planning_rules
from render_hyperframes import collect_scenes, prepare_project


def legacy_context():
    context = load_render_context('3d-technical-animation')
    context.pop('schema_version', None)
    context['model_catalog'] = catalog_snapshot()
    return context


def short_script():
    script = demo_script(False)
    script['phases'] = script['phases'][:2]
    script['total_duration'] = 16
    return script


def checked(*args, **kwargs):
    if kwargs.get('screenshot'):
        Image.new('RGB', (64, 36), '#9ab3c4').save(kwargs['screenshot'])
    return {'passed': True}


class ThreeSchemaTests(unittest.TestCase):
    def test_prepared_model_is_real_glb_with_all_catalogued_nodes_and_internal_geometry(self):
        catalog = catalog_snapshot()
        data = (three.ROOT / catalog['file']).read_bytes()
        self.assertEqual(data[:4], b'glTF')
        length = int.from_bytes(data[12:16], 'little')
        gltf = json.loads(data[20:20 + length])
        nodes = {node.get('name'): node for node in gltf['nodes']}
        self.assertTrue(set(catalog['parts']) <= set(nodes))
        for name in ('DIESEL_ENGINE', 'GENERATOR', 'COOLING', 'TRACTION_MOTORS', 'BRAKES'):
            self.assertGreater(len(nodes[name]['children']), 1)
        self.assertEqual(catalog['source']['license'], 'CC0-1.0')
        self.assertNotIn('images', gltf)
        self.assertEqual(len(catalog['sha256']), 64)

    def test_demo_schema_and_old_2d_validation_coexist(self):
        self.assertEqual(planner.validate_generated(demo_script()), [])
        from backend.test_scripts import screenplay
        self.assertEqual(planner.validate(screenplay()), [])
        self.assertEqual(engine_for_context(load_render_context('data-visualization')).VERSION, 'motion-canvas-v1')
        self.assertEqual(engine_for_context(legacy_context()).VERSION, VERSION)
        self.assertEqual(engine_for_context(load_render_context('3d-technical-animation')).VERSION, 'three-motion-v2')

    def test_invalid_targets_geometry_and_timing_are_rejected(self):
        for changes in ({'target': 'STEAM_BOILER'}, {'type': 'drive', 'target': 'ROOF'},
                        {'type': 'rotate', 'target': 'GENERATOR'}, {'end': 99}, {'to': float('nan')},
                        {'type': 'explode', 'target': 'CHASSIS'}, {'type': 'brake', 'target': 'BRAKES', 'to': 3}):
            with self.subTest(changes=changes):
                script = short_script()
                script['phases'][0]['actions'][0].update(changes)
                self.assertTrue(validate_script(script))
        script = short_script()
        script['phases'][1]['initial']['GHOST'] = 1
        self.assertTrue(validate_script(script))

    def test_missing_ambiguous_and_misaligned_highlight_cues_are_rejected(self):
        for cue in (None, 'missing', 'động cơ'):
            script = demo_script()
            script['phases'][2]['actions'][1]['cue'] = cue
            self.assertTrue(validate_script(script))
        script = demo_script()
        script['phases'][2].update(audio={'src': 'example.wav'}, cue_times={'động cơ diesel': 1})
        self.assertTrue(validate_script(script))

    def test_planner_receives_catalog_and_repairs_legacy_schema_for_3d(self):
        from backend.test_scripts import screenplay
        rules = script_planning_rules(legacy_context())
        responses = iter([screenplay(), demo_script()])
        prompts = []
        def request(prompt):
            prompts.append(prompt)
            return json.dumps(next(responses))
        with patch.object(planner, 'validate_input', return_value={'valid': True, 'input_type': 'general_script'}), \
                patch.object(planner, 'request_text', side_effect=request):
            result = planner.generate_script('Giải thích đầu máy diesel-điện theo các bộ phận.', prompt_suffix=rules)
        self.assertEqual(result['schema_version'], VERSION)
        self.assertEqual(len(prompts), 2)
        self.assertIn('CRANKSHAFT', prompts[0])
        self.assertIn('không dùng schema 2D', prompts[1])

    def test_audio_is_segmented_at_exact_action_cues(self):
        script = demo_script()
        script['phases'] = [script['phases'][2]]
        script['phases'][0]['id'] = 1
        script['total_duration'] = 8
        def synthesize(text, cache):
            cache.mkdir(parents=True, exist_ok=True)
            filename = cache / (hashlib.sha256(text.encode()).hexdigest() + '.wav')
            with wave.open(str(filename), 'wb') as stream:
                stream.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
                stream.writeframes(b'\0\0' * 8000)
            return filename, {'duration': 1, 'alignment': None}
        with tempfile.TemporaryDirectory() as directory, patch('backend.narration.synthesize', side_effect=synthesize), \
                patch('backend.narration.tts_config', return_value={'voice': 'fixture'}):
            output = Path(directory) / 'preview'
            prepare_narration(script, output, Path(directory) / 'cache')
            phase = script['phases'][0]
            for action in phase['actions']:
                if action.get('cue'):
                    self.assertEqual(action['start'], phase['cue_times'][action['cue']])
            self.assertEqual(phase['cue_times']['động cơ diesel'], 1)
            self.assertEqual(phase['cue_times']['máy phát điện'], 2)
            self.assertEqual(validate_script(script), [])


class ThreePipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.storage = Path(self.temp.name)
        self.context = legacy_context()
        self.output = resolve_output(self.storage / 'previews', 'a' * 32)
        self.output.mkdir(parents=True)
        def compile_tool(command, *, payload=None, **kwargs):
            path = self.output / 'assets' / ('three-motion-' + 'b' * 24 + '.js')
            path.write_text('// immutable fixture bundle')
            return {'bundle': 'assets/' + path.name}
        self.compile = patch.object(three, 'run_tool', side_effect=compile_tool).start()
        self.check = patch.object(three, 'check_page', side_effect=checked).start()
        self.addCleanup(patch.stopall)
        self.script = short_script()
        audio = self.output / 'assets/audio/fixture.wav'
        audio.parent.mkdir(parents=True)
        with wave.open(str(audio), 'wb') as stream:
            stream.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
            stream.writeframes(b'\0\0' * 64000)
        audio_hash = hashlib.sha256(audio.read_bytes()).hexdigest()
        for phase in self.script['phases']:
            phase.update(voiceover='Khám phá mái khoang máy.', audio={'src': 'assets/audio/fixture.wav',
                         'duration': 8, 'sha256': audio_hash}, cue_times={'mái': 1})
            for action in phase['actions']:
                if action['type'] == 'highlight':
                    action['cue'] = 'mái'
        with patch('backend.narration.prepare_narration'):
            fingerprint = three.build_preview(self.script, self.output, None, style_context=self.context)
        self.config = {'projectId': 'train', 'scriptId': 'c' * 32,
                       'categoryId': 'all_styles', 'styleId': '3d-technical-animation'}
        self.snapshot = completed_snapshot(self.storage, {'id': self.output.name, 'config': self.config}, fingerprint)

    def test_snapshot_and_export_keep_model_and_async_runtime(self):
        self.assertEqual(self.snapshot['renderer'], VERSION)
        self.assertEqual(self.snapshot['assetMode'], 'model')
        scenes = collect_scenes([self.output])
        self.assertEqual([s.kind for s in scenes], ['three', 'three'])
        project = self.storage / 'export-project'
        prepare_project(scenes, project, 30)
        composition = (project / 'compositions/scene-001.html').read_text()
        self.assertIn('const motionCanvas = true;', composition)
        self.assertIn('motion-rendered', composition)

    def test_changed_plan_model_and_bundle_cannot_be_published(self):
        for name in ('phase_1.plan.json', read_json(self.output / 'phase_1.scene.json')['bundle'],
                     read_json(self.output / 'model_assets.json')['file'], 'assets/audio/fixture.wav'):
            with self.subTest(name=name):
                file = self.output / name
                original = file.read_bytes()
                file.write_bytes(original + b' ' if name.endswith('.js') else b'{}')
                with self.assertRaises((ValueError, KeyError)):
                    three.validate_published(self.output, read_json(self.output / 'kich_ban.json'),
                                             self.snapshot['revision'], self.context)
                file.write_bytes(original)

    def test_phase_edit_undo_and_reload_preserve_other_phase_and_models(self):
        with patch.object(PhaseEditManager, 'run'):
            manager = PhaseEditManager(self.storage)
            self.addCleanup(manager.close)
            write_json(self.storage / 'exports' / ('d' * 32) / 'job.json', {'snapshotId': self.snapshot['id'], 'status': 'succeeded'})
            session = manager.open(OpenEdit(projectId='train', snapshotId=self.snapshot['id']))
            directory = manager.root / session['id']
            manager.submit(session['id'], '1', EditMessage(revision=0, requestId=uuid.uuid4().hex, text='Đổi góc máy.'))
            response = {'intent': 'edit', 'message': 'Đã đổi góc máy.',
                        'camera': {'mode': 'orbit', 'target': 'TRAIN', 'position': [22, 12, 20], 'orbit_degrees': 35}}
            execute(directory, Mock(), request=Mock(return_value=json.dumps(response)))
            operation = manager.read(session['id'])['operation']
            result = read_json(directory / 'operations' / operation['id'] / 'result.json')
            accepted = manager.accept_result(session['id'], operation, result)
            revised = resolve_output(self.storage / 'previews', accepted['snapshot']['id'])
            self.assertEqual(read_json(revised / 'phase_2.plan.json'), read_json(self.output / 'phase_2.plan.json'))
            bundle = read_json(revised / 'phase_2.scene.json')['bundle']
            self.assertEqual((revised / bundle).read_bytes(), (self.output / bundle).read_bytes())
            self.assertEqual((revised / 'assets/audio/fixture.wav').read_bytes(),
                             (self.output / 'assets/audio/fixture.wav').read_bytes())
            self.assertEqual(read_json(revised / 'kich_ban.json')['phases'][1]['audio'],
                             read_json(self.output / 'kich_ban.json')['phases'][1]['audio'])
            self.assertNotEqual(read_json(revised / 'phase_1.plan.json')['camera'], read_json(self.output / 'phase_1.plan.json')['camera'])
            manager.submit(session['id'], '1', EditRevision(revision=1, requestId=uuid.uuid4().hex), undo=True)
            execute(directory, Mock(), request=Mock(side_effect=AssertionError('Undo must not call AI')))
            operation = manager.read(session['id'])['operation']
            result = read_json(directory / 'operations' / operation['id'] / 'result.json')
            undone = resolve_output(self.storage / 'previews', result['snapshot']['id'])
            self.assertEqual(read_json(undone / 'phase_1.plan.json'), read_json(self.output / 'phase_1.plan.json'))
            three.validate_published(undone, read_json(undone / 'kich_ban.json'), result['snapshot']['revision'], self.context)

    def test_api_serves_model_and_preview_with_renderer(self):
        with TestClient(create_app(self.storage)) as client:
            response = client.get('/api/previews/' + self.snapshot['id'])
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()['renderer'], VERSION)
            model = read_json(self.output / 'model_assets.json')['file']
            response = client.get('/api/previews/' + self.snapshot['id'] + '/' + model)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content[:4], b'glTF')


class ThreeBrowserTests(unittest.TestCase):
    def test_real_webgl_cutaway_wheels_reassembly_and_seek(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            context = legacy_context()
            script = demo_script(False)
            # Three critical views in one checked, real production bundle.
            script['phases'] = [script['phases'][1]]
            phase = script['phases'][0]
            phase['id'] = 1
            phase['actions'] += [{'type': 'drive', 'target': 'TRAIN', 'start': 0, 'end': 8,
                                  'from': 0, 'to': 4, 'easing': 'linear'},
                                 {'type': 'explode', 'target': 'ROOF', 'start': 5, 'end': 8, 'from': 1, 'to': 0},
                                 {'type': 'section', 'target': 'SHELL_RIGHT', 'start': 4, 'end': 6, 'from': 2, 'to': 0}]
            script['total_duration'] = 8
            fingerprint = three.build_preview(script, output, None, style_context=context)
            three.validate_published(output, read_json(output / 'kich_ban.json'), fingerprint, context)
            report = read_json(output / 'phase_1.check.json')
            self.assertTrue(report['passed'])
            samples = report['samples']
            initial = samples[0]['state']
            final = samples[-1]['state']
            self.assertEqual(final['explosion']['ROOF'], 0)
            self.assertEqual(final['distance'], 4)
            q = final['parts']['WHEELSET_1']['quaternion']
            self.assertAlmostEqual(abs(q[0]), abs(math.sin((-4/.565)/2)), places=4)
            self.assertNotEqual(initial['camera'], final['camera'])
            self.assertTrue(any(s['state']['explosion'].get('ROOF', 0) > .9 for s in samples))


if __name__ == '__main__':
    unittest.main()
