from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from . import theme
from .pages.database import DatabasePage
from .pages.encode import EncodePage
from .pages.library import LibraryPage
from .pages.search import SearchPage
from .state import AppState
from .taskbar import (
    TBPF_ERROR,
    TBPF_INDETERMINATE,
    TBPF_NOPROGRESS,
    TBPF_NORMAL,
    TBPF_PAUSED,
    TaskbarProgress,
)
from .widgets import AudioPreviewBar, Pill, Toast, label


class MainWindow(QMainWindow):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.setWindowTitle("MuQ DJ · Encoder")
        self.resize(1320, 860)
        self.setMinimumSize(900, 640)
        self.setAcceptDrops(True)

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        main = QHBoxLayout()
        main.setSpacing(0)
        outer.addLayout(main, 1)

        # Sidebar matching Player app geometry (84x74 tabs, 26px icons, 10px spacing)
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(120)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(12, 20, 12, 16)
        sl.setSpacing(10)

        logo = label()
        logo.setPixmap(theme.icon_pixmap("encode", theme.AQUA, 40))
        logo.setAlignment(Qt.AlignCenter)
        sl.addWidget(logo)
        for text, name in (("MUQ·DJ", "Brand"), (f"ENCODER {__version__}", "BrandSub")):
            b = label(text, name)
            b.setAlignment(Qt.AlignCenter)
            sl.addWidget(b)
        sl.addSpacing(18)

        self.stack = QStackedWidget()
        self.nav = QButtonGroup(self)

        self.encode_page = EncodePage(state)
        self.library_page = LibraryPage(state)
        self.search_page = SearchPage(state)
        self.database_page = DatabasePage(state)

        pages = [
            ("ENCODE", "encode", self.encode_page),
            ("LIBRARY", "library", self.library_page),
            ("SEARCH", "search", self.search_page),
            ("DATABASE", "database", self.database_page),
        ]
        for i, (name, ic, page) in enumerate(pages):
            b = QToolButton()
            b.setObjectName("SideTab")
            b.setText(name)
            b.setIcon(theme.nav_icon(ic))
            b.setIconSize(QSize(26, 26))
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(84, 74)
            self.nav.addButton(b, i)
            sl.addWidget(b, 0, Qt.AlignHCenter)
            self.stack.addWidget(page)
        self.nav.idClicked.connect(self.go)
        self.nav.button(0).setChecked(True)
        sl.addStretch(1)

        db_hdr = label("DATABASE", "StatLabel")
        db_hdr.setAlignment(Qt.AlignCenter)
        sl.addWidget(db_hdr)
        self.db_name = label("None", "Faint", wrap=True)
        self.db_name.setAlignment(Qt.AlignCenter)
        sl.addWidget(self.db_name)
        sl.addSpacing(6)

        m_hdr = label("MODEL", "StatLabel")
        m_hdr.setAlignment(Qt.AlignCenter)
        sl.addWidget(m_hdr)
        self.model_pill = Pill("OFF")
        self.model_pill.setAlignment(Qt.AlignCenter)
        self.model_pill.setFixedWidth(80)
        sl.addWidget(self.model_pill, 0, Qt.AlignHCenter)

        # Right column: page stack + shared audio preview strip
        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.stack, 1)

        self.preview_bar = AudioPreviewBar()
        self.preview_bar.error_message.connect(state.toast.emit)
        self.preview_bar.hide()
        cl.addWidget(self.preview_bar)

        main.addWidget(side)
        main.addWidget(content, 1)

        # Aqua-gloss Toast overlay
        self.toast = Toast(root)
        self.taskbar = TaskbarProgress(self)

        # Connect signals
        state.toast.connect(self.toast.show_text)
        state.db_changed.connect(self._on_db_changed)
        state.models.status.connect(self._model)
        state.progress.connect(self._on_progress)
        state.job_running.connect(self._on_job_running)
        state.preview_requested.connect(self._on_preview_requested)
        state.find_similar_requested.connect(self._on_find_similar)
        state.retry_requested.connect(self._on_retry_requested)
        self.encode_page.pause_btn.toggled.connect(self._on_pause_toggled)

        # Restore saved window geometry
        geo = state.settings_store.value("window_geometry")
        if isinstance(geo, (QByteArray, bytes, bytearray)):
            self.restoreGeometry(QByteArray(geo))

        self._on_db_changed()
        self._model(state.models.state, state.models.detail)

    def go(self, index: int):
        btn = self.nav.button(index)
        if btn is not None:
            btn.setChecked(True)
        self.stack.setCurrentIndex(index)
        # Show the shared Audio Preview Bar on Library (1) and Search (2), or whenever actively playing
        show_bar = index in (1, 2) or self.preview_bar.is_playing()
        self.preview_bar.setVisible(show_bar)

    def _on_db_changed(self):
        if self.state.db is not None:
            name = self.state.db.path.name
            self.db_name.setText(name)
            self.db_name.setToolTip(str(self.state.db.path))
            self.setWindowTitle(f"MuQ DJ · Encoder — {name}")
        else:
            self.db_name.setText("None")
            self.db_name.setToolTip("")
            self.setWindowTitle("MuQ DJ · Encoder")

    def _model(self, st: str, detail: str):
        tone = {"ready": "ok", "loading": "busy", "error": "bad"}.get(st, "muted")
        short = {"ready": "READY", "loading": "LOADING", "error": "ERROR"}.get(st, "OFF")
        self.model_pill.set_tone(tone, short)
        self.model_pill.setToolTip(detail or "Model is not loaded")

    def _on_preview_requested(self, path: str, title: str, artist: str):
        self.preview_bar.show()
        self.preview_bar.play_file(path, title, artist)

    def _on_find_similar(self, track_id: int):
        self.go(2)
        self.search_page.search_similar_track(track_id)

    def _on_retry_requested(self, paths: list[str]):
        self.go(0)
        self.encode_page.start_retry(paths)

    # ── Windows Taskbar Progress ──────────────────────────────────────────────

    def _on_job_running(self, running: bool):
        if running:
            self.taskbar.set_state(TBPF_INDETERMINATE)
        else:
            self.taskbar.clear()

    def _on_pause_toggled(self, paused: bool):
        if self.state.job is not None:
            self.taskbar.set_state(TBPF_PAUSED if paused else TBPF_NORMAL)

    def _on_progress(self, p):
        if p.stage in ("scanning", "loading", "labeling"):
            self.taskbar.set_state(TBPF_INDETERMINATE)
        elif p.stage == "encoding":
            if self.encode_page.pause_btn.isChecked():
                self.taskbar.set_state(TBPF_PAUSED)
            else:
                self.taskbar.set_state(TBPF_NORMAL)
            self.taskbar.set_value(p.done + p.failed, max(1, p.total))
        elif p.stage == "error":
            self.taskbar.set_state(TBPF_ERROR)
        elif p.stage in ("finished", "stopped"):
            self.taskbar.set_state(TBPF_NOPROGRESS)

    # ── Global .db drag-and-drop ──────────────────────────────────────────────

    def _dropped_db_path(self, mime) -> str | None:
        if not mime.hasUrls():
            return None
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            p = url.toLocalFile()
            if os.path.isfile(p) and p.lower().endswith(".db"):
                return p
        return None

    def dragEnterEvent(self, e):
        if self._dropped_db_path(e.mimeData()):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if self._dropped_db_path(e.mimeData()):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        db_path = self._dropped_db_path(e.mimeData())
        if not db_path:
            e.ignore()
            return
        e.acceptProposedAction()
        if self.state.is_busy:
            self.state.toast.emit(f"Cannot switch database: {self.state.busy_reason}.")
            return
        try:
            self.state.open_db(db_path)
            self.state.toast.emit(f"Opened {Path(db_path).name}")
        except Exception as err:
            self.state.toast.emit(f"Could not open {Path(db_path).name}: {err}")

    # ── Window lifecycle ──────────────────────────────────────────────────────

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "toast") and self.toast.isVisible():
            self.toast.reposition()

    def showEvent(self, e):
        super().showEvent(e)
        if sys.platform == "win32":
            from ..qtutil import dark_title_bar

            dark_title_bar(int(self.winId()))

    def closeEvent(self, e):
        if self.state.is_busy:
            reply = QMessageBox.question(
                self,
                "Stop active work and quit?",
                f"{self.state.busy_reason}.\n\nStop the running task and exit MuQ DJ Encoder?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                e.ignore()
                return

        self.state.settings_store.setValue("window_geometry", self.saveGeometry())
        self.preview_bar.shutdown()
        self.state.shutdown(timeout=5.0)
        self.taskbar.release()
        super().closeEvent(e)
