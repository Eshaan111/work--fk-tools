# Latch Auto

This folder contains the latching program, its Excel workbooks, configuration,
launchers, tests, and support files. You can move the whole folder later.

## Run

For the standalone app, open `dist/Latch-Auto/Latch-Auto.exe`. Keep its entire
folder together. The input template and `config.json` are beside that EXE; the active queue is external.
The queue routes by computer to the listing-images folder;
they are separate copies from the workbooks used by the Python launcher.
Rebuild with `powershell -ExecutionPolicy Bypass -File .\build_dist.ps1`.
Existing release workbooks and config are preserved on rebuild.

1. Open `run_latchin_automation.bat`.
2. Select the computer and account, then click **Load queue**.
3. Click **Start automatic latching**.

After **Load queue**, use the **Latching limit** slider to select the first N
eligible pending tasks (for example 10 or 50). Default is All. One task is one
account + FSN + size; Both accounts share one combined cap in the existing
SEEMA-then-PRABHU queue order. The preview and planned counter show only selected
tasks. Unsupported input sizes are excluded before limiting and logged separately.
The slider is locked during a run. The queue is rebuilt before Start so already
DONE accounts are excluded before choosing the top N. Failures stay pending and
do not cause extra tasks beyond the selected limit to run.

The active `LATCH DATA.xlsx` is in `C:\work-mom\LISTING IMAGES AUTOMATED` on ASUS,
and `G:\Other computers\My Laptop\work-mom\LISTING IMAGES AUTOMATED` on HP/VAIO.
Selecting the computer switches its queue path. The input template stays beside
these scripts (or the standalone EXE). Old local queues were renamed
`LATCH DATA (legacy backup).xlsx`; they are first-use migration seeds, not active queues.
An existing external workbook is never replaced. The listing-images drive/folder
must be present when running on that computer.

The separate `run_latchin_demo.bat` uses ASUS / seema and A/1 demonstration values.

The program fills and submits every pending account task automatically.
If the MRP field reports an allowed price above the selling price, it changes only
MRP and retries Submit once, whether the recommendation raises or lowers the current MRP.
A visible **Listing added successfully**
modal with **Go to My Listings** confirms success. Only then is the matching account
cell saved as DONE in `LATCH DATA.xlsx`. Other account cells and the input template
are preserved. It closes that success popup and proceeds to the next pending task,
reusing Firefox for the account. No Next or manual Submit click is needed.

The queue headings are `FSN`, `SIZE`, `BRAND`, `VERTICAL`, `SEEMA`, `PRABHU`,
`SKU_SEEMA`, and `SKU_PRABHU`. The exact SKU entered (including its generated suffix)
is captured during filling and recorded in the trace. After confirmed success,
DONE and that same SKU are saved together for the matching account. MRP retries
reuse the entered SKU. Failed or unconfirmed tasks write neither DONE nor SKU.
Already-DONE rows are skipped; a missing SKU from an older run is not guessed.

Input selection requires an exact normalized **VERTICAL + SIZE** key. Pending
tasks with no explicit template row are excluded from the eligible slider count,
logged in Activity/run traces, and skipped without opening a product page or changing Excel status.
No neighboring size, default size, or other vertical supplies their values. The
exact row is checked again immediately before running; a removed row is skipped
instead of using cached values. Invalid/duplicate configured rows remain errors.

Every FSN task opens and switches to a new tab in that account's Firefox session.
After confirmed completion is saved, the task tab closes following a three-second
cooldown, then the next task opens its own tab. Failed tabs are captured in the run
diagnostics, closed, and skipped automatically while their tasks remain pending.
SKUs retain the random seven-character code and end in a readable tag, such as
`_WB34` for WHITE BAGGY 34 or `_GR34` for GREY BAGGY 34. Other codes are IB (ICE BAGGY),
BB (BLACK BAGGY), BE (BEIGE BAGGY), BS (BLACK STRAIGHT), and WS (WHITE STRAIGHT).

An additional completion path handles an existing variant: after the 30-second
Start Selling wait, the visible variant lightbox must show exactly
`Variant already created. Select another combination.` in its selection-status
area, with no usable Start Selling or create-variant action. Only then is that
account marked DONE. Both SKU cells are preserved, no form is submitted, and the
queue advances to the next task. A missing button alone never marks DONE.
Local, zonal, and national shipping fees are skipped immediately if Express hides
them. When present, their Excel values (including zero) are filled and verified.
Selecting India can hide Importer Details, which is then skipped. Manufacturer
Details and Packer Details remain active and are filled from Excel.

Task failures save diagnostics before closing the affected tab and continuing to
the next FSN. The error panel retains the latest failure. Browser cleanup failures
restart the account session. Global startup/configuration failures can end a run.
An unconfirmed submission or failed DONE save is never automatically resubmitted
during that run. A success already confirmed when Stop is
clicked is still saved and its popup closed before exiting.

## Run traces

Each run writes `run_helpers/runs/<timestamp>/trace.log` and `trace.jsonl`, recording
steps, account, FSN, size, and results. A failure adds its full traceback, current page
HTML, and screenshot when available. `errors-summary.txt` collects all failures in
that run folder, which you can share for diagnosis. `run_helpers/last_run_error.txt` holds the latest
failure. **Open run trace** opens the current or most recent log. Double-clicking a
task also shows its recorded error.

## Configuration

`config.json` contains only the computer/profile settings needed by this program.
If the folder is moved to another computer, update the Firefox profile directories there.
Logs and template-building support files stay under `run_helpers`.

Python needs the packages listed in `requirements.txt`. Tkinter is included with
the standard Windows Python installer.

## Tests

From this folder:

```powershell
python -m unittest discover -p "test_latchin_*.py" -v
```

See `LATCHIN_FLOW.md` for the function flow, cache behavior and optional Firefox tests.
