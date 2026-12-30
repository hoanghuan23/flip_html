"""The project stream sends current state and worker changes without browser polling."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.project_events import ProjectEventBroker, stream_project_states
from backend.job_store import JobStore


class ProjectEventTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.storage = Path(self.tmp.name)
        self.project_id = 'video-project'
        self.job_id = 'a' * 32
        self.broker = ProjectEventBroker()
        self.manager = JobStore(self.storage, kind='scripts', event_sink=self.broker.publish)
        self.addCleanup(self.manager.close)
        (self.manager.root / self.job_id).mkdir()
        self.manager.write(self.job_id, {
            'id': self.job_id, 'projectId': self.project_id, 'status': 'queued',
            'stage': 'queued', 'createdAt': '2026-12-01T00:00:00+00:00',
            'updatedAt': '2026-12-01T00:00:00+00:00', 'error': None, 'result': None,
        })

    async def test_initial_state_worker_update_and_reconnect(self):
        stream = stream_project_states(self.storage, self.broker, self.project_id, heartbeat=.05)
        first = await asyncio.wait_for(anext(stream), 1)
        self.assertTrue(first.startswith('event: state\ndata: '))
        self.assertEqual(json.loads(first.split('data: ', 1)[1])['script']['status'], 'queued')

        await asyncio.to_thread(self.manager.update, self.job_id, status='running', stage='generating')
        update = await asyncio.wait_for(anext(stream), 1)
        self.assertEqual(json.loads(update.split('data: ', 1)[1])['script']['stage'], 'generating')

        self.broker.publish(self.project_id)
        keepalive = await asyncio.wait_for(anext(stream), 1)
        self.assertEqual(keepalive, ': ping\n\n')
        await stream.aclose()
        self.assertNotIn(self.project_id, self.broker.subscribers)

        reconnect = stream_project_states(self.storage, self.broker, self.project_id)
        latest = await asyncio.wait_for(anext(reconnect), 1)
        self.assertEqual(json.loads(latest.split('data: ', 1)[1])['script']['stage'], 'generating')
        await reconnect.aclose()

    async def test_missing_project_is_404_before_stream_starts(self):
        client = TestClient(create_app(self.storage))
        response = client.get('/api/projects/missing/events')
        self.assertEqual(response.status_code, 404)
        endpoint = client.get('/openapi.json').json()['paths']['/api/projects/{project_id}/events']['get']
        self.assertIn('text/event-stream', endpoint['responses']['200']['content'])

    async def test_route_returns_streaming_state(self):
        app = create_app(self.storage)
        route = next(row for row in app.routes if row.path == '/api/projects/{project_id}/events')
        response = await route.endpoint(self.project_id)
        self.assertEqual(response.media_type, 'text/event-stream')
        first = await asyncio.wait_for(anext(response.body_iterator), 1)
        self.assertEqual(json.loads(first.split('data: ', 1)[1])['projectId'], self.project_id)
        await response.body_iterator.aclose()


if __name__ == '__main__':
    unittest.main()
