import unittest
from unittest.mock import Mock, patch, call

from latchin_form import sku_readable_tag, prepare_fill_values, VERTICAL_SKU_CODES
from latchin_queue import finish_completed_tab


class TabCleanupTests(unittest.TestCase):
    def test_waits_three_seconds_then_closes_only_work_tab_and_returns_to_anchor(self):
        driver=Mock(current_window_handle='work', window_handles=['anchor','work'])
        stop=Mock()
        actions=Mock()
        actions.attach_mock(stop.wait,'wait')
        actions.attach_mock(driver.switch_to.window,'switch')
        actions.attach_mock(driver.close,'close')
        finish_completed_tab(driver,stop)
        self.assertEqual(actions.mock_calls,[call.wait(3),call.switch('work'),call.close(),call.switch('anchor')])
        driver.quit.assert_not_called()

    def test_last_tab_is_never_closed(self):
        driver=Mock(current_window_handle='work',window_handles=['work'])
        with self.assertRaisesRegex(RuntimeError,'No anchor'):
            finish_completed_tab(driver,Mock())
        driver.close.assert_not_called()

    def test_failed_close_does_not_navigate_another_tab(self):
        driver=Mock(current_window_handle='work',window_handles=['anchor','work'])
        driver.close.side_effect=RuntimeError('browser failed')
        with self.assertRaises(RuntimeError):finish_completed_tab(driver,Mock())
        driver.switch_to.window.assert_called_once_with('work')


class ReadableSkuTests(unittest.TestCase):
    def test_all_seven_verticals_have_distinct_two_character_codes(self):
        self.assertEqual(len(set(VERTICAL_SKU_CODES.values())),7)
        for vertical,code in VERTICAL_SKU_CODES.items():
            self.assertEqual(sku_readable_tag(vertical,'34'),f'_{code}34')
        self.assertEqual(sku_readable_tag('white baggy','34.0'),'_WB34')
        self.assertEqual(sku_readable_tag('GREY BAGGY','34'),'_GR34')

    def test_full_sku_retains_random_code_and_does_not_mutate_cached_values(self):
        source={'sku_id':'BASE','_sku_tag':'_WB34'}
        with patch('latchin_form.generate_sku_suffix',return_value='A1B2C3D'):
            self.assertEqual(prepare_fill_values(source)['sku_id'],'BASEA1B2C3D_WB34')
        self.assertEqual(source['sku_id'],'BASE')

    def test_unknown_vertical_and_invalid_size_fail_clearly(self):
        for vertical,size in [('UNKNOWN','34'),('WHITE BAGGY',''),('WHITE BAGGY','345')]:
            with self.assertRaisesRegex(ValueError,'Cannot create SKU tag'):
                sku_readable_tag(vertical,size)
