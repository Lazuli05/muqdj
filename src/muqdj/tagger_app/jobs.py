"""Background work. Every lookup and every write runs off the UI thread; plans
are handed back through signals, and a crash ends the job instead of leaving
the window stuck on 'busy'."""

from __future__ import annotations

import threading
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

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

    def run(self):
        try:
            self.work()
        except lookup.Cancelled:
            self.log.emit("Stopped.")
        except Exception as exc:
            self.log.emit(traceback.format_exc())
            self.failed.emit(str(exc))

    def work(self):
        raise NotImplementedError


class ScanJob(Job):
    def __init__(self, paths, opts: plan.Options, parent=None):
        super().__init__(parent)
        self.paths, self.opts = paths, opts

    def work(self):
        groups = plan.collect(self.paths)
        total = sum(len(v) for v in groups.values())
        if not total:
            self.log.emit("No MP3, FLAC or M4A files found there.")
            return
        self.log.emit(f"Found {total} songs in {len(groups)} folders.")
        misses = lookup.LyricsMisses(jn.default_root().parent / "lyrics_not_found.json")
        done = [0]
        lock = threading.Lock()
        self.progress.emit(0, total)

        def one(folder, files):
            if self.cancel.is_set():
                return None
            net = lookup.Net(cancel=self.cancel)
            return plan.plan_folder(net, folder, files, self.opts, self.log.emit,
                                    lambda m: self.status.emit(f"[{done[0]}/{total}] {m}"), misses)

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
                    self.progress.emit(done[0], total)
                    if fp is not None:
                        self.item.emit(fp)
                    if self.cancel.is_set():
                        for f in futures:
                            f.cancel()
        finally:
            misses.save()


class ResearchJob(Job):
    def __init__(self, fp, idx, title, artist, album, opts, parent=None):
        super().__init__(parent)
        self.args = (fp, idx, title, artist, album, opts)

    def work(self):
        fp, idx, title, artist, album, opts = self.args
        self.status.emit(f"Searching for {title or artist}…")
        net = lookup.Net(cancel=self.cancel)
        result = plan.research(net, fp, idx, title, artist, album, opts)
        self.log.emit(f"Fix match → {result}" + (f"  ({'; '.join(net.errors)})" if net.errors else ""))
        self.item.emit((fp, idx))


class ApplyJob(Job):
    def __init__(self, plans, opts, root=None, parent=None):
        super().__init__(parent)
        self.plans, self.opts, self.root = plans, opts, root

    def work(self):
        label = ", ".join(fp.folder.name for fp in self.plans[:3]) + (" …" if len(self.plans) > 3 else "")
        journal = jn.Journal(self.root, label=label)
        total = sum(sum(t.has_work() for t in fp.tracks) for fp in self.plans) or 1
        done = 0
        for fp in self.plans:
            if self.cancel.is_set():
                self.log.emit("Stopped before the next folder.")
                break
            results = plan.apply(fp, self.opts, journal, self.log.emit, self.status.emit, self.cancel)
            done += sum(1 for i, _, _ in results if i >= 0)
            self.progress.emit(done, total)
            fresh = {}
            for i, _, path in results:
                if i >= 0 and path is not None:
                    try:
                        fresh[i] = tags.read(path)
                    except Exception:
                        pass
            self.item.emit((fp, results, fresh))
        if journal.entries:
            self.log.emit(f"Backups saved in {journal.dir}")
