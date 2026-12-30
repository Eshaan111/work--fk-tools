from pathlib import Path
from types import SimpleNamespace
import shutil
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from latchin_jobs import LatchTask, mark_task_done, mark_task_already_exists
from test_latchin_jobs import queue_data,row


class DoneWriteTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory(); self.addCleanup(self.directory.cleanup)
        self.path=Path(self.directory.name)/'queue.xlsx'; self.path.write_bytes(b'original')
        self.cells={5:SimpleNamespace(value='NOT DONE'),6:SimpleNamespace(value='NOT DONE'),
                    7:SimpleNamespace(value=''),8:SimpleNamespace(value='')}
        self.sheet=Mock()
        self.sheet.__getitem__=Mock(return_value=[SimpleNamespace(value=v,column=i+1) for i,v in enumerate(['FSN','SIZE','BRAND','VERTICAL','SEEMA','PRABHU','SKU_SEEMA','SKU_PRABHU'])])
        self.sheet.cell.side_effect=lambda row,column:self.cells[column]
        self.workbook=Mock()
        self.workbook.__getitem__=Mock(return_value=self.sheet)
        self.workbook.save.side_effect=lambda path:Path(path).write_bytes(b'updated')
        self.queue=queue_data(row())
        self.task=LatchTask(row(),'seema',{})

    def write(self):
        with patch('latchin_jobs.QUEUE_INPUT_CACHE.load',return_value=self.queue), \
             patch('latchin_jobs.load_workbook',return_value=self.workbook):
            return mark_task_done(self.path,self.task,'BASE-A1B2C3D')

    def test_writes_only_seema_and_keeps_prabhu_pending(self):
        self.assertTrue(self.write())
        self.assertEqual(self.cells[5].value,'DONE')
        self.assertEqual(self.cells[6].value,'NOT DONE')
        self.assertEqual(self.cells[7].value,'BASE-A1B2C3D')
        self.assertEqual(self.cells[7].number_format,'@')
        self.assertEqual(self.cells[8].value,'')
        self.assertEqual(self.path.read_bytes(),b'updated')
        self.workbook.close.assert_called_once()

    def test_numeric_zero_status_is_saved_as_one(self):
        self.cells[5].value=0
        self.write()
        self.assertEqual(self.cells[5].value,1)

    def test_existing_variant_updates_only_account_status_preserving_skus(self):
        for account, column in [('seema', 5), ('prabhu', 6)]:
            with self.subTest(account=account):
                self.cells[5].value = 0
                self.cells[6].value = 0
                self.cells[7].value = 'OLD-SEEMA-SKU'
                self.cells[8].value = 'OLD-PRABHU-SKU'
                with patch('latchin_jobs.QUEUE_INPUT_CACHE.load', return_value=self.queue), \
                     patch('latchin_jobs.load_workbook', return_value=self.workbook):
                    self.assertTrue(mark_task_already_exists(self.path, LatchTask(row(), account, {})))
                self.assertEqual(self.cells[column].value, 1)
                self.assertEqual(self.cells[11-column].value, 0)
                self.assertEqual(self.cells[7].value, 'OLD-SEEMA-SKU')
                self.assertEqual(self.cells[8].value, 'OLD-PRABHU-SKU')

    def test_existing_variant_does_not_need_or_invent_a_sku(self):
        with patch('latchin_jobs.QUEUE_INPUT_CACHE.load', return_value=self.queue), \
             patch('latchin_jobs.load_workbook', return_value=self.workbook):
            mark_task_already_exists(self.path, self.task)
        self.assertEqual(self.cells[5].value, 'DONE')
        self.assertEqual(self.cells[7].value, '')
        self.assertEqual(self.cells[8].value, '')

    def test_existing_variant_cannot_mark_a_changed_row_done(self):
        with patch('latchin_jobs.QUEUE_INPUT_CACHE.load', return_value=queue_data(row(size='30'))):
            with self.assertRaisesRegex(ValueError, 'Queue row changed'):
                mark_task_already_exists(self.path, self.task)
        self.assertEqual(self.path.read_bytes(), b'original')

    def test_prabhu_success_does_not_change_seema(self):
        self.task=LatchTask(row(),'prabhu',{})
        self.write()
        self.assertEqual(self.cells[5].value,'NOT DONE')
        self.assertEqual(self.cells[6].value,'DONE')
        self.assertEqual(self.cells[8].value,'BASE-A1B2C3D')
        self.assertEqual(self.cells[7].value,'')

    def test_blank_sku_cannot_save_done(self):
        with self.assertRaisesRegex(ValueError,'exact entered SKU'):
            mark_task_done(self.path,self.task,'')
        self.assertEqual(self.path.read_bytes(),b'original')

    def test_missing_account_sku_column_cannot_partially_save_done(self):
        self.sheet.__getitem__.return_value=self.sheet.__getitem__.return_value[:6]
        with self.assertRaisesRegex(ValueError,'SKU_SEEMA is missing'):
            self.write()
        self.workbook.save.assert_not_called()
        self.assertEqual(self.cells[5].value,'NOT DONE')

    def test_different_sku_on_already_done_account_is_not_overwritten(self):
        self.queue=queue_data(replace(row(),seema_done=True,seema_sku='EXISTING-SKU'))
        with self.assertRaisesRegex(ValueError,'different SKU'):
            self.write()
        self.workbook.save.assert_not_called()

    def test_same_confirmed_sku_and_done_is_idempotent(self):
        self.queue=queue_data(replace(row(),seema_done=True,seema_sku='BASE-A1B2C3D'))
        self.assertFalse(self.write())
        self.workbook.save.assert_not_called()

    def test_changed_row_is_not_marked_done(self):
        self.queue=queue_data(row(size='30'))
        with self.assertRaisesRegex(ValueError,'Queue row changed'):
            self.write()
        self.workbook.save.assert_not_called()
        self.assertEqual(self.path.read_bytes(),b'original')

    def test_external_edit_during_save_is_not_overwritten(self):
        def save(path):
            Path(path).write_bytes(b'updated')
            self.path.write_bytes(b'newer user edit')
        self.workbook.save.side_effect=save
        with self.assertRaisesRegex(ValueError,'newer file was not overwritten'):
            self.write()
        self.assertEqual(self.path.read_bytes(),b'newer user edit')
        self.assertEqual(list(Path(self.directory.name).glob('.*.xlsx')),[])

    def test_locked_destination_keeps_source_and_cleans_temporary_file(self):
        with patch('latchin_jobs.os.replace',side_effect=PermissionError('locked')):
            with self.assertRaises(PermissionError):
                self.write()
        self.assertEqual(self.path.read_bytes(),b'original')
        self.assertEqual(list(Path(self.directory.name).glob('.*.xlsx')),[])


class DoneWorkbookIntegrationTests(unittest.TestCase):
    def test_real_workbook_save_changes_only_the_confirmed_account_cell(self):
        from openpyxl import load_workbook
        from latchin_jobs import DEFAULT_QUEUE_PATH, QUEUE_INPUT_CACHE
        if not DEFAULT_QUEUE_PATH.is_file():
            self.skipTest('Bundled queue workbook is not available.')
        source_bytes=DEFAULT_QUEUE_PATH.read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            copy=Path(directory)/'queue.xlsx'
            shutil.copy2(DEFAULT_QUEUE_PATH,copy)
            snapshot=QUEUE_INPUT_CACHE.load(copy)
            if not snapshot.rows:
                self.skipTest('Queue has no rows for an integration fixture.')
            first=snapshot.rows[0]
            workbook=load_workbook(copy)
            sheet=workbook[snapshot.sheet]
            columns={str(cell.value).strip().upper():cell.column for cell in sheet[1]}
            sheet.cell(first.number,columns['SEEMA']).value=0
            workbook.save(copy); workbook.close()
            QUEUE_INPUT_CACHE.clear()
            workbook=load_workbook(copy)
            before=[[cell.value for cell in cells] for cells in workbook[snapshot.sheet]]
            workbook.close()
            current=QUEUE_INPUT_CACHE.load(copy).rows[0]
            self.assertTrue(mark_task_done(copy,LatchTask(current,'seema',{}),'REAL-TEST-A1B2C3D'))
            workbook=load_workbook(copy)
            after=[[cell.value for cell in cells] for cells in workbook[snapshot.sheet]]
            workbook.close()
            expected=[list(values) for values in before]
            expected[current.number-1][columns['SEEMA']-1]=1
            expected[current.number-1][columns['SKU_SEEMA']-1]='REAL-TEST-A1B2C3D'
            self.assertEqual(after,expected)
            self.assertTrue(QUEUE_INPUT_CACHE.load(copy).rows[0].seema_done)
        self.assertEqual(DEFAULT_QUEUE_PATH.read_bytes(),source_bytes)
