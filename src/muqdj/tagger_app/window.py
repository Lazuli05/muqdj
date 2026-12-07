from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QSettings, QSize, Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QMainWindow, QPlainTextEdit, QProgressBar,
                               QPushButton, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from .. import __version__
from ..player_app import theme
from ..player_app.widgets import label
from . import jobs, journal as jn, plan, style, tags
from .pages.history import HistoryPage
from .pages.load import LoadPage
from .pages.review import ReviewPage
from .style import Blob, Toast

PAGES = (("LOAD", "folder"), ("REVIEW", "tag"), ("UNDO", "undo"))


class TaggerPanel(QWidget):
    """The whole tagger: load, review and undo pages, status/progress bar, and background jobs.
    The standalone app puts its page tabs in a sidebar with a bottom status bar; the embedded
    Player mode (``header=True``) places the segmented tabs + status bar in a clean top header bar
    so there is never a double bottom bar."""

    page_changed = Signal(int)
    before_apply = Signal(list)   # list[str] of absolute paths about to be written/renamed/undone
    tags_applied = Signal(list)   # list[tuple[str, str]] of (old_path, new_path) after apply or undo

    def __init__(self, settings: QSettings | None = None, backup_root=None, header: bool = False, parent=None):
        super().__init__(parent)
        self._header_mode = bool(header)
        self.settings = settings or QSettings("muqdj", "tagger")
        self.job: jobs.Job | None = None
        self._pending_pairs: list[tuple[str, str]] = []
        self._apply_ok = 0
        self._apply_failed = 0

        self.setAcceptDrops(True)
        self.setStyleSheet(style.build_extra())
        self.load = LoadPage(self.settings)
        self.review = ReviewPage(self.load.options)
        self.history = HistoryPage(backup_root)
        self.stack = QStackedWidget()
        for page in (self.load, self.review, self.history):
            self.stack.addWidget(page)

        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self.seg = QButtonGroup(self)
        seg_box = QWidget()
        sb = QHBoxLayout(seg_box)
        sb.setContentsMargins(0, 0, 0, 0)
        sb.setSpacing(0)
        if self._header_mode:
            for i, (name, _) in enumerate(PAGES):
                b = QPushButton(name.title())
                b.setObjectName("Seg")
                b.setProperty("segPos", "first" if i == 0 else ("last" if i == len(PAGES) - 1 else "mid"))
                b.setCheckable(True)
                b.setCursor(Qt.PointingHandCursor)
                self.seg.addButton(b, i)
                sb.addWidget(b)
            self.seg.button(0).setChecked(True)
            self.seg.idClicked.connect(self.go)

        self.bar = QFrame()
        self.bar.setObjectName("TaggerHeader" if self._header_mode else "MiniBar")
        self.bar.setFixedHeight(58 if self._header_mode else 62)
        bl = QHBoxLayout(self.bar)
        bl.setContentsMargins(20, 8, 20, 8)
        bl.setSpacing(12)
        if self._header_mode:
            bl.addWidget(seg_box)
        self.status = label("Ready", "Lcd")
        self.status.setMinimumWidth(200)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        self.progress.setRange(0, 1)
        self.stop = Blob("stop", 36, tip="Stop after the current song")
        self.stop.setEnabled(False)
        self.log_btn = Blob("playlists", 36, checkable=True, tip="Show the log")
        bl.addWidget(self.status, 2)
        bl.addWidget(self.progress, 3)
        bl.addWidget(self.stop)
        bl.addWidget(self.log_btn)
        for w in (self.progress, self.stop):
            sp = w.sizePolicy()
            sp.setRetainSizeWhenHidden(True)
            w.setSizePolicy(sp)
            w.hide()

        # In embedded mode (header=True), place the bar at the TOP to avoid a double bottom bar with Player's MiniBar.
        if self._header_mode:
            body.addWidget(self.bar)
            body.addWidget(self.stack, 1)
        else:
            body.addWidget(self.stack, 1)
            body.addWidget(self.bar)

        self.log = QPlainTextEdit(self)
        self.log.setObjectName("Log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(3000)
        self.log.hide()
        self.toast = Toast(self)

        self.load.paths.connect(self.scan)
        self.load.options_changed.connect(self._options_changed)
        self.review.apply_requested.connect(self.apply)
        self.review.research_requested.connect(self.research)
        self.review.rescan_requested.connect(lambda fp: self.scan([fp.folder]))
        self.history.undo_requested.connect(self.undo_session)
        self.history.delete_requested.connect(self.delete_session)
        self.history.prune_requested.connect(self.prune_undone)
        self.stop.clicked.connect(self._stop)
        self.log_btn.toggled.connect(self._toggle_log)

    def _toggle_log(self, on: bool):
        self.log.setVisible(on)
        self._place_log()

    def _place_log(self):
        r = self.rect()
        h = 220
        if self._header_mode:
            y = self.bar.height() + 8
        else:
            y = max(12, r.height() - self.bar.height() - h - 10)
        self.log.setGeometry(24, y, max(200, r.width() - 48), min(h, max(100, r.height() - 80)))
        self.log.raise_()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_log()

    def refresh_theme(self):
        self.setStyleSheet(style.build_extra())
        if hasattr(self.load, "drop") and hasattr(self.load.drop, "folder_ic"):
            self.load.drop.folder_ic.setPixmap(theme.icon_pixmap("folder", theme.active_theme().accent, 46))
        self.load._changed()
        self.update()

    def go(self, i: int):
        if self.seg.button(i):
            self.seg.button(i).setChecked(True)
        self.stack.setCurrentIndex(i)
        if i == 2:
            self.history.reload()
        self.page_changed.emit(i)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.scan(paths)

    def say(self, text: str):
        self.log.appendPlainText(text)

    def shutdown(self):
        """Cancel any running background QThread job cleanly and wait for it to finish."""
        job = self.job
        if job is not None and job.isRunning():
            job.cancel.set()
            job.wait(5000)
            if job.isRunning():
                job.terminate()
                job.wait(1000)

    def _set_busy(self, busy: bool):
        self.stop.setEnabled(busy)
        self.stop.setVisible(busy)
        self.progress.setVisible(busy)
        self.review.set_busy(busy)
        self.history.set_busy(busy)

    def _start(self, job: jobs.Job, text: str, on_item, on_done):
        if self.job is not None and self.job.isRunning():
            self.toast.show_text("Busy: wait for the current job, or press stop")
            return False
        self.job = job
        job.log.connect(self.say)
        job.status.connect(self.status.setText)
        job.progress.connect(lambda d, t: (self.progress.setRange(0, max(t, 1)), self.progress.setValue(d)))
        job.item.connect(on_item)
        job.failed.connect(lambda msg: (self.toast.show_text(f"Something went wrong: {msg}"), self.log_btn.setChecked(True)))
        job.finished.connect(lambda j=job: self._finished(j, on_done))
        self.status.setText(text)
        self.progress.setRange(0, 0)
        self._set_busy(True)
        job.start()
        return True

    def _finished(self, job: jobs.Job, on_done):
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self._set_busy(False)
        try:
            on_done(job)
        finally:
            if self.job is job:
                self.job = None
            job.deleteLater()

    def _stop(self):
        if self.job is not None:
            self.job.cancel.set()
            self.status.setText("Stopping…")

    def scan(self, paths):
        norm_paths = [Path(p) for p in paths]
        if not norm_paths:
            return
        self.say("Scanning: " + ", ".join(str(p) for p in norm_paths))
        if self._start(jobs.ScanJob(norm_paths, self.load.options(), self), "Scanning…", self._planned, self._scanned):
            self.go(1)

    def _planned(self, fp: plan.FolderPlan):
        self.review.add(fp)

    def _scanned(self, job: jobs.Job):
        n = len(self.review.plans)
        if job.had_error:
            self.status.setText("Scan failed — see the log")
        elif job.was_cancelled:
            self.status.setText(f"Scan stopped · {n} folders ready for review")
        else:
            self.status.setText(f"{n} folders ready for review" if n else "Nothing found")

    def research(self, fp, idx, title, artist, album):
        self._start(
            jobs.ResearchJob(fp, idx, title, artist, album, self.load.options(), parent=self),
            "Searching…",
            self._on_research_done,
            self._research_finished,
        )

    def _on_research_done(self, item):
        fp, idx, data, _summary = item
        if fp in self.review.plans and 0 <= idx < len(fp.tracks):
            plan.apply_research_result(fp, idx, data, self.load.options())
            self.review.refresh(fp)

    def _research_finished(self, job: jobs.Job):
        if job.had_error:
            self.status.setText("Search failed — see the log")
        elif job.was_cancelled:
            self.status.setText("Search stopped")
        else:
            self.status.setText("Search finished: check the preview")

    def _paths_about_to_change(self, plans: list[plan.FolderPlan], opts: plan.Options) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for fp in plans:
            folder_moves = opts.rename_folder and fp.single_album and fp.new_folder and fp.new_folder != fp.folder.name
            for t in fp.tracks:
                if t.has_work() or folder_moves:
                    p = str(t.file.path)
                    k = os.path.normcase(p)
                    if k not in seen:
                        seen.add(k)
                        out.append(p)
        return out

    def apply(self, plans: list[plan.FolderPlan]):
        opts = self.load.options()
        targets = self._paths_about_to_change(plans, opts)
        if targets:
            self.before_apply.emit(targets)
        self._pending_pairs = []
        self._apply_ok = 0
        self._apply_failed = 0
        for fp in plans:
            fp.status = "applying"
        if not self._start(
            jobs.ApplyJob(plans, opts, self.history.root, self),
            "Writing tags…",
            self._applied,
            self._apply_done,
        ):
            for fp in plans:
                if fp.status == "applying":
                    fp.status = "ready"

    def _applied(self, item):
        fp, results, fresh, path_pairs = item
        old_folder = fp.folder
        new_folder: Path | None = None
        failed = 0
        succeeded = 0
        for i, result, new_path in results:
            if i < 0:
                if new_path is not None:
                    new_folder = new_path
                    fp.folder = new_path
                continue
            t = fp.tracks[i]
            t.result = result
            if result.startswith("Failed"):
                failed += 1
            else:
                succeeded += 1
            if i in fresh:
                t.file = fresh[i]
            elif new_path is not None:
                t.file.path = new_path

        # Update paths for ALL tracks in fp.tracks (including untouched/unchecked ones) when folder renamed
        if new_folder is not None:
            for idx, t in enumerate(fp.tracks):
                if idx in fresh:
                    t.file = fresh[idx]
                elif t.file.path.parent == old_folder:
                    t.file.path = new_folder / t.file.path.name
                    if t.file.lrc and t.file.lrc.parent == old_folder:
                        t.file.lrc = new_folder / t.file.lrc.name

        self._apply_ok += succeeded + (1 if new_folder is not None else 0)
        self._apply_failed += failed
        self._pending_pairs.extend(path_pairs)
        if path_pairs:
            self.review.invalidate_cover_cache([p for pair in path_pairs for p in pair])

        fp.status = "applied" if (succeeded > 0 or new_folder is not None or failed == 0) else "ready"
        if failed:
            fp.note = f"{failed} songs failed and were put back as they were. See the log."
        self.review.refresh(fp)

    def _apply_done(self, job: jobs.Job):
        for fp in self.review.plans:
            if fp.status == "applying":
                fp.status = "ready"
                self.review.refresh(fp)
        self.history.reload()
        pairs = list(self._pending_pairs)
        self._pending_pairs.clear()
        if pairs:
            self.tags_applied.emit(pairs)
        if job.had_error:
            self.status.setText("Apply failed — see the log")
        elif job.was_cancelled:
            self.status.setText("Stopped. Completed folders can be undone from Undo.")
            self.toast.show_text("Stopped · completed changes can be undone")
        elif self._apply_failed and self._apply_ok == 0:
            self.status.setText("Apply failed — files were restored. See the log.")
            self.toast.show_text("Apply failed — see the log")
        elif self._apply_failed:
            self.status.setText(f"Finished with {self._apply_failed} failure(s) — see the log.")
            self.toast.show_text(f"Applied with {self._apply_failed} failure(s)")
        else:
            self.status.setText("Applied. Every change can be undone from the Undo page.")
            self.toast.show_text("Applied · undo any time from the Undo page")

    # --- Async Undo / Forget / Prune ---
    def undo_session(self, session: jn.Session):
        paths = jn.affected_paths(session.dir)
        if paths:
            self.before_apply.emit(paths)
        self._undo_result = None
        self._start(
            jobs.UndoJob(session.dir, self),
            f"Undoing {session.label or session.dir.name}…",
            self._on_undo_item,
            self._on_undo_done,
        )

    def _on_undo_item(self, item):
        self._undo_result = item

    def _sync_review_after_undo(self, pairs: list[tuple[str, str]]):
        """Sync open ReviewPage plans if an undo reverted files or folders currently loaded."""
        if not pairs or not self.review.plans:
            return
        pair_map = {os.path.normcase(old): Path(new) for old, new in pairs}
        touched_paths = [p for pair in pairs for p in pair]
        self.review.invalidate_cover_cache(touched_paths)
        for fp in self.review.plans:
            changed = False
            for t in fp.tracks:
                k = os.path.normcase(str(t.file.path))
                if k in pair_map:
                    reverted = pair_map[k]
                    if reverted.exists():
                        try:
                            t.file = tags.read(reverted)
                        except Exception:
                            t.file.path = reverted
                    else:
                        t.file.path = reverted
                    t.result = ""
                    changed = True
            if changed:
                if fp.tracks:
                    fp.folder = fp.tracks[0].file.path.parent
                fp.status = "ready"
                fp.note = "Reverted by Undo"
                plan.summarise(fp)
                plan.rename_preview(fp, self.load.options())
                self.review.refresh(fp)

    def _on_undo_done(self, job: jobs.Job):
        self.history.reload()
        res = getattr(self, "_undo_result", None)
        self._undo_result = None
        if job.had_error or res is None:
            self.status.setText("Undo failed — see the log")
            return
        _sdir, problems, pairs = res
        if pairs:
            self._sync_review_after_undo(pairs)
            self.tags_applied.emit(pairs)
        msg = "Undone" if not problems else f"Partial undo: {len(problems)} problem(s) — fix locks & click Retry Undo"
        self.status.setText(msg)
        self.toast.show_text(msg)
        self.history.undone.emit(msg)

    def delete_session(self, session: jn.Session):
        self._delete_err = None
        self._start(
            jobs.DeleteSessionJob(session.dir, self),
            f"Deleting backups…",
            self._on_delete_item,
            self._on_delete_done,
        )

    def _on_delete_item(self, item):
        _sdir, err = item
        self._delete_err = err

    def _on_delete_done(self, job: jobs.Job):
        self.history.reload()
        err = getattr(self, "_delete_err", None)
        self._delete_err = None
        if job.had_error or err:
            msg = err or "Delete failed — see the log"
            self.status.setText(msg)
            self.toast.show_text("Could not delete locked backup files")
        else:
            self.status.setText("Backup session deleted")
            self.toast.show_text("Backup session deleted")

    def prune_undone(self):
        self._prune_result = (0, [])
        self._start(
            jobs.PruneUndoneJob(self.history.root, self),
            "Pruning undone sessions…",
            self._on_prune_item,
            self._on_prune_done,
        )

    def _on_prune_item(self, item):
        self._prune_result = item

    def _on_prune_done(self, job: jobs.Job):
        self.history.reload()
        deleted, errors = getattr(self, "_prune_result", (0, []))
        if errors:
            self.status.setText(f"Pruned {deleted} session(s) with {len(errors)} error(s)")
            self.toast.show_text(f"Pruned {deleted} ({len(errors)} locked)")
        else:
            self.status.setText(f"Pruned {deleted} undone session(s)")
            self.toast.show_text(f"Pruned {deleted} undone session(s)")

    def _options_changed(self):
        opts = self.load.options()
        for fp in self.review.plans:
            if fp.status == "ready":
                plan.rename_preview(fp, opts)
                self.review.refresh(fp)


class MainWindow(QMainWindow):
    """The standalone tagger app: a sidebar with the page tabs, and the panel."""

    def __init__(self, settings: QSettings | None = None, backup_root=None):
        super().__init__()
        self.setWindowTitle("MuQ DJ · Tagger")
        self.resize(1440, 900)
        self.setMinimumSize(1000, 700)
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(112)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(14, 20, 14, 16)
        sl.setSpacing(14)
        logo = label()
        logo.setPixmap(theme.icon_pixmap("tag", theme.AQUA, 40))
        logo.setAlignment(Qt.AlignCenter)
        sl.addWidget(logo)
        for text, name in (("MUQ·DJ", "Brand"), (f"TAGGER {__version__}", "BrandSub")):
            b = label(text, name)
            b.setAlignment(Qt.AlignCenter)
            sl.addWidget(b)
        sl.addSpacing(18)
        self.panel = TaggerPanel(settings, backup_root, header=False)
        self.tabs = QButtonGroup(self)
        for i, (name, ic) in enumerate(PAGES):
            b = QToolButton()
            b.setObjectName("SideTab")
            b.setText(name)
            b.setIcon(theme.icon(ic, theme.MUTED, "#03202c", 26))
            b.setIconSize(QSize(26, 26))
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(84, 84)
            self.tabs.addButton(b, i)
            sl.addWidget(b, 0, Qt.AlignHCenter)
        self.tabs.button(0).setChecked(True)
        self.tabs.idClicked.connect(self.panel.go)
        self.panel.page_changed.connect(lambda i: self.tabs.button(i).setChecked(True))
        sl.addStretch(1)
        outer.addWidget(side)
        outer.addWidget(self.panel, 1)

    def scan(self, paths):
        self.panel.scan(paths)

    def closeEvent(self, e):
        self.panel.shutdown()
        super().closeEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        if sys.platform == "win32":
            from ..qtutil import dark_title_bar

            dark_title_bar(int(self.winId()))


TaggerWindow = MainWindow
