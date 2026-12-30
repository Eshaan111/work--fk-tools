# Latchin automation

Start `run_latchin_automation.bat`. It opens the two-account queue window.
The default queue is `LATCH DATA.xlsx` in the same directory as the Python scripts.
The default input template is `Latchin-input-template.xlsx` in that same directory.
All latching files are bundled in `latch-auto`; move that whole folder together.
The separate `run_latchin_demo.bat` runs the A/1 demo using ASUS / seema.

The queue workbook has these headings, in any order:

| FSN | SIZE | BRAND | VERTICAL | SEEMA | PRABHU | SKU_SEEMA | SKU_PRABHU |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Product FSN | Exact size to latch | Product brand | Input category | Account status | Account status | Confirmed SEEMA SKU | Confirmed PRABHU SKU |

`DONE`, `ALREADY DONE`, or `1` skips that account. `NOT DONE`, `NOTDONE`, `0`,
or an empty status queues that account. Unknown status text fails with its row number.
Brand is retained as queue metadata. It does not change the product brand in Firefox.

## Function flow

```mermaid
flowchart TD
    A[main: Load queue] --> B[QUEUE_INPUT_CACHE.load]
    A --> C[EXCEL_INPUT_CACHE.load]
    B --> D[read_queue_inputs: FSN / size / vertical / account status]
    C --> E[read_excel_inputs: index Vertical + Size]
    D --> F[build_plan: pending account tasks]
    E --> F
    F --> G[account_profiles: exact computer + account]
    G --> H[run_automatic_queue]
    H --> I[refresh_task: recheck row identity and account status]
    I --> J[create_firefox: reuse one session per account]
    J --> K[run_latchin_flow]
    K --> L[Submit; correct MRP and retry once if needed]
    L --> M[Confirm Listing added successfully]
    M --> N[Save only matching account DONE]
    N --> O[Close success popup]
    O --> H
```

`run_latchin_flow(driver, fsn, size, values)` calls:

1. `normalize_fsn` and `validate_values`: reject bad input before navigation.
2. `product_url` and `driver.get`: open the requested FSN.
3. `check_add_variant`: wait up to 30 seconds for ADD VARIANT on that FSN.
4. `read_product_title`: read the matching title.
5. `click_add_variant`: wait for enabled state, scroll, click, then JS fallback if necessary.
6. `read_brand_sizes`: read only buttons inside the Brand Size section.
7. Check that the queue row's exact size is available.
8. `click_brand_size`: click that exact size, independently of its position.
9. `click_start_selling`: click the visible, enabled START SELLING link on the selected product.
10. `wait_for_latch_form`: wait for visible `#latch-on-form`; fail clearly if it does not appear.
11. `fill_latchin_form`: fill and verify the native controls.

## Excel objects and caching

`openpyxl.load_workbook(read_only=True, data_only=False)` reads XLSX directly.
There is no CSV conversion and no Excel application dependency.

`read_queue_inputs` returns frozen `QueueInputs` and `QueueRow` objects.
`read_excel_inputs` returns frozen `ExcelInputs` containing a dictionary indexed by
normalized `(Vertical, Size)`. `ExcelInputs.get_row` returns a fresh copy of field values.
The file handle is closed after reading.

`ExcelInputCache.load` checks resolved path, modification time, creation time and file size.
An unchanged file returns the same cached object. A saved change reloads it. A deleted or
corrupt file fails instead of returning old data. A file changed during reading is retried
once, then rejected if it changes again. The cache holds at most four workbooks per reader.
Content edits that deliberately preserve all those file metadata values need `clear()`
or an application restart.

`build_plan` shares immutable base input values across tasks for the same Vertical + Size.
It groups by account to reuse Firefox, retaining workbook row order within each account.
`refresh_task` checks the saved queue and template before each task. A newly DONE account is
skipped. An edited FSN, size, brand or vertical requires reloading the queue.

## Filling and verification

- `prepare_fill_values` copies the base values and appends one fresh SKU suffix for that fill.
- `generate_sku_suffix` returns seven uppercase letters/digits, with at least one of each.
- `on_sku_entered` captures the full typed SKU immediately. It is recorded in the run
  trace and `FlowResult.entered_sku`, retained across MRP retries, and never regenerated
  during the completion save. A task without a captured SKU cannot be submitted.
- `wait_for_field` locates each field directly with `#latch-on-form [name="..."]`.
- Native selects match an exact option label or option value.
- Text, number and textarea controls are filled directly and blurred.
- Manufacturer Details and Packer Details are filled and verified using independent names.
- Importer Details is skipped immediately if selecting India removes or hides it.
- Local, zonal and national shipping fee controls are optional. Missing/hidden fees
  are skipped without a 30-second wait and recorded as `skip_missing_fee` in the trace.
  Present fees are still filled and verified, including zero values. A fee removed
  during verification is also skipped; required fields keep their normal failure checks.
- All entered values are re-read after filling. Numeric formatting differences are compared
  numerically. A value that does not persist fails with the field label.
- WebElement references are not cached across tasks or form re-renders.

## Current stopping point

**Start automatic latching** processes the queue without per-task clicks. It fills and
submits the current form, checks the error immediately after
the MRP field wrapper, and extracts the allowed amount. The adjacent selling-price/discount
error is never used as the MRP limit. A correction must be above the live selling price and
valid regardless of whether it raises or lowers the current MRP. Only MRP is edited; Submit is retried at most once. No full refill,
navigation, modal close, new SKU, or input-template change occurs during that correction.

`detect_listing_success` requires a visible React modal with the title
`Listing added successfully` and the `Go to My Listings` button. An absent error or closed
modal does not imply success. A success modal already visible before Submit is rejected,
so an earlier task's screen cannot confirm a new submission. The detector is checked
after the initial Submit and after an MRP correction.

Only `success_confirmed=True` invokes `mark_task_done`. It rechecks the queue row's FSN,
size, vertical and brand, updates only the submitted account's status and SKU column, and saves through a
temporary file followed by replacement. It preserves numeric 0/1 status conventions.
The two cells are committed together. SEEMA uses `SKU_SEEMA`, and PRABHU uses `SKU_PRABHU`,
located by heading rather than fixed column position. An externally edited file is not overwritten. If the save fails, the UI separates confirmed
listing success from failed DONE tracking and does not automatically resubmit.

`close_success_popup` clicks the close icon only inside the verified success modal and
waits for that modal to disappear before the next task. Completed tabs close after
a three-second cooldown. Task errors invoke `log_failure`, capture diagnostics,
close the affected tab, and continue. Unconfirmed tasks remain pending. Confirmed
DONE/SKU updates survive cleanup errors. If closing the failed tab fails, the account
browser restarts for the next task. Failed submissions, status saves, and popup
closes never trigger an automatic repeat of that task within the run.
Run folders include `errors-summary.txt` and per-failure HTML/screenshots when available.
Double-click a task to see its result or failure. `Stop` prevents the next task or submit;
an in-flight confirmed success is saved and closed before the browser exits.

## Tests

Run the fast suite:

```powershell
python -m unittest discover -p "test_latchin_*.py" -v
```

Each test names a failure or edge case. Coverage includes:

| Area | What must hold |
| --- | --- |
| Queue parsing | Reordered headers work; duplicates, malformed FSNs, formulas and unknown statuses fail. |
| Account planning | Each account is independent; completed accounts never create tasks. |
| Input lookup | Exact Vertical + Size match; a missing mapping identifies the queue row and account. |
| Caching | Repeated loads open once; saves refresh; read races, corruption and deletion do not reuse stale values. |
| Browser sessions | One session per account; no fallback to a different seller account; stopping prevents further tasks. |
| Page controls | Matching FSN and size only; hidden/disabled/missing controls fail clearly. |
| SKU | Exactly seven mixed alphanumeric characters; append once; cached base SKU never changes. |
| Conditional fields | Manufacturer and Packer still fill when selecting India removes Importer Details. |
| Completion | Confirmed submission saves DONE and the entered SKU. The exact visible existing-variant status, with no usable creation action after the Start Selling wait, saves only the matching account DONE and preserves SKU cells. Hidden or unrelated messages never confirm completion. |

The opt-in Firefox regression uses a local fixture, not the live seller account:

```powershell
$env:LATCHIN_BROWSER_TEST='1'
$env:GECKODRIVER_PATH='path\to\geckodriver.exe'
python -m unittest test_latchin_form.LatchinBrowserTests -v
```
