# Excel autofill

Two steps: extract unique FSN/size records and original covers, then label their
verticals into one common Excel workbook. Python and Firefox are required.
Install dependencies once: `python -m pip install -r requirements.txt`.

## 1. Extract

Open the buyer product tabs in your ordinary Firefox and wait a few seconds.
Run **START_EXCEL_AUTOFILL.bat** or `python extract_sizes.py`, then select the
Firefox profile. All its saved open product tabs across normal windows are
processed sequentially. There is no tab selection prompt. Private/closed tabs,
old history entries, and exact repeated URLs are excluded. Saved sessions can lag.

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
It automatically reads `results/success` and shows products not already labeled.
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
three columns: **FSN, SIZE, VERTICAL**. Existing rows are preserved. There is no
new workbook per run and no duplicate-review step in labeling. Final integrity
guards reject contradictory rows or external workbook changes rather than
silently overwriting them. Close Excel before saving additional labels.

Progress resumes automatically. New extraction batches appear on the next launch;
previously labeled products are skipped. Source image/mapping changes require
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
python extract_sizes.py --session "C:\path\to\recovery.jsonlz4"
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
