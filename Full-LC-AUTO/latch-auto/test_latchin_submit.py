from decimal import Decimal
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from selenium import webdriver
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service

from latchin_submit import (MRP_ERROR_XPATH, MrpError, detect_mrp_error,
                            close_success_popup, detect_listing_success, parse_allowed_mrp, submit_with_mrp_retry, wait_submission_result)


MESSAGE = 'Maximum retail price is not within allowed limit, Average price is 1351. Please enter correct value.'


class MrpParsingTests(unittest.TestCase):
    def test_supplied_error_extracts_1351(self):
        self.assertEqual(parse_allowed_mrp(MESSAGE), Decimal('1351'))

    def test_case_spaces_currency_and_decimal_formats(self):
        for message, expected in [
            ('AVERAGE  PRICE IS ₹ 1,351.50.', '1351.50'),
            ('Allowed MRP: INR 1351', '1351'),
            ('Recommended price = Rs. 1,35,100.50', '135100.50'),
            ('Permitted price is 1351.00', '1351.00'),
        ]:
            self.assertEqual(parse_allowed_mrp(message), Decimal(expected))

    def test_labelled_price_wins_over_other_numbers(self):
        self.assertEqual(parse_allowed_mrp('Entered 45999. Average price is 1351. Selling price 351.'), Decimal('1351'))

    def test_changed_wording_with_one_amount_is_accepted(self):
        self.assertEqual(parse_allowed_mrp('Please use 1351 instead.'), Decimal('1351'))

    def test_discount_percentage_is_never_used_as_mrp(self):
        for message in ('Your discount % cannot exceed 90.', 'Discount cannot exceed 90', 'Maximum discount 90%'):
            self.assertIsNone(parse_allowed_mrp(message))

    def test_multiple_distinct_unlabelled_amounts_are_ambiguous(self):
        self.assertIsNone(parse_allowed_mrp('Enter between 1000 and 1351.'))

    def test_multiple_conflicting_labelled_limits_are_ambiguous(self):
        self.assertIsNone(parse_allowed_mrp('Average price is 1351. Allowed price is 1400.'))

    def test_no_amount_or_negative_amount_is_not_guessed(self):
        for message in ('Enter a valid MRP', '', 'Average price is -1351'):
            self.assertIsNone(parse_allowed_mrp(message))

    def test_same_repeated_amount_is_not_ambiguous(self):
        self.assertEqual(parse_allowed_mrp('Use 1351. Repeat: 1351.'), Decimal('1351'))


class MrpDetectionTests(unittest.TestCase):
    def test_uses_only_error_immediately_after_mrp_wrapper(self):
        driver = Mock()
        error = Mock(text=MESSAGE)
        error.is_displayed.return_value = True
        driver.find_elements.return_value = [error]
        detected = detect_mrp_error(driver)
        self.assertEqual(detected.allowed_mrp, Decimal('1351'))
        self.assertIn("input[@name='mrp']", MRP_ERROR_XPATH)
        self.assertIn('following-sibling::*[1]', MRP_ERROR_XPATH)
        driver.find_elements.assert_called_once_with('xpath', MRP_ERROR_XPATH)

    def test_hidden_error_is_ignored(self):
        driver = Mock()
        error = Mock(text=MESSAGE)
        error.is_displayed.return_value = False
        driver.find_elements.return_value = [error]
        self.assertIsNone(detect_mrp_error(driver))

    def test_absent_error_does_not_mean_success(self):
        driver = Mock()
        driver.find_elements.return_value = []
        self.assertEqual(wait_submission_result(driver, None, 0), ('unconfirmed', None))

    def test_explicit_success_detector_has_priority(self):
        driver = Mock()
        detector = Mock(return_value=True)
        self.assertEqual(wait_submission_result(driver, detector, 0), ('success', None))
        driver.find_elements.assert_not_called()


class SubmitRetryTests(unittest.TestCase):
    def run_case(self, outcomes, selling='351', current='45999', amount='1351'):
        self.click = Mock()
        self.edit = Mock()
        self.read = Mock(side_effect=lambda driver,name,timeout: Decimal(selling if name=='flipkart_selling_price' else current))
        self.wait = Mock(side_effect=outcomes)
        driver = Mock()
        driver.find_elements.return_value = []
        with patch('latchin_submit.click_submit',self.click), patch('latchin_submit.change_mrp_only',self.edit), \
             patch('latchin_submit.read_price',self.read), patch('latchin_submit.wait_submission_result',self.wait):
            return submit_with_mrp_retry(driver,timeout=0)

    def error(self, amount='1351'):
        return ('mrp_error', MrpError(MESSAGE, Decimal(amount) if amount is not None else None))

    def test_corrects_only_mrp_and_retries_exactly_once(self):
        result = self.run_case([self.error(),('unconfirmed',None)])
        self.assertEqual(result.adjusted_mrp,Decimal('1351'))
        self.assertEqual(result.submits,2)
        self.assertFalse(result.success_confirmed)
        self.edit.assert_called_once()
        self.assertEqual(self.edit.call_args.args[1],Decimal('1351'))
        self.assertEqual(self.click.call_count,2)

    def test_below_or_equal_selling_price_is_blocked(self):
        for selling in ('1351','1400'):
            result = self.run_case([self.error()],selling=selling)
            self.assertEqual(result.state,'blocked')
            self.edit.assert_not_called()
            self.assertEqual(self.click.call_count,1)

    def test_equal_or_higher_recommended_mrp_is_applied_and_retried(self):
        for current in ('1351','1000'):
            with self.subTest(current=current):
                result = self.run_case([self.error(),('success',None)],current=current)
                self.assertTrue(result.success_confirmed)
                self.assertEqual(result.submits,2)
                self.edit.assert_called_once()
                self.assertEqual(self.edit.call_args.args[1],Decimal('1351'))

    def test_trace_example_can_raise_mrp_from_1499_to_2465(self):
        result=self.run_case([self.error('2465'),('success',None)],current='1499',selling='459')
        self.assertEqual(result.adjusted_mrp,Decimal('2465'))
        self.assertTrue(result.success_confirmed)
        self.assertEqual(self.click.call_count,2)
        self.read.assert_called_once()

    def test_unparseable_error_never_changes_any_field(self):
        result = self.run_case([self.error(None)])
        self.assertEqual(result.state,'blocked')
        self.edit.assert_not_called()
        self.read.assert_not_called()

    def test_no_mrp_error_does_not_retry_submit(self):
        result = self.run_case([('unconfirmed',None)])
        self.assertFalse(result.success_confirmed)
        self.assertEqual(self.click.call_count,1)
        self.edit.assert_not_called()

    def test_repeated_error_stops_after_two_submits(self):
        result = self.run_case([self.error(),self.error()])
        self.assertEqual(result.state,'blocked')
        self.assertEqual(self.click.call_count,2)
        self.edit.assert_called_once()

    def test_future_success_flag_can_confirm_first_or_second_submit(self):
        first = self.run_case([('success',None)])
        self.assertTrue(first.success_confirmed)
        self.assertEqual(first.submits,1)
        second = self.run_case([self.error(),('success',None)])
        self.assertTrue(second.success_confirmed)
        self.assertEqual(second.submits,2)

    def test_stop_before_submit_does_not_click(self):
        with patch('latchin_submit.click_submit') as click:
            result=submit_with_mrp_retry(Mock(),stop_requested=lambda:True)
        self.assertEqual(result.submits,0)
        click.assert_not_called()

    def test_stop_after_mrp_error_prevents_correction_and_retry(self):
        driver=Mock(); driver.find_elements.return_value=[]
        with patch('latchin_submit.click_submit') as click, \
             patch('latchin_submit.wait_submission_result',return_value=self.error()), \
             patch('latchin_submit.read_price',side_effect=[Decimal('351'),Decimal('45999')]), \
             patch('latchin_submit.change_mrp_only') as edit:
            result=submit_with_mrp_retry(driver,stop_requested=Mock(side_effect=[False,True]))
        self.assertEqual(result.state,'stopped')
        click.assert_called_once()
        edit.assert_not_called()


class SuccessScreenTests(unittest.TestCase):
    def modal(self, title='Listing added successfully', footer='Go to My Listings', visible=True):
        modal=Mock()
        modal.is_displayed.return_value=visible
        title_node=Mock(text=title); title_node.is_displayed.return_value=True
        button=Mock(text=footer); button.is_displayed.return_value=True
        modal.find_elements.side_effect=lambda by,selector: [button] if selector=='button' else [title_node]
        return modal

    def test_exact_visible_title_and_listing_button_confirm_success(self):
        driver=Mock(); driver.find_elements.return_value=[self.modal()]
        self.assertTrue(detect_listing_success(driver))

    def test_hidden_success_wrong_title_and_unrelated_dialog_do_not_count(self):
        driver=Mock()
        for modal in (self.modal(visible=False),self.modal(title='Listing could not be added'),self.modal(footer='Submit')):
            driver.find_elements.return_value=[modal]
            self.assertFalse(detect_listing_success(driver))

    def test_missing_modal_is_not_success(self):
        driver=Mock(); driver.find_elements.return_value=[]
        self.assertFalse(detect_listing_success(driver))

    def test_old_success_visible_before_submit_cannot_mark_a_new_job_done(self):
        driver=Mock(); driver.find_elements.return_value=[self.modal()]
        with patch('latchin_submit.click_submit') as click:
            with self.assertRaisesRegex(ValueError,'already visible before Submit'):
                submit_with_mrp_retry(driver,timeout=0)
        click.assert_not_called()

    def test_closes_only_success_modal_and_waits_until_it_is_gone(self):
        driver=Mock(); modal=Mock(); icon=Mock()
        icon.is_displayed.return_value=True
        icon.is_enabled.return_value=True
        modal.find_elements.return_value=[icon]
        with patch('latchin_submit.find_success_modal',side_effect=[modal,modal,None]):
            close_success_popup(driver,timeout=0)
        modal.find_elements.assert_called_once_with('css selector','[data-testid="close-icon"]')
        icon.click.assert_called_once()

    def test_already_closed_success_requires_no_extra_click(self):
        driver=Mock()
        with patch('latchin_submit.find_success_modal',return_value=None):
            close_success_popup(driver,timeout=0)
        driver.execute_script.assert_not_called()

    def test_missing_close_icon_has_clear_failure(self):
        driver=Mock(); modal=Mock(); modal.find_elements.return_value=[]
        with patch('latchin_submit.find_success_modal',return_value=modal):
            with self.assertRaisesRegex(ValueError,'success popup could not be closed'):
                close_success_popup(driver,timeout=0)


@unittest.skipUnless(os.getenv('LATCHIN_BROWSER_TEST')=='1','Opt-in local Firefox MRP fixture test')
class MrpBrowserTests(unittest.TestCase):
    def test_retry_preserves_sku_packer_and_form_and_ignores_discount(self):
        options=Options(); options.add_argument('-headless')
        service=Service(executable_path=os.environ['GECKODRIVER_PATH'],log_output=os.devnull)
        driver=webdriver.Firefox(options=options,service=service)
        try:
            url=(Path(__file__).parent/'tests/fixtures/mrp_error.html').resolve().as_uri()
            driver.get(url)
            result=submit_with_mrp_retry(driver,timeout=2)
            self.assertTrue(result.success_confirmed)
            self.assertEqual(result.submits,2)
            self.assertEqual(driver.execute_script('return window.submitCount'),2)
            self.assertEqual(driver.current_url,url)
            self.assertEqual(driver.find_element('name','mrp').get_property('value'),'1351')
            self.assertEqual(driver.find_element('name','sku_id').get_property('value'),'BASE-A1B2C3D')
            self.assertEqual(driver.find_element('name','packer_details').get_property('value'),'Original packer')
            self.assertEqual(driver.find_element('name','flipkart_selling_price').get_property('value'),'351')
            # Only the discount error is visible now: it must not be treated as MRP.
            driver.execute_script("document.getElementById('discount-error').hidden=false")
            self.assertIsNone(detect_mrp_error(driver))
        finally:
            driver.quit()


if __name__=='__main__':
    unittest.main()
