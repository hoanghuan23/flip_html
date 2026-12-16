"""Cancellation exercises real process termination without AI or video rendering."""
from pathlib import Path
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from backend.graphics import GraphicsJobManager
from backend.jobs import JobManager
from backend.scripts import ScriptJobManager


class WorkerCancellationTests(unittest.TestCase):
    def fixture(self, manager_type, storage, job_id):
        manager = manager_type(storage)
        self.addCleanup(manager.close)
        root = manager.jobs if isinstance(manager, JobManager) else manager.root
        (root / job_id).mkdir()
        manager.write(job_id, {'id': job_id, 'status': 'queued', 'stage': 'queued',
                               'snapshotId': 'c' * 32, 'config': {'fps': 30, 'quality': 'delivery'},
                               'error': None, 'result': None})
        return manager, manager.render if isinstance(manager, JobManager) else manager.run

    def test_cancel_kills_each_running_worker_but_leaves_other_queued_jobs_alone(self):
        real_popen = subprocess.Popen
        for manager_type in (ScriptJobManager, GraphicsJobManager, JobManager):
            with self.subTest(manager=manager_type.__name__), tempfile.TemporaryDirectory() as directory:
                job_id = 'a' * 32
                manager, run = self.fixture(manager_type, Path(directory), job_id)
                root = manager.jobs if isinstance(manager, JobManager) else manager.root
                other_id = 'b' * 32
                (root / other_id).mkdir()
                manager.write(other_id, {'id': other_id, 'status': 'queued', 'error': None})

                def launch(_command, **kwargs):
                    return real_popen([sys.executable, '-c', 'import time; time.sleep(60)'], **kwargs)

                with patch('subprocess.Popen', side_effect=launch):
                    future = manager.executor.submit(run, job_id)
                    deadline = time.monotonic() + 5
                    process = None
                    while time.monotonic() < deadline:
                        with manager.lock:
                            process = manager.process
                        if process is not None:
                            break
                        time.sleep(.01)
                    self.assertIsNotNone(process, 'Worker did not start')
                    self.assertEqual(manager.cancel(other_id)['status'], 'cancelled')
                    self.assertIsNone(process.poll(), 'Cancelling a queued job killed another worker')
                    stopped = manager.cancel(job_id)
                    self.assertEqual(stopped['status'], 'cancelled')
                    future.result(timeout=5)
                    if os.name == 'nt':
                        self.assertIsNotNone(process.poll())
                    else:
                        self.assertEqual(process.poll(), -signal.SIGKILL)
                    self.assertEqual(manager.read(job_id), stopped)
                    self.assertEqual(manager.cancel(job_id), stopped)
                manager.close()

    def test_cancelled_queued_jobs_never_start_a_process(self):
        for manager_type in (ScriptJobManager, GraphicsJobManager, JobManager):
            with self.subTest(manager=manager_type.__name__), tempfile.TemporaryDirectory() as directory:
                job_id = 'a' * 32
                manager, run = self.fixture(manager_type, Path(directory), job_id)
                manager.cancel(job_id)
                with patch('subprocess.Popen') as popen:
                    run(job_id)
                popen.assert_not_called()
                self.assertEqual(manager.read(job_id)['status'], 'cancelled')
                manager.close()


if __name__ == '__main__':
    unittest.main()
