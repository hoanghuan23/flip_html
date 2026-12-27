"""Read-only phase history, interrupted sessions and saved preview validation."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid
import wave

from fastapi.testclient import TestClient

import motion_canvas_motion as mc
from backend.app import create_app
from backend.edit_common import read_json, write_json, validate_edit_source
from backend.graphics import completed_snapshot
from backend.output_paths import resolve_output
from backend.phase_edits import PhaseEditHistory
from backend.state import PgState
from backend.test_motion_canvas import CODE, fake_compile, short_script
from render_style import load_render_context


def seed_preview(storage, code=CODE):
    output = resolve_output(storage / 'previews', 'a' * 32)
    output.mkdir(parents=True)
    script = short_script(two=True)
    audio = output / 'assets' / 'audio'
    audio.mkdir(parents=True)
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as stream:
        stream.setnchannels(1); stream.setsampwidth(2); stream.setframerate(8000)
        stream.writeframes(b'\x00\x00' * 10000)
    raw = buffer.getvalue()
    digest = hashlib.sha256(raw).hexdigest()
    (audio / (digest + '.wav')).write_bytes(raw)
    for phase in script['phases']:
        phase.update(voiceover='Lời đọc giữ nguyên.', audio={'src': f'assets/audio/{digest}.wav',
                     'duration': 1.25, 'sha256': digest})
    context = load_render_context('data-visualization')
    config = {'projectId': 'project-one', 'scriptId': 'b' * 32, 'categoryId': 'all_styles', 'styleId': 'data-visualization'}
    with patch('backend.narration.prepare_narration'):
        fingerprint = mc.build_preview(script, output, Mock(return_value=json.dumps({'code': code})), style_context=context)
    snapshot = completed_snapshot(storage, {'id': output.name, 'config': config}, fingerprint)
    return snapshot


class SavedPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.storage = Path(self.temporary.name)
        self.compile = patch.object(mc, 'compile_scene', side_effect=fake_compile).start()
        self.check = patch.object(mc, 'check_page', return_value={'passed': True}).start()
        self.probe = patch('backend.narration.probe_audio', return_value=1.25).start()
        self.addCleanup(patch.stopall)
        self.snapshot = seed_preview(self.storage)

    def test_checked_snapshot_survives_runtime_update(self):
        output = resolve_output(self.storage / 'previews', self.snapshot['id'])
        with patch.object(mc, 'runtime_fingerprint', return_value='f' * 64):
            with self.assertRaisesRegex(ValueError, 'runtime đã thay đổi'):
                mc.validate_published(output, read_json(output / 'kich_ban.json'), self.snapshot['revision'],
                                      read_json(output / 'render_config.json'))
            validate_edit_source(output, self.snapshot)

    def test_runtime_compatibility_still_rejects_modified_source_bundle_and_audio(self):
        output = resolve_output(self.storage / 'previews', self.snapshot['id'])
        bundle = read_json(output / 'phase_1.scene.json')['bundle']
        audio = read_json(output / 'kich_ban.json')['phases'][0]['audio']['src']
        with patch.object(mc, 'runtime_fingerprint', return_value='f' * 64):
            for filename in ('phase_1.tsx', bundle, audio):
                with self.subTest(filename=filename):
                    path = output / filename
                    original = path.read_bytes()
                    path.write_bytes(original + b'changed')
                    try:
                        with self.assertRaises(ValueError):
                            validate_edit_source(output, self.snapshot)
                    finally:
                        path.write_bytes(original)


class PhaseEditApiTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.storage = Path(temporary.name)
        self.snapshot = {'id': 'a' * 32, 'projectId': 'project-one', 'revision': 'b' * 64}
        self.session = {'id': 'c' * 32, 'projectId': 'project-one', 'snapshot': self.snapshot,
                        'status': 'idle', 'revision': 0, 'snapshotIds': [self.snapshot['id']],
                        'threads': {'2': {'messages': []}}, 'tokenUsage': {}}
        self.directory = self.storage / 'phase_edits' / self.session['id']
        write_json(self.directory / 'job.json', self.session)

    def test_restart_recovers_interrupted_session_and_operation_once(self):
        operation = {'id': 'd' * 32, 'phaseId': '2'}
        record = self.directory / 'operations' / operation['id'] / 'operation.json'
        self.session['threads']['2']['messages'].append({'role': 'user', 'text': 'Đổi nền'})
        for status in ('queued', 'running', 'failed'):
            with self.subTest(status=status):
                write_json(self.directory / 'job.json', dict(self.session, status=status,
                           operation=operation, error='Đã dừng'))
                write_json(record, dict(operation, status='running'))
                events = []
                history = PhaseEditHistory(self.storage, event_sink=events.append)
                restored = history.read(self.session['id'])
                self.assertEqual(restored['status'], 'failed')
                self.assertEqual(restored['snapshot'], self.snapshot)
                self.assertEqual(restored['threads'], self.session['threads'])
                evidence = read_json(record)
                self.assertEqual(evidence['status'], 'failed')
                self.assertEqual(evidence['error'], restored['error'])
                PhaseEditHistory(self.storage, event_sink=events.append)
                self.assertEqual(read_json(record), evidence)
                self.assertEqual(events, [] if status == 'failed' else ['project-one'])

    def test_database_recovery_replays_usage_and_preserves_interrupted_status(self):
        state = Mock(spec=PgState)
        state.records.return_value = [dict(self.session, status='running')]
        with patch('backend.phase_edits.job_state', return_value=state):
            PhaseEditHistory(self.storage)
        state.replay_calls.assert_called_once_with(self.session['id'])
        state.write.assert_called_once()
        self.assertEqual(state.write.call_args.args[1]['storageStatus'], 'interrupted')

    def test_api_routes_retire_phase_mutations_and_keep_saved_session_readable(self):
        with TestClient(create_app(self.storage, templates_root=self.storage / 'templates')) as client:
            opened = client.post('/api/phase-edits', json={'projectId': 'project-one', 'snapshotId': self.snapshot['id']})
            self.assertEqual(opened.status_code, 410, opened.text)
            session = self.session
            url = f"/api/phase-edits/{session['id']}"
            message = {'revision': session['revision'], 'requestId': uuid.uuid4().hex, 'text': 'Đổi màu nền'}
            result = client.post(url + '/phases/2/messages', json=message)
            self.assertEqual(result.status_code, 410, result.text)
            self.assertIn('Sửa đổi kịch bản', result.json()['detail'])
            saved = client.get(url).json()
            self.assertEqual(saved['revision'], 0)
            self.assertEqual(saved['snapshot'], self.snapshot)
            self.assertEqual(saved['threads']['2']['messages'], [])
            paths = client.get('/openapi.json').json()['paths']
            self.assertNotIn('/api/phase-edits/{session_id}/images/{image_id}', paths)
            self.assertNotIn('/api/phase-edits/{session_id}/phases/{phase_id}/undo', paths)
            self.assertEqual(client.post(url + '/phases/2/undo', json={
                'revision': session['revision'], 'requestId': uuid.uuid4().hex}).status_code, 404)
            self.assertEqual(client.get(url + '/images/' + 'd' * 32).status_code, 404)
            self.assertEqual(client.get('/api/phase-edits/not-an-id').status_code, 404)
