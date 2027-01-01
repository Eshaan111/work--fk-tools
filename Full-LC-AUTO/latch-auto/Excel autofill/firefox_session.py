"""Read-only Firefox saved-tab discovery, adapted from flipkart-local-downloader.
No downloader imports, CSV writes, or Firefox profile changes.
"""
import configparser
import json
import sqlite3
from contextlib import closing
from pathlib import Path

SESSION_FILES = ('sessionstore-backups/recovery.jsonlz4',
                 'sessionstore-backups/recovery.baklz4', 'sessionstore.jsonlz4')


def grouped_profiles(root, store_id):
    """Read selectable profiles without altering Firefox's group database."""
    if not store_id or not store_id.isalnum():
        return []
    database = root / 'Profile Groups' / f'{store_id}.sqlite'
    if not database.is_file():
        return []
    with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)) as connection:
        return connection.execute('SELECT path, name FROM Profiles ORDER BY id').fetchall()


def firefox_profiles(root):
    """Discover legacy profiles and selectable profiles within profile groups."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(root / 'profiles.ini', encoding='utf-8-sig')
    profiles = {}
    for section in parser.sections():
        if section.startswith('Profile') and parser.has_option(section, 'Path'):
            path = Path(parser.get(section, 'Path'))
            if parser.get(section, 'IsRelative', fallback='1') == '1':
                path = root / path
            path = path.resolve()
            name = parser.get(section, 'Name', fallback=path.name)
            try:
                children = grouped_profiles(root, parser.get(section, 'StoreID', fallback=''))
            except sqlite3.Error as exc:
                print(f'Warning: could not read profiles in {name}: {exc}. Showing its configured profile only.')
                children = []
            for child_path, child_name in children:
                child = Path(child_path)
                if not child.is_absolute():
                    child = root / child
                profiles[child.resolve()] = f'{name} / {child_name}'
            profiles.setdefault(path, name)
    for section in parser.sections():
        if section.startswith('Install') and parser.has_option(section, 'Default'):
            path = (root / parser.get(section, 'Default')).resolve()
            profiles.setdefault(path, path.name)
    return profiles


def prompt_profile(profiles):
    """Require a numbered selection, even when only one profile is configured."""
    if not profiles:
        raise ValueError('No Firefox profiles found. Open Firefox once or use --profile with its profile-folder path.')
    choices = list(profiles.items())
    print('\nChoose a Firefox profile:')
    for number, (path, name) in enumerate(choices, 1):
        available = any((path / relative).is_file() for relative in SESSION_FILES)
        status = '' if available else ' - no saved session'
        print(f'  {number}. {name} ({path.name}){status}')
    while True:
        try:
            answer = input('Profile number (or Q to cancel): ').strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if answer.casefold() == 'q':
            return None
        if answer.isascii() and answer.isdecimal() and 1 <= int(answer) <= len(choices):
            return choices[int(answer) - 1][0]
        print(f'Enter a number from 1 to {len(choices)}, or Q to cancel.')


def choose_session(profiles, selection=None):
    if selection:
        matches = {path: name for path, name in profiles.items()
                   if selection.casefold() in (name.casefold(), name.rsplit(' / ', 1)[-1].casefold(),
                                              str(path).casefold(), path.name.casefold())}
        if not matches and Path(selection).is_dir():
            path = Path(selection).resolve()
            matches[path] = path.name
        if not matches:
            raise ValueError('Firefox profile not found. Use --list-profiles or an absolute profile-folder path.')
        if len(matches) > 1:
            raise ValueError('Profile name is ambiguous; use its absolute folder path.')
        profiles = matches
    candidates = []
    for profile, name in profiles.items():
        for relative in SESSION_FILES:
            path = profile / relative
            if path.is_file():
                candidates.append((path.stat().st_mtime, path, name))
    if not candidates:
        raise ValueError('No Firefox saved session found. Open product tabs in a normal Firefox window, wait a few seconds, then retry.')
    _, path, name = max(candidates, key=lambda candidate: candidate[0])
    return path, name


def read_session(path):
    raw = path.read_bytes()
    if raw.startswith(b'mozLz40\0'):
        import lz4.block
        raw = lz4.block.decompress(raw[8:])
    session = json.loads(raw)
    if not isinstance(session, dict) or not isinstance(session.get('windows'), list):
        raise ValueError('Session file has no open-window list.')
    return session


def tab_urls(session):
    """Only each open tab's selected history entry, never closed tabs/history."""
    for window in session.get('windows', []):
        if not isinstance(window, dict):
            continue
        if window.get('isPrivate') or window.get('privateBrowsingId'):
            continue
        for tab in window.get('tabs', []):
            if not isinstance(tab, dict):
                continue
            if tab.get('isPrivate') or tab.get('privateBrowsingId'):
                continue
            entries = tab.get('entries', [])
            if not isinstance(entries, list):
                continue
            index = tab.get('index', len(entries))
            if not isinstance(index, int) or not 1 <= index <= len(entries):
                continue
            entry = entries[index - 1]
            url = entry.get('url') if isinstance(entry, dict) else None
            if isinstance(url, str):
                yield url
