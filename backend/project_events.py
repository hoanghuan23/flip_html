"""Project state notifications for browser SSE connections."""
import asyncio
from collections import defaultdict, deque
import json
import threading

from .project_state import get_project_state


class ProjectEventBroker:
    """Wake subscribers after a persisted job changes in this server process."""

    def __init__(self):
        self.lock = threading.Lock()
        self.subscribers = defaultdict(set)
        self.events = defaultdict(lambda: deque(maxlen=100))

    def subscribe(self, project_id):
        subscriber = (asyncio.get_running_loop(), asyncio.Queue(maxsize=1))
        with self.lock:
            self.subscribers[project_id].add(subscriber)
        return subscriber

    def unsubscribe(self, project_id, subscriber):
        with self.lock:
            subscribers = self.subscribers.get(project_id)
            if subscribers is not None:
                subscribers.discard(subscriber)
                if not subscribers:
                    del self.subscribers[project_id]

    def publish(self, project_id, event=None):
        if not project_id:
            return
        if event:
            with self.lock:
                self.events[project_id].append(event)
        with self.lock:
            subscribers = tuple(self.subscribers.get(project_id, ()))
        for loop, queue in subscribers:
            try:
                loop.call_soon_threadsafe(self._wake, queue)
            except RuntimeError:
                # A browser can disconnect while a worker publishes its result.
                pass

    @staticmethod
    def _wake(queue):
        if queue.empty():
            queue.put_nowait(None)


async def stream_project_states(storage, broker, project_id, *, heartbeat=15):
    """Send a full snapshot first, then only changed snapshots and keepalives."""
    subscriber = broker.subscribe(project_id)
    _, queue = subscriber
    previous = None
    try:
        while True:
            try:
                state = await asyncio.to_thread(get_project_state, storage, project_id)
            except FileNotFoundError:
                yield 'event: missing\ndata: {"detail":"Không tìm thấy dự án trên máy chủ."}\n\n'
                return
            pending_events = []
            with broker.lock:
                pending_events = list(broker.events.get(project_id, ()))
                if project_id in broker.events:
                    broker.events[project_id].clear()
            payload_data = state.model_dump()
            payload = json.dumps(payload_data, ensure_ascii=False)
            if payload != previous:
                previous = payload
                yield f'event: state\ndata: {payload}\n\n'
            for event in pending_events:
                event_payload = dict(payload_data, event=event)
                yield f'event: state\ndata: {json.dumps(event_payload, ensure_ascii=False)}\n\n'
            try:
                await asyncio.wait_for(queue.get(), timeout=heartbeat)
            except asyncio.TimeoutError:
                yield ': ping\n\n'
    finally:
        broker.unsubscribe(project_id, subscriber)
