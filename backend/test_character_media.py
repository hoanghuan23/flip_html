"""Character kit lookup, snapshotting and quality gates."""
import io
import base64
import json
import tempfile
import unittest
import unicodedata
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from character_media import (REVIEW_CORRECTION, _actor_contract, _choose, _entries, _generate, _pending_motion_request, _pending_pose_request, _previous_revision, bind_script, load_media,
                             composition_for_phase, mentions, prepare_media, script_prompt)
from token_usage import collect_usage


def png(color):
    stream = io.BytesIO()
    image = Image.new('RGBA', (32, 32))
    image.paste(color, (4, 4, 28, 28))
    image.save(stream, format='PNG')
    return stream.getvalue()


def gif_bytes(colors=('red', 'blue'), durations=(100, 100)):
    stream = io.BytesIO()
    frames = [Image.open(io.BytesIO(png(color))).convert('RGBA') for color in colors]
    frames[0].save(stream, format='GIF', save_all=True, append_images=frames[1:],
                   duration=list(durations), disposal=2, transparency=0, loop=0, optimize=False)
    return stream.getvalue()


class CharacterMediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.style = 'character-cartoon'
        self.kit = 'a' * 32
        self.public = self.root / 'templates/character_kits' / self.kit / 'kit'
        self.public.mkdir(parents=True)
        (self.public.parent.parent / 'index.json').write_text(json.dumps({
            'characters': [{'id': self.kit, 'name': 'xeko', 'description': 'Cậu bé áo đỏ'}]}), encoding='utf-8')
        self.config = {'character': {'name': 'xeko'}, 'presets': {}, 'animations': {}}
        self.output = self.root / 'storage/previews' / ('b' * 32)
        self.output.mkdir(parents=True)
        self.context = {'id': self.style}

    def save(self):
        (self.public / 'character_presets.json').write_text(json.dumps(self.config), encoding='utf-8')

    def script(self, kind, description):
        return {'assets': [{'id': 'xeko', 'name': 'xeko', 'category': 'character',
                            'kit_id': self.kit, 'render_mode': 'png', 'animation_mode': 'kit_media'}],
                'phases': [{'id': 1, 'duration': 2, 'actions': [{'target': 'xeko', 'type': 'move',
                            'start': 0, 'end': 2}],
                            'character_media': [{'assetId': 'xeko', 'kind': kind,
                                                 'description': description, 'view': 'side_right',
                                                 'start': 0, 'end': 2}]}]}

    def test_legacy_composite_reuses_only_an_approved_image_with_matching_source(self):
        import copy
        import hashlib
        from backend.test_character_composition import static_fixture
        from character_composition import apply_plan, validate_plan
        from character_media import composition_for_cue
        source, plan = static_fixture()
        source['assets'][0]['kit_id'] = self.kit
        script = apply_plan(source, validate_plan(source, plan))
        original = self.public / 'source.png'
        original.write_bytes(png('white'))
        frame = self.public / 'group.png'
        frame.write_bytes(png('blue'))
        phase = script['phases'][0]
        cue = phase['character_media'][0]
        composition = composition_for_cue(script, phase, cue)
        composition['static_composite'] = {**composition['static_composite'],
            'source_sha256': hashlib.sha256(original.read_bytes()).hexdigest()}
        self.config['presets']['group'] = {'kind': 'image', 'status': 'review_passed',
            'view': cue['view'], 'description': cue['description'], 'image': frame.name,
            'composition': _actor_contract(composition)}
        self.save()

        def read_saved():
            return prepare_media(copy.deepcopy(script), self.context, self.output,
                templates=self.root / 'templates', request=lambda _: self.fail('No semantic selection needed'))

        with patch('character_media._generate') as api:
            rows, definitions = read_saved()
            self.assertEqual(len(rows), 1)
            cues = definitions['actor']['cues']
            self.assertEqual(cues['p1_0']['frames'], cues['p2_0']['frames'])
            script['phases'][1]['camera']['detail'] = 'Zoom xa hơn nữa.'
            read_saved()
            original.write_bytes(png('red'))
            with self.assertRaisesRegex(ValueError, 'tạo lại đồ họa'):
                read_saved()
            original.write_bytes(png('white'))
            script['assets'][2]['description'] = 'Võng có thiết kế khác.'
            with self.assertRaisesRegex(ValueError, 'tạo lại đồ họa'):
                read_saved()
            api.assert_not_called()

    def test_mention_binding_and_explicit_cue(self):
        script = self.script('motion', 'chạy sang phải')
        script['assets'][0].pop('kit_id')
        script['assets'][0].pop('animation_mode')
        bind_script(script, '@xeko chạy sang phải', self.style, self.root / 'templates')
        self.assertEqual(script['assets'][0]['kit_id'], self.kit)
        self.assertIn('character_media', script_prompt('@xeko chạy sang phải', self.style,
                                                      self.root / 'templates'))

    def test_mentions_and_media_can_reuse_a_kit_from_another_style(self):
        self.config['presets']['stand'] = {
            'kind': 'image', 'image': 'source.png', 'description': 'đứng nhìn phải',
            'view': 'side_right', 'status': 'review_passed'}
        (self.public / 'source.png').write_bytes(png('red'))
        self.save()
        for style in ('art-svg', 'nguoi-que', 'shared', 'new-custom-style'):
            with self.subTest(style=style):
                script = self.script('pose', 'đứng nhìn phải')
                bind_script(script, '@xeko đứng nhìn phải', style, self.root / 'templates')
                rows, definitions = prepare_media(script, {'id': style}, self.output,
                    templates=self.root / 'templates', request=lambda _: self.fail('Expected cached pose'))
                self.assertEqual(len(rows), 1)
                self.assertIn('xeko', definitions)
        self.assertFalse((self.root / 'templates/style_kits/art-svg').exists())

    def test_duplicate_names_across_legacy_styles_require_disambiguation(self):
        other = self.root / 'templates/style_kits/nguoi-que'
        other.mkdir(parents=True)
        (other / 'index.json').write_text(json.dumps({'characters': [
            {'id': 'c' * 32, 'name': 'xeko'}]}), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Có nhiều nhân vật'):
            mentions('@xeko chạy', 'shared', self.root / 'templates')

    def test_edit_can_add_a_named_character(self):
        script = self.script('pose', 'đứng nhìn phải')
        script['assets'] = []
        bind_script(script, 'Thêm @xeko đứng nhìn phải', self.style,
                    self.root / 'templates', add_missing=True)
        self.assertEqual(script['assets'][0]['id'], 'xeko')
        self.assertEqual(script['assets'][0]['kit_id'], self.kit)

    def test_vietnamese_multiword_mentions_bind_both_chasing_characters(self):
        bear_kit = 'c' * 32
        index = self.public.parent.parent / 'index.json'
        index.write_text(json.dumps({'characters': [
            {'id': self.kit, 'name': 'xeko'}, {'id': bear_kit, 'name': 'gấu nâu'},
        ]}), encoding='utf-8')
        text = ('cảnh nhân vật @xeko chạy trong rừng từ trái sang phải, '
                'cách phía sau 1 đoạn là một chú @gấu nâu đuổi theo')
        for content in (text, text.upper(), unicodedata.normalize('NFD', text)):
            with self.subTest(content=content):
                script = self.script('motion', 'chạy sang phải')
                script['assets'].append({'id': 'BEAR_01', 'name': 'Gấu nâu', 'category': 'character',
                                         'render_mode': 'code'})
                script['phases'][0]['character_media'].append({
                    'assetId': 'BEAR_01', 'kind': 'motion', 'description': 'chạy đuổi theo',
                    'view': 'side_right', 'start': 0, 'end': 2})
                prompt = script_prompt(content, self.style, self.root / 'templates')
                self.assertIn(bear_kit, prompt)
                self.assertIn(self.kit, prompt)
                bind_script(script, content, self.style, self.root / 'templates', strict=True)
                self.assertEqual(script['assets'][1]['kit_id'], bear_kit)
                self.assertEqual(script['assets'][1]['animation_mode'], 'kit_media')
                self.assertEqual(script['assets'][1]['render_mode'], 'png')

    def test_multiword_mentions_prefer_longest_name_and_keep_word_boundaries(self):
        index = self.public.parent.parent / 'index.json'
        index.write_text(json.dumps({'characters': [
            {'id': self.kit, 'name': 'gấu'}, {'id': 'c' * 32, 'name': 'gấu nâu'},
        ]}), encoding='utf-8')
        found = mentions('(@gấu nâu), rồi @gấu đứng lại; @gấu\tnâu chạy.',
                         self.style, self.root / 'templates')
        self.assertEqual({key: row['id'] for key, row in found.items()},
                         {'gau nau': 'c' * 32, 'gau': self.kit})
        self.assertEqual(mentions('mail@gấu và @@gấu', self.style, self.root / 'templates'), {})
        for text in ('@gấux', '@chưa_có', '@missing'):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, 'Không tìm thấy nhân vật'):
                mentions(text, self.style, self.root / 'templates')
        script = self.script('pose', 'đứng nhìn phải')
        script['assets'] = []
        script['phases'][0]['actions'][0]['target'] = 'gau_nau'
        script['phases'][0]['character_media'][0]['assetId'] = 'gau_nau'
        bind_script(script, '@gấu nâu đứng', self.style, self.root / 'templates', add_missing=True)
        self.assertEqual(script['assets'][0]['id'], 'gau_nau')

    def test_accented_mentions_still_reject_ambiguous_library_names(self):
        index = self.public.parent.parent / 'index.json'
        index.write_text(json.dumps({'characters': [
            {'id': self.kit, 'name': 'gấu nâu'}, {'id': 'c' * 32, 'name': 'GẤU NÂU'},
        ]}), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Có nhiều nhân vật'):
            mentions('@gấu nâu chạy', self.style, self.root / 'templates')

    def test_legacy_reviewed_frames_are_encoded_once_and_snapshotted_as_one_gif(self):
        folder = self.public / 'previews/animations' / ('c' * 32)
        folder.mkdir(parents=True)
        for i, color in enumerate(('red', 'blue')):
            (folder / f'{i}.png').write_bytes(png(color))
        self.config['animations']['c' * 32] = {
            'name': 'Chạy phải', 'kind': 'character-motion-v1', 'description': 'chạy sang phải',
            'view': 'side_right', 'status': 'review_passed', 'loop': True,
            'frames': [{'image': f'previews/animations/{"c" * 32}/{i}.png', 'durationMs': 100}
                       for i in range(2)]}
        self.save()
        script = self.script('motion', 'chạy sang phải')
        rows, definitions = prepare_media(script, self.context, self.output,
                                          request=lambda _: self.fail('Unexpected AI lookup'),
                                          templates=self.root / 'templates')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['role'], 'kit_media_gif')
        cue = definitions['xeko']['cues']['p1_0']
        self.assertEqual(cue['gif'], rows[0]['id'])
        self.assertEqual(cue['durations'], [100, 100])
        self.assertNotIn('frames', cue)
        self.assertFalse(list((self.output / 'assets/characters/media').glob('*.png')))
        self.assertTrue((self.output / 'character_media.json').is_file())

    def test_existing_gif_is_used_byte_for_byte_without_sprite_or_png_frames(self):
        from png_assets import embedded_assets
        raw = gif_bytes(durations=(80, 220))
        folder = self.public / 'previews'
        folder.mkdir()
        (folder / 'existing.gif').write_bytes(raw)
        self.config['animations']['run'] = {
            'description': 'chạy sang phải', 'view': 'side_right', 'status': 'review_passed',
            'loop': True, 'gif': 'previews/existing.gif', 'frames': []}
        self.save()
        script = self.script('motion', 'chạy sang phải')
        with patch('character_media._generate', side_effect=AssertionError('No generation')):
            rows, media = prepare_media(script, self.context, self.output,
                templates=self.root / 'templates', request=lambda _: self.fail('Unexpected AI lookup'))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((self.output / row['file']).read_bytes(), raw)
        self.assertEqual(media['xeko']['cues']['p1_0']['durations'], [80, 220])
        self.assertEqual(load_media(self.output, script, rows), media)
        encoded = embedded_assets(self.output, rows)[row['id']]
        self.assertEqual(encoded, 'data:image/gif;base64,' + base64.b64encode(raw).decode())
        (self.output / row['file']).write_bytes(gif_bytes())
        with self.assertRaisesRegex(ValueError, 'đã thay đổi'):
            load_media(self.output, script, rows)
        with self.assertRaisesRegex(ValueError, 'đã thay đổi'):
            embedded_assets(self.output, rows)

    def test_adjacent_pose_receives_last_gif_frame_as_continuity_reference(self):
        from character_media import _continuity_reference
        import hashlib
        raw = gif_bytes()
        path = self.output / 'motion.gif'
        path.write_bytes(raw)
        reference = _continuity_reference(self.output, {
            'path': str(path), 'sha256': hashlib.sha256(raw).hexdigest()})
        with Image.open(path) as gif, Image.open(reference['path']) as still:
            gif.seek(gif.n_frames - 1)
            self.assertEqual(still.convert('RGBA').tobytes(), gif.convert('RGBA').tobytes())
        self.assertEqual(reference['sha256'], hashlib.sha256(Path(reference['path']).read_bytes()).hexdigest())
        self.assertFalse(list((self.output / 'assets').rglob('*.png')))

    def test_loading_media_restores_cue_ids_for_each_phase_prompt(self):
        from copy import deepcopy
        from motion_canvas_motion import scene_prompt
        folder = self.public / 'previews'
        folder.mkdir()
        (folder / 'run.png').write_bytes(png('red'))
        self.config['animations']['run'] = {
            'description': 'chạy sang phải', 'view': 'side_right',
            'status': 'review_passed', 'loop': True,
            'frames': [{'image': 'previews/run.png', 'durationMs': 100}]}
        self.save()
        script = self.script('motion', 'chạy sang phải')
        script['phases'][0]['actions'][0].update(
            **{'from': {'x': 0}, 'to': {'x': 100}, 'motion': 'rigid'})
        second = deepcopy(script['phases'][0])
        second['id'] = 2
        script['phases'].append(second)
        # PNGAssetLibrary prepares a copy; persisted/resumed scripts have no IDs.
        rows, expected = prepare_media(deepcopy(script), self.context, self.output,
            templates=self.root / 'templates', request=lambda _: self.fail('Unexpected AI lookup'))
        loaded = load_media(self.output, script, rows)
        self.assertEqual(loaded, expected)
        context = {**self.context, 'skill': '', 'references': {}, 'preset': {}}
        for index, phase in enumerate(script['phases'], 1):
            cue_id = f'p{index}_0'
            self.assertEqual(phase['character_media'][0]['media_id'], cue_id)
            prompt = scene_prompt(script, index, context, None, rows, loaded)
            section = prompt.split('AVAILABLE CHARACTER MEDIA:\n', 1)[1].split(
                '\nScreenplay positions', 1)[0]
            self.assertEqual(set(json.loads(section)['xeko']['cues']), {cue_id})
        expected['xeko']['cues'].pop('p2_0')
        (self.output / 'character_media.json').write_text(json.dumps(expected))
        with self.assertRaisesRegex(ValueError, 'không khớp media cue p2_0'):
            load_media(self.output, script, rows)

    def test_needs_revision_blocks_reuse(self):
        self.config['presets']['custom_test'] = {'kind': 'image', 'description': 'đứng nhìn phải',
            'view': 'side_right', 'status': 'needs_revision', 'image': 'previews/test.png'}
        self.save()
        with patch('character_media._generate', return_value={
                'status': 'needs_revision', 'review': {'summary': 'Vẫn cần sửa.'}}) as generate:
            with self.assertRaisesRegex(ValueError, 'cần chỉnh sửa.*Vẫn cần sửa'):
                prepare_media(self.script('pose', 'đứng nhìn phải'), self.context, self.output,
                              request=lambda _: self.fail('Unexpected AI lookup'),
                              templates=self.root / 'templates')
        self.assertEqual(generate.call_count, 2, 'One correction attempt must still pass review.')

    def test_three_running_phases_reuse_standalone_or_composed_motion(self):
        from copy import deepcopy
        folder = self.public / 'previews'
        folder.mkdir()
        for i, color in enumerate(('red', 'blue')):
            (folder / f'{i}.png').write_bytes(png(color))
        script = self.script('motion', 'Xeko chạy liên tục sang phải')
        script['assets'].append({'id': 'BG_FOREST', 'name': 'Rừng',
                                 'category': 'background', 'description': 'Rừng có mặt đất.'})
        phase = script['phases'][0]
        phase['initial_state'] = 'Xeko trên BG_FOREST.'
        cue = phase['character_media'][0]
        cue.update(interactions=[{'assetId': 'BG_FOREST', 'owner': 'scene', 'relation': 'support',
                                  'start': 0, 'end': 1}],
                   continuity={'start': 'standing', 'end': 'standing', 'instruction': 'Chạy trên đất.'})
        for i, text in enumerate(('Tiếp tục chạy sang phải.', 'Vẫn chạy khi cảnh dừng.'), 2):
            following = deepcopy(phase)
            following['id'] = i
            following['character_media'][0]['description'] = text
            following['character_media'][0]['continuity']['instruction'] = text
            script['phases'].append(following)
        from character_media import composition_for_cue
        for composed in (False, True):
            with self.subTest(composed=composed):
                motion = {'name': 'Chạy sang phải', 'description': 'Chu kỳ Xeko chạy sang phải, áo đỏ, túi tím.',
                          'view': 'side_right', 'status': 'review_passed', 'loop': True,
                          'frames': [{'image': f'previews/{i}.png', 'durationMs': 100} for i in range(2)]}
                if composed:
                    motion['composition'] = composition_for_cue(script, phase, cue)
                    motion['composition']['continuity']['instruction'] = 'Nhịp chạy tự nhiên.'
                self.config['animations']['run'] = motion
                self.save()
                prompts = []

                def choose(prompt):
                    prompts.append(prompt)
                    self.assertEqual(json.loads(prompt.split('\nCANDIDATES: ')[1])[0]['id'], 'run')
                    return '{"id": "run"}'

                with patch('character_media._generate') as generate:
                    rows, definitions = prepare_media(script, self.context, self.output,
                        templates=self.root / 'templates', request=choose)
                generate.assert_not_called()
                self.assertEqual(len(prompts), 3)
                self.assertEqual(len(rows), 1)
                cues = list(definitions['xeko']['cues'].values())
                self.assertEqual(len(cues), 3)
                self.assertTrue(all(item['gif'] == cues[0]['gif'] for item in cues))
                self.assertEqual(cues[2]['composition']['continuity']['instruction'], 'Vẫn chạy khi cảnh dừng.')

    def test_reuse_keeps_props_handoffs_posture_and_support_geometry_distinct(self):
        from copy import deepcopy
        base = {'version': 2, 'included_assets': [{'id': 'PHONE', 'description': 'Điện thoại đen'}],
                'external_assets': [{'id': 'CHAIR', 'category': 'prop'}],
                'interactions': [{'assetId': 'PHONE', 'owner': 'actor', 'relation': 'held', 'start': 0, 'end': 1},
                                 {'assetId': 'CHAIR', 'owner': 'scene', 'relation': 'support', 'start': 0, 'end': 1}],
                'continuity': {'start': 'sitting', 'end': 'sitting', 'instruction': 'Giữ điện thoại.'},
                'support_references': [{'assetId': 'CHAIR', 'sha256': 'original'}]}
        cue = {'kind': 'motion', 'view': 'side_right', 'description': 'bấm điện thoại', 'composition': base}
        entry = {'id': 'tap', **cue, 'status': 'review_passed'}
        for change in ('prop', 'handoff', 'posture', 'support', 'legacy'):
            with self.subTest(change=change):
                other = deepcopy(entry)
                comp = other['composition']
                if change == 'prop':
                    comp['included_assets'][0]['description'] = 'Điện thoại đỏ'
                elif change == 'handoff':
                    comp['interactions'][0]['start'] = .5
                elif change == 'posture':
                    comp['continuity']['start'] = 'standing'
                elif change == 'support':
                    comp['support_references'][0]['sha256'] = 'changed'
                else:
                    other.pop('composition')
                self.assertIsNone(_choose(cue, [other], lambda _: self.fail('Incompatible actor contract')))
        changed = deepcopy(entry)
        changed['composition']['continuity']['instruction'] = 'Chuyển điện thoại sang tay kia.'
        prompts = []
        self.assertIsNone(_choose(cue, [changed], lambda prompt: prompts.append(prompt) or '{"id": null}'))
        self.assertIn('Chuyển điện thoại sang tay kia.', prompts[0])

    def test_running_motion_ignores_scene_ground_and_independent_car(self):
        composition = {'version': 2, 'included_assets': [],
                       'external_assets': [{'id': 'BG_01', 'category': 'background'},
                                           {'id': 'CAR_01', 'category': 'object'}],
                       'interactions': [
                           {'assetId': 'BG_01', 'owner': 'scene', 'relation': 'support', 'start': 0, 'end': 1},
                           {'assetId': 'CAR_01', 'owner': 'scene', 'relation': 'independent', 'start': 0, 'end': 1}],
                       'continuity': {'start': 'standing', 'end': 'standing'},
                       'support_references': [{'assetId': 'BG_01', 'sha256': 'road'}]}
        self.assertIsNone(_actor_contract(composition))
        cue = {'kind': 'motion', 'description': 'chạy sang phải', 'view': 'side_right',
               'composition': {'version': 2, 'included_assets': [], 'external_assets': [],
                               'interactions': [], 'continuity': {'start': 'standing', 'end': 'standing'}}}
        entry = {'id': 'run', 'kind': 'motion', 'description': 'chu kỳ chạy sang phải',
                 'view': 'side_right', 'status': 'review_passed', 'composition': composition}
        self.assertEqual(_choose(cue, [entry], lambda _: '{"id": "run"}')['id'], 'run')
        entry['description'] = cue['description']
        self.assertEqual(_choose(cue, [entry], lambda _: self.fail('Exact action should reuse'))['id'], 'run')

    def test_motion_component_frames_are_not_standalone_pose_candidates(self):
        config = {'presets': {'frame': {'kind': 'image'}, 'still': {'kind': 'image'}},
                  'animations': {'run': {'frames': [{'presetId': 'frame'}]}}}
        self.assertEqual([row['id'] for row in _entries(config)], ['still', 'run'])

    def test_lock_rechecks_new_synonymous_outputs_before_generation(self):
        (self.public / 'previews').mkdir()
        (self.public / 'previews/run.png').write_bytes(png('red'))
        self.config['animations']['run'] = {
            'description': 'chạy tự nhiên sang phải', 'view': 'side_right',
            'status': 'review_passed', 'loop': True, 'frames': [{'image': 'previews/run.png'}]}
        self.save()
        cue = {'kind': 'motion', 'description': 'tiếp tục chạy sang phải', 'view': 'side_right'}
        with patch('character_media._generate_locked') as generate:
            selected = _generate(self.style, self.kit, cue, self.root / 'storage',
                self.root / 'templates', lambda _: None, request=lambda _: '{"id": "run"}', known_config={})
        generate.assert_not_called()
        self.assertEqual(selected['id'], 'run')

    def test_v2_motion_retries_failed_review_once_and_preserves_the_gate(self):
        self.save()
        frames = self.public / 'previews'
        frames.mkdir()
        for i, color in enumerate(('red', 'blue')):
            (frames / f'{i}.png').write_bytes(png(color))
        failure = {'status': 'needs_revision', 'review': {
            'passed': False, 'summary': 'Frame 4 must hold PHONE at t=0.5.',
            'issues': [{'target': '4', 'severity': 'error', 'detail': 'Missing PHONE.'}]}}
        for repaired in (True, False):
            with self.subTest(repaired=repaired):
                script = self.script('motion', 'ngồi rồi nhìn điện thoại')
                script['assets'].append({'id': 'PHONE', 'name': 'Điện thoại',
                                         'category': 'prop', 'description': 'Điện thoại đen.'})
                cue = script['phases'][0]['character_media'][0]
                cue['interactions'] = [
                    {'assetId': 'PHONE', 'owner': 'hidden', 'relation': 'stored', 'start': 0, 'end': .5},
                    {'assetId': 'PHONE', 'owner': 'actor', 'relation': 'held', 'start': .5, 'end': 1}]
                cue['continuity'] = {'start': 'standing', 'end': 'sitting', 'instruction': 'Ngồi xuống.'}
                accepted = {'id': 'c' * 32, 'kind': 'motion', 'status': 'review_passed',
                    'view': cue['view'], 'description': cue['description'], 'loop': False,
                    'frames': [{'image': f'previews/{i}.png', 'durationMs': 100} for i in range(2)]}
                with patch('character_media._generate', side_effect=[failure, accepted if repaired else failure]) as api:
                    if repaired:
                        _, definitions = prepare_media(script, self.context, self.output,
                            templates=self.root / 'templates')
                        self.assertEqual(len(definitions['xeko']['cues']['p1_0']['durations']), 2)
                    else:
                        with self.assertRaisesRegex(ValueError, 'Phase 1:.*Frame 4 must hold PHONE'):
                            prepare_media(script, self.context, self.output, templates=self.root / 'templates')
                    self.assertEqual(api.call_count, 2)
                    original, retry = [call.args[2] for call in api.call_args_list]
                    self.assertNotIn('revision_notes', original)
                    self.assertEqual(retry['composition'], original['composition'])
                    self.assertEqual(retry['description'], original['description'])
                    notes = json.loads(retry['revision_notes'])
                    self.assertEqual(notes['visual_review'], failure['review'])

    def test_revision_feedback_matches_latest_request_and_scene_without_recursive_history(self):
        text = 'Tạo GIF hành động: gãi đầu rồi bấm nhiều lần. Góc nhìn: side_right'
        composition = {'version': 1, 'external_assets': [{'id': 'PHONE'}]}
        report = {'request': text, 'visual_review': {'passed': False, 'summary': 'Thiếu pha rút ngón.'},
                  'cycle_checks': [{'detail': 'Khung cuối bị cắt.'}]}
        failed = {'status': 'needs_revision', 'createdAt': '2026-12-14T01:00:00+00:00',
                  'composition': composition, 'report': report}
        entries = [failed,
                   {**failed, 'createdAt': '2026-12-14T02:00:00+00:00', 'report': {
                       **report, 'request': text + REVIEW_CORRECTION + 'OLD_FEEDBACK',
                       'visual_review': {'summary': 'Vẫn thiếu khoảng cách ở ngón tay.'}}},
                   {**failed, 'createdAt': '2026-12-14T03:00:00+00:00', 'composition': None},
                   {**failed, 'createdAt': '2026-12-14T04:00:00+00:00', 'report': {
                       **report, 'request': text.replace('side_right', 'front')}},
                   {**failed, 'createdAt': '2026-12-14T05:00:00+00:00', 'status': 'review_passed'}]
        for i, entry in enumerate(entries):
            folder = self.root / '_internal/chat' / str(i)
            folder.mkdir(parents=True)
            (folder / 'result.json').write_text(json.dumps(entry), encoding='utf-8')
        notes = _previous_revision(self.root, text, composition)
        self.assertIn('Vẫn thiếu khoảng cách ở ngón tay.', notes)
        self.assertIn('Khung cuối bị cắt.', notes)
        self.assertNotIn('OLD_FEEDBACK', notes)
        self.assertNotIn('Thiếu pha rút ngón.', notes)
        self.assertEqual(_previous_revision(self.root, 'Hành động khác', composition), '')
        self.assertEqual(_previous_revision(self.root, text, {'external_assets': []}), '')

    def test_interrupted_pose_reuses_layout_only_for_same_request(self):
        saved = {'id': 'a' * 32, 'createdAt': '2026-12-14T01:00:00+00:00',
                 'text': 'Ngồi đặt hai tay lên bàn.', 'prepareSupportPose': True,
                 'sceneReferences': [{'assetId': 'DESK', 'sha256': 'original'}]}
        turn = self.root / '_internal/chat' / saved['id']
        turn.mkdir(parents=True)
        (turn / 'request.json').write_text(json.dumps(saved), encoding='utf-8')
        (turn / 'plan.json').write_text('{}', encoding='utf-8')
        (turn / 'support_pose_layout.png').write_bytes(png('blue'))
        request = {**saved, 'id': 'b' * 32, 'createdAt': '2026-12-14T02:00:00+00:00'}
        self.assertEqual(_pending_pose_request(self.root, request), saved)
        modified = {**request, 'sceneReferences': [{'assetId': 'DESK', 'sha256': 'changed'}]}
        self.assertEqual(_pending_pose_request(self.root, modified), modified)
        (turn / 'result.json').write_text('{}', encoding='utf-8')
        self.assertEqual(_pending_pose_request(self.root, request), request)

    def test_pose_retries_review_once_and_still_blocks_unrepaired_output(self):
        self.save()
        (self.public / 'previews').mkdir()
        (self.public / 'previews/repaired.png').write_bytes(png('blue'))
        failure = {'status': 'needs_revision', 'review': {
            'passed': False, 'summary': 'Miệng còn há lớn.',
            'issues': [{'target': 'face', 'severity': 'error', 'detail': 'Miệng còn há lớn.'}]}}
        for repaired in (True, False):
            with self.subTest(repaired=repaired):
                script = self.script('pose', 'nằm ngửa thư giãn')
                accepted = {'id': 'repaired', 'kind': 'pose', 'status': 'review_passed',
                    'view': 'side_right', 'description': 'nằm ngửa thư giãn', 'image': 'previews/repaired.png'}
                with patch('character_media._generate', side_effect=[failure, accepted if repaired else failure]) as api:
                    if repaired:
                        rows, _ = prepare_media(script, self.context, self.output,
                                                templates=self.root / 'templates')
                        self.assertEqual((self.output / rows[0]['file']).read_bytes(), png('blue'))
                    else:
                        with self.assertRaisesRegex(ValueError, 'Phase 1:.*Miệng còn há lớn'):
                            prepare_media(script, self.context, self.output, templates=self.root / 'templates')
                    self.assertEqual(api.call_count, 2)
                    retry = api.call_args_list[1].args[2]
                    self.assertEqual(retry['description'], 'nằm ngửa thư giãn')
                    self.assertEqual(json.loads(retry['revision_notes'])['visual_review'], failure['review'])

    def test_failed_pose_is_attached_to_correction_and_approved_result_is_reused(self):
        from backend.character_kit_studio import CharacterKitStudio
        from backend.test_character_kit_studio import DirectPoseService
        from backend.character_kit.chat import run_chat
        from backend.character_kit.test_chat import new_plan
        from backend.character_kit.test_pipeline import fixture_image
        templates, storage = self.root / 'templates', self.root / 'storage'
        manager = CharacterKitStudio(templates, storage=storage)
        try:
            reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
        finally:
            manager.close()
        cue = {'kind': 'pose', 'description': 'nằm ngửa thư giãn', 'view': 'side_right'}
        services, requests = [], []

        def offline(root, request, **kwargs):
            service = DirectPoseService(root)
            view = request['text'].split(REVIEW_CORRECTION, 1)[0].rsplit(': ', 1)[1]
            service.plan = new_plan(description=cue['description'], view=view,
                                    pose_instruction='Nằm ngang, mắt dịu, miệng khép.')
            service.review = {'passed': bool(services), 'summary': 'Đạt.' if services else 'Miệng còn há lớn.',
                              'issues': [] if services else [
                                  {'target': 'face', 'severity': 'error', 'detail': 'Miệng còn há lớn.'}]}
            services.append(service)
            requests.append(dict(request))
            return run_chat(root, request, **kwargs, service_factory=lambda *a, **k: service,
                            reference_only=True)

        with patch('backend.character_kit_studio.run_direct_chat', side_effect=offline) as generate:
            first = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
            self.assertEqual(first['status'], 'needs_revision')
            unrelated = _generate(self.style, reference['id'], {**cue, 'view': 'front'},
                                  storage, templates, lambda _: None)
            self.assertEqual(unrelated['status'], 'review_passed')
            self.assertIsNone(requests[1]['basePresetId'])
            self.assertTrue(requests[1]['sourceOnly'])
            second = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
            self.assertEqual(second['status'], 'review_passed')
            reused = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
            self.assertEqual(reused['id'], second['id'])
            self.assertEqual(generate.call_count, 3)
        self.assertEqual(requests[2]['basePresetId'], first['id'])
        self.assertFalse(requests[2]['sourceOnly'])
        self.assertIn('Miệng còn há lớn.', requests[2]['text'])
        original = services[0].requests['chat_review'][1][1].read_bytes()
        for label in ('chat_plan', 'chat_pose', 'chat_review'):
            prompt, refs = services[2].requests[label]
            selected = next(path for path in refs if path.name == 'selected_reference.png')
            self.assertEqual(selected.read_bytes(), original)
            if label == 'chat_review':
                self.assertNotIn('Miệng còn há lớn.', prompt)
            else:
                self.assertIn('Miệng còn há lớn.', prompt)
        # The failed preset remains a draft; only the new reviewed result is usable.
        self.assertEqual(first['status'], 'needs_revision')
        self.assertEqual(services[0].requests['chat_review'][1][1].read_bytes(), original)

    def test_pending_sheet_resumes_only_matching_request_and_reference_pixels(self):
        from backend.character_kit.prompts import composition_prompt
        import hashlib
        turn = self.root / '_internal/chat' / ('c' * 32)
        (turn / 'prompts').mkdir(parents=True)
        composition = {'version': 2, 'external_assets': [], 'included_assets': [{'id': 'PHONE'}]}
        reference = png('red')
        request = {'id': 'd' * 32, 'text': 'Tạo GIF bấm điện thoại', 'createdAt': '2026-12-14',
                   'composition': composition, 'sceneReferences': [{'sha256': hashlib.sha256(reference).hexdigest()}]}
        (turn / 'context.json').write_text(json.dumps({'request': request['text']}))
        (turn / 'plan.json').write_text(json.dumps({'pose_set': [{'name': 'Pha 1'}, {'name': 'Pha 2'}]}))
        (turn / 'motion_sheet.png').write_bytes(png('blue'))
        (turn / 'scene_reference_0.png').write_bytes(reference)
        (turn / 'prompts/chat_cycle_sheet.txt').write_text(composition_prompt(composition))
        self.assertEqual(_pending_motion_request(self.root, request)['id'], 'c' * 32)
        self.assertEqual(_pending_motion_request(self.root, {**request, 'text': 'Hành động khác'})['id'], 'd' * 32)
        self.assertEqual(_pending_motion_request(self.root, {**request, 'composition': {}})['id'], 'd' * 32)
        (turn / 'scene_reference_0.png').write_bytes(png('green'))
        self.assertEqual(_pending_motion_request(self.root, request)['id'], 'd' * 32)
        (turn / 'scene_reference_0.png').write_bytes(reference)
        (turn / 'request.json').write_text(json.dumps({**request, 'id': 'c' * 32}))
        self.assertEqual(_pending_motion_request(self.root, request)['id'], 'c' * 32)
        (turn / 'result.json').write_text('{"status":"needs_revision"}')
        self.assertEqual(_pending_motion_request(self.root, request)['id'], 'd' * 32)

    def test_failed_generation_replans_with_review_feedback_then_reuses_approved_output(self):
        from backend.character_kit_studio import CharacterKitStudio
        from backend.test_character_kit_studio import DirectCycleService
        from backend.character_kit.chat import run_chat
        from backend.character_kit.test_chat import motion_plan
        from backend.character_kit.test_pipeline import fixture_image
        templates, storage = self.root / 'templates', self.root / 'storage'
        manager = CharacterKitStudio(templates, storage=storage)
        try:
            reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
        finally:
            manager.close()
        cue = {'kind': 'motion', 'description': 'gãi đầu rồi bấm màn hình nhiều lần',
               'view': 'side_right', 'composition': {'version': 1, 'external_assets': [{'id': 'PHONE'}]}}
        services = []

        def offline(root, request, **kwargs):
            service = DirectCycleService(root)
            service.plan = motion_plan('Gãi đầu rồi bấm', ['Chuẩn bị', 'Nâng tay', 'Gãi đầu',
                'Hạ tay', 'Chạm màn hình', 'Rút ngón, cách màn hình', 'Chạm lần nữa'])
            service.plan.update(description=cue['description'], view=cue['view'])
            service.review = {'passed': bool(services), 'issues': [] if services else [{
                'target': 'frame 5→6', 'severity': 'error', 'detail': 'Thiếu pha rút ngón.'}],
                'summary': 'Đạt.' if services else 'Thiếu pha rút ngón.'}
            services.append(service)
            return run_chat(root, request, **kwargs, service_factory=lambda *a, **k: service,
                            reference_only=True)

        with patch('backend.character_kit_studio.run_direct_chat', side_effect=offline) as generate:
            first = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
            self.assertEqual(first['status'], 'needs_revision')
            second = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
            self.assertEqual(second['status'], 'review_passed')
            reused = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
            self.assertEqual(reused['id'], second['id'])
            self.assertEqual(generate.call_count, 2)
        for label in ('chat_plan', 'chat_cycle_sheet'):
            prompt = services[1].requests[label][0]
            request_text = (json.loads(prompt.split('\nCONTEXT:\n')[1])['request']
                            if label == 'chat_plan' else prompt)
            self.assertIn(REVIEW_CORRECTION, request_text)
            self.assertIn('Thiếu pha rút ngón.', prompt)
            self.assertNotIn(REVIEW_CORRECTION, services[0].requests[label][0])
        retry_review, _ = services[1].requests['chat_set_review']
        self.assertNotIn(REVIEW_CORRECTION, retry_review)
        self.assertNotIn('Thiếu pha rút ngón.', retry_review)

    def test_interrupted_packed_sheet_is_published_without_another_image_call(self):
        from PIL import ImageDraw
        from backend.character_kit_studio import CharacterKitStudio
        from backend.test_character_kit_studio import DirectCycleService
        from backend.character_kit.chat import run_chat
        from backend.character_kit.pipeline import png_bytes
        from backend.character_kit.test_chat import motion_plan
        from backend.character_kit.test_pipeline import fixture_image
        templates, storage = self.root / 'templates', self.root / 'storage'
        manager = CharacterKitStudio(templates, storage=storage)
        try:
            reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
        finally:
            manager.close()
        services = []
        cue = {'kind': 'motion', 'description': 'Ngồi gãi đầu và bấm điện thoại', 'view': 'side_right',
               'composition': {'version': 2, 'external_assets': [], 'included_assets': [{'id': 'PHONE'}]}}
        def offline(root, request, **kwargs):
            service = DirectCycleService(root)
            service.plan = motion_plan(cue['description'], [f'Pha {i + 1}' for i in range(8)])
            service.plan.update(description=cue['description'], view=cue['view'])
            service.image = lambda *a, **k: self.fail('Saved sheet must not call image generation')
            services.append(service)
            return run_chat(root, request, **kwargs, service_factory=lambda *a, **k: service, reference_only=True)
        def interrupted(root, request, turn, *args):
            sheet = Image.new('RGBA', (2304, 3072))
            draw = ImageDraw.Draw(sheet)
            for i in range(8):
                x, y = 650 + i % 3 * 344, i // 3 * 1024
                draw.rectangle((x, y + 200, x + 280, y + 800), fill=(i * 30, 80, 100, 255))
            (turn / 'motion_sheet.png').write_bytes(png_bytes(sheet))
            raise ValueError('Fixture interruption before slicing')
        with patch('backend.character_kit_studio.run_direct_chat', side_effect=offline):
            with patch('backend.character_kit.chat.create_motion_sequence', side_effect=interrupted):
                with self.assertRaisesRegex(ValueError, 'Fixture interruption'):
                    _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
            result = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
        self.assertEqual(result['status'], 'review_passed')
        self.assertEqual(result['frameCount'], 8)
        self.assertTrue(result['sourceGrid']['recoveredGutters'])
        self.assertEqual([label for label, _ in services[1].calls], ['chat_set_review'])
        turns = list((storage / 'character_kit_requests' / reference.get('folder', reference['id']) / 'kit/_internal/chat').glob('*'))
        self.assertEqual(len(turns), 1, 'Resume should preserve the original turn and its caches')

    def test_scene_ownership_excludes_other_phases_and_invalidates_legacy_pixels(self):
        script = self.script('pose', 'ngồi trên giường')
        script['assets'].extend([
            {'id': 'BG_BEDROOM', 'name': 'Phòng ngủ', 'category': 'background',
             'description': 'Phòng ngủ gồm giường và nệm.'},
            {'id': 'BG_ROAD', 'name': 'Ngã tư', 'category': 'background',
             'description': 'Mặt đường và đảo an toàn.'},
            {'id': 'PHONE', 'name': 'Điện thoại', 'category': 'prop', 'description': 'Điện thoại riêng.'}])
        phase = script['phases'][0]
        phase['initial_state'] = 'BG_BEDROOM phủ khung. PHONE ở trong tay xeko.'
        composition = composition_for_phase(script, phase)
        self.assertEqual([row['id'] for row in composition['external_assets']], ['BG_BEDROOM', 'PHONE'])
        (self.public / 'previews').mkdir()
        (self.public / 'previews/old.png').write_bytes(png('red'))
        self.config['presets']['old'] = {'kind': 'image', 'description': 'ngồi trên giường',
            'view': 'side_right', 'status': 'review_passed', 'image': 'previews/old.png'}
        self.save()

        def generate(*args, **kwargs):
            self.assertEqual(args[2]['composition'], composition)
            (self.public / 'previews/new.png').write_bytes(png('blue'))
            entry = {**self.config['presets']['old'], 'image': 'previews/new.png', 'composition': composition}
            self.config['presets']['new'] = entry
            self.save()
            return {'id': 'new', **entry, 'kind': 'pose'}

        with patch('character_media._generate', side_effect=generate) as generated:
            rows, definitions = prepare_media(script, self.context, self.output,
                request=lambda _: self.fail('Legacy pixels must not be selected'), templates=self.root / 'templates')
        self.assertEqual(generated.call_count, 1)
        self.assertNotIn('composition', phase['character_media'][0])
        self.assertEqual(definitions['xeko']['cues']['p1_0']['composition'], composition)
        self.assertEqual((self.output / rows[0]['file']).read_bytes(), png('blue'))
        with patch('character_media._generate') as generated:
            prepare_media(script, self.context, self.output,
                request=lambda _: self.fail('Exact composed pose should be reused'), templates=self.root / 'templates')
        generated.assert_not_called()

    def test_generation_failure_identifies_phase_and_review_reason(self):
        self.save()
        with patch('character_media._generate', return_value={
                'status': 'needs_revision', 'review': {'summary': 'Chuyển tiếp đầu bị nhảy.'}}):
            with self.assertRaisesRegex(ValueError, 'Phase 1:.*Chuyển tiếp đầu bị nhảy'):
                prepare_media(self.script('motion', 'quay đầu'), self.context, self.output,
                              templates=self.root / 'templates')

        with patch('character_media._generate', return_value={
                'status': 'needs_revision', 'review': {'passed': True, 'summary': 'Chuyển động đạt.',
                'technical_issues': [{'detail': 'Khung 1 bị cắt cụt.'}]}}):
            with self.assertRaisesRegex(ValueError, 'Phase 1:.*Khung 1 bị cắt cụt'):
                prepare_media(self.script('motion', 'quay đầu'), self.context, self.output,
                              templates=self.root / 'templates')

    def test_external_layer_regeneration_preserves_approved_motion_as_reference(self):
        script = self.script('motion', 'nằm ngửa rồi ngồi dậy')
        script['assets'].append({'id': 'BG_BEDROOM', 'category': 'background',
                                 'description': 'Giường và nệm.'})
        self.config['animations']['old_motion'] = {
            'description': 'nằm ngửa rồi ngồi dậy', 'view': 'side_right', 'status': 'review_passed',
            'sprite': 'previews/old.png'}
        self.save()
        (self.public / 'previews').mkdir()
        (self.public / 'previews/old.png').write_bytes(png('red'))
        (self.public / 'previews/new.png').write_bytes(png('blue'))

        def generate(*args, **kwargs):
            self.assertEqual(args[2]['motionReferenceId'], 'old_motion')
            return {'id': 'new_motion', 'kind': 'motion', 'description': 'nằm ngửa rồi ngồi dậy',
                    'status': 'review_passed', 'frames': [{'image': 'previews/new.png'}]}

        with patch('character_media._generate', side_effect=generate) as generated:
            prepare_media(script, self.context, self.output, templates=self.root / 'templates',
                          request=lambda _: self.fail('Exact reference needs no AI lookup'))
        self.assertEqual(generated.call_count, 1)

    def test_missing_pose_is_generated_and_added(self):
        self.save()
        script = self.script('pose', 'đứng nhìn phải')
        def generate(*args, **kwargs):
            (self.public / 'previews').mkdir()
            (self.public / 'previews/new.png').write_bytes(png('green'))
            self.config['presets']['custom_new'] = {'kind': 'image', 'description': 'đứng nhìn phải',
                'view': 'side_right', 'status': 'review_passed', 'image': 'previews/new.png'}
            self.save()
            return {'id': 'custom_new', **self.config['presets']['custom_new'], 'kind': 'pose'}
        with patch('character_media._generate', side_effect=generate) as mocked:
            rows, _ = prepare_media(script, self.context, self.output,
                                    templates=self.root / 'templates')
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(script['phases'][0]['character_media'][0]['media_id'], 'p1_0')

    def test_missing_saved_pixels_are_treated_as_missing_media(self):
        self.config['presets']['custom_broken'] = {'kind': 'image', 'description': 'đứng nhìn phải',
            'view': 'side_right', 'status': 'review_passed', 'image': 'previews/missing.png'}
        self.save()
        script = self.script('pose', 'đứng nhìn phải')
        def generate(*args, **kwargs):
            (self.public / 'previews').mkdir()
            (self.public / 'previews/replacement.png').write_bytes(png('blue'))
            entry = {'kind': 'pose', 'description': 'đứng nhìn phải', 'view': 'side_right',
                     'status': 'review_passed', 'image': 'previews/replacement.png'}
            self.config['presets']['custom_replacement'] = {**entry, 'kind': 'image'}
            self.save()
            return {'id': 'custom_replacement', **entry}
        with patch('character_media._generate', side_effect=generate) as mocked:
            rows, _ = prepare_media(script, self.context, self.output,
                                    templates=self.root / 'templates')
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(len(rows), 1)

    def test_generated_pose_is_published_back_to_character_library(self):
        from backend.character_kit_studio import CharacterKitStudio
        from backend.test_character_kit_studio import DESCRIPTION, offline_pose
        from backend.character_kit.test_pipeline import fixture_image
        templates = self.root / 'templates'
        storage = self.root / 'storage'
        manager = CharacterKitStudio(templates, storage=storage)
        reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
        manager.close()
        cue = {'kind': 'pose', 'description': DESCRIPTION, 'view': 'front'}
        with patch('backend.character_kit_studio.run_direct_chat', side_effect=offline_pose):
            entry = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
        published = templates / 'character_kits' / reference.get('folder', reference['id']) / 'kit'
        self.assertEqual(entry['status'], 'review_passed')
        self.assertTrue((published / entry['image']).is_file())
        self.assertIn(entry['id'], json.loads((published / 'character_presets.json').read_text())['presets'])

    def test_generated_motion_is_published_as_gif(self):
        from backend.character_kit_studio import CharacterKitStudio
        from backend.test_character_kit_studio import offline_motion
        from backend.character_kit.test_pipeline import fixture_image
        templates = self.root / 'templates'
        storage = self.root / 'storage'
        manager = CharacterKitStudio(templates, storage=storage)
        reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
        manager.close()
        cue = {'kind': 'motion', 'description': 'chạy sang phải', 'view': 'side_right'}
        with patch('backend.character_kit_studio.run_direct_chat', side_effect=offline_motion):
            entry = _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
        published = templates / 'character_kits' / reference.get('folder', reference['id']) / 'kit'
        self.assertEqual(entry['status'], 'review_passed')
        config = json.loads((published / 'character_presets.json').read_text())
        gif = published / config['animations'][entry['id']]['gif']
        self.assertTrue(gif.is_file())
        with Image.open(gif) as opened:
            self.assertGreater(opened.n_frames, 1)

    def test_new_reference_pose_and_gif_count_toward_video_images_once(self):
        import plant_kurzge as planner
        from backend.character_kit_studio import CharacterKitStudio
        from backend.character_kit.pipeline import CANVAS
        from backend.character_kit.test_chat import CycleFixtureService, new_plan, run_plan
        from backend.character_kit.test_pipeline import IDENTITY, fixture_image

        configuration = {'url': 'http://fixture/generate-image', 'model': 'fixture',
                         'key': 'test', 'quality': 'medium'}
        for kind in ('pose', 'motion'):
            with self.subTest(kind=kind):
                templates = self.root / kind / 'templates'
                storage = self.root / kind / 'storage'
                manager = CharacterKitStudio(templates, storage=storage)
                try:
                    reference = manager.create_reference(self.style, 'xeko.png', fixture_image('master'))
                finally:
                    manager.close()
                plan = (new_plan(description='đứng nhìn phải', view='side_right') if kind == 'pose'
                        else run_plan())
                plan['view'] = 'side_right'
                cue = {'kind': kind, 'description': plan['description'], 'view': plan['view']}
                text_results = iter([{**IDENTITY, 'view': 'front'}, plan,
                                     {'passed': True, 'summary': 'Fixture only.', 'issues': []}])
                raw = (fixture_image('master') if kind == 'pose' else
                       CycleFixtureService(None).image('chat_cycle_sheet', '', [],
                                                        (CANVAS[0] * 3, CANVAS[1] * 2)))

                def text_response(*args, **kwargs):
                    return io.BytesIO(json.dumps({'success': True, 'result': json.dumps(next(text_results)),
                        'usage': {'input_tokens': 100, 'cached_input_tokens': 60, 'output_tokens': 20}}).encode())

                image_response = json.dumps({'success': True,
                    'data': [{'b64_json': base64.b64encode(raw).decode()}],
                    'usage': {'input_tokens': 200, 'cached_input_tokens': 50, 'output_tokens': 100},
                    'metrics': {'model_steps': 1, 'image_tool_calls': 1}}).encode()
                output = storage / 'previews' / ('d' * 32)
                output.mkdir(parents=True)
                with patch.object(planner, 'API_URL', 'http://fixture/generate'), \
                        patch.object(planner, 'API_KEY', 'test'), patch.object(planner, 'MODEL', 'fixture'), \
                        patch.object(planner, 'urlopen', side_effect=text_response) as text_api, \
                        patch('image_asset_generator.image_config', return_value=configuration), \
                        patch('image_asset_generator.urlopen', side_effect=lambda *a, **k: io.BytesIO(image_response)) as image_api:
                    with collect_usage(output, 'images', lambda **event: None):
                        _generate(self.style, reference['id'], cue, storage, templates, lambda _: None)
                    path = output / 'token_usage.json'
                    usage = json.loads(path.read_text())
                    row = usage['images']
                    self.assertEqual(set(usage), {'images'})
                    self.assertEqual(row['requests'], 4)
                    self.assertEqual(row['input_tokens'], 500)
                    self.assertEqual(row['output_tokens'], 160)
                    self.assertEqual(row['cached_input_tokens'], 230)
                    self.assertEqual(row['image_tool_calls'], 1)
                    self.assertEqual(row['unknown_requests'], 0)
                    script = self.script(kind, cue['description'])
                    script['assets'][0]['kit_id'] = reference['id']
                    with collect_usage(output, 'images', lambda **event: None):
                        prepare_media(script, self.context, output, templates=templates)
                    self.assertEqual(json.loads(path.read_text()), usage)
                    self.assertEqual((text_api.call_count, image_api.call_count), (3, 1))
                kit_usage = json.loads((storage / 'character_kit_requests' /
                    reference.get('folder', reference['id']) / 'kit/_internal/token_usage.json').read_text())
                self.assertEqual(sum(row['input_tokens'] for row in kit_usage['character_chat'].values()), 500)

    def test_motion_frames_compile_and_seek_on_scene_timeline(self):
        from backend.app import chrome_available
        from motion_canvas_motion import ENGINE_ROOT, compile_scene, scene_page, check_page
        if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file() or not chrome_available():
            self.skipTest('Motion Canvas or Chrome is unavailable')
        frames = {}
        for name, color in [('first', 'red'), ('second', 'blue')]:
            frames[name] = 'data:image/png;base64,' + base64.b64encode(png(color)).decode()
        definition = {'xeko': {'assetId': 'xeko', 'kitId': self.kit,
                      'cues': {'p1_0': {'kind': 'motion', 'frames': ['first', 'second'],
                                       'durations': [100, 100], 'loop': True}}}}
        code = '''import {makeScene2D} from '@motion-canvas/2d';
import {createRef} from '@motion-canvas/core';
import {KitMedia,characterMedia} from '@flip/media';
export default makeScene2D(function* (view) {
 const actor=createRef<KitMedia>();
 view.add(<KitMedia ref={actor} media={characterMedia("xeko")} cue="p1_0"/>);
 yield* actor().play("p1_0",1);
});'''
        compiled = compile_scene(code, 1, self.output, assets=frames, media=definition)
        phase = {'id': 1, 'name': 'Kit media', 'duration': 1}
        page = scene_page(phase, compiled['bundle'], 'media-test')
        check = {'action': 0, 'target': 'xeko', 'key': 'subject:xeko', 'type': 'move',
                 'start': 0, 'end': 1, 'articulated': True, 'kit_media': True}
        report = check_page(page, phase, self.output, motion=[check])
        self.assertTrue(report['passed'], report['errors'])

    def test_gif_playback_and_translation_match_decoded_pixels_at_all_export_rates(self):
        from backend.character_kit_gif import export_motion_gif
        from backend.app import chrome_available
        from motion_canvas_motion import ENGINE_ROOT, compile_scene, run_tool, scene_page
        from backend.jobs import ROOT
        from PIL import ImageDraw
        if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file() or not chrome_available():
            self.skipTest('Motion Canvas or Chrome is unavailable')
        frames = []
        for index, duration in enumerate((80, 120, 200)):
            image = Image.new('RGBA', (32, 32))
            ImageDraw.Draw(image).rectangle((2 + 8 * index, 10, 7 + 8 * index, 20), fill='black')
            image.save(self.root / f'{index}.png')
            frames.append({'image': f'{index}.png', 'durationMs': duration})
        relative = export_motion_gif(self.root, {'manifest': 'motion/animation.json', 'frames': frames})
        images = {'run': 'data:image/gif;base64,' + base64.b64encode((self.root / relative).read_bytes()).decode()}
        # Pillow is an independent decoder; match its full RGBA frames pixel for pixel.
        with Image.open(self.root / relative) as gif:
            for index in range(gif.n_frames):
                gif.seek(index)
                stream = io.BytesIO()
                gif.convert('RGBA').save(stream, format='PNG')
                images[str(index)] = 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode()
        code = '''import {makeScene2D} from '@motion-canvas/2d';
import {all,createRef,waitFor} from '@motion-canvas/core';
import {KitMedia,characterMedia} from '@flip/media';
export default makeScene2D(function* (view) {
 const actor=createRef<KitMedia>();
 view.add(<KitMedia ref={actor} media={characterMedia("xeko")} cue="run" x={-100} height={320}/>);
 yield* waitFor(.1);
 yield* all(actor().play("run",1),actor().position.x(200,1));
 yield* waitFor(.1);
});'''
        phase = {'id': 1, 'name': 'GIF motion', 'duration': 1.2}
        for loop in (True, False):
            reports = []
            for source in ({'gif': 'run'}, {'frames': ['0', '1', '2']}):
                media = {'xeko': {'assetId': 'xeko', 'kitId': self.kit, 'cues': {
                    'run': {'kind': 'motion', **source, 'durations': [80, 120, 200], 'loop': loop}}}}
                compiled = compile_scene(code, 1.2, self.output, assets=images, media=media)
                page = scene_page(phase, compiled['bundle'], 'gif-motion')
                report = run_tool(['node', str(ROOT / 'frontend/scripts/check-motion-canvas.cjs')], payload={
                    'html': page, 'root': str(self.output.resolve()), 'duration': 1.2,
                    'fpses': [24, 30, 60], 'sampleTimes': [.08, .18, .22, .3, .5, .7, 1.15],
                    'inspectionTargets': ['subject:xeko'],
                    'motionChecks': [{'action': 0, 'target': 'xeko', 'key': 'subject:xeko',
                        'type': 'move', 'start': .1, 'end': 1.1, 'articulated': True, 'kit_media': True}]})
                self.assertTrue(report['passed'], report['errors'])
                reports.append(report)
            for gif_sample, png_sample in zip(reports[0]['samples'], reports[1]['samples']):
                self.assertEqual(gif_sample['hash'], png_sample['hash'],
                                 (loop, gif_sample['t'], gif_sample['fps']))
                self.assertEqual(gif_sample['media'], png_sample['media'])
            roots = [next(node for node in sample['subjects']['subject:xeko'] if node['root'])['geometry']
                     for sample in reports[0]['samples']]
            self.assertGreater(len(set(roots)), 1, 'The whole GIF must move along the scene path')

    def test_object_ownership_gate_follows_frames_through_pickup_release_storage_and_seek(self):
        from backend.app import chrome_available
        from motion_canvas_motion import ENGINE_ROOT, compile_scene, run_tool, scene_page
        from backend.jobs import ROOT
        if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file() or not chrome_available():
            self.skipTest('Motion Canvas or Chrome is unavailable')
        images = {'pickup': 'data:image/gif;base64,' + base64.b64encode(
            gif_bytes(('red', 'blue', 'green', 'orange'), (100,) * 4)).decode()}
        interactions = [{'assetId': 'PHONE', 'owner': owner, 'start': start, 'end': end}
                        for owner, start, end in [('scene', 0, .25), ('actor', .25, .5),
                                                   ('scene', .5, .75), ('hidden', .75, 1)]]
        media = {'xeko': {'assetId': 'xeko', 'kitId': self.kit, 'cues': {
            'pickup': {'kind': 'motion', 'gif': 'pickup', 'durations': [100] * 4,
                       'loop': False, 'composition': {'version': 2, 'interactions': interactions}}}}}
        code = '''import {makeScene2D,Rect,Txt} from '@motion-canvas/2d';
import {createRef} from '@motion-canvas/core';
import {KitMedia,characterMedia} from '@flip/media';
export default makeScene2D(function* (view) {
 const actor=createRef<KitMedia>();
 view.add(<KitMedia ref={actor} media={characterMedia("xeko")} cue="pickup"/>);
 view.add(<Rect key="subject:PHONE" width={100} height={200} x={300} fill="black"
   opacity={() => actor().sceneOpacity("PHONE")}/>);
 view.add(<Txt key="state" y={300} text={() => String(actor().sceneOpacity("PHONE"))} fontSize={40}/>);
 yield* actor().play("pickup",.8);
});'''
        compiled = compile_scene(code, .8, self.output, assets=images, media=media)
        with self.assertRaisesRegex(ValueError, 'included/stored in character frames'):
            compile_scene(code.replace('opacity={() => actor().sceneOpacity("PHONE")}', 'opacity={1}'),
                          .8, self.output, assets=images, media=media)
        page = scene_page({'id': 1, 'name': 'Handoff', 'duration': .8}, compiled['bundle'], 'ownership')
        report = run_tool(['node', str(ROOT / 'frontend/scripts/check-motion-canvas.cjs')], payload={
            'html': page, 'root': str(self.output.resolve()), 'duration': .8,
            'includeTextBounds': True, 'fpses': [24, 30, 60], 'sampleTimes': [.28, .55],
            'inspectionTargets': ['subject:xeko', 'subject:PHONE']})
        self.assertTrue(report['passed'], report['errors'])
        expected = ['1', '0', '1', '0']
        for fps in (24, 30, 60):
            samples = [row for row in report['samples'] if row['fps'] == fps]
            self.assertEqual({row['media']['subject:xeko']['frame'] for row in samples}, {0, 1, 2, 3})
            for sample in samples:
                layout = next(row for row in report['textLayoutReports'] if row['fps'] == fps and row['t'] == sample['t'])
                label = next(text['text'] for text in layout['texts'] if text['key'] == 'state')
                frame = sample['media']['subject:xeko']['frame']
                self.assertEqual(label, expected[frame])
                root = next(node for node in sample['subjects']['subject:PHONE'] if node['root'])
                self.assertEqual(root['opacity'], int(expected[frame]))
        hashes = [row['hash'] for row in report['samples']]
        self.assertGreater(len(set(hashes)), 1)

    def test_preview_uses_reviewed_pose_from_library(self):
        from backend.app import chrome_available
        from backend.test_scripts import screenplay
        from generate_kurzge import build_preview
        from motion_canvas_motion import ENGINE_ROOT
        from render_style import load_render_context
        if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file() or not chrome_available():
            self.skipTest('Motion Canvas or Chrome is unavailable')
        (self.public / 'previews').mkdir()
        (self.public / 'previews/still.png').write_bytes(png('green'))
        self.config['presets']['custom_still'] = {'kind': 'image', 'description': 'đứng nhìn phải',
            'view': 'side_right', 'status': 'review_passed', 'image': 'previews/still.png'}
        self.save()
        script = screenplay()
        script['assets'] = self.script('pose', 'đứng nhìn phải')['assets']
        script['phases'][0]['duration'] = 1
        script['phases'][0]['actions'][0].update(target='xeko', start=0, end=1,
                                                  **{'from': {'x': 960, 'y': 540},
                                                     'to': {'x': 1160, 'y': 540}})
        script['phases'][0]['character_media'] = [{**self.script('pose', 'đứng nhìn phải')['phases'][0]['character_media'][0],
                                                    'end': 1}]
        script['total_duration'] = 1
        code = '''import {makeScene2D} from '@motion-canvas/2d';
import {createRef} from '@motion-canvas/core';
import {KitMedia,characterMedia} from '@flip/media';
export default makeScene2D(function* (view) {
 const actor=createRef<KitMedia>();
 view.add(<KitMedia ref={actor} media={characterMedia("xeko")} cue="p1_0" position={[0,0]}/>);
 yield* actor().position([200,0],1);
});'''
        def request(prompt):
            section = prompt.split('AVAILABLE CHARACTER MEDIA:\n', 1)[1].split(
                '\nScreenplay positions', 1)[0]
            self.assertEqual(set(json.loads(section)['xeko']['cues']), {'p1_0'})
            return json.dumps({'code': code})

        with patch('character_media.TEMPLATES', self.root / 'templates'):
            result = build_preview(script, self.output, request,
                                   style_context=load_render_context(self.style), resume=False)
        self.assertTrue(result)
        self.assertTrue((self.output / 'character_media.json').is_file())
        self.assertTrue((self.output / 'phase_1.html').is_file())
        self.assertTrue(json.loads((self.output / 'phase_1.check.json').read_text())['passed'])
        saved = json.loads((self.output / 'kich_ban.json').read_text())
        self.assertEqual(saved['phases'][0]['character_media'][0]['media_id'], 'p1_0')
        with patch('character_media.TEMPLATES', self.root / 'templates'):
            resumed = build_preview(script, self.output,
                lambda _: self.fail('Validated scene should resume without AI'),
                style_context=load_render_context(self.style), resume=True)
        self.assertEqual(resumed, result)

    def test_preview_and_export_use_one_existing_gif_without_image_generation(self):
        from backend.app import chrome_available
        from backend.test_scripts import screenplay
        from generate_kurzge import build_preview
        from motion_canvas_motion import ENGINE_ROOT, check_page, motion_checks
        from render_hyperframes import collect_scenes, prepare_project
        from render_style import load_render_context
        if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file() or not chrome_available():
            self.skipTest('Motion Canvas or Chrome is unavailable')
        folder = self.public / 'previews'
        folder.mkdir()
        raw = gif_bytes()
        (folder / 'run.gif').write_bytes(raw)
        self.config['animations']['run'] = {'description': 'chạy sang phải', 'view': 'side_right',
            'status': 'review_passed', 'loop': True, 'gif': 'previews/run.gif'}
        self.save()
        script = screenplay()
        script['assets'] = self.script('motion', 'chạy sang phải')['assets']
        script['phases'][0]['duration'] = 1
        script['phases'][0]['actions'][0].update(target='xeko', start=0, end=1,
            **{'from': {'x': 960, 'y': 540}, 'to': {'x': 1160, 'y': 540}})
        script['phases'][0]['character_media'] = [{
            **self.script('motion', 'chạy sang phải')['phases'][0]['character_media'][0], 'end': 1}]
        script['total_duration'] = 1
        code = '''import {makeScene2D} from '@motion-canvas/2d';
import {all,createRef} from '@motion-canvas/core';
import {KitMedia,characterMedia} from '@flip/media';
export default makeScene2D(function* (view) {
 const actor=createRef<KitMedia>();
 view.add(<KitMedia ref={actor} media={characterMedia("xeko")} cue="p1_0"/>);
 yield* all(actor().play("p1_0",1),actor().position.x(200,1));
});'''
        with patch('character_media.TEMPLATES', self.root / 'templates'), \
                patch('png_assets.ImageAssetGenerator', side_effect=AssertionError('No image generation')):
            fingerprint = build_preview(script, self.output, lambda _: json.dumps({'code': code}),
                style_context=load_render_context(self.style), resume=False)
        self.assertTrue(fingerprint)
        assets = list((self.output / 'assets/characters/media').iterdir())
        self.assertEqual(len(assets), 1)
        self.assertEqual(assets[0].suffix, '.gif')
        self.assertEqual(assets[0].read_bytes(), raw)
        preview = json.loads((self.output / 'phase_1.check.json').read_text())
        export = self.root / 'export'
        prepare_project(collect_scenes([self.output]), export, 30)
        exported = export / 'assets/previews/source-001'
        report = check_page((exported / 'phase_1.html').read_text(), script['phases'][0], exported,
                            motion=motion_checks(script, 1))
        self.assertTrue(report['passed'], report)
        self.assertEqual([sample['hash'] for sample in report['samples']],
                         [sample['hash'] for sample in preview['samples']])
        self.assertEqual(next((exported / 'assets/characters/media').glob('*.gif')).read_bytes(), raw)

    def test_new_motion_renders_and_exports_after_declining_library_save(self):
        from backend.app import chrome_available
        from backend.character_kit_studio import CharacterKitStudio
        from backend.character_kit.test_pipeline import fixture_image
        from backend.test_character_kit_studio import offline_motion
        from backend.test_scripts import screenplay
        from backend.kit_media_review import decide, pending_review
        from backend.phase_edits import write_json
        from generate_kurzge import build_preview
        from motion_canvas_motion import ENGINE_ROOT, check_page, motion_checks
        from render_hyperframes import collect_scenes, prepare_project
        from render_style import load_render_context
        if not (ENGINE_ROOT / 'toolchain/node_modules/@motion-canvas/core/package.json').is_file() or not chrome_available():
            self.skipTest('Motion Canvas or Chrome is unavailable')
        templates, storage = self.root / 'templates', self.root / 'storage'
        manager = CharacterKitStudio(templates, storage=storage)
        self.addCleanup(manager.close)
        reference = manager.create_reference(self.style, 'Xeko.png', fixture_image('master'))
        script = screenplay()
        script['assets'] = self.script('motion', 'chạy sang phải')['assets']
        script['assets'][0]['kit_id'] = reference['id']
        phase = script['phases'][0]
        phase['duration'] = script['total_duration'] = 1
        phase['actions'][0].update(target='xeko', start=0, end=1,
            **{'from': {'x': 960, 'y': 540}, 'to': {'x': 1160, 'y': 540}})
        phase['character_media'] = [{**self.script('motion', 'chạy sang phải')['phases'][0]['character_media'][0],
                                     'end': 1}]
        code = '''import {makeScene2D} from '@motion-canvas/2d';
import {all,createRef} from '@motion-canvas/core';
import {KitMedia,characterMedia} from '@flip/media';
export default makeScene2D(function* (view) {
 const actor=createRef<KitMedia>();
 view.add(<KitMedia ref={actor} media={characterMedia("xeko")} cue="p1_0"/>);
 yield* all(actor().play("p1_0",1),actor().position.x(200,1));
});'''
        with patch('character_media.TEMPLATES', templates), \
                patch('backend.character_kit_studio.run_direct_chat', side_effect=offline_motion):
            build_preview(script, self.output, lambda _: json.dumps({'code': code}),
                          style_context=load_render_context(self.style), resume=False, defer_kit_media=True)
        snapshot = {'id': self.output.name, 'projectId': 'demo'}
        write_json(self.output / 'snapshot.json', snapshot)
        review = pending_review(storage, snapshot)
        self.assertEqual(len(review['items']), 1)
        self.assertEqual([row['outputId'] for row in manager.generated_items('shared')[0]['outputs']], ['original'])
        decide(storage, manager, review['items'], 'discarded', 'c' * 32)
        self.assertEqual(pending_review(storage, snapshot)['items'], [])
        raw = next((self.output / 'assets/characters/media').glob('*.gif')).read_bytes()
        preview = json.loads((self.output / 'phase_1.check.json').read_text())
        export = self.root / 'export'
        prepare_project(collect_scenes([self.output]), export, 30)
        exported = export / 'assets/previews/source-001'
        report = check_page((exported / 'phase_1.html').read_text(), phase, exported,
                            motion=motion_checks(script, 1))
        self.assertTrue(report['passed'], report)
        self.assertEqual([sample['hash'] for sample in report['samples']],
                         [sample['hash'] for sample in preview['samples']])
        self.assertEqual(next((exported / 'assets/characters/media').glob('*.gif')).read_bytes(), raw)


if __name__ == '__main__':
    unittest.main()
