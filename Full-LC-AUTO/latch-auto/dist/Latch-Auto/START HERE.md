# Latch Auto

Run `Latch-Auto.exe`. Python is not required. Firefox and the configured logged-in
seller account profiles must already be present on the computer.

A borderless topmost counter at the top centre of the screen shows completed
tasks in green and failed tasks in red, including while Firefox is in front.
It resets when a new queue is loaded or started and closes with the app.

1. Edit `LATCH DATA.xlsx` in your laptop's listing-images folder (paths below).
   `Latchin-input-template.xlsx` stays beside the executable.
2. Close both workbooks in Excel so the application can save DONE and SKU updates.
3. Select the computer and account, click **Load queue**, then **Start automatic latching**.
4. The queue fills, submits, checks success, saves the matching account, and advances.

Use the **Latching limit** slider after loading to run only the first 10, 50, or
another number of eligible account/FSN/size tasks. Default is All. The limit is
combined across selected accounts and follows the displayed queue order. Failures
stay pending; no extra tasks beyond that selected group are run automatically.

Only an exact VERTICAL + SIZE input-template row can be used. Sizes without their
own configured row are logged and skipped, staying pending in Excel. No default
or neighboring size is substituted. This match is rechecked before execution.

Every FSN task opens a fresh tab. Completed tabs close after a three-second cooldown.
Opening the product and locating/clicking ADD VARIANT share a 20-second limit.
If that opening control is unavailable, the task stays pending in Excel, its tab
closes, and the queue continues. Filling/submission errors are logged and skipped too.
SKUs end with a readable vertical/size tag, such as `_WB34` or `_GR34`, after the random code.
The browser session is reused for the same
account. Failed tasks save diagnostics before closing their tab and continuing.
Inspect **Error details** or **Open run trace**. The run folder contains
`errors-summary.txt`, `trace.log`, `trace.jsonl`, and per-error HTML/screenshots
when available. Share that entire run folder for diagnosis. Unconfirmed tasks
stay pending; confirmed DONE/SKU updates remain saved even if popup cleanup fails.
Unknown submit outcomes are never retried automatically during the same run.

Confirmed submission saves DONE and the entered SKU. A confirmed existing-variant
message with no usable creation action saves only DONE, preserving SKU cells.
A missing Start Selling button alone never marks DONE.

Keep the **entire Latch-Auto folder** together when moving the app. `_internal`
contains required runtime files. `drivers` contains geckodriver. Diagnostics are
saved under `run_helpers`. Configure seller Firefox profile paths in `config.json`
when moving to a different computer. Profiles and login sessions are not bundled.

Rebuilding preserves existing release workbooks and config, so changes made in the
distribution are not replaced by older source copies.

## Queue workbook location

- ASUS: `C:\work-mom\LISTING IMAGES AUTOMATED\LATCH DATA.xlsx`
- HP and VAIO: `G:\Other computers\My Laptop\work-mom\LISTING IMAGES AUTOMATED\LATCH DATA.xlsx`

Selecting the computer switches the queue path and clears the previous queue preview.
The app reads and saves DONE/SKU updates directly in that external workbook.
If its folder exists but the queue is missing on first use, the included
`LATCH DATA (legacy backup).xlsx` seeds it. Existing queues are never overwritten.
The listing-images folder/drive must be available; there is no silent fallback to
an old queue beside the EXE. Other workbooks and diagnostics stay with the app.
Queue paths can be adjusted under each laptop's `latch_data_path` in `config.json`.
