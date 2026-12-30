# Latch Auto

Run `Latch-Auto.exe`. Python is not required. Firefox and the configured logged-in
seller account profiles must already be present on the computer.

A borderless topmost counter at the top centre of the screen shows completed
tasks in green and failed tasks in red, including while Firefox is in front.
It resets when a new queue is loaded or started and closes with the app.

1. Edit `LATCH DATA.xlsx` and `Latchin-input-template.xlsx` beside the executable.
2. Close both workbooks in Excel so the application can save DONE and SKU updates.
3. Select the computer and account, click **Load queue**, then **Start automatic latching**.
4. The queue fills, submits, checks success, saves the matching account, and advances.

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
