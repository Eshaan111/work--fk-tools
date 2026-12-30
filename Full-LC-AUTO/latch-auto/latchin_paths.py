"""Keep editable data and diagnostics beside the app, including frozen builds."""
from pathlib import Path
import sys


def application_root() -> Path:
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_ROOT = application_root()
