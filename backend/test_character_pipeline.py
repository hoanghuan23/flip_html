import base64
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import xml.etree.ElementTree as ET

from backend.still_previews import build_stills
from backend.test_graphics import graphics_script, png_response
from character_assets import CharacterAssets, PARTS
from image_motion_ai import NS, Renderer, image_specs
from render_style import load_render_style
from token_usage import collect_usage


class CharacterPipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.png = base64.b64decode(json.loads(png_response())['data'][0]['b64_json'])
        source = self.root / 'rig'
        source.mkdir()
        parts = {slot: slot + '.png' for slot in PARTS}
        for filename in parts.values():
            (source / filename).write_bytes(self.png)
        self.context = load_render_style('character-cartoon')
        self.context['character_library'] = {
            'presets': {'character': {'id': 'xeko', 'name': 'Xeko',
                                      'description': 'Nhân vật mẫu từ ảnh tham chiếu.'},
                        'default_preset': 'front_happy', 'presets': {
                'front_happy': {'description': 'Vui vẻ', 'parts': parts, 'view': 'front'}}},
            'files': {p: hashlib.sha256(self.png).hexdigest() for p in parts.values()}}
        self.script = graphics_script()
        self.script['assets'][0].update(category='character', name='Xeko', preset_id='front_happy')
        patcher = patch('character_assets.ASSET_ROOT', source)
        patcher.start()
        self.addCleanup(patcher.stop)

    def build(self, output):
        output.mkdir()
        (output / 'kich_ban.json').write_text(json.dumps(self.script))
        build_stills(self.script, output, self.context, lambda *args: None)

    def test_generates_without_writing_a_shared_character_library(self):
        calls = []
        def respond(request, **kwargs):
            calls.append(json.loads(request.data))
            return io.BytesIO(png_response())
        with patch('image_asset_generator.urlopen', side_effect=respond):
            self.build(self.root / 'first')
            self.build(self.root / 'second')
        character_calls = [p for p in calls if 'Generate exactly ONE PNG illustration asset' in p['prompt']]
        self.assertEqual(len(character_calls), 2)
        self.assertTrue(all(len(p['reference_images']) == 5 for p in character_calls))
        still_calls = [p for p in calls if 'Generate ONE complete static' in p['prompt']]
        self.assertEqual(len(still_calls), 4)
        self.assertTrue(all(len(p['reference_images']) == 1 for p in still_calls))
        self.assertFalse((self.root / 'rig/GENERATED').exists())
        for name in ('first', 'second'):
            self.assertFalse((self.root / name / 'assets/characters/catalog.json').exists())
            self.assertFalse((self.root / name / 'assets/characters/completed').exists())

    def test_image_generator_calls_api_again_for_the_same_prompt(self):
        from image_asset_generator import ImageAssetGenerator
        generator = ImageAssetGenerator(self.root / 'generated', configuration={
            'url': 'http://localhost/generate-image', 'model': 'fixture',
            'key': 'test-only', 'quality': 'medium'})
        with patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())) as request:
            first, _ = generator.generate('same prompt', transparent=True, requested_size=[32, 32])
            second, _ = generator.generate('same prompt', transparent=True, requested_size=[32, 32])
        self.assertEqual(first, second)
        self.assertEqual(request.call_count, 2)
        self.assertTrue(all(call.kwargs['timeout'] is None for call in request.call_args_list))

    def test_retry_uses_only_matching_valid_images_from_the_same_job(self):
        from image_asset_generator import ImageAssetGenerator
        generator = ImageAssetGenerator(self.root / 'job/generated_images', configuration={
            'url': 'http://localhost/generate-image', 'model': 'fixture',
            'key': 'test-only', 'quality': 'medium'}, resume=True)
        with patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())) as request:
            path, first = generator.generate('same prompt', transparent=True, requested_size=[32, 32])
            same, resumed = generator.generate('same prompt', transparent=True, requested_size=[32, 32])
            self.assertEqual(path, same)
            self.assertFalse(first['resumed'])
            self.assertTrue(resumed['resumed'])
            self.assertEqual(request.call_count, 1)
            path.write_bytes(b'corrupt')
            _, rebuilt = generator.generate('same prompt', transparent=True, requested_size=[32, 32])
            generator.generate('different prompt', transparent=True, requested_size=[32, 32])
        self.assertFalse(rebuilt['resumed'])
        self.assertEqual(request.call_count, 3)

    def test_gateway_timeout_is_reported_as_a_service_limit(self):
        from image_asset_generator import ImageAssetGenerator
        generator = ImageAssetGenerator(self.root / 'generated', configuration={
            'url': 'http://localhost/generate-image', 'model': 'fixture',
            'key': 'test-only', 'quality': 'medium'})
        error = HTTPError('http://localhost/generate-image', 504, 'Gateway Timeout', {}, io.BytesIO())
        with patch('image_asset_generator.urlopen', side_effect=error), \
                self.assertRaisesRegex(ValueError, 'HTTP 504.*phía dịch vụ'):
            generator.generate('prompt', transparent=True, requested_size=[32, 32])

    def test_animation_resumes_character_within_job_without_writing_shared_sprite(self):
        from image_motion_ai import Renderer
        output = self.root / 'animation'
        output.mkdir()
        requests = []

        def respond(request, **kwargs):
            requests.append(json.loads(request.data))
            return io.BytesIO(png_response())

        with patch('image_asset_generator.urlopen', side_effect=respond):
            for _ in range(2):
                Renderer(self.script, output, lambda _: None, lambda _: None,
                         style_context=self.context).prepare()
        character_requests = [row for row in requests
                              if 'Generate exactly ONE PNG illustration asset' in row['prompt']]
        self.assertEqual(len(character_requests), 1)
        self.assertFalse((self.root / 'rig/GENERATED').exists())
        self.assertFalse((output / 'assets/characters/catalog.json').exists())

    def test_still_preview_uses_base_character_reference_without_generating_morph_poses(self):
        for phase, pose in zip(self.script['phases'], ('vẫy tay', 'chỉ tay')):
            phase['actions'] = [{'target': 'CLOUD', 'type': 'morph',
                                 'from': {'pose': 'default'}, 'to': {'pose': pose},
                                 'start': 0, 'end': 1, 'easing': 'linear', 'note': ''}]
        requests = []

        def respond(request, **kwargs):
            requests.append(json.loads(request.data))
            return io.BytesIO(png_response())

        with patch('image_asset_generator.urlopen', side_effect=respond):
            self.build(self.root / 'preview-only')
        character_requests = [row for row in requests if 'Generate exactly ONE PNG illustration asset' in row['prompt']]
        still_requests = [row for row in requests if 'Generate ONE complete static' in row['prompt']]
        self.assertEqual(len(character_requests), 1)
        self.assertEqual(len(still_requests), 2)
        self.assertTrue(all(len(row['reference_images']) == 1 for row in still_requests))
        self.assertTrue(all('Character references establish identity' in row['prompt']
                            for row in still_requests))

    def test_preview_usage_includes_character_and_phases_without_counting_resume_twice(self):
        output = self.root / 'preview-usage'
        output.mkdir()
        (output / 'kich_ban.json').write_text(json.dumps(self.script))
        cached = json.loads(png_response())
        cached.update(usage={'input_tokens': 0, 'cached_input_tokens': 0, 'output_tokens': 0},
                      metrics={'model_steps': 0, 'image_tool_calls': 0})
        fresh = json.loads(png_response())
        fresh.update(usage={'input_tokens': 120, 'cached_input_tokens': 80, 'output_tokens': 30},
                     metrics={'model_steps': 1, 'image_tool_calls': 1})
        responses = [io.BytesIO(json.dumps(value).encode()) for value in (cached, fresh, fresh)]
        config = {'url': 'http://localhost/generate-image', 'model': 'fixture',
                  'key': 'test-only', 'quality': 'medium'}
        with patch('image_asset_generator.image_config', return_value=config), \
                patch('image_asset_generator.urlopen', side_effect=responses) as request:
            for _ in range(2):
                with collect_usage(output, 'graphics', lambda **event: None,
                                   phase_ids=[p['id'] for p in self.script['phases']]):
                    build_stills(self.script, output, self.context, lambda *args: None)
        request_count = len(self.script['phases']) + 1
        self.assertEqual(request.call_count, request_count)
        stages = json.loads((output / 'token_usage.json').read_text())
        self.assertEqual(set(stages), {'graphics'})
        usage = stages['graphics']
        self.assertEqual(usage['requests'], request_count)
        self.assertEqual(usage['input_tokens'], 240)
        self.assertEqual(usage['cached_input_tokens'], 160)
        self.assertEqual(usage['fresh_input_tokens'], 80)
        self.assertEqual(usage['output_tokens'], 60)
        self.assertEqual(usage['total_tokens'], 300)
        self.assertEqual(usage['model_steps'], 2)
        self.assertEqual(usage['image_tool_calls'], 2)
        self.assertEqual(usage['unknown_requests'], 0)
        self.assertEqual(usage['shared']['requests'], 1)
        self.assertEqual(usage['shared']['input_tokens'], 0)
        for phase in self.script['phases']:
            row = usage['phases'][str(phase['id'])]
            self.assertEqual(row['requests'], 1)
            self.assertEqual(row['input_tokens'], 120)
            self.assertEqual(row['image_tool_calls'], 1)

    def test_joint_metadata_is_ignored_for_new_and_resumed_images(self):
        from image_asset_generator import ImageAssetGenerator
        payload = json.loads(png_response())
        legacy = {'joints': {'neck': [16, 12], 'shoulder_L': [10, 16]},
                  'image_size': [32, 32], 'preset_id': 'front_happy'}
        payload['character_metadata'] = payload['data'][0]['character_metadata'] = legacy
        generator = ImageAssetGenerator(self.root / 'metadata', configuration={
            'url': 'http://localhost/generate-image', 'model': 'fixture',
            'key': 'test-only', 'quality': 'medium'}, resume=True)
        with patch('image_asset_generator.urlopen', return_value=io.BytesIO(json.dumps(payload).encode())) as request:
            path, result = generator.generate('character', transparent=True, requested_size=[32, 32])
            metadata = json.loads(path.with_suffix('.json').read_text(encoding='utf-8'))
            self.assertNotIn('character_metadata', metadata)
            self.assertNotIn('character_metadata', result)
            self.assertEqual(path.read_bytes(), self.png)

            # Existing job caches stay usable without exposing obsolete rig metadata.
            metadata['character_metadata'] = legacy
            path.with_suffix('.json').write_text(json.dumps(metadata), encoding='utf-8')
            resumed_path, resumed = generator.generate('character', transparent=True, requested_size=[32, 32])
            self.assertEqual(resumed_path, path)
            self.assertTrue(resumed['resumed'])
            self.assertNotIn('character_metadata', resumed)
            self.assertEqual(request.call_count, 1)

    def test_modified_source_parts_require_new_job_instead_of_silently_switching_identity(self):
        (self.root / 'rig/head.png').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'đã thay đổi'):
            CharacterAssets(self.context, self.root / 'new-output')

    def test_existing_generated_file_is_not_used_or_modified(self):
        old = self.root / 'rig/GENERATED/old.png'
        old.parent.mkdir()
        old.write_bytes(self.png)
        self.script['assets'][0]['character_id'] = 'saved_happy'
        with patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())) as request:
            self.build(self.root / 'manual-selection')
        self.assertEqual(request.call_count, 3)
        self.assertEqual(list(old.parent.iterdir()), [old])
        self.assertEqual(old.read_bytes(), self.png)

    def test_morph_uses_each_selected_preset_and_phase_reference_follows_expression(self):
        excited = {slot: 'excited_' + slot + '.png' for slot in PARTS}
        source = self.root / 'rig'
        for filename in excited.values():
            (source / filename).write_bytes(self.png)
            self.context['character_library']['files'][filename] = hashlib.sha256(self.png).hexdigest()
        self.context['character_library']['presets']['presets']['front_excited'] = {
            'description': 'Phấn khích', 'view': 'front', 'parts': excited}
        self.script['phases'][1]['actions'] = [{
            'target': 'CLOUD', 'type': 'morph',
            'from': {'pose': 'đứng vui vẻ', 'preset_id': 'front_happy'},
            'to': {'pose': 'hào hứng giơ tay', 'preset_id': 'front_excited'},
            'start': 0, 'end': 2.25, 'easing': 'easeInOut', 'note': 'Xeko phấn khích.'}]
        output = self.root / 'pose-selection'
        output.mkdir()
        png = self.png
        calls = []

        class Generator:
            def generate(self, prompt, *, transparent, requested_size, reference_images, legacy_prompts=()):
                calls.append((prompt, [p.name for p in reference_images]))
                generated = output / f'generated_{len(calls)}.png'
                generated.write_bytes(png)
                return generated, {'size': [32, 32]}

        characters = CharacterAssets(self.context, output)
        characters.prepare(self.script, Generator(), lambda *args: None)
        self.assertEqual([p['description'] for p in image_specs(self.script)[0]['poses']],
                         ['đứng vui vẻ', 'hào hứng giơ tay'])
        self.assertEqual([names[0] for _, names in calls],
                         ['head.png', 'excited_head.png'])
        self.assertTrue(all(len(names) == 5 for _, names in calls))
        self.assertIn('front_excited: Phấn khích', calls[-1][0])
        first = characters.phase_references(self.script, self.script['phases'][0])
        second = characters.phase_references(self.script, self.script['phases'][1])
        self.assertTrue(first[0].is_file())
        self.assertTrue(second[0].is_file())
        self.assertNotEqual(first, second)

    def repeated_preset_script(self):
        presets = self.context['character_library']['presets']['presets']
        presets['front_wave_right'] = {**presets['front_happy'], 'description': 'Vẫy tay phải'}
        for phase, standing, waving in zip(self.script['phases'],
                ('Vui vẻ, hai tay co nhẹ.', 'Đứng mỉm cười, hai tay co.'),
                ('Vẫy tay phải, tay trái buông.', 'Vẫy tay phải chào, bàn chân giữ nguyên.')):
            phase['actions'] = [{
                'target': 'CLOUD', 'type': 'morph',
                'from': {'pose': standing, 'preset_id': 'front_happy'},
                'to': {'pose': waving, 'preset_id': 'front_wave_right'},
                'start': 0, 'end': phase['duration'], 'easing': 'linear', 'note': ''}]

    def test_animation_reuses_each_preset_across_phases_and_preserves_pose_ids(self):
        self.repeated_preset_script()
        original = copy.deepcopy(self.script)
        output = self.root / 'repeated-animation'
        output.mkdir()
        progress = []
        with patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())) as request:
            renderer = Renderer(self.script, output, None, None, style_context=self.context,
                                on_progress=lambda *args: progress.append(args)).prepare()
            Renderer(self.script, output, None, None, style_context=self.context).prepare()
        # The base pose and both descriptions of front_happy share one image;
        # the descriptions of front_wave_right share another, also after resuming.
        self.assertEqual(request.call_count, 2)
        self.assertEqual(progress[-1], ('images', 2, 2))
        self.assertEqual(self.script, original)
        metadata = json.loads((output / 'assets.meta.json').read_text())['assets']
        by_id = {row['id']: row for row in metadata}
        spec = image_specs(self.script)[0]
        self.assertEqual(set(by_id), {'CLOUD', *(p['id'] for p in spec['poses'])})
        self.assertEqual(len(list((output / 'assets/characters/poses').glob('*.png'))), 2)
        root = ET.fromstring(renderer.library)
        by_preset = {}
        for pose in [{'id': 'CLOUD', 'preset_id': 'front_happy'}, *spec['poses']]:
            row = by_id[pose['id']]
            expected = by_preset.setdefault(pose['preset_id'], row['file'])
            self.assertEqual(row['file'], expected)
            self.assertIsNotNone(root.find(f".//{{{NS}}}g[@id='{pose['id']}']/{{{NS}}}image"))
        self.assertNotEqual(by_preset['front_happy'], by_preset['front_wave_right'])

    def test_character_references_reuse_a_preset_described_differently_in_later_phases(self):
        from image_asset_generator import ImageAssetGenerator
        self.repeated_preset_script()
        output = self.root / 'repeated-references'
        characters = CharacterAssets(self.context, output)
        generator = ImageAssetGenerator(output / 'generated', configuration={
            'url': 'http://localhost/generate-image', 'model': 'fixture',
            'key': 'test-only', 'quality': 'medium'})
        progress = []
        with patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())) as request:
            characters.prepare(self.script, generator, lambda *args: progress.append(args))
        self.assertEqual(request.call_count, 2)
        self.assertEqual(progress[-1], ('images', 2, 2))
        first, second = [characters.phase_references(self.script, p) for p in self.script['phases']]
        self.assertEqual(len(first), 1)
        self.assertEqual(first, second)
        spec = image_specs(self.script)[0]
        for variant in spec['poses']:
            reference = characters.generated[('CLOUD', variant['description'])]
            if variant['preset_id'] == 'front_happy':
                self.assertEqual(reference, characters.generated[('CLOUD', spec['base_pose'])])
            else:
                self.assertEqual(reference[0], first[0])

    def test_legacy_poses_without_explicit_presets_are_not_merged_with_the_base(self):
        self.repeated_preset_script()
        for phase in self.script['phases']:
            for endpoint in ('from', 'to'):
                phase['actions'][0][endpoint].pop('preset_id')
        output = self.root / 'legacy-poses'
        output.mkdir()
        with patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(png_response())) as request:
            Renderer(self.script, output, None, None, style_context=self.context).prepare()
        self.assertEqual(request.call_count, 5)  # Base plus four unspecified poses.

    def test_legacy_description_uses_catalog_default_without_keyword_guessing(self):
        self.script['assets'][0].pop('preset_id')
        self.script['assets'][0]['description'] = 'Xeko đang buồn khóc, sau đó hào hứng.'
        catalog = self.context['character_library']['presets']
        catalog['presets']['calm'] = catalog['presets'].pop('front_happy')
        catalog['default_preset'] = 'calm'
        calls = []

        def respond(request, **kwargs):
            calls.append(json.loads(request.data))
            return io.BytesIO(png_response())

        output = self.root / 'legacy-default'
        output.mkdir()
        with patch('image_asset_generator.urlopen', side_effect=respond):
            Renderer(self.script, output, None, None, style_context=self.context).prepare()
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(calls[0]['reference_images']), 5)
        self.assertIn('Use preset calm: Vui vẻ', calls[0]['prompt'])

    def test_template_id_keeps_character_selection_after_display_name_changes(self):
        self.script['assets'][0].update(name='Tên mới', description='Nhân vật mẫu.', template_id='xeko')
        self.context['character_library']['presets']['character']['name'] = 'Tên mới'
        output = self.root / 'renamed-character'
        character = CharacterAssets(self.context, output)
        spec = image_specs(self.script)[0]
        self.assertEqual(spec['base_pose'], 'default')
        self.assertEqual([p.name for p in character.references(spec)],
                         [slot + '.png' for slot in PARTS])
