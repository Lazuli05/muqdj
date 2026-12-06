"""Find the music library the player and encoder already know about."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PySide6.QtCore import QSettings


def _roots_in(db: Path) -> list[Path]:
    try:
        conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
        try:
            return [Path(r) for (r,) in conn.execute("SELECT root FROM libraries")]
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def library_roots() -> list[Path]:
    """Music folders from the player's and encoder's last database and the encoder's folder list,
    falling back to the user's Music folder."""
    found: list[Path] = []
    for app in ("player", "encoder"):
        s = QSettings("muqdj", app)
        db = s.value("last_db")
        if db and Path(str(db)).is_file():
            found += _roots_in(Path(str(db)))
        folders = s.value("folders") or []
        found += [Path(f) for f in ([folders] if isinstance(folders, str) else folders)]
    out: list[Path] = []
    for p in found:
        if p.is_dir() and not any(p == q or q in p.parents for q in out):
            out = [q for q in out if p not in q.parents] + [p]
    if not out and (Path.home() / "Music").is_dir():
        out = [Path.home() / "Music"]
    return out
