"""Keep editable data and diagnostics beside the app, including frozen builds."""
from pathlib import Path
import json
import os
import shutil
import sys


def application_root() -> Path:
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_ROOT = application_root()


def configured_laptop(config=None) -> str:
    config = config if config is not None else json.loads((APP_ROOT/'config.json').read_text(encoding='utf-8'))
    requested = os.getenv('FK_LAPTOP_NAME', '').strip().upper()
    if requested:
        if requested not in config['laptops']:
            raise ValueError(f'Unknown laptop {requested}.')
        return requested
    available = [name for name, settings in config['laptops'].items()
                 if any(Path(value).expanduser().is_dir() for value in settings['firefox_profiles'].values())]
    default = config['default_laptop_name']
    return default if default in available or not available else available[0]


def queue_path_for_laptop(laptop=None, config=None) -> Path:
    config = config if config is not None else json.loads((APP_ROOT/'config.json').read_text(encoding='utf-8'))
    laptop = (laptop or configured_laptop(config)).strip().upper()
    path = config['laptops'].get(laptop, {}).get('latch_data_path')
    if not path:
        raise ValueError(f'LATCH DATA path is not configured for {laptop}.')
    return Path(path).expanduser()


def ensure_queue_location(laptop=None) -> Path:
    """Seed a missing queue on its laptop without replacing existing user data."""
    destination = queue_path_for_laptop(laptop)
    if destination.is_file():
        return destination
    if not destination.parent.is_dir():
        raise FileNotFoundError(f'Listing images folder is not available: {destination.parent}. Check the selected computer/drive.')
    seed = APP_ROOT / 'LATCH DATA (legacy backup).xlsx'
    if not seed.is_file():
        raise FileNotFoundError(f'Place LATCH DATA.xlsx at {destination}. No migration workbook is available beside this app.')
    try:
        output = destination.open('xb')
    except FileExistsError:
        return destination
    try:
        with output, seed.open('rb') as source:
            shutil.copyfileobj(source, output)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return destination
