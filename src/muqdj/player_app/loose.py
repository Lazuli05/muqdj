"""Songs in the library folders that the encoder never stored (failed or not
encoded yet). The player can still play them; only the DJ, map and genres need
an encoding. They get negative ids, kept per path for the whole session."""

from __future__ import annotations

import os
from pathlib import Path

from ..core.config import AUDIO_EXTENSIONS
from ..core.db import TrackRow


def path_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _int(v) -> int | None:
    try:
        return int(str(v).split("/")[0].split("-")[0].strip())
    except (TypeError, ValueError):
        return None


def read_row(tid: int, path: str) -> TrackRow:
    tags: dict = {}
    duration = 0.0
    try:
        import mutagen

        f = mutagen.File(path, easy=True)
        if f is not None:
            duration = float(getattr(f.info, "length", 0.0) or 0.0)
            tags = {k: (v[0] if isinstance(v, list) and v else v) for k, v in (f.tags or {}).items()}
    except Exception:
        pass
    return TrackRow(tid, os.path.abspath(path), str(tags.get("title") or Path(path).stem),
                    str(tags.get("artist") or tags.get("albumartist") or ""), str(tags.get("album") or ""),
                    str(tags.get("genre") or ""), _int(tags.get("date") or tags.get("year")), duration, 0,
                    _int(tags.get("tracknumber")))


class LooseFiles:
    def __init__(self):
        self.ids: dict[str, int] = {}
        self.rows: dict[str, tuple[float, TrackRow]] = {}

    def find(self, roots: list[str], known_paths) -> list[TrackRow]:
        known = {path_key(p) for p in known_paths}
        exts = set(AUDIO_EXTENSIONS)
        out = []
        for root in roots:
            if not os.path.isdir(root):
                continue
            for dirpath, _, names in os.walk(root):
                for name in names:
                    if os.path.splitext(name)[1].lower() not in exts:
                        continue
                    path = os.path.join(dirpath, name)
                    key = path_key(path)
                    if key in known:
                        continue
                    known.add(key)
                    tid = self.ids.setdefault(key, -(len(self.ids) + 1))
                    try:
                        mtime = os.path.getmtime(path)
                    except OSError:
                        continue
                    cached = self.rows.get(key)
                    if cached is None or cached[0] != mtime:
                        cached = self.rows[key] = (mtime, read_row(tid, path))
                    out.append(cached[1])
        return out
