import unittest
from unittest.mock import Mock,patch

from selenium.webdriver.common.keys import Keys

from latchin_form import AUTOMATED_FIELDS,OPTIONAL_SHIPPING_FEES,fill_latchin_form


class OptionalShippingFeeTests(unittest.TestCase):
    def setUp(self):
        self.fields=[f for f in AUTOMATED_FIELDS if f['name'] in OPTIONAL_SHIPPING_FEES or f['name']=='packer_details']
        self.values={f['name']:'0' if f['name'] in OPTIONAL_SHIPPING_FEES else 'Made In India' for f in self.fields}
        self.controls={}
        self.progress=Mock()
        self.driver=Mock()
        self.driver.find_elements.side_effect=lambda by,selector:[self.controls[selector]] if selector in self.controls else []

    def control(self,field,visible=True):
        state={'value':''}
        control=Mock()
        control.is_displayed.return_value=visible
        control.is_enabled.return_value=True
        control.get_dom_attribute.return_value=None
        control.get_property.side_effect=lambda name:state['value']
        def type_keys(*keys):
            if keys==(Keys.BACKSPACE,):state['value']=''
            elif len(keys)==1 and keys[0]!=Keys.TAB:state['value']+=keys[0]
        control.send_keys.side_effect=type_keys
        self.controls[field['selector']]=control
        return control

    def fill(self):
        with patch('latchin_form.AUTOMATED_FIELDS',self.fields):
            return fill_latchin_form(self.driver,self.values,timeout=0,progress=self.progress)

    def test_all_three_absent_fees_are_skipped_and_packer_still_fills(self):
        packer=next(f for f in self.fields if f['name']=='packer_details')
        self.control(packer)
        self.assertEqual(self.fill(),['Packer Details'])
        skipped=[c.args[0] for c in self.progress.call_args_list if c.args[0].startswith('skip_missing_fee:')]
        self.assertEqual(set(skipped),{f'skip_missing_fee:{name}' for name in OPTIONAL_SHIPPING_FEES})

    def test_hidden_fees_are_skipped_without_typing(self):
        controls=[self.control(f,visible=f['name']=='packer_details') for f in self.fields]
        self.assertEqual(self.fill(),['Packer Details'])
        for field,control in zip(self.fields,controls):
            if field['name'] in OPTIONAL_SHIPPING_FEES:control.send_keys.assert_not_called()

    def test_present_fee_values_of_zero_are_filled_and_verified(self):
        for field in self.fields:self.control(field)
        self.assertEqual(len(self.fill()),4)
        for field in self.fields:
            if field['name'] in OPTIONAL_SHIPPING_FEES:
                self.assertEqual(self.controls[field['selector']].get_property('value'),'0')

    def test_each_fee_is_independent_when_only_one_is_present(self):
        for field in self.fields:
            if field['name'] in ('packer_details','zonal_shipping_fee_from_buyer'):self.control(field)
        self.assertEqual(self.fill(),['Zonal handling fee','Packer Details'])

    def test_fees_removed_after_filling_are_skipped_during_verification(self):
        for field in self.fields:self.control(field)
        packer=next(f for f in self.fields if f['name']=='packer_details')
        control=self.controls[packer['selector']]
        original=control.send_keys.side_effect
        def type_packer(*keys):
            original(*keys)
            if keys==(Keys.TAB,):
                for field in self.fields:
                    if field['name'] in OPTIONAL_SHIPPING_FEES:self.controls.pop(field['selector'],None)
        control.send_keys.side_effect=type_packer
        self.assertEqual(self.fill(),['Packer Details'])

    def test_missing_required_packer_still_fails(self):
        with self.assertRaisesRegex(ValueError,'Packer Details: field did not become editable'):
            self.fill()

    def test_present_fee_with_wrong_persisted_value_still_fails(self):
        for field in self.fields:self.control(field)
        fee=next(f for f in self.fields if f['name'] in OPTIONAL_SHIPPING_FEES)
        self.controls[fee['selector']].get_property.side_effect=lambda name:'9'
        with self.assertRaisesRegex(ValueError,'entered value did not persist'):
            self.fill()

    def test_visible_disabled_fee_is_not_misidentified_as_absent(self):
        for field in self.fields:self.control(field)
        fee=next(f for f in self.fields if f['name'] in OPTIONAL_SHIPPING_FEES)
        self.controls[fee['selector']].is_enabled.return_value=False
        with self.assertRaisesRegex(ValueError,'field did not become editable'):
            self.fill()

    def details_fields(self):
        self.fields=[f for f in AUTOMATED_FIELDS if f['name'] in {'manufacturer_details','packer_details','importer_details'}]
        self.values={f['name']:'Made In India' for f in self.fields}

    def test_missing_importer_is_skipped_while_manufacturer_and_packer_fill(self):
        self.details_fields()
        for field in self.fields:
            if field['name']!='importer_details':self.control(field)
        self.assertEqual(self.fill(),['Manufacturer Details','Packer Details'])
        self.progress.assert_any_call('skip_missing_field:importer_details')
        self.assertNotIn('fill:importer_details',[c.args[0] for c in self.progress.call_args_list])

    def test_hidden_importer_is_skipped(self):
        self.details_fields()
        for field in self.fields:self.control(field,visible=field['name']!='importer_details')
        self.assertEqual(self.fill(),['Manufacturer Details','Packer Details'])

    def test_importer_is_filled_if_it_is_still_present(self):
        self.details_fields()
        for field in self.fields:self.control(field)
        self.assertEqual(self.fill(),['Manufacturer Details','Packer Details','Importer Details'])

    def test_missing_manufacturer_is_now_a_required_field_failure(self):
        self.details_fields()
        for field in self.fields:
            if field['name']!='manufacturer_details':self.control(field)
        with self.assertRaisesRegex(ValueError,'Manufacturer Details: field did not become editable'):
            self.fill()

    def test_importer_removed_during_verification_is_skipped(self):
        self.details_fields()
        for field in self.fields:self.control(field)
        importer=next(f for f in self.fields if f['name']=='importer_details')
        control=self.controls[importer['selector']]
        original=control.send_keys.side_effect
        def type_importer(*keys):
            original(*keys)
            if keys==(Keys.TAB,):self.controls.pop(importer['selector'])
        control.send_keys.side_effect=type_importer
        self.assertEqual(self.fill(),['Manufacturer Details','Packer Details'])
