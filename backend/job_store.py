"""Persistent job records shared by Studio managers (no AI worker of its own)."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading

from .jobs import JobManager, now
from .output_paths import resolve_output
from .state import PgState, job_state
from .users import run_in_slot

ACTIVE = ('queued', 'running')


class JobStore:
    def __init__(self, storage: Path, *, kind, label='tác vụ', event_sink=None):
        self.storage = storage
        self.root = storage / kind
        self.state = job_state(storage, kind)
        self.label = label
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=kind)
        self.process = None
        self.process_job_id = None
        self.stopping = False
        self.event_sink = event_sink
        for data in self.state.list():
            if data['status'] in ACTIVE:
                from token_usage import finish_interrupted_calls
                usage_root = storage / ('previews' if kind == 'graphics' else kind)
                finish_interrupted_calls(resolve_output(usage_root, data['id']))
                if isinstance(self.state, PgState):
                    self.state.replay_calls(data['id'])
                self.update(data['id'], status='failed', stage='failed', storageStatus='interrupted',
                            error=f'Máy chủ đã khởi động lại. Hãy tạo lại {self.label}.')

    def directory(self, job_id):
        return resolve_output(self.root, job_id)

    def read(self, job_id):
        with self.lock:
            return self.state.read(job_id)

    def submit_job(self, job_id):
        self.executor.submit(run_in_slot, self, self.root.name, self.run, job_id)

    def run(self, job_id):
        raise NotImplementedError

    def write(self, job_id, data):
        self.state.write(job_id, data)
        if self.event_sink:
            self.event_sink(data.get('projectId'))

    def update(self, job_id, **changes):
        with self.lock:
            data = self.read(job_id)
            # A late worker event must never revive a cancelled job.
            if data['status'] == 'cancelled':
                return data
            data.update(changes, updatedAt=now())
            self.write(job_id, data)
            return data

    def cancel(self, job_id):
        with self.lock:
            job = self.read(job_id)
            if job['status'] in (*ACTIVE, 'awaiting_confirmation'):
                job = self.update(job_id, status='cancelled', stage='cancelled',
                                  error=None, completedAt=now())
                if self.process_job_id == job_id:
                    JobManager.kill_process(self.process)
            return job

    def close(self):
        with self.lock:
            self.stopping = True
            JobManager.kill_process(self.process)
        self.executor.shutdown(wait=True, cancel_futures=True)
        for job in self.state.list():
            if job['status'] in ACTIVE:
                self.update(job['id'], status='failed', stage='failed',
                            error=f'Máy chủ đã dừng. Hãy tạo lại {self.label}.')
