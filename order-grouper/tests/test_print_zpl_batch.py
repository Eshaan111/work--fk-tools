from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from print_zpl_batch import print_raw_zpl, split_raw_zpl_print_units


class FakeWin32Print(types.ModuleType):
    def __init__(self) -> None:
        super().__init__("win32print")
        self.calls: list[tuple[object, ...]] = []
        self.next_job_id = 40

    def OpenPrinter(self, name: str) -> object:
        self.calls.append(("open", name))
        return "printer-handle"

    def GetPrinter(self, printer: object, level: int) -> dict[str, str]:
        self.calls.append(("get", printer, level))
        return {"pPortName": "USB001"}

    def StartDocPrinter(
        self, printer: object, level: int, info: tuple[str, None, str]
    ) -> int:
        self.next_job_id += 1
        self.calls.append(("start_doc", printer, level, info, self.next_job_id))
        return self.next_job_id

    def StartPagePrinter(self, printer: object) -> None:
        self.calls.append(("start_page", printer))

    def WritePrinter(self, printer: object, data: bytes) -> int:
        self.calls.append(("write", printer, data))
        return len(data)

    def EndPagePrinter(self, printer: object) -> None:
        self.calls.append(("end_page", printer))

    def EndDocPrinter(self, printer: object) -> None:
        self.calls.append(("end_doc", printer))

    def ClosePrinter(self, printer: object) -> None:
        self.calls.append(("close", printer))


class SplitRawZplPrintUnitsTests(unittest.TestCase):
    def test_preserves_every_byte_while_splitting_printable_labels(self) -> None:
        data = (
            b"setup\r\n"
            b"^XA^MCY^XZ\r\n"
            b"first-prefix^XA^FO1,1^FDONE^FS^XZ\r\n"
            b"second-prefix^XA^GFA,1,1,1,0^XZ\r\n"
            b"trailing"
        )

        units = split_raw_zpl_print_units(data)

        self.assertEqual(len(units), 2)
        self.assertEqual(b"".join(units), data)
        self.assertIn(b"setup", units[0])
        self.assertIn(b"trailing", units[-1])


class PrintRawZplTests(unittest.TestCase):
    def test_submits_each_label_as_a_separate_windows_job(self) -> None:
        data = b"^XA^FDONE^FS^XZ\r\n^XA^FDTWO^FS^XZ"
        fake = FakeWin32Print()
        with tempfile.TemporaryDirectory() as temporary_directory:
            source = Path(temporary_directory) / "batch.zpl"
            source.write_bytes(data)
            with patch.dict(sys.modules, {"win32print": fake}):
                job_id, label_count = print_raw_zpl(source, "TSC TTP-244 Pro")

        self.assertEqual(job_id, 41)
        self.assertEqual(label_count, 2)
        self.assertEqual(
            [call[2] for call in fake.calls if call[0] == "write"],
            split_raw_zpl_print_units(data),
        )
        self.assertEqual(
            len([call for call in fake.calls if call[0] == "start_doc"]),
            2,
        )
        self.assertEqual(
            len([call for call in fake.calls if call[0] == "end_doc"]),
            2,
        )
        self.assertEqual(fake.calls[-1], ("close", "printer-handle"))


if __name__ == "__main__":
    unittest.main()
