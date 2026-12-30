import unittest
from unittest.mock import patch
from backend.video_project import VideoProjectManager, ProjectBusy

class VideoProjectManagerTests(unittest.TestCase):
    def test_manager_exposes_project_operation_boundary(self):
        self.assertTrue(hasattr(VideoProjectManager, 'create'))
        self.assertTrue(hasattr(VideoProjectManager, 'cancel'))

    def test_busy_guard_is_explicit_for_future_operations(self):
        manager = VideoProjectManager.__new__(VideoProjectManager)
        manager.lock = __import__('threading').RLock()
        manager.state = type('State', (), {'list': lambda self: [{'projectId': 'p', 'status': 'running'}]})()
        with self.assertRaises(ProjectBusy):
            manager.require_project_available('p')

    def test_create_returns_the_active_job_of_the_project(self):
        manager = VideoProjectManager.__new__(VideoProjectManager)
        manager.lock = __import__('threading').RLock()
        manager.stopping = False
        active = {'id': 'existing', 'projectId': 'p', 'status': 'running'}
        manager.state = type('State', (), {'list': lambda self: [active]})()
        manager.op_state = type('State', (), {'list': lambda self: []})()
        request = type('Request', (), {'projectId': 'p', 'styleId': 's', 'categoryId': 'c',
                                       'model_dump': lambda self, **kw: {'projectId': 'p'}})()
        with patch('render_style.load_render_context', return_value={}):
            self.assertEqual(manager.create(request), active)

    def test_create_rejects_a_project_with_an_active_edit(self):
        from backend.video_project import ProjectBusy
        manager = VideoProjectManager.__new__(VideoProjectManager)
        manager.lock = __import__('threading').RLock()
        manager.stopping = False
        manager.state = type('State', (), {'list': lambda self: []})()
        manager.op_state = type('State', (), {'list': lambda self: [{'projectId': 'p', 'status': 'running'}]})()
        request = type('Request', (), {'projectId': 'p', 'styleId': 's', 'categoryId': 'c',
                                       'model_dump': lambda self, **kw: {'projectId': 'p'}})()
        with patch('render_style.load_render_context', return_value={}), self.assertRaises(ProjectBusy):
            manager.create(request)

if __name__ == '__main__':
    unittest.main()
