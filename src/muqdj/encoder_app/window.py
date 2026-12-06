from __future__ import annotations

import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QMainWindow, QStackedWidget, QToolButton, QVBoxLayout, QWidget

from .. import __version__
from . import theme
from .pages.database import DatabasePage
from .pages.encode import EncodePage
from .pages.library import LibraryPage
from .pages.search import SearchPage
from .state import AppState
from .widgets import Pill, label


class MainWindow(QMainWindow):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.setWindowTitle("MuQ DJ · Encoder")
        self.resize(1320, 860)
        self.setMinimumSize(900, 640)
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        main = QHBoxLayout()
        main.setSpacing(0)
        outer.addLayout(main, 1)

        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(112)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(10, 20, 10, 16)
        sl.setSpacing(14)
        logo = label()
        logo.setPixmap(theme.icon_pixmap("encode", theme.AQUA, 40))
        logo.setAlignment(Qt.AlignCenter)
        sl.addWidget(logo)
        for text, name in (("MUQ·DJ", "Brand"), ("ENCODER", "BrandSub")):
            b = label(text, name)
            b.setAlignment(Qt.AlignCenter)
            sl.addWidget(b)
        sl.addSpacing(18)

        self.stack = QStackedWidget()
        self.nav = QButtonGroup(self)
        pages = [("ENCODE", "encode", EncodePage), ("LIBRARY", "library", LibraryPage),
                 ("SEARCH", "search", SearchPage), ("DATABASE", "database", DatabasePage)]
        for i, (name, ic, cls) in enumerate(pages):
            b = QToolButton()
            b.setObjectName("SideTab")
            b.setText(name)
            b.setIcon(theme.nav_icon(ic))
            b.setIconSize(QSize(26, 26))
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(84, 84)
            self.nav.addButton(b, i)
            sl.addWidget(b, 0, Qt.AlignHCenter)
            self.stack.addWidget(cls(state))
        self.nav.idClicked.connect(self.stack.setCurrentIndex)
        self.nav.button(0).setChecked(True)
        sl.addStretch(1)

        for text in ("DATABASE",):
            t = label(text, "StatLabel")
            t.setAlignment(Qt.AlignCenter)
            sl.addWidget(t)
        self.db_name = label("None", "Faint", wrap=True)
        self.db_name.setAlignment(Qt.AlignCenter)
        sl.addWidget(self.db_name)
        sl.addSpacing(8)
        t = label("MODEL", "StatLabel")
        t.setAlignment(Qt.AlignCenter)
        sl.addWidget(t)
        self.model_pill = Pill("OFF")
        self.model_pill.setAlignment(Qt.AlignCenter)
        self.model_pill.setFixedWidth(76)
        sl.addWidget(self.model_pill, 0, Qt.AlignHCenter)
        main.addWidget(side)
        main.addWidget(self.stack, 1)

        state.db_changed.connect(lambda: self.db_name.setText(state.db.path.name))
        state.models.status.connect(self._model)

    def _model(self, st, detail):
        tone = {"ready": "ok", "loading": "busy", "error": "bad"}.get(st, "muted")
        short = {"ready": "READY", "loading": "LOADING", "error": "ERROR"}.get(st, "OFF")
        self.model_pill.set_tone(tone, short)
        self.model_pill.setToolTip(detail)

    def showEvent(self, e):
        super().showEvent(e)
        if sys.platform == "win32":
            from ..qtutil import dark_title_bar

            dark_title_bar(int(self.winId()))

