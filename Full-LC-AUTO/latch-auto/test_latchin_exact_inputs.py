from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
import threading
import unittest
from unittest.mock import Mock,patch

from latchin_form import ExcelInputs,ExcelRow,MissingInputRow
from latchin_jobs import build_plan
from latchin_queue import run_automatic_queue
from latchin_submit import SubmitResult
from test_latchin_form import example_values
from test_latchin_jobs import row,queue_data


def exact_inputs(size='32'):
    values=example_values();values['mrp']='1499'
    return ExcelInputs(Path('inputs.xlsx'),MappingProxyType({('ICE BAGGY',size):(
        ExcelRow(2,MappingProxyType(values),()),)}))


class ExactInputTests(unittest.TestCase):
    def test_size_38_is_missing_even_when_size_32_exists(self):
        inputs=exact_inputs()
        with self.assertRaises(MissingInputRow):inputs.get_row('ICE BAGGY','38')
        with self.assertRaises(MissingInputRow):inputs.get_row('WHITE BAGGY','32')
        self.assertEqual(inputs.get_row('ICE BAGGY','32')['mrp'],'1499')

    def test_plan_keeps_explicit_skip_records_and_never_borrows_other_sizes(self):
        inputs=exact_inputs()
        queue=queue_data(replace(row(number=226,size='38'),vertical='ICE BAGGY'),
                         replace(row(number=227,size='32'),vertical='ICE BAGGY'))
        tasks=build_plan(queue,inputs)
        skipped=[task for task in tasks if task.row.size=='38']
        self.assertEqual(len(skipped),2)
        for task in skipped:
            self.assertEqual(dict(task.values),{})
            self.assertIn('38',task.skip_reason)
            self.assertIn('226',task.skip_reason)
        for task in tasks:
            if task.row.size=='32':self.assertEqual(task.values['mrp'],'1499')

    def execute_queue(self,queue,inputs,tasks=None):
        tasks=tasks or build_plan(queue,inputs)
        self.factory=Mock(return_value=Mock())
        self.execute=Mock(return_value=Mock(entered_sku='BASE-A1B2C3D_IB32'))
        self.writer=Mock();self.events=Mock()
        with patch('latchin_queue.QUEUE_INPUT_CACHE.load',return_value=queue),patch('latchin_queue.EXCEL_INPUT_CACHE.load',return_value=inputs):
            return run_automatic_queue(tasks,Path('queue.xlsx'),Path('inputs.xlsx'),
                {'seema':Path('s'),'prabhu':Path('p')},self.events,threading.Event(),
                driver_factory=self.factory,execute=self.execute,
                submitter=Mock(return_value=SubmitResult('success',True,1)),done_writer=self.writer,
                popup_closer=Mock(),tab_finisher=Mock())

    def test_queue_skips_38_and_fills_only_exact_32_for_both_accounts(self):
        queue=queue_data(replace(row(number=226,size='38'),vertical='ICE BAGGY'),
                         replace(row(number=227,size='32'),vertical='ICE BAGGY'))
        result=self.execute_queue(queue,exact_inputs())
        self.assertEqual((result.completed,result.skipped,result.failed),(2,2,0))
        self.assertEqual(self.execute.call_count,2)
        self.assertTrue(all(c.args[2]=='32' and c.args[3]['mrp']=='1499' for c in self.execute.call_args_list))
        self.assertTrue(all(c.args[1].row.size=='32' for c in self.writer.call_args_list))
        self.assertEqual([c.args[0] for c in self.events.call_args_list].count('pending_skip'),2)

    def test_all_unsupported_tasks_open_no_browser_and_write_no_done(self):
        queue=queue_data(replace(row(size='38'),vertical='ICE BAGGY'))
        result=self.execute_queue(queue,exact_inputs())
        self.assertEqual((result.completed,result.skipped),(0,2))
        self.factory.assert_not_called();self.execute.assert_not_called();self.writer.assert_not_called()

    def test_removed_input_row_is_rechecked_and_does_not_use_cached_task_values(self):
        queue=queue_data(replace(row(size='32'),vertical='ICE BAGGY'))
        tasks=build_plan(queue,exact_inputs())
        removed=ExcelInputs(Path('inputs.xlsx'),MappingProxyType({}))
        result=self.execute_queue(queue,removed,tasks)
        self.assertEqual(result.skipped,2)
        self.execute.assert_not_called();self.writer.assert_not_called();self.factory.assert_not_called()

    def test_invalid_existing_input_rows_are_not_misclassified_as_missing(self):
        values=example_values();values['mrp']='invalid price'
        invalid=ExcelInputs(Path('inputs.xlsx'),{('ICE BAGGY','32'):(ExcelRow(2,values,()),)})
        queue=queue_data(replace(row(size='32'),vertical='ICE BAGGY'))
        with self.assertRaisesRegex(ValueError,'must be a number'):build_plan(queue,invalid)
