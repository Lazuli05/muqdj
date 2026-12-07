"""Undo history. Before any file is touched, a full copy goes into a session
folder, and every rename and newly created file is written to a manifest, so a
whole apply can be rolled back exactly."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path


def default_root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(Path.home(), ".local", "share")
    return Path(base) / "muqdj" / "tagger" / "backups"


def _retry_win(fn, *args, retries: int = 5, base_delay: float = 0.06, **kwargs):
    """Retry filesystem calls briefly on transient Windows sharing/access locks (WinError 5 / 32)."""
    for attempt in range(retries):
        try:
            return fn(*args, **kwargs)
        except OSError as exc:
            winerr = getattr(exc, "winerror", None)
            if attempt < retries - 1 and (isinstance(exc, PermissionError) or winerr in (5, 32)):
                time.sleep(base_delay * (2 ** attempt))
                continue
            raise


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _is_under(child: Path, parent: Path) -> bool:
    c = os.path.normcase(os.path.abspath(str(child)))
    p = os.path.normcase(os.path.abspath(str(parent)))
    if c == p:
        return True
    sep = os.sep
    if not p.endswith(sep):
        p += sep
    return c.startswith(p)


def move(src: Path, dst: Path) -> None:
    """Rename that never overwrites another file, handles case-only renames on Windows,
    and recovers the original name if the second step fails."""
    src, dst = Path(src), Path(dst)
    if dst.exists() and not _same(src, dst):
        raise FileExistsError(f"{dst.name} already exists")
    if dst.exists():
        # Case-only rename on a case-insensitive filesystem: stage through a short unique temp name
        tag = f".~{os.getpid()}_{uuid.uuid4().hex[:6]}"
        tmp_name = f"{tag}_{src.name}" if len(src.name) < 80 else f"{tag}{src.suffix}"
        tmp = src.with_name(tmp_name)
        _retry_win(os.rename, src, tmp)
        try:
            _retry_win(os.rename, tmp, dst)
        except Exception:
            try:
                _retry_win(os.rename, tmp, src)
            except OSError:
                pass
            raise
    else:
        _retry_win(os.rename, src, dst)


def _abs(p: Path) -> str:
    p = Path(p)
    return str(p.parent.resolve() / p.name)


def _atomic_write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    payload = json.dumps(data, indent=1)
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        _retry_win(os.replace, tmp, path)
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def check_disk_space(root: Path | None, needed_bytes: int) -> None:
    """Preflight check that the backup drive has enough free space before writing."""
    if needed_bytes <= 0:
        return
    base = Path(root or default_root())
    probe = base
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        free = shutil.disk_usage(probe).free
    except OSError:
        return
    margin = max(32 * 1024 * 1024, int(needed_bytes * 0.05))
    required = needed_bytes + margin
    if free < required:
        need_mb = required / (1024 * 1024)
        free_mb = free / (1024 * 1024)
        raise OSError(
            f"Not enough free disk space for backups on {probe}: "
            f"need {need_mb:.0f} MB, only {free_mb:.0f} MB free."
        )


class Journal:
    def __init__(self, root: Path | None = None, label: str = ""):
        self._root = Path(root or default_root())
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self._stamp = stamp
        d = self._root / stamp
        if d.exists():
            d = self._root / f"{stamp}-{uuid.uuid4().hex[:6]}"
        self.dir = d
        self._dir_claimed = False
        self.entries: list[dict] = []
        self.label = label
        self.created = time.time()
        self._backed: dict[str, str] = {}
        self._seq = 0
        self._batch_depth = 0
        self._dirty = False

    def _ensure(self):
        if not self._dir_claimed:
            self._root.mkdir(parents=True, exist_ok=True)
            cand = self.dir
            for attempt in range(32):
                try:
                    cand.mkdir(exist_ok=False)
                    self.dir = cand
                    self._dir_claimed = True
                    break
                except FileExistsError:
                    cand = self._root / f"{self._stamp}-{uuid.uuid4().hex[:6]}"
            if not self._dir_claimed:
                raise OSError(f"Could not allocate unique backup folder in {self._root}")
        (self.dir / "files").mkdir(parents=True, exist_ok=True)

    @contextlib.contextmanager
    def batch(self):
        """Defer manifest writes until exiting the batch (typically one write per track)."""
        self._batch_depth += 1
        try:
            yield
        finally:
            self._batch_depth -= 1
            if self._batch_depth == 0 and self._dirty:
                self.save()

    def _maybe_save(self):
        if self._batch_depth > 0:
            self._dirty = True
        else:
            self.save()

    def backup(self, path: Path) -> Path:
        """Copy a file before it changes using a short MAX_PATH-safe filename.
        Only the first copy per path counts."""
        real = _abs(path)
        key = os.path.normcase(real)
        self._ensure()
        if key in self._backed:
            return self.dir / self._backed[key]
        self._seq += 1
        rel_backup = str(Path("files") / f"{self._seq:05d}.bak")
        dest = self.dir / rel_backup
        _retry_win(shutil.copy2, path, dest)
        self.entries.append({"kind": "file", "path": real, "backup": rel_backup})
        self._backed[key] = rel_backup
        self._maybe_save()
        return dest

    def created_file(self, path: Path):
        self.entries.append({"kind": "created", "path": _abs(path)})
        self._maybe_save()

    def renamed(self, src: Path, dst: Path, is_dir: bool = False):
        entry = {"kind": "rename", "src": _abs(src), "dst": _abs(dst)}
        if is_dir:
            entry["is_dir"] = True
        self.entries.append(entry)
        self._maybe_save()

    def mark(self) -> int:
        return len(self.entries)

    def rollback_to(self, mark: int) -> None:
        """Discard uncommitted entries added since `mark` after an atomic per-track rollback."""
        if mark >= len(self.entries):
            return
        removed = self.entries[mark:]
        del self.entries[mark:]
        still_used = {e["backup"] for e in self.entries if e.get("kind") == "file"}
        self._backed = {
            os.path.normcase(e["path"]): e["backup"]
            for e in self.entries
            if e.get("kind") == "file"
        }
        for e in removed:
            if e.get("kind") == "file" and e.get("backup") not in still_used:
                try:
                    p = self.dir / e["backup"]
                    if p.exists():
                        _retry_win(p.unlink)
                except OSError:
                    pass
        if self.entries:
            self.save()
        elif self._dir_claimed:
            # No entries left; clean up empty manifest if one was written
            m = self.dir / "manifest.json"
            if m.exists():
                try:
                    _retry_win(m.unlink)
                except OSError:
                    pass
        self._dirty = False

    def save(self):
        self._dirty = False
        if not self.entries:
            return
        self._ensure()
        data = {
            "label": self.label,
            "created": self.created,
            "undone": False,
            "last_problems": [],
            "entries": self.entries,
        }
        _atomic_write_json(self.dir / "manifest.json", data)


@dataclass
class Session:
    dir: Path
    label: str
    created: float
    undone: bool
    files: int
    renames: int
    size: int
    last_problems: list[str] = field(default_factory=list)


def session_details(session_dir: Path) -> dict:
    """Load the raw manifest dictionary for a session (or {} on error)."""
    try:
        return json.loads((Path(session_dir) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def affected_paths(session_dir: Path) -> list[str]:
    """Current absolute file/folder paths that undoing this session will touch."""
    data = session_details(session_dir)
    out: list[str] = []
    seen: set[str] = set()
    for e in data.get("entries") or []:
        if e.get("undone"):
            continue
        for key in ("dst", "src", "path"):
            val = e.get(key)
            if val:
                k = os.path.normcase(val)
                if k not in seen:
                    seen.add(k)
                    out.append(val)
    return out


def undo_path_pairs(session_dir: Path) -> list[tuple[str, str]]:
    """Return (before_undo_path, after_undo_path) pairs for files affected by an undo."""
    data = session_details(session_dir)
    entries = data.get("entries") or []
    # Trace each original file forward through renames to know where it was before undo
    current_of: dict[str, str] = {}
    folder_renames: list[tuple[str, str]] = []
    for e in entries:
        kind = e.get("kind")
        if kind == "file":
            p = e["path"]
            current_of.setdefault(p, p)
        elif kind == "rename":
            src, dst = e["src"], e["dst"]
            if e.get("is_dir"):
                folder_renames.append((src, dst))
            else:
                # Update any tracked file currently at src
                matched = False
                for orig, cur in list(current_of.items()):
                    if os.path.normcase(cur) == os.path.normcase(src):
                        current_of[orig] = dst
                        matched = True
                if not matched:
                    current_of[src] = dst
    for f_src, f_dst in folder_renames:
        for orig, cur in list(current_of.items()):
            if _is_under(Path(cur), Path(f_src)):
                rel = os.path.relpath(cur, f_src)
                current_of[orig] = str(Path(f_dst) / rel)
    # Undo moves cur -> orig
    return [(cur, orig) for orig, cur in current_of.items()]


def sessions(root: Path | None = None) -> list[Session]:
    root = Path(root or default_root())
    out = []
    if not root.exists():
        return out
    try:
        dirs = list(root.iterdir())
    except OSError:
        return out
    for d in dirs:
        if not d.is_dir():
            continue
        m = d / "manifest.json"
        try:
            data = json.loads(m.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        entries = data.get("entries", [])
        files_dir = d / "files"
        size = 0
        if files_dir.exists():
            try:
                size = sum(f.stat().st_size for f in files_dir.iterdir() if f.is_file())
            except OSError:
                size = 0
        out.append(
            Session(
                d,
                data.get("label", ""),
                float(data.get("created", 0.0)),
                bool(data.get("undone", False)),
                sum(1 for e in entries if e.get("kind") == "file"),
                sum(1 for e in entries if e.get("kind") == "rename"),
                size,
                list(data.get("last_problems") or []),
            )
        )
    return sorted(out, key=lambda s: s.created, reverse=True)


def undo(session_dir: Path, progress=None) -> list[str]:
    """Roll a session back, newest step first. Returns problems (empty when all steps succeeded).
    Never marks a session undone while any problem remains, and records last_problems so Retry Undo
    can resume safely without repeating already-reverted entries."""
    session_dir = Path(session_dir)
    m = session_dir / "manifest.json"
    data = json.loads(m.read_text(encoding="utf-8"))
    entries: list[dict] = data.get("entries") or []
    problems: list[str] = []
    failed_folders: list[tuple[Path, Path]] = []  # (src_folder, dst_folder) whose revert failed
    pending = [(idx, e) for idx, e in reversed(list(enumerate(entries))) if not e.get("undone")]
    total = max(len(pending), 1)
    done = 0
    # Track pending file rename destinations so swap/chain renames (e.g. 01 <-> 02) undo cleanly via staging
    pending_file_dsts: set[str] = {
        os.path.normcase(e["dst"])
        for _, e in pending
        if e.get("kind") == "rename" and not e.get("is_dir")
    }
    staged_dsts: dict[str, Path] = {}

    for _, e in pending:
        kind = e.get("kind")
        # Check if this child entry sits inside a folder whose rename failed to revert
        blocked_by: Path | None = None
        if failed_folders:
            check_paths = []
            if kind == "rename":
                check_paths = [Path(e["src"]), Path(e["dst"])]
            elif e.get("path"):
                check_paths = [Path(e["path"])]
            for f_src, f_dst in failed_folders:
                if any(_is_under(cp, f_src) or _is_under(cp, f_dst) for cp in check_paths):
                    blocked_by = f_dst
                    break
        if blocked_by is not None:
            name = Path(e.get("path") or e.get("dst") or "").name
            problems.append(f"Skipped {name}: parent folder '{blocked_by.name}' could not be moved back")
            done += 1
            if progress:
                progress(done, total)
            continue

        try:
            if kind == "rename":
                src, dst = Path(e["src"]), Path(e["dst"])
                dst_key = os.path.normcase(str(dst))
                src_key = os.path.normcase(str(src))
                pending_file_dsts.discard(dst_key)
                cur_dst = staged_dsts.pop(dst_key, dst)
                is_dir = bool(e.get("is_dir")) or cur_dst.is_dir() or src.is_dir()

                # If src is occupied by another pending file rename's dst (swap/chain), stage that file first
                if (
                    not is_dir
                    and cur_dst.exists()
                    and src.exists()
                    and not _same(src, cur_dst)
                    and src_key in pending_file_dsts
                ):
                    tmp = src.with_name(f".~undo_{os.getpid()}_{uuid.uuid4().hex[:6]}{src.suffix}")
                    move(src, tmp)
                    staged_dsts[src_key] = tmp

                if cur_dst.exists() and (not src.exists() or (_same(src, cur_dst) and src.name != cur_dst.name)):
                    move(cur_dst, src)
                    e["undone"] = True
                elif _same(src, cur_dst) and src.name == cur_dst.name:
                    e["undone"] = True
                else:
                    reason = "it is gone" if not cur_dst.exists() else f"{src.name} already exists"
                    problems.append(f"Could not move back {dst.name}: {reason}")
                    if is_dir:
                        failed_folders.append((src, dst))
            elif kind == "created":
                p = Path(e["path"])
                if p.exists():
                    _retry_win(p.unlink)
                e["undone"] = True
            elif kind == "file":
                backup_file = session_dir / e["backup"]
                target_path = Path(e["path"])
                if not backup_file.exists():
                    problems.append(f"{target_path.name}: backup file {e['backup']} is missing")
                else:
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    _retry_win(shutil.copy2, backup_file, target_path)
                    e["undone"] = True
        except OSError as exc:
            target_name = Path(e.get("path") or e.get("dst") or "").name
            problems.append(f"{target_name}: {exc}")
            if kind == "rename":
                src, dst = Path(e["src"]), Path(e["dst"])
                if bool(e.get("is_dir")) or dst.is_dir():
                    failed_folders.append((src, dst))
        done += 1
        if progress:
            progress(done, total)

    data["entries"] = entries
    data["last_problems"] = problems
    data["undone"] = len(problems) == 0
    _atomic_write_json(m, data)
    return problems


def delete(session_dir: Path) -> str | None:
    """Safely delete a backup session: remove files/ BEFORE manifest.json so locked files
    never turn multi-GB backups into invisible orphans. Returns None on success or an error message."""
    session_dir = Path(session_dir)
    if not session_dir.exists():
        return None
    files_dir = session_dir / "files"
    if files_dir.exists():
        try:
            for item in list(files_dir.iterdir()):
                if item.is_dir():
                    _retry_win(shutil.rmtree, item)
                else:
                    _retry_win(item.unlink)
            _retry_win(files_dir.rmdir)
        except OSError as exc:
            return f"Could not delete backup files in {session_dir.name}: {exc}"
    try:
        for item in list(session_dir.iterdir()):
            if item.is_dir():
                _retry_win(shutil.rmtree, item)
            else:
                _retry_win(item.unlink)
        _retry_win(session_dir.rmdir)
    except OSError as exc:
        return f"Could not remove session folder {session_dir.name}: {exc}"
    return None
