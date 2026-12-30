import unittest
from unittest.mock import Mock, patch

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException, WebDriverException
from selenium.webdriver.common.by import By

from latchin_automation import DEFAULT_FSN, check_add_variant, click_add_variant, click_start_selling, normalize_fsn, product_url, read_brand_sizes, read_product_title, run_latchin_flow, wait_for_latch_form
from test_latchin_form import example_values


def control(text, visible=True):
    element = Mock(text=text)
    element.is_displayed.return_value = visible
    element.is_enabled.return_value = True
    element.get_attribute.return_value = ""
    return element


class LatchinCheckTests(unittest.TestCase):
    def test_url_and_input(self):
        self.assertEqual(normalize_fsn("  jeaht5nah4xgza7w "), DEFAULT_FSN)
        self.assertEqual(product_url(DEFAULT_FSN), "https://seller.flipkart.com/index.html#dashboard/listings/product/na?fsn=JEAHT5NAH4XGZA7W&marketPlaceFilter=FLIPKART")
        for value in ("", "BAD", DEFAULT_FSN + "&other=1"):
            with self.assertRaises(ValueError):
                product_url(value)

    def test_supplied_control_is_found_for_requested_fsn(self):
        driver = Mock()
        driver.find_elements.return_value = [control("\n  ADD   VARIANT\n")]
        self.assertTrue(check_add_variant(driver, DEFAULT_FSN, timeout=0))
        driver.find_elements.assert_called_with(By.CSS_SELECTOR, f'a.addVariantModalLink[data-productid="{DEFAULT_FSN}"]')

    def test_different_link_text_fails(self):
        driver = Mock()
        driver.find_elements.return_value = [control("OTHER ACTION")]
        self.assertFalse(check_add_variant(driver, DEFAULT_FSN, timeout=0))

    def test_missing_hidden_and_empty_controls_fail(self):
        driver = Mock()
        for elements in ([], [control("ADD VARIANT", visible=False)], [control("")]):
            driver.find_elements.return_value = elements
            self.assertFalse(check_add_variant(driver, DEFAULT_FSN, timeout=0))

    def test_waits_through_page_render_and_stale_elements(self):
        driver = Mock()
        driver.find_elements.side_effect = [[], StaleElementReferenceException(), [control("ADD VARIANT")]]
        self.assertTrue(check_add_variant(driver, DEFAULT_FSN, timeout=2))

    def test_reads_visible_title_for_exact_fsn(self):
        driver = Mock()
        unrelated = control("Other product")
        unrelated.get_attribute.return_value = "http://www.flipkart.com/product/p/itme?pid=OTHERFSN123456789"
        title = control("\n SDFLY Straight Fit Men White Jeans \n")
        title.get_attribute.return_value = f"http://www.flipkart.com/product/p/itme?pid={DEFAULT_FSN}"
        driver.find_elements.return_value = [unrelated, title]
        self.assertEqual(read_product_title(driver, DEFAULT_FSN, timeout=0), "SDFLY Straight Fit Men White Jeans")
        driver.find_elements.assert_called_with(By.CSS_SELECTOR, "div.productTitle a[href]")

    def test_missing_or_hidden_title_is_reported_as_missing(self):
        driver = Mock()
        hidden = control("Hidden title", visible=False)
        hidden.get_attribute.return_value = f"http://www.flipkart.com/product/p/itme?pid={DEFAULT_FSN}"
        for links in ([], [hidden]):
            driver.find_elements.return_value = links
            self.assertEqual(read_product_title(driver, DEFAULT_FSN, timeout=0), "")

    def test_clicks_matching_link_after_scrolling(self):
        driver = Mock()
        link = control("ADD VARIANT")
        driver.find_elements.return_value = [link]
        click_add_variant(driver, DEFAULT_FSN, timeout=0)
        driver.find_elements.assert_called_with(By.CSS_SELECTOR, f'a.addVariantModalLink[data-productid="{DEFAULT_FSN}"]')
        link.click.assert_called_once_with()
        self.assertIn("scrollIntoView", driver.execute_script.call_args_list[0].args[0])
        self.assertEqual(driver.execute_script.call_count, 1)

    def test_native_click_failure_uses_js_fallback(self):
        driver = Mock()
        link = control("ADD VARIANT")
        link.click.side_effect = WebDriverException("click intercepted")
        driver.find_elements.return_value = [link]
        click_add_variant(driver, DEFAULT_FSN, timeout=0)
        driver.execute_script.assert_called_with("arguments[0].click();", link)

    def test_missing_or_disabled_link_is_never_clicked(self):
        driver = Mock()
        disabled = control("ADD VARIANT")
        disabled.is_enabled.return_value = False
        for links in ([], [disabled]):
            driver.find_elements.return_value = links
            with self.assertRaises(TimeoutException):
                click_add_variant(driver, DEFAULT_FSN, timeout=0)
        disabled.click.assert_not_called()
        driver.execute_script.assert_not_called()

    def test_extracts_sizes_including_selected_and_disabled_buttons(self):
        driver = Mock()
        section = control("")
        buttons = [control(f"Number - {size}") for size in (34, 28, 30, 32, 36)]
        buttons[2].is_enabled.return_value = False
        section.find_elements.return_value = buttons + [control("Create New"), control("Number - 28")]
        driver.find_elements.return_value = [section]
        self.assertEqual(read_brand_sizes(driver, timeout=0), ["34", "28", "30", "32", "36"])
        self.assertIn("Brand Size", driver.find_elements.call_args.args[1])
        for button in buttons:
            button.click.assert_not_called()

    def test_missing_section_or_sizes_produces_clear_failure(self):
        driver = Mock()
        section = control("")
        section.find_elements.return_value = [control("Create New")]
        for sections in ([], [section]):
            driver.find_elements.return_value = sections
            with self.assertRaisesRegex(TimeoutException, "Brand Size section or its size buttons not found"):
                read_brand_sizes(driver, timeout=0)

    def test_ignores_hidden_sections_and_hidden_size_buttons(self):
        driver = Mock()
        hidden_section = control("", visible=False)
        section = control("")
        section.find_elements.return_value = [control("Number - 28", visible=False), control("Number - 30")]
        driver.find_elements.return_value = [hidden_section, section]
        self.assertEqual(read_brand_sizes(driver, timeout=0), ["30"])
        hidden_section.find_elements.assert_not_called()

    def test_waits_for_brand_size_section_after_navigation(self):
        driver = Mock()
        section = control("")
        section.find_elements.side_effect = [StaleElementReferenceException(), [control(" Number  -  28 \n")]]
        driver.find_elements.side_effect = [[], [section], [section]]
        self.assertEqual(read_brand_sizes(driver, timeout=2), ["28"])


class StartSellingTests(unittest.TestCase):
    def test_clicks_start_selling_link_with_native_click(self):
        driver = Mock()
        link = control(' START   SELLING ')
        driver.find_elements.return_value = [link]
        click_start_selling(driver, timeout=0)
        driver.find_elements.assert_called_with(By.CSS_SELECTOR, 'div.productOptions a.startSelling.listingsModalLink')
        link.click.assert_called_once()
        self.assertEqual(driver.execute_script.call_count, 1)

    def test_native_click_failure_uses_existing_js_fallback(self):
        driver = Mock()
        link = control('START SELLING')
        link.click.side_effect = WebDriverException('intercepted')
        driver.find_elements.return_value = [link]
        click_start_selling(driver, timeout=0)
        driver.execute_script.assert_called_with('arguments[0].click();', link)

    def test_missing_hidden_disabled_or_already_selling_is_not_clicked(self):
        driver = Mock()
        hidden = control('START SELLING', visible=False)
        disabled = control('START SELLING')
        disabled.get_attribute.side_effect = lambda name: 'startSelling disabled' if name == 'class' else ''
        aria_disabled = control('START SELLING')
        aria_disabled.get_attribute.side_effect = lambda name: 'true' if name == 'aria-disabled' else ''
        already_selling = control('ALREADY SELLING')
        for links in ([], [hidden], [disabled], [aria_disabled], [already_selling]):
            driver.find_elements.side_effect = lambda by, selector: [] if selector == '.ReactModal__Content' else links
            with self.assertRaisesRegex(ValueError, 'START SELLING was not found or clickable'):
                click_start_selling(driver, timeout=0)
            for link in links:
                link.click.assert_not_called()

    def test_ambiguous_active_links_fail_instead_of_clicking_wrong_product(self):
        driver = Mock()
        driver.find_elements.return_value = [control('START SELLING'), control('START SELLING')]
        with self.assertRaisesRegex(ValueError, 'Multiple active START SELLING'):
            click_start_selling(driver, timeout=0)

    def test_form_must_be_visible_before_filling(self):
        driver = Mock()
        for forms in ([], [control('', visible=False)]):
            driver.find_elements.return_value = forms
            with self.assertRaisesRegex(ValueError, 'latch-on form did not appear'):
                wait_for_latch_form(driver, timeout=0)
        driver.find_elements.return_value = [control('')]
        wait_for_latch_form(driver, timeout=0)
        driver.find_elements.assert_called_with(By.ID, 'latch-on-form')

    def flow_mocks(self):
        return {
            'check_add_variant': Mock(return_value=True),
            'read_product_title': Mock(return_value='Example jeans'),
            'click_add_variant': Mock(),
            'read_brand_sizes': Mock(return_value=['28', '30']),
            'click_brand_size': Mock(),
            'click_start_selling': Mock(),
            'wait_for_latch_form': Mock(),
            'fill_latchin_form': Mock(return_value=['Seller SKU ID']),
        }

    def test_full_flow_clicks_start_selling_after_size_and_before_form_fill(self):
        driver = Mock()
        mocks = self.flow_mocks()
        calls = Mock()
        for name, function in mocks.items():
            calls.attach_mock(function, name)
        with patch.multiple('latchin_automation', **mocks):
            run_latchin_flow(driver, DEFAULT_FSN, '28', example_values())
        self.assertEqual([call[0] for call in calls.mock_calls], [
            'check_add_variant', 'read_product_title', 'click_add_variant', 'read_brand_sizes',
            'click_brand_size', 'click_start_selling', 'wait_for_latch_form', 'fill_latchin_form',
        ])

    def test_each_fsn_opens_and_switches_to_a_new_tab_before_navigation(self):
        driver = Mock()
        with patch.multiple('latchin_automation', **self.flow_mocks()):
            run_latchin_flow(driver, DEFAULT_FSN, '28', example_values())
            run_latchin_flow(driver, DEFAULT_FSN, '30', example_values())
        calls = [(call[0], call.args) for call in driver.mock_calls
                 if call[0] in {'switch_to.new_window', 'get'}]
        self.assertEqual(calls, [
            ('switch_to.new_window', ('tab',)), ('get', (product_url(DEFAULT_FSN),)),
            ('switch_to.new_window', ('tab',)), ('get', (product_url(DEFAULT_FSN),)),
        ])

    def test_new_tab_failure_does_not_navigate_the_previous_tab(self):
        driver = Mock()
        driver.switch_to.new_window.side_effect = WebDriverException('new tab failed')
        with self.assertRaises(WebDriverException):
            run_latchin_flow(driver, DEFAULT_FSN, '28', example_values())
        driver.get.assert_not_called()

    def test_flow_result_keeps_the_sku_recorded_while_filling(self):
        mocks=self.flow_mocks()
        def fill(driver,values,**options):
            options['on_sku_entered']('BASE-A1B2C3D')
            return ['Seller SKU ID']
        mocks['fill_latchin_form'].side_effect=fill
        progress=Mock()
        with patch.multiple('latchin_automation',**mocks):
            result=run_latchin_flow(Mock(),DEFAULT_FSN,'28',example_values(),progress=progress)
        self.assertEqual(result.entered_sku,'BASE-A1B2C3D')
        progress.assert_any_call('sku_entered:BASE-A1B2C3D')

    def test_start_selling_failure_prevents_form_fill(self):
        mocks = self.flow_mocks()
        mocks['click_start_selling'].side_effect = ValueError('START SELLING missing')
        with patch.multiple('latchin_automation', **mocks):
            with self.assertRaisesRegex(ValueError, 'START SELLING missing'):
                run_latchin_flow(Mock(), DEFAULT_FSN, '28', example_values())
        mocks['fill_latchin_form'].assert_not_called()

    def test_opening_missing_control_uses_20_second_budget_and_never_fills(self):
        from latchin_automation import OpeningTaskUnavailable
        mocks=self.flow_mocks()
        mocks['check_add_variant'].return_value=False
        driver=Mock()
        with patch.multiple('latchin_automation',**mocks):
            with self.assertRaises(OpeningTaskUnavailable):
                run_latchin_flow(driver,DEFAULT_FSN,'28',example_values())
        driver.set_page_load_timeout.assert_called_once_with(20)
        self.assertLessEqual(mocks['check_add_variant'].call_args.kwargs['timeout'],20)
        mocks['fill_latchin_form'].assert_not_called()

    def test_navigation_timeout_does_not_add_a_second_20_second_wait(self):
        from latchin_automation import OpeningTaskUnavailable
        mocks=self.flow_mocks()
        mocks['check_add_variant'].return_value=False
        driver=Mock()
        driver.get.side_effect=TimeoutException()
        with patch.multiple('latchin_automation',**mocks), patch('latchin_automation.time.monotonic',side_effect=[100,121]):
            with self.assertRaises(OpeningTaskUnavailable):
                run_latchin_flow(driver,DEFAULT_FSN,'28',example_values())
        driver.execute_script.assert_called_once_with('window.stop();')
        self.assertEqual(mocks['check_add_variant'].call_args.kwargs['timeout'],0)

    def test_form_not_appearing_prevents_form_fill(self):
        mocks = self.flow_mocks()
        mocks['wait_for_latch_form'].side_effect = ValueError('Form did not appear')
        with patch.multiple('latchin_automation', **mocks):
            with self.assertRaisesRegex(ValueError, 'Form did not appear'):
                run_latchin_flow(Mock(), DEFAULT_FSN, '28', example_values())
        mocks['fill_latchin_form'].assert_not_called()


if __name__ == "__main__":
    unittest.main()
