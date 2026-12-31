"""One render worker, persistent metadata, and restart recovery."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import uuid

from .output_paths import resolve_output
from .models import ExportRequest
from .state import PgState, job_state, preview_record
from .users import run_in_slot, worker_env
from .video_tools import configure_video_tools

ROOT = Path(__file__).resolve().parent.parent


def now():
    return datetime.now(timezone.utc).isoformat()


class PreviewNotFoundError(FileNotFoundError):
    """The requested snapshot is missing, independently of export storage."""


class JobManager:
    def __init__(self, storage: Path, *, event_sink=None):
        self.storage = storage
        self.jobs = storage / 'exports'
        self.jobs.mkdir(parents=True, exist_ok=True)
        (storage / 'previews').mkdir(parents=True, exist_ok=True)
        self.state = job_state(storage, 'exports')
        self.lock = threading.RLock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='render')
        self.process = None
        self.process_job_id = None
        self.stopping = False
        self.event_sink = event_sink
        for data in self.state.list():
            if data['status'] in ('queued', 'running'):
                self.update(data['id'], status='failed', stage='failed', storageStatus='interrupted',
                            error='Máy chủ đã khởi động lại. Hãy thử xuất lại video.')

    def read(self, job_id):
        with self.lock:
            return self.state.read(job_id)

    def update(self, job_id, **changes):
        with self.lock:
            data = self.read(job_id)
            if data['status'] == 'cancelled':
                return data
            data.update(changes, updatedAt=now())
            self.write(job_id, data)
            return data

    def cancel(self, job_id):
        with self.lock:
            job = self.read(job_id)
            if job['status'] in ('queued', 'running'):
                job = self.update(job_id, status='cancelled', stage='cancelled',
                                  error=None, completedAt=now())
                if self.process_job_id == job_id:
                    self.kill_process(self.process)
            return job

    def write(self, job_id, data):
        self.state.write(job_id, data)
        if self.event_sink:
            self.event_sink(data.get('projectId'))

    def create(self, request: ExportRequest):
        with self.lock:
            try:
                _, snapshot = preview_record(self.storage, request.snapshotId)
            except FileNotFoundError as error:
                raise PreviewNotFoundError(request.snapshotId) from error
            config = request.config.model_dump()
            for job in self.state.list():
                if (job['status'] in ('queued', 'running') and
                        job['snapshotId'] == request.snapshotId and job['config'] == config):
                    return job
            job_id = uuid.uuid4().hex
            directory = self.jobs / job_id
            # Export storage may have been cleaned up since the server started.
            directory.mkdir(parents=True)
            job = {'id': job_id, 'snapshotId': request.snapshotId,
                   'revision': snapshot['revision'], 'status': 'queued', 'stage': 'queued',
                   'createdAt': now(), 'updatedAt': now(), 'config': config,
                   'duration': snapshot['duration'], 'width': snapshot['width'],
                   'height': snapshot['height'], 'error': None, 'result': None, 'progress': None}
            if snapshot.get('projectId'):
                job['projectId'] = snapshot['projectId']
            self.write(job_id, job)
            self.executor.submit(run_in_slot, self, 'exports', self.render, job_id)
            return job

    def render(self, job_id):
        process = None
        try:
            with self.lock:
                if self.stopping or self.read(job_id)['status'] == 'cancelled':
                    return
                job = self.update(job_id, status='running', stage='preparing', startedAt=now())
            directory = self.jobs / job_id
            output = directory / 'video.mp4'
            if isinstance(self.state, PgState):
                snapshot, record = preview_record(self.storage, job['snapshotId'])
            else:
                snapshot = resolve_output(self.storage / 'previews', job['snapshotId'])
                try:
                    record = json.loads((snapshot / 'snapshot.json').read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    record = {'id': job['snapshotId'], 'projectId': job.get('projectId')}
            command = [sys.executable, '-u', str(ROOT / 'render_hyperframes.py'),
                       '--input', str(snapshot),
                       '--output', str(output)]
            from background_music import MUSIC_DIR, for_snapshot
            if music := for_snapshot(record):
                command += ['--music', str(MUSIC_DIR / music['file']), '--music-volume', str(music['volume'])]
            tool_env = worker_env(self.state)
            local_tools = configure_video_tools(tool_env, self.storage)
            hyperframes_command = os.environ.get('HYPERFRAMES_COMMAND')
            bundled_cli = local_tools / 'hyperframes/node_modules/hyperframes/bin/hyperframes.mjs'
            if not hyperframes_command and bundled_cli.is_file():
                hyperframes_command = f'node "{bundled_cli.as_posix()}"'
                tool_env.setdefault('HYPERFRAMES_CACHE_DIR', str(local_tools / 'hyperframes-cache'))
            if hyperframes_command:
                command.extend(['--hyperframes-command', hyperframes_command])
            with (directory / 'render.log').open('w', encoding='utf-8') as log:
                with self.lock:
                    if self.read(job_id)['status'] == 'cancelled':
                        return
                    if self.stopping:
                        raise RuntimeError('Máy chủ đang dừng. Hãy thử xuất lại.')
                    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                               text=True, encoding='utf-8', errors='replace', bufsize=1,
                                               cwd=ROOT, env=tool_env, start_new_session=True)
                    self.process = process
                    self.process_job_id = job_id
                # A timer terminates the entire CLI/Chrome process group, not only Python.
                timed_out = threading.Event()

                def timeout():
                    timed_out.set()
                    self.kill_process(process)

                timer = threading.Timer(3600, timeout)
                timer.start()
                recent = []
                rendering = False
                try:
                    for line in process.stdout:
                        log.write(line)
                        log.flush()
                        recent.append(line.strip())
                        recent = recent[-12:]
                        if line.startswith('+ ') and ' check ' in line:
                            self.update(job_id, stage='checking')
                        elif line.startswith('+ ') and ' snapshot ' in line:
                            self.update(job_id, stage='snapshotting')
                        elif line.startswith('+ ') and ' render ' in line:
                            rendering = True
                            self.update(job_id, stage='rendering')
                        elif line.startswith('Xác minh MP4'):
                            self.update(job_id, stage='verifying')
                        elif rendering and line.startswith('@hf-progress '):
                            try:
                                pct = json.loads(line[len('@hf-progress '):]).get('pct')
                                if isinstance(pct, (int, float)) and 0 <= pct <= 100:
                                    self.update(job_id, progress=min(99, pct))
                            except (ValueError, TypeError):
                                pass
                    code = process.wait()
                finally:
                    timer.cancel()
                if timed_out.is_set():
                    raise TimeoutError('Xuất video vượt quá 60 phút. Hãy giảm thời lượng video và thử lại.')
                if code:
                    detail = next((line.removeprefix('Lỗi: ') for line in reversed(recent)
                                   if line.startswith('Lỗi:')), 'Không thể hoàn tất render. Xem render.log trên máy chủ.')
                    # Do not expose local directory names in user-facing messages.
                    detail = detail.replace(str(ROOT), '[dự án]').replace(str(self.storage), '[lưu trữ]')
                    if '[lưu trữ]' in detail or '/previews/' in detail or '\\previews\\' in detail:
                        detail = 'Không thể xuất MP4 từ preview đã lưu. Kiểm tra tài nguyên phase và thử lại.'
                    raise RuntimeError(detail)
            size = output.stat().st_size
            if size == 0:
                raise RuntimeError('Video xuất ra rỗng. Hãy thử lại.')
            self.update(job_id, status='succeeded', stage='complete', completedAt=now(), progress=100,
                        result={'videoUrl': f'/api/exports/{job_id}/file',
                                'downloadUrl': f'/api/exports/{job_id}/file?download=true', 'bytes': size})
        except Exception as exc:
            status = {'storageStatus': 'timed_out'} if isinstance(exc, TimeoutError) else {}
            self.update(job_id, status='failed', stage='failed', error=str(exc), completedAt=now(), **status)
        finally:
            if process is not None and process.poll() is None:
                self.kill_process(process)
                process.wait()
            if process is not None and process.stdout:
                process.stdout.close()
            with self.lock:
                if self.process is process:
                    self.process = None
                    self.process_job_id = None

    @staticmethod
    def kill_process(process):
        if process is not None and process.poll() is None:
            try:
                from .codex_cli import enabled, kill_tree
                if enabled():
                    kill_tree(process)
                elif os.name == 'nt':
                    process.kill()
                else:
                    os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, OSError):
                pass

    def close(self):
        with self.lock:
            self.stopping = True
            self.kill_process(self.process)
        self.executor.shutdown(wait=True, cancel_futures=True)
        for job in self.state.list():
            if job['status'] in ('queued', 'running'):
                self.update(job['id'], status='failed', stage='failed',
                            error='Máy chủ đã dừng. Hãy thử xuất lại video.')
