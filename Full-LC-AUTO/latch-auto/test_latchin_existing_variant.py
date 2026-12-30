"""Positive duplicate confirmation must never be inferred from missing buttons."""
import unittest
from unittest.mock import Mock

from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver.common.by import By

from latchin_automation import VariantAlreadyExists, click_start_selling, detect_existing_variant


MESSAGE = 'Variant already created. Select another combination.'


def element(text='', visible=True, enabled=True):
    item = Mock(text=text)
    item.is_displayed.return_value = visible
    item.is_enabled.return_value = enabled
    item.get_attribute.return_value = ''
    return item


class ExistingVariantTests(unittest.TestCase):
    def setUp(self):
        self.driver = Mock()
        self.dialog = element()
        self.status = element(MESSAGE)
        self.action = element('Create Product Variant', enabled=False)
        self.links = []
        self.dialogs = [self.dialog]
        self.statuses = [self.status]
        self.actions = [self.action]
        self.driver.find_elements.side_effect = lambda by, selector: (
            self.dialogs if selector == '.ReactModal__Content' else self.links)
        self.dialog.find_elements.side_effect = lambda by, selector: (
            self.statuses if selector == '[class*="styles__VariantSelectionStatus-"]' else self.actions)

    def test_exact_visible_status_with_disabled_create_is_confirmed(self):
        self.assertTrue(detect_existing_variant(self.driver))
        self.dialog.find_elements.assert_any_call(By.CSS_SELECTOR, '[class*="styles__VariantSelectionStatus-"]')

    def test_timeout_routes_only_positive_confirmation_to_typed_duplicate(self):
        with self.assertRaises(VariantAlreadyExists):
            click_start_selling(self.driver, timeout=0)
        self.action.click.assert_not_called()
        self.driver.execute_script.assert_not_called()

    def test_absent_creation_button_can_still_confirm_exact_message(self):
        self.actions = []
        self.assertTrue(detect_existing_variant(self.driver))

    def test_missing_or_unrelated_message_is_not_completion(self):
        for text in ['', 'Select another combination.', 'Some other validation error']:
            with self.subTest(text=text):
                self.status.text = text
                self.assertFalse(detect_existing_variant(self.driver))

    def test_message_without_the_status_container_is_not_completion(self):
        self.statuses = []
        self.dialog.text = MESSAGE
        self.assertFalse(detect_existing_variant(self.driver))

    def test_hidden_status_or_dialog_is_not_completion(self):
        self.status.is_displayed.return_value = False
        self.assertFalse(detect_existing_variant(self.driver))
        self.status.is_displayed.return_value = True
        self.dialog.is_displayed.return_value = False
        self.assertFalse(detect_existing_variant(self.driver))

    def test_ambiguous_dialogs_are_not_completion(self):
        self.dialogs = [self.dialog, element()]
        self.assertFalse(detect_existing_variant(self.driver))

    def test_usable_start_selling_blocks_duplicate_classification(self):
        self.links = [element('START SELLING')]
        self.assertFalse(detect_existing_variant(self.driver))
        click_start_selling(self.driver, timeout=0)
        self.links[0].click.assert_called_once()

    def test_usable_creation_action_blocks_duplicate_classification(self):
        for label in ['Create Product Variant', 'Create Product Feed', 'Start Selling']:
            with self.subTest(label=label):
                self.actions = [element(label)]
                self.assertFalse(detect_existing_variant(self.driver))

    def test_stale_dom_is_not_confirmation(self):
        self.status.is_displayed.side_effect = StaleElementReferenceException()
        self.assertFalse(detect_existing_variant(self.driver))


if __name__ == '__main__':
    unittest.main()
