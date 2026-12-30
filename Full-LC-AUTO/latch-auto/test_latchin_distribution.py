from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import latchin_paths
from latchin_queue import distribution_self_test


class DistributionTests(unittest.TestCase):
    def test_first_use_copies_seed_but_never_overwrites_an_existing_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'LATCH DATA (legacy backup).xlsx').write_bytes(b'initial queue')
            target=root/'images'/'LATCH DATA.xlsx';target.parent.mkdir()
            with patch.object(latchin_paths,'APP_ROOT',root), patch.object(latchin_paths,'queue_path_for_laptop',return_value=target):
                self.assertEqual(latchin_paths.ensure_queue_location('HP'),target)
                self.assertEqual(target.read_bytes(),b'initial queue')
                target.write_bytes(b'newer user data')
                latchin_paths.ensure_queue_location('HP')
                self.assertEqual(target.read_bytes(),b'newer user data')

    def test_missing_laptop_drive_is_reported_instead_of_using_the_local_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/'missing-drive'/'LATCH DATA.xlsx'
            with patch.object(latchin_paths,'queue_path_for_laptop',return_value=target):
                with self.assertRaisesRegex(FileNotFoundError,'not available'):
                    latchin_paths.ensure_queue_location('VAIO')

    def test_queue_routes_to_listing_images_folder_on_all_three_laptops(self):
        self.assertEqual(latchin_paths.queue_path_for_laptop('ASUS'),
                         Path('C:/work-mom/LISTING IMAGES AUTOMATED/LATCH DATA.xlsx'))
        for laptop in ('HP','VAIO'):
            self.assertEqual(latchin_paths.queue_path_for_laptop(laptop),
                             Path('G:/Other computers/My Laptop/work-mom/LISTING IMAGES AUTOMATED/LATCH DATA.xlsx'))

    def test_missing_queue_route_does_not_silently_use_an_old_local_copy(self):
        with self.assertRaisesRegex(ValueError,'not configured'):
            latchin_paths.queue_path_for_laptop('MISSING')

    def test_explicit_laptop_override_is_honoured_without_requiring_its_drive_here(self):
        with patch.dict(latchin_paths.os.environ, {'FK_LAPTOP_NAME':'HP'}):
            self.assertEqual(latchin_paths.configured_laptop(),'HP')
            self.assertEqual(latchin_paths.queue_path_for_laptop(),latchin_paths.queue_path_for_laptop('HP'))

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
