"""Fill native latch-on form controls through stable field names."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from collections import OrderedDict
from dataclasses import dataclass
import json
from pathlib import Path
import random
import re
import string
from threading import RLock
from types import MappingProxyType
from typing import Mapping

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select, WebDriverWait
from zipfile import BadZipFile
from latchin_paths import APP_ROOT


FIELDS = json.loads(Path(__file__).with_name("latchin_field_schema.json").read_text(encoding="utf-8"))
AUTOMATED_FIELDS = [field for field in FIELDS if field.get("automation") != "skip"]
OPTIONAL_SHIPPING_FEES = frozenset({
    'local_shipping_fee_from_buyer',
    'zonal_shipping_fee_from_buyer',
    'national_shipping_fee_from_buyer',
})
OPTIONAL_DISAPPEARING_FIELDS = OPTIONAL_SHIPPING_FEES | {'importer_details'}
TEMPLATE_PATH = APP_ROOT / "Latchin-input-template.xlsx"
FORM_BUTTON_LOCATORS = {
    text: (By.XPATH, "//div[contains(@class,'ReactModal__Content')][.//form[@id='latch-on-form']]"
           f"//button[normalize-space(.)='{text}']")
    for text in ("Submit", "Close")
}


def demo_values() -> dict[str, str]:
    """Simple visible demo values; choose actual options for native selects."""
    values = {}
    for field in AUTOMATED_FIELDS:
        if field["name"] == "country_of_origin":
            value = "India"
        elif field["control_type"] == "select":
            value = next(o["label"] for o in field["options"] if not o["placeholder"] and not o["disabled"])
        else:
            value = "1" if field["control_type"] == "number" or field["name"] == "hsn" else "A"
        values[field["name"]] = value
    return values


def generate_sku_suffix() -> str:
    """Seven uppercase letters/digits, with at least one of each."""
    characters = [random.choice(string.ascii_uppercase), random.choice(string.digits)]
    characters += random.choices(string.ascii_uppercase + string.digits, k=5)
    random.shuffle(characters)
    return "".join(characters)


VERTICAL_SKU_CODES = {'ICE BAGGY': 'IB', 'BLACK BAGGY': 'BB', 'BEIGE BAGGY': 'BE',
                      'BLACK STRAIGHT': 'BS', 'WHITE STRAIGHT': 'WS', 'WHITE BAGGY': 'WB', 'GREY BAGGY': 'GR'}


def sku_readable_tag(vertical: str, size: str) -> str:
    vertical, size = row_key(vertical, size)
    if vertical not in VERTICAL_SKU_CODES or not re.fullmatch(r'\d{2}', size):
        raise ValueError(f'Cannot create SKU tag for vertical {vertical!r}, size {size!r}.')
    return '_' + VERTICAL_SKU_CODES[vertical] + size


def prepare_fill_values(values: dict[str, str]) -> dict[str, str]:
    """Preserve the cached/Excel base SKU; generate one suffix for this fill."""
    prepared = dict(values)
    base_sku = prepared.get("sku_id", "").strip()
    if base_sku:
        prepared["sku_id"] = base_sku + generate_sku_suffix() + prepared.get('_sku_tag', '')
    return prepared


def cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def validate_values(values: dict[str, str]) -> None:
    missing = [f["label"] for f in AUTOMATED_FIELDS if f["required"] and not values.get(f["name"], "")]
    if missing:
        raise ValueError("Fill these required Excel fields: " + ", ".join(missing))
    for field in AUTOMATED_FIELDS:
        value = values.get(field["name"], "")
        if value and field["control_type"] == "number":
            try:
                number = Decimal(value)
                if not number.is_finite():
                    raise InvalidOperation
            except InvalidOperation as exc:
                raise ValueError(f"{field['label']} must be a number.") from exc
            if field["min"] and number < Decimal(field["min"]):
                raise ValueError(f"{field['label']} must be at least {field['min']}.")


def row_key(vertical, size) -> tuple[str, str]:
    vertical_text = " ".join(cell_text(vertical).upper().split())
    size_text = cell_text(size)
    if re.fullmatch(r"\d+\.0+", size_text):
        size_text = size_text.split(".")[0]
    return vertical_text, size_text


@dataclass(frozen=True)
class ExcelRow:
    number: int
    values: Mapping[str, str]
    formula_fields: tuple[str, ...]


class MissingInputRow(ValueError):
    """The exact requested vertical/size pair has no configured input row."""


@dataclass(frozen=True)
class ExcelInputs:
    path: Path
    rows: Mapping[tuple[str, str], tuple[ExcelRow, ...]]

    def get_row(self, vertical: str, size: str) -> dict[str, str]:
        vertical, size = row_key(vertical, size)
        matches = self.rows.get((vertical, size), ())
        if not matches:
            raise MissingInputRow(f"No Excel row for vertical {vertical}, size {size}.")
        if len(matches) > 1:
            numbers = ", ".join(str(row.number) for row in matches)
            raise ValueError(f"Duplicate Excel rows for vertical {vertical}, size {size}: rows {numbers}.")
        row = matches[0]
        if row.formula_fields:
            raise ValueError(f"Excel row {row.number}: use plain values rather than formulas in {', '.join(row.formula_fields)}.")
        values = dict(row.values)
        try:
            validate_values(values)
        except ValueError as exc:
            raise ValueError(f"Excel row {row.number}: {exc}") from exc
        return values


def read_excel_inputs(path: Path) -> ExcelInputs:
    """Stream the XLSX once, close it, and keep only immutable Python objects."""
    try:
        workbook = load_workbook(path, read_only=True, data_only=False)
    except (InvalidFileException, BadZipFile) as exc:
        raise ValueError("Choose a valid .xlsx latch-on input workbook.") from exc
    try:
        if "Latchin Inputs" not in workbook.sheetnames:
            raise ValueError("Excel sheet 'Latchin Inputs' not found. Use the new latch-on template.")
        rows = workbook["Latchin Inputs"].iter_rows()
        headers = [cell_text(c.value).removesuffix(" *") for c in next(rows, ())]
        required_headers = ["Vertical", "Size"] + [f["label"] for f in AUTOMATED_FIELDS]
        missing = [h for h in required_headers if h not in headers]
        if missing:
            raise ValueError("Excel columns missing: " + ", ".join(missing))
        named_headers = [header for header in headers if header]
        if len(named_headers) != len(set(named_headers)):
            raise ValueError("Excel contains duplicate column headings.")
        indexed = {}
        for number, row in enumerate(rows, start=2):
            cells = dict(zip(headers, row))
            record = {header: cell_text(cell.value) for header, cell in cells.items() if header}
            if not any(record.values()):
                continue
            for key in ("Vertical", "Size"):
                if key in cells and cells[key].data_type == "f":
                    raise ValueError(f"Excel row {number}: {key} must be a plain value, not a formula.")
            key = row_key(record.get("Vertical"), record.get("Size"))
            if not all(key):
                raise ValueError(f"Excel row {number}: both Vertical and Size are required.")
            values = {f["name"]: record.get(f["label"], "") for f in FIELDS}
            formula_fields = tuple(f["label"] for f in AUTOMATED_FIELDS
                                   if f["label"] in cells and cells[f["label"]].data_type == "f")
            indexed.setdefault(key, []).append(ExcelRow(number, MappingProxyType(values), formula_fields))
        return ExcelInputs(path, MappingProxyType({key: tuple(rows) for key, rows in indexed.items()}))
    finally:
        workbook.close()


class ExcelInputCache:
    """Bounded cache. Invalidate on path, modified time, creation time, or size."""

    def __init__(self, max_files: int = 4, reader=None):
        if max_files < 1:
            raise ValueError("max_files must be at least 1.")
        self.max_files = max_files
        self.reader = reader
        self._entries = OrderedDict()
        self._lock = RLock()

    @staticmethod
    def fingerprint(path: Path) -> tuple[int, int, int]:
        if not path.is_file():
            raise ValueError(f"Excel file not found: {path}")
        stat = path.stat()
        return stat.st_mtime_ns, stat.st_size, stat.st_ctime_ns

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def load(self, path: Path) -> ExcelInputs:
        path = Path(path).expanduser().resolve()
        with self._lock:
            for _ in range(2):
                stamp = self.fingerprint(path)
                cached = self._entries.get(path)
                if cached is not None and cached[0] == stamp:
                    self._entries.move_to_end(path)
                    return cached[1]
                # Never fall back to stale data if a refresh fails.
                self._entries.pop(path, None)
                data = (self.reader or read_excel_inputs)(path)
                if self.fingerprint(path) != stamp:
                    continue
                self._entries[path] = stamp, data
                while len(self._entries) > self.max_files:
                    self._entries.popitem(last=False)
                return data
            raise ValueError("Excel file changed while being read. Finish saving it, then retry.")


EXCEL_INPUT_CACHE = ExcelInputCache()


def load_latchin_row(path: Path, vertical: str, size: str) -> dict[str, str]:
    return EXCEL_INPUT_CACHE.load(path).get_row(vertical, size)


def wait_for_field(driver, field: dict, timeout: float):
    def locate(browser):
        for control in browser.find_elements(By.CSS_SELECTOR, field["selector"]):
            try:
                if control.is_displayed() and control.is_enabled() and not control.get_dom_attribute("readonly"):
                    return control
            except StaleElementReferenceException:
                continue
        return False
    return WebDriverWait(driver, timeout).until(locate)


def find_select_option(options,value: str):
    """Display casing/spacing may differ from the option's underlying HTML."""
    normalized=' '.join(value.split()).casefold()
    option=next((o for o in options if ' '.join(o.text.split()).casefold()==normalized),None)
    return option if option is not None else next((o for o in options if o.get_attribute('value')==value),None)


def optional_field_missing(driver,field) -> bool:
    if field['name'] not in OPTIONAL_DISAPPEARING_FIELDS:
        return False
    for control in driver.find_elements(By.CSS_SELECTOR,field['selector']):
        try:
            if control.is_displayed():return False
        except StaleElementReferenceException:
            continue
    return True


def report_missing_field(progress,field):
    if progress is not None:
        prefix='skip_missing_fee' if field['name'] in OPTIONAL_SHIPPING_FEES else 'skip_missing_field'
        progress(f'{prefix}:{field["name"]}')


def fill_latchin_form(driver, values: dict[str, str], timeout: float = 30, progress=None,on_sku_entered=None) -> list[str]:
    """Fill supplied values, blur each field, and verify persistence. Never submit."""
    validate_values(values)
    values = prepare_fill_values(values)
    expected = {}
    filled = []
    # Each field has its own selector. India can remove Importer Details;
    # Manufacturer and Packer Details remain independently required.
    for field in AUTOMATED_FIELDS:
        value = values.get(field["name"], "")
        if not value:
            continue
        if optional_field_missing(driver,field):
            report_missing_field(progress,field)
            continue
        if progress is not None:progress(f'fill:{field["name"]}')
        try:
            control = wait_for_field(driver, field, timeout)
            driver.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});", control)
            if field["control_type"] == "select":
                select = Select(control)
                options = select.options
                option = find_select_option(options,value)
                if option is None or not option.is_enabled():
                    raise ValueError(f"{field['label']}: option {value!r} is unavailable.")
                expected[field["name"]] = option.get_attribute("value")
                select.select_by_value(expected[field["name"]])
            else:
                control.click()
                control.send_keys(Keys.CONTROL, "a")
                control.send_keys(Keys.BACKSPACE)
                control.send_keys(value)
                expected[field["name"]] = value
            control.send_keys(Keys.TAB)
            if field['name']=='sku_id' and on_sku_entered is not None:
                on_sku_entered(value)
            filled.append(field["label"])
        except (TimeoutException,StaleElementReferenceException) as exc:
            if optional_field_missing(driver,field):
                expected.pop(field['name'],None)
                report_missing_field(progress,field)
                continue
            if isinstance(exc,StaleElementReferenceException):raise
            raise ValueError(f"{field['label']}: field did not become editable within {timeout:g} seconds.") from exc

    # Re-find every field after all changes: React may have re-rendered the form.
    for field in AUTOMATED_FIELDS:
        if field["name"] not in expected:
            continue
        if progress is not None:progress(f'verify:{field["name"]}')
        disappeared=False
        def persisted(browser):
            nonlocal disappeared
            try:
                if optional_field_missing(browser,field):
                    disappeared=True
                    return True
                control = wait_for_field(browser, field, 0)
                actual = control.get_property("value") or ""
                wanted = expected[field["name"]]
                if field["control_type"] == "number":
                    return bool(actual) and Decimal(actual) == Decimal(wanted)
                return actual.replace("\r\n", "\n") == wanted.replace("\r\n", "\n")
            except (StaleElementReferenceException, TimeoutException, InvalidOperation):
                return False
        try:
            WebDriverWait(driver, timeout).until(persisted)
            if disappeared:
                expected.pop(field['name'],None)
                filled.remove(field['label'])
                report_missing_field(progress,field)
        except TimeoutException as exc:
            raise ValueError(f"{field['label']}: entered value did not persist.") from exc
    return filled
