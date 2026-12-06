"""Undo history. Before any file is touched, a full copy goes into a session
folder, and every rename and newly created file is written to a manifest, so a
whole apply can be rolled back exactly."""

from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path


def default_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(Path.home(), ".local", "share")
    return Path(base) / "muqdj" / "tagger" / "backups"


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def move(src: Path, dst: Path) -> None:
    """Rename that never overwrites another file, and handles case-only renames on Windows."""
    if dst.exists() and not _same(src, dst):
        raise FileExistsError(f"{dst.name} already exists")
    if dst.exists():
        tmp = src.with_name(f".~{os.getpid()}_{src.name}")
        os.rename(src, tmp)
        os.rename(tmp, dst)
    else:
        os.rename(src, dst)


def _abs(p: Path) -> str:
    p = Path(p)
    return str(p.parent.resolve() / p.name)


class Journal:
    def __init__(self, root: Path | None = None, label: str = ""):
        stamp = time.strftime("%Y%m%d-%H%M%S")
        root = Path(root or default_root())
        d = root / stamp
        n = 2
        while d.exists():
            d = root / f"{stamp}-{n}"
            n += 1
        self.dir = d
        self.entries: list[dict] = []
        self.label = label
        self.created = time.time()
        self._backed: set[str] = set()

    def _ensure(self):
        (self.dir / "files").mkdir(parents=True, exist_ok=True)

    def backup(self, path: Path) -> Path:
        """Copy a file before it changes. Only the first copy per path counts."""
        real = _abs(path)
        key = os.path.normcase(real)
        self._ensure()
        if key in self._backed:
            return next(self.dir / e["backup"] for e in self.entries
                        if e["kind"] == "file" and os.path.normcase(e["path"]) == key)
        dest = self.dir / "files" / f"{len(self.entries):05d}_{Path(path).name}"
        shutil.copy2(path, dest)
        self.entries.append({"kind": "file", "path": real, "backup": str(dest.relative_to(self.dir))})
        self._backed.add(key)
        self.save()
        return dest

    def created_file(self, path: Path):
        self.entries.append({"kind": "created", "path": _abs(path)})
        self.save()

    def renamed(self, src: Path, dst: Path):
        self.entries.append({"kind": "rename", "src": _abs(src), "dst": _abs(dst)})
        self.save()

    def save(self):
        if not self.entries:
            return
        self._ensure()
        data = {"label": self.label, "created": self.created, "undone": False, "entries": self.entries}
        tmp = self.dir / "manifest.json.tmp"
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, self.dir / "manifest.json")


@dataclass
class Session:
    dir: Path
    label: str
    created: float
    undone: bool
    files: int
    renames: int
    size: int


def sessions(root: Path | None = None) -> list[Session]:
    root = Path(root or default_root())
    out = []
    if not root.exists():
        return out
    for d in root.iterdir():
        m = d / "manifest.json"
        try:
            data = json.loads(m.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        entries = data.get("entries", [])
        size = sum(f.stat().st_size for f in (d / "files").glob("*") if f.is_file()) if (d / "files").exists() else 0
        out.append(Session(d, data.get("label", ""), data.get("created", 0.0), data.get("undone", False),
                           sum(e["kind"] == "file" for e in entries), sum(e["kind"] == "rename" for e in entries),
                           size))
    return sorted(out, key=lambda s: s.created, reverse=True)


def undo(session_dir: Path) -> list[str]:
    """Roll a session back, newest step first. Returns problems (empty when it all went back)."""
    session_dir = Path(session_dir)
    m = session_dir / "manifest.json"
    data = json.loads(m.read_text(encoding="utf-8"))
    problems = []
    for e in reversed(data["entries"]):
        try:
            if e["kind"] == "rename":
                src, dst = Path(e["src"]), Path(e["dst"])
                if dst.exists() and (not src.exists() or (_same(src, dst) and src.name != dst.name)):
                    move(dst, src)
                elif not _same(src, dst):
                    problems.append(f"Could not move back {dst.name}: {'it is gone' if not dst.exists() else src.name + ' exists'}")
            elif e["kind"] == "created":
                p = Path(e["path"])
                if p.exists():
                    p.unlink()
            elif e["kind"] == "file":
                shutil.copy2(session_dir / e["backup"], e["path"])
        except OSError as exc:
            problems.append(f"{Path(e.get('path') or e.get('dst')).name}: {exc}")
    data["undone"] = True
    m.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return problems


def delete(session_dir: Path):
    shutil.rmtree(session_dir, ignore_errors=True)
