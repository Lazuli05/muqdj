"""Background work. Every lookup, write, undo, and backup cleanup runs off the UI
thread; plans and results are handed back through signals without mutating UI objects
from worker threads."""

from __future__ import annotations

import threading
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from . import journal as jn
from . import lookup, plan, tags

FOLDERS_AT_ONCE = 4


class Job(QThread):
    log = Signal(str)
    status = Signal(str)
    progress = Signal(int, int)
    item = Signal(object)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cancel = threading.Event()
        self.was_cancelled = False
        self.had_error = False

    def run(self):
        try:
            self.work()
            if self.cancel.is_set():
                self.was_cancelled = True
        except lookup.Cancelled:
            self.was_cancelled = True
            self.log.emit("Stopped.")
        except Exception as exc:
            self.had_error = True
            self.log.emit(traceback.format_exc())
            self.failed.emit(str(exc))

    def work(self):
        raise NotImplementedError


class ScanJob(Job):
    def __init__(self, paths, opts: plan.Options, parent=None):
        super().__init__(parent)
        self.paths = [Path(p) for p in paths]
        self.opts = opts

    def work(self):
        groups = plan.collect(self.paths)
        total = sum(len(v) for v in groups.values())
        if not total:
            self.log.emit(f"No supported audio files ({tags.format_list()}) found there.")
            return
        self.log.emit(f"Found {total} songs in {len(groups)} folders.")
        misses = lookup.LyricsMisses(jn.default_root().parent / "lyrics_not_found.json")
        shared_covers = lookup.Covers(lookup.Net(cancel=self.cancel))
        done = [0]
        lock = threading.Lock()
        self.progress.emit(0, total)

        def one(folder, files):
            if self.cancel.is_set():
                return None
            net = lookup.Net(cancel=self.cancel)
            return plan.plan_folder(
                net, folder, files, self.opts, self.log.emit,
                lambda m: self.status.emit(f"[{done[0]}/{total}] {m}"),
                misses=misses,
                covers=shared_covers,
            )

        try:
            with ThreadPoolExecutor(FOLDERS_AT_ONCE) as pool:
                futures = {pool.submit(one, folder, files): len(files) for folder, files in groups.items()}
                for fut in as_completed(futures):
                    try:
                        fp = fut.result()
                    except lookup.Cancelled:
                        fp = None
                    with lock:
                        done[0] += futures[fut]
                        cur_done = done[0]
                    self.progress.emit(cur_done, total)
                    if fp is not None:
                        self.item.emit(fp)
                    if self.cancel.is_set():
                        for f in futures:
                            f.cancel()
        finally:
            misses.save()


class ResearchJob(Job):
    """Computes Fix Match results off-thread without mutating UI-bound TrackPlan objects."""

    def __init__(self, fp: plan.FolderPlan, idx: int, title: str, artist: str, album: str,
                 opts: plan.Options, replace_lyrics: bool = False, parent=None):
        super().__init__(parent)
        self.fp = fp
        self.idx = idx
        # Snapshot read-only inputs on the GUI thread
        t = fp.tracks[idx]
        self.track_file = tags.TrackFile(
            path=t.file.path,
            duration=t.file.duration,
            tags=dict(t.file.tags),
            has_cover=t.file.has_cover,
            lyrics=t.file.lyrics,
            lrc=t.file.lrc,
            lrc_synced=t.file.lrc_synced,
        )
        self.folder = fp.folder
        self.title = title
        self.artist = artist
        self.album = album
        self.opts = opts
        self.replace_lyrics = replace_lyrics

    def work(self):
        self.status.emit(f"Searching for {self.title or self.artist}…")
        net = lookup.Net(cancel=self.cancel)
        data, summary = plan.compute_research(
            net, self.track_file, self.folder, self.title, self.artist, self.album,
            self.opts, replace_lyrics=self.replace_lyrics,
        )
        self.log.emit(f"Fix match → {summary}" + (f"  ({'; '.join(net.errors)})" if net.errors else ""))
        self.item.emit((self.fp, self.idx, data, summary))


class ApplyJob(Job):
    def __init__(self, plans: list[plan.FolderPlan], opts: plan.Options, root=None, parent=None):
        super().__init__(parent)
        self.plans = list(plans)
        self.opts = opts
        self.root = root

    def _estimate_backup_bytes(self) -> int:
        total = 0
        for fp in self.plans:
            for t in fp.tracks:
                if not t.has_work():
                    continue
                if t.changes() or (t.use_cover and t.cover) or (t.use_lyrics and self.opts.embed_lyrics):
                    try:
                        total += t.file.path.stat().st_size
                    except OSError:
                        pass
                if t.use_lyrics and t.lyrics and t.file.lrc and t.file.lrc.exists():
                    try:
                        total += t.file.lrc.stat().st_size
                    except OSError:
                        pass
        return total

    def work(self):
        needed = self._estimate_backup_bytes()
        jn.check_disk_space(self.root, needed)
        label = ", ".join(fp.folder.name for fp in self.plans[:3]) + (" …" if len(self.plans) > 3 else "")
        journal = jn.Journal(self.root, label=label)
        total = sum(sum(t.has_work() for t in fp.tracks) for fp in self.plans) or 1
        done = 0
        for fp in self.plans:
            if self.cancel.is_set():
                self.log.emit("Stopped before the next folder.")
                break
            old_folder = fp.folder
            old_paths = [t.file.path for t in fp.tracks]
            results = plan.apply(fp, self.opts, journal, self.log.emit, self.status.emit, self.cancel)
            done += sum(1 for i, _, _ in results if i >= 0)
            self.progress.emit(done, total)

            fresh: dict[int, tags.TrackFile] = {}
            new_folder: Path | None = None
            path_pairs: list[tuple[str, str]] = []
            handled_indices: set[int] = set()

            for i, res, new_path in results:
                if i < 0 and new_path is not None:
                    new_folder = new_path
                    continue
                if i >= 0 and new_path is not None and not res.startswith("Failed"):
                    handled_indices.add(i)
                    path_pairs.append((str(old_paths[i]), str(new_path)))
                    try:
                        fresh[i] = tags.read(new_path)
                    except Exception:
                        pass

            # Include untouched/unchecked tracks whose parent folder moved
            if new_folder is not None:
                for idx, old_p in enumerate(old_paths):
                    if idx not in handled_indices and old_p.parent == old_folder:
                        moved_p = new_folder / old_p.name
                        path_pairs.append((str(old_p), str(moved_p)))
                        try:
                            fresh[idx] = tags.read(moved_p)
                        except Exception:
                            pass

            self.item.emit((fp, results, fresh, path_pairs))
        if journal.entries:
            self.log.emit(f"Backups saved in {journal.dir}")


class UndoJob(Job):
    """Run journal.undo() off the UI thread with progress updates."""

    def __init__(self, session_dir: Path, parent=None):
        super().__init__(parent)
        self.session_dir = Path(session_dir)

    def work(self):
        self.status.emit(f"Undoing {self.session_dir.name}…")
        pairs = jn.undo_path_pairs(self.session_dir)
        problems = jn.undo(self.session_dir, progress=lambda d, t: self.progress.emit(d, t))
        if problems:
            for p in problems:
                self.log.emit(f"✗ Undo: {p}")
        else:
            self.log.emit(f"Undid session {self.session_dir.name}.")
        self.item.emit((self.session_dir, problems, pairs))


class DeleteSessionJob(Job):
    """Delete one backup session off the UI thread, failing cleanly if files are locked."""

    def __init__(self, session_dir: Path, parent=None):
        super().__init__(parent)
        self.session_dir = Path(session_dir)

    def work(self):
        self.status.emit(f"Deleting backups for {self.session_dir.name}…")
        err = jn.delete(self.session_dir)
        if err:
            self.log.emit(f"✗ {err}")
        else:
            self.log.emit(f"Deleted backup session {self.session_dir.name}.")
        self.item.emit((self.session_dir, err))


class PruneUndoneJob(Job):
    """Delete all already-undone backup sessions off the UI thread."""

    def __init__(self, root: Path | None = None, parent=None):
        super().__init__(parent)
        self.root = root

    def work(self):
        undone = [s for s in jn.sessions(self.root) if s.undone]
        total = max(len(undone), 1)
        deleted = 0
        errors: list[str] = []
        for idx, s in enumerate(undone, 1):
            if self.cancel.is_set():
                break
            self.status.emit(f"Pruning {s.dir.name} ({idx}/{len(undone)})…")
            err = jn.delete(s.dir)
            if err:
                errors.append(err)
                self.log.emit(f"✗ {err}")
            else:
                deleted += 1
            self.progress.emit(idx, total)
        self.item.emit((deleted, errors))
