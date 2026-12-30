"""Skill learning without network, rendering, or writes to the real style library."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import uuid

from fastapi.testclient import TestClient

from backend import models
from backend.app import create_app
from backend.edit_common import EditConflict, read_json, write_json
from backend.skill_improvements import (SkillImprovementManager, OpenImprovement, ImprovementMessage,
    ImprovementRevision, StyleChanged, apply_patches, gather_evidence, style_documents)
from backend.skill_improvement_worker import execute
import render_style

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL = '---\nname: {style}\ndescription: Test style\n---\n\n# Style\n\n## Visual\nPrefer yellow.\n\n## Timing\nKeep measured timing.\n'
SUPPORTED_STYLES = tuple(row['id'] for row in read_json(REPOSITORY / 'config/style_config.json')['styles'])


class ImprovementTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.storage = Path(temporary.name) / 'storage'
        self.repo = Path(temporary.name) / 'repo'
        self.styles = self.repo / 'skills/styles'
        config = read_json(REPOSITORY / 'config/style_config.json')
        config['categories'] = [{'id': 'all_styles', 'label': 'All', 'allowed_styles': list(SUPPORTED_STYLES)}]
        config['default_category'] = 'all_styles'
        for row in config['styles']:
            shutil.copytree(REPOSITORY / 'skills/styles' / row['id'], self.styles / row['id'])
            (self.styles / row['id'] / 'SKILL.md').write_text(SKILL.format(style=row['id']))
        self.config = self.repo / 'config/style_config.json'
        write_json(self.config, config)
        self.patches = [patch.object(models, 'STYLE_CONFIG_PATH', self.config),
                        patch.object(render_style, 'STYLES_ROOT', self.styles),
                        patch('backend.skill_improvements.ROOT', self.repo),
                        patch.object(SkillImprovementManager, 'run')]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.manager = SkillImprovementManager(self.storage)
        self.addCleanup(self.manager.close)
        self.root_id, self.current_id, self.edit_id = 'a' * 32, 'b' * 32, 'c' * 32
        self.seed()

    def write_snapshot(self, snapshot_id, colors, style='data-visualization'):
        """A published preview with one HTML file per phase; ``colors`` maps phase id to background."""
        output = self.storage / 'previews' / snapshot_id
        snapshot = {'id': snapshot_id, 'projectId': 'project-one', 'styleId': style, 'complete': True,
                    'phases': [{'id': phase_id, 'name': f'Phase {phase_id}', 'duration': 2,
                                'url': f'/api/previews/{snapshot_id}/phase_{phase_id}.html'} for phase_id in colors]}
        write_json(output / 'snapshot.json', snapshot)
        write_json(output / 'kich_ban.json', {'phases': [{'id': int(k), 'description': v} for k, v in colors.items()]})
        write_json(output / 'render_config.json', {'skill': SKILL.format(style=style), 'preset': {'color': 'yellow'}})
        for phase_id, color in colors.items():
            (output / f'phase_{phase_id}.html').write_text(
                f'<html><body style="background:{color}"></body></html>', encoding='utf-8')
        return snapshot

    def write_op(self, op_id, base, snapshot_id, *, status='succeeded', phase_ids=('1',),
                 updated='2026-01-01T00:00:01Z', message='Đổi nền thành trắng.'):
        """A chat edit (project op) that turned ``base`` into ``snapshot_id``."""
        op = {'id': op_id, 'projectId': 'project-one', 'operationKind': 'html', 'status': status,
              'createdAt': updated, 'updatedAt': updated, 'baseSnapshotId': base, 'snapshotId': snapshot_id,
              'phaseIds': list(phase_ids), 'message': message,
              'threads': {'html': {'messages': [
                  {'id': uuid.uuid4().hex, 'role': 'user', 'text': message},
                  {'id': uuid.uuid4().hex, 'role': 'assistant', 'text': 'Đã đổi nền.'}]}}}
        write_json(self.storage / 'project_ops' / op_id / 'job.json', op)
        return op

    def seed(self, style='data-visualization'):
        self.write_snapshot(self.root_id, {'1': 'yellow'}, style)
        self.write_snapshot(self.current_id, {'1': 'white'}, style)
        self.write_op(self.edit_id, self.root_id, self.current_id)

    def open(self):
        self.session = self.manager.open(OpenImprovement(projectId='project-one', snapshotId=self.current_id))
        return self.session

    def reply(self, phases=('1',)):
        return {'message': 'Có thay đổi màu nền.', 'items': [{'title': 'Màu nền', 'before': 'Vàng', 'after': 'Trắng',
            'phaseIds': list(phases), 'evidence': ['background: yellow → white trong phase_1.tsx'],
            'rule': 'Ưu tiên nền trắng.', 'verification': 'source'}]}

    def process(self, responses=()):
        session = self.manager.read(self.session['id'])
        replies = iter(responses)
        self.request = Mock(side_effect=lambda prompt: json.dumps(next(replies), ensure_ascii=False))
        result = execute(self.manager.root / session['id'], lambda **event: None, request=self.request)
        self.session = self.manager.accept_result(session['id'], session['operation'], result)
        return result

    def analyze(self):
        self.open()
        self.process([self.reply()])
        return self.session['analysis']['items'][0]['id']

    def submit(self, text='Cập nhật mục 1'):
        self.session = self.manager.submit(self.session['id'], ImprovementMessage(
            revision=self.session['revision'], requestId=uuid.uuid4().hex,
            analysisId=self.session['analysis']['id'], text=text))

    def turn(self, item_id, **kwargs):
        return {'intent': 'apply', 'explicitUpdate': True, 'message': 'Cập nhật mục đã chọn.',
                'itemIds': [item_id], 'rules': {}, **kwargs}

    def patches_for(self, item_id, *, reference=False):
        result = {'text': [{'file': 'SKILL.md', 'before': 'Prefer yellow.', 'after': 'Prefer white.', 'itemIds': [item_id]}],
            'preset': [{'path': ['visual', 'learned_background'], 'exists': False, 'after': 'white', 'itemIds': [item_id]}],
            'alreadySatisfied': []}
        if reference:
            result['text'].append({'file': 'references/planning.md', 'before': '# Lập kịch bản cho data-visualization',
                'after': '# Lập kịch bản cho data-visualization\n\nPrefer white.', 'itemIds': [item_id]})
        return result

    def test_all_supported_styles_and_snapshot_ownership(self):
        for style in SUPPORTED_STYLES:
            with self.subTest(style=style):
                self.seed(style)
                session = self.manager.open(OpenImprovement(projectId='project-one', snapshotId=self.current_id))
                self.assertEqual(session['styleId'], style)
                # Keep test roots independent so sessions never mix across generations.
                shutil.rmtree(self.manager.root / session['id'])
        with self.assertRaises(EditConflict):
            self.manager.open(OpenImprovement(projectId='other', snapshotId=self.current_id))
        snapshot = read_json(self.storage / 'previews' / self.current_id / 'snapshot.json')
        snapshot.update(styleId='nguoi-que', renderer='legacy-renderer-v1')
        write_json(self.storage / 'previews' / self.current_id / 'snapshot.json', snapshot)
        with self.assertRaises(ValueError):
            self.open()

    def test_all_supported_styles_hand_updated_defaults_to_the_agent(self):
        for style_id in SUPPORTED_STYLES:
            path = self.styles / style_id / 'style.json'
            preset = read_json(path)
            preset.setdefault('animation', {})['learned_motion'] = 'Prefer slow, readable motion.'
            write_json(path, preset)
            context = render_style.load_render_context(style_id, 'all_styles')
            # The Codex agent reads the preset from render_config.json in its workspace.
            self.assertEqual(context['preset']['animation']['learned_motion'], 'Prefer slow, readable motion.')

    def test_evidence_prefers_saved_phase_source_over_html_loader(self):
        from backend.skill_improvements import _phase_html
        root = self.storage.parent / 'source-evidence'
        (root / 'sources').mkdir(parents=True)
        (root / 'phase_1.html').write_text('<script src="bundle-123.js"></script>', encoding='utf-8')
        (root / 'sources' / 'phase_1.tsx').write_text('fill: "#ff9a3c"', encoding='utf-8')
        phase = {'id': '1', 'url': '/api/previews/x/phase_1.html'}
        self.assertIn('bundle-123', _phase_html(root, phase))
        self.assertEqual(_phase_html(root, {**phase, 'source': 'sources/phase_1.tsx'}), 'fill: "#ff9a3c"')
        self.assertIn('bundle-123', _phase_html(root, {**phase, 'source': '../secret.tsx'}))

    def test_gathers_latest_chat_edit_and_excludes_failed_operation(self):
        self.write_op('9' * 32, self.current_id, None, status='failed', message='Đổi nền thành đỏ.',
                      updated='2026-01-02T00:00:00Z')
        evidence = gather_evidence(self.storage, {'projectId': 'project-one', 'snapshotId': self.root_id})
        self.assertEqual(evidence['snapshotId'], self.current_id)
        self.assertEqual(evidence['rootSnapshotId'], self.root_id)
        self.assertEqual(evidence['editRevision'], 1)
        [phase] = evidence['phases']
        self.assertEqual([row['message'] for row in phase['operations']], ['Đổi nền thành trắng.'])
        self.assertIn('yellow', phase['before']['html'])
        self.assertIn('white', phase['after']['html'])
        self.assertEqual([m['text'] for m in phase['conversation']], ['Đổi nền thành trắng.', 'Đã đổi nền.'])

    def test_custom_style_uses_its_own_documents_and_protects_capabilities(self):
        style = 'custom-style'
        original = self.styles / 'data-visualization'
        folder = self.styles / style
        shutil.copytree(original, folder)
        (folder / 'SKILL.md').write_text(SKILL.format(style=style), encoding='utf-8')
        preset = read_json(folder / 'style.json')
        preset['id'] = style
        write_json(folder / 'style.json', preset)
        config = read_json(self.config)
        config['styles'].append({
            'id': style, 'name': 'Custom', 'user_created': True, 'render_engine': 'motion-canvas',
            'skill_path': f'skills/styles/{style}/SKILL.md', 'style_path': f'skills/styles/{style}/style.json'})
        config['categories'][0]['allowed_styles'].append(style)
        write_json(self.config, config)
        self.seed(style)
        session = self.open()
        self.assertEqual(session['styleId'], style)
        self.assertIn('examples/revenue-bars.tsx', style_documents(style)['documents'])
        item = self.analyze()
        self.submit()
        self.process([self.turn(item), self.patches_for(item)])
        saved = read_json(folder / 'style.json')
        self.assertEqual(saved['capabilities'], preset['capabilities'])
        self.assertEqual(saved['visual']['learned_background'], 'white')
        self.assertNotIn('learned_background', read_json(original / 'style.json')['visual'])

    def test_apply_persists_receipt_updates_prompts_and_preserves_video(self):
        item_id = self.analyze()
        files = {p: p.read_bytes() for p in (self.storage / 'previews').rglob('*') if p.is_file()}
        revision = style_documents('data-visualization')['revision']
        self.submit()
        self.process([self.turn(item_id), self.patches_for(item_id, reference=True)])
        self.assertTrue(self.session['analysis']['items'][0]['applied'])
        self.assertEqual(self.session['styleRevision'], revision + 1)
        self.assertIn('Keep measured timing.', (self.styles / 'data-visualization/SKILL.md').read_text())
        self.assertIn('Prefer white.', (self.styles / 'data-visualization/references/planning.md').read_text())
        self.assertTrue(all(path.read_bytes() == raw for path, raw in files.items()))
        archives = list((self.storage / 'style_versions').glob('*/*/committed.json'))
        self.assertEqual(len(archives), 1)
        self.assertIn('Prefer yellow.', (archives[0].parent / 'before/SKILL.md').read_text())
        context = render_style.load_render_context('data-visualization', 'all_styles')
        self.assertIn('Prefer white.', context['skill'])
        self.assertIn('learned_background', json.dumps(context['preset']))
        self.assertIn('Prefer white.', context['planning_rules'])
        self.assertEqual(self.manager.open(OpenImprovement(projectId='project-one', snapshotId=self.root_id))['id'], self.session['id'])
        self.submit()
        self.process([self.turn(item_id)])
        self.assertEqual(self.request.call_count, 1)
        self.assertEqual(style_documents('data-visualization')['revision'], revision + 1)

    def test_answer_invalid_selection_and_no_explicit_update_never_save(self):
        item_id = self.analyze()
        original = style_documents('data-visualization')
        for response in ({'intent': 'answer', 'message': 'Giải thích mục 1.'},
                         self.turn(item_id, explicitUpdate=False), self.turn('nonexistent')):
            self.submit('Giải thích cách cập nhật mục 1')
            self.process([response])
        self.assertEqual(style_documents('data-visualization'), original)
        self.assertFalse((self.storage / 'style_versions').exists())

    def test_idempotent_request_and_revision_conflict(self):
        self.analyze()
        request = ImprovementMessage(revision=self.session['revision'], requestId=uuid.uuid4().hex,
            analysisId=self.session['analysis']['id'], text='Cập nhật tất cả trừ mục 2')
        first = self.manager.submit(self.session['id'], request)
        self.assertEqual(self.manager.submit(self.session['id'], request)['revision'], first['revision'])
        with self.assertRaises(EditConflict):
            self.manager.submit(self.session['id'], request.model_copy(update={'text': 'Khác'}))
        self.manager.update(self.session['id'], status='succeeded')
        with self.assertRaises(EditConflict):
            self.manager.submit(self.session['id'], request.model_copy(update={'requestId': uuid.uuid4().hex}))

    def test_latest_snapshot_and_revision_are_rechecked_before_commit(self):
        item_id = self.analyze()
        self.submit()
        session = self.manager.read(self.session['id'])
        responses = iter([self.turn(item_id), self.patches_for(item_id)])
        result = execute(self.manager.root / session['id'], lambda **event: None,
                         request=lambda prompt: json.dumps(next(responses)))
        # A new chat edit starts while the reply is in flight.
        self.write_op('9' * 32, self.current_id, None, status='running', updated='2026-01-02T00:00:00Z')
        with self.assertRaises(EditConflict):
            self.manager.accept_result(session['id'], session['operation'], result)
        self.assertTrue(self.manager.view(session['id'])['outdated'])
        self.assertIn('Prefer yellow.', (self.styles / 'data-visualization/SKILL.md').read_text())

    def test_style_hash_conflict_rebuilds_same_selection_against_latest(self):
        item_id = self.analyze()
        self.submit()
        session = self.manager.read(self.session['id'])
        work = self.manager.root / session['id']
        responses = iter([self.turn(item_id), self.patches_for(item_id)])
        result = execute(work, lambda **event: None, request=lambda prompt: json.dumps(next(responses)))
        target = self.styles / 'data-visualization/SKILL.md'
        target.write_text(target.read_text() + '\nUnrelated manual addition.\n')
        with self.assertRaises(StyleChanged):
            self.manager.accept_result(session['id'], session['operation'], result)
        # Cached selection, fresh documents: the classification call is not repeated.
        request = Mock(return_value=json.dumps(self.patches_for(item_id)))
        result = execute(work, lambda **event: None, request=request)
        self.assertEqual(request.call_count, 1)
        self.manager.accept_result(session['id'], session['operation'], result)
        self.assertIn('Unrelated manual addition.', target.read_text())

    def test_failed_save_rolls_back_all_files_and_revision(self):
        item_id = self.analyze()
        self.submit()
        session = self.manager.read(self.session['id'])
        responses = iter([self.turn(item_id), self.patches_for(item_id, reference=True)])
        result = execute(self.manager.root / session['id'], lambda **event: None,
                         request=lambda prompt: json.dumps(next(responses)))
        original = style_documents('data-visualization')
        def write(path, value):
            if path == self.config:
                raise OSError('disk full')
            write_json(path, value)
        with patch('backend.skill_improvements.write_json', side_effect=write):
            with self.assertRaises(OSError):
                self.manager.accept_result(session['id'], session['operation'], result)
        self.assertEqual(style_documents('data-visualization'), original)
        self.assertFalse(self.manager.journal_path().exists())

    def test_commit_receipt_recovers_after_response_or_job_write_loss(self):
        item_id = self.analyze()
        self.submit()
        session = self.manager.read(self.session['id'])
        responses = iter([self.turn(item_id), self.patches_for(item_id)])
        result = execute(self.manager.root / session['id'], lambda **event: None,
                         request=lambda prompt: json.dumps(next(responses)))
        self.manager.publish(session, result)  # Crash before recording completion in job.json.
        recovered = SkillImprovementManager(self.storage)
        self.addCleanup(recovered.close)
        restored = recovered.view(session['id'])
        self.assertEqual(restored['status'], 'succeeded')
        self.assertTrue(restored['analysis']['items'][0]['applied'])
        self.assertEqual(len(restored['receipts']), 1)
        recovered.recover_receipts()
        self.assertEqual(len(recovered.read(session['id'])['messages']), len(restored['messages']))

    def test_undone_edit_does_not_create_findings(self):
        self.open()
        # A second chat edit restores the original look; history remains but nothing changed overall.
        newer_id = '9' * 32
        self.write_snapshot(newer_id, {'1': 'yellow'})
        self.write_op('8' * 32, self.current_id, newer_id, updated='2026-01-02T00:00:00Z', message='Trả lại nền vàng.')
        evidence = gather_evidence(self.storage, self.session)
        self.assertEqual(evidence['phases'], [])
        self.process([])
        self.assertEqual(self.request.call_count, 0)
        self.assertEqual(self.session['analysis']['items'], [])

    def test_missing_original_and_no_history_do_not_call_ai(self):
        self.open()
        (self.storage / 'previews' / self.root_id / 'phase_1.html').unlink()
        self.process([])
        self.assertIn('Không đủ', self.session['messages'][-1]['text'])
        self.assertEqual(self.request.call_count, 0)
        shutil.rmtree(self.storage / 'project_ops' / self.edit_id)
        self.session = self.manager.submit(self.session['id'], ImprovementRevision(
            revision=self.session['revision'], requestId=uuid.uuid4().hex), reanalyze=True)
        self.process([])
        self.assertIn('chưa có lịch sử', self.session['messages'][-1]['text'])

    def test_multi_phase_merge_and_reanalysis_keep_distinct_ids(self):
        self.write_snapshot(self.root_id, {'1': 'yellow', '2': 'yellow'})
        self.write_snapshot(self.current_id, {'1': 'white', '2': 'white'})
        self.write_op(self.edit_id, self.root_id, self.current_id, phase_ids=('1', '2'))
        self.open()
        self.process([self.reply(), self.reply(('2',)), self.reply(('1', '2'))])
        old_id = self.session['analysis']['id']
        self.assertEqual(len(self.session['analysis']['items']), 1)
        self.assertEqual(self.request.call_count, 3)
        self.session = self.manager.submit(self.session['id'], ImprovementRevision(
            revision=self.session['revision'], requestId=uuid.uuid4().hex), reanalyze=True)
        self.process([self.reply(), self.reply(('2',)), self.reply(('1', '2'))])
        self.assertNotEqual(self.session['analysis']['id'], old_id)
        with self.assertRaises(EditConflict):
            self.manager.submit(self.session['id'], ImprovementMessage(revision=self.session['revision'],
                requestId=uuid.uuid4().hex, text='Cập nhật 1', analysisId=old_id))

    def test_patch_validation_rejects_unselected_paths_whole_files_and_metadata(self):
        documents = style_documents('data-visualization')['documents']
        for patch_value in (
            {'text': [{'file': '../other/SKILL.md', 'before': 'x', 'after': 'y', 'itemIds': ['one']}]},
            {'text': [{'file': 'SKILL.md', 'before': documents['SKILL.md'], 'after': 'new', 'itemIds': ['one']}]},
            {'text': [{'file': 'SKILL.md', 'before': documents['SKILL.md'].split('---', 2)[2].strip(),
                       'after': 'New body', 'itemIds': ['one']}]},
            {'text': [{'file': 'SKILL.md', 'before': 'Prefer yellow.', 'after': 'Prefer red.', 'itemIds': ['two']}]},
            {'preset': [{'path': ['id'], 'before': 'data-visualization', 'after': 'other', 'itemIds': ['one']}]},
            {'text': [{'file': 'SKILL.md', 'before': 'name: data-visualization', 'after': 'name: other', 'itemIds': ['one']}]},
        ):
            with self.subTest(patch=patch_value), self.assertRaises(ValueError):
                apply_patches('data-visualization', documents, patch_value, ['one'])

    def test_rule_wording_override_is_saved_and_visible(self):
        item_id = self.analyze()
        self.submit('Cập nhật mục 1 nhưng chỉ ưu tiên màu trắng')
        self.process([self.turn(item_id, rules={item_id: 'Ưu tiên trắng, cho phép màu khác theo nội dung.'}),
                      self.patches_for(item_id)])
        self.assertIn('cho phép màu khác', self.session['analysis']['items'][0]['rule'])
        self.assertIn('cho phép màu khác', self.session['messages'][-1]['text'])

    def test_changed_video_reanalysis_uses_latest_and_does_not_reuse_old_selection(self):
        self.analyze()
        old_analysis = self.session['analysis']['id']
        newer_id = '9' * 32
        self.write_snapshot(newer_id, {'1': 'white'})
        self.write_op('8' * 32, self.current_id, newer_id, updated='2026-01-02T00:00:00Z', message='Giữ nền trắng.')
        self.assertTrue(self.manager.view(self.session['id'])['outdated'])
        with self.assertRaises(EditConflict):
            self.submit()
        self.session = self.manager.submit(self.session['id'], ImprovementRevision(
            revision=self.session['revision'], requestId=uuid.uuid4().hex), reanalyze=True)
        self.process([self.reply()])
        self.assertEqual(self.session['analysis']['snapshotId'], newer_id)
        self.assertNotEqual(self.session['analysis']['id'], old_analysis)
        self.assertFalse(self.session['outdated'])

    def test_archive_recovery_before_and_after_catalog_commit(self):
        item_id = self.analyze()
        self.submit()
        session = self.manager.read(self.session['id'])
        replies = iter([self.turn(item_id), self.patches_for(item_id)])
        result = execute(self.manager.root / session['id'], lambda **event: None,
                         request=lambda prompt: json.dumps(next(replies)))
        # Simulate power loss during the first file replacement: exception recovery
        # is also interrupted, so a journal must survive for the next server start.
        original_recover = self.manager.recover_publication
        calls = 0
        def interrupted_recover():
            nonlocal calls
            calls += 1
            if calls > 1:
                raise RuntimeError('power loss')
            original_recover()
        def failed_catalog(path, value):
            if path == self.config:
                raise OSError('power loss')
            write_json(path, value)
        with patch.object(self.manager, 'recover_publication', side_effect=interrupted_recover), \
                patch('backend.skill_improvements.write_json', side_effect=failed_catalog):
            with self.assertRaises(RuntimeError):
                self.manager.publish(session, result)
        self.assertTrue(self.manager.journal_path().exists())
        recovered = SkillImprovementManager(self.storage)
        self.addCleanup(recovered.close)
        self.assertIn('Prefer yellow.', (self.styles / 'data-visualization/SKILL.md').read_text())
        self.assertFalse(self.manager.journal_path().exists())

    def test_duplicate_rule_is_marked_applied_without_new_revision(self):
        item_id = self.analyze()
        revision = style_documents('data-visualization')['revision']
        self.submit()
        self.process([self.turn(item_id), {'alreadySatisfied': [item_id]}])
        self.assertTrue(self.session['analysis']['items'][0]['applied'])
        self.assertEqual(self.session['styleRevision'], revision)

    def test_description_can_follow_selected_palette_but_identity_stays_fixed(self):
        docs = style_documents('data-visualization')['documents']
        result = apply_patches('data-visualization', docs, {'text': [{'file': 'SKILL.md',
            'before': 'description: Test style', 'after': 'description: White style', 'itemIds': ['one']}]}, ['one'])
        self.assertIn('description: White style', result['SKILL.md'])
        self.assertIn('name: data-visualization', result['SKILL.md'])

    def test_real_subprocess_worker_protocol_and_usage_with_fake_codex(self):
        """The worker subprocess talks to Codex through task files; a thread answers them here."""
        from backend.codex_cli import WORKSPACE_ENV
        workspace = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, workspace, True)
        (workspace / 'tasks').mkdir()
        payloads = []
        reply = json.dumps(self.reply(), ensure_ascii=False)
        stop = threading.Event()
        self.addCleanup(stop.set)

        def answer_tasks():
            answered = set()
            while not stop.is_set():
                for request in (workspace / 'tasks').glob('*/request.json'):
                    task = request.parent
                    if task.name in answered:
                        continue
                    answered.add(task.name)
                    payloads.append((task / 'prompt.txt').read_text(encoding='utf-8'))
                    (task / 'result.txt').write_text(reply, encoding='utf-8')
                    write_json(task / 'usage.json', {'input_tokens': 10, 'output_tokens': 5, 'cached_input_tokens': 2})
                    (task / 'ready').touch()
                time.sleep(.02)
        threading.Thread(target=answer_tasks, daemon=True).start()
        self.patches[-1].stop()
        popen = subprocess.Popen
        def launch(*args, **kwargs):
            return popen(*args, **{**kwargs, 'cwd': REPOSITORY})
        env = {'VIDEO_AI_BACKEND': 'codex-cli', WORKSPACE_ENV: str(workspace), 'PYTHONUTF8': '1'}
        with patch.dict(os.environ, env), \
                patch('backend.skill_improvements.worker_env', side_effect=lambda *a, **k: os.environ.copy()), \
                patch('backend.skill_improvements.subprocess.Popen', side_effect=launch):
            session = self.open()
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                session = self.manager.view(session['id'])
                if session['status'] not in ('queued', 'running'):
                    break
                time.sleep(.05)
        self.assertEqual(session['status'], 'succeeded', session.get('error'))
        self.assertEqual(len(payloads), 1)
        self.assertEqual(session['tokenUsage']['skill_improvements']['total_tokens'], 15)
        self.assertTrue(session['analysis']['items'])
        self.assertIn('Prefer yellow.', (self.styles / 'data-visualization/SKILL.md').read_text())

    def test_api_errors_and_reopen_are_persistent(self):
        with TestClient(create_app(self.storage, templates_root=self.repo / 'templates')) as client:
            opened = client.post('/api/skill-improvements', json={'projectId': 'project-one', 'snapshotId': self.root_id})
            self.assertEqual(opened.status_code, 202)
            sid = opened.json()['id']
            self.assertEqual(client.post('/api/skill-improvements', json={'projectId': 'project-one', 'snapshotId': self.current_id}).json()['id'], sid)
            self.assertEqual(client.get('/api/skill-improvements/' + sid).status_code, 200)
            self.assertEqual(client.get('/api/skill-improvements/missing').status_code, 404)
            self.assertEqual(client.post('/api/skill-improvements', json={'projectId': 'other', 'snapshotId': self.root_id}).status_code, 409)
            self.assertEqual(client.post('/api/skill-improvements/' + sid + '/messages', json={
                'revision': 1, 'requestId': 'f' * 32, 'analysisId': None, 'text': 'Hi'}).status_code, 409)


if __name__ == '__main__':
    unittest.main()
