from dataclasses import replace
from pathlib import Path
import tempfile
import threading
import unittest
import os
from unittest.mock import Mock, patch

from latchin_jobs import build_plan,limit_latching_tasks
from latchin_queue import BrowserSetupError, account_profiles, run_automatic_queue
from latchin_submit import SubmitResult
from latchin_automation import VariantAlreadyExists, OpeningTaskUnavailable
from test_latchin_form import example_values
from test_latchin_jobs import queue_data, row


class AutomaticQueueTests(unittest.TestCase):
    def setUp(self):
        self.inputs=Mock()
        self.inputs.get_row.return_value=example_values()
        self.queue=queue_data(row(),row(number=3,size='30'))
        self.tasks=build_plan(self.queue,self.inputs)
        self.stop=threading.Event()
        self.emit=Mock()
        self.execute=Mock(return_value=Mock(title='Jeans',filled_fields=('SKU',),entered_sku='BASE-A1B2C3D'))
        self.submit=Mock(return_value=SubmitResult('success',True,1))
        self.write=Mock()
        self.close=Mock()
        self.existing_write=Mock()
        self.finish_tab=Mock()
        self.pending_close=Mock()
        self.drivers=[Mock(),Mock()]
        self.factory=Mock(side_effect=self.drivers)

    def run_queue(self,on_failure=None):
        with patch('latchin_queue.QUEUE_INPUT_CACHE.load',return_value=self.queue), \
             patch('latchin_queue.EXCEL_INPUT_CACHE.load',return_value=self.inputs):
            return run_automatic_queue(self.tasks,Path('queue.xlsx'),Path('inputs.xlsx'),
                {'seema':Path('s'),'prabhu':Path('p')},self.emit,self.stop,
                self.factory,self.execute,self.submit,self.write,self.close,on_failure=on_failure,
                existing_writer=self.existing_write,tab_finisher=self.finish_tab,
                pending_tab_closer=self.pending_close)

    def test_unavailable_opening_skips_pending_without_pausing_or_writing_and_continues(self):
        self.execute.side_effect=[OpeningTaskUnavailable('20-second opening limit'),
                                  self.execute.return_value,self.execute.return_value,self.execute.return_value]
        handler=Mock()
        summary=self.run_queue(on_failure=handler)
        self.assertEqual((summary.completed,summary.skipped,summary.failed),(3,1,0))
        self.pending_close.assert_called_once_with(self.drivers[0])
        self.assertEqual(self.submit.call_count,3)
        self.assertEqual(self.write.call_count,3)
        self.assertNotIn(self.tasks[0],[c.args[1] for c in self.write.call_args_list])
        self.existing_write.assert_not_called()
        handler.assert_not_called()

    def test_failed_tab_cleanup_restarts_browser_and_continues(self):
        self.execute.side_effect=[OpeningTaskUnavailable('missing')]+[self.execute.return_value]*3
        self.pending_close.side_effect=[RuntimeError('browser lost'),RuntimeError('browser lost')]
        self.drivers=[Mock(),Mock(),Mock()]
        self.factory.side_effect=self.drivers
        result=self.run_queue(on_failure=Mock())
        self.assertEqual((result.completed,result.skipped),(3,1))
        self.assertEqual(self.factory.call_count,3)
        self.assertEqual(self.write.call_count,3)

    def test_confirmed_existing_variant_saves_done_without_submit_and_advances(self):
        self.execute.side_effect = [VariantAlreadyExists('Variant already created.'), self.execute.return_value,
                                   self.execute.return_value, self.execute.return_value]
        summary = self.run_queue()
        self.assertEqual(summary.completed, 4)
        self.assertEqual(summary.failed, 0)
        self.existing_write.assert_called_once_with(Path('queue.xlsx'), self.tasks[0])
        self.assertEqual(self.submit.call_count, 3)
        self.assertEqual(self.write.call_count, 3)
        self.assertEqual(self.close.call_count, 3)
        self.emit.assert_any_call('already_exists', self.tasks[0], 'Variant already created.')

    def test_plain_missing_start_selling_never_marks_existing_done(self):
        self.execute.side_effect = ValueError('START SELLING unavailable')
        summary = self.run_queue()
        self.assertEqual(summary.completed, 0)
        self.existing_write.assert_not_called()
        self.write.assert_not_called()
        self.submit.assert_not_called()

    def test_existing_variant_save_failure_is_logged_and_next_task_runs(self):
        self.execute.side_effect=[VariantAlreadyExists('already exists')]+[self.execute.return_value]*3
        self.existing_write.side_effect=PermissionError('Excel locked')
        handler=Mock()
        result=self.run_queue(on_failure=handler)
        self.assertEqual((result.completed,result.failed),(3,1))
        handler.assert_called_once()
        self.pending_close.assert_called_once()

    def test_all_pending_tasks_fill_submit_save_and_close_without_manual_input(self):
        result=self.run_queue()
        self.assertEqual(result.completed,4)
        for function in (self.execute,self.submit,self.write,self.close):
            self.assertEqual(function.call_count,4)
        self.assertEqual(result.halt_reason,'')
        self.assertEqual(self.finish_tab.call_count,4)

    def test_failure_does_not_pull_in_tasks_beyond_selected_limit(self):
        self.tasks=limit_latching_tasks(self.tasks,2)
        self.execute.side_effect=[ValueError('field unavailable'),self.execute.return_value]
        result=self.run_queue()
        self.assertEqual((result.completed,result.failed),(1,1))
        self.assertEqual(self.execute.call_count,2)
        self.factory.assert_called_once()
        self.write.assert_called_once()
        self.assertEqual(self.write.call_args.args[1].account,'seema')

    def test_queue_attaches_the_current_vertical_and_size_tag_before_real_flow(self):
        with patch('latchin_queue.run_latchin_flow', self.execute):
            self.run_queue()
        self.assertEqual([c.args[3]['_sku_tag'] for c in self.execute.call_args_list],
                         ['_WB28','_WB30','_WB28','_WB30'])

    def test_cleanup_failure_continues_after_done_save_without_resubmitting(self):
        self.finish_tab.side_effect=RuntimeError('tab failed')
        result=self.run_queue()
        self.assertEqual(result.completed,4)
        self.assertEqual(result.halt_reason,'')
        self.assertEqual(self.write.call_count,4)
        self.assertEqual(self.pending_close.call_count,4)

    def test_failed_form_never_closes_a_task_tab(self):
        self.execute.side_effect=ValueError('field missing')
        self.run_queue()
        self.finish_tab.assert_not_called()

    def test_each_task_saves_done_before_closing_and_before_starting_next(self):
        calls=Mock()
        for name,function in [('fill',self.execute),('submit',self.submit),('save',self.write),('close',self.close)]:
            calls.attach_mock(function,name)
        self.run_queue()
        self.assertEqual([call[0] for call in calls.mock_calls],['fill','submit','save','close']*4)

    def test_one_firefox_per_account_is_reused_and_closed(self):
        self.run_queue()
        self.assertEqual(self.factory.call_count,2)
        for driver in self.drivers:
            driver.quit.assert_called_once()
        self.assertEqual([c.args[1].account for c in self.write.call_args_list],['seema','seema','prabhu','prabhu'])
        self.assertTrue(all(c.args[2]=='BASE-A1B2C3D' for c in self.write.call_args_list))

    def test_stop_before_run_starts_no_browser(self):
        self.stop.set()
        result=self.run_queue()
        self.assertTrue(result.stopped)
        self.factory.assert_not_called()

    def test_stop_after_fill_prevents_submit(self):
        def fill(*args):
            self.stop.set()
            return Mock(filled_fields=('SKU',))
        self.execute.side_effect=fill
        self.run_queue()
        self.submit.assert_not_called()
        self.write.assert_not_called()

    def test_stop_during_successful_submit_still_saves_and_closes_then_stops(self):
        def submit(*args,**kwargs):
            self.stop.set()
            return SubmitResult('success',True,1)
        self.submit.side_effect=submit
        result=self.run_queue()
        self.assertEqual(result.completed,1)
        self.write.assert_called_once()
        self.close.assert_called_once()
        self.execute.assert_called_once()

    def test_unconfirmed_submit_is_logged_and_not_retried_while_next_tasks_run(self):
        self.submit.side_effect=[SubmitResult('unconfirmed',False,1,message='Success not confirmed')]+[SubmitResult('success',True,1)]*3
        calls=Mock()
        handler=Mock()
        calls.attach_mock(handler,'diagnostics')
        calls.attach_mock(self.pending_close,'close_failed_tab')
        result=self.run_queue(on_failure=handler)
        self.assertEqual((result.completed,result.failed),(3,1))
        self.assertEqual([c[0] for c in calls.mock_calls],['diagnostics','close_failed_tab'])
        self.assertEqual(self.submit.call_count,4)
        self.assertEqual(self.write.call_count,3)
        self.assertNotIn(self.tasks[0],[c.args[1] for c in self.write.call_args_list])

    def test_ambiguous_submit_exception_is_not_retried_and_next_task_runs(self):
        self.submit.side_effect=[RuntimeError('connection lost after click')]+[SubmitResult('success',True,1)]*3
        result=self.run_queue()
        self.assertEqual((result.completed,result.failed),(3,1))
        self.assertEqual(self.submit.call_count,4)
        self.assertEqual(self.write.call_count,3)
        self.pending_close.assert_called_once()

    def test_known_validation_block_stays_pending_and_next_task_runs(self):
        self.submit.side_effect=[SubmitResult('blocked',False,1,message='MRP too low')]+[SubmitResult('success',True,1)]*3
        result=self.run_queue()
        self.assertEqual((result.completed,result.failed),(3,1))
        self.assertEqual(self.write.call_count,3)
        self.assertEqual(self.close.call_count,3)

    def test_diagnostic_callback_failure_does_not_stop_next_task(self):
        self.execute.side_effect=[ValueError('missing field')]+[self.execute.return_value]*3
        handler=Mock(side_effect=OSError('cannot write snapshot'))
        result=self.run_queue(on_failure=handler)
        self.assertEqual((result.completed,result.failed),(3,1))
        self.pending_close.assert_called_once()
        self.assertIn('trace_error',[c.args[0] for c in self.emit.call_args_list])

    def test_fill_failure_is_not_submitted_and_next_task_runs(self):
        self.execute.side_effect=[ValueError('Size missing')]+[Mock(filled_fields=('SKU',),entered_sku='BASE-A1B2C3D')]*3
        result=self.run_queue()
        self.assertEqual((result.completed,result.failed),(3,1))
        self.assertEqual(self.submit.call_count,3)

    def test_done_save_failure_logs_sku_and_continues_without_resubmitting(self):
        self.write.side_effect=[PermissionError('Excel locked'),None,None,None]
        handler=Mock()
        result=self.run_queue(on_failure=handler)
        self.assertEqual((result.completed,result.failed),(3,1))
        self.assertEqual(self.submit.call_count,4)
        self.assertIn('BASE-A1B2C3D',handler.call_args.args[3])
        self.assertIn('Do not resubmit',handler.call_args.args[3])
        self.pending_close.assert_called_once()

    def test_popup_close_failure_keeps_done_saved_and_continues(self):
        self.close.side_effect=[ValueError('close icon missing'),None,None,None]
        result=self.run_queue()
        self.assertEqual(result.completed,4)
        self.assertEqual(self.write.call_count,4)
        self.pending_close.assert_called_once()

    def test_newly_done_rows_are_skipped_without_browser(self):
        self.queue=queue_data(replace(row(),seema_done=True,prabhu_done=True),replace(row(number=3,size='30'),seema_done=True,prabhu_done=True))
        result=self.run_queue()
        self.assertEqual(result.skipped,4)
        self.factory.assert_not_called()

    def test_edited_queue_identity_halts_before_filling(self):
        self.queue=queue_data(replace(row(),vertical='BLACK BAGGY'),row(number=3,size='30'))
        result=self.run_queue()
        self.assertIn('Reload the queue',result.halt_reason)
        self.execute.assert_not_called()

    def test_browser_startup_failure_stops_instead_of_repeating_for_every_row(self):
        self.factory.side_effect=RuntimeError('profile in use')
        result=self.run_queue()
        self.assertIn('profile in use',result.halt_reason)
        self.factory.assert_called_once()

    def test_browser_setup_error_keeps_opened_driver_available_for_inspection(self):
        self.factory.side_effect=BrowserSetupError(self.drivers[0],ValueError('maximize failed'))
        def hold(driver,*args):
            self.assertIs(driver,self.drivers[0])
            driver.quit.assert_not_called()
            self.stop.set()
        result=self.run_queue(on_failure=hold)
        self.assertIn('maximize failed',result.halt_reason)
        self.drivers[0].quit.assert_called_once()

    def test_error_holds_browser_and_stops_further_tasks_until_user_stops(self):
        self.execute.side_effect=ValueError('MRP field missing')
        paused=threading.Event(); release=threading.Event(); finished=threading.Event()
        errors=[]
        def hold(driver,task,kind,message,exception):
            self.assertIs(driver,self.drivers[0])
            self.assertEqual(str(exception),'MRP field missing')
            paused.set()
            release.wait(5)
        def run():
            try:self.run_queue(on_failure=hold)
            except Exception as exc:errors.append(exc)
            finally:finished.set()
        worker=threading.Thread(target=run)
        worker.start()
        try:
            self.assertTrue(paused.wait(2),'Failure never reached pause callback')
            self.assertFalse(finished.is_set())
            self.drivers[0].quit.assert_not_called()
            self.execute.assert_called_once()
            self.submit.assert_not_called()
        finally:
            self.stop.set();release.set();worker.join(3)
        self.assertTrue(finished.is_set())
        self.assertEqual(errors,[])
        self.drivers[0].quit.assert_called_once()

    def test_unconfirmed_submit_uses_error_pause_before_browser_cleanup(self):
        self.submit.return_value=SubmitResult('unconfirmed',False,1,message='No success screen')
        def hold(driver,task,kind,message,exception):
            self.drivers[0].quit.assert_not_called()
            self.assertEqual(kind,'submission_paused')
            self.stop.set()
        pause=Mock(side_effect=hold)
        self.run_queue(on_failure=pause)
        pause.assert_called_once()
        self.write.assert_not_called()

    def test_mrp_retry_success_is_saved_once_without_refilling(self):
        self.tasks=self.tasks[:1]
        self.submit.return_value=SubmitResult('success',True,2, message='MRP corrected')
        self.run_queue()
        self.execute.assert_called_once()
        self.write.assert_called_once()
        self.assertEqual(self.write.call_args.args[2],'BASE-A1B2C3D')
        self.close.assert_called_once()

    def test_uncaptured_sku_prevents_submission_and_done_save(self):
        self.tasks=self.tasks[:1]
        self.execute.return_value=Mock(title='Jeans',filled_fields=('SKU',),entered_sku='')
        result=self.run_queue()
        self.assertEqual(result.failed,1)
        self.submit.assert_not_called()
        self.write.assert_not_called()

    def test_missing_profile_does_not_fall_back_to_other_seller(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError,'No other account will be substituted'):
                account_profiles({'ASUS / seema':Path(directory)},'ASUS',('prabhu',))


@unittest.skipUnless(os.getenv('LATCHIN_BROWSER_TEST')=='1','Opt-in automatic local Firefox workflow')
class AutomaticBrowserTests(unittest.TestCase):
    def test_two_tasks_fill_retry_save_close_and_advance_without_next(self):
        from selenium import webdriver
        from selenium.webdriver.firefox.options import Options
        from selenium.webdriver.firefox.service import Service
        from latchin_form import fill_latchin_form
        from latchin_submit import close_success_popup
        inputs=Mock()
        values=example_values(); values['mrp']='45999'
        inputs.get_row.return_value=values
        source=queue_data(row(),row(number=3,size='30'))
        tasks=build_plan(source,inputs,('seema',))
        saves=[]; closed=[]; browsers=[]; events=Mock()
        def factory(*args):
            options=Options(); options.add_argument('-headless')
            service=Service(executable_path=os.environ['GECKODRIVER_PATH'],log_output=os.devnull)
            driver=webdriver.Firefox(options=options,service=service)
            browsers.append(driver)
            return driver
        def fill(driver,fsn,size,data):
            driver.get((Path(__file__).parent/'tests/fixtures/latchin_form.html').resolve().as_uri())
            driver.execute_script("""
                const mrp=document.querySelector('[name=mrp]');
                let wrapper=mrp.parentElement;
                while(!wrapper.querySelector('label[for=mrp]'))wrapper=wrapper.parentElement;
                wrapper.classList.add('styles__FormItem-fixture');
                const error=document.createElement('div');
                error.className='styles__ErrorBlock-fixture'; error.hidden=true;
                error.textContent='Maximum retail price is not within allowed limit, Average price is 1351. Please enter correct value.';
                wrapper.after(error);
                window.submitCount=0;
                const submit=[...document.querySelectorAll('button')].find(b=>b.textContent==='Submit');
                submit.addEventListener('click',event=>{
                    event.preventDefault();window.submitCount++;
                    if(mrp.value!=='1351'){error.hidden=false;return;}
                    error.hidden=true;
                    const modal=document.createElement('div');modal.className='ReactModal__Content';
                    modal.innerHTML='<div class="styles__ModalTitle-fixture">Listing added successfully</div><button data-testid="close-icon">×</button><button>Go to My Listings</button>';
                    modal.querySelector('[data-testid=close-icon]').addEventListener('click',()=>modal.remove());
                    document.body.append(modal);
                });
            """)
            fields=fill_latchin_form(driver,data,timeout=2)
            entered=driver.find_element('name','sku_id').get_property('value')
            return Mock(title='Fixture jeans',filled_fields=tuple(fields),entered_sku=entered)
        def save(path,task,sku):
            saves.append((task.row.number,task.account,sku))
        def close(driver):
            close_success_popup(driver,timeout=2)
            closed.append(driver.execute_script("return {submits:window.submitCount,mrp:document.querySelector('[name=mrp]').value,packer:document.querySelector('[name=packer_details]').value}"))
        try:
            with patch('latchin_queue.QUEUE_INPUT_CACHE.load',return_value=source), \
                 patch('latchin_queue.EXCEL_INPUT_CACHE.load',return_value=inputs):
                result=run_automatic_queue(tasks,Path('queue.xlsx'),Path('inputs.xlsx'),{'seema':Path('profile')},
                    events,threading.Event(),driver_factory=factory,execute=fill,done_writer=save,popup_closer=close)
            self.assertEqual(result.completed,2,msg=f'{result}; events={events.call_args_list}')
            self.assertEqual(result.halt_reason,'')
            self.assertEqual(len(browsers),1)
            self.assertEqual([(number,account) for number,account,sku in saves],[(2,'seema'),(3,'seema')])
            for number,account,sku in saves:self.assertRegex(sku,r'^TEST-SKU-28[A-Z0-9]{7}$')
            self.assertEqual(closed,[{'submits':2,'mrp':'1351','packer':'Example packer'}]*2)
        finally:
            for driver in browsers:
                try:driver.quit()
                except Exception:pass
