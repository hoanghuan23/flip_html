"""Offline integration tests for a continuous performance and reviewed kit layers."""
import base64
import copy
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from backend.test_scene_design import designed_shot
from backend.test_character_media import png
from backend.character_kit.chat import InvalidSupport
from character_composition import prepare_composition
from character_media import load_media, prepare_media
from png_assets import PNGAssetLibrary, _check_layers, asset_prompt, image_specs
from scene_design import design_errors
from render_style import load_render_context


def kit_shot():
    script = designed_shot()
    actor = script['assets'][0]
    actor.update(kit_id='a' * 32, animation_mode='kit_media')
    phase = script['phases'][0]
    phase['scene_design']['shot_id'] = 'take'
    phase['character_media'] = [{'assetId': 'actor', 'kind': 'pose', 'view': 'front',
        'start': 0, 'end': phase['duration'], 'description': 'Resting',
        'continuity': {'start': 'sitting', 'end': 'sitting', 'instruction': 'Keep contact.'},
        'interactions': [{'assetId': 'room', 'relation': 'support', 'owner': 'scene', 'start': 0, 'end': 1},
                         {'assetId': 'support', 'relation': 'independent', 'owner': 'scene', 'start': 0, 'end': 1}]}]
    phase['actions'][0].update(type='fade', motion='presentation', via=[],
                               **{'from': {'opacity': 0}, 'to': {'opacity': 1}})
    return script


def grouped_shot():
    script = kit_shot()
    phase = script['phases'][0]
    phase['scene_design']['layers'] = [{'id': 'frame', 'render_mode': 'png',
        'asset_ids': ['room', 'actor', 'support'], 'description': 'Complete fixed scene.'}]
    return script


class ShotPipelineTests(unittest.TestCase):
    def test_motion_beats_are_relative_to_the_cue(self):
        script = kit_shot()
        phase = script['phases'][0]
        phase['duration'] = 4
        phase['character_media'][0].update(kind='motion', start=1, end=3)
        phase['actions'] = [dict(target='actor', start=.9, end=1.5, note='Lift'),
                            dict(target='actor', start=2, end=4, note='Lower')]
        for i, color in enumerate(('red', 'blue')):
            (self.public / f'move{i}.png').write_bytes(png(color))
        with patch('character_media._generate', return_value=dict(status='review_passed',
                   kind='motion', frames=[{'image': f'move{i}.png'} for i in range(2)],
                   description='Stretch')) as generate:
            prepare_media(script, self.context, self.output)
        self.assertEqual(generate.call_args.args[2]['performance'], {
            'duration': 2, 'beats': [{'start': 0, 'end': .5, 'action': 'Lift'},
                                     {'start': 1, 'end': 2, 'action': 'Lower'}]})

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / 'storage/previews/job'
        self.output.mkdir(parents=True)
        self.templates = self.root / 'templates'
        self.public = self.templates / 'character_kits' / ('a' * 32) / 'kit'
        self.public.mkdir(parents=True)
        (self.public / 'source.png').write_bytes(png('red'))
        (self.public / 'character_presets.json').write_text(json.dumps(
            {'character': {'name': 'Actor'}, 'presets': {}, 'animations': {}}))
        self.enterContext(patch('character_media.TEMPLATES', self.templates))
        self.enterContext(patch('plant_kurzge.request_text', side_effect=AssertionError('unexpected API call')))
        self.context = load_render_context('character-cartoon')

    def test_layer_review_only_blocks_material_or_explicit_pose_requirements(self):
        requirement = 'Bàn tay phải cách má một khoảng hở nhìn thấy được.'
        brief = 'Chú thỏ vẫy tay chào.'
        pose = {'id': 'rabbit--pose-1', 'description': requirement}
        spec = {'id': 'rabbit', 'name': 'Thỏ', 'category': 'character', 'separate_layer': True,
                'phase_ids': [1], 'base_pose': 'Đứng thẳng.', 'poses': [pose]}
        row = {'id': pose['id'], 'assetId': 'rabbit', 'file': 'rabbit.png'}
        cases = [
            (brief, 'artistic_detail', '', False),
            (brief, 'user_requirement', requirement, False),
            (brief, 'anatomy', '', True),
            (f'{brief} {requirement}', 'user_requirement', requirement, True),
        ]
        for source, reason, quote, blocks in cases:
            with self.subTest(reason=reason, blocks=blocks):
                script = {'phases': [{'id': 1, 'source': {'animation': source}},
                                      {'id': 2, 'source': {'animation': 'UNRELATED_SCENE'}}]}
                detail = 'Hai đường viền tay và má chồng lên nhau.'
                issue = dict(target=row['id'], severity='error', detail=detail, reason=reason, source_quote=quote)
                with patch('backend.character_kit.pipeline.Service.vision',
                           return_value={'passed': False, 'issues': [issue]}) as review:
                    if blocks:
                        with self.assertRaisesRegex(InvalidSupport, detail):
                            _check_layers(self.output, [spec], [row], script=script)
                    else:
                        _check_layers(self.output, [spec], [row], script=script)
                prompt = review.call_args.args[1]
                self.assertIn(source, prompt.split('\nPLANNED IMAGES:')[0])
                self.assertIn('The pose describes the state at this beat.', prompt)
                self.assertNotIn('UNRELATED_SCENE', prompt)
                accepted, = json.loads((self.output / 'kit_reviews/layer_review.json').read_text(encoding='utf-8'))['issues']
                self.assertEqual(accepted['severity'], 'error' if blocks else 'warning')
                review.assert_called_once()

    def test_layer_review_uses_the_brief_and_edit_instruction_for_generated_scenes(self):
        brief = 'Chú thỏ vẫy tay chào.'
        edit = 'Bàn tay phải cách má một khoảng hở nhìn thấy được.'
        (self.output / 'input.txt').write_text(brief, encoding='utf-8')
        spec = {'id': 'rabbit', 'name': 'Thỏ', 'category': 'character', 'separate_layer': True,
                'phase_ids': [1], 'base_pose': 'Vẫy tay.', 'poses': []}
        row = {'id': 'rabbit', 'assetId': 'rabbit', 'file': 'rabbit.png'}
        issue = dict(target='rabbit', severity='error', reason='user_requirement', source_quote=edit,
                     detail='Bàn tay che má.')
        with patch('backend.character_kit.pipeline.Service.vision',
                   return_value={'passed': False, 'issues': [issue]}) as review:
            with self.assertRaisesRegex(InvalidSupport, 'Bàn tay che má.'):
                _check_layers(self.output, [spec], [row], script={'phases': [{'id': 1}]}, edit_instruction=edit)
        self.assertIn(brief, review.call_args.args[1])
        self.assertIn(edit, review.call_args.args[1])

    def test_layer_review_identifies_separate_code_layers_and_resolves_attachment_ordinals(self):
        brief = 'Bảng trắng điện tử lớn bên phải, chiếm 75% chiều ngang.'
        (self.output / 'input.txt').write_text(brief, encoding='utf-8')
        specs = [
            {'id': 'studio', 'name': 'Studio', 'category': 'background',
             'description': 'Tường xanh navy, không có bảng.', 'asset_ids': ['studio']},
            {'id': 'books', 'name': 'Sách', 'category': 'object', 'asset_ids': ['books']},
        ]
        specs = [dict(spec, separate_layer=True, phase_ids=[1], base_pose='default', poses=[])
                 for spec in specs]
        rows = [{'id': spec['id'], 'assetId': spec['id'], 'file': spec['id'] + '.png'} for spec in specs]
        layers = [{'id': aid, 'asset_ids': [aid], 'render_mode': mode, 'description': ''}
                  for aid, mode in [('studio', 'png'), ('whiteboard', 'code'), ('books', 'png')]]
        script = {'assets': [*specs, {'id': 'whiteboard', 'name': 'Bảng trắng', 'category': 'object'}],
                  'phases': [{'id': 1, 'scene_design': {'layers': layers}}]}
        issue = dict(target='Image #2', severity='error', reason='layer_content', detail='Thiếu sách.')
        with patch('backend.character_kit.pipeline.Service.vision',
                   return_value={'passed': False, 'issues': [issue]}) as review:
            with self.assertRaises(InvalidSupport) as error:
                _check_layers(self.output, specs, rows, script=script)
        self.assertEqual(error.exception.reference['id'], 'books')
        _, prompt, attachments, _ = review.call_args.args
        scene_layers, images = prompt.split('\nSCENE LAYERS:\n')[1].split('\nPLANNED IMAGES:\n')
        self.assertIn({'render_mode': 'code', 'assets': {'whiteboard': 'Bảng trắng'}},
                      json.loads(scene_layers)['1'])
        (_, background), (book_id, books) = json.loads(images)
        self.assertEqual(background['asset_ids'], ['studio'])
        self.assertEqual(background['description'], specs[0]['description'])
        self.assertEqual((books['attachment'], book_id), (2, 'books'))
        self.assertEqual(attachments, [self.output / row['file'] for row in rows])
        accepted, = json.loads((self.output / 'kit_reviews/layer_review.json').read_text())['issues']
        self.assertEqual(accepted['target'], 'books')

    def test_expression_uses_one_background_and_keeps_separate_props(self):
        script = kit_shot()
        first = script['phases'][0]
        second = copy.deepcopy(first)
        second['id'] = 2
        second['scene_design']['camera']['framing'] = 'Unchanged medium framing'
        second['scene_design']['layout'] = 'Same placement as previous beat'
        second['scene_design']['layers'][-1]['description'] = 'Continue previous set'
        second['character_media'][0]['kind'] = 'motion'
        second['actions'] = designed_shot()['phases'][0]['actions']
        script['phases'].append(second)
        first['character_media'][0]['interactions'][1]['owner'] = 'actor'
        first['character_media'][0]['static_composite'] = {'description': 'Stale'}
        script['character_static_composites'] = [{'actorId': 'actor', 'phaseIds': [1], 'assetIds': ['support']}]
        resolved = prepare_composition(script, self.output)
        self.assertEqual(resolved['character_static_composites'], [])
        for phase in resolved['phases']:
            self.assertEqual(len(phase['render_plan']), 3)
            self.assertEqual(phase['character_media'][0]['interactions'][1]['owner'], 'scene')
            self.assertNotIn('static_composite', phase['character_media'][0])
        bg, = [a for a in image_specs(resolved) if a['category'] == 'background']
        self.assertEqual(bg['phase_ids'], [1, 2])
        prompt = asset_prompt(resolved, bg, 'default', self.context)
        self.assertNotIn('actor in front', prompt)
        self.assertNotIn('character_policy', prompt)
        self.assertIn('oblique', prompt)
        second['scene_design']['shot_id'] = 'other'
        for phase in script['phases']:
            phase['scene_design']['layers'][-1]['image_variant'] = 'base'
        bg, = [a for a in image_specs(script) if a['category'] == 'background']
        self.assertEqual(bg['phase_ids'], [1, 2])

    def test_cannot_freeze_an_acting_kit_or_change_grouping_mid_take(self):
        script = grouped_shot()
        script['phases'][0]['character_media'][0]['kind'] = 'motion'
        self.assertTrue(design_errors(script))
        script = grouped_shot()
        second = kit_shot()['phases'][0]
        second['id'] = 2
        script['phases'].append(second)
        self.assertTrue(design_errors(script))

    def test_shared_kit_layer_requires_alignment_if_any_beat_has_an_overlay(self):
        script = grouped_shot()
        second = copy.deepcopy(script['phases'][0])
        second.update(id=2, annotations=[{'text': 'Label'}])
        script['phases'].append(second)
        spec, = image_specs(script)
        self.assertEqual(spec['phase_ids'], [1, 2])
        self.assertFalse(spec.get('standalone_shot'))
        second['annotations'] = []
        second['illustration_events'] = [{'number': 1}]
        spec, = image_specs(script)
        self.assertFalse(spec.get('standalone_shot'))
        script = grouped_shot()
        layers = script['phases'][0]['scene_design']['layers']
        layers[0]['asset_ids'].remove('room')
        layers.append({'id': 'room', 'asset_ids': ['room'], 'render_mode': 'png', 'description': 'Room'})
        foreground = next(a for a in image_specs(script) if a.get('kit_actor'))
        self.assertTrue(foreground['transparent'])
        self.assertFalse(foreground.get('standalone_shot'))

    def test_rebuild_old_group_generates_separate_scenery_and_kit_pose(self):
        script = grouped_shot()
        scenery = self.root / 'scenery.png'
        scenery.write_bytes(png('blue'))
        with patch('png_assets.ImageAssetGenerator') as api, \
                patch('backend.character_kit.pipeline.Service') as vision, \
                patch('character_media._generate', return_value={'status': 'review_passed', 'kind': 'pose',
                      'image': 'source.png', 'description': 'Resting'}) as pose:
            api.return_value.generate.return_value = scenery, {}
            vision.return_value.vision.return_value = {'passed': True, 'issues': []}
            library = PNGAssetLibrary(script, self.output, style_context=self.context).prepare()
        layers = library.script['phases'][0]['render_plan']
        self.assertEqual([row['asset_ids'] for row in layers], [['room'], ['actor'], ['support']])
        self.assertIn('Complete fixed scene.', library.script['phases'][0]['scene_design']['layout'])
        self.assertEqual({r['assetId'] for r in library.metadata if not r.get('role')}, {'room', 'support'})
        self.assertEqual(api.return_value.generate.call_count, 2)
        for call in api.return_value.generate.call_args_list:
            self.assertTrue(call.args[0].startswith('SINGLE LAYER.'))
            self.assertNotIn('Complete fixed scene.', call.args[0])
        pose.assert_called_once()
        self.assertEqual(pose.call_args.args[2]['composition']['included_assets'], [])
        cue = load_media(self.output, library.script, library.metadata)['actor']['cues']['p1_0']
        self.assertNotIn('fixed_layer', cue['composition'])

    def test_unchanged_legacy_kit_group_can_be_reused_but_cannot_be_regenerated(self):
        from png_assets import digest, image_recipe, refresh_kit_layers
        script = grouped_shot()
        spec, = image_specs(script)
        sha = hashlib.sha256((self.public / 'source.png').read_bytes()).hexdigest()
        recipe = digest([image_recipe(spec, script, spec['base_pose'], self.context), sha])
        saved = {'recipe': recipe, 'reviewed_layer': True, 'file': 'assets/old.png'}
        row, = refresh_kit_layers(script, self.context, self.output, [saved])
        self.assertEqual(row['file'], saved['file'])
        script['phases'][0]['character_media'][0]['description'] = 'A different pose'
        with self.assertRaisesRegex(ValueError, 'tạo lại đồ họa'):
            refresh_kit_layers(script, self.context, self.output, [saved])

    def test_phase_reference_and_approved_pose_continuity(self):
        script = kit_shot()
        script['production_notes'] = 'Yêu cầu dựng animation\nGiữ nguyên trang phục.'
        script['assets'][0]['description'] = 'Common wardrobe description.'
        phase = script['phases'][0]
        phase['scene_design']['contacts'] = ['A visible point of contact.']
        second = copy.deepcopy(phase)
        second['id'] = 2
        script['phases'].append(second)
        # Narration can extend the phase beyond the last authored pose cue.
        phase['character_media'][0]['end'] = phase['duration'] * .75
        rows = []
        for i, color in enumerate(['green', 'yellow']):
            raw = png(color)
            path = self.output / f'{i}.png'
            path.write_bytes(raw)
            rows.append({'file': path.name, 'phase_ids': [i+1], 'assetId': f'group{i}',
                         'asset_ids': ['room'], 'sha256': hashlib.sha256(raw).hexdigest()})
        (self.output / 'scene_reference_assets.json').write_text(json.dumps(rows))
        with patch('character_media._generate', return_value={'status': 'review_passed', 'kind': 'pose',
                'image': 'source.png', 'description': 'Resting'}) as generate:
            prepare_media(script, self.context, self.output)
        for index, call in enumerate(generate.call_args_list):
            cue = call.args[2]
            ref, = cue['sceneReferences']
            self.assertEqual(ref['sha256'], rows[index]['sha256'])
            self.assertEqual(cue['composition']['shot']['contacts'], phase['scene_design']['contacts'])
            self.assertEqual(cue['composition']['shot']['camera']['orientation'], 'oblique')
            self.assertEqual('continuityReference' in cue, index == 1)
            self.assertEqual('Common wardrobe description.' in cue['description'], index == 0)

    def test_continuity_uses_displayed_loop_endpoint_and_resets_on_cut(self):
        script = kit_shot()
        first = script['phases'][0]
        first['character_media'][0].update(kind='motion', end=.25)
        first['character_media'][0]['continuity'].update(start='standing', end='standing')
        second = copy.deepcopy(first)
        second['id'] = 2
        second['character_media'][0].update(kind='pose', end=second['duration'])
        third = copy.deepcopy(second)
        third['id'] = 3
        third['scene_design']['shot_id'] = 'new_shot'
        script['phases'].extend([second, third])
        for name, color in [('first', 'red'), ('second', 'green'), ('third', 'blue')]:
            (self.public / f'{name}.png').write_bytes(png(color))
        motion = {'status': 'review_passed', 'kind': 'motion', 'loop': True,
                  'description': 'Repeating', 'frames': [
                      {'image': f'{name}.png', 'durationMs': 100} for name in ('first', 'second')]}
        pose = {'status': 'review_passed', 'kind': 'pose', 'image': 'third.png', 'description': 'Resting'}
        with patch('character_media._generate', side_effect=[motion, pose, pose]) as generate:
            prepare_media(script, self.context, self.output)
        first_request, second_request, third_request = [call.args[2] for call in generate.call_args_list]
        self.assertNotIn('continuityReference', first_request)
        expected = hashlib.sha256((self.public / 'first.png').read_bytes()).hexdigest()
        self.assertEqual(second_request['continuityReference']['sha256'], expected)
        self.assertNotIn('continuityReference', third_request)

    def test_standing_on_studio_floor_uses_no_background_as_actor_reference(self):
        script = kit_shot()
        script['production_notes'] = 'Yêu cầu dựng animation\nGiữ nguyên áo khoác mùa đông.'
        script['assets'][0]['description'] = 'Nhân vật mặc áo khoác dạ xanh navy.'
        phase = script['phases'][0]
        phase['character_media'][0]['continuity'].update(start='standing', end='standing')
        path = self.output / 'room.png'
        path.write_bytes(png('green'))
        row = {'file': path.name, 'phase_ids': [1], 'assetId': 'room',
               'asset_ids': ['room'], 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        (self.output / 'scene_reference_assets.json').write_text(json.dumps([row]))
        with patch('character_media._generate', return_value={'status': 'review_passed', 'kind': 'pose',
                'image': 'source.png', 'description': 'Resting'}) as generate:
            _, media = prepare_media(script, self.context, self.output)
        request = generate.call_args.args[2]
        self.assertNotIn('sceneReferences', request)
        self.assertNotIn('support_references', request['composition'])
        self.assertIn('áo khoác dạ xanh navy', request['description'])
        self.assertEqual(request['composition']['interactions'][0]['assetId'], 'room')
        self.assertEqual(media['actor']['cues']['p1_0']['composition']['shot']['contacts'],
                         phase['scene_design']['contacts'])

    def test_fresh_designed_motion_does_not_search_for_an_old_sprite_sheet(self):
        script = kit_shot()
        phase = script['phases'][0]
        cue = phase['character_media'][0]
        cue.update(kind='motion', description='Raise hand.')
        cue['continuity'].update(start='standing', end='standing')
        (self.public / 'old.png').write_bytes(png('green'))
        path = self.public / 'character_presets.json'
        config = json.loads(path.read_text())
        config['animations']['old'] = {'view': 'front', 'description': cue['description'],
            'status': 'review_passed', 'sprite': 'old.png', 'frames': []}
        path.write_text(json.dumps(config))
        (self.public / 'new.png').write_bytes(png('blue'))
        with patch('character_media._generate', return_value={'status': 'review_passed', 'kind': 'motion',
                'frames': [{'image': 'new.png'}], 'description': cue['description']}) as generate:
            prepare_media(script, self.context, self.output)
        self.assertNotIn('motionReferenceId', generate.call_args.args[2])

    def test_support_reference_keeps_all_members_of_a_single_scene_png(self):
        from character_media import _actor_contract
        script = kit_shot()
        phase = script['phases'][0]
        phase['scene_design']['layers'][1:] = [{'id': 'tableau', 'render_mode': 'png',
            'asset_ids': ['room', 'support'], 'description': 'Room with a desk.'}]
        cue = phase['character_media'][0]
        cue['interactions'][1]['relation'] = 'support'
        cue['continuity'].update(start='standing', end='standing')
        path = self.output / 'tableau.png'
        path.write_bytes(png('green'))
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        row = {'file': path.name, 'phase_ids': [1], 'assetId': 'tableau',
               'asset_ids': ['room', 'support'], 'sha256': sha}
        (self.output / 'scene_reference_assets.json').write_text(json.dumps([row]))
        with patch('character_media._generate', return_value={'status': 'review_passed', 'kind': 'pose',
                'image': 'source.png', 'description': 'Resting'}) as generate:
            prepare_media(script, self.context, self.output)
        request = generate.call_args.args[2]
        expected = {'assetId': 'room', 'layerId': 'tableau', 'assetIds': ['room', 'support'], 'sha256': sha}
        self.assertEqual(request['sceneReferences'], [{**expected, 'path': str(path)}])
        self.assertEqual(request['composition']['support_references'], [expected])
        # Standing ignores the ground, but the desk in the same PNG still matters.
        self.assertEqual(_actor_contract(request['composition'])['support_references'], [expected])

    def test_articulation_in_one_beat_keeps_connected_geometry_across_take(self):
        from png_assets import normalize_assets
        script = designed_shot()
        first = script['phases'][0]
        first['scene_design']['shot_id'] = 'continuous'
        second = copy.deepcopy(first)
        second['id'] = 2
        second['actions'][0]['motion'] = 'articulated'
        script['phases'].append(second)
        result = normalize_assets(script, {})
        self.assertEqual([phase['render_plan'][0]['render_mode'] for phase in result['phases']], ['code', 'code'])
        self.assertFalse(any(a['source_id'] == 'actor' for a in image_specs(result)))

    def test_rejected_scenery_replaced_once_before_cutout(self):
        files = []
        for color in ('blue', 'yellow', 'green'):
            path = self.root / (color + '.png')
            path.write_bytes(png(color))
            files.append((path, {}))
        def resolve(script, context, output, **kwargs):
            rows = json.loads((output / 'scene_reference_assets.json').read_text())
            bg = next(r for r in rows if r['assetId'] == 'room')
            if bg['sha256'] == hashlib.sha256(files[1][0].read_bytes()).hexdigest():
                raise InvalidSupport({**bg, 'path': str(output / bg['file'])})
            return [], {}
        with patch('png_assets.ImageAssetGenerator') as generator, patch('character_media.prepare_media', resolve), \
                patch('backend.character_kit.pipeline.Service.vision', return_value={'passed': True, 'issues': []}):
            def render(prompt, **kwargs):
                if 'Correction:' in prompt:
                    return files[2]
                return files[1] if '"id": "room"' in prompt else files[0]

            generator.return_value.generate.side_effect = render
            result = PNGAssetLibrary(kit_shot(), self.output, style_context=self.context).prepare()
            self.assertEqual(generator.return_value.generate.call_count, 3)
            self.assertEqual(generator.return_value.generate.call_args.kwargs['reference_images'], [])
            self.assertEqual((self.output / result.metadata[1]['file']).read_bytes(), png('green'))

    def test_retry_draws_a_fresh_character_cutout_after_the_first_correction_is_rejected(self):
        script = designed_shot()
        actor = script['assets'][0]
        actor['description'] = 'Cook beside a cutting board, gripping a knife. Poses include open eyes and squinting.'
        for asset in script['assets']:
            asset['image_size'] = [32, 32]
        action = script['phases'][0]['actions'][0]
        action['from'] = action['to'] = {'pose': 'Eyes open and focused'}
        action['via'] = [{'pose': 'Squint in response to the onion'}]
        defect = 'Remove the board, knife and onion. Show open, focused eyes.'
        repairs = []

        def render(request, **kwargs):
            prompt = json.loads(request.data)['prompt']
            color = 'blue'
            if 'Draw only this pose: Eyes open and focused.' in prompt:
                self.assertIn('CHARACTER CUTOUT: Draw only the character', prompt)
                self.assertIn('Pose empty hands', prompt)
                self.assertIn('open eyelids and visible pupils', prompt)
                color = 'red'
                if 'Correction:' in prompt:
                    self.assertIn(defect, prompt)
                    repairs.append(request.data)
                    self.assertIn('The first reference is an adjacent pose', prompt)
                    self.assertTrue(json.loads(request.data)['reference_images'])
                    color = 'yellow' if len(repairs) == 1 else 'green'
            encoded = base64.b64encode(png(color)).decode('ascii')
            return io.BytesIO(json.dumps({'data': [{'b64_json': encoded}]}).encode())

        def review(stage, prompt, paths, schema):
            for (asset_id, _), path in zip(json.loads(prompt.splitlines()[-1]), paths):
                with Image.open(path) as image:
                    red = image.convert('RGB').getpixel((16, 16))[0]
                if red:
                    return {'passed': False, 'issues': [
                        dict(target=asset_id, severity='error', reason='layer_content', detail=defect)]}
            return {'passed': True, 'issues': []}

        settings = {'url': 'http://localhost/generate-image', 'model': 'fixture',
                    'key': 'test-only', 'quality': 'medium'}
        with patch('image_asset_generator.image_config', return_value=settings), \
                patch('image_asset_generator.urlopen', side_effect=render) as request, \
                patch('backend.character_kit.pipeline.Service.vision', side_effect=review):
            with self.assertRaisesRegex(InvalidSupport, 'Remove the board'):
                PNGAssetLibrary(script, self.output, style_context=self.context).prepare()
            initial_requests = request.call_count
            result = PNGAssetLibrary(script, self.output, style_context=self.context).prepare()
            self.assertEqual(request.call_count, initial_requests + 1)
            self.assertEqual(len(repairs), 2)
            self.assertNotEqual(*repairs)
            row = next(row for row in result.metadata if row['id'] == 'actor')
            self.assertEqual((self.output / row['file']).read_bytes(), png('green'))

    def test_seated_pose_precedes_separate_assets_and_only_bad_prop_is_rebuilt(self):
        script = kit_shot()
        phase = script['phases'][0]
        phase['character_media'][0]['interactions'][1]['relation'] = 'support'
        script['assets'].append(dict(script['assets'][1], id='laptop', name='Computer'))
        phase['scene_design']['layers'].append(dict(phase['scene_design']['layers'][1],
            id='computer', asset_ids=['laptop'], description='Open portable computer'))
        phase['character_media'][0]['interactions'].append(
            dict(assetId='laptop', relation='independent', owner='scene', start=0, end=1))
        phase['scene_design']['contacts'] = ['actor elbow (1005,640) on support']
        files = []
        for color in ('blue', 'green', 'red', 'yellow'):
            path = self.root / (color + '.png')
            path.write_bytes(png(color))
            files.append((path, {}))
        with patch('png_assets.ImageAssetGenerator') as api, patch('backend.character_kit.pipeline.Service') as vision:
            def generate(style, kit, cue, *args, **kwargs):
                api.return_value.generate.assert_not_called()
                self.assertNotIn('sceneReferences', cue)
                self.assertEqual(cue['composition']['shot']['fit_to_pose'], ['support'])
                return {'status': 'review_passed', 'kind': 'pose', 'image': 'source.png', 'description': 'Sitting'}
            api.return_value.generate.side_effect = files
            vision.return_value.vision.side_effect = [
                {'passed': False, 'issues': [dict(target='laptop', severity='error', reason='layer_content',
                                                 detail='Miniature scene')]},
                {'passed': True, 'issues': []}]
            with patch('character_media._generate', side_effect=generate) as gen:
                library = PNGAssetLibrary(script, self.output, style_context=self.context).prepare()
            gen.assert_called_once()
            calls = api.return_value.generate.call_args_list
            self.assertEqual(len(calls), 4)
            self.assertIn('Miniature scene', calls[-1].args[0])
            self.assertIn('"id": "laptop"', calls[-1].args[0])
            self.assertNotIn(phase['scene_design']['layout'], calls[-1].args[0])
            laptop = next(row for row in library.metadata if row['id'] == 'laptop')
            self.assertEqual((self.output / laptop['file']).read_bytes(), png('yellow'))

    def test_motion_reviews_independent_prop_before_generating_kit_and_publishing(self):
        script = kit_shot()
        phase = script['phases'][0]
        phase['character_media'][0]['kind'] = 'motion'
        phase['scene_design']['layout'] = 'The actor sits in front of several pieces of furniture.'
        phase['scene_design']['layers'][1]['description'] = 'A laptop with an empty screen.'
        script['assets'][1].update(name='Laptop', description='An open laptop.')
        phase['actions'].append({'target': 'support', 'type': 'morph', 'from': {'pose': 'Closed'},
                                 'to': {'pose': 'Open'}, 'start': 0, 'end': 1})
        wrong = self.root / 'wrong.png'
        corrected = self.root / 'corrected.png'
        wrong.write_bytes(png('red'))
        corrected.write_bytes(png('green'))
        published = []

        def render(prompt, **kwargs):
            self.assertNotIn(phase['scene_design']['layout'], prompt)
            self.assertTrue(prompt.startswith('SINGLE LAYER.'))
            return (wrong if 'Draw only this pose: Closed.' in prompt and 'Correction:' not in prompt else corrected), {}

        def resolve(script, context, output, **kwargs):
            self.assertFalse(published)
            rows = json.loads((output / 'scene_reference_assets.json').read_text())
            laptop = next(row for row in rows if row['assetId'] == 'support')
            self.assertEqual((output / laptop['file']).read_bytes(), corrected.read_bytes())
            self.assertTrue(all(row['sha256'] == laptop['sha256'] for row in rows if row['file'] == laptop['file']))
            return [], {}

        with patch('png_assets.ImageAssetGenerator') as api, \
                patch('backend.character_kit.pipeline.Service.vision') as review, \
                patch('character_media.prepare_media', side_effect=resolve) as media:
            api.return_value.generate.side_effect = render
            review.side_effect = [{'passed': False, 'issues': [dict(target='support--pose-1', severity='error',
                                   reason='layer_content', detail='Miniature scene')]}, {'passed': True, 'issues': []}]
            PNGAssetLibrary(script, self.output, style_context=self.context).prepare(on_asset=published.append)
        media.assert_called_once()
        self.assertEqual(api.return_value.generate.call_count, 4)
        self.assertEqual(len(published), 4)
        laptop = next(row for row in published if row['id'] == 'support')
        self.assertEqual(laptop['sha256'], hashlib.sha256(corrected.read_bytes()).hexdigest())

    def test_wrong_prop_facing_retries_only_that_image_using_the_shot_geometry(self):
        script = kit_shot()
        phase = script['phases'][0]
        phase['character_media'][0]['kind'] = 'motion'
        phase['scene_design']['camera']['orientation'] = 'Frontal shot, camera faces the seated actor.'
        phase['scene_design']['layers'][1]['description'] = 'Laptop between camera and actor, display faces the actor.'
        script['assets'][1].update(name='Open laptop', description='Front-view open laptop.')
        image = self.root / 'asset.png'
        image.write_bytes(png('red'))
        corrected = self.root / 'corrected.png'
        corrected.write_bytes(png('green'))
        detail = 'The display faces the camera. Show the outside of the lid instead.'

        def render(prompt, **kwargs):
            return (corrected if 'Correction:' in prompt else image), {}

        with patch('png_assets.ImageAssetGenerator') as api, \
                patch('backend.character_kit.pipeline.Service.vision') as review, \
                patch('character_media.prepare_media', return_value=([], {})):
            api.return_value.generate.side_effect = render
            review.side_effect = [{'passed': False, 'issues': [
                dict(target='support', severity='error', reason='prop_geometry', detail=detail)]},
                                  {'passed': True, 'issues': []}]
            result = PNGAssetLibrary(script, self.output, style_context=self.context).prepare()

        calls = [call.args[0] for call in api.return_value.generate.call_args_list]
        self.assertEqual(len(calls), 3)
        initial, correction = [prompt for prompt in calls if '"id": "support"' in prompt]
        for prompt in (initial, review.call_args_list[0].args[1]):
            self.assertIn(phase['scene_design']['camera']['orientation'], prompt)
            self.assertIn(phase['scene_design']['layers'][1]['description'], prompt)
        self.assertIn('show the opposite side to the camera', initial)
        self.assertIn(detail, correction)
        row = next(r for r in result.metadata if r['assetId'] == 'support')
        self.assertEqual((self.output / row['file']).read_bytes(), corrected.read_bytes())
