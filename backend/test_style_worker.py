import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from backend.edit_common import write_json
from backend.style_worker import generate
DESIGN = {'name': 'Nét tím', 'description': 'Nét vẽ tím trên nền giấy sáng.',
          'asset_mode': 'code', 'reason': 'Nét đơn giản được dựng bằng hình học.',
          'background': '#ffffff', 'palette': [{'name': 'Mực', 'hex': '#8065cb'}],
          'traits': {'Nét vẽ': 'Mảnh'}, 'visual': {'outline': 'thin violet lines'},
          'composition': {'readability': 'high'}, 'animation': {'motion': 'gentle finite motion'},
          'positive': ['thin lines'], 'negative': ['watermark'],
          'sample_scene': 'Một hình tròn chuyển động nhẹ nhàng.',
          'assistant_message': 'Đã tạo phong cách Canvas Only.'}


class StyleWorkerNewFlowTests(unittest.TestCase):
    def test_design_writes_style_json_and_skill_without_legacy_imports(self):
        design = {key: value for key, value in DESIGN.items() if key != 'name'}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'references').mkdir()
            write_json(root / 'job.json', {'id': 'a' * 32, 'revision': 1,
                'design': None, 'displayName': 'Phong cách mới',
                'messages': [{'role': 'user', 'text': 'Phong cách tối giản', 'images': []}],
                'preview': None})
            with patch('backend.agent.text_request.request_text', return_value=json.dumps(design)), \
                    patch('backend.style_worker.generate_preview'):
                generate(root, lambda **event: None)
            output = root / 'versions' / '1'
            self.assertIsInstance(json.loads((output / 'design.json').read_text(encoding='utf-8')), dict)
            self.assertTrue((output / 'style.json').is_file())
            self.assertIn('## Visual rules', (output / 'SKILL.md').read_text(encoding='utf-8'))
        code = 'import sys; import backend.style_worker; print(any(x in sys.modules for x in ("plant_kurzge", "motion_canvas_motion")))'
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), 'False')
