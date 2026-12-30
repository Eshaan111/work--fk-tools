from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import Mock

from latchin_trace import RunTrace
from test_latchin_jobs import row
from latchin_jobs import LatchTask


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name)
        self.trace=RunTrace(self.root)
        self.task=LatchTask(row(),'seema',{})

    def test_event_persists_step_and_account_fsn_size(self):
        self.trace.event('step',self.task,'click_start_selling')
        record=json.loads(self.trace.json_path.read_text().splitlines()[0])
        self.assertEqual(record['step'],'click_start_selling')
        self.assertEqual(record['account'],'seema')
        self.assertEqual(record['fsn'],self.task.row.fsn)
        self.assertEqual(record['size'],'28')
        self.assertTrue(self.trace.log_path.is_file())

    def test_failure_saves_original_exception_and_browser_snapshot(self):
        driver=Mock(current_url='https://seller.flipkart.com/test',page_source='<html>error</html>')
        driver.save_screenshot.side_effect=lambda path:Path(path).write_bytes(b'fixture screenshot')
        self.trace.event('step',self.task,'verify:mrp')
        try:raise ValueError('MRP did not persist')
        except ValueError as exc:
            detail=self.trace.failure(driver,self.task,'error',str(exc),exc)
        self.assertIn('verify:mrp',detail)
        self.assertIn('ValueError: MRP did not persist',detail)
        self.assertTrue((self.root/'last_run_error.txt').is_file())
        folder=next(self.trace.folder.glob('001_*'))
        record=json.loads((folder/'error.json').read_text())
        self.assertEqual(record['exception_type'],'ValueError')
        self.assertEqual(record['step'],'verify:mrp')
        self.assertTrue((folder/'page.png').is_file())
        self.assertEqual((folder/'page.html').read_text(),'<html>error</html>')

    def test_failed_browser_snapshot_does_not_hide_original_failure(self):
        driver=Mock(current_url='unavailable',page_source='')
        driver.save_screenshot.side_effect=RuntimeError('browser crashed')
        text=self.trace.failure(driver,self.task,'error','Original error')
        self.assertIn('Original error',text)
        record=json.loads(next(self.trace.folder.glob('001_*/error.json')).read_text())
        self.assertIn('browser crashed',record['snapshot_errors'][0])

    def test_each_run_has_its_own_folder_and_latest_pointer(self):
        second=RunTrace(self.root)
        self.assertNotEqual(second.folder,self.trace.folder)
        self.assertEqual((self.root/'latest_run.txt').read_text(),str(second.folder))

    def test_summary_keeps_all_failures_and_the_exact_entered_sku(self):
        self.trace.event('step',self.task,'sku_entered:BASE-A1B2C3D_WB28')
        self.trace.event('step',self.task,'submit')
        self.trace.failure(None,self.task,'submit_error','Unknown submit outcome')
        self.trace.failure(None,self.task,'cleanup_error','Failed to close tab')
        text=(self.trace.folder/'errors-summary.txt').read_text()
        self.assertIn('Unknown submit outcome',text)
        self.assertIn('Failed to close tab',text)
        self.assertIn('BASE-A1B2C3D_WB28',text)
        record=json.loads(next(self.trace.folder.glob('001_*/error.json')).read_text())
        self.assertEqual(record['entered_sku'],'BASE-A1B2C3D_WB28')
