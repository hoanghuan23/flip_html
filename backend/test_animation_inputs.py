"""Motion Canvas receives exact PNG geometry, timing and continuity context."""
import json
import unittest

from backend.test_graphics import graphics_script
from motion_canvas_motion import scene_prompt
from png_assets import image_specs, normalize_assets
from render_style import load_render_style, script_planning_rules


class AnimationInputTests(unittest.TestCase):
    def test_png_manifest_and_pose_ids_reach_scene_code_prompt(self):
        script = graphics_script()
        script['phases'][0]['actions'][0].update(type='morph', **{
            'from': {'pose': 'small'}, 'to': {'pose': 'large'}})
        specs = image_specs(script)
        assets = [{'id': aid, 'size': [512, 512], 'visible_bbox': [20, 30, 400, 500]}
                  for a in specs for aid in [a['id'], *(p['id'] for p in a['poses'])]]
        prompt = scene_prompt(script, 1, load_render_style('character-cartoon'), 'KEEP_PREVIOUS_TSX', assets)
        for expected in ('CLOUD--pose-1', 'CLOUD--pose-2', 'visible_bbox', '@flip/assets',
                         'KEEP_PREVIOUS_TSX', '"duration": 1.5'):
            self.assertIn(expected, prompt)
        self.assertNotIn('data:image/', prompt)

    def test_every_style_plans_asset_modes_without_svg_engine(self):
        for style in ('character-cartoon', 'data-visualization', 'desktop-stickman-studio'):
            context = load_render_style(style)
            self.assertEqual(context['render_engine'], 'motion-canvas')
            rules = script_planning_rules(style)
            self.assertIn('render_mode', rules)
            self.assertIn('render_reason', rules)
            self.assertNotIn('render-engine/svg', json.dumps(context))

    def test_asset_choices_and_character_motion_policy_across_styles(self):
        script = graphics_script()
        for style in ('character-cartoon', 'data-visualization', 'desktop-stickman-studio'):
            context = {'id': style, 'asset_mode': 'code'}
            self.assertEqual(normalize_assets(script, context)['assets'][0]['render_mode'], 'png')
            for mode in ('png', 'code'):
                for category in ('object', 'character', 'background', 'ui', 'effect'):
                    with self.subTest(style=style, mode=mode, category=category):
                        script['assets'][0].update(render_mode=mode, category=category,
                                                   render_reason='AI chose this for this subject.')
                        # Exercise articulation, which previously overrode the AI choice.
                        script['phases'][0]['actions'][0]['motion'] = 'articulated'
                        original = json.dumps(script)
                        asset = normalize_assets(script, context)['assets'][0]
                        expected = 'code' if category == 'character' else mode
                        self.assertEqual(asset['render_mode'], expected)
                        self.assertEqual(asset['render_reason'], 'AI chose this for this subject.')
                        self.assertEqual(json.dumps(script), original)
            script = graphics_script()

    def test_planning_allows_per_asset_choices_even_with_old_code_style_context(self):
        context = load_render_style('data-visualization')
        context['asset_mode'] = 'code'
        rules = script_planning_rules(context)
        self.assertIn('Choose independently for other assets within the style capabilities', rules)
        self.assertNotIn('Every asset must use render_mode code', rules)

    def test_uploads_and_phase_events_are_kept_for_every_style(self):
        script = graphics_script()
        script['assets'][0].update(render_mode='png', illustration_number=1)
        script['phases'][0].update(background_image=1, illustration_events=[{'number': 1}])
        for style in ('desktop-stickman-studio', 'data-visualization'):
            result = normalize_assets(script, {'id': style, 'asset_mode': 'code'})
            for phase in result['phases']:
                self.assertEqual(phase['render_plan'][0]['render_mode'], 'png')
                phase.pop('render_plan')
            self.assertEqual(result, script)
