"""Character progress snapshots shared by the preview worker's kit threads."""
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import threading
import time


_sink = ContextVar('media_progress_sink', default=None)
_track = ContextVar('media_progress_track', default=None)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def report_characters(emit):
    token = _sink.set(emit)
    try:
        yield
    finally:
        _sink.reset(token)


def character_step(step, *, frames=None):
    track = _track.get()
    if track:
        track.step(step, frames=frames)


@contextmanager
def measure_cli_wait():
    track = _track.get()
    start = time.monotonic()
    try:
        yield
    finally:
        if track and track.actor is not None:
            track.times['cliWait'] += time.monotonic() - start


class CharacterProgress:
    def __init__(self, assets, scheduled):
        self.emit = _sink.get()
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.started = time.monotonic()
        self.started_at = timestamp()
        self.stage = 'preparing'
        counts = Counter(cue['assetId'] for batch in scheduled.values() for _, cue, *_ in batch)
        self.actors = {aid: dict(assetId=aid, name=assets[aid].get('name') or aid, total=count,
                                 completed=0, generated=0, reused=0, step='waiting')
                       for aid, count in counts.items()}
        self.publish()

    def publish(self):
        if self.emit:
            self.emit(characterProgress=dict(stage=self.stage, startedAt=self.started_at,
                                             elapsedMs=round((time.monotonic() - self.started) * 1000),
                                             actors=[dict(row) for row in self.actors.values()]))

    def set_stage(self, stage):
        with self.lock:
            self.stage = stage
            self.publish()

    @contextmanager
    def track(self):
        track = Track(self)
        token = _track.set(track)
        try:
            yield track
        except Exception:
            self.stopped.set()
            if track.actor is not None:
                track.step('failed')
            raise
        finally:
            _track.reset(token)


class Track:
    def __init__(self, progress):
        self.progress = progress
        self.actor = None

    def start(self, aid, phase, kind):
        self.actor = self.progress.actors[aid]
        self.times = Counter({key: value / 1000 for key, value in self.actor.get('timingsMs', {}).items()})
        self.tick = time.monotonic()
        with self.progress.lock:
            self.actor.setdefault('startedAt', timestamp())
            self.actor.update(phase=phase, kind=kind, frames=None, step='lookup', retry=False)
            self.progress.publish()

    def step(self, step, *, frames=None, reused=None):
        if self.actor is None:
            return
        now = time.monotonic()
        row = self.actor
        self.times[row['step']] += now - self.tick
        self.tick = now
        with self.progress.lock:
            if frames is not None:
                row['frames'] = frames
            if step == 'repairing':
                row['retry'] = True
            if reused is not None:
                row['completed'] += 1
                row['reused' if reused else 'generated'] += 1
                step = 'done' if row['completed'] == row['total'] else 'waiting'
            row.update(step=step, timingsMs={key: round(value * 1000) for key, value in self.times.items()})
            self.progress.publish()

    def finish(self, reused):
        self.step('done', reused=reused)
        self.actor = None
