"""Conversations, publication failures, API boundaries and static sample generation (no paid AI)."""
import base64
import copy
import io
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from PIL import Image

from backend import models, style_studio
from backend.app import create_app
from backend.style_studio import StyleStudioManager, DraftRequest, MessageRequest, SaveRequest, StudioConflict, GREETING, write_json
from backend.style_worker import make_context
from backend.style_preview import design_fingerprint, validate_preview
from backend.test_scripts import screenplay
import render_style

REPO = Path(__file__).resolve().parents[1]
SEED = json.loads((REPO / 'config/style_config.json').read_text())
DESIGN = {'name': 'Nét tím', 'description': 'Nét vẽ tím trên nền giấy sáng.', 'asset_mode': 'code',
          'reason': 'Nét đơn giản được dựng bằng hình học.', 'background': '#ffffff',
          'palette': [{'name': 'Mực', 'hex': '#8065cb'}], 'traits': {'Nét vẽ': 'Mảnh'},
          'visual': {'outline': 'thin violet lines'}, 'composition': {'readability': 'high'},
          'animation': {'motion': 'gentle finite motion'}, 'positive': ['thin lines'], 'negative': ['watermark'],
          'sample_scene': 'Một hình tròn chuyển động nhẹ nhàng.', 'assistant_message': 'Đã tạo phong cách Canvas Only.'}


def png(color='#8065cb', size=(32, 32)):
    out = io.BytesIO()
    image = Image.new('RGBA', size, color)
    image.putpixel((0, 0), (0, 0, 0, 0))
    image.save(out, format='PNG')
    return out.getvalue()


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.styles = self.repo / 'skills/styles'
        self.styles.mkdir(parents=True)
        self.config_path = self.repo / 'config/style_config.json'
        write_json(self.config_path, SEED)
        for target, attribute, value in (
                (models, 'STYLE_CONFIG_PATH', self.config_path),
                (render_style, 'STYLES_ROOT', self.styles),
                (style_studio, 'ROOT', self.repo)):
            mock = patch.object(target, attribute, value)
            mock.start()
            self.addCleanup(mock.stop)
        self.run_worker = StyleStudioManager.run
        self.no_worker = patch.object(StyleStudioManager, 'run')
        self.no_worker.start()
        self.addCleanup(self.no_worker.stop)
        self.manager = StyleStudioManager(self.repo / 'storage')
        self.addCleanup(self.manager.close)

    def create(self, **kwargs):
        return self.manager.create(DraftRequest(projectId=kwargs.pop('projectId', 'project'),
                                               categoryId='education_entertainment', **kwargs))

    def complete(self, draft):
        if draft['status'] == 'idle':
            draft = self.manager.turn(draft['id'], MessageRequest(revision=draft['revision'], text='Nét tím'))
        output = self.manager.root / draft['id'] / 'versions' / str(draft['revision'])
        output.mkdir(parents=True, exist_ok=True)
        data = png(size=(1920, 1080))
        (output / 'preview_style.png').write_bytes(data)
        write_json(output / 'preview.check.json', {'kind': 'image',
            'sha256': hashlib.sha256(data).hexdigest(), 'design': design_fingerprint(DESIGN)})
        write_json(output / 'design.json', DESIGN)
        return self.manager.update(draft['id'], status='succeeded', stage='completed', design=copy.deepcopy(DESIGN),
                                   preview=self.manager.preview_info(draft['id'], draft['revision']))

    def save(self, draft, name='Nét tím'):
        return self.manager.save(draft['id'], SaveRequest(revision=draft['revision'], baseStyleRevision=draft.get('baseStyleRevision'), name=name))

    def test_greeting_resume_restart_and_explicit_fresh(self):
        draft = self.create()
        self.assertEqual([m['text'] for m in draft['messages']], [GREETING])
        self.assertIsNone(draft['preview'])
        self.assertIsNone(draft['design'])
        self.assertEqual(self.create()['id'], draft['id'])
        next_draft = self.create(fresh=True)
        self.assertNotEqual(next_draft['id'], draft['id'])
        self.assertEqual(len(next_draft['messages']), 1)
        self.manager.close()
        restarted = StyleStudioManager(self.repo / 'storage')
        self.addCleanup(restarted.close)
        self.assertEqual(restarted.create(DraftRequest(projectId='project', categoryId='all_styles'))['id'], next_draft['id'])

    def test_turn_guards_revision_and_keeps_last_good_preview(self):
        draft = self.complete(self.create())
        previous = draft['preview']
        updated = self.manager.turn(draft['id'], MessageRequest(revision=draft['revision'], text='Đổi màu xanh'))
        self.assertEqual(updated['preview'], previous)
        with self.assertRaises(StudioConflict):
            self.manager.turn(draft['id'], MessageRequest(revision=updated['revision'], text='Lượt trùng'))
        self.manager.update(draft['id'], status='failed', error='Fixture failure')
        with self.assertRaises(StudioConflict):
            self.manager.turn(draft['id'], MessageRequest(revision=draft['revision'], text='Stale'))
        with self.assertRaises(StudioConflict):
            self.save(updated)

    def test_user_name_survives_edits_regeneration_and_save(self):
        draft = self.create()
        self.assertEqual(draft['displayName'], '')
        self.manager.update(draft['id'], displayName='Tên của tôi')
        draft = self.complete(self.manager.read(draft['id']))
        self.assertEqual(draft['displayName'], 'Tên của tôi')
        draft = self.manager.turn(draft['id'], MessageRequest(revision=draft['revision']), regenerate=True)
        self.assertEqual(draft['displayName'], 'Tên của tôi')
        draft = self.complete(draft)
        result = self.save(draft, 'Tên được lưu')
        self.assertEqual(result['style']['name'], 'Tên được lưu')
        self.assertEqual(self.create(sourceStyleId=result['style']['id'])['displayName'], 'Tên được lưu')
        self.assertEqual(self.create(fresh=True)['displayName'], '')

    def test_images_are_verified_normalized_and_kept_in_chat(self):
        draft = self.create()
        image = 'data:image/png;base64,' + base64.b64encode(png()).decode()
        updated = self.manager.turn(draft['id'], MessageRequest(revision=0,
            images=[{'filename': 'reference.png', 'dataUrl': image}]))
        attachment = updated['messages'][-1]['images'][0]
        self.assertEqual(attachment['filename'], 'reference.png')
        stored = self.manager.root / draft['id'] / 'references' / (attachment['id'] + '.png')
        with Image.open(stored) as actual:
            self.assertEqual(actual.format, 'PNG')
        self.assertIsNone(updated['preview'])
        self.manager.update(draft['id'], status='failed')
        with self.assertRaisesRegex(ValueError, 'tối đa 5'):
            self.manager.turn(draft['id'], MessageRequest(revision=1, images=[{'filename': 'x', 'dataUrl': image}] * 5))
        self.assertEqual(self.manager.read(draft['id'])['revision'], 1)

    def test_save_registers_usable_style_thumbnail_and_is_idempotent(self):
        draft = self.complete(self.create())
        self.assertEqual(draft['categoryId'], 'all_styles')
        self.manager.update(draft['id'], categoryId='education_entertainment')
        result = self.save(draft)
        entry = result['style']
        folder = self.styles / entry['id']
        self.assertEqual((folder / 'preview_style.png').read_bytes(), png(size=(1920, 1080)))
        for filename in ('style.json', 'SKILL.md', 'studio.json', 'preview/preview_style.png', 'preview/preview.check.json'):
            self.assertTrue((folder / filename).is_file())
        self.assertNotIn(DESIGN['sample_scene'], (folder / 'SKILL.md').read_text())
        context = render_style.load_render_context(entry['id'], 'education_entertainment')
        self.assertEqual(context['asset_mode'], 'mixed')
        self.assertEqual(context['style_revision'], 1)
        category, = result['config']['categories']
        self.assertEqual(category['id'], 'all_styles')
        self.assertEqual(category['allowed_styles'].count(entry['id']), 1)
        self.assertEqual(self.save(draft)['style'], entry)
        self.assertEqual(len(list(self.styles.iterdir())), 1)
        reopened = self.create(sourceStyleId=entry['id'])
        self.assertEqual(reopened['id'], draft['id'])
        self.assertEqual(reopened['preview']['revision'], draft['revision'])

    def test_editing_preserves_id_and_detects_conflicting_editors(self):
        original = self.save(self.complete(self.create()))['style']
        first = self.complete(self.create(projectId='editor-a', sourceStyleId=original['id']))
        second = self.complete(self.create(projectId='editor-b', sourceStyleId=original['id']))
        updated = self.save(first, 'Tên mới')['style']
        self.assertEqual(updated['id'], original['id'])
        self.assertEqual(updated['revision'], 2)
        with self.assertRaisesRegex(StudioConflict, 'phiên khác'):
            self.save(second)
        with self.assertRaises(ValueError):
            self.create(sourceStyleId='character-cartoon')

    def test_existing_animation_draft_can_still_be_saved_as_a_style(self):
        draft = self.complete(self.create())
        output = self.manager.root / draft['id'] / 'versions' / str(draft['revision'])
        (output / 'preview.check.json').unlink()
        write_json(output / 'render_config.json', make_context(DESIGN))
        write_json(output / 'kich_ban.json', screenplay())
        write_json(output / 'assets.meta.json', {'fingerprint': 'legacy'})
        with patch('motion_canvas_motion.validate_published') as validate:
            saved = self.save(draft)
        validate.assert_called_once()
        self.assertEqual(saved['style']['asset_mode'], 'mixed')
        self.assertNotIn('url', self.manager.preview_info(draft['id'], draft['revision']))

    def test_save_rejects_modified_sample_artwork(self):
        draft = self.complete(self.create())
        output = self.manager.root / draft['id'] / 'versions' / str(draft['revision'])
        (output / 'preview_style.png').write_bytes(png('#ffffff', size=(1920, 1080)))
        with self.assertRaisesRegex(ValueError, 'đã thay đổi'):
            self.save(draft)
        self.assertEqual(list(self.styles.iterdir()), [])

    def test_two_tabs_cannot_overwrite_a_save_from_the_same_draft(self):
        draft = self.complete(self.create())
        first = self.save(draft)['style']
        self.assertEqual(self.save(draft)['style'], first)
        with self.assertRaisesRegex(StudioConflict, 'phiên khác'):
            self.save(draft, 'Tên từ tab cũ')
        reopened = self.create(sourceStyleId=first['id'])
        self.assertEqual(self.save(reopened, 'Tên từ phiên mới')['style']['revision'], 2)

    def test_worker_failure_keeps_previous_preview_and_design(self):
        draft = self.complete(self.create())
        updated = self.manager.turn(draft['id'], MessageRequest(revision=draft['revision'], text='Chỉnh màu'))
        process = Mock()
        process.stdout = io.StringIO(json.dumps({'status': 'failed', 'error': 'AI không kết nối được'}) + '\n')
        process.wait.return_value = process.poll.return_value = 0
        with patch.object(style_studio.subprocess, 'Popen', return_value=process):
            self.run_worker(self.manager, draft['id'])
        failed = self.manager.read(draft['id'])
        self.assertEqual(failed['status'], 'failed')
        self.assertEqual(failed['preview'], draft['preview'])
        self.assertEqual(failed['design'], draft['design'])
        self.assertEqual(failed['revision'], updated['revision'])

    def test_saved_legacy_context_does_not_override_ai_asset_choices(self):
        original = self.save(self.complete(self.create()))['style']
        context = render_style.load_render_context(original['id'], 'all_styles')
        context['asset_mode'] = 'code'  # A snapshot from before per-asset planning.
        editor = self.complete(self.create(projectId='editor', sourceStyleId=original['id']))
        changed = copy.deepcopy(editor['design'])
        changed['asset_mode'] = 'mixed'
        editor = self.manager.update(editor['id'], design=changed)
        output = self.manager.root / editor['id'] / 'versions' / str(editor['revision'])
        report = json.loads((output / 'preview.check.json').read_text())
        report['design'] = design_fingerprint(changed)
        write_json(output / 'preview.check.json', report)
        self.save(editor, 'Hybrid mới')
        from png_assets import normalize_assets, image_specs
        self.assertEqual(len(image_specs(normalize_assets(screenplay(), context))), 1)
        from backend import script_worker
        directory = self.repo / 'frozen-script'
        directory.mkdir()
        (directory / 'input.txt').write_text('Một đám mây chuyển động')
        write_json(directory / 'job.json', {'styleId': original['id']})
        write_json(directory / 'render_config.json', context)
        chosen = screenplay()
        chosen['assets'][0].update(render_mode='png', render_reason='Detailed cloud illustration.')
        with patch.object(script_worker.planner, 'generate_script', return_value=chosen) as generate, \
                patch.object(script_worker, 'emit'):
            script_worker.run_script(directory)
        planned = json.loads((directory / 'kich_ban.json').read_text())
        self.assertEqual(planned['assets'][0]['render_mode'], 'png')
        self.assertIn('Choose independently for other assets within the style capabilities',
                      generate.call_args.kwargs['prompt_suffix'])

    def test_confirmed_capabilities_and_stage_rules_reach_published_style(self):
        from style_capabilities import StyleCapabilities, capabilities
        draft = self.complete(self.create())
        design = {**draft['design'], 'planning_rules': 'Plan one recognizable shape per beat.'}
        self.manager.update(draft['id'], design=design)
        output = self.manager.root / draft['id'] / 'versions' / str(draft['revision'])
        from backend.style_preview import design_fingerprint
        report = json.loads((output / 'preview.check.json').read_text())
        write_json(output / 'preview.check.json', {**report, 'design': design_fingerprint(design)})
        confirmed = StyleCapabilities(character_kit='none', other_characters='code', motion='code')
        request = SaveRequest(revision=draft['revision'], name='Code style', capabilities=confirmed)
        style = self.manager.save(draft['id'], request)['style']
        context = render_style.load_render_style(style['id'])
        self.assertEqual(capabilities(context), confirmed)
        self.assertIn(design['planning_rules'], render_style.script_planning_rules(context))
        self.assertEqual(self.manager.save(draft['id'], request)['style'], style)

    def test_duplicate_names_get_distinct_ids(self):
        first = self.save(self.complete(self.create()))['style']
        second = self.save(self.complete(self.create(projectId='another')))['style']
        self.assertNotEqual(first['id'], second['id'])
        self.assertTrue(second['id'].startswith(first['id'] + '-'))

    def test_config_write_failure_rolls_back_new_folder_and_existing_edit(self):
        original = self.save(self.complete(self.create()))['style']
        before = self.config_path.read_bytes()
        skill = (self.styles / original['id'] / 'style.json').read_bytes()
        editor = self.complete(self.create(projectId='editor', sourceStyleId=original['id']))
        actual_write = style_studio.write_json

        def fail_config(path, value):
            if path == self.config_path:
                raise OSError('disk full')
            return actual_write(path, value)

        with patch.object(style_studio, 'write_json', side_effect=fail_config):
            with self.assertRaises(OSError):
                self.save(editor, 'Changed')
            new_draft = self.complete(self.create(projectId='new'))
            with self.assertRaises(OSError):
                self.save(new_draft, 'New folder')
        self.assertEqual(self.config_path.read_bytes(), before)
        self.assertEqual((self.styles / original['id'] / 'style.json').read_bytes(), skill)
        self.assertEqual([p.name for p in self.styles.iterdir()], [original['id']])
        self.assertFalse(self.config_path.with_suffix('.transaction.json').exists())

    def test_restart_rolls_back_interrupted_install(self):
        token = 'a' * 32
        staged = self.styles / ('.stage-' + token)
        target = self.styles / 'unfinished'
        target.mkdir()
        staged.mkdir()
        write_json(self.config_path.with_suffix('.transaction.json'), {'id': 'unfinished', 'token': token, 'existed': False})
        restarted = StyleStudioManager(self.repo / 'other-storage')
        self.addCleanup(restarted.close)
        self.assertFalse(target.exists())
        self.assertFalse(staged.exists())

    def test_api_catalog_attachment_and_preview_boundaries(self):
        import backend.style_routes as routes
        with patch.object(routes, 'ROOT', self.repo), TestClient(create_app(self.repo / 'api-storage')) as client:
            draft = client.post('/api/style-drafts', json={'projectId': 'p', 'categoryId': 'all_styles'}).json()
            self.assertEqual(len(draft['messages']), 1)
            self.assertEqual(client.get('/api/style-config').json(), models.load_style_config())
            self.assertEqual(client.post('/api/style-drafts/' + draft['id'] + '/save', json={'revision': 0, 'name': 'x'}).status_code, 409)
            root = client.app.state.styles.root / draft['id'] / 'versions/1'
            root.mkdir(parents=True)
            (root / 'preview_style.png').write_bytes(png())
            (root / 'phase_1.html').write_text('old animation')
            base = '/api/style-drafts/' + draft['id'] + '/versions/1/'
            self.assertEqual(client.get(base + 'preview_style.png').status_code, 404)
            write_json(root / 'design.json', DESIGN)
            self.assertEqual(client.get(base + 'preview_style.png').status_code, 200)
            self.assertEqual(client.get(base + 'phase_1.html').status_code, 404)
            self.assertEqual(client.get(base + 'design.json').status_code, 404)
            self.assertEqual(client.get(base + '%2e%2e%2fjob.json').status_code, 404)
            self.assertEqual(client.post('/api/style-drafts/' + draft['id'] + '/name', json={'revision': 0, 'name': 'Tên nháp'}).status_code, 200)
            self.assertEqual(client.get('/api/style-drafts/' + draft['id']).json()['displayName'], 'Tên nháp')


class SamplePlanningTests(unittest.TestCase):
    def test_ai_schema_omits_style_name_and_uses_only_the_user_name(self):
        from backend.style_worker import generate
        for name in ('', 'Tên của tôi'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp)
                (directory / 'references').mkdir()
                write_json(directory / 'job.json', {'id': 'c' * 32, 'revision': 1, 'design': DESIGN,
                    'displayName': name, 'messages': [], 'preview': None})
                response = {key: value for key, value in DESIGN.items() if key != 'name'}
                with patch('backend.style_worker.planner.request_text', return_value=json.dumps(response)) as request, \
                        patch('backend.style_worker.generate_preview', side_effect=RuntimeError('stop before rendering')) as sample:
                    with self.assertRaisesRegex(RuntimeError, 'stop before rendering'):
                        generate(directory, lambda **event: None)
                prompt = request.call_args.args[0]
                schema = json.loads(prompt.split('\nSCHEMA:\n')[1].split('\nPREVIOUS DESIGN:\n')[0])
                self.assertNotIn('name', schema['properties'])
                self.assertNotIn('Nét tím', prompt)
                self.assertEqual(sample.call_args.args[1]['name'], name or 'Phong cách chưa đặt tên')


class StaticStyleWorkerTests(unittest.TestCase):
    """Exercise the text/image HTTP clients without Motion Canvas or a paid service."""
    def test_code_and_mixed_use_one_image_and_no_video_renderer(self):
        from backend.style_worker import generate
        calls = []
        design = {key: value for key, value in DESIGN.items() if key != 'name'}
        image_data = png(size=(512, 512))

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                calls.append((self.path, request))
                if self.path == '/generate-image':
                    result = {'success': True, 'data': [{'b64_json': base64.b64encode(image_data).decode()}]}
                else:
                    result = {'success': True, 'result': json.dumps(design)}
                payload = json.dumps(result).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        endpoint = f'http://127.0.0.1:{server.server_port}'
        import plant_kurzge as planner
        with tempfile.TemporaryDirectory() as temp, patch.object(planner, 'API_URL', endpoint + '/generate'), \
                patch.object(planner, 'API_KEY', 'fixture'), patch.object(planner, 'MODEL', 'fixture'), \
                patch.dict(os.environ, {'IMAGE_API_BASE_URL': endpoint + '/generate-image', 'IMAGE_API_KEY': 'fixture', 'IMAGE_MODEL': 'fixture'}), \
                patch('motion_canvas_motion.build_preview', side_effect=AssertionError('Studio must not render video')):
            for mode, reference in [('code', False), ('mixed', True)]:
                with self.subTest(mode=mode):
                    design['asset_mode'] = mode
                    directory = Path(temp) / mode
                    (directory / 'references').mkdir(parents=True)
                    if reference:
                        (directory / 'references' / ('b' * 32 + '.png')).write_bytes(png())
                    write_json(directory / 'job.json', {'id': 'c' * 32, 'revision': 1, 'design': None,
                        'messages': [{'role': 'user', 'text': 'Nét tím', 'images': []}], 'preview': None})
                    calls.clear()
                    events = []
                    generate(directory, lambda **event: events.append(event))
                    output = directory / 'versions/1'
                    generated = json.loads((output / 'design.json').read_text())
                    validate_preview(output, generated)
                    self.assertEqual(generated['asset_mode'], mode)
                    self.assertFalse((output / 'phase_1.html').exists())
                    self.assertFalse((output / 'kich_ban.json').exists())
                    self.assertEqual([path for path, _ in calls], ['/generate', '/generate-image'])
                    text_request, image_request = [request for _, request in calls]
                    self.assertEqual(bool(text_request.get('reference_images')), reference)
                    self.assertEqual(bool(image_request.get('reference_images')), reference)
                    if reference:
                        self.assertEqual(text_request['reference_images'], image_request['reference_images'])
                        self.assertIn('graphic STYLE references', image_request['prompt'])
                        self.assertNotIn('preserve the original face', image_request['prompt'])
                    self.assertEqual(image_request['size'], [1920, 1080])
                    self.assertFalse(image_request['transparent'])
                    self.assertIn(DESIGN['sample_scene'], image_request['prompt'])
                    self.assertEqual([event['stage'] for event in events], ['analyzing', 'images', 'checking'])
                    # A name can change after generation; the artwork and visual rules cannot.
                    validate_preview(output, {**generated, 'name': 'Tên mới'})
                    with self.assertRaises(ValueError):
                        validate_preview(output, {**generated, 'background': '#000000'})
                    (output / 'preview_style.png').write_bytes(png('#ffffff', size=(1920, 1080)))
                    with self.assertRaises(ValueError):
                        validate_preview(output, generated)

    def test_failed_image_generation_does_not_publish_design(self):
        from backend.style_worker import generate
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            write_json(directory / 'job.json', {'id': 'c' * 32, 'revision': 1,
                'design': None, 'messages': [], 'preview': None})
            response = {key: value for key, value in DESIGN.items() if key != 'name'}
            with patch('backend.style_worker.planner.request_text', return_value=json.dumps(response)), \
                    patch('backend.style_preview.ImageAssetGenerator.generate', side_effect=ValueError('image service failed')):
                with self.assertRaisesRegex(ValueError, 'image service failed'):
                    generate(directory, lambda **event: None)
            self.assertFalse((directory / 'versions/1/design.json').exists())
