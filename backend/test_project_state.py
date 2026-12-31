"""Frontend aggregation uses persisted data only; no AI or rendering is needed."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from background_music import with_music

from fastapi.testclient import TestClient

from backend.app import create_app


class ProjectStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.storage = Path(self.tmp.name)
        # Deliberately do not enter lifespan: a GET must not need worker managers.
        self.client = TestClient(create_app(self.storage))
        self.project = 'project-one'
        self.script_id, self.snapshot_id, self.export_id = (letter * 32 for letter in 'abc')
        self.video_id, self.session_id, self.edited_id = (letter * 32 for letter in 'def')

    def write(self, relative, value, *, modified=None):
        path = self.storage / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding='utf-8')
        if modified is not None:
            os.utime(path, (modified, modified))
        return path

    def job(self, kind, job_id, **changes):
        row = {'id': job_id, 'projectId': self.project, 'status': 'succeeded', 'stage': 'completed',
               'createdAt': '2026-12-01T00:00:00+00:00', 'updatedAt': '2026-12-01T00:00:00+00:00',
               'error': None, **changes}
        self.write(f'{kind}/{job_id}/job.json', row)
        return row

    def preview(self, snapshot_id=None, *, modified=100, **changes):
        snapshot_id = snapshot_id or self.snapshot_id
        row = {'id': snapshot_id, 'projectId': self.project, 'scriptId': self.script_id,
               'revision': 'r1', 'complete': True, 'duration': 3, 'width': 1920, 'height': 1080,
               'phases': [{'id': '1', 'name': 'Cảnh 1', 'duration': 3,
                           'url': f'/api/previews/{snapshot_id}/phase_1.html'}], **changes}
        self.write(f'previews/{snapshot_id}/snapshot.json', row, modified=modified)
        return row

    def export(self, export_id=None, *, playable=True, **changes):
        export_id = export_id or self.export_id
        row = self.job('exports', export_id, **{
            'snapshotId': self.snapshot_id,
            'config': {'filename': 'video.mp4', 'fps': 30, 'quality': 'delivery'}, **changes})
        if playable:
            (self.storage / 'exports' / export_id / 'video.mp4').write_bytes(b'video-fixture')
        return row

    def state(self):
        response = self.client.get(f'/api/projects/{self.project}/state')
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def pipeline(self, *, status='succeeded'):
        script = self.job('scripts', self.script_id, result={'title': 'Video', 'scenes': []})
        preview = self.preview()
        graphics = self.job('graphics', self.snapshot_id, config={'scriptId': self.script_id}, result=preview)
        export = self.export()
        video = self.job('videos', self.video_id, status=status, stage='export',
                         scriptJobId=self.script_id, graphicsJobId=self.snapshot_id, exportJobId=self.export_id)
        return script, preview, graphics, export, video

    def test_queued_pipeline_is_visible_before_any_script_or_preview_exists(self):
        self.job('videos', self.video_id, status='queued', stage='script')
        state = self.state()
        self.assertEqual(state['activeTask']['id'], self.video_id)
        self.assertEqual(state['activeTask']['type'], 'video')
        for key in ('script', 'graphics', 'preview', 'export', 'lastSuccessfulExport', 'error'):
            self.assertIsNone(state[key])

    def test_reads_completed_pipeline_and_normalizes_legacy_export_urls_without_writes(self):
        script, preview, graphics, export, video = self.pipeline()
        before = {p: p.read_bytes() for p in self.storage.rglob('*') if p.is_file()}
        state = self.state()
        self.assertEqual(state['script'], script)
        self.assertEqual(state['preview'], with_music(preview))
        self.assertEqual(state['graphics'], graphics)
        self.assertEqual(state['video'], video)
        self.assertEqual(state['activeTasks'], [])
        self.assertIsNone(state['activeTask'])
        self.assertTrue(state['export']['fileAvailable'])
        self.assertEqual(state['export']['result'], {
            'videoUrl': f'/api/exports/{self.export_id}/file',
            'downloadUrl': f'/api/exports/{self.export_id}/file?download=true', 'bytes': 13})
        self.assertEqual(state['lastSuccessfulExport'], state['export'])
        self.assertEqual(before, {p: p.read_bytes() for p in self.storage.rglob('*') if p.is_file()})

    def test_pipeline_children_are_not_reported_as_independent_active_tasks(self):
        self.pipeline(status='running')
        self.job('exports', self.export_id, status='running', stage='rendering', snapshotId=self.snapshot_id,
                 progress=37)
        state = self.state()
        self.assertEqual([(t['type'], t['id']) for t in state['activeTasks']], [('video', self.video_id)])
        self.assertEqual(state['export']['progress'], 37)
        self.assertFalse(state['export']['fileAvailable'])
        self.assertIsNone(state['export']['result'])

    def test_manual_export_keeps_last_playable_video_during_render_and_after_failure(self):
        self.pipeline()
        export_id = '1' * 32
        for status in ('running', 'failed'):
            with self.subTest(status=status):
                self.export(export_id, playable=False, status=status, stage='rendering',
                            createdAt='2026-12-02T00:00:00+00:00', updatedAt='2026-12-02T00:00:00+00:00',
                            error='Render lỗi' if status == 'failed' else None)
                state = self.state()
                self.assertEqual(state['export']['id'], export_id)
                self.assertEqual(state['lastSuccessfulExport']['id'], self.export_id)
                self.assertEqual(state['activeTask']['type'] if state['activeTask'] else None,
                                 'export' if status == 'running' else None)
                self.assertEqual(state['error'], 'Render lỗi' if status == 'failed' else None)

    def test_newer_success_without_a_file_does_not_hide_playable_video(self):
        self.export()
        self.export('1' * 32, playable=False, createdAt='2026-12-02', updatedAt='2026-12-02')
        state = self.state()
        self.assertFalse(state['export']['fileAvailable'])
        self.assertIsNone(state['export']['result'])
        self.assertEqual(state['lastSuccessfulExport']['id'], self.export_id)

    def test_empty_file_is_not_a_playable_export(self):
        self.export()
        (self.storage / 'exports' / self.export_id / 'video.mp4').write_bytes(b'')
        self.assertIsNone(self.state()['lastSuccessfulExport'])

    def test_newer_attempt_wins_over_late_updates_to_an_older_export(self):
        self.export(updatedAt='2026-12-05')
        self.export('1' * 32, createdAt='2026-12-02', updatedAt='2026-12-03')
        self.assertEqual(self.state()['export']['id'], '1' * 32)

    def test_phase_edit_and_manual_export_follow_committed_snapshot(self):
        self.pipeline()
        edited = self.preview(self.edited_id, modified=200, editSessionId=self.session_id,
                              rootSnapshotId=self.snapshot_id)
        self.job('phase_edits', self.session_id, snapshot=edited, revision=2,
                 snapshotIds=[self.snapshot_id, self.edited_id], rootSnapshotId=self.snapshot_id,
                 updatedAt='2026-12-02')
        self.export('1' * 32, snapshotId=self.edited_id,
                    createdAt='2026-12-03', updatedAt='2026-12-03')
        state = self.state()
        self.assertEqual(state['preview']['id'], self.edited_id)
        self.assertEqual(state['phaseEdit']['id'], self.session_id)
        self.assertEqual(state['phaseEdit']['revision'], 2)
        self.assertEqual(state['export']['snapshotId'], self.edited_id)
        self.assertEqual(state['lastSuccessfulExport']['id'], '1' * 32)

    def test_uncommitted_phase_snapshot_is_not_published_and_failed_edit_keeps_preview(self):
        self.pipeline()
        self.preview(self.edited_id, modified=200, editSessionId=self.session_id)
        current = self.preview(modified=100)
        self.job('phase_edits', self.session_id, status='running', snapshot=current,
                 revision=1, updatedAt='2026-12-02')
        state = self.state()
        self.assertEqual(state['preview']['id'], self.snapshot_id)
        self.assertEqual(state['activeTask']['type'], 'phase_edit')
        self.job('phase_edits', self.session_id, status='failed', snapshot=current,
                 revision=1, error='Sửa lỗi', updatedAt='2026-12-02')
        state = self.state()
        self.assertEqual(state['preview']['id'], self.snapshot_id)
        self.assertEqual(state['phaseEdit']['status'], 'failed')
        self.assertEqual(state['error'], 'Sửa lỗi')

    def test_script_revision_is_reported_without_replacing_old_preview(self):
        self.pipeline()
        self.job('scripts', '1' * 32, baseScriptId=self.script_id,
                 createdAt='2026-12-02', updatedAt='2026-12-02')
        state = self.state()
        self.assertEqual(state['script']['id'], '1' * 32)
        self.assertEqual(state['preview']['scriptId'], self.script_id)

    def test_historical_exports_resolve_ownership_from_preview_or_pipeline(self):
        for keep_preview in (True, False):
            with self.subTest(keep_preview=keep_preview):
                self.pipeline()
                path = self.storage / 'exports' / self.export_id / 'job.json'
                job = json.loads(path.read_text())
                del job['projectId']
                self.write(path.relative_to(self.storage), job)
                if not keep_preview:
                    (self.storage / 'previews' / self.snapshot_id / 'snapshot.json').unlink()
                self.assertEqual(self.state()['lastSuccessfulExport']['id'], self.export_id)

    def test_named_folders_partial_previews_and_corrupt_records(self):
        self.pipeline()
        preview = self.preview(complete=False)
        directory = self.storage / 'previews' / self.snapshot_id
        (directory / 'snapshot.json').rename(directory / 'preview.json')
        for kind, job_id in [('scripts', self.script_id), ('previews', self.snapshot_id)]:
            path = self.storage / kind / job_id
            path.rename(path.with_name('du-an--' + job_id))
        path = self.storage / 'videos' / ('1' * 32) / 'job.json'
        path.parent.mkdir()
        path.write_text('{invalid json')
        self.write('previews/development-broken/snapshot.json', {'projectId': self.project})
        state = self.state()
        self.assertEqual(state['script']['id'], self.script_id)
        self.assertEqual(state['preview'], with_music(preview))

    def test_other_projects_and_invalid_ids_do_not_leak_into_state(self):
        self.job('videos', self.video_id, status='queued')
        self.export(projectId='other-project', createdAt='2026-12-09')
        self.preview(projectId='other-project')
        state = self.state()
        self.assertIsNone(state['export'])
        self.assertIsNone(state['preview'])
        for project_id in ('missing', 'wrong.id', 'x' * 101):
            response = self.client.get(f'/api/projects/{project_id}/state')
            self.assertEqual(response.status_code, 404, response.text)

    def test_explicit_export_owner_survives_removed_source_and_pipeline(self):
        self.export()
        state = self.state()
        self.assertIsNone(state['preview'])
        self.assertEqual(state['lastSuccessfulExport']['id'], self.export_id)

    def test_orphan_recovery_only_applies_when_no_real_owner_can_be_resolved(self):
        self.export(projectId=None)
        recovered = f'recovered-{self.snapshot_id}'
        response = self.client.get(f'/api/projects/{recovered}/state')
        self.assertEqual(response.status_code, 200)
        self.preview()
        self.assertEqual(self.client.get(f'/api/projects/{recovered}/state').status_code, 404)
        self.assertEqual(self.state()['export']['id'], self.export_id)

    def test_noncanonical_preview_identifies_export_owner_without_becoming_public_preview(self):
        self.export(projectId=None)
        self.preview()
        path = self.storage / 'previews' / self.snapshot_id
        path.rename(path.with_name('development-copy'))
        state = self.state()
        self.assertIsNone(state['preview'])
        self.assertEqual(state['lastSuccessfulExport']['id'], self.export_id)

    def test_simultaneous_independent_jobs_are_all_visible(self):
        self.job('scripts', self.script_id, status='running')
        self.export(status='queued', playable=False, createdAt='2026-12-02', updatedAt='2026-12-02')
        state = self.state()
        self.assertEqual([task['type'] for task in state['activeTasks']], ['export', 'script'])
        self.assertEqual(state['activeTask'], state['activeTasks'][0])

    def test_child_resumed_after_pipeline_failure_remains_visible(self):
        self.pipeline(status='failed')
        for status in ('running', 'succeeded'):
            self.job('graphics', self.snapshot_id, status=status, updatedAt='2026-12-02')
            state = self.state()
            self.assertEqual(state['activeTask']['type'] if state['activeTask'] else None,
                             'graphics' if status == 'running' else None)
            self.assertIsNone(state['error'])


if __name__ == '__main__':
    unittest.main()
