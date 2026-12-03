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
        for style in ('art-svg', 'character-cartoon', 'data-visualization'):
            context = load_render_style(style)
            self.assertEqual(context['render_engine'], 'motion-canvas')
            rules = script_planning_rules(style)
            self.assertIn('render_mode', rules)
            self.assertIn('render_reason', rules)
            self.assertNotIn('render-engine/svg', json.dumps(context))

    def test_old_scripts_obey_style_asset_policy_without_mutating_source(self):
        script = graphics_script()
        original = json.dumps(script)
        for style, expected in [('art-svg', 'code'), ('character-cartoon', 'png'), ('data-visualization', 'code')]:
            self.assertEqual(normalize_assets(script, {'id': style})['assets'][0]['render_mode'], expected)
        script['assets'][0]['render_mode'] = 'png'
        self.assertEqual(normalize_assets(script, {'id': 'data-visualization'})['assets'][0]['render_mode'], 'code')
        self.assertEqual(normalize_assets(script, {'id': 'art-svg'})['assets'][0]['render_mode'], 'code')
        self.assertEqual(normalize_assets(script, {'id': 'character-cartoon'})['assets'][0]['render_mode'], 'png')
        script['assets'][0].pop('render_mode')
        self.assertEqual(json.dumps(script), original)
