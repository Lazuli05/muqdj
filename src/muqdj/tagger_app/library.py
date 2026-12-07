"""Find the music library the player and encoder already know about without
ever hanging on offline network drives or unreachable UNC paths."""

from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path

from PySide6.QtCore import QSettings


def _probe_with_timeout(fn, timeout: float = 0.45, default=False):
    """Run a filesystem check in a daemon thread so an offline network share cannot stall the UI."""
    result = [default]

    def runner():
        try:
            result[0] = fn()
        except OSError:
            result[0] = default

    t = threading.Thread(target=runner, daemon=True)
    t.start()
    t.join(timeout)
    return result[0] if not t.is_alive() else default


def _is_remote_or_unc(p: Path) -> bool:
    s = str(p)
    if s.startswith("\\\\") or s.startswith("//"):
        return True
    # Check Windows drive type if available (DRIVE_REMOTE == 4)
    if os.name == "nt" and len(s) >= 2 and s[1] == ":":
        try:
            import ctypes

            drive_type = ctypes.windll.kernel32.GetDriveTypeW(s[:2] + "\\")
            if drive_type == 4:
                return True
        except Exception:
            pass
    return False


def _safe_is_dir(p: Path) -> bool:
    if _is_remote_or_unc(p):
        return bool(_probe_with_timeout(p.is_dir, timeout=0.45, default=False))
    try:
        return p.is_dir()
    except OSError:
        return False


def _safe_is_file(p: Path) -> bool:
    if _is_remote_or_unc(p):
        return bool(_probe_with_timeout(p.is_file, timeout=0.45, default=False))
    try:
        return p.is_file()
    except OSError:
        return False


def _roots_in(db: Path) -> list[Path]:
    try:
        conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True, timeout=0.8)
        try:
            return [Path(r) for (r,) in conn.execute("SELECT root FROM libraries") if r]
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return []


def library_roots() -> list[Path]:
    """Music folders from the player's and encoder's last database and the encoder's folder list,
    falling back to the user's Music folder."""
    found: list[Path] = []
    for app in ("player", "encoder"):
        try:
            s = QSettings("muqdj", app)
            db = s.value("last_db")
            if db:
                db_path = Path(str(db))
                if _safe_is_file(db_path):
                    found += _roots_in(db_path)
            folders = s.value("folders") or []
            found += [Path(f) for f in ([folders] if isinstance(folders, str) else folders) if f]
        except Exception:
            continue
    out: list[Path] = []
    for p in found:
        if _safe_is_dir(p) and not any(p == q or q in p.parents for q in out):
            out = [q for q in out if p not in q.parents] + [p]
    if not out:
        music = Path.home() / "Music"
        if _safe_is_dir(music):
            out = [music]
    return out
