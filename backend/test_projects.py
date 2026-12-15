import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.projects import list_projects


class ProjectRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.storage = Path(self.tmp.name)
        self.script_id, self.snapshot_id, self.export_id = ('a' * 32, 'b' * 32, 'c' * 32)
        self.scene = {'id': '1', 'name': 'Cảnh cũ', 'narration': 'Lời dẫn',
                      'description': 'Mô tả', 'duration': 3}

    def write(self, relative, value):
        path = self.storage / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
        return path

    def script(self):
        self.write(f'scripts/{self.script_id}/job.json', {
            'id': self.script_id, 'projectId': 'old-project', 'status': 'succeeded',
            'updatedAt': '2026-12-01T00:00:00+00:00', 'styleId': 'pixel-art',
            'result': {'title': 'Dự án cũ', 'scenes': [self.scene]},
        })
        (self.storage / 'scripts' / self.script_id / 'input.txt').write_text('Ý tưởng gốc', encoding='utf-8')

    def preview(self, directory=None):
        snapshot = {'id': self.snapshot_id, 'projectId': 'old-project',
                    'scriptId': self.script_id, 'styleId': 'pixel-art', 'categoryId': 'all_styles',
                    'duration': 4, 'width': 1920, 'height': 1080, 'revision': 'r',
                    'phases': [{'id': '1', 'name': 'Cảnh cũ', 'duration': 4,
                                'url': f'/api/previews/{self.snapshot_id}/phase_1.html'}]}
        directory = directory or self.snapshot_id
        self.write(f'previews/{directory}/snapshot.json', snapshot)
        self.write(f'previews/{directory}/kich_ban.json', {
            'title': 'Dự án đã chỉnh sửa', 'phases': [{**self.scene, 'duration': 4}],
        })
        return snapshot

    def export(self, export_id=None, timestamp='2026-12-02T00:00:00+00:00', playable=True):
        export_id = export_id or self.export_id
        self.write(f'exports/{export_id}/job.json', {
            'id': export_id, 'snapshotId': self.snapshot_id, 'status': 'succeeded',
            'updatedAt': timestamp, 'config': {'filename': 'Kết quả cũ.mp4', 'fps': 30, 'quality': 'delivery'},
        })
        if playable:
            (self.storage / 'exports' / export_id / 'video.mp4').write_bytes(b'video-fixture')

    def test_api_recovers_one_project_with_original_input_preview_and_latest_playable_export(self):
        self.script()
        self.preview()
        self.export()
        # A newer export whose file is missing must not hide the available video.
        self.export('d' * 32, '2026-12-03T00:00:00+00:00', playable=False)
        self.export('e' * 32, '2026-12-01T00:00:00+00:00')
        before = {path: path.read_bytes() for path in self.storage.rglob('*') if path.is_file()}
        # This read-only route works without starting any worker managers.
        client = TestClient(create_app(self.storage))
        response = client.get('/api/projects')
        self.assertEqual(response.status_code, 200)
        projects = response.json()['projects']
        self.assertEqual(len(projects), 1)
        project = projects[0]
        self.assertEqual(project['id'], 'old-project')
        self.assertEqual(project['title'], 'Dự án đã chỉnh sửa')
        self.assertEqual(project['sourceContent'], 'Ý tưởng gốc')
        self.assertEqual(project['scenes'][0]['duration'], 4)
        self.assertEqual(project['snapshot']['id'], self.snapshot_id)
        self.assertEqual(project['lastSuccessfulExportId'], self.export_id)
        self.assertNotIn('videoJobId', project)
        self.assertEqual(before, {path: path.read_bytes() for path in self.storage.rglob('*') if path.is_file()})

    def test_export_with_removed_preview_uses_pipeline_owner(self):
        self.export()
        self.write('videos/' + 'f' * 32 + '/job.json', {
            'id': 'f' * 32, 'projectId': 'old-project', 'exportJobId': self.export_id,
            'styleId': 'pixel-art', 'categoryId': 'all_styles',
        })
        project, = list_projects(self.storage)
        self.assertEqual(project['id'], 'old-project')
        self.assertEqual(project['title'], 'Kết quả cũ')
        self.assertEqual(project['jobId'], self.export_id)
        self.assertNotIn('snapshot', project)

    def test_recovers_unfinished_pipeline_before_any_phase_preview_exists(self):
        self.script()
        video_id = 'f' * 32
        self.write(f'graphics/{self.snapshot_id}/job.json', {
            'id': self.snapshot_id, 'projectId': 'old-project', 'status': 'failed',
            'config': {'scriptId': self.script_id},
        })
        for status in ('failed', 'running', 'queued'):
            with self.subTest(status=status):
                self.write(f'videos/{video_id}/job.json', {
                    'id': video_id, 'projectId': 'old-project', 'status': status,
                    'scriptJobId': self.script_id, 'graphicsJobId': self.snapshot_id,
                    'styleId': 'pixel-art', 'categoryId': 'all_styles',
                })
                project, = list_projects(self.storage)
                self.assertEqual(project['videoJobId'], video_id)
                self.assertEqual(project['graphicsPreviewId'], self.snapshot_id)
                self.assertEqual(project['sourceContent'], 'Ý tưởng gốc')
                self.assertNotIn('snapshot', project)

    def test_does_not_reconnect_pipeline_for_another_script_style_or_cancelled_job(self):
        self.script()
        for changes in ({'scriptJobId': 'e' * 32}, {'styleId': 'other-style'}, {'status': 'cancelled'}):
            with self.subTest(changes=changes):
                self.write('videos/' + 'f' * 32 + '/job.json', {
                    'id': 'f' * 32, 'projectId': 'old-project', 'status': 'failed',
                    'scriptJobId': self.script_id, 'styleId': 'pixel-art',
                    'categoryId': 'all_styles', **changes,
                })
                project, = list_projects(self.storage)
                self.assertNotIn('videoJobId', project)

    def test_named_script_and_preview_recover_with_stable_ids(self):
        self.script()
        snapshot = self.preview()
        self.export()
        for kind, job_id in (('scripts', self.script_id), ('previews', self.snapshot_id)):
            directory = self.storage / kind / job_id
            directory.rename(directory.with_name('du-an-cu--' + job_id))
        project, = list_projects(self.storage)
        self.assertEqual(project['scriptId'], self.script_id)
        self.assertEqual(project['sourceContent'], 'Ý tưởng gốc')
        self.assertEqual(project['snapshot'], snapshot)
        self.assertEqual(project['lastSuccessfulExportId'], self.export_id)

    def test_named_preview_copy_connects_export_to_script_without_unplayable_preview(self):
        self.script()
        self.preview('development-copy')
        self.export()
        project, = list_projects(self.storage)
        self.assertEqual(project['id'], 'old-project')
        self.assertEqual(project['jobId'], self.export_id)
        self.assertNotIn('snapshot', project)

    def test_orphan_export_has_stable_identity_and_corrupt_records_do_not_hide_results(self):
        self.export()
        path = self.storage / 'scripts' / ('d' * 32) / 'job.json'
        path.parent.mkdir(parents=True)
        path.write_text('{invalid json', encoding='utf-8')
        project, = list_projects(self.storage)
        self.assertEqual(project['id'], f'recovered-{self.snapshot_id}')
        self.assertEqual(list_projects(self.storage), [project])


if __name__ == '__main__':
    unittest.main()
