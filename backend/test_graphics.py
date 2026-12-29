import base64
import contextlib
import copy
import io
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from backend.output_paths import resolve_output
from backend.app import create_app
from backend.graphics import GraphicsJobManager
from backend.models import GraphicsRequest
from backend.test_scripts import screenplay
from generate_kurzge import build_preview
import generate_kurzge as cli
from render_style import load_render_style


def graphics_script():
    script = screenplay()
    second = copy.deepcopy(script['phases'][0])
    second.update(id=2, name='Mây tiếp tục trôi', duration=2.25)
    second['actions'][0]['end'] = 2.25
    script['phases'][0]['duration'] = script['phases'][0]['actions'][0]['end'] = 1.5
    script['phases'].append(second)
    script['total_duration'] = 3.75
    return script


def png_response():
    image = Image.new('RGBA', (32, 32), (147, 215, 213, 255))
    image.putpixel((0, 0), (0, 0, 0, 0))
    data = io.BytesIO()
    image.save(data, format='PNG')
    return json.dumps({'success': True, 'data': [{'b64_json': base64.b64encode(data.getvalue()).decode()}]}).encode()


def seed_script(storage, script=None, script_id='a' * 32, project_id='project-one'):
    directory = resolve_output(storage / 'scripts', script_id)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'job.json').write_text(json.dumps({'id': script_id, 'projectId': project_id, 'status': 'succeeded'}))
    (directory / 'kich_ban.json').write_text(json.dumps(script or graphics_script(), ensure_ascii=False), encoding='utf-8')
    return script_id


def request(script_id='a' * 32):
    return GraphicsRequest(projectId='project-one', scriptId=script_id,
                           categoryId='education_entertainment', styleId='character-cartoon')


class StyleAndPipelineTests(unittest.TestCase):
    def test_worker_error_survives_windows_legacy_stdout_encoding(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, '-m', 'backend.graphics_worker', directory, 'invalid'],
                cwd=Path(__file__).resolve().parent.parent,
                env={**os.environ, 'PYTHONIOENCODING': 'cp1252'},
                capture_output=True, timeout=15,
            )
        events = [json.loads(line) for line in result.stdout.decode('ascii').splitlines()]
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(events[-1]['status'], 'failed')
        self.assertIn('Chế độ dựng', events[-1]['error'])



    def test_missing_or_unregistered_style_has_no_fallback(self):
        with self.assertRaises(ValueError):
            load_render_style('flat')
        from render_style import load_render_context
        with self.assertRaises(ValueError):
            load_render_context('character-cartoon', 'unknown_category')
        self.assertEqual(load_render_context('character-cartoon', 'all_styles')['id'], 'character-cartoon')
        context = load_render_context('character-cartoon', 'education_entertainment')
        self.assertEqual(context['id'], 'character-cartoon')
        self.assertNotIn('character_library', context)


    def test_worker_missing_text_configuration_does_not_call_ai(self):
        from backend.graphics_worker import run
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            (output / 'kich_ban.json').write_text(json.dumps(graphics_script()))
            (output / 'render_config.json').write_text(json.dumps(load_render_style('character-cartoon')))
            protocol = io.StringIO()
            with patch('plant_kurzge.API_KEY', None), patch('backend.graphics_worker.build_preview') as build, \
                    contextlib.redirect_stdout(protocol), contextlib.redirect_stderr(io.StringIO()):
                run(output)
            build.assert_not_called()
            self.assertEqual(json.loads(protocol.getvalue().splitlines()[-1])['status'], 'failed')


class GraphicsApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        seed_script(self.root)
        no_run = patch.object(GraphicsJobManager, 'run')
        no_run.start()
        self.addCleanup(no_run.stop)
        self.client = TestClient(create_app(self.root))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.config = request().model_dump()

    def test_creates_job_from_canonical_script_without_changing_the_source(self):
        # New previews must accept scripts already saved under a readable name.
        from backend.output_paths import named_output
        source = self.root / 'scripts' / ('a' * 32)
        brief = 'Giữ khoảng cách giữa hai đám mây.'
        (source / 'input.txt').write_text(brief, encoding='utf-8')
        source.rename(named_output(source.parent, 'a' * 32, graphics_script()['title']))
        original = (resolve_output(self.root / 'scripts', 'a'*32) / 'kich_ban.json').read_bytes()
        response = self.client.post('/api/graphics', json=self.config)
        self.assertEqual(response.status_code, 202, response.text)
        job = response.json()
        self.assertEqual(resolve_output(self.root / 'previews', job['id']).name, 'vi-sao-co-mua--' + job['id'])
        self.assertEqual(job['workflow'], 'assets-v1')
        self.assertEqual(job['sourceSignature'], json.dumps(job['config'], ensure_ascii=False, separators=(',', ':')))
        self.assertEqual(self.client.get('/api/graphics/' + job['id']).json(), job)
        self.assertEqual(self.client.post('/api/graphics', json=self.config).json()['id'], job['id'])
        self.assertEqual((resolve_output(self.root / 'previews', job['id']) / 'kich_ban.json').read_bytes(), original)
        self.assertEqual((resolve_output(self.root / 'previews', job['id']) / 'input.txt').read_text(encoding='utf-8'),
                         brief)
        self.assertEqual((resolve_output(self.root / 'scripts', 'a'*32) / 'kich_ban.json').read_bytes(), original)
        self.assertEqual(self.client.post('/api/graphics/' + job['id'] + '/confirm').status_code, 409)
        self.assertEqual(self.client.get('/api/previews/' + job['id']).status_code, 404)

    def test_retry_after_renderer_fix_reuses_cache_but_never_old_published_scene(self):
        from render_style import load_render_context
        manager=self.client.app.state.graphics
        context=load_render_context('character-cartoon','education_entertainment')
        context['runtime_revision']='before-fix'
        job=manager.create(request(),style_context=context)
        manager.executor.submit(lambda:None).result(5)
        manager.update(job['id'],status='failed',stage='failed',error='rig calibration')
        cache=resolve_output(self.root/'previews', job['id'])/'generated_images/existing.png'
        cache.parent.mkdir();cache.write_bytes(b'cached image stays untouched')
        context['runtime_revision']='after-fix'
        with patch('backend.graphics.completed_snapshot',side_effect=AssertionError('Old runtime scene must rebuild')):
            retried=manager.create(request(),style_context=context)
        self.assertEqual(retried['id'],job['id'])
        self.assertEqual(retried['attempt'],2)
        self.assertEqual(cache.read_bytes(),b'cached image stays untouched')
        manager.executor.submit(lambda:None).result(5)
        manager.update(retried['id'],status='failed',stage='failed',error='retry')
        source=resolve_output(self.root/'scripts', request().scriptId)/'kich_ban.json'
        changed=json.loads(source.read_text());changed['title']='Different story';source.write_text(json.dumps(changed))
        context['runtime_revision']='another-fix'
        self.assertNotEqual(manager.create(request(),style_context=context)['id'],job['id'])

    def test_route_geometry_and_location_cache_transfer_from_script_to_render_without_lookup(self):
        from backend.test_map_routes import mock_network, route_plan
        from map_scene import prepare_map_dataset
        plan = route_plan()
        script = graphics_script()
        script.update(map=plan['map'], research=plan['research'])
        for phase, metadata in zip(script['phases'], plan['phases']):
            phase.update({key: metadata[key] for key in ('map_stage', 'map_card', 'view', 'show')})
        seed_script(self.root, script)
        source = resolve_output(self.root / 'scripts', 'a' * 32)
        with patch('map_scene._json_request', side_effect=mock_network):
            prepare_map_dataset(script, source / 'maps')
        with patch('map_scene._json_request', side_effect=AssertionError('Must reuse prepared maps')):
            response = self.client.post('/api/graphics', json={**self.config,
                'categoryId': 'all_styles', 'styleId': 'animated-map-infographics-2d'})
        self.assertEqual(response.status_code, 202, response.text)
        output = resolve_output(self.root / 'previews', response.json()['id'])
        for name in ('demo-routes.geojson', 'demo-routes.routes.json', 'route-locations.json'):
            self.assertEqual((output / 'maps' / name).read_bytes(), (source / 'maps' / name).read_bytes())

    def test_rejects_missing_foreign_or_unfinished_script_and_wrong_style(self):
        for changes, code in [({'scriptId': 'b'*32}, 409), ({'projectId': 'another-project'}, 409),
                              ({'styleId': 'flat'}, 422), ({'styleId': '3d-technical-animation'}, 422),
                              ({'categoryId': 'unknown_category'}, 422)]:
            response = self.client.post('/api/graphics', json={**self.config, **changes})
            self.assertEqual(response.status_code, code, response.text)
        source = resolve_output(self.root / 'scripts', 'a'*32) / 'job.json'
        source.write_text(json.dumps({'id': 'a'*32, 'status': 'running'}))
        self.assertEqual(self.client.post('/api/graphics', json=self.config).status_code, 409)




if __name__ == '__main__':
    unittest.main()
