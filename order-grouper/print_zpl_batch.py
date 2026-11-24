from __future__ import annotations

import argparse
import re
from pathlib import Path


PRINTABLE_ZPL_CONTENT = re.compile(
    rb"\^(?:FD|GFA|BC|B[CQXR]|BX)",
    flags=re.IGNORECASE,
)


def split_raw_zpl_print_units(data: bytes) -> list[bytes]:
    """Split a RAW stream into independently spoolable, byte-exact labels.

    Printer setup bytes before a printable label stay attached to that label,
    and bytes after the final label stay attached to the final unit.  Nothing
    in the captured ZPL is decoded, regenerated, or otherwise changed.
    """
    printable_units: list[bytes] = []
    cursor = 0
    for match in re.finditer(
        rb"\^XA.*?\^XZ",
        data,
        flags=re.IGNORECASE | re.DOTALL,
    ):
        if not PRINTABLE_ZPL_CONTENT.search(match.group(0)):
            continue
        printable_units.append(data[cursor : match.end()])
        cursor = match.end()

    if printable_units:
        printable_units[-1] += data[cursor:]
    return printable_units


def submit_raw_print_unit(
    win32print: object,
    printer: object,
    data: bytes,
    document_name: str,
) -> int:
    """Submit exactly one label as one independently recoverable spool job."""
    job_id = win32print.StartDocPrinter(  # type: ignore[attr-defined]
        printer,
        1,
        (document_name, None, "RAW"),
    )
    written = 0
    try:
        win32print.StartPagePrinter(printer)  # type: ignore[attr-defined]
        try:
            written = win32print.WritePrinter(printer, data)  # type: ignore[attr-defined]
        finally:
            win32print.EndPagePrinter(printer)  # type: ignore[attr-defined]
    finally:
        win32print.EndDocPrinter(printer)  # type: ignore[attr-defined]

    if written != len(data):
        raise RuntimeError(
            f"Only {written} of {len(data)} bytes were accepted by the spooler."
        )
    return int(job_id)


def print_raw_zpl(source: Path, printer_name: str) -> tuple[int, int]:
    try:
        import win32print
    except ImportError as error:
        raise RuntimeError(
            "pywin32 is not installed. Run: python -m pip install -r requirements.txt"
        ) from error

    data = source.read_bytes()
    if not data.strip():
        raise ValueError(f"ZPL file is empty: {source}")

    print_units = split_raw_zpl_print_units(data)
    label_count = len(print_units)
    if not print_units:
        raise ValueError(f"No printable ZPL labels were found in: {source}")

    printer = win32print.OpenPrinter(printer_name)
    try:
        details = win32print.GetPrinter(printer, 2)
        port_name = str(details.get("pPortName", ""))
        if port_name == "FlipkartRawCapturePort":
            raise RuntimeError(
                "Refusing to print back into the Flipkart capture port. "
                "Choose the physical TTP-244 Pro queue."
            )

        job_ids = [
            submit_raw_print_unit(
                win32print,
                printer,
                print_unit,
                (
                    f"Flipkart ZPL Batch - {source.stem} "
                    f"[{index}/{label_count}]"
                ),
            )
            for index, print_unit in enumerate(print_units, start=1)
        ]
    finally:
        win32print.ClosePrinter(printer)

    # The existing UI and history display one representative Windows job ID.
    # Return the first ID while every label remains a separate spooler job.
    return job_ids[0], label_count


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Send a captured ZPL batch unchanged to a physical printer."
    )
    parser.add_argument("source", type=Path)
    parser.add_argument(
        "--printer",
        default="TSC TTP-244 Pro",
        help="Physical Windows printer queue name.",
    )
    return parser.parse_args()


def main() -> int:
    arguments = parse_arguments()
    source = arguments.source.resolve()
    job_id, label_count = print_raw_zpl(source, arguments.printer)
    print(
        f"Submitted Windows job {job_id}: {label_count} labels from {source.name} "
        f"to {arguments.printer}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
