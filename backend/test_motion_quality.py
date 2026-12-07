"""Physical-action regressions: legacy planning, opacity-only scenes and real joints."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from backend.test_scripts import screenplay
from motion_policy import motion_checks
from png_assets import image_specs, normalize_assets
from plant_kurzge import validate
import motion_canvas_motion as mc
from render_style import load_render_context


RIG = '''import {makeScene2D, Node, Rect, Circle} from '@motion-canvas/2d';
import {all, createRef, waitFor} from '@motion-canvas/core';
export default makeScene2D(function* (view) {
  const person = createRef<Node>();
  const arm = createRef<Node>();
  view.fill('#f8fafc');
  view.add(<Node key={'subject:CLOUD'} ref={person}>
    <Circle size={80} y={-130} fill={'#d5a779'}/>
    <Rect width={90} height={120} y={-30} fill={'#89583d'}/>
    <Node key={'elbow'} ref={arm} x={45} y={-80}>
      <Rect width={20} height={100} y={50} fill={'#89583d'}/>
    </Node>
  </Node>);
  MOTION
  yield* waitFor(.1);
});'''


class MotionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.script = screenplay()
        self.script['assets'][0].update(category='character', render_mode='png')

    def test_saved_walking_character_is_articulated_without_mutating_source(self):
        original = copy.deepcopy(self.script)
        result = normalize_assets(self.script, {'id': 'character-cartoon'})
        self.assertEqual(result['assets'][0]['render_mode'], 'code')
        self.assertNotIn('animation_mode', result['assets'][0])
        self.assertFalse(image_specs(result))
        self.assertEqual(self.script, original)
        check, = motion_checks(result, 1)
        self.assertTrue(check['articulated'])
        self.assertEqual((check['start'], check['end']), (0, 7.25))

    def test_png_rig_requires_a_user_supplied_kit(self):
        self.script['assets'][0]['animation_mode'] = 'rigged_png'
        self.assertTrue(any('người dùng cung cấp' in error for error in validate(self.script)))
        with self.assertRaisesRegex(ValueError, 'người dùng cung cấp'):
            normalize_assets(self.script, {'id': 'character-cartoon'})

    def test_rigid_transport_and_static_portrait_keep_png(self):
        for change in ('rigid', 'static'):
            script = copy.deepcopy(self.script)
            if change == 'rigid':
                script['phases'][0]['actions'][0]['motion'] = 'rigid'
            elif change == 'static':
                script['phases'][0]['actions'][0].update(type='fade', **{'from': {'opacity': 0}, 'to': {'opacity': 1}})
            self.assertEqual(normalize_assets(script, {'id': 'character-cartoon'})['assets'][0]['render_mode'], 'png')

    def test_pose_change_uses_geometry_but_editorial_dissolve_is_allowed(self):
        action = self.script['phases'][0]['actions'][0]
        action.update(type='morph', **{'from': {'pose': 'standing'}, 'to': {'pose': 'seated'}})
        self.assertEqual(normalize_assets(self.script, {'id': 'character-cartoon'})['assets'][0]['render_mode'], 'code')
        action['motion'] = 'presentation'
        self.assertEqual(motion_checks(self.script, 1), [])
        self.assertEqual(normalize_assets(self.script, {'id': 'character-cartoon'})['assets'][0]['render_mode'], 'png')

    def test_invalid_motion_mode_is_rejected(self):
        self.script['phases'][0]['actions'][0]['motion'] = 'crossfade-walking'
        self.assertTrue(any('motion phải' in e for e in validate(self.script)))

    def test_legacy_named_template_uses_code_for_physical_motion(self):
        from character_presets import load_character_presets
        self.script['assets'][0]['name'] = load_character_presets()['character']['name']
        self.assertEqual(normalize_assets(self.script, {'id': 'character-cartoon'})['assets'][0]['render_mode'], 'code')

    def test_final_scene_prompt_overrides_saved_sprite_guidance(self):
        script = normalize_assets(self.script, {'id': 'character-cartoon'})
        context = load_render_context('character-cartoon')
        context['skill'] = 'OLD: crossfade full-body PNG poses'
        prompt = mc.scene_prompt(script, 1, context, None)
        self.assertGreater(prompt.index('ACTION ANIMATION'), prompt.index('OLD:'))
        self.assertIn('subject:EXACT_ID', prompt)
        self.assertIn('"articulated": true', prompt)


class MotionBrowserTests(unittest.TestCase):
    def test_action_window_distinguishes_fades_sliding_and_connected_joints(self):
        script = screenplay()
        phase = script['phases'][0]
        phase['duration'] = 1
        phase['actions'][0].update(start=0, end=1)
        script['assets'][0]['category'] = 'character'
        checks = motion_checks(script, 1)
        cases = {
            'opacity only': ('yield* person().opacity(0.2, .9);', False),
            'rigid slide': ('yield* person().position.x(200, .9);', False),
            'articulated reach': ('yield* all(person().position.x(200, .9), arm().rotation(-75, .9));', True),
            'hidden joints': ('person().opacity(0); yield* arm().rotation(-75, .9);', False),
        }
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            for name, (animation, expected) in cases.items():
                with self.subTest(name=name):
                    bundle = mc.compile_scene(RIG.replace('MOTION', animation), 1, output)['bundle']
                    page = mc.scene_page(phase, bundle, 'test')
                    report = mc.run_tool(['node', str(mc.ROOT / 'frontend/scripts/check-motion-canvas.cjs')],
                        payload={'html': page, 'root': str(output), 'duration': 1,
                                 'motionChecks': checks, 'fpses': [24, 30, 60]})
                    self.assertEqual(report['passed'], expected, report)
                    self.assertEqual(len(report['motionReports']), 3)
                    if expected:
                        self.assertTrue(all(r['articulation'] for r in report['motionReports']))
                    else:
                        self.assertTrue(any('Action 0' in e for e in report['errors']), report)

    def test_child_wrapper_translation_does_not_count_as_articulation(self):
        script = screenplay()
        phase = script['phases'][0]
        phase['duration'] = 1
        phase['actions'][0].update(start=0, end=1)
        script['assets'][0]['category'] = 'character'
        code = RIG.replace("<Node key={'subject:CLOUD'} ref={person}>",
                           "<Node key={'subject:CLOUD'}><Node ref={person}>")
        code = code.replace('</Node>);', '</Node></Node>);')
        code = code.replace('MOTION', 'yield* person().position.x(200, .9);')
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            bundle = mc.compile_scene(code, 1, output)['bundle']
            report = mc.run_tool(['node', str(mc.ROOT / 'frontend/scripts/check-motion-canvas.cjs')],
                payload={'html': mc.scene_page(phase, bundle, 'test'), 'root': str(output),
                         'duration': 1, 'motionChecks': motion_checks(script, 1)})
            self.assertFalse(report['passed'], report)
            self.assertFalse(report['motionReports'][0]['articulation'])


if __name__ == '__main__':
    unittest.main()
