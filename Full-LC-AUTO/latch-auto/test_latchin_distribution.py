from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import latchin_paths
from latchin_queue import distribution_self_test


class DistributionTests(unittest.TestCase):
    def test_source_uses_code_folder_for_editable_data(self):
        with patch.object(latchin_paths.sys, 'frozen', False, create=True):
            self.assertEqual(latchin_paths.application_root(), Path(latchin_paths.__file__).resolve().parent)

    def test_frozen_app_uses_executable_folder_instead_of_internal_folder(self):
        executable = Path(tempfile.gettempdir()) / 'Latch-Auto' / 'Latch-Auto.exe'
        with patch.object(latchin_paths.sys, 'frozen', True, create=True), \
             patch.object(latchin_paths.sys, 'executable', str(executable)):
            self.assertEqual(latchin_paths.application_root(), executable.resolve().parent)

    def test_self_test_reads_existing_workbooks_without_changing_them(self):
        import json
        from latchin_jobs import DEFAULT_QUEUE_PATH
        from latchin_form import TEMPLATE_PATH
        before = {path: path.read_bytes() for path in (DEFAULT_QUEUE_PATH, TEMPLATE_PATH)}
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / 'check.json'
            distribution_self_test(report)
            result = json.loads(report.read_text(encoding='utf-8'))
            self.assertTrue(result['ok'])
            self.assertEqual(result['queue_path'], str(DEFAULT_QUEUE_PATH))
            self.assertEqual(result['input_path'], str(TEMPLATE_PATH))
        for path, contents in before.items():
            self.assertEqual(path.read_bytes(), contents)
