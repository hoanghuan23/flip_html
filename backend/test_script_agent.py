"""Offline contract tests. All model/transport responses are fixtures, never live AI."""
import copy
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import plant_kurzge as planner
from backend import codex_cli
from backend.codex_script_session import ScriptAgentSession, require_script_tools
from backend.script_agent import ScriptTask, apply_patches
from backend.test_scene_design import designed_shot
from backend.test_script_planning import SOURCE, accepted_draft
from backend.test_scripts import planned_screenplay
from render_style import load_render_style, script_planning_rules
from token_usage import capture_calls, collect_usage, track_request, usage_task


def task_for(text=SOURCE, **overrides):
    args = dict(original=text, sources=planner.parse_detailed(text), prompt_suffix='',
                style_context=None, uploads=(), extra_validate=None, finalize=None,
                saved_step=lambda _name, _identity, compute: compute(), map_style=False,
                map_cache=None, whiteboard_presenter=False, stage=lambda _name: None,
                retries=2)
    args.update(overrides)
    return ScriptTask(text, **args)


def write(task, draft):
    return task.call('script_write', {'version': task.version, 'draft': draft})


def validate(task):
    return task.call('script_validate', {'version': task.version})


def complete(task):
    task.call('script_complete', {'version': task.version})
    return task.result()


class ScriptCandidateTests(unittest.TestCase):
    def test_python_normalization_is_stable_across_a_later_semantic_edit(self):
        task = task_for()
        draft = accepted_draft()
        draft['assets'][0]['id'] = 'Mây trắng'
        for phase in draft['phases']:
            for action in phase['actions']:
                action['target'] = 'Mây trắng'
            for note in phase['annotations']:
                note['target'] = 'Mây trắng'
        write(task, draft)
        report = validate(task)
        self.assertTrue(report['valid'], report)
        self.assertEqual(report['asset_id_map'], {'Mây trắng': 'May_trang'})
        before = copy.deepcopy(task.accepted)
        task.call('script_write', {'version': task.version, 'patches': [
            {'op': 'replace', 'path': '/phases/0/narration', 'value': 'Một ghi chú mới.'}]})
        self.assertTrue(validate(task)['valid'])
        after = complete(task)
        before['phases'][0]['narration'] = 'Một ghi chú mới.'
        self.assertEqual(after, before)

    def test_missing_top_level_data_can_be_added_without_replacing_existing_scenes(self):
        draft = accepted_draft()
        assets = draft.pop('assets')
        patched = apply_patches(draft, [{'op': 'add', 'path': '/assets', 'value': assets}], [])
        self.assertEqual(patched['phases'], draft['phases'])
        self.assertEqual(patched['assets'], assets)

    def test_python_restores_source_and_timing_without_another_model_request(self):
        task = task_for()
        draft = accepted_draft()
        for phase in draft['phases']:
            phase.update(name='A paraphrased title', duration=.1)
            for action in phase['actions']:
                action.update(start=0, end=.1)
            for field in ('caption', 'narration', 'annotations', 'sound', 'duration_status'):
                phase.pop(field)
        write(task, draft)
        report = validate(task)
        self.assertTrue(report['valid'], report)
        result = complete(task)
        self.assertEqual([p['name'] for p in result['phases']], ['Mây xuất hiện', 'Quan sát'])
        self.assertEqual(result['phases'][0]['voiceover'], 'Mây trắng đi qua.')
        self.assertGreater(result['total_duration'], .2)
        self.assertNotIn('input_validated', result)
        self.assertNotIn('visual_requirements', result)
        self.assertEqual(planner.validate_generated(result, require_voiceover=True), [])

    def test_local_repair_keeps_other_scenes_and_rejects_full_rewrite(self):
        text = 'Cảnh 1: Diễn xuất\nHoạt ảnh: Nhân vật mỉm cười.\nAudio: Nhân vật mỉm cười.'
        task = task_for(text)
        draft = designed_shot()
        draft['input_validated'] = True
        draft['phases'][0]['name'] = 'Diễn xuất'
        del draft['phases'][0]['description']
        write(task, draft)
        report = validate(task)
        self.assertFalse(report['valid'])
        self.assertEqual(task.allowed_paths, ['/phases/0/description'])
        preserved = copy.deepcopy(task.draft['phases'][0]['actions'])
        with self.assertRaisesRegex(ValueError, 'chỉ sửa phần lỗi'):
            write(task, accepted_draft())
        with self.assertRaisesRegex(ValueError, 'ngoài phạm vi'):
            task.call('script_write', {'version': task.version, 'patches': [
                {'op': 'replace', 'path': '/title', 'value': 'Other story'}]})
        task.call('script_write', {'version': task.version, 'patches': [
            {'op': 'add', 'path': '/phases/0/description', 'value': 'Nhân vật đứng và mỉm cười.'}]})
        self.assertTrue(validate(task)['valid'])
        self.assertEqual(complete(task)['phases'][0]['actions'], preserved)
        self.assertEqual(task.repairs, 1)

    def test_completion_requires_latest_validated_version(self):
        task = task_for()
        write(task, accepted_draft())
        with self.assertRaisesRegex(ValueError, 'validate'):
            complete(task)
        first_version = task.version
        self.assertTrue(validate(task)['valid'])
        with self.assertRaisesRegex(ValueError, 'version='):
            task.call('script_complete', {'version': first_version - 1})
        task.call('script_write', {'version': task.version, 'patches': [
            {'op': 'replace', 'path': '/phases/0/description', 'value': ''}]})
        with self.assertRaisesRegex(ValueError, 'validate'):
            complete(task)
        self.assertFalse(validate(task)['valid'])

    def test_patches_are_atomic_and_cannot_replace_all_scenes(self):
        draft = accepted_draft()
        original = copy.deepcopy(draft)
        with self.assertRaises((ValueError, KeyError)):
            apply_patches(draft, [{'op': 'replace', 'path': '/title', 'value': 'Changed'},
                                  {'op': 'replace', 'path': '/missing/key', 'value': 'bad'}], [])
        self.assertEqual(draft, original)
        for path in ('', '/', '/phases', '/assets', '/phases/-1/description'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                apply_patches(draft, [{'op': 'replace', 'path': path, 'value': []}], [])

    def test_read_manifest_rejects_paths_and_bounds_output(self):
        task = task_for()
        for resource in ('../input.txt', '/etc/passwd', 'presets', 'storage'):
            with self.assertRaisesRegex(ValueError, 'manifest'):
                task.call('script_read', {'resource': resource})
        for limit in (-1, 0, 16001, True):
            with self.assertRaises(ValueError):
                task.call('script_read', {'resource': 'input', 'limit': limit})
        result = task.call('script_read', {'resource': 'input', 'limit': 12})
        self.assertEqual(result['text'], SOURCE[:12])
        self.assertEqual(result['next_offset'], 12)
        with self.assertRaisesRegex(ValueError, 'tham số'):
            task.call('script_read', {'resource': 'input', 'filename': '/etc/passwd'})
        with self.assertRaisesRegex(ValueError, 'phạm vi'):
            task.call('exec_command', {'cmd': 'cat /etc/passwd'})

    def test_retry_budget_never_accepts_invalid_script(self):
        task = task_for(retries=0)
        draft = accepted_draft()
        draft.pop('input_validated')
        write(task, draft)
        self.assertFalse(validate(task)['valid'])
        task.call('script_write', {'version': task.version, 'patches': [
            {'op': 'add', 'path': '/input_validated', 'value': True}]})
        with self.assertRaisesRegex(ValueError, 'hết số vòng'):
            validate(task)
        with self.assertRaisesRegex(ValueError, 'hết số vòng'):
            task.result()

    def test_incomplete_task_reports_the_actual_validator_error(self):
        task = task_for(extra_validate=lambda _script: [
            'Kit mặc định của An không có trong thư viện nhân vật.'])
        write(task, accepted_draft())
        self.assertFalse(validate(task)['valid'])
        with self.assertRaisesRegex(codex_cli.CodexError, 'Kit mặc định của An'):
            task.result()

    def test_incomplete_task_without_validation_keeps_completion_error(self):
        task = task_for()
        write(task, accepted_draft())
        with self.assertRaisesRegex(codex_cli.CodexError, 'chưa hoàn tất'):
            task.result()

    def test_refusal_does_not_generate_a_new_script(self):
        task = task_for('Một vài số liệu rời rạc')
        report = task.call('script_write', {'version': 0, 'classification': {
            'valid': False, 'reason': 'Cần ý nghĩa và đơn vị số liệu.', 'topic': '',
            'input_type': 'general_script'}})
        self.assertTrue(report['rejected'])
        with self.assertRaisesRegex(planner.InputRejectedError, 'đơn vị'):
            task.result()
        self.assertIsNone(task.draft)

    def test_topic_research_remains_python_owned_and_runs_once(self):
        task = task_for('Vì sao có mưa?')
        research = {'status': 'unverified', 'sources': [], 'summary': 'Hơi nước ngưng tụ.'}
        classification = {'valid': True, 'reason': '', 'topic': 'Mưa', 'input_type': 'topic'}
        with patch.object(planner, 'research_topic', return_value=research) as lookup:
            task.call('script_write', {'version': 0, 'classification': classification})
            with self.assertRaisesRegex(ValueError, 'Đọc context'):
                write(task, {**planned_screenplay(), 'input_validated': True})
            context = task.call('script_read', {'resource': 'context'})
            self.assertEqual(json.loads(context['text'])['research'], research)
            write(task, {**planned_screenplay(), 'input_validated': True})
            self.assertTrue(validate(task)['valid'])
            self.assertEqual(complete(task)['research'], research)
        lookup.assert_called_once()

    def test_context_pagination_cannot_skip_research(self):
        task = task_for('Vì sao có mưa?')
        research = {'status': 'unverified', 'sources': [], 'summary': 'Hơi nước. ' * 2000}
        with patch.object(planner, 'research_topic', return_value=research):
            task.call('script_write', {'version': 0, 'classification': {
                'valid': True, 'reason': '', 'topic': 'Mưa', 'input_type': 'topic'}})
        task.call('script_read', {'resource': 'context', 'offset': 999999})
        with self.assertRaisesRegex(ValueError, 'Đọc context'):
            write(task, {**planned_screenplay(), 'input_validated': True})
        offset = 0
        while offset is not None:
            offset = task.call('script_read', {'resource': 'context', 'offset': offset, 'limit': 8000})['next_offset']
        write(task, {**planned_screenplay(), 'input_validated': True})

    def test_context_tiny_pages_are_coalesced_to_preserve_tool_budget(self):
        task = task_for('Vì sao có mưa?')
        research = {'status': 'unverified', 'sources': [], 'summary': 'Hơi nước. ' * 2000}
        with patch.object(planner, 'research_topic', return_value=research):
            task.call('script_write', {'version': 0, 'classification': {
                'valid': True, 'reason': '', 'topic': 'Mưa', 'input_type': 'topic'}})
        first = task.call('script_read', {'resource': 'context', 'limit': 100})
        self.assertGreater(len(first['text']), 100)
        self.assertEqual(task.read_count, 1)

    def test_unsupported_style_requirements_are_rejected_before_research(self):
        context = load_render_style('data-visualization')
        text = 'Nhân vật cần khẩu hình đúng từng âm vị.'
        task = task_for(text, style_context=context)
        with patch.object(planner, 'research_topic') as lookup:
            report = task.call('script_write', {'version': 0, 'classification': {
                'valid': True, 'reason': '', 'topic': 'Ví dụ', 'input_type': 'topic',
                'visual_requirements': [{'subject': 'character', 'group': 'mouth',
                                         'mode': 'phoneme', 'source': text}]}})
        self.assertTrue(report['rejected'])
        lookup.assert_not_called()

    def test_deadline_and_tool_budget_are_terminal(self):
        task = task_for()
        task.deadline = 0
        with self.assertRaisesRegex(ValueError, 'ngân sách'):
            task.call('script_read', {'resource': 'input'})
        with self.assertRaisesRegex(ValueError, 'ngân sách'):
            task.result()
        task = task_for()
        task.max_tool_calls = 1
        task.call('script_read', {'resource': 'input', 'limit': 1})
        with self.assertRaisesRegex(ValueError, 'ngân sách'):
            task.call('script_read', {'resource': 'input', 'limit': 1})

    def test_final_postprocessing_errors_are_repaired_before_completion(self):
        def finalize(script):
            if script['phases'][0]['narration'] != 'Đã sửa.':
                raise ValueError('Bổ sung ghi chú còn thiếu.')
            script['character_voices'] = {'Bình': 'voice-pinned'}
        task = task_for(finalize=finalize)
        write(task, accepted_draft())
        self.assertIn('ghi chú', validate(task)['errors'][0]['message'])
        task.call('script_write', {'version': task.version, 'patches': [
            {'op': 'replace', 'path': '/phases/0/narration', 'value': 'Đã sửa.'}]})
        self.assertTrue(validate(task)['valid'])
        self.assertEqual(complete(task)['character_voices'], {'Bình': 'voice-pinned'})

    def test_all_registered_styles_keep_their_planning_contract(self):
        for style in ('character-cartoon', 'data-visualization', 'storytelling-cartoon-2d',
                      'animated-map-infographics-2d'):
            with self.subTest(style=style):
                context = load_render_style(style)
                rules = script_planning_rules(context)
                task = task_for(style_context=context, prompt_suffix=rules)
                self.assertIn(context.get('planning_rules', ''), task.rules)
                self.assertIn(rules.replace(planner.MOTION_RULES, ''), task.rules)
                self.assertEqual(context, task.context)


FAKE_SCRIPT_SERVER = r'''
import copy, json, sys

def receive():
    return json.loads(sys.stdin.readline())

def send(value):
    print(json.dumps(value), flush=True)

message=receive()
assert message['method']=='initialize'
assert message['params']['capabilities']['experimentalApi'] is True
send({'id':message['id'],'result':{}})
assert receive()['method']=='initialized'
message=receive()
p=message['params']
assert message['method']=='thread/start'
assert p['isolatedDynamicTools'] is True and p['ephemeral'] is True
assert p['sandbox']=='read-only' and p['approvalPolicy']=='never'
assert p['environments'] == []
assert isinstance(p['baseInstructions'], str) and isinstance(p['developerInstructions'], str)
assert {t['name'] for t in p['dynamicTools']}=={'script_read','script_write','script_validate','script_complete'}
send({'id':message['id'],'result':{'thread':{'id':'script-thread'}}})
message=receive()
assert message['method']=='turn/start'
send({'id':message['id'],'result':{'turn':{'id':'script-turn'}}})
seq=0

def tool(name,args,success=True):
    global seq
    seq+=1
    send({'id':str(seq),'method':'item/tool/call','params':{
        'threadId':'script-thread','turnId':'script-turn','callId':str(seq),
        'tool':name,'arguments':args}})
    reply=receive()
    assert reply['id']==str(seq), reply
    assert reply['result']['success'] is success, reply
    return json.loads(reply['result']['contentItems'][0]['text']) if success else reply['result']

draft=json.loads(sys.argv[1])
draft['phases'][0]['description']=''
version=tool('script_write',{'version':0,'draft':draft})['version']
tool('script_complete',{'version':version},False)
report=tool('script_validate',{'version':version})
assert not report['valid']
version=report['version']
tool('script_write',{'version':version-1,'patches':[{
    'op':'replace','path':'/phases/0/description','value':'Mây trắng trôi ngang.'}]},False)
version=tool('script_write',{'version':version,'patches':[{
    'op':'replace','path':'/phases/0/description','value':'Mây trắng trôi ngang.'}]})['version']
report=tool('script_validate',{'version':version})
assert report['valid'], report
tool('script_complete',{'version':report['version']})
send({'method':'item/agentMessage/delta','params':{'threadId':'script-thread','delta':'never-log-this'}})
for _ in range(2):
    send({'method':'thread/tokenUsage/updated','params':{'threadId':'script-thread','turnId':'script-turn',
        'tokenUsage':{'total':{'inputTokens':123,'cachedInputTokens':100,'outputTokens':40}}}})
send({'method':'turn/completed','params':{'threadId':'script-thread','turn':{'id':'script-turn','status':'completed'}}})
sys.stdin.read()
'''


class ScriptTransportTests(unittest.TestCase):
    def test_one_isolated_turn_repairs_with_python_and_counts_usage_once(self):
        actual_popen = subprocess.Popen
        launched = []

        def popen(command, **kwargs):
            if command[0] != 'codex-test':
                return actual_popen(command, **kwargs)
            launched.append(command)
            return actual_popen([sys.executable, '-u', '-c', FAKE_SCRIPT_SERVER,
                                 json.dumps(accepted_draft())], **kwargs)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calls = []
            with (patch.dict(os.environ, {'VIDEO_AI_BACKEND': 'codex-cli', 'CODEX_SCRIPT_AGENT': '1',
                                         'CODEX_CLI_TIMEOUT_SECONDS': '5'}),
                  patch('backend.codex_script_session.require_script_tools'),
                  patch.object(codex_cli, 'executable', return_value='codex-test'),
                  patch.object(codex_cli, 'check_login'),
                  patch.object(codex_cli.subprocess, 'Popen', side_effect=popen),
                  patch.object(planner, 'request_text', side_effect=AssertionError('Legacy/model request called')),
                  capture_calls('script', calls.append),
                  collect_usage(root, 'script', lambda **_event: None)):
                result = planner.generate_script(SOURCE, diagnostics_dir=root)
            self.assertEqual(len(launched), 1)
            self.assertEqual(planner.validate_generated(result, require_voiceover=True), [])
            usage = json.loads((root / 'token_usage.json').read_text())['script']
            self.assertEqual((usage['requests'], usage['input_tokens'], usage['cached_input_tokens'],
                              usage['output_tokens']), (1, 123, 100, 40))
            self.assertEqual(usage['tool_calls'], 7)
            self.assertEqual(usage['unknown_model_steps_requests'], 1)
            self.assertEqual(len(calls), 1)
            call = calls[0]
            self.assertEqual(call['agent_metrics']['validation_rounds'], 2)
            self.assertEqual(call['agent_metrics']['semantic_repairs'], 1)
            self.assertEqual(call['agent_metrics']['turns'], 1)
            events = (root / 'script_agent_events.jsonl').read_text()
            self.assertNotIn('never-log-this', events)
            self.assertNotIn('NỘI DUNG ĐẦU VÀO', events)

    def test_unknown_server_request_is_rejected_and_stops_the_turn(self):
        task = task_for()
        session = ScriptAgentSession(task)
        session.thread_id, session.turn_id = 'script-thread', 'script-turn'
        sent = []
        session.send = sent.append
        session.handle_event({'id': 'unexpected', 'method': 'execCommand/approval', 'params': {}})
        self.assertEqual(sent[0]['error']['code'], -32601)
        self.assertEqual(sent[1]['method'], 'turn/interrupt')
        self.assertTrue(session.turn_done.is_set())

    def test_unsupported_cli_fails_without_starting_a_model(self):
        require_script_tools.cache_clear()
        with patch('backend.codex_script_session.subprocess.run',
                   return_value=subprocess.CompletedProcess([], 1)), \
                self.assertRaisesRegex(codex_cli.CodexError, 'CODEX_SCRIPT_AGENT=0'):
            require_script_tools('old-codex-test')

    def test_isolation_protocol_error_has_actionable_message(self):
        message = codex_cli.cli_error('explicit isolation requires a fresh ephemeral thread')
        self.assertIn('CODEX_SCRIPT_AGENT=0', message)

    def test_revoked_token_has_authentication_message(self):
        message = codex_cli.cli_error('401 Unauthorized token_revoked')
        self.assertIn('chưa đăng nhập', message)

    def test_capability_probe_is_local_and_cached(self):
        require_script_tools.cache_clear()

        def schema(command, **_kwargs):
            self.assertEqual(command[1:4], ['app-server', 'generate-json-schema', '--experimental'])
            path = Path(command[-1]) / 'v2'
            path.mkdir()
            (path / 'ThreadStartParams.json').write_text(json.dumps({'properties': {
                'dynamicTools': {}, 'isolatedDynamicTools': {}}}))
            return subprocess.CompletedProcess(command, 0)

        with patch('backend.codex_script_session.subprocess.run', side_effect=schema) as run:
            require_script_tools('offline-probe-test')
            require_script_tools('offline-probe-test')
        run.assert_called_once()

    def test_worker_preserves_upload_finalization_in_the_agent_validator(self):
        from backend.script_worker import run

        def fixture(_prompt, task):
            draft = accepted_draft()
            draft['phases'][1]['background_image'] = 1
            write(task, draft)
            self.assertTrue(validate(task)['valid'], task.report)
            return complete(task)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'input.txt').write_text(SOURCE)
            (root / 'references.json').write_text('[{"number":1,"kind":"illustration"}]')
            (root / 'render_config.json').write_text('{"id":"character-cartoon"}')
            with (patch.dict(os.environ, {'VIDEO_AI_BACKEND': 'codex-cli', 'CODEX_SCRIPT_AGENT': '1'}),
                  patch('backend.codex_script_session.run_script_agent', side_effect=fixture),
                  patch.object(planner, 'request_text', side_effect=AssertionError('Model called')),
                  contextlib.redirect_stdout(io.StringIO())):
                run(root)
            saved = json.loads((root / 'kich_ban.json').read_text())
            self.assertEqual(saved['phases'][1]['background_image'], 1)
            self.assertNotIn('input_validated', saved)

    def test_runtime_whiteboard_layers_are_applied_once_after_agent_acceptance(self):
        from backend.script_worker import run

        calls = []
        import whiteboard
        def apply_once(script, **kwargs):
            calls.append(1)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'input.txt').write_text(SOURCE)
            (root / 'references.json').write_text('[{"number":1,"kind":"illustration"}]')
            (root / 'render_config.json').write_text(json.dumps(load_render_style('character-cartoon'), ensure_ascii=False))
            with (patch.dict(os.environ, {'VIDEO_AI_BACKEND': 'codex-cli', 'CODEX_SCRIPT_AGENT': '1'}),
                  patch.object(planner, 'generate_script', return_value=accepted_draft()),
                  patch.object(whiteboard, 'apply_stage', side_effect=apply_once),
                  contextlib.redirect_stdout(io.StringIO())):
                run(root)
            self.assertEqual(calls, [1])

    def test_explicit_legacy_flag_preserves_old_planner(self):
        replies = [json.dumps({'valid': True, 'reason': '', 'topic': 'Mưa'}),
                   json.dumps(planned_screenplay())]
        with (patch.dict(os.environ, {'VIDEO_AI_BACKEND': 'codex-cli', 'CODEX_SCRIPT_AGENT': '0'}),
              patch.object(planner, 'request_text', side_effect=replies) as old,
              patch('backend.codex_script_session.run_script_agent') as new):
            result = planner.generate_script('Vì sao có mưa?')
        self.assertEqual(old.call_count, 2)
        self.assertEqual(result['input_type'], 'general_script')
        new.assert_not_called()

    def test_unlabeled_scenes_use_the_agent_without_a_classifier_request(self):
        content = 'Cảnh 1: Mây\nMây bay ngang bầu trời.'

        def fixture(_prompt, task):
            self.assertEqual(len(task.sources), 1)
            self.assertIsNone(task.classification)
            draft = planned_screenplay()
            draft['phases'][0]['name'] = 'Mây'
            draft['input_validated'] = True
            write(task, draft)
            self.assertTrue(validate(task)['valid'])
            return complete(task)

        with (patch.dict(os.environ, {'VIDEO_AI_BACKEND': 'codex-cli', 'CODEX_SCRIPT_AGENT': '1'}),
              patch('backend.codex_script_session.run_script_agent', side_effect=fixture) as agent,
              patch.object(planner, 'request_text', side_effect=AssertionError('Separate classification'))):
            result = planner.generate_script(content)
        agent.assert_called_once()
        self.assertEqual(result['input_type'], 'detailed_script')


class UsageContractTests(unittest.TestCase):
    def test_native_usage_does_not_disappear_without_a_request_text_call(self):
        from benchmark_script import measure

        def fixture(*_args, **_kwargs):
            with usage_task('script'), track_request() as observe:
                observe({'usage': {'input_tokens': 20, 'cached_input_tokens': 10, 'output_tokens': 5},
                         'agent_metrics': {'semantic_repairs': 1, 'validation_rounds': 2}})
            return planned_screenplay()

        with patch.object(planner, 'generate_script', side_effect=fixture):
            row = measure(planner, capture_calls, 'fixture', '', lambda _script: [], None)
        self.assertEqual(row['request_count'], 1)
        self.assertEqual(row['total_tokens'], 25)
        self.assertFalse(row['first_pass'])
        self.assertEqual(row['requests'][0]['agent_metrics']['validation_rounds'], 2)


if __name__ == '__main__':
    unittest.main()
