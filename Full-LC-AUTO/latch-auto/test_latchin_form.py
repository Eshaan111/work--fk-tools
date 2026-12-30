from pathlib import Path
import os
import unittest
from unittest.mock import Mock, patch

from selenium import webdriver
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service

from latchin_form import AUTOMATED_FIELDS, EXCEL_INPUT_CACHE, FIELDS, TEMPLATE_PATH, fill_latchin_form, find_select_option, generate_sku_suffix, load_latchin_row, prepare_fill_values, validate_values


def example_values():
    return dict(zip([f['name'] for f in FIELDS], [
        'TEST-SKU-28', 'Active', '999', '417', '1', 'Seller', 'instock', '2', '10',
        'Flipkart', '0', '0', '0', '10', '10', '2', '0.3', '62034200', '0',
        'GST_APPAREL', 'India', 'Example manufacturer', 'Example packer', 'Example importer',
    ]))


class LatchinExcelTests(unittest.TestCase):
    def setUp(self):
        EXCEL_INPUT_CACHE.clear()

    def test_importer_is_optional_and_manufacturer_and_packer_have_independent_selectors(self):
        values = example_values()
        values.pop('importer_details')
        validate_values(values)
        self.assertIn('manufacturer_details', [f['name'] for f in AUTOMATED_FIELDS])
        manufacturer=next(f for f in AUTOMATED_FIELDS if f['name']=='manufacturer_details')
        self.assertEqual(manufacturer['selector'],'#latch-on-form [name="manufacturer_details"]')
        values.pop('manufacturer_details')
        with self.assertRaisesRegex(ValueError,'Manufacturer Details'):
            validate_values(values)
        packer = next(f for f in AUTOMATED_FIELDS if f['name'] == 'packer_details')
        self.assertEqual(packer['selector'], '#latch-on-form [name="packer_details"]')

    def test_blank_row_requires_user_values(self):
        with self.assertRaisesRegex(ValueError, 'Fill these required Excel fields'):
            validate_values({})

    def test_zero_is_valid_but_dimension_minimum_is_enforced(self):
        values = example_values()
        values['stock_size'] = '0'
        validate_values(values)
        values['weight_p0'] = '0'
        with self.assertRaisesRegex(ValueError, 'Weight must be at least'):
            validate_values(values)

    def test_missing_required_input_and_nonfinite_numbers_fail(self):
        values = example_values()
        values['mrp'] = ''
        with self.assertRaisesRegex(ValueError, 'MRP'):
            validate_values(values)
        values['mrp'] = 'NaN'
        with self.assertRaisesRegex(ValueError, 'MRP must be a number'):
            validate_values(values)

    def workbook(self, duplicate=False):
        headers = ['Vertical', 'Size'] + [f['label'] + (' *' if f['required'] else '') for f in FIELDS]
        values = example_values()
        row = ['WHITE BAGGY', 28] + [values[f['name']] for f in FIELDS]
        def cells(values):
            return [Mock(value=value, data_type='s') for value in values]
        sheet = Mock()
        sheet.iter_rows.return_value = iter([cells(headers), cells(row)] + ([cells(row)] if duplicate else []))
        workbook = Mock(sheetnames=['Latchin Inputs'])
        workbook.__getitem__ = Mock(return_value=sheet)
        return workbook

    def test_matches_vertical_size_and_keeps_exact_sku(self):
        workbook = self.workbook()
        with patch('latchin_form.load_workbook', return_value=workbook):
            values = load_latchin_row(TEMPLATE_PATH, 'WHITE BAGGY', '28')
        self.assertEqual(values['sku_id'], 'TEST-SKU-28')
        self.assertEqual(len(values), 24)
        workbook.close.assert_called_once()

    def test_duplicate_matches_are_rejected(self):
        with patch('latchin_form.load_workbook', return_value=self.workbook(duplicate=True)):
            with self.assertRaisesRegex(ValueError, 'Duplicate Excel rows'):
                load_latchin_row(TEMPLATE_PATH, 'WHITE BAGGY', '28')


class SkuSuffixTests(unittest.TestCase):
    def test_full_generated_sku_is_captured_once_at_input(self):
        field=next(f for f in FIELDS if f['name']=='sku_id')
        control=Mock()
        control.get_property.return_value='BASE-A1B2C3D'
        capture=Mock()
        source={'sku_id':'BASE-'}
        with patch('latchin_form.AUTOMATED_FIELDS',[field]), \
             patch('latchin_form.wait_for_field',return_value=control), \
             patch('latchin_form.generate_sku_suffix',return_value='A1B2C3D') as generate:
            fill_latchin_form(Mock(),source,timeout=0,on_sku_entered=capture)
        capture.assert_called_once_with('BASE-A1B2C3D')
        generate.assert_called_once()
        self.assertEqual(source['sku_id'],'BASE-')

    def test_suffix_is_exactly_seven_alphanumeric_characters_with_both_types(self):
        for _ in range(250):
            suffix = generate_sku_suffix()
            self.assertRegex(suffix, r'^[A-Z0-9]{7}$')
            self.assertTrue(any(c.isalpha() for c in suffix))
            self.assertTrue(any(c.isdigit() for c in suffix))

    def test_suffix_is_appended_without_changing_cached_base(self):
        source = {'sku_id': 'BASE-', 'stock_size': '0'}
        with patch('latchin_form.generate_sku_suffix', return_value='A1B2C3D') as generate:
            result = prepare_fill_values(source)
        self.assertEqual(result, {'sku_id': 'BASE-A1B2C3D', 'stock_size': '0'})
        self.assertEqual(source['sku_id'], 'BASE-')
        generate.assert_called_once_with()

    def test_each_fill_uses_fresh_suffix_without_stacking(self):
        source = {'sku_id': 'BASE-'}
        with patch('latchin_form.generate_sku_suffix', side_effect=['A1B2C3D', 'E4F5G6H']):
            first = prepare_fill_values(source)
            second = prepare_fill_values(source)
        self.assertEqual(first['sku_id'], 'BASE-A1B2C3D')
        self.assertEqual(second['sku_id'], 'BASE-E4F5G6H')

    def test_blank_base_does_not_generate_orphan_suffix(self):
        for value in ('', '   '):
            with patch('latchin_form.generate_sku_suffix') as generate:
                prepare_fill_values({'sku_id': value})
                generate.assert_not_called()


class DropdownLabelTests(unittest.TestCase):
    def test_express_matches_either_display_casing(self):
        for displayed in ('express','Express','EXPRESS'):
            option=Mock(text=displayed)
            self.assertIs(find_select_option([option],'Express'),option)
            self.assertIs(find_select_option([option],'express'),option)

    def test_label_whitespace_is_normalized(self):
        option=Mock(text='  Made   In India  ')
        self.assertIs(find_select_option([option],'Made In India'),option)

    def test_backend_value_fallback_remains_exact(self):
        option=Mock(text='Express')
        option.get_attribute.return_value='EXPRESS'
        self.assertIs(find_select_option([option],'EXPRESS'),option)
        self.assertIsNone(find_select_option([option],'not-a-real-option'))


@unittest.skipUnless(os.getenv('LATCHIN_BROWSER_TEST') == '1', 'Opt-in local Firefox fixture test')
class LatchinBrowserTests(unittest.TestCase):
    def test_start_selling_opens_hidden_form_before_waiting_for_fields(self):
        from latchin_automation import click_start_selling, wait_for_latch_form
        options = Options()
        options.add_argument('-headless')
        service = Service(executable_path=os.environ['GECKODRIVER_PATH'], log_output=os.devnull)
        driver = webdriver.Firefox(options=options, service=service)
        try:
            driver.get((Path(__file__).parent / 'tests/fixtures/latchin_form.html').resolve().as_uri())
            driver.execute_script("""
                const form = document.getElementById('latch-on-form');
                form.hidden = true;
                const actions = document.createElement('div');
                actions.className = 'productOptions';
                actions.innerHTML = '<a class="startSelling listingsModalLink">START SELLING</a>';
                actions.firstElementChild.addEventListener('click', () => { form.hidden = false; });
                document.body.prepend(actions);
            """)
            self.assertFalse(driver.find_element('id', 'latch-on-form').is_displayed())
            click_start_selling(driver, timeout=2)
            wait_for_latch_form(driver, timeout=2)
            self.assertTrue(driver.find_element('id', 'latch-on-form').is_displayed())
        finally:
            driver.quit()

    def test_manufacturer_and_packer_fill_when_india_removes_importer(self):
        options = Options()
        options.add_argument('-headless')
        service = Service(executable_path=os.environ['GECKODRIVER_PATH'], log_output=os.devnull)
        driver = webdriver.Firefox(options=options, service=service)
        try:
            driver.get((Path(__file__).parent / 'tests/fixtures/latchin_form.html').resolve().as_uri())
            driver.execute_script("window.clicks=[]; document.addEventListener('click',e=>{if(e.target.tagName==='BUTTON')window.clicks.push(e.target.textContent)});")
            driver.execute_script("""
                document.querySelector('[name=country_of_origin]').addEventListener('change', e => {
                    if (e.target.value === 'IN') document.querySelector('[name=importer_details]')?.remove();
                });
            """)
            driver.find_elements = Mock(wraps=driver.find_elements)
            progress=Mock()
            with patch('latchin_form.generate_sku_suffix', return_value='A1B2C3D') as generate:
                capture=Mock()
                filled = fill_latchin_form(driver, example_values(), timeout=2,progress=progress,on_sku_entered=capture)
            capture.assert_called_once_with('TEST-SKU-28A1B2C3D')
            generate.assert_called_once_with()
            self.assertEqual(len(filled), 23)
            self.assertIn('Manufacturer Details', filled)
            self.assertNotIn('Importer Details', filled)
            progress.assert_any_call('skip_missing_field:importer_details')
            self.assertNotIn('fill:importer_details',[call.args[0] for call in progress.call_args_list])
            self.assertTrue(driver.execute_script("return document.querySelector('[name=importer_details]') === null"))
            self.assertEqual(driver.execute_script("return document.querySelector('[name=manufacturer_details]').value"), 'Example manufacturer')
            self.assertEqual(driver.execute_script("return document.querySelector('[name=packer_details]').value"), 'Example packer')
            self.assertEqual(driver.execute_script("return document.querySelector('[name=sku_id]').value"), 'TEST-SKU-28A1B2C3D')
            self.assertEqual(driver.execute_script("return document.querySelector('[name=listing_status]').value"), 'ACTIVE')
            self.assertEqual(driver.execute_script("return document.querySelector('[name=country_of_origin]').value"), 'IN')
            self.assertEqual(driver.execute_script('return window.clicks'), [])
        finally:
            driver.quit()


if __name__ == '__main__':
    unittest.main()
