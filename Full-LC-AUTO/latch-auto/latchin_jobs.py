"""Read account-specific latch jobs and join them to Vertical + Size inputs."""

from dataclasses import dataclass
from pathlib import Path
import os
import re
import tempfile
from threading import RLock
from types import MappingProxyType
from typing import Mapping
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from latchin_form import ExcelInputCache, ExcelInputs, MissingInputRow, cell_text, row_key
from latchin_paths import queue_path_for_laptop


ACCOUNTS = ('seema', 'prabhu')
DEFAULT_QUEUE_PATH = queue_path_for_laptop()
QUEUE_HEADERS = ('FSN', 'SIZE', 'BRAND', 'VERTICAL', 'SEEMA', 'PRABHU')
SKU_HEADERS = ('SKU_SEEMA','SKU_PRABHU')


def status_is_done(value) -> bool:
    text = ' '.join(cell_text(value).upper().split())
    if text in {'DONE', 'ALREADY DONE', '1'}:
        return True
    if text in {'NOT DONE', 'NOTDONE', '0', ''}:
        return False
    raise ValueError(f'Unknown account status {value!r}; use DONE / NOT DONE or 1 / 0.')


@dataclass(frozen=True)
class QueueRow:
    number: int
    fsn: str
    size: str
    brand: str
    vertical: str
    seema_done: bool
    prabhu_done: bool
    seema_sku: str = ''
    prabhu_sku: str = ''

    def is_done(self, account: str) -> bool:
        if account not in ACCOUNTS:
            raise ValueError(f'Unknown account {account}.')
        return self.seema_done if account == 'seema' else self.prabhu_done

    def sku(self,account: str) -> str:
        if account not in ACCOUNTS:raise ValueError(f'Unknown account {account}.')
        return self.seema_sku if account=='seema' else self.prabhu_sku

    @property
    def identity(self) -> tuple[str, str, str, str]:
        return self.fsn, self.size, self.brand, self.vertical


@dataclass(frozen=True)
class QueueInputs:
    path: Path
    sheet: str
    rows: tuple[QueueRow, ...]


@dataclass(frozen=True)
class LatchTask:
    row: QueueRow
    account: str
    values: Mapping[str, str]
    skip_reason: str = ''


def read_queue_inputs(path: Path) -> QueueInputs:
    try:
        workbook = load_workbook(path, read_only=True, data_only=False)
    except (InvalidFileException, BadZipFile) as exc:
        raise ValueError('Choose a valid .xlsx queue workbook.') from exc
    try:
        candidates = []
        for sheet in workbook:
            header_row = next(sheet.iter_rows(), ())
            headers = [' '.join(cell_text(c.value).upper().split()) for c in header_row]
            if set(QUEUE_HEADERS).issubset(headers):
                candidates.append((sheet, headers))
        if len(candidates) != 1:
            raise ValueError('Queue needs exactly one sheet with FSN, SIZE, BRAND, VERTICAL, SEEMA, PRABHU headings in row 1.')
        sheet, headers = candidates[0]
        missing_sku=[name for name in SKU_HEADERS if name not in headers]
        if missing_sku:raise ValueError('Queue columns missing: '+', '.join(missing_sku))
        named = [h for h in headers if h]
        if len(named) != len(set(named)):
            raise ValueError('Queue contains duplicate column headings.')
        rows = []
        seen = {}
        for number, row in enumerate(sheet.iter_rows(min_row=2), start=2):
            cells = dict(zip(headers, row))
            values = {h: cell_text(c.value) for h, c in cells.items() if h in QUEUE_HEADERS+SKU_HEADERS}
            if not any(values.values()):
                continue
            if any(cells[h].data_type == 'f' for h in QUEUE_HEADERS+SKU_HEADERS if h in cells):
                raise ValueError(f'Queue row {number}: use plain values rather than formulas.')
            fsn = values.get('FSN', '').upper()
            vertical, size = row_key(values.get('VERTICAL'), values.get('SIZE'))
            if not re.fullmatch(r'[A-Z0-9]{16}', fsn):
                raise ValueError(f'Queue row {number}: FSN must have 16 letters/digits.')
            if not vertical or not size:
                raise ValueError(f'Queue row {number}: SIZE and VERTICAL are required.')
            key = fsn, size
            if key in seen:
                raise ValueError(f'Queue rows {seen[key]} and {number}: duplicate FSN {fsn}, size {size}.')
            seen[key] = number
            try:
                seema = status_is_done(values.get('SEEMA'))
                prabhu = status_is_done(values.get('PRABHU'))
            except ValueError as exc:
                raise ValueError(f'Queue row {number}: {exc}') from exc
            rows.append(QueueRow(number, fsn, size, values.get('BRAND', ''), vertical, seema, prabhu,
                                 values.get('SKU_SEEMA',''),values.get('SKU_PRABHU','')))
        return QueueInputs(path, sheet.title, tuple(rows))
    finally:
        workbook.close()


QUEUE_INPUT_CACHE = ExcelInputCache(reader=read_queue_inputs)
QUEUE_WRITE_LOCK = RLock()


def mark_task_done(path: Path, task: LatchTask,entered_sku: str) -> bool:
    """Atomically save the confirmed account's DONE and exact entered SKU."""
    if not isinstance(entered_sku,str) or not entered_sku.strip():
        raise ValueError('Cannot save DONE without the exact entered SKU.')
    return _write_account_done(path, task, entered_sku)


def mark_task_already_exists(path: Path, task: LatchTask) -> bool:
    """Save positive existing-variant confirmation, preserving both SKU cells."""
    return _write_account_done(path, task, None)


def _write_account_done(path: Path, task: LatchTask, entered_sku: str | None) -> bool:
    path = Path(path).resolve()
    with QUEUE_WRITE_LOCK:
        stamp = QUEUE_INPUT_CACHE.fingerprint(path)
        queue = QUEUE_INPUT_CACHE.load(path)
        current = next((row for row in queue.rows if row.number == task.row.number), None)
        if current is None or current.identity != task.row.identity:
            raise ValueError('Queue row changed after submission. Success is confirmed, but DONE was not saved.')
        if entered_sku is None and current.is_done(task.account):
            return False
        if entered_sku is not None and current.is_done(task.account) and current.sku(task.account):
            if current.sku(task.account)==entered_sku:return False
            raise ValueError('This account is already DONE with a different SKU. Its stored SKU was not overwritten.')
        workbook = load_workbook(path, read_only=False, data_only=False)
        temporary = None
        try:
            sheet = workbook[queue.sheet]
            columns = {' '.join(cell_text(cell.value).upper().split()): cell.column for cell in sheet[1]}
            sku_header=f'SKU_{task.account.upper()}'
            if sku_header not in columns:raise ValueError(f'Queue column {sku_header} is missing. DONE was not saved.')
            cell = sheet.cell(task.row.number, columns[task.account.upper()])
            cell.value = 1 if cell_text(cell.value) in {'0', '1'} else 'DONE'
            if entered_sku is not None:
                sku_cell=sheet.cell(task.row.number,columns[sku_header])
                sku_cell.value=entered_sku
                sku_cell.number_format='@'
            with tempfile.NamedTemporaryFile(prefix=f'.{path.stem}-', suffix='.xlsx', dir=path.parent, delete=False) as file:
                temporary = Path(file.name)
            workbook.save(temporary)
            if QUEUE_INPUT_CACHE.fingerprint(path) != stamp:
                raise ValueError('Queue file changed while saving DONE. The newer file was not overwritten.')
            os.replace(temporary, path)
            temporary = None
            QUEUE_INPUT_CACHE.clear()
            return True
        finally:
            workbook.close()
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def build_plan(queue: QueueInputs, inputs: ExcelInputs, accounts=ACCOUNTS) -> tuple[LatchTask, ...]:
    accounts = tuple(accounts)
    if not accounts or len(set(accounts)) != len(accounts) or any(a not in ACCOUNTS for a in accounts):
        raise ValueError('Choose SEEMA, PRABHU, or both accounts.')
    values_by_key = {}
    missing_by_key = {}
    tasks = []
    # Keep one Firefox session per account; preserve workbook row order within it.
    for account in ACCOUNTS:
        if account not in accounts:
            continue
        for row in queue.rows:
            if row.is_done(account):
                continue
            key = row.vertical, row.size
            if key not in values_by_key:
                try:
                    values_by_key[key] = MappingProxyType(inputs.get_row(*key))
                except MissingInputRow as exc:
                    values_by_key[key] = MappingProxyType({})
                    missing_by_key[key] = str(exc)
                except ValueError as exc:
                    raise ValueError(f'Queue row {row.number}, {account.upper()}: {exc}') from exc
            reason=f'Queue row {row.number}, {account.upper()}: {missing_by_key[key]} Left pending; no fallback inputs.' if key in missing_by_key else ''
            tasks.append(LatchTask(row, account, values_by_key[key],reason))
    return tuple(tasks)


def limit_latching_tasks(tasks, limit=None) -> tuple[LatchTask, ...]:
    """First N eligible account/FSN/size tasks, in the existing queue order."""
    if limit is not None and (type(limit) is not int or limit<0):
        raise ValueError('Latching limit must be a nonnegative whole number, or All.')
    eligible=tuple(task for task in tasks if not task.skip_reason)
    return eligible if limit is None else eligible[:limit]


def refresh_task(task: LatchTask, queue: QueueInputs, inputs: ExcelInputs) -> LatchTask | None:
    current = next((row for row in queue.rows if row.number == task.row.number), None)
    if current is None or current.identity != task.row.identity:
        raise ValueError(f'Queue row {task.row.number} changed since loading. Reload the queue.')
    if current.is_done(task.account):
        return None
    return LatchTask(current, task.account, MappingProxyType(inputs.get_row(current.vertical, current.size)))
