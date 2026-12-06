from __future__ import annotations

import sys

from PySide6.QtCore import QSettings, QSize, Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QMainWindow, QPlainTextEdit, QProgressBar,
                               QPushButton, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from .. import __version__
from ..player_app import theme
from ..player_app.widgets import label
from . import jobs, plan, style
from .pages.history import HistoryPage
from .pages.load import LoadPage
from .pages.review import ReviewPage
from .style import Blob, Toast


PAGES = (("LOAD", "folder"), ("REVIEW", "tag"), ("UNDO", "undo"))


class TaggerPanel(QWidget):
    """The whole tagger: load, review and undo pages, the status bar and the jobs.
    The standalone app puts its page tabs in a sidebar; the player shows them as a
    segmented header instead (``header=True``)."""

    page_changed = Signal(int)

    def __init__(self, settings: QSettings | None = None, backup_root=None, header: bool = False):
        super().__init__()
        self.settings = settings or QSettings("muqdj", "tagger")
        self.job: jobs.Job | None = None
        self.setAcceptDrops(True)
        self.setStyleSheet(style.EXTRA)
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
        if header:
            for i, (name, _) in enumerate(PAGES):
                b = QPushButton(name)
                b.setObjectName("Seg")
                b.setCheckable(True)
                b.setCursor(Qt.PointingHandCursor)
                if i == 0:
                    b.setStyleSheet("border-top-left-radius: 15px; border-bottom-left-radius: 15px;")
                if i == len(PAGES) - 1:
                    b.setStyleSheet("border-top-right-radius: 15px; border-bottom-right-radius: 15px;")
                self.seg.addButton(b, i)
                sb.addWidget(b)
            self.seg.button(0).setChecked(True)
            self.seg.idClicked.connect(self.go)
        body.addWidget(self.stack, 1)
        self.log = QPlainTextEdit(self)
        self.log.setObjectName("Log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(3000)
        self.log.hide()

        bar = QFrame()
        bar.setObjectName("MiniBar")
        bar.setFixedHeight(62)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(22, 8, 22, 8)
        bl.setSpacing(14)
        if header:
            bl.addWidget(seg_box)
        self.status = label("Ready", "Lcd")
        self.status.setMinimumWidth(200)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        self.progress.setRange(0, 1)
        self.stop = Blob("stop", 38, tip="Stop after the current song")
        self.stop.setEnabled(False)
        self.log_btn = Blob("playlists", 38, checkable=True, tip="Show the log")
        bl.addWidget(self.status, 2)
        bl.addWidget(self.progress, 3)
        bl.addWidget(self.stop)
        bl.addWidget(self.log_btn)
        body.addWidget(bar)
        self.toast = Toast(self)

        self.load.paths.connect(self.scan)
        self.load.options_changed.connect(self._options_changed)
        self.review.apply_requested.connect(self.apply)
        self.review.research_requested.connect(self.research)
        self.history.undone.connect(self._undone)
        self.stop.clicked.connect(self._stop)
        self.log_btn.toggled.connect(self._toggle_log)

    def _toggle_log(self, on: bool):
        self.log.setVisible(on)
        self._place_log()

    def _place_log(self):
        r = self.rect()
        self.log.setGeometry(26, r.height() - 62 - 230, r.width() - 52, 220)
        self.log.raise_()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_log()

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
        from pathlib import Path

        paths = [Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.scan(paths)

    def say(self, text: str):
        self.log.appendPlainText(text)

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
        job.finished.connect(lambda: self._finished(on_done))
        self.status.setText(text)
        self.progress.setRange(0, 0)
        self.stop.setEnabled(True)
        self.review.set_busy(True)
        job.start()
        return True

    def _finished(self, on_done):
        self.stop.setEnabled(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self.review.set_busy(False)
        on_done()
        self.job.deleteLater()
        self.job = None

    def _stop(self):
        if self.job is not None:
            self.job.cancel.set()
            self.status.setText("Stopping…")

    def scan(self, paths):
        self.say("Scanning: " + ", ".join(str(p) for p in paths))
        if self._start(jobs.ScanJob(paths, self.load.options(), self), "Scanning…", self._planned, self._scanned):
            self.go(1)

    def _planned(self, fp: plan.FolderPlan):
        self.review.add(fp)

    def _scanned(self):
        n = len(self.review.plans)
        self.status.setText(f"{n} folders ready for review" if n else "Nothing found")

    def research(self, fp, idx, title, artist, album):
        self._start(jobs.ResearchJob(fp, idx, title, artist, album, self.load.options(), self), "Searching…",
                    lambda item: self.review.refresh(item[0]), lambda: self.status.setText("Search finished: check the preview"))

    def apply(self, plans):
        for fp in plans:
            fp.status = "applying"
        self._start(jobs.ApplyJob(plans, self.load.options(), self.history.root, self), "Writing tags…", self._applied, self._apply_done)

    def _applied(self, item):
        fp, results, fresh = item
        failed = 0
        for i, result, new_path in results:
            if i < 0:
                fp.folder = new_path
                continue
            t = fp.tracks[i]
            t.result = result
            failed += result.startswith("Failed")
            if i in fresh:
                t.file = fresh[i]
            elif new_path is not None:
                t.file.path = new_path
        fp.status = "applied"
        if failed:
            fp.note = f"{failed} songs failed and were put back as they were. See the log."
        self.review.refresh(fp)

    def _apply_done(self):
        for fp in self.review.plans:
            if fp.status == "applying":
                fp.status = "ready"
                self.review.refresh(fp)
        self.history.reload()
        self.status.setText("Applied. Every change can be undone from the Undo page.")
        self.toast.show_text("Applied · undo any time from the Undo page")

    def _undone(self, msg: str):
        self.toast.show_text(msg)
        self.say(msg)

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
        self.panel = TaggerPanel(settings, backup_root)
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

    def showEvent(self, e):
        super().showEvent(e)
        if sys.platform == "win32":
            from ..qtutil import dark_title_bar

            dark_title_bar(int(self.winId()))
