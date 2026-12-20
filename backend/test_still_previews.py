import base64
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient

from asset_review import MANIFEST, load_review_images, phase_images
from backend.output_paths import resolve_output
from backend.app import create_app
from backend.graphics import GraphicsJobManager
from backend.graphics_worker import run as run_worker
from backend.still_previews import build_stills, load_stills
from backend.test_graphics import graphics_script, png_response, seed_script
from png_assets import PNGAssetLibrary, image_specs
from render_style import load_render_style


def review_script():
    script = graphics_script()
    script['assets'].insert(0, {'id': 'DESERT', 'name': 'Background sa mạc',
                                'category': 'background', 'description': 'Sa mạc trống.'})
    script['assets'].append({'id': 'CACTUS', 'name': 'Cây xương rồng',
                              'category': 'object', 'description': 'Xương rồng xanh.'})
    script['phases'][1].update(name='Xương rồng', description='CACTUS trên DESERT.',
                              initial_state='CACTUS ở bên trái.', final_state='CACTUS bên phải.')
    script['phases'][1]['actions'][0]['target'] = 'CACTUS'
    script['phases'][1]['actions'][0]['note'] = 'Xương rồng di chuyển.'
    return script


class StillGenerationTests(unittest.TestCase):
    def test_complete_worker_reports_each_png_before_animation(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            script = review_script()
            (output / 'kich_ban.json').write_text(json.dumps(script), encoding='utf-8')
            (output / 'render_config.json').write_text(json.dumps(load_render_style('character-cartoon')), encoding='utf-8')
            protocol = io.StringIO()

            def build(script, output, request, *, style_context, on_progress, **kwargs):
                PNGAssetLibrary(script, output, style_context=style_context, on_progress=on_progress).prepare()
                return 'fixture'

            with patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())) as generate, \
                    patch('backend.graphics_worker.build_preview', side_effect=build), \
                    patch.multiple('plant_kurzge', API_URL='fixture', API_KEY='fixture', MODEL='fixture'), \
                    contextlib.redirect_stdout(protocol):
                run_worker(output)
            events = [json.loads(line) for line in protocol.getvalue().splitlines()]
            image_events = [event for event in events if event.get('stage') == 'images']
            self.assertEqual(generate.call_count, 3)
            self.assertEqual([event['completed'] for event in image_events], [0, 1, 2, 3])
            for event in image_events:
                ready = {asset['id'] for phase in event['previews'] for asset in phase['assets']}
                self.assertEqual(len(ready), event['completed'])
            self.assertEqual(events[-1], {'status': 'succeeded', 'fingerprint': 'fixture'})

    def test_progressive_component_images_resume_without_composed_stills_or_narration(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            script = review_script()
            (output / 'kich_ban.json').write_text(json.dumps(script))
            events = []

            def progress(stage, completed, total):
                rows = load_stills(output)
                ready = {asset['id'] for row in rows for asset in row['assets']}
                self.assertEqual(len(ready), completed)
                self.assertEqual(rows[0]['complete'], {'DESERT', 'CLOUD'} <= ready)
                self.assertEqual(rows[1]['complete'], {'DESERT', 'CACTUS'} <= ready)
                events.append((stage, completed, total))
                self.assertFalse(list(output.glob('*.preview.png')))
                self.assertFalse(list(output.glob('*.html')))
                self.assertFalse((output / 'assets/audio').exists())

            with patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())) as generate:
                build_stills(script, output, load_render_style('character-cartoon'), progress)
                self.assertEqual(generate.call_count, 3)
                build_stills(script, output, load_render_style('character-cartoon'), lambda *args: None)
                self.assertEqual(generate.call_count, 3)
            self.assertEqual(events, [('stills', n, 3) for n in range(4)])
            rows = load_stills(output, complete=True)
            self.assertEqual([[a['assetId'] for a in row['assets']] for row in rows],
                             [['DESERT', 'CLOUD'], ['DESERT', 'CACTUS']])
            self.assertEqual(rows[0]['assets'][0]['url'], rows[1]['assets'][0]['url'])
            self.assertFalse(rows[0]['assets'][0]['transparent'])
            self.assertTrue(rows[0]['assets'][1]['transparent'])

    def test_animation_reuses_reviewed_pixels_even_when_generation_cache_is_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            script = review_script()
            (output / 'kich_ban.json').write_text(json.dumps(script))
            context = load_render_style('character-cartoon')
            with patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())):
                build_stills(script, output, context, lambda *args: None)
            approved = load_review_images(output, script, complete=True)
            pixels = {aid: path.read_bytes() for aid, (path, _) in approved.items()}
            shutil.rmtree(output / 'generated_images')
            # Narration synchronizes timing before preparing the animation library.
            script['phases'][0]['duration'] *= 2
            with patch('image_asset_generator.image_config', side_effect=AssertionError('must use approved PNGs')), \
                    patch('image_asset_generator.urlopen', side_effect=AssertionError('must not generate again')):
                renderer = PNGAssetLibrary(script, output, style_context=context).prepare()
            for row in renderer.metadata:
                self.assertEqual((output / row['file']).read_bytes(), pixels[row['id']])

    def test_phase_membership_includes_static_objects_and_carried_morph_poses(self):
        script = review_script()
        script['phases'][0]['actions'] = [{'target': 'CLOUD', 'type': 'morph',
            'from': {'pose': 'cười'}, 'to': {'pose': 'ngạc nhiên'}, 'start': 0, 'end': 1}]
        script['phases'][1]['description'] += ' CLOUD đứng cạnh CACTUS.'
        rows = phase_images(script, image_specs(script))
        cloud_poses = [{a['pose'] for a in row['assets'] if a['assetId'] == 'CLOUD'} for row in rows]
        self.assertIn('cười', cloud_poses[0])
        self.assertIn('ngạc nhiên', cloud_poses[0])
        self.assertEqual(cloud_poses[1], {'ngạc nhiên'})

    def test_worker_finishes_pngs_without_calling_animation_or_tts(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            script = review_script()
            script['phases'][0]['voiceover'] = 'Mây trôi trên bầu trời.'
            (output / 'kich_ban.json').write_text(json.dumps(script))
            (output / 'render_config.json').write_text(json.dumps(load_render_style('character-cartoon')))
            protocol = io.StringIO()
            with patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())), \
                    patch('backend.graphics_worker.build_preview') as animate, \
                    patch('backend.narration.prepare_narration') as narrate, \
                    contextlib.redirect_stdout(protocol):
                run_worker(output, 'stills')
            animate.assert_not_called()
            narrate.assert_not_called()
            self.assertEqual(json.loads(protocol.getvalue().splitlines()[-1]), {'status': 'succeeded'})
            self.assertFalse((output / 'snapshot.json').exists())


class StillApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        seed_script(self.root, script=review_script(), project_id='still-project')
        self.no_run = patch.object(GraphicsJobManager, 'run')
        self.no_run.start()
        self.addCleanup(self.no_run.stop)
        self.client = TestClient(create_app(self.root))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.manager = self.client.app.state.graphics
        self.config = {'projectId': 'still-project', 'scriptId': 'a' * 32,
                       'categoryId': 'education_entertainment', 'styleId': 'character-cartoon', 'previewOnly': True}
        self.job = self.client.post('/api/graphics', json=self.config).json()
        self.output = resolve_output(self.root / 'previews', self.job['id'])

    def generate(self, fail_early=False):
        def progress(stage, completed, total):
            rows = load_stills(self.output)
            self.manager.update(self.job['id'], status='running', stage=stage,
                                completed=completed, total=total, previews=rows)
            if completed == 2:
                first = self.client.get(rows[0]['assets'][1]['url'])
                self.assertEqual(first.status_code, 200)
                self.assertEqual(first.headers['content-type'], 'image/png')
                self.assertFalse(rows[1]['complete'])
                self.assertEqual(self.client.get(f"/api/graphics/{self.job['id']}/previews/phase_1.png").status_code, 404)
                self.assertEqual(self.client.post(f"/api/graphics/{self.job['id']}/confirm").status_code, 409)
                if fail_early:
                    raise ValueError('Interrupted after phase one')
        # These API scenarios interrupt specifically after the first phase.
        with patch.dict(os.environ, IMAGE_MAX_WORKERS='1'), \
                patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())):
            build_stills(review_script(), self.output, load_render_style('character-cartoon'), progress)
        self.manager.update(self.job['id'], status='awaiting_confirmation', stage='awaiting_confirmation')

    def test_partial_serving_confirmation_and_duplicate_guard(self):
        self.generate()
        self.assertEqual(self.client.get(f"/api/previews/{self.job['id']}/phase_1.html").status_code, 404)
        self.assertEqual(self.client.post('/api/graphics', json=self.config).json()['id'], self.job['id'])
        with patch.object(self.manager.executor, 'submit') as submit:
            first = self.client.post(f"/api/graphics/{self.job['id']}/confirm")
            second = self.client.post(f"/api/graphics/{self.job['id']}/confirm")
            submit.assert_called_once()
        self.assertEqual(first.status_code, 202)
        self.assertTrue(first.json()['confirmed'])
        self.assertEqual(first.json()['id'], second.json()['id'])
        self.assertEqual(first.json()['sourceSignature'], json.dumps(
            {k: v for k, v in self.config.items() if k != 'previewOnly'}, separators=(',', ':')))
        self.assertFalse((self.output / 'snapshot.json').exists())

    def test_partial_failure_retries_same_job_without_losing_finished_images(self):
        with self.assertRaisesRegex(ValueError, 'Interrupted'):
            self.generate(fail_early=True)
        finished = load_review_images(self.output, review_script())
        before = {aid: path.read_bytes() for aid, (path, _) in finished.items()}
        self.manager.update(self.job['id'], status='failed')
        retry = self.client.post('/api/graphics', json=self.config).json()
        self.assertEqual(retry['id'], self.job['id'])
        self.assertEqual(sum(row['complete'] for row in retry['previews']), 1)
        for aid, (path, _) in finished.items():
            self.assertEqual(path.read_bytes(), before[aid])
        self.assertEqual(self.client.post(f"/api/graphics/{self.job['id']}/confirm").status_code, 409)

    def test_waiting_for_confirmation_survives_restart_and_damaged_png_is_rejected(self):
        self.generate()
        restarted = GraphicsJobManager(self.root)
        try:
            self.assertEqual(restarted.read(self.job['id'])['status'], 'awaiting_confirmation')
        finally:
            restarted.close()
        images = load_review_images(self.output, review_script(), complete=True)
        images['CACTUS'][0].write_bytes(b'broken')
        self.assertEqual(self.client.post(f"/api/graphics/{self.job['id']}/confirm").status_code, 409)
        self.assertEqual(self.client.get(load_stills_url(self.job['id'], images['CACTUS'][1]['sha256'])).status_code, 404)

    def test_missing_duplicate_and_external_assets_cannot_be_confirmed(self):
        self.generate()
        original = json.loads((self.output / MANIFEST).read_text())
        for mutate in ('missing', 'duplicate', 'outside'):
            manifest = copy.deepcopy(original)
            if mutate == 'missing':
                manifest['assets'].pop()
            elif mutate == 'duplicate':
                manifest['assets'].append(manifest['assets'][0])
            else:
                manifest['assets'][0]['file'] = '../outside.png'
            (self.output / MANIFEST).write_text(json.dumps(manifest))
            self.assertEqual(self.client.post(f"/api/graphics/{self.job['id']}/confirm").status_code, 409)


def load_stills_url(job_id, digest):
    return f'/api/graphics/{job_id}/previews/{digest}.png'


if __name__ == '__main__':
    unittest.main()
