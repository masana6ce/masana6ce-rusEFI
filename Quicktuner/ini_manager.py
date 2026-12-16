"""Firmware signature-bound INI discovery: USB volume, persistent cache, official HTTPS.

Only exact firmware signature definitions are accepted. No installed rusEFI tuner
or TunerStudio is required. Entire files are size-limited, never executed.
"""
from __future__ import annotations

import ctypes
import hashlib
import io
import os
from pathlib import Path
import re
import sys
import urllib.request
import zipfile

from ecu_link import Definition, ProtocolError

MAX_INI = 5 * 1024 * 1024
MIN_INI = 20_000


def portable_directory() -> Path:
    # Under PyInstaller onefile, __file__ points to a temporary extraction
    # directory; use the executable's parent for portable backups/cache.
    return Path(sys.executable if getattr(sys, 'frozen', False) else __file__).resolve().parent


def data_directory() -> Path:
    base = portable_directory()
    try:
        base.mkdir(parents=True, exist_ok=True)
        probe = base / '.quicktuner_write_test'
        with probe.open('xb') as f:
            f.write(b'OK')
        probe.unlink()
        return base
    except (OSError, PermissionError):
        local = os.environ.get('LOCALAPPDATA')
        if not local:
            raise ProtocolError(f'バックアップ保存先に書き込めません: {base}')
        fallback = Path(local) / 'Quicktuner for rusEFI'
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def ini_url(signature: str) -> str:
    m = re.fullmatch(r'rusEFI ([a-zA-Z0-9_-]+)\.(\d{4})\.(\d{2})\.(\d{2})\.([a-zA-Z0-9_-]+)\.(\d+)', signature)
    if not m:
        raise ProtocolError(f'INI URLを生成できない署名です: {signature}')
    return 'https://rusefi.com/online/ini/rusefi/' + '/'.join(m.groups()) + '.ini'


def cache_filename(signature: str) -> str:
    # Exact identity checked on every read; hash avoids user-controlled paths.
    return hashlib.sha256(signature.encode('utf-8')).hexdigest()[:20] + '.ini'


def check_ini(data: bytes, signature: str) -> None:
    if not MIN_INI <= len(data) <= MAX_INI:
        raise ProtocolError(f'INIサイズ不正（{len(data)}バイト）')
    # Definition parsing checks data types and table layout. No application
    # functionality is enabled until exact signature matches.
    import tempfile
    fd, path = tempfile.mkstemp(suffix='.ini')
    try:
        with os.fdopen(fd, 'wb') as file:
            file.write(data)
        try:
            definition = Definition(path)
        except (ValueError, IndexError, OSError) as exc:
            raise ProtocolError(f'INI解析失敗: {exc}') from exc
    finally:
        Path(path).unlink(missing_ok=True)
    if definition.signature != signature:
        raise ProtocolError(f'INI署名不一致: {definition.signature} / ECU: {signature}')


def _drive_roots():
    """Only Windows drive roots, never recurse through user files."""
    if sys.platform != 'win32':
        return []
    roots = []
    for ch in 'DEFGHIJKLMNOPQRSTUVWXYZ':
        root = Path(ch + ':\\')
        try:
            # Windows local disks may be reported as fixed type (3).
            kind = ctypes.windll.kernel32.GetDriveTypeW(str(root))
            if kind not in (2, 3):
                continue
            roots.append(root)
        except (OSError, AttributeError):
            continue
    return roots


def _embedded_ini_bytes(path: Path):
    if path.suffix.lower() == '.zip':
        with zipfile.ZipFile(path) as archive:
            for entry in archive.infolist():
                if entry.filename.lower().endswith('.ini') and MIN_INI <= entry.file_size <= MAX_INI:
                    with archive.open(entry) as f:
                        yield f.read(MAX_INI + 1)
    elif path.suffix.lower() == '.ini':
        with path.open('rb') as f:
            yield f.read(MAX_INI + 1)


def find_ini(signature: str, root: Path | None = None, drive_roots=None):
    """Return (path, origin). Order: ECU drive, persistent cache, official URL."""
    base = root or data_directory()
    cache = base / 'ini_cache'
    filename = cache_filename(signature)
    candidates = []
    for drive in (_drive_roots() if drive_roots is None else drive_roots):
        for pattern in ('*.ini', '*.INI', '*.zip', '*.ZIP'):
            try:
                candidates.extend(p for p in drive.glob(pattern) if p.is_file())
            except OSError:
                pass
    # Process candidates with exact matching signature, not the drive label.
    for candidate in candidates:
        try:
            for data in _embedded_ini_bytes(candidate):
                try:
                    check_ini(data, signature)
                    return _save_cache(cache / filename, data), f'ECU USBドライブ: {candidate}'
                except ProtocolError:
                    continue
        except (OSError, PermissionError, zipfile.BadZipFile, RuntimeError):
            continue
    cached = cache / filename
    if cached.is_file():
        try:
            check_ini(cached.read_bytes(), signature)
            return cached, 'INIキャッシュ'
        except (OSError, ProtocolError):
            # Corrupt cache isn't trusted. Re-download without overwriting
            # until a validated replacement has been obtained.
            pass
    url = ini_url(signature)
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Quicktuner-for-rusEFI/0.8.1'})
        with urllib.request.urlopen(req, timeout=5) as reply:
            data = reply.read(MAX_INI + 1)
        check_ini(data, signature)
    except Exception as exc:
        raise ProtocolError(f'一致するINIを取得できません。USBドライブ・キャッシュ・公式サーバーを確認してください。\n{url}\n{exc}') from exc
    return _save_cache(cached, data), 'rusEFI公式サーバー'


def _save_cache(dest: Path, data: bytes) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Keep previously existing cache until the new file is completely saved.
    tmp = dest.with_suffix('.download')
    try:
        with tmp.open('wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest
