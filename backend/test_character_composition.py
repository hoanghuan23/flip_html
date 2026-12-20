"""Offline ownership planning, handoffs, continuity and saved-plan reuse."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from character_composition import apply_plan, prepare_composition, validate_plan
from character_media import composition_for_cue, review_failure_detail
from token_usage import collect_usage, track_request


def interval(asset='PHONE', owner='actor', start=0., end=1., relation='held'):
    return {'assetId': asset, 'owner': owner, 'relation': relation, 'start': start, 'end': end}


def state(start='sitting', end='sitting'):
    return {'start': start, 'end': end, 'instruction': 'Giữ tư thế và tay cầm qua các cue.'}


def fixture():
    script = {'assets': [
        {'id': 'xeko', 'category': 'character', 'animation_mode': 'kit_media', 'kit_id': 'a' * 32},
        {'id': 'BG_ROOM', 'name': 'Phòng', 'category': 'background', 'description': 'Giường trong phòng.'},
        {'id': 'UI', 'name': 'Điện thoại và thông báo', 'category': 'ui',
         'description': 'Khung điện thoại và thông báo.'}],
        'phases': [{'id': 1, 'duration': 4, 'description': 'BG_ROOM và UI',
            'voiceover': 'Lời đọc nguyên bản.', 'actions': [], 'character_media': [
                {'assetId': 'xeko', 'kind': 'pose', 'view': 'side_right', 'description': 'Ngồi cầm điện thoại', 'start': 0, 'end': 2},
                {'assetId': 'xeko', 'kind': 'motion', 'view': 'side_right', 'description': 'Gãi đầu rồi bấm', 'start': 2, 'end': 4}]}]}
    plan = {'objects': [
        {'id': 'UI', 'name': 'Thông báo', 'category': 'ui', 'render_mode': 'code',
         'description': 'Chỉ biểu tượng mất mạng, không vẽ điện thoại.'},
        {'id': 'PHONE', 'name': 'Điện thoại', 'category': 'prop', 'render_mode': 'code',
         'description': 'Điện thoại đen màn hình trơn.'}], 'cues': [
        {'phaseId': 1, 'cueIndex': i, 'continuity': state(), 'interactions': [
            interval(), interval('BG_ROOM', 'scene', relation='support')]}
        for i in range(2)]}
    return script, plan


def static_fixture(support='HAMMOCK'):
    props = [support, 'UMBRELLA', 'TABLE', 'COCONUT']
    script = {'assets': [
        {'id': 'actor', 'category': 'character', 'name': 'Người que', 'kit_id': 'a' * 32,
         'animation_mode': 'kit_media', 'render_mode': 'png'},
        {'id': 'BG', 'name': 'Bối cảnh', 'category': 'background', 'render_mode': 'png',
         'description': 'Chỉ môi trường.'},
        *({'id': aid, 'name': aid, 'category': 'object', 'render_mode': 'png',
           'description': 'Thiết kế ' + aid} for aid in props)], 'phases': []}
    plan = {'objects': [], 'cues': [], 'static_composites': [{
        'actorId': 'actor', 'phaseIds': [1, 2], 'assetIds': props,
        'description': f'Nhân vật nghỉ trên {support}, cạnh ô và bàn có dừa, giữ nguyên ngoại hình gốc.'}]}
    for pid in (1, 2):
        script['phases'].append({'id': pid, 'duration': 3, 'description': 'BG ' + ' '.join(props),
            'camera': {'motion': 'static' if pid == 1 else 'zoom', 'detail': 'Chỉ camera thay đổi.'},
            'actions': [], 'character_media': [{'assetId': 'actor', 'kind': 'pose',
                'view': 'front', 'description': 'Nghỉ ngơi.' if pid == 1 else 'Giữ nguyên khi camera zoom.',
                'start': 0, 'end': 3}]})
        plan['cues'].append({'phaseId': pid, 'cueIndex': 0, 'continuity': state('supine', 'supine'),
            'interactions': [interval(aid, 'scene', relation='support' if aid == support else 'independent')
                             for aid in props]})
    return script, plan


class CompositionTests(unittest.TestCase):
    def test_seated_gestures_share_a_sheet_when_supports_stay_fixed(self):
        from character_composition import separate_scene_assets
        script, _ = fixture()
        phase = script['phases'][0]
        phase.update(camera={'motion': 'static'}, scene_design={'shot_id': 'desk'})
        phase['actions'] = [dict(target='xeko', type='morph', motion='articulated', start=0, end=4)]
        for cue in phase['character_media']:
            cue.update(kind='motion', continuity=state(),
                       interactions=[interval('BG_ROOM', 'scene', relation='support')])
        joined, = separate_scene_assets(script)['phases'][0]['character_media']
        self.assertEqual((joined['start'], joined['end']), (0, 4))
        self.assertIn('Gãi đầu', joined['description'])
        phase['character_media'][1]['interactions'].append(interval())
        self.assertEqual(len(separate_scene_assets(script)['phases'][0]['character_media']), 2)

    def test_scene_only_gaps_are_independent_and_ambiguous_gaps_fail(self):
        script, plan = fixture()
        plan['cues'][0]['interactions'] = [
            interval('BG_ROOM', 'scene', .2, .4, 'support'),
            interval('BG_ROOM', 'scene', .6, .8, 'support'),
            interval('UI', 'scene', .45, 1, 'support')]
        fixed = validate_plan(script, plan)
        gaps = sorted((i['assetId'], i['start'], i['end']) for i in fixed['cues'][0]['interactions']
                      if i['relation'] == 'independent')
        self.assertEqual(gaps, [('BG_ROOM', 0, .2), ('BG_ROOM', .4, .6),
                                ('BG_ROOM', .8, 1), ('UI', 0, .45)])
        self.assertEqual(validate_plan(script, fixed), fixed)
        self.assertEqual(len(plan['cues'][0]['interactions']), 3)
        for bad in ([interval(start=.2)], [interval(end=.5), interval(owner='scene', start=.7)],
                    [interval('UI', 'scene', 0, .7, 'support'), interval('UI', 'scene', .6, 1, 'support')]):
            plan['cues'][0]['interactions'] = bad
            with self.assertRaisesRegex(ValueError, 'Phase 1, cue 0'):
                validate_plan(script, plan)

    def test_morph_gets_motion_while_expression_and_rigid_poses_stay_static(self):
        from character_composition import separate_scene_assets
        script, _ = fixture()
        phase = script['phases'][0]
        phase['duration'] = 4.01
        phase['actions'] = [dict(target='xeko', type='morph', start=.4, end=1.6, note='Gập cổ.')]
        for mode, expected in [('expression', 'pose'), ('rigid', 'pose'), ('articulated', 'motion')]:
            phase['actions'][0]['motion'] = mode
            cues = separate_scene_assets(script)['phases'][0]['character_media']
            self.assertEqual(cues[0]['kind'], expected)
            self.assertEqual(cues[1]['end'], 4.01)
        self.assertIn('Gập cổ.', cues[0]['description'])
        self.assertEqual(phase['character_media'][0]['kind'], 'pose')

    def test_fixed_scenery_stays_separate_across_camera_phases_and_retime(self):
        from png_assets import image_specs
        for support in ('HAMMOCK', 'SOFA', 'DESK_CHAIR'):
            with self.subTest(support=support), tempfile.TemporaryDirectory() as temporary:
                script, plan = static_fixture(support)
                plan.pop('static_composites')
                original = copy.deepcopy(script)
                request = Mock(return_value=json.dumps(plan))
                result = prepare_composition(script, temporary, request=request)
                self.assertEqual(script, original)
                self.assertEqual({a['id'] for a in image_specs(result)},
                                 {'BG', support, 'UMBRELLA', 'TABLE', 'COCONUT'})
                contracts = [composition_for_cue(result, phase, phase['character_media'][0])
                             for phase in result['phases']]
                self.assertEqual(contracts[0], contracts[1])
                self.assertEqual(contracts[0]['included_assets'], [])
                self.assertNotIn('static_composite', contracts[0])
                prepare_composition(result, temporary, request=request)
                retimed = copy.deepcopy(script)
                for phase in retimed['phases']:
                    phase['duration'] *= 2
                    phase['character_media'][0]['end'] *= 2
                prepare_composition(retimed, temporary, request=request)
                self.assertEqual(request.call_count, 1)

    def test_resolved_legacy_group_splits_furniture_and_keeps_held_prop(self):
        from png_assets import image_specs
        script, plan = static_fixture()
        script = apply_plan(script, validate_plan(script, plan))
        for phase in script['phases']:
            cue = phase['character_media'][0]
            next(item for item in cue['interactions'] if item['assetId'] == 'UMBRELLA')['relation'] = 'held'
        with tempfile.TemporaryDirectory() as temporary:
            request = Mock()
            result = prepare_composition(script, temporary, request=request)
            request.assert_not_called()
            cue = result['phases'][0]['character_media'][0]
            contract = composition_for_cue(result, result['phases'][0], cue)
            self.assertNotIn('static_composite', cue)
            self.assertEqual([row['id'] for row in contract['included_assets']], ['UMBRELLA'])
            self.assertEqual({a['id'] for a in image_specs(result)}, {'BG', 'HAMMOCK', 'TABLE', 'COCONUT'})

    def test_camera_actions_and_presentation_reveals_allow_fixed_composite(self):
        script, plan = static_fixture()
        members = plan['static_composites'][0]['assetIds'] + ['actor']
        script['phases'][0]['actions'] = [
            {'target': aid, 'type': 'fade', 'motion': 'presentation', 'from': {'opacity': 0},
             'to': {'opacity': 1}, 'start': i * .1, 'end': .6 + i * .1} for i, aid in enumerate(members)]
        script['phases'][1]['actions'] = [
            {'target': aid, 'type': 'scale', 'from': {'scale': 1.15}, 'to': {'scale': .72},
             'start': 0, 'end': 3} for aid in members]
        result = apply_plan(script, validate_plan(script, plan))
        with tempfile.TemporaryDirectory() as temporary:
            prepare_composition(result, temporary, request=lambda _: self.fail('Already resolved'))
        script['phases'][1]['actions'][0]['to']['scale'] = .5
        with self.assertRaises(ValueError):
            validate_plan(script, plan)

    def test_rebuilding_legacy_group_preserves_pose_edit_without_replanning(self):
        script, plan = static_fixture()
        result = apply_plan(script, validate_plan(script, plan))
        with tempfile.TemporaryDirectory() as temporary:
            result['phases'][1]['camera']['detail'] = 'Zoom xa hơn.'
            prepare_composition(result, temporary, request=lambda _: self.fail('Camera does not change pose'))
            result['phases'][1]['character_media'][0]['description'] = 'Ngồi dậy.'
            request = Mock()
            updated = prepare_composition(result, temporary, request=request)
            request.assert_not_called()
            self.assertEqual(updated['phases'][1]['character_media'][0]['description'], 'Ngồi dậy.')
            self.assertFalse(updated['character_static_composites'])

    def test_grouped_prop_keeps_file_when_another_scene_needs_it_independently(self):
        from png_assets import image_specs
        script, plan = static_fixture()
        script['assets'].append({'id': 'OTHER_BG', 'name': 'Khác', 'category': 'background',
                                 'render_mode': 'png', 'description': 'Nền khác.'})
        script['phases'].append({'id': 3, 'duration': 2, 'description': 'OTHER_BG UMBRELLA',
                                 'actions': [], 'background_image': 'OTHER_BG'})
        result = apply_plan(script, validate_plan(script, plan))
        self.assertEqual({a['id'] for a in image_specs(result)}, {'BG', 'OTHER_BG', 'UMBRELLA'})

    def test_static_group_rejects_dynamic_ownership_motion_and_uploaded_background(self):
        for defect in ('motion', 'travel', 'prop_animation', 'handoff', 'posture', 'view', 'upload'):
            with self.subTest(defect=defect):
                script, plan = static_fixture()
                if defect == 'motion':
                    script['phases'][0]['character_media'][0]['kind'] = 'motion'
                elif defect == 'travel':
                    script['phases'][0]['actions'] = [{'target': 'actor', 'type': 'move',
                                                       'from': {'x': 0}, 'to': {'x': 100}}]
                elif defect == 'prop_animation':
                    script['phases'][0]['actions'] = [{'target': 'COCONUT', 'type': 'rotate',
                                                       'from': {'angle': 0}, 'to': {'angle': 30}}]
                elif defect == 'handoff':
                    plan['cues'][0]['interactions'][0]['end'] = .5
                elif defect == 'posture':
                    plan['cues'][0]['continuity']['end'] = 'sitting'
                elif defect == 'view':
                    script['phases'][1]['character_media'][0]['view'] = 'side_right'
                else:
                    script['assets'][1]['illustration_number'] = 1
                    for phase in script['phases']:
                        phase['background_image'] = 1
                with self.assertRaises(ValueError):
                    validate_plan(script, plan)

    def test_splits_phone_ui_preserves_source_and_assigns_objects_per_cue(self):
        script, plan = fixture()
        original = copy.deepcopy(script)
        resolved = apply_plan(script, validate_plan(script, plan))
        self.assertEqual(script, original)
        self.assertEqual(resolved['phases'][0]['voiceover'], original['phases'][0]['voiceover'])
        self.assertEqual(resolved['phases'][0]['actions'], original['phases'][0]['actions'])
        cue = resolved['phases'][0]['character_media'][1]
        contract = composition_for_cue(resolved, resolved['phases'][0], cue)
        self.assertEqual([row['id'] for row in contract['included_assets']], ['PHONE'])
        self.assertEqual([row['id'] for row in contract['external_assets']], ['BG_ROOM', 'UI'])
        self.assertEqual(contract['continuity']['start'], 'sitting')
        self.assertIn('không vẽ điện thoại', contract['external_assets'][1]['description'])

    def test_books_maps_and_umbrellas_are_included_while_ball_is_separate(self):
        script, plan = fixture()
        for aid in ('BOOK', 'MAP', 'UMBRELLA', 'BALL'):
            plan['objects'].append({'id': aid, 'name': aid, 'category': 'prop', 'render_mode': 'code', 'description': aid})
        for row in plan['cues']:
            row['interactions'].extend(interval(aid) for aid in ('BOOK', 'MAP', 'UMBRELLA'))
            row['interactions'].append(interval('BALL', 'scene', relation='independent'))
        resolved = apply_plan(script, validate_plan(script, plan))
        contract = composition_for_cue(resolved, resolved['phases'][0], resolved['phases'][0]['character_media'][0])
        self.assertEqual({row['id'] for row in contract['included_assets']}, {'PHONE', 'BOOK', 'MAP', 'UMBRELLA'})
        self.assertIn('BALL', {row['id'] for row in contract['external_assets']})

    def test_pickup_putdown_and_storage_have_one_owner_at_each_interval(self):
        script, plan = fixture()
        plan['cues'][0]['interactions'] = [interval(owner='scene', end=.25),
            interval(start=.25, end=.75), interval(owner='scene', start=.75)]
        plan['cues'][1]['interactions'] = [interval(end=.5),
            interval(owner='hidden', start=.5, relation='stored')]
        resolved = apply_plan(script, validate_plan(script, plan))
        self.assertEqual(resolved['phases'][0]['character_media'][0]['kind'], 'motion')
        for row in plan['cues']:
            for t in (0, .24, .25, .49, .5, .74, .75, .99):
                self.assertEqual(sum(item['start'] <= t < item['end'] for item in row['interactions']), 1)
        bad = copy.deepcopy(plan)
        bad['cues'][0]['interactions'][1]['start'] = .2
        with self.assertRaisesRegex(ValueError, 'chồng'):
            validate_plan(script, bad)

    def test_pose_jump_and_unknown_assets_are_rejected_before_images(self):
        script, plan = fixture()
        plan['cues'][1]['continuity']['start'] = 'standing'
        with self.assertRaisesRegex(ValueError, 'không liên tục'):
            validate_plan(script, plan)
        plan['cues'][1]['continuity']['start'] = 'sitting'
        plan['cues'][0]['interactions'][0]['assetId'] = 'MISSING'
        with self.assertRaisesRegex(ValueError, 'không hợp lệ'):
            validate_plan(script, plan)

    def test_fixed_support_requires_empty_generated_background_and_all_cues(self):
        script, plan = fixture()
        plan['objects'].extend([
            {'id': 'BED', 'name': 'Giường', 'category': 'prop', 'render_mode': 'code', 'description': 'Giường gỗ cố định.'},
            {'id': 'BG_ROOM', 'name': 'Phòng', 'category': 'background', 'render_mode': 'png',
             'description': 'Phòng trống, không vẽ giường.'}])
        for row in plan['cues']:
            row['interactions'] = [interval('BED', relation='support')]
        validate_plan(script, plan)
        plan['cues'][1]['interactions'] = []
        with self.assertRaisesRegex(ValueError, 'toàn bộ cue'):
            validate_plan(script, plan)
        plan['cues'][1]['interactions'] = [interval('BED', relation='support')]
        script['assets'][1]['illustration_number'] = 1
        with self.assertRaisesRegex(ValueError, 'ảnh nền tải lên'):
            validate_plan(script, plan)

    def test_support_cannot_travel_with_actor(self):
        script, plan = fixture()
        plan['objects'].append({'id': 'CHAIR', 'name': 'Ghế', 'category': 'prop',
                                'render_mode': 'code', 'description': 'Ghế.'})
        for row in plan['cues']:
            row['interactions'] = [interval('CHAIR', relation='support')]
        script['phases'][0]['actions'] = [{'target': 'xeko', 'type': 'move', 'from': {'x': 0}, 'to': {'x': 100}}]
        with self.assertRaisesRegex(ValueError, 'di chuyển cả cụm'):
            validate_plan(script, plan)

    def test_changed_background_recipe_does_not_reuse_an_old_review_blindly(self):
        from unittest.mock import patch
        import io
        from PIL import Image
        from png_assets import PNGAssetLibrary
        script, plan = fixture()
        plan['objects'].append({'id': 'BG_ROOM', 'name': 'Phòng', 'category': 'background',
            'description': 'Phòng với vị trí đồ vật đã thay đổi.', 'render_mode': 'png'})
        resolved = apply_plan(script, validate_plan(script, plan))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            # Same asset ID/default pose is insufficient evidence that its old
            # pixels follow the updated object ownership contract.
            (root / 'asset_previews.json').write_text('{}')
            image = io.BytesIO()
            Image.new('RGB', (32, 32), 'blue').save(image, format='PNG')
            source = root / 'generated.png'
            source.write_bytes(image.getvalue())
            with patch('asset_review.load_review_images', side_effect=AssertionError('Old review must not bypass new recipe')), \
                    patch('png_assets.ImageAssetGenerator') as generator, \
                    patch('character_media.prepare_media', return_value=([], {})):
                generator.return_value.generate.return_value = source, {}
                PNGAssetLibrary(resolved, root, style_context={}).prepare()
                self.assertEqual(generator.return_value.generate.call_count, 1)
                prompt = generator.return_value.generate.call_args.args[0]
                self.assertIn('Phòng với vị trí đồ vật đã thay đổi.', prompt)

    def test_saved_plan_reuses_calls_and_usage_but_changed_action_replans(self):
        script, plan = fixture()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            def response(prompt):
                with track_request() as record:
                    record({'usage': {'input_tokens': 100, 'output_tokens': 10, 'cached_input_tokens': 0}})
                return json.dumps(plan)
            request = Mock(side_effect=response)
            with collect_usage(root, 'images', lambda **event: None):
                first = prepare_composition(script, root, request=request)
            usage = (root / 'token_usage.json').read_bytes()
            with collect_usage(root, 'images', lambda **event: None):
                second = prepare_composition(script, root, request=request)
            self.assertEqual(first, second)
            self.assertEqual(request.call_count, 1)
            self.assertEqual((root / 'token_usage.json').read_bytes(), usage)
            retimed = copy.deepcopy(script)
            retimed['phases'][0]['audio'] = {'src': 'assets/audio/fixture.wav'}
            retimed['phases'][0]['duration'] *= .7
            for cue in retimed['phases'][0]['character_media']:
                cue['start'] *= .7
                cue['end'] *= .7
            prepare_composition(retimed, root, request=request)
            self.assertEqual(request.call_count, 1, 'Audio retiming must reuse the composition plan')
            script['phases'][0]['character_media'][1]['description'] = 'Bấm rồi cất điện thoại'
            prepare_composition(script, root, request=request)
            self.assertEqual(request.call_count, 2)

    def test_invalid_plan_gets_one_bounded_repair_without_publishing_partial_contract(self):
        script, plan = fixture()
        bad = copy.deepcopy(plan)
        bad['cues'][1]['continuity']['start'] = 'standing'
        with tempfile.TemporaryDirectory() as temporary:
            request = Mock(side_effect=[json.dumps(bad), json.dumps(plan)])
            prepare_composition(script, Path(temporary), request=request)
            self.assertEqual(request.call_count, 2)
            self.assertIn('VALIDATION ERROR', request.call_args.args[0])
        with tempfile.TemporaryDirectory() as temporary:
            request = Mock(return_value=json.dumps(bad))
            with self.assertRaisesRegex(ValueError, 'không liên tục'):
                prepare_composition(script, Path(temporary), request=request)
            self.assertEqual(request.call_count, 2)
            self.assertFalse((Path(temporary) / 'character_composition.json').exists())

    def test_grouped_errors_include_visual_reason_without_warning_noise(self):
        detail = review_failure_detail({'passed': False, 'summary': 'Thiếu điện thoại.',
            'technical_issues': [{'target': str(i), 'severity': 'error', 'detail': 'Bị cắt.'} for i in range(1, 11)] +
                [{'target': '1', 'severity': 'warning', 'detail': 'Điểm mờ.'}]})
        self.assertEqual(detail, 'Khung 1–10: Bị cắt. Thiếu điện thoại.')


if __name__ == '__main__':
    unittest.main()
