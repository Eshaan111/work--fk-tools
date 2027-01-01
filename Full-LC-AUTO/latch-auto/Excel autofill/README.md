# Excel autofill

Two steps: extract unique FSN/size records and original covers, then label their
verticals into one common Excel workbook. Python and Firefox are required.
Install dependencies once: `python -m pip install -r requirements.txt`.

## 1. Extract

Open the buyer product tabs in your ordinary Firefox and wait a few seconds.
Run **START_BACKGROUND.bat** or `python extract_sizes.py --headless`, then select the
Firefox profile. All its saved open product tabs across normal windows are
processed sequentially. There is no tab selection prompt. Private/closed tabs,
old history entries, and exact repeated URLs are excluded. Saved sessions can lag.

The background launcher runs controlled Firefox headlessly: no browser window
opens, while the profile prompt and progress remain visible in the terminal.
For visible debugging, use **START_EXCEL_AUTOFILL.bat** without `--headless`.

Each source URL opens in its own controlled Firefox with a temporary profile,
`-no-remote` and `-new-instance`. Your existing windows/profile remain untouched.
Only that original URL is opened: size/color destination pages are never visited.
Each size label and its own href are captured together in one DOM snapshot.

Extraction waits for document completion, non-busy size controls, and one second
of unchanged mapping and no relevant section mutations, bounded by 20 seconds.
Changes restart settling. Canonical identity, source FSN, unique size/FSN pairs,
valid query parameters, and unambiguous labels are checked. Unknown or conflicting
structures fail rather than guessing. A final check follows HTML capture.

The source product's first photo is downloaded **once**. Every size/FSN record
references that same cover. Color thumbnails, video posters, unrelated products,
and non-size swatches are excluded. A 1200px CDN source is attempted before its
original URL; image bytes are validated and kept in their original format.

### Persistent results

- `results/success/<product>/`: unique new size/FSN records in `sizes.json`, plus
  the single cover. Only fully successful products are placed here.
- `results/failed/<run>/<product>/`: **trace files only**, including `error.txt`,
  `error.json`, `trace.log`, `trace.jsonl`, and driver logs when available.
  Failed products do not retain image/HTML dumps or partial mapping files.
- `results/traces/<run>/`: batch summary and successful/duplicate product logs.
- `results/labeled_sizes.xlsx`: the common labeling workbook, created on first save.
- `results/label-progress.json`: shared labeling progress.

Duplicate filtering happens **during extraction**, using prior successful records
and the common Excel. Repeated FSNs with the same size are excluded; a changed
size for an existing FSN rejects that product. Only genuinely new FSNs receive
success records. An all-duplicate product does not download another cover and
will not appear again for labeling. Partly new groups retain only their new FSNs.
Failed attempts reserve no FSNs, so later extractions can retry them.

Old batch results are imported automatically only when the old batch explicitly
marked a product completed and its mappings and cover validate. Old failures are
not imported. Originals are preserved. Historical diagnostic folders are unchanged;
new failed runs use trace-only storage.

## 2. Label

Run **LABEL_SIZES.bat** or `python label_sizes.py`. **No folder picker** appears.
It automatically reads `results/success` and opens the first unlabeled product,
or the first saved product when everything is already labeled. Saved products
remain available for review and correction.
For each product you see its original cover, available sizes, and image filename.
Enter one code and press Enter or **Save vertical & next**:

| Code | VERTICAL value |
| --- | --- |
| BE | BEIGE BAGGY |
| BS | BLACK STRAIGHT |
| WS | WHITE STRAIGHT |
| BB | BLACK BAGGY |
| GB | GREY BAGGY |
| WB | WHITE BAGGY |
| IB | ICE BAGGY |

Codes are case-insensitive and accept spaces (`B E`). The label applies to every
new size/FSN shown for that product.

Every save appends new rows to **the same** `results/labeled_sizes.xlsx`, across
all extractions and labeling sessions. It has exactly one `Labels` sheet and
four columns: **FSN, SIZE, VERTICAL, TEST URL**. TEST URL is a clickable seller-page link containing that row's FSN:
`https://seller.flipkart.com/index.html#dashboard/listings/product/na?fsn=<FSN>&marketPlaceFilter=FLIPKART`.
Existing rows are preserved. There is no
new workbook per run and no duplicate-review step in labeling. Final integrity
guards reject contradictory rows or external workbook changes rather than
silently overwriting them. Corrections to the currently displayed saved product
are allowed; unrelated conflicting rows remain protected. Close Excel before saving
additional labels or corrections.

Progress resumes automatically. New extraction batches appear on the next launch.
Use **Left / Right arrows** (or Previous / Next) to browse all products, including
ones saved in earlier sessions. The saved code is prefilled. Change it and press
**Enter** or **Save vertical & next** to correct that product. A correction updates
only its existing FSN rows, without duplicating them or changing sizes/other
products. TEST URL links remain correct. Corrections have no completion popup.
Unsaved typed codes are kept in memory while browsing; they are not saved to
Excel until Enter/Save, and do not survive closing the app. Source image/mapping changes require
fresh review. Invalid or missing-cover products are excluded with an explicit warning.
Optional: `python label_sizes.py "C:\path\to\alternate-results-root"` supports
an explicitly selected alternate dataset and its own common workbook.

## Diagnostics

Every product logs browser launch, navigation, size extraction, DOM settling,
HTML capture, duplicate filtering, cover download/association, and cleanup.
Trace files include source URL, stage, exception type, and Python traceback.
The Firefox hex-escape page-source problem has an ASCII base64 DOM fallback.
Browser cleanup errors are logged without replacing the original failure.

The queue continues after a failed URL. Share the corresponding `results/failed`
product folder or the batch summary under `results/traces` for diagnosis.
Temporary HTML/screenshot capture may help capture an error internally, but those
files are discarded when publishing the failure: only text traces are retained.
These structural checks trust the HTML link association; they do not independently
verify Flipkart's underlying catalogue or guarantee a dynamic site never changes.

## Other commands and tests

```powershell
python extract_sizes.py --url "https://www.flipkart.com/product/p/itmid?pid=YOUR_VALID_FSN"
python extract_sizes.py --session "C:\path\to\recovery.jsonlz4" --headless
python extract_sizes.py --profile "C:\path\to\Firefox\profile"
python extract_sizes.py --html "C:\path\to\saved-page.htm"
python extract_sizes.py --html "C:\path\to\saved-page.htm" --sizes-only
python -m unittest discover -s tests -v
```

The URL example only shows the format; supply a real buyer product URL. For HTML
without a canonical product URL, supply `--base-url`. `--sizes-only` keeps mappings
in run traces and does not create coverless entries in the labeling queue.
`--output` selects an alternate persistent results root for extraction.
An exit code of 1 means at least one failure; other URLs still finish.
Tests use synthetic fixtures and do not open the supplied sample URLs or download
sample images. Set `LABEL_UI_TEST=1` to include native labeler UI checks.

The workbook readers support the previous three-column layout as well as the new
TEST URL column. Every future label save writes the clickable link for each row.

## Independent column E

Column E (`COPIED`, or any other user heading/content) and later columns are
independent of extraction/labeling. Header checks validate A-C and the optional
TEST URL heading in D only. E+ values are never interpreted as product data.

Label saves update A-D in the existing workbook without rebuilding it. Existing
E+ values, formulas, formatting, comments, hyperlinks, validation, widths, and row
locations are retained. New FSNs append after the last FSN row, without moving
independent notes below the table. Existing freeze panes and filter columns stay.

An E-only edit by another workflow while the labeler is open is permitted and
merged from the latest file. External A-D edits or a file change during the actual
save still block overwriting, protecting both workflows' latest changes.
