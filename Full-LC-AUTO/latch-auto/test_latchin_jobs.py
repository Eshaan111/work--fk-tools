from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import threading
import tempfile

from latchin_form import ExcelInputCache
from latchin_jobs import (ACCOUNTS, LatchTask, QueueInputs, QueueRow, build_plan,
                          read_queue_inputs, refresh_task, status_is_done)
from test_latchin_form import example_values


HEADERS = ['FSN', 'SIZE', 'BRAND', 'VERTICAL', 'SEEMA', 'PRABHU','SKU_SEEMA','SKU_PRABHU']
FSN = 'JEAHJGX5FSRTAVUX'


def row(number=2, size='28', seema=False, prabhu=False):
    return QueueRow(number, FSN, size, 'WearWorld', 'WHITE BAGGY', seema, prabhu)


def queue_data(*rows):
    return QueueInputs(Path('queue.xlsx'), 'Sheet1', tuple(rows))


class FakeSheet:
    title = 'Sheet1'

    def __init__(self, rows):
        self.rows = [[SimpleNamespace(value=value, data_type='s') for value in row] for row in rows]

    def iter_rows(self, min_row=1):
        return iter(self.rows[min_row-1:])


class FakeWorkbook:
    def __init__(self, sheets):
        self.sheets = sheets
        self.close = Mock()

    def __iter__(self):
        return iter(self.sheets)


class QueueParsingTests(TestCase):
    def read(self, records, headers=HEADERS):
        workbook = FakeWorkbook([FakeSheet([headers, *records])])
        with patch('latchin_jobs.load_workbook', return_value=workbook):
            try:
                return read_queue_inputs(Path('queue.xlsx'))
            finally:
                workbook.close.assert_called_once()

    def record(self, **changes):
        record = dict(zip(HEADERS, [FSN, 28, 'WearWorld', 'WHITE BAGGY', 'NOT DONE', 'NOT DONE','','']))
        record.update(changes)
        return [record[h] for h in HEADERS]

    def test_done_and_pending_status_spellings(self):
        for status in ('DONE', ' done ', 1, 'ALREADY DONE'):
            self.assertTrue(status_is_done(status))
        for status in ('NOT DONE', 'notdone', ' NOT   DONE ', 0, None, ''):
            self.assertFalse(status_is_done(status))

    def test_unknown_status_is_rejected_instead_of_guessing(self):
        for status in ('maybe', 'failed', 2, 'yes'):
            with self.assertRaisesRegex(ValueError, 'Unknown account status'):
                status_is_done(status)

    def test_headers_can_be_reordered_and_have_case_or_spaces(self):
        headers = [' prabhu ', 'vertical', 'Brand', 'SIZE', 'SEEMA', 'FSN','sku_prabhu','sku_seema']
        result = self.read([['DONE', ' white   baggy ', 'WearWorld', 28.0, 'NOT DONE', FSN.lower(),'PRABHU-SKU','']], headers)
        self.assertEqual(result.rows[0].vertical, 'WHITE BAGGY')
        self.assertEqual(result.rows[0].size, '28')
        self.assertEqual(result.rows[0].fsn, FSN)
        self.assertTrue(result.rows[0].prabhu_done)
        self.assertEqual(result.rows[0].prabhu_sku,'PRABHU-SKU')

    def test_blank_rows_are_ignored(self):
        self.assertEqual(len(self.read([[None]*6, self.record(), [' ']*6]).rows), 1)

    def test_same_fsn_with_different_sizes_is_allowed(self):
        self.assertEqual(len(self.read([self.record(), self.record(SIZE=30)]).rows), 2)

    def test_same_fsn_size_twice_is_rejected_with_row_numbers(self):
        with self.assertRaisesRegex(ValueError, 'rows 2 and 3: duplicate FSN'):
            self.read([self.record(), self.record()])

    def test_missing_header_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'SKU_PRABHU'):
            self.read([], HEADERS[:-1])

    def test_duplicate_header_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'duplicate column headings'):
            self.read([], HEADERS + ['FSN'])

    def test_invalid_fsn_is_rejected_before_browser_launch(self):
        with self.assertRaisesRegex(ValueError, 'row 2: FSN must have 16'):
            self.read([self.record(FSN='bad')])

    def test_missing_size_or_vertical_is_rejected(self):
        for changes in ({'SIZE': None}, {'VERTICAL': ''}):
            with self.assertRaisesRegex(ValueError, 'SIZE and VERTICAL are required'):
                self.read([self.record(**changes)])

    def test_formula_status_is_rejected(self):
        sheet = FakeSheet([HEADERS, self.record()])
        sheet.rows[1][4].data_type = 'f'
        workbook = FakeWorkbook([sheet])
        with patch('latchin_jobs.load_workbook', return_value=workbook):
            with self.assertRaisesRegex(ValueError, 'plain values rather than formulas'):
                read_queue_inputs(Path('queue.xlsx'))
        workbook.close.assert_called_once()

    def test_two_matching_sheets_require_disambiguation(self):
        workbook = FakeWorkbook([FakeSheet([HEADERS]), FakeSheet([HEADERS])])
        with patch('latchin_jobs.load_workbook', return_value=workbook):
            with self.assertRaisesRegex(ValueError, 'exactly one sheet'):
                read_queue_inputs(Path('queue.xlsx'))


class PlanningTests(TestCase):
    def setUp(self):
        self.inputs = Mock()
        self.inputs.get_row.return_value = example_values()

    def test_both_pending_produce_two_account_tasks(self):
        tasks = build_plan(queue_data(row()), self.inputs)
        self.assertEqual([t.account for t in tasks], list(ACCOUNTS))

    def test_each_done_account_is_skipped_independently(self):
        for seema, prabhu, expected in [(True,False,['prabhu']), (False,True,['seema']), (True,True,[])]:
            tasks = build_plan(queue_data(row(seema=seema, prabhu=prabhu)), self.inputs)
            self.assertEqual([t.account for t in tasks], expected)

    def test_done_rows_need_no_input_mapping(self):
        self.inputs.get_row.side_effect = ValueError('missing')
        self.assertEqual(build_plan(queue_data(row(seema=True,prabhu=True)), self.inputs), ())
        self.inputs.get_row.assert_not_called()

    def test_inputs_are_looked_up_by_vertical_size_once_for_both_accounts(self):
        build_plan(queue_data(row(), replace(row(),number=3,fsn='JEAHJGX5SY7WYQZ9')), self.inputs)
        self.inputs.get_row.assert_called_once_with('WHITE BAGGY','28')

    def test_grouping_reuses_account_session_without_reordering_its_rows(self):
        tasks = build_plan(queue_data(row(),row(number=3,size='30')), self.inputs)
        self.assertEqual([(t.account,t.row.number) for t in tasks], [('seema',2),('seema',3),('prabhu',2),('prabhu',3)])

    def test_selected_account_filter_is_respected(self):
        self.assertEqual([t.account for t in build_plan(queue_data(row()),self.inputs,('prabhu',))], ['prabhu'])

    def test_invalid_or_duplicate_account_filters_fail(self):
        for accounts in ((), ('other',), ('seema','seema')):
            with self.assertRaisesRegex(ValueError, 'Choose SEEMA'):
                build_plan(queue_data(row()),self.inputs,accounts)

    def test_missing_mapping_names_queue_row_and_account(self):
        self.inputs.get_row.side_effect = ValueError('No input row')
        with self.assertRaisesRegex(ValueError, 'Queue row 2, SEEMA: No input row'):
            build_plan(queue_data(row()),self.inputs)

    def test_cached_task_values_cannot_be_mutated(self):
        task = build_plan(queue_data(row()),self.inputs)[0]
        with self.assertRaises(TypeError):
            task.values['sku_id'] = 'changed'

    def test_newly_done_account_is_skipped_on_refresh(self):
        task = build_plan(queue_data(row()),self.inputs)[0]
        self.assertIsNone(refresh_task(task,queue_data(row(seema=True)),self.inputs))

    def test_edited_fsn_size_vertical_or_brand_requires_reload(self):
        task = build_plan(queue_data(row()),self.inputs)[0]
        for changed in (replace(row(),fsn='JEAHJGX5SY7WYQZ9'), replace(row(),size='30'),
                        replace(row(),vertical='BLACK BAGGY'),replace(row(),brand='Other')):
            with self.assertRaisesRegex(ValueError, 'changed since loading'):
                refresh_task(task,queue_data(changed),self.inputs)

    def test_deleted_queue_row_requires_reload(self):
        task = build_plan(queue_data(row()),self.inputs)[0]
        with self.assertRaisesRegex(ValueError, 'changed since loading'):
            refresh_task(task,queue_data(),self.inputs)


class CacheTests(TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name)/'input.xlsx'
        self.path.write_bytes(b'fake workbook; reader is mocked')

    def test_repeated_reads_use_same_object_and_open_workbook_once(self):
        read = Mock(return_value=object())
        cache = ExcelInputCache(reader=read)
        first = cache.load(self.path)
        for _ in range(100):
            self.assertIs(cache.load(self.path),first)
        read.assert_called_once()

    def test_saved_change_invalidates_cached_snapshot(self):
        read = Mock(side_effect=[object(),object()])
        cache = ExcelInputCache(reader=read)
        first = cache.load(self.path)
        self.path.write_bytes(b'changed file length')
        self.assertIsNot(cache.load(self.path),first)
        self.assertEqual(read.call_count,2)

    def test_deleted_file_does_not_use_old_cached_data(self):
        cache = ExcelInputCache(reader=Mock(return_value=object()))
        cache.load(self.path)
        self.path.unlink()
        with self.assertRaisesRegex(ValueError,'file not found'):
            cache.load(self.path)

    def test_failed_refresh_does_not_return_stale_data(self):
        reader = Mock(side_effect=[object(),ValueError('corrupt file')])
        cache = ExcelInputCache(reader=reader)
        cache.load(self.path)
        self.path.write_bytes(b'bad')
        with self.assertRaisesRegex(ValueError,'corrupt file'):
            cache.load(self.path)

    def test_file_changed_during_read_is_retried_once(self):
        def read(path):
            if read.calls == 0:
                path.write_bytes(b'new file contents')
            read.calls += 1
            return object()
        read.calls = 0
        ExcelInputCache(reader=read).load(self.path)
        self.assertEqual(read.calls,2)

    def test_continuous_changes_fail_instead_of_returning_partial_data(self):
        def read(path):
            path.write_bytes(path.read_bytes()+b'x')
            return object()
        with self.assertRaisesRegex(ValueError,'changed while being read'):
            ExcelInputCache(reader=read).load(self.path)

    def test_clear_forces_a_fresh_read(self):
        reader = Mock(return_value=object())
        cache = ExcelInputCache(reader=reader)
        cache.load(self.path); cache.clear(); cache.load(self.path)
        self.assertEqual(reader.call_count,2)

    def test_cache_limit_evicts_oldest_file(self):
        other = self.path.with_name('other.xlsx'); other.write_bytes(b'other')
        reader = Mock(return_value=object())
        cache = ExcelInputCache(max_files=1,reader=reader)
        cache.load(self.path); cache.load(other); cache.load(self.path)
        self.assertEqual(reader.call_count,3)

