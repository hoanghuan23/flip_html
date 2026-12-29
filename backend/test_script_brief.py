"""Offline regression tests for reference material plus an adaptation brief."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import plant_kurzge as planner
from backend.script_worker import run as run_worker
from backend.test_script_agent import task_for, write, validate, complete
from backend.test_scripts import planned_screenplay
from script_analysis import document_footer, parse_detailed, split_input, split_visual_source
from script_brief import brief_timing_errors, parse_script_brief


MATERIAL = ('# Báo cáo kết quả\n'
            'Đơn vị thử nghiệm giảm thời gian chờ từ 5 phút xuống 2 phút.\n'
            '## Phần 1: Kết quả\n'
            'Lời thoại: Người tham gia nói: “Hãy đăng ký ngay”.\n'
            'Nhãn “Bấm ở đây” trong tài liệu cũ đã được gỡ bỏ.\n'
            'Nguồn: https://example.org/report')
REQUEST = ('Từ nội dung trên viết kịch bản “Mai hỏi về kết quả, Nam giải thích '
           'số liệu. 60 giây, chỉ dùng thông tin trong bài”.')
INPUT = 'Nội dung bài báo:\n\n' + MATERIAL + '\n\n' + REQUEST


def draft_at(seconds):
    draft = planned_screenplay()
    draft['total_duration'] = draft['phases'][0]['duration'] = seconds
    draft['phases'][0]['actions'][0]['end'] = seconds
    draft['phases'][0]['voiceover'] = 'Mai: Kết quả thế nào?\nNam: Thời gian chờ giảm từ năm phút xuống hai phút.'
    return draft


class BriefParsingTests(unittest.TestCase):
    def test_article_is_reference_not_locked_scene_speech_or_visual_instructions(self):
        brief = parse_script_brief(INPUT)
        self.assertEqual(brief.material, MATERIAL)
        self.assertEqual(brief.instructions, REQUEST)
        self.assertTrue(brief.adaptation)
        self.assertTrue(brief.source_only)
        self.assertEqual(brief.target_seconds, 60)
        self.assertEqual(parse_detailed(INPUT), [])
        self.assertEqual(split_input(INPUT), (INPUT, ''))
        self.assertEqual(split_visual_source(INPUT), (REQUEST, ''))
        self.assertEqual(document_footer(INPUT), REQUEST)

    def test_multiple_topics_formats_and_request_positions(self):
        cases = [
            ('## **Tài liệu nguồn:**\n' + MATERIAL + '\n\n**Yêu cầu:**\n' + REQUEST, 60),
            ('Yêu cầu: Viết đối thoại 1,5 phút; chỉ dùng nội dung đã cung cấp.\n\n'
             'Văn bản nguồn:\n' + MATERIAL, 90),
            (MATERIAL + '\n\nDựa trên tài liệu trên, tạo kịch bản 45 giây.', 45),
            ('Bài viết:\n' + MATERIAL + '\n\nHãy viết kịch bản đối thoại dài 45 giây.', 45),
            ('Source material:\n' + MATERIAL + '\n\nRequest: Write a dialogue, 2 minutes; '
             'only use the provided material.', 120),
            (MATERIAL + '\n\nBased on the above report, create a dialogue, 30 seconds.', 30),
        ]
        for text, seconds in cases:
            with self.subTest(text=text):
                brief = parse_script_brief(text)
                self.assertEqual(brief.material, MATERIAL)
                self.assertEqual(brief.target_seconds, seconds)
                self.assertEqual(parse_detailed(text), [])

    def test_source_quotes_and_event_durations_are_not_production_constraints(self):
        text = ('Tài liệu nguồn:\nMột cuộc gọi kéo dài 90 giây. Người gọi nói: '
                '“Chỉ dùng thông tin trong bài”.\n\nYêu cầu: Giải thích sự việc.')
        brief = parse_script_brief(text)
        self.assertFalse(brief.source_only)
        self.assertIsNone(brief.target_seconds)
        for duration in ('30–60 giây', '30 - 60 giây', '60 giây, mỗi cảnh 10 giây'):
            with self.subTest(duration=duration):
                self.assertIsNone(parse_script_brief(
                    'Tài liệu nguồn:\nMột báo cáo.\nYêu cầu: Video ' + duration).target_seconds)

    def test_direct_video_brief_enforces_total_length_without_reading_event_durations(self):
        brief = parse_script_brief('Tạo video đồ họa bản đồ 2D dài khoảng 60 giây.\nMột sự kiện kéo dài 90 giây.')
        self.assertEqual(brief.target_seconds, 60)
        self.assertIsNone(parse_script_brief('Sự kiện kéo dài 60 giây.\nHãy giải thích sự kiện.').target_seconds)

    def test_existing_authored_script_and_narration_are_unchanged(self):
        text = 'Cảnh 1: Kết quả\nHoạt ảnh: Biểu đồ hiện ra.\nAudio: Kết quả đã cải thiện.'
        self.assertFalse(parse_script_brief(text).adaptation)
        self.assertEqual(parse_detailed(text)[0]['voiceover'], 'Kết quả đã cải thiện.')
        self.assertEqual(split_input('Mô tả: Biểu đồ.\nAudio: Lời đọc nguyên văn.'),
                         ('Biểu đồ.', 'Lời đọc nguyên văn.'))

    def test_scenes_explicitly_authored_in_request_still_lock_boundaries(self):
        text = ('Tài liệu nguồn:\n' + MATERIAL + '\n\nYêu cầu: Giữ đúng cảnh sau.\n'
                'Cảnh 1: Kết luận\nHoạt ảnh: Một biểu đồ xuất hiện.\nAudio: Kết quả cải thiện.')
        sources = parse_detailed(text)
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]['name'], 'Kết luận')
        self.assertEqual(sources[0]['voiceover'], 'Kết quả cải thiện.')


@patch.dict(os.environ, {'VIDEO_AI_BACKEND': 'http'})
class BriefPipelineTests(unittest.TestCase):
    def test_http_adapts_material_without_research_or_preserving_quotes(self):
        for kind in ('topic', 'legacy', 'detailed_script', 'general_script'):
            accepted = json.dumps({'valid': True, 'reason': '', 'topic': 'Kết quả', 'input_type': kind})
            with self.subTest(kind=kind), patch.object(planner, 'research_topic') as research, \
                    patch.object(planner, 'request_text', side_effect=[accepted, json.dumps(draft_at(60))]) as ai:
                result = planner.generate_script(INPUT)
                research.assert_not_called()
                self.assertEqual(ai.call_count, 2)
                self.assertEqual(result['input_type'], 'general_script')
                self.assertEqual(result['research'], {'status': 'not_required', 'sources': []})
                self.assertEqual(result['production_notes'], REQUEST)
                self.assertNotIn('source', result['phases'][0])
                prompt = ai.call_args.args[0]
                self.assertIn(MATERIAL, prompt)
                self.assertIn(REQUEST, prompt)
                self.assertIn('60 giây tổng cộng', prompt)
                self.assertIn('15 giây', prompt)
                self.assertNotIn('VOICEOVER NGUỒN', prompt)
                self.assertEqual(result['phases'][0]['voiceover'], draft_at(60)['phases'][0]['voiceover'])

    def test_duration_is_repaired_after_normalization(self):
        long = draft_at(60)
        long['phases'][0]['voiceover'] = ' '.join(['Từ'] * 300)
        accepted = json.dumps({'valid': True, 'reason': '', 'topic': 'Kết quả'})
        with patch.object(planner, 'request_text', side_effect=[
                accepted, json.dumps(long), json.dumps(draft_at(60))]) as ai:
            result = planner.generate_script(INPUT)
        self.assertEqual(ai.call_count, 3)
        self.assertEqual(result['total_duration'], 60)
        self.assertIn('Thời lượng sau chuẩn hóa', ai.call_args.args[0])

    def test_duration_mismatch_is_not_accepted_when_retries_run_out(self):
        accepted = json.dumps({'valid': True, 'reason': '', 'topic': 'Kết quả'})
        for seconds in (7, 80):
            with self.subTest(seconds=seconds), patch.object(planner, 'request_text', side_effect=[
                    accepted, json.dumps(draft_at(seconds))]):
                with self.assertRaisesRegex(ValueError, 'yêu cầu 60 giây'):
                    planner.generate_script(INPUT, retries=0)

    def test_duration_tolerance_allows_fifteen_seconds_and_rejects_more(self):
        brief = parse_script_brief(INPUT)
        self.assertEqual(brief_timing_errors(draft_at(75), brief), [])
        self.assertTrue(brief_timing_errors(draft_at(75.01), brief))

    def test_source_only_prevents_topic_and_map_research_and_url_rejection_fallback(self):
        with patch.object(planner, 'research_topic') as research:
            value, lookup = planner.prepare_script_research(
                'topic', INPUT, map_style=True, saved_step=lambda _n, _i, compute: compute(),
                stage=lambda _s: None)
        self.assertEqual(value['status'], 'not_required')
        self.assertFalse(lookup)
        research.assert_not_called()
        rejected = {'valid': False, 'reason': 'Nguồn thiếu thông tin cần thiết.', 'topic': ''}
        self.assertFalse(planner._can_defer_source_backed_rejection(INPUT, rejected))
        with patch.object(planner, 'request_text', return_value=json.dumps(rejected)) as ai:
            with self.assertRaisesRegex(planner.InputRejectedError, 'thiếu thông tin'):
                planner.generate_script(INPUT)
        ai.assert_called_once()

    def test_codex_uses_same_brief_research_policy_and_timing_validator(self):
        task = task_for(INPUT)
        with patch.object(planner, 'research_topic') as research:
            task.call('script_write', {'version': 0, 'classification': {
                'valid': True, 'reason': '', 'topic': 'Kết quả', 'input_type': 'topic'}})
        research.assert_not_called()
        self.assertEqual(task.kind, 'general_script')
        self.assertFalse(task.requires_research_read)
        draft = {**draft_at(80), 'input_validated': True}
        write(task, draft)
        report = validate(task)
        self.assertFalse(report['valid'])
        self.assertIn('yêu cầu 60 giây', report['errors'][0]['message'])
        task.call('script_write', {'version': task.version, 'patches': [
            {'op': 'replace', 'path': '/phases/0/duration', 'value': 60},
            {'op': 'replace', 'path': '/phases/0/actions/0/end', 'value': 60}]})
        self.assertTrue(validate(task)['valid'])
        result = complete(task)
        self.assertEqual(result['total_duration'], 60)
        self.assertEqual(result['production_notes'], REQUEST)
        self.assertNotIn('voiceoverText', result)

    def test_agent_timing_report_explains_why_shorter_speech_still_needs_a_timeline_edit(self):
        task = task_for(INPUT)
        task.call('script_write', {'version': 0, 'classification': {
            'valid': True, 'reason': '', 'topic': 'Kết quả', 'input_type': 'general_script'}})
        draft = {**draft_at(60), 'input_validated': True}
        draft['phases'][0]['voiceover'] = ' '.join(['Từ'] * 300)
        write(task, draft)
        report = validate(task)
        self.assertFalse(report['valid'])
        self.assertGreater(report['timing']['phases'][0]['speech_seconds'], 80)
        task.call('script_write', {'version': task.version, 'patches': [
            {'op': 'replace', 'path': '/phases/0/voiceover',
             'value': draft_at(60)['phases'][0]['voiceover']}]})
        report = validate(task)
        self.assertFalse(report['valid'])
        timing = report['timing']
        self.assertEqual(timing['maximum_seconds'], 75)
        phase = timing['phases'][0]
        self.assertEqual(phase['path'], '/phases/0')
        self.assertGreater(phase['duration_seconds'], 80)
        self.assertLess(phase['speech_seconds'], 10)
        self.assertEqual(phase['visual_end_seconds'], 60)
        self.assertEqual(phase['minimum_content_seconds'], 60)
        task.call('script_write', {'version': task.version, 'patches': [
            {'op': 'replace', 'path': '/phases/0/duration', 'value': 60}]})
        self.assertTrue(validate(task)['valid'])
        self.assertEqual(complete(task)['total_duration'], 60)

    def test_exhausted_agent_keeps_the_last_validator_cause_and_version(self):
        with tempfile.TemporaryDirectory() as directory:
            task = task_for(INPUT, retries=0, diagnostics_dir=directory)
            task.call('script_write', {'version': 0, 'classification': {
                'valid': True, 'reason': '', 'topic': 'Kết quả', 'input_type': 'general_script'}})
            write(task, {**draft_at(80), 'input_validated': True})
            report = validate(task)
            task.call('script_write', {'version': task.version, 'patches': [
                {'op': 'replace', 'path': '/phases/0/duration', 'value': 60},
                {'op': 'replace', 'path': '/phases/0/actions/0/end', 'value': 60}]})
            with self.assertRaisesRegex(ValueError, 'yêu cầu 60 giây'):
                validate(task)
            with self.assertRaisesRegex(ValueError, f'version={report["version"]}'):
                task.result()
            saved = json.loads((Path(directory) / 'script_agent_report.json').read_text())
            self.assertEqual(saved['version'], report['version'])
            self.assertFalse(saved['valid'])
            self.assertIn('yêu cầu 60 giây', saved['failure'])

    def test_worker_publishes_an_adaptation_without_reparsing_article_as_scenes(self):
        accepted = json.dumps({'valid': True, 'reason': '', 'topic': 'Kết quả', 'input_type': 'general_script'})
        with tempfile.TemporaryDirectory() as directory, patch.multiple(
                planner, API_URL='fixture', API_KEY='fixture', MODEL='fixture'):
            root = Path(directory)
            (root / 'input.txt').write_text(INPUT, encoding='utf-8')
            with patch.object(planner, 'request_text', side_effect=[accepted, json.dumps(draft_at(60))]), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                run_worker(root)
            self.assertEqual(json.loads(output.getvalue().splitlines()[-1]), {'status': 'succeeded'})
            saved = json.loads((root / 'kich_ban.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['total_duration'], 60)
            self.assertEqual(saved['production_notes'], REQUEST)
