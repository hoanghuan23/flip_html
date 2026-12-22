"""Shot-first planning, phase-local resources and returning actions (no paid AI)."""
import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from asset_review import phase_images
from backend.test_scripts import screenplay
from character_composition import prepare_composition
import motion_canvas_motion as mc
from motion_policy import motion_checks
from plant_kurzge import generate_script, validate
from png_assets import PNGAssetLibrary, asset_prompt, image_specs, normalize_assets
from render_style import load_render_context
from scene_design import design_errors


def designed_shot():
    script = screenplay()
    script['assets'] = [
        {'id': 'actor', 'name': 'Actor', 'category': 'character', 'render_mode': 'png',
         'description': 'Original character, complete body.'},
        {'id': 'support', 'name': 'Support', 'category': 'object', 'render_mode': 'png',
         'description': 'Fixed support surface.'},
        {'id': 'room', 'name': 'Room', 'category': 'background', 'render_mode': 'png',
         'description': 'Environment without separately supplied objects.'}]
    phase = script['phases'][0]
    phase['annotations'] = []
    phase['actions'] = [{'target': 'actor', 'type': 'morph', 'motion': 'expression',
                         'from': {'pose': 'neutral'}, 'via': [{'pose': 'changed'}],
                         'to': {'pose': 'neutral'}, 'start': 1, 'end': 2}]
    phase['scene_design'] = {
        'camera': {'framing': 'medium', 'orientation': 'oblique', 'elevation': 'slightly high'},
        'lighting': 'Soft light from frame left.',
        'layout': 'actor in front of support; room behind both.',
        'contacts': ['actor contact point stays on support in shared world coordinates.'],
        'layers': [{'id': aid, 'asset_ids': [aid], 'render_mode': 'png', 'description': desc}
                   for aid, desc in [('actor', 'Preserve contact and original appearance.'),
                                     ('support', 'Stationary behind actor.'), ('room', 'Rear environment.')]]}
    return script


class ShotDesignTests(unittest.TestCase):
    def test_complete_design_uses_existing_generation_call_and_no_composition_ai(self):
        script = designed_shot()
        script['phases'][0]['voiceover'] = 'Nhân vật đang biểu cảm.'
        original = copy.deepcopy(script)
        with patch('plant_kurzge.request_text', side_effect=[
                json.dumps({'valid': True, 'reason': '', 'topic': 'Performance', 'input_type': 'visual_script'}),
                json.dumps(script)]) as request:
            from render_style import script_planning_rules
            result = generate_script('An expressive character in a complete shot.',
                                     prompt_suffix=script_planning_rules('character-cartoon'))
        self.assertEqual(request.call_count, 2)  # classification + existing script generation
        prompt = request.call_args.args[0]
        self.assertIn('Design the complete shot BEFORE', prompt)
        self.assertEqual(prompt.count('ACTION ANIMATION'), 1)
        schema = prompt.split('\nSCHEMA\n')[-1].split('NỘI DUNG ĐẦU VÀO')[0]
        self.assertLess(schema.index('"actions"'), schema.index('"assets"'))
        with tempfile.TemporaryDirectory() as directory:
            resolved = prepare_composition(result, directory, request=lambda _: self.fail('Extra AI call'))
        self.assertEqual(resolved['phases'][0]['scene_design'], script['phases'][0]['scene_design'])
        self.assertEqual(script, original)

    def test_static_assets_without_actions_receive_camera_lighting_and_relations(self):
        script = designed_shot()
        for spec in image_specs(script):
            prompt = asset_prompt(script, spec, spec['base_pose'])
            self.assertIn('oblique', prompt)
            self.assertIn('slightly high', prompt)
            self.assertIn('Soft light from frame left', prompt)
            if spec['category'] == 'background':
                self.assertIn('Rear environment.', prompt)
                self.assertNotIn('actor in front of support', prompt)
            elif spec['category'] == 'object':
                self.assertIn('Stationary behind actor.', prompt)
                self.assertNotIn('actor in front of support', prompt)
            else:
                self.assertIn('Preserve contact and original appearance.', prompt)
                self.assertNotIn('actor in front of support', prompt)
            self.assertIn('Render only this asset', prompt)

    def test_plan_only_saves_per_image_shot_prompts_without_calling_ai(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            request = Mock()
            mc.build_preview(designed_shot(), root, request,
                             style_context=load_render_context('character-cartoon'), plan_only=True)
            prompts = list((root / 'prompts').glob('image_*.txt'))
            self.assertGreaterEqual(len(prompts), 3)
            self.assertTrue(all('slightly high' in p.read_text() for p in prompts))
            request.assert_not_called()

    def test_incompatible_views_get_distinct_recipes_and_correct_phase_membership(self):
        script = designed_shot()
        second = copy.deepcopy(script['phases'][0])
        second['id'] = 2
        second['scene_design']['camera']['orientation'] = 'reverse view'
        script['phases'].append(second)
        specs = image_specs(script)
        self.assertEqual(len(specs), 6)
        self.assertEqual(len({spec['id'] for spec in specs}), 6)
        phases = phase_images(script, specs)
        for phase in phases:
            self.assertTrue(phase['assets'])
            ids = {aid for spec in specs if phase['id'] in map(str, spec['phase_ids'])
                   for aid in [spec['id'], *(pose['id'] for pose in spec['poses'])]}
            self.assertTrue(all(row['id'] in ids for row in phase['assets']))

    def test_directional_prop_uses_its_own_visible_surfaces_for_each_view(self):
        script = designed_shot()
        first = script['phases'][0]
        first['scene_design']['shot_id'] = 'take'
        first['scene_design']['layers'][1]['visible_surfaces'] = 'Outer lid faces the camera. Display hidden.'
        other = copy.deepcopy(first)
        other['id'] = 2
        other['scene_design']['layers'][1]['visible_surfaces'] = 'Display faces the camera. Outer lid hidden.'
        script['phases'].append(other)
        self.assertFalse(design_errors(script))
        views = {tuple(asset['phase_ids']): asset_prompt(script, asset, asset['base_pose'])
                 for asset in image_specs(script) if asset['source_id'] == 'support'}
        for phase in (first, other):
            surfaces = phase['scene_design']['layers'][1]['visible_surfaces']
            prompt = views[(phase['id'],)]
            self.assertIn(surfaces, prompt)
            self.assertIn('Follow visible_surfaces when specified', prompt)
            self.assertNotIn('actor in front of support', prompt)

    def test_image_variants_share_pngs_across_shots_and_keep_distinct_views(self):
        script = designed_shot()
        first = script['phases'][0]
        first['scene_design']['shot_id'] = 'first'
        for layer in first['scene_design']['layers']:
            layer['image_variant'] = 'base'
        second = copy.deepcopy(first)
        second['id'] = 2
        second['scene_design'].update(shot_id='reverse', lighting='Different scene light')
        second['scene_design']['camera']['orientation'] = 'reverse view'
        second['scene_design']['layers'][1].update(image_variant='back', visible_surfaces='Back face')
        second['scene_design']['layers'][2]['description'] = 'Same backdrop, new placement'
        third = copy.deepcopy(first)
        third['id'] = 3
        third['scene_design']['shot_id'] = 'return'
        third['scene_design']['camera']['framing'] = 'Wide shot'
        script['phases'].extend([second, third])
        specs = image_specs(script)
        self.assertEqual(len(specs), 4)
        for source in ('actor', 'room'):
            spec, = [s for s in specs if s['source_id'] == source]
            self.assertEqual(spec['phase_ids'], [1, 2, 3])
        support = [s for s in specs if s['source_id'] == 'support']
        self.assertEqual([s['phase_ids'] for s in support], [[1, 3], [2]])
        self.assertNotEqual(support[0]['id'], support[1]['id'])
        self.assertIn('Back face', asset_prompt(script, support[1], 'default'))
        rows = phase_images(script, specs)
        static = [[a for a in row['assets'] if a['assetId'] != 'actor'] for row in rows]
        self.assertEqual(static[0], static[2])
        self.assertNotEqual(static[0], static[1])

    def test_legacy_plans_share_declared_surfaces_across_shots(self):
        script = designed_shot()
        first = script['phases'][0]
        first['scene_design']['shot_id'] = 'first'
        first['scene_design']['layers'][1]['visible_surfaces'] = 'Front face and roof'
        second = copy.deepcopy(first)
        second['id'] = 2
        second['scene_design'].update(shot_id='second', lighting='Even light across the layout')
        second['scene_design']['camera']['framing'] = 'Close up'
        second['scene_design']['layers'][1]['description'] = 'Move the support to center'
        third = copy.deepcopy(second)
        third['id'] = 3
        third['scene_design']['shot_id'] = 'third'
        third['camera']['view'] = 'top-down' if first['camera']['view'] != 'top-down' else 'side'
        script['phases'].extend([second, third])
        support = [s for s in image_specs(script) if s['source_id'] == 'support']
        self.assertEqual([s['phase_ids'] for s in support], [[1, 2], [3]])
        second['scene_design']['layers'][1]['image_variant'] = 'lit-from-behind'
        support = [s for s in image_specs(script) if s['source_id'] == 'support']
        self.assertEqual([s['phase_ids'] for s in support], [[1], [2], [3]])

    def test_generation_reuses_variant_files_and_reads_old_manifest(self):
        from asset_review import MANIFEST, load_review_images
        from backend.still_previews import load_stills
        script = designed_shot()
        first = script['phases'][0]
        first['actions'] = []
        first['scene_design']['shot_id'] = 'first'
        second = copy.deepcopy(first)
        second['id'] = 2
        second['scene_design'].update(shot_id='second', lighting='New scene lighting')
        second['scene_design']['camera']['orientation'] = 'reverse view'
        script['phases'].append(second)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / 'fixture.png'
            image = Image.new('RGBA', (32, 32), '#abcdfe')
            image.putpixel((0, 0), (0, 0, 0, 0))
            image.save(fixture)
            # Simulate pre-existing reviews from before reusable image variants.
            old = root / 'old'
            with patch('asset_review.review_spec_version', return_value=1), \
                    patch('png_assets.ImageAssetGenerator') as generator, \
                    patch('backend.character_kit.pipeline.Service.vision', return_value={'passed': True, 'issues': []}):
                generator.return_value.generate.return_value = fixture, {}
                PNGAssetLibrary(script, old).prepare()
                self.assertEqual(generator.return_value.generate.call_count, 6)
            manifest = json.loads((old / MANIFEST).read_text())
            del manifest['image_specs_version']
            (old / MANIFEST).write_text(json.dumps(manifest))
            (old / 'kich_ban.json').write_text(json.dumps(script))
            self.assertEqual(len(load_review_images(old, script, complete=True)), 6)
            self.assertTrue(all(row['complete'] for row in load_stills(old, complete=True)))
            with patch('png_assets.ImageAssetGenerator', side_effect=AssertionError('Previously approved PNGs')), \
                    patch('backend.character_kit.pipeline.Service.vision', return_value={'passed': True, 'issues': []}):
                PNGAssetLibrary(script, old).prepare()
            for phase in script['phases']:
                for layer in phase['scene_design']['layers']:
                    layer['image_variant'] = 'base'
            fresh = root / 'fresh'
            with patch('png_assets.ImageAssetGenerator') as generator, \
                    patch('backend.character_kit.pipeline.Service.vision', return_value={'passed': True, 'issues': []}):
                generator.return_value.generate.return_value = fixture, {}
                PNGAssetLibrary(script, fresh).prepare()
                self.assertEqual(generator.return_value.generate.call_count, 3)
            (fresh / 'kich_ban.json').write_text(json.dumps(script))
            rows = load_stills(fresh, complete=True)
            self.assertEqual(rows[0]['assets'], rows[1]['assets'])
            self.assertEqual(len(load_review_images(fresh, script, complete=True)), 3)
            with patch('png_assets.ImageAssetGenerator', side_effect=AssertionError('Reuse approved PNGs')), \
                    patch('backend.character_kit.pipeline.Service.vision', return_value={'passed': True, 'issues': []}):
                PNGAssetLibrary(script, fresh).prepare()

    def test_expression_in_later_phase_does_not_change_first_phase_or_identity(self):
        script = designed_shot()
        second = copy.deepcopy(script['phases'][0])
        second['id'] = 2
        script['phases'][0]['actions'][0].update(type='fade', motion='presentation', via=[])
        script['phases'].append(second)
        result = normalize_assets(script, {})
        self.assertEqual(result, normalize_assets(result, {}))
        self.assertEqual(result['assets'][0]['render_mode'], 'png')
        self.assertEqual([p['render_plan'][0]['render_mode'] for p in result['phases']], ['png', 'png'])
        second['actions'][0]['motion'] = 'articulated'
        result = normalize_assets(script, {})
        self.assertEqual([p['render_plan'][0]['render_mode'] for p in result['phases']], ['png', 'code'])
        self.assertEqual(result, normalize_assets(result, {}))
        self.assertEqual(result['phases'][0]['render_plan'][0]['asset_ids'], ['actor'])

    def test_static_group_is_one_image_and_dynamic_or_uploaded_groups_are_rejected(self):
        script = designed_shot()
        phase = script['phases'][0]
        phase['actions'] = [{'target': 'actor', 'type': 'fade', 'motion': 'presentation',
                             'from': {'opacity': 0}, 'to': {'opacity': 1}, 'start': 0, 'end': 1}]
        phase['scene_design']['layers'] = [{'id': 'whole_shot', 'asset_ids': ['actor', 'support', 'room'],
                                           'render_mode': 'png', 'description': 'Complete fixed arrangement.'}]
        self.assertEqual(design_errors(script), [])
        spec, = image_specs(script)
        self.assertFalse(spec['transparent'])
        self.assertIn('COMBINED STATIC LAYER', asset_prompt(script, spec, spec['base_pose']))
        from render_style import code_only_script
        for asset in script['assets']:
            asset['render_mode'] = 'code'
        self.assertFalse(code_only_script(script), 'Shot PNG choices override shared defaults')
        phase['actions'][0].update(type='morph', motion='expression', via=[{'pose': 'changed'}])
        self.assertTrue(design_errors(script))
        phase['actions'] = []
        script['assets'][2]['illustration_number'] = 1
        self.assertTrue(design_errors(script))

    def test_explicit_code_choice_and_stationary_actions_are_preserved(self):
        script = designed_shot()
        script['phases'][0]['scene_design']['layers'][0]['render_mode'] = 'code'
        result = normalize_assets(script, {})
        self.assertEqual(result['phases'][0]['render_plan'][0]['render_mode'], 'code')
        action = script['phases'][0]['actions'][0]
        action.update(type='move', motion='rigid', via=[], **{'from': {'x': 0}, 'to': {'x': 0}})
        self.assertEqual(motion_checks(script, 1), [])
        self.assertEqual(validate(script), [])

    def test_returning_action_has_middle_check_and_png_pose(self):
        script = designed_shot()
        check, = motion_checks(script, 1)
        self.assertTrue(check['expression'])
        self.assertIn(.5, check['sample_fractions'])
        actor = next(s for s in image_specs(script) if s['source_id'] == 'actor')
        self.assertEqual({p['description'] for p in actor['poses']}, {'neutral', 'changed'})
        script['phases'][0]['actions'][0]['via'] = 'invalid'
        self.assertTrue(any('via' in e for e in validate(script)))

    def test_same_id_review_does_not_bypass_changed_camera_recipe(self):
        script = designed_shot()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw = io.BytesIO()
            image = Image.new('RGBA', (32, 32), '#abcdfe')
            image.putpixel((0, 0), (0, 0, 0, 0))
            image.save(raw, format='PNG')
            file = root / 'fixture.png'
            file.write_bytes(raw.getvalue())
            with patch('png_assets.ImageAssetGenerator') as generator, \
                    patch('backend.character_kit.pipeline.Service.vision', return_value={'passed': True, 'issues': []}):
                generator.return_value.generate.return_value = file, {}
                PNGAssetLibrary(script, root).prepare()
                first = generator.return_value.generate.call_count
                changed = copy.deepcopy(script)
                changed['phases'][0]['scene_design']['camera']['elevation'] = 'low'
                PNGAssetLibrary(changed, root).prepare()
                self.assertGreater(generator.return_value.generate.call_count, first)

    def test_optional_reference_sheet_is_bounded_and_capability_gated(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'assets').mkdir()
            file = root / 'assets/a.png'
            Image.new('RGBA', (100, 100), '#aabbcc').save(file)
            rows = [{'id': 'actor', 'file': 'assets/a.png', 'sha256': hashlib.sha256(file.read_bytes()).hexdigest()}]
            request = Mock()
            with patch.dict(os.environ, {'MOTION_CANVAS_REFERENCE_IMAGES': '1', 'CODEX_SUPPORTS_REFERENCE_IMAGES': '0'}):
                self.assertEqual(mc.scene_reference_sheet(root, 1, rows, request)[0], [])
            with patch.dict(os.environ, {'MOTION_CANVAS_REFERENCE_IMAGES': '1', 'CODEX_SUPPORTS_REFERENCE_IMAGES': '1'}):
                images, status = mc.scene_reference_sheet(root, 1, rows, request)
                self.assertEqual(len(images), 1)
                with Image.open(io.BytesIO(base64.b64decode(images[0].split(',')[1]))) as sheet:
                    self.assertEqual(sheet.size, (320, 220))
                self.assertIn('labelled sheet', status)
                self.assertEqual(mc.scene_reference_sheet(root, 1, rows, lambda text: text)[0], [])
            request.assert_not_called()

    def test_reference_images_reach_the_existing_tsx_call_and_resume_adds_no_calls(self):
        from backend.test_motion_canvas import fake_compile
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            file = root / 'fixture.png'
            image = Image.new('RGBA', (32, 32), '#aabbcc')
            image.putpixel((0, 0), (0, 0, 0, 0))
            image.save(file)
            request = Mock(return_value=json.dumps({'code': 'fixture scene'}))
            with patch.dict(os.environ, {'MOTION_CANVAS_REFERENCE_IMAGES': '1', 'CODEX_SUPPORTS_REFERENCE_IMAGES': '1'}), \
                    patch('png_assets.ImageAssetGenerator') as generator, \
                    patch('backend.character_kit.pipeline.Service.vision', return_value={'passed': True, 'issues': []}), \
                    patch.object(mc, 'compile_scene', side_effect=fake_compile), \
                    patch.object(mc, 'check_page', return_value={'passed': True}):
                generator.return_value.generate.return_value = file, {}
                context = load_render_context('character-cartoon')
                mc.build_preview(designed_shot(), root, request, style_context=context)
                mc.build_preview(designed_shot(), root, request, style_context=context)
            request.assert_called_once()
            self.assertTrue(request.call_args.kwargs['reference_images'][0].startswith('data:image/png;base64,'))
            self.assertTrue((root / 'phase_1.decisions.json').is_file())

    def test_kit_motion_cue_is_checked_but_static_kit_receives_no_motion_requirement(self):
        script = designed_shot()
        script['assets'][0].update(animation_mode='kit_media', kit_id='a' * 32)
        phase = script['phases'][0]
        phase['actions'][0].update(type='fade', motion='presentation', via=[])
        phase['character_media'] = [{'assetId': 'actor', 'kind': 'motion', 'start': 0, 'end': 2}]
        check, = motion_checks(script, 1)
        self.assertEqual(check['action'], 'cue:0')
        self.assertTrue(check['kit_media'])
        phase['character_media'][0]['kind'] = 'pose'
        self.assertEqual(motion_checks(script, 1), [])


class ReturningActionBrowserTests(unittest.TestCase):
    def test_png_expression_checks_decoded_pixels_instead_of_source_changes(self):
        from PIL import ImageDraw, PngImagePlugin
        script = designed_shot()
        phase = script['phases'][0]
        phase['duration'] = 1
        phase['actions'][0].update(start=0, end=1)
        image = Image.new('RGBA', (96, 96))
        draw = ImageDraw.Draw(image)
        draw.ellipse((5, 5, 90, 90), fill='#eab877')
        draw.ellipse((55, 30, 65, 48), fill='#263845')
        def uri(picture, metadata=None):
            stream = io.BytesIO()
            picture.save(stream, format='PNG', pnginfo=metadata)
            return 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode('ascii')
        opened = uri(image)
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text('different-encoding', 'same visible pixels')
        same_pixels = uri(image, metadata)
        closed_image = image.copy()
        draw = ImageDraw.Draw(closed_image)
        draw.rectangle((55, 30, 65, 48), fill='#eab877')
        draw.line((55, 40, 65, 40), fill='#263845', width=2)
        code = '''import {makeScene2D, Node, Img} from '@motion-canvas/2d';
import {createRef, waitFor} from '@motion-canvas/core';
import {asset} from '@flip/assets';
export default makeScene2D(function* (view) {
  const opened = createRef<Img>(); const middle = createRef<Img>(); view.fill('#f8fafc');
  view.add(<Node key="subject:actor">
    <Img ref={opened} src={asset('open')} size={[240,240]}/>
    <Img ref={middle} src={asset('middle')} size={[240,240]} opacity={0}/>
  </Node>);
  yield* waitFor(.49); opened().opacity(0); middle().opacity(1);
  yield* waitFor(.05); middle().opacity(0); opened().opacity(1); yield* waitFor(.46);
});'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for middle, expected in ((uri(closed_image), True), (same_pixels, False)):
                compiled = mc.compile_scene(code, 1, root, assets={'open': opened, 'middle': middle})
                report = mc.run_tool(['node', str(mc.ROOT / 'frontend/scripts/check-motion-canvas.cjs')],
                    payload={'html': mc.scene_page(phase, compiled['bundle'], 'fixture'), 'root': str(root),
                             'duration': 1, 'motionChecks': motion_checks(script, 1)})
                self.assertEqual(report['passed'], expected, report)

    def test_expression_middle_is_checked_static_is_rejected_and_frames_are_saved(self):
        script = designed_shot()
        phase = script['phases'][0]
        phase['duration'] = 1
        phase['actions'][0].update(start=0, end=1)
        code = '''import {makeScene2D, Node, Circle} from '@motion-canvas/2d';
import {createRef, waitFor} from '@motion-canvas/core';
export default makeScene2D(function* (view) {
  const eye = createRef<Circle>();
  view.fill('#f8fafc');
  view.add(<Node key="subject:actor"><Circle size={200} fill="#edb96e"/>
    <Circle ref={eye} x={40} y={-20} size={30} fill="#222"/></Node>);
  ACTION
});'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for moving in (True, False):
                animation = 'yield* eye().scale.y(.05, .5); yield* eye().scale.y(1, .5);' if moving else 'yield* waitFor(1);'
                compiled = mc.compile_scene(code.replace('ACTION', animation), 1, root)
                page = mc.scene_page(phase, compiled['bundle'], 'fixture')
                review = root / 'checks' / str(moving)
                report = mc.run_tool(['node', str(mc.ROOT / 'frontend/scripts/check-motion-canvas.cjs')],
                                     payload={'html': page, 'root': str(root), 'duration': 1,
                                              'motionChecks': motion_checks(script, 1), 'reviewDir': str(review)})
                self.assertEqual(report['passed'], moving, report)
                self.assertIn(.5, [frame['t'] for frame in report['reviewFrames']])
                self.assertTrue(all((root / frame['file']).is_file() for frame in report['reviewFrames']))
                self.assertEqual(report['visualReview'], 'requires_frame_inspection')


if __name__ == '__main__':
    unittest.main()
