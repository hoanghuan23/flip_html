"""Offline integration tests for a continuous performance and reviewed kit layers."""
import copy
import hashlib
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
from png_assets import PNGAssetLibrary, asset_prompt, image_specs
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
        self.assertEqual(len([a for a in image_specs(script) if a['category'] == 'background']), 2)

    def test_cannot_freeze_an_acting_kit_or_change_grouping_mid_take(self):
        script = grouped_shot()
        script['phases'][0]['character_media'][0]['kind'] = 'motion'
        self.assertTrue(design_errors(script))
        script = grouped_shot()
        second = kit_shot()['phases'][0]
        second['id'] = 2
        script['phases'].append(second)
        self.assertTrue(design_errors(script))

    def test_standalone_layout_reaches_generation_and_review_and_invalidates_resume(self):
        script = grouped_shot()
        design = script['phases'][0]['scene_design']
        design['layout'] = 'Window on left, seated actor facing laptop on right.'
        design['contacts'] = ['actor elbow on support at (1130,650)']
        image = self.root / 'frame.png'
        Image.new('RGB', (320, 180), 'blue').save(image)
        warning = {'target': 'actor', 'severity': 'warning', 'detail': 'Position differs slightly.'}
        error = {'target': 'actor', 'severity': 'error', 'detail': 'Elbow floats above desk.'}
        with patch('png_assets.ImageAssetGenerator') as api, patch('backend.character_kit.pipeline.Service') as vision:
            api.return_value.generate.return_value = image, {}
            vision.return_value.vision.side_effect = [
                {'passed': True, 'issues': [warning], 'summary': 'OK'},
                {'passed': True, 'issues': [error], 'summary': 'Floating elbow'},
                {'passed': True, 'issues': [], 'summary': 'OK'}]
            PNGAssetLibrary(script, self.output, style_context=self.context).prepare()
            prompt = api.return_value.generate.call_args.args[0]
            self.assertIn(design['layout'], prompt)
            self.assertIn(design['contacts'][0], prompt)
            review = vision.return_value.vision.call_args.args[1]
            self.assertIn(prompt, review)
            self.assertIn('local anchors are guides', review)
            design['layout'] = 'Window on right, seated actor facing laptop on left.'
            PNGAssetLibrary(script, self.output, style_context=self.context).prepare()
            self.assertEqual(api.return_value.generate.call_count, 3)
            correction = api.return_value.generate.call_args.args[0]
            self.assertIn(design['layout'], correction)
            self.assertIn(error['detail'], correction)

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

    def test_group_is_one_reviewed_kit_image_with_source_identity_and_cached_resume(self):
        script = grouped_shot()
        image = self.root / 'frame.png'
        Image.new('RGB', (1920, 1080), 'blue').save(image)
        with patch('png_assets.ImageAssetGenerator') as api, patch('backend.character_kit.pipeline.Service') as vision:
            api.return_value.generate.return_value = image, {}
            vision.return_value.vision.return_value = {'passed': True, 'issues': [], 'summary': 'OK'}
            for _ in range(2):
                library = PNGAssetLibrary(script, self.output, style_context=self.context).prepare()
                row, = library.metadata
                self.assertEqual(row['role'], 'kit_media_frame')
                media = load_media(self.output, library.script, library.metadata)
                cue = media['actor']['cues']['p1_0']
                self.assertEqual(cue['frames'], ['frame'])
                self.assertTrue(cue['composition']['full_frame'])
                self.assertEqual(cue['size'], [1920, 1080])
            api.return_value.generate.assert_called_once()
            self.assertEqual(api.return_value.generate.call_args.kwargs['reference_images'], [self.public / 'source.png'])
            vision.return_value.vision.assert_called_once()
            (self.public / 'source.png').write_bytes(png('green'))
            vision.return_value.vision.return_value = {'passed': False, 'issues': [], 'summary': 'Wrong identity'}
            with self.assertRaisesRegex(ValueError, 'Wrong identity'):
                PNGAssetLibrary(script, self.output, style_context=self.context).prepare()
            self.assertEqual(api.return_value.generate.call_count, 3)

    def test_phase_reference_and_approved_pose_continuity(self):
        script = kit_shot()
        phase = script['phases'][0]
        phase['scene_design']['contacts'] = ['A visible point of contact.']
        second = copy.deepcopy(phase)
        second['id'] = 2
        script['phases'].append(second)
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

    def test_phase_edit_refreshes_only_changed_group_and_reuses_unchanged_cue(self):
        from backend.phase_edit_worker import refresh_media
        image = self.root / 'scene.png'
        Image.new('RGB', (320, 180), 'yellow').save(image)
        with patch('png_assets.ImageAssetGenerator') as api, patch('backend.character_kit.pipeline.Service') as vision:
            api.return_value.generate.return_value = image, {}
            vision.return_value.vision.return_value = {'passed': True, 'issues': [], 'summary': 'OK'}
            library = PNGAssetLibrary(grouped_shot(), self.output, style_context=self.context).prepare()
            script = library.script
            refresh_media(self.output, script, self.context)
            api.return_value.generate.assert_called_once()
            script['phases'][0]['character_media'][0]['description'] = 'A different pose'
            media = refresh_media(self.output, script, self.context)
            self.assertEqual(api.return_value.generate.call_count, 2)
            self.assertEqual(vision.return_value.vision.call_count, 2)
            self.assertNotEqual(media['actor']['cues']['p1_0']['frames'], ['frame'])
            self.assertIn('A different pose', api.return_value.generate.call_args.args[0])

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
        def resolve(script, context, output):
            rows = json.loads((output / 'scene_reference_assets.json').read_text())
            bg = next(r for r in rows if r['assetId'] == 'room')
            if bg['sha256'] == hashlib.sha256(files[1][0].read_bytes()).hexdigest():
                raise InvalidSupport({**bg, 'path': str(output / bg['file'])})
            return [], {}
        with patch('png_assets.ImageAssetGenerator') as generator, patch('character_media.prepare_media', resolve):
            def render(prompt, **kwargs):
                if 'Correction:' in prompt:
                    return files[2]
                return files[1] if '"id": "room"' in prompt else files[0]

            generator.return_value.generate.side_effect = render
            result = PNGAssetLibrary(kit_shot(), self.output, style_context=self.context).prepare()
            self.assertEqual(generator.return_value.generate.call_count, 3)
            self.assertEqual(generator.return_value.generate.call_args.kwargs['reference_images'], [])
            self.assertEqual((self.output / result.metadata[1]['file']).read_bytes(), png('green'))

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
                {'passed': False, 'issues': [dict(target='laptop', severity='error', detail='Miniature scene')]},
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

    def test_reviewed_full_shot_fills_browser_frame_without_stretching_or_duplicate_assets(self):
        import motion_canvas_motion as mc
        frame = Image.new('RGB', (1920, 1080), '#332211')
        frame.paste('#ed8122', (0, 0, 288, 1080))
        frame.paste('#33aaee', (1632, 0, 1920, 1080))
        path = self.root / 'scene.png'
        frame.save(path)
        script = grouped_shot()
        phase = script['phases'][0]
        script['total_duration'] = phase['duration'] = phase['character_media'][0]['end'] = 1
        phase['actions'][0].update(start=0, end=.2)
        code = """import {makeScene2D} from '@motion-canvas/2d';
import {createRef, waitFor} from '@motion-canvas/core';
import {KitMedia, characterMedia} from '@flip/media';
export default makeScene2D(function* (view) {
  const group = createRef<KitMedia>();
  view.add(<KitMedia ref={group} media={characterMedia('actor')} height={1080} cue="p1_0" opacity={0}/>);
  yield* group().opacity(1, .2);
  yield* waitFor(.8);
});"""
        with patch('png_assets.ImageAssetGenerator') as api, patch('backend.character_kit.pipeline.Service') as vision:
            api.return_value.generate.return_value = path, {}
            vision.return_value.vision.return_value = {'passed': True, 'issues': [], 'summary': 'OK'}
            mc.build_preview(script, self.output, lambda prompt, **kw: json.dumps({'code': code}),
                             style_context=self.context)
        report = json.loads((self.output / 'phase_1.check.json').read_text())
        self.assertTrue(report['passed'])
        middle = next(row for row in report['reviewFrames'] if row['t'] == .5)
        with Image.open(self.output / middle['file']) as rendered:
            for f, rgb in ((.07, (237, 129, 34)), (.5, (51, 34, 17)), (.93, (51, 170, 238))):
                self.assertEqual(rendered.getpixel((int(rendered.width*f), rendered.height//2))[:3], rgb)
