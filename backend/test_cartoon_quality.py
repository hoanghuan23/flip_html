import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from cartoon_review import VisualReviewMismatch, review_plan, review_scene
from character_media import pose_beats
from motion_canvas_motion import compile_scene, phase_resources
from render_style import load_render_style, script_planning_rules
from scene_design import composition_errors


def example():
    assets = [{'id': 'diagram', 'category': 'ui', 'render_mode': 'code'},
              {'id': 'presenter', 'category': 'character', 'render_mode': 'png'}]
    design = {'composition': {'focus': 'diagram', 'intent': 'Explain the order',
                              'regions': [{'asset_id': 'diagram', 'bounds': [20, 40, 500, 600]}]}}
    return {'assets': assets, 'phases': [
        {'id': i, 'duration': 6, 'actions': [], 'scene_design': design} for i in (1, 2)]}


class CartoonDesignTests(unittest.TestCase):
    def test_composition_keeps_anchors_and_regions_inside_the_stage(self):
        composition = example()['phases'][0]['scene_design']['composition']
        self.assertFalse(composition_errors(composition, {'diagram'}))
        composition['regions'][0]['bounds'] = [1500, 20, 500, 40]
        self.assertTrue(composition_errors(composition, {'diagram'}))
        composition['regions'][0]['bounds'] = [20, 40, 500, 600]
        composition['regions'][0]['anchor'] = [540, float('nan')]
        self.assertTrue(composition_errors(composition, {'diagram'}))

    def test_new_layout_is_reviewed_once_then_revisited_when_important(self):
        script = example()
        context = {'visual_design_rules': 'enabled'}
        self.assertEqual(review_plan(script, 1, context)['reasons'], ['bố cục đồ họa mới'])
        self.assertIsNone(review_plan(script, 2, context))
        self.assertIsNotNone(review_plan(script, 2, context, has_reference=True))
        self.assertIsNone(review_plan(script, 1, {}))

    def test_gaze_review_allows_three_quarter_and_keeps_other_checks(self):
        script = example()
        context = {
            'visual_design_rules': 'enabled',
            'visual_review_rules': (
                'Hướng nhìn đạt khi mặt quay ba phần tư về phía đối tượng; '
                'Chỉ fail khi nhìn chính diện rõ ràng hoặc quay ngược phía đối tượng. '
                'Không để close-up cắt mất phụ đề.'
            ),
        }
        instructions = review_plan(script, 1, context)['instructions']
        self.assertIn('ba phần tư về phía đối tượng', instructions)
        self.assertIn('Chỉ fail khi nhìn chính diện rõ ràng', instructions)
        self.assertIn('Không để close-up cắt mất phụ đề', instructions)

    def test_each_page_has_a_held_frame_before_it_disappears(self):
        script = example()
        phase = script['phases'][0]
        phase.update(duration=17.4, actions=[
            {'target': 'diagram', 'type': 'fade', 'start': .378261, 'end': .983478,
             'from': {'opacity': 0}, 'to': {'opacity': 1}},
            {'target': 'diagram', 'type': 'fade', 'start': 8.321739, 'end': 8.7,
             'from': {'opacity': 1}, 'to': {'opacity': 0}},
            {'target': 'second', 'type': 'fade', 'start': 8.7, 'end': 9.305217,
             'from': {'opacity': 0}, 'to': {'opacity': 1}},
        ])
        visual = review_plan(script, 1, {'visual_design_rules': 'enabled'})
        self.assertTrue(any(5.4 < time < 8.321739 for time in visual['times']))
        self.assertTrue(any(13.5 < time < 17.4 for time in visual['times']))
        intent = json.loads(visual['instructions'].split('\n')[-1])
        self.assertEqual(intent['actions'], phase['actions'])
        self.assertIn('blank frame before a planned reveal', visual['instructions'])

    def test_many_pages_and_overlapping_actions_keep_every_hold(self):
        script = example()
        phase = script['phases'][0]
        phase.update(duration=24, actions=[
            {'target': 'diagram', 'type': 'fade', 'start': start, 'end': start + 1}
            for start in range(0, 24, 3)
        ] + [{'target': 'presenter', 'type': 'fade', 'start': .5, 'end': 1.5}])
        visual = review_plan(script, 1, {'visual_design_rules': 'enabled'})
        for start in range(0, 24, 3):
            self.assertTrue(any(start + 1.5 < time < start + 3 for time in visual['times']))

    def test_cartoon_guidance_is_loaded_once_and_uses_the_normal_resource_contract(self):
        with patch.dict('os.environ', {'VIDEO_CARTOON_QUALITY': '1'}):
            context = load_render_style('character-cartoon')
        script = example()
        planning = script_planning_rules(context)
        self.assertEqual(planning.count('scene_design.composition'), 1)
        self.assertIn('điểm nhìn chính', planning.lower())
        self.assertIn('Cartoon', planning)
        self.assertTrue(phase_resources(script, script['phases'][0], context, [], {}, {})['cartoon'])
        self.assertNotIn('cartoon', phase_resources(script, script['phases'][0], {}, [], {}, {}))

    def test_compiles_native_cartoon_components_with_the_existing_compiler(self):
        code = '''import {makeScene2D} from '@motion-canvas/2d';
import {waitFor} from '@motion-canvas/core';
import {CartoonText, CartoonCard, CartoonArrow, CartoonIcon} from '@flip/cartoon';
export default makeScene2D(function* (view) {
    view.add(<CartoonText text="Giải thích" role="title" y={-220} />);
    view.add(<CartoonCard key="subject:diagram" width={420} height={156}
                label="Kết quả" value="42" surface="#eef9fc" outline="#26486a" ink="#192848"/>);
    view.add(<CartoonArrow from={[-250, 120]} to={[180, 120]} color="#12636c" />);
    view.add(<CartoonIcon path="M -10 0 L 5 10 L 10 -10 Z" fill="#12636c" />);
    yield* waitFor(1);
});'''
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            result = compile_scene(code, 1.0, root, code_only=True, cartoon=True)
            self.assertTrue((root / result['bundle']).is_file())
            with self.assertRaisesRegex(ValueError, 'Only named imports'):
                compile_scene(code, 1.0, root, code_only=True)

    def test_selected_review_defers_without_vision_and_rejects_confirmed_defect(self):
        visual = {'reasons': ['bố cục chủ đạo'], 'times': [0], 'instructions': 'Inspect the layout.'}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            Image.new('RGB', (160, 90), 'white').save(root / 'start.png')
            report = {'reviewFrames': [{'t': 0, 'file': 'start.png'}]}
            with patch('motion_canvas_motion.reference_options', return_value={'supported': False}):
                review_scene(root, root, report, visual, None, None)
            self.assertEqual(report['cartoonReview']['status'], 'needs_review')
            response = json.dumps({'passed': False, 'summary': 'Chữ chạm mặt nhân vật.', 'issues': [
                {'target': 'diagram', 'severity': 'error', 'detail': '0s: dời chữ khỏi mặt.'}]})
            with patch('motion_canvas_motion.reference_options', return_value={'supported': True}):
                with self.assertRaisesRegex(VisualReviewMismatch, 'dời chữ'):
                    review_scene(root, root, report, visual, None, lambda *args, **kw: response)


class CartoonMotionTests(unittest.TestCase):
    def test_middle_pose_keeps_cue_relative_time(self):
        phase = {'actions': [{'target': 'presenter', 'type': 'morph', 'start': 2, 'end': 4,
                             'from': {'pose': 'point'}, 'via': [{'pose': 'bend elbow'}],
                             'to': {'pose': 'lower hand'}}]}
        cue = {'assetId': 'presenter', 'start': 2, 'end': 4}
        self.assertEqual(pose_beats(phase, cue), [{'at': 0, 'pose': 'point'},
                                                {'at': 1, 'pose': 'bend elbow'},
                                                {'at': 2, 'pose': 'lower hand'}])
        script = example()
        cue.update(kind='motion', description='Thu tay về trước bụng')
        script['phases'][0].update(actions=phase['actions'], character_media=[cue])
        self.assertIsNone(review_plan(script, 1, {}))
        self.assertIsNotNone(review_plan(script, 1, {'character_motion_rules': 'enabled'}))
