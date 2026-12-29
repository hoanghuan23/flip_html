"""Small, file-backed diagnostics shared by the pipeline workers.

Diagnostics are deliberately metadata only. They make a failed phase
traceable without persisting prompts, credentials, or model reasoning.
"""
from contextlib import contextmanager
import json
from pathlib import Path
import time


class PhaseDiagnostics:
    def __init__(self, root):
        self.root = Path(root)
        self.path = self.root / 'phase_diagnostics.json'
        self.rows = {}
        try:
            value = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(value, dict) and isinstance(value.get('phases'), dict):
                self.rows = value['phases']
        except (OSError, ValueError, TypeError):
            pass

    def save(self):
        self.root.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps({'version': 1, 'phases': self.rows},
                                        ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temporary.replace(self.path)

    def failure(self, error, *, phase=None):
        payload = {'status': 'failed', 'phase': phase, 'errorType': type(error).__name__,
                   'error': str(error)[:2000], 'time': time.time()}
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            (self.root / 'failure.json').write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n',
                                                     encoding='utf-8')
        except OSError:
            pass

    @contextmanager
    def phase(self, name):
        started = time.monotonic()
        row = self.rows.setdefault(name, {'runs': 0, 'status': 'running'})
        row.update(runs=int(row.get('runs', 0)) + 1, status='running', startedAt=time.time())
        self.save()
        try:
            yield row
        except Exception as error:
            row.update(status='failed', errorType=type(error).__name__, error=str(error)[:1000],
                       elapsedSeconds=round(time.monotonic() - started, 3), finishedAt=time.time())
            self.save()
            raise
        else:
            row.update(status='succeeded', elapsedSeconds=round(time.monotonic() - started, 3),
                       finishedAt=time.time())
            self.save()

