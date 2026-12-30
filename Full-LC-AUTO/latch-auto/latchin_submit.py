"""Submit the open form and make at most one field-scoped MRP correction."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
from typing import Callable

from selenium.common.exceptions import StaleElementReferenceException, TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait

from latchin_form import FIELDS, FORM_BUTTON_LOCATORS, wait_for_field


MRP_ERROR_XPATH = (
    "//form[@id='latch-on-form']//input[@name='mrp']"
    "/ancestor::div[contains(@class,'styles__FormItem-')][1]"
    "/following-sibling::*[1][contains(@class,'styles__ErrorBlock-')]"
)
AMOUNT = r'(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3}|\d+)(?:\.\d+)?'
NUMBER = rf'(?<![\w.,+\-])({AMOUNT})(?![\w,]|\.\d)'
LABEL = r'(?:average\s+(?:retail\s+)?price|(?:allowed|permitted|recommended|maximum)\s+(?:retail\s+)?(?:price|mrp|limit)|mrp\s+(?:limit|cap))'
LABELLED_AMOUNT = re.compile(rf'{LABEL}\s*(?:(?:is|of|at|up\s+to)\s*)?[:=]?\s*(?:INR\s*|Rs\.?\s*|₹\s*)?{NUMBER}', re.I)


def find_success_modal(driver):
    """Match the supplied visible success modal, not arbitrary page text."""
    for modal in driver.find_elements(By.CSS_SELECTOR, '.ReactModal__Content'):
        try:
            if not modal.is_displayed():
                continue
            titles = modal.find_elements(By.CSS_SELECTOR, '[class*="styles__ModalTitle-"]')
            if not any(title.is_displayed() and ' '.join(title.text.split()).casefold() == 'listing added successfully' for title in titles):
                continue
            if any(button.is_displayed() and ' '.join(button.text.split()).casefold() == 'go to my listings'
                   for button in modal.find_elements(By.CSS_SELECTOR, 'button')):
                return modal
        except StaleElementReferenceException:
            continue
    return None


def detect_listing_success(driver) -> bool:
    return find_success_modal(driver) is not None


def close_success_popup(driver, timeout: float = 30) -> None:
    """Close only the confirmed success modal using its supplied close icon."""
    if find_success_modal(driver) is None:
        return

    def close_icon(browser):
        modal = find_success_modal(browser)
        if modal is None:
            return ('closed', None)
        try:
            for icon in modal.find_elements(By.CSS_SELECTOR, '[data-testid="close-icon"]'):
                if icon.is_displayed() and icon.is_enabled():
                    return ('click', icon)
        except StaleElementReferenceException:
            pass
        return False

    try:
        action, icon = WebDriverWait(driver, timeout).until(close_icon)
        if action == 'click':
            try:
                icon.click()
            except WebDriverException:
                driver.execute_script('arguments[0].click();', icon)
        WebDriverWait(driver, timeout).until(lambda browser: not detect_listing_success(browser))
    except TimeoutException as exc:
        raise ValueError('The success popup could not be closed. The confirmed listing must not be submitted again.') from exc


def parse_allowed_mrp(message: str) -> Decimal | None:
    """Prefer an explicitly labelled price; never interpret discount percentages."""
    message = ' '.join(message.split())
    if re.search(r'discount|%', message, re.I):
        return None
    labelled = LABELLED_AMOUNT.findall(message)
    candidates = labelled or re.findall(NUMBER, message)
    amounts = {Decimal(value.replace(',', '')) for value in candidates}
    return next(iter(amounts)) if len(amounts) == 1 else None


@dataclass(frozen=True)
class MrpError:
    message: str
    allowed_mrp: Decimal | None


@dataclass(frozen=True)
class SubmitResult:
    state: str
    success_confirmed: bool
    submits: int
    adjusted_mrp: Decimal | None = None
    message: str = ''


def detect_mrp_error(driver) -> MrpError | None:
    for error in driver.find_elements(By.XPATH, MRP_ERROR_XPATH):
        try:
            message = ' '.join(error.text.split())
            if error.is_displayed() and message:
                return MrpError(message, parse_allowed_mrp(message))
        except StaleElementReferenceException:
            continue
    return None


def click_submit(driver, timeout: float = 30) -> None:
    def locate(browser):
        for button in browser.find_elements(*FORM_BUTTON_LOCATORS['Submit']):
            try:
                if button.is_displayed() and button.is_enabled() and button.get_attribute('aria-disabled') != 'true':
                    return button
            except StaleElementReferenceException:
                continue
        return False
    try:
        button = WebDriverWait(driver, timeout).until(locate)
    except TimeoutException as exc:
        raise ValueError('Submit did not become clickable in the open latch form.') from exc
    driver.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});", button)
    # Do not retry an ambiguous Submit click: it may already have reached the server.
    button.click()


def read_price(driver, name: str, timeout: float = 30) -> Decimal:
    field = next(field for field in FIELDS if field['name'] == name)
    control = wait_for_field(driver, field, timeout)
    try:
        price = Decimal(str(control.get_property('value')))
        if not price.is_finite():
            raise InvalidOperation
        return price
    except InvalidOperation as exc:
        raise ValueError(f'{field["label"]} does not contain a valid price.') from exc


def change_mrp_only(driver, amount: Decimal, timeout: float = 30) -> None:
    field = next(field for field in FIELDS if field['name'] == 'mrp')
    control = wait_for_field(driver, field, timeout)
    driver.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});", control)
    control.click()
    control.send_keys(Keys.CONTROL, 'a')
    control.send_keys(Keys.BACKSPACE)
    control.send_keys(format(amount, 'f'))
    control.send_keys(Keys.TAB)

    def persisted(browser):
        try:
            return read_price(browser, 'mrp', 0) == amount
        except (StaleElementReferenceException, TimeoutException, ValueError):
            return False
    try:
        WebDriverWait(driver, timeout).until(persisted)
    except TimeoutException as exc:
        raise ValueError('Corrected MRP did not persist; Submit was not retried.') from exc


def wait_submission_result(driver, success_detector: Callable | None, timeout: float,
                           previous_error: str | None = None):
    def outcome(browser):
        if success_detector is not None and success_detector(browser):
            return ('success', None)
        error = detect_mrp_error(browser)
        # A previous message may remain briefly while the retry request is pending.
        if error is not None and error.message != previous_error:
            return ('mrp_error', error)
        return False
    try:
        return WebDriverWait(driver, timeout).until(outcome)
    except TimeoutException:
        if success_detector is not None and success_detector(driver):
            return ('success', None)
        error = detect_mrp_error(driver)
        return ('mrp_error', error) if error else ('unconfirmed', None)


def submit_with_mrp_retry(driver, success_detector: Callable | None = detect_listing_success,
                          timeout: float = 30, stop_requested: Callable | None = None,progress=None) -> SubmitResult:
    """One initial submit and at most one retry. Never refill, navigate, or write Excel."""
    if stop_requested is not None and stop_requested():
        return SubmitResult('stopped', False, 0, message='Stopped before Submit; DONE is unchanged.')
    if success_detector is not None and success_detector(driver):
        raise ValueError('A success screen was already visible before Submit. Start a new task; the old screen cannot confirm a new submission.')
    def step(name):
        if progress is not None:progress(name)
    step('submit_initial')
    click_submit(driver, timeout)
    step('wait_submit_initial')
    state, error = wait_submission_result(driver, success_detector, timeout)
    if state == 'success':
        return SubmitResult('success', True, 1, message='Listing added successfully.')
    if error is None:
        return SubmitResult('unconfirmed', False, 1, message='Submit clicked, but the Listing added successfully modal was not confirmed. DONE is unchanged.')
    amount = error.allowed_mrp
    if amount is None:
        return SubmitResult('blocked', False, 1, message=f'Could not extract one unambiguous allowed MRP from the MRP field error: {error.message}')
    selling = read_price(driver, 'flipkart_selling_price', timeout)
    current = read_price(driver, 'mrp', timeout)
    if amount <= selling:
        return SubmitResult('blocked', False, 1, message=f'Allowed MRP {amount} must be greater than selling price {selling}; nothing changed.')
    if amount >= current:
        return SubmitResult('blocked', False, 1, message=f'Allowed MRP {amount} is not below current MRP {current}; nothing changed.')
    if stop_requested is not None and stop_requested():
        return SubmitResult('stopped', False, 1, message='Stopped before the MRP correction and retry; DONE is unchanged.')
    step(f'correct_mrp:{amount}')
    change_mrp_only(driver, amount, timeout)
    if stop_requested is not None and stop_requested():
        return SubmitResult('stopped', False, 1, amount, 'MRP changed, but stopped before retrying Submit; DONE is unchanged.')
    step('submit_mrp_retry')
    click_submit(driver, timeout)
    step('wait_submit_mrp_retry')
    state, error = wait_submission_result(driver, success_detector, timeout, previous_error=error.message)
    if state == 'success':
        return SubmitResult('success', True, 2, amount, 'Listing added successfully after correcting MRP.')
    if error is not None:
        return SubmitResult('blocked', False, 2, amount, f'MRP error remains after one correction; no further retry: {error.message}')
    return SubmitResult('unconfirmed', False, 2, amount, 'MRP corrected and Submit retried. Success remains unconfirmed; DONE is unchanged.')
