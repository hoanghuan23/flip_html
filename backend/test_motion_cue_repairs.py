"""Repair split character motion against its actual draft, without paid AI calls."""
import copy
import json
import os
import unittest
from unittest.mock import patch

import plant_kurzge as planner
from backend.test_scripts import planned_screenplay
from character_media import motion_cue_issues, validate_cues, validate_motion_cues


SOURCE = '\n'.join(
    f'Cảnh {i}: Hội thoại {i}\nHoạt ảnh: An và Bình ngồi trên ghế, Bình giơ tay giải thích.\n'
    'Audio: Bình: Sáng tạo nội dung cần đi đôi với trách nhiệm.'
    for i in range(1, 5))


def split_dialogue(*broken_phases):
    draft = planned_screenplay()
    draft['input_validated'] = True
    draft['assets'] = [
        {'id': name, 'name': name, 'category': 'character', 'description': 'Nhân vật ngồi trên ghế.',
         'animation_mode': 'kit_media', 'render_mode': 'png', 'kit_id': kit * 32}
        for name, kit in [('BINH', 'a'), ('AN', 'b')]]
    original = draft['phases'][0]
    draft['phases'] = []
    for i in range(1, 5):
        phase = copy.deepcopy(original)
        phase.update(id=i, name=f'Hội thoại {i}', duration=12)
        phase['actions'] = [{'target': 'BINH', 'type': 'morph', 'motion': 'articulated',
                             'from': {'pose': 'ngồi'}, 'via': [{'pose': 'giơ tay'}],
                             'to': {'pose': 'hạ tay'}, 'start': 7.8, 'end': 9.1}]
        cue = {'assetId': 'BINH', 'kind': 'pose', 'view': 'front',
               'description': 'Bình ngồi trên ghế, tay đặt trên đùi.', 'speech': 'narration',
               'continuity': {'start': 'sitting', 'end': 'sitting'}, 'interactions': []}
        motion = {**cue, 'kind': 'motion', 'start': 7.8, 'end': 9.1,
                  'description': 'Bình giơ tay lúc 7,8s, giải thích rồi hạ tay lúc 9,1s.'}
        beats = [motion]
        if i in broken_phases:
            beats = [{**cue, 'start': 7.8, 'end': 8.3, 'description': 'Bình giơ tay.'},
                     {**cue, 'start': 8.3, 'end': 9.1, 'description': 'Bình hạ tay.'}]
        phase['character_media'] = [
            {**cue, 'start': 0, 'end': 7.8},
            {'assetId': 'AN', 'kind': 'pose', 'view': 'front', 'start': 0, 'end': 12,
             'description': 'An ngồi nghe Bình.', 'continuity': {'start': 'sitting', 'end': 'sitting'},
             'interactions': []},
            *beats, {**cue, 'start': 9.1, 'end': 12}]
        draft['phases'].append(phase)
    draft['total_duration'] = 48
    return draft


def repair_reply(correct, *phase_ids):
    return {'patches': [{'phase_id': phase_id, 'asset_id': 'BINH', 'character_media': [
        cue for cue in correct['phases'][phase_id - 1]['character_media'] if cue['assetId'] == 'BINH']}
        for phase_id in phase_ids]}


def validate_characters(script):
    try:
        validate_cues(script)
        validate_motion_cues(script)
    except ValueError as error:
        return [str(error)]
    return []


@patch.dict(os.environ, {'SCRIPT_DETAILED_SINGLE_CALL': '1'})
class MotionCueRepairTests(unittest.TestCase):
    def test_phase_four_repairs_only_binh_and_preserves_the_authored_timeline(self):
        broken, correct = split_dialogue(4), split_dialogue()
        with patch.object(planner, 'request_text', side_effect=[
                json.dumps(broken), json.dumps(repair_reply(correct, 4))]) as ai:
            result = planner.generate_script(SOURCE, extra_validate=validate_characters)
        self.assertEqual(ai.call_count, 2)
        prompt = ai.call_args.args[0]
        self.assertNotIn('SCHEMA', prompt)
        context = json.loads(prompt.rsplit('\n', 1)[-1])
        self.assertEqual(context['targets'], [{'phase_id': 4, 'asset_id': 'BINH'}])
        self.assertEqual([p['id'] for p in context['phases']], [4])
        self.assertEqual(context['phases'][0]['actions'], broken['phases'][3]['actions'])
        self.assertEqual(context['phases'][0]['character_media'], broken['phases'][3]['character_media'])
        self.assertEqual(validate_characters(result), [])
        self.assertNotIn('input_validated', result)
        for before, after in zip(broken['phases'], result['phases']):
            self.assertEqual(before['actions'], after['actions'])
            self.assertEqual(after['duration'], 12)
            self.assertEqual([c for c in before['character_media'] if c['assetId'] == 'AN'],
                             [c for c in after['character_media'] if c['assetId'] == 'AN'])
        self.assertEqual(result['phases'][:3], context_phases(broken)[:3])
        self.assertEqual(result['assets'], broken['assets'])

    def test_all_broken_phases_share_one_repair_call(self):
        broken, correct = split_dialogue(2, 4), split_dialogue()
        with patch.object(planner, 'request_text', side_effect=[
                json.dumps(broken), json.dumps(repair_reply(correct, 2, 4))]) as ai:
            result = planner.generate_script(SOURCE, extra_validate=validate_characters)
        context = json.loads(ai.call_args.args[0].rsplit('\n', 1)[-1])
        self.assertEqual(context['targets'], [{'phase_id': i, 'asset_id': 'BINH'} for i in (2, 4)])
        self.assertEqual(ai.call_count, 2)
        self.assertEqual(validate_characters(result), [])

    def test_a_patch_that_still_splits_motion_is_revalidated_and_retried(self):
        broken, correct = split_dialogue(4), split_dialogue()
        with patch.object(planner, 'request_text', side_effect=[
                json.dumps(broken), json.dumps(repair_reply(broken, 4)),
                json.dumps(repair_reply(correct, 4))]) as ai:
            result = planner.generate_script(SOURCE, extra_validate=validate_characters)
        self.assertEqual(ai.call_count, 3)
        self.assertIn('targets', ai.call_args.args[0])
        self.assertEqual(validate_characters(result), [])

    def test_motion_discovered_after_json_and_text_repairs_gets_one_focused_attempt(self):
        broken, correct = split_dialogue(4), split_dialogue()
        broken['phases'][3]['narration'] = 1
        text_patch = {'patches': [{'phase_id': 4, 'field': 'narration', 'index': None,
                                   'value': correct['phases'][3]['narration']}]}
        with patch.object(planner, 'request_text', side_effect=[
                'invalid json', json.dumps(broken), json.dumps(text_patch),
                json.dumps(repair_reply(correct, 4))]) as ai:
            result = planner.generate_script(SOURCE, extra_validate=validate_characters)
        self.assertEqual(ai.call_count, 4)
        self.assertNotIn('SCHEMA', ai.call_args.args[0])
        self.assertEqual(validate_characters(result), [])

    def test_repeated_motion_failures_and_disabled_retries_remain_bounded(self):
        broken = split_dialogue(4)
        for retries, calls in ((0, 1), (2, 3)):
            replies = [json.dumps(broken)] + [json.dumps(repair_reply(broken, 4))] * retries
            with self.subTest(retries=retries), patch.object(planner, 'request_text', side_effect=replies) as ai:
                with self.assertRaisesRegex(ValueError, 'gom các nhịp'):
                    planner.generate_script(SOURCE, extra_validate=validate_characters, retries=retries)
                self.assertEqual(ai.call_count, calls)

    def test_unrelated_validation_errors_keep_the_full_generation_retry(self):
        broken = split_dialogue(4)
        with patch.object(planner, 'request_text', return_value=json.dumps(broken)) as ai:
            with self.assertRaisesRegex(ValueError, 'lỗi riêng'):
                planner.generate_script(SOURCE, extra_validate=lambda _: ['lỗi riêng'], retries=1)
        self.assertIn('SCHEMA', ai.call_args.args[0])

    def test_patch_scope_and_completeness_are_enforced_without_mutating_the_draft(self):
        broken, correct = split_dialogue(4), split_dialogue()
        original = copy.deepcopy(broken)
        valid = repair_reply(correct, 4)
        cases = [
            {'patches': []},
            repair_reply(correct, 3),
            {'patches': [*valid['patches'], *valid['patches']]},
            {'patches': [{**valid['patches'][0], 'actions': []}]},
            {'patches': [{**valid['patches'][0], 'character_media': []}]},
            {'patches': [{**valid['patches'][0], 'character_media': [{'assetId': 'AN'}]}]},
            {'patches': [{**valid['patches'][0], 'character_media': valid['patches'][0]['character_media'][1:]}]},
        ]
        for reply in cases:
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                planner._apply_motion_repairs(broken, reply, [(4, 'BINH')])
        self.assertEqual(broken, original)

    def test_real_view_changes_and_expression_actions_do_not_require_merging(self):
        for mode in ('expression', 'rigid', 'presentation'):
            draft = split_dialogue(4)
            draft['phases'][3]['actions'][0]['motion'] = mode
            self.assertEqual(motion_cue_issues(draft), [])
        draft = split_dialogue(4)
        draft['phases'][3]['character_media'][3]['view'] = 'side_right'
        self.assertEqual(motion_cue_issues(draft), [])


def context_phases(draft):
    """Normalize source-owned display fields exactly as an accepted first draft would."""
    with patch.object(planner, 'request_text', return_value=json.dumps(draft)):
        return planner.generate_script(SOURCE)['phases']
