from pathlib import Path
import tempfile
import unittest

from backend.output_paths import named_output, output_id, project_slug, resolve_output


class OutputPathTests(unittest.TestCase):
    def test_vietnamese_and_unsafe_titles_are_portable_folder_names(self):
        self.assertEqual(project_slug('Điều gì xảy ra / nếu Internet: biến mất?'),
                         'dieu-gi-xay-ra-neu-internet-bien-mat')
        self.assertEqual(project_slug('  ../\\💡:*?  '), 'du-an')
        self.assertLessEqual(len(project_slug('Đường dài ' * 160)), 100)

    def test_same_title_keeps_separate_runs_and_legacy_results_resolve(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = named_output(root, 'a' * 32, 'Dự án')
            second = named_output(root, 'b' * 32, 'Dự án')
            legacy = root / ('c' * 32)
            for directory in (first, second, legacy):
                directory.mkdir()
                self.assertEqual(resolve_output(root, output_id(directory)), directory)
            self.assertNotEqual(first, second)
            self.assertEqual(resolve_output(root, 'd' * 32), root / ('d' * 32))
            with self.assertRaises(FileNotFoundError):
                resolve_output(root, '../outside')
            self.assertIsNone(output_id('development-copy'))


if __name__ == '__main__':
    unittest.main()
