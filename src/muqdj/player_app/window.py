from __future__ import annotations

import sys

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from .. import __version__
from . import theme
from ..tagger_app.window import TaggerPanel
from .pages.albums import AlbumsPage
from .pages.encoder import EncoderPage
from .pages.map import MapPage
from .pages.nowplaying import NowPlayingPage, Transport
from .pages.playlists import PlaylistsPage
from .state import PlayerState
from .taskbar import ThumbBar
from .tracks import fmt_time
from .widgets import SeekBar, label


class MiniBar(QFrame):
    def __init__(self, state: PlayerState, go_player):
        super().__init__()
        self.setObjectName("MiniBar")
        self.setFixedHeight(76)
        self.state = state
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 8, 22, 8)
        lay.setSpacing(14)
        self.thumb = QToolButton()
        self.thumb.setFixedSize(56, 56)
        self.thumb.setIconSize(QSize(52, 52))
        self.thumb.setCursor(Qt.PointingHandCursor)
        self.thumb.setStyleSheet("QToolButton { border: 1px solid #4a5462; border-radius: 8px; background: #0b0e12; }")
        self.thumb.setToolTip("Open the player")
        self.thumb.clicked.connect(go_player)
        lay.addWidget(self.thumb)
        info = QVBoxLayout()
        info.setSpacing(0)
        self.title = label("Nothing playing")
        self.title.setStyleSheet("font-weight: 700; font-size: 13px;")
        self.artist = label("Press DJ to let the music pick itself", "Faint")
        info.addWidget(self.title)
        info.addWidget(self.artist)
        box = self.info_box = QWidget()
        box.setLayout(info)
        box.setFixedWidth(280)
        lay.addWidget(box)
        lay.addWidget(Transport(state, big=False))
        self.pos = label("0:00", "Faint")
        self.seek = SeekBar()
        self.dur = label("0:00", "Faint")
        lay.addWidget(self.pos)
        lay.addWidget(self.seek, 1)
        lay.addWidget(self.dur)
        m = state.media
        m.positionChanged.connect(lambda ms: (not self.seek.isSliderDown() and self.seek.setValue(ms),
                                              self.pos.setText(fmt_time(ms / 1000))))
        m.durationChanged.connect(lambda d: (self.seek.setRange(0, d), self.dur.setText(fmt_time(d / 1000))))
        self.seek.seeked.connect(m.setPosition)
        state.track_changed.connect(self._track)
        state.covers.ready.connect(lambda *_: self._thumb())

    def set_compact(self, compact: bool):
        self.info_box.setFixedWidth(170 if compact else 280)
        self.pos.setVisible(not compact)
        self.dur.setVisible(not compact)
        if self.state.current() is not None:
            self._track(self.state.current())

    def _track(self, tid):
        t = self.state.tracks[tid]
        self.title.setText(self.title.fontMetrics().elidedText(t.title, Qt.ElideRight, self.info_box.width() - 10))
        self.artist.setText(t.artist)
        self._thumb()

    def _thumb(self):
        from PySide6.QtGui import QIcon, QPixmap

        a = self.state.album_of.get(self.state.current())
        img = self.state.covers.get(a, 300) if a else None
        if img is not None and not img.isNull():
            self.thumb.setIcon(QIcon(QPixmap.fromImage(img)))


class Toast(QLabel):
    def __init__(self, parent):
        super().__init__(parent)
        self.setStyleSheet(f"background: {theme.AQUA_GLOSS}; color: #03202c; border: 1px solid #8fe9ff;"
                           "border-radius: 16px; padding: 8px 20px; font-weight: 800; letter-spacing: 0.5px;")
        self.effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.effect)
        self.hide()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def show_text(self, text: str):
        self.setText(text)
        self.adjustSize()
        p = self.parentWidget()
        self.move((p.width() - self.width()) // 2, p.height() - self.height() - 100)
        self.raise_()
        self.show()
        self.timer.start(2600)


class MainWindow(QMainWindow):
    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.setWindowTitle("MuQ DJ · Player")
        self.resize(1440, 900)
        self.setMinimumSize(700, 720)
        self.compact: bool | None = None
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
        sl.setContentsMargins(14, 20, 14, 16)
        sl.setSpacing(10)
        logo = label()
        logo.setPixmap(theme.icon_pixmap("dj", theme.AQUA, 40))
        logo.setAlignment(Qt.AlignCenter)
        sl.addWidget(logo)
        b1 = label("MUQ·DJ", "Brand")
        b1.setAlignment(Qt.AlignCenter)
        b2 = label(f"PLAYER {__version__}", "BrandSub")
        b2.setAlignment(Qt.AlignCenter)
        sl.addWidget(b1)
        sl.addWidget(b2)
        sl.addSpacing(18)

        self.stack = QStackedWidget()
        self.tabs = QButtonGroup(self)
        self.albums = AlbumsPage(state)
        self.playlists = PlaylistsPage(state)
        self.map = MapPage(state)
        self.player = NowPlayingPage(state)
        self.tagger = TaggerPanel(header=True)
        self.encoder = EncoderPage(state)
        tabs = [("PLAYER", "player", self.player), ("ALBUMS", "albums", self.albums),
                ("PLAYLISTS", "playlists", self.playlists), ("MAP", "map", self.map),
                ("TAGGER", "tag", self.tagger), ("ENCODER", "encode", self.encoder)]
        self.player_tab = 0
        for i, (name, ic, page) in enumerate(tabs):
            b = QToolButton()
            b.setObjectName("SideTab")
            b.setText(name)
            b.setIcon(theme.icon(ic, theme.MUTED, "#03202c", 26))
            b.setIconSize(QSize(26, 26))
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(84, 74)
            self.tabs.addButton(b, i)
            sl.addWidget(b, 0, Qt.AlignHCenter)
            self.stack.addWidget(page)
        self.tabs.button(0).setChecked(True)
        self.tabs.idClicked.connect(self.go)
        sl.addStretch(1)
        self.db_label = label("", "Faint", wrap=True)
        self.db_label.setAlignment(Qt.AlignCenter)
        sl.addWidget(self.db_label)
        main.addWidget(side)
        main.addWidget(self.stack, 1)

        self.mini = MiniBar(state, lambda: self.go(self.player_tab))
        outer.addWidget(self.mini)
        self.go(self.player_tab)
        self.toast = Toast(root)
        state.toast.connect(self.toast.show_text)
        state.track_changed.connect(self._title_track)
        self.thumbbar = ThumbBar(self, state) if sys.platform == "win32" else None
        state.library_changed.connect(lambda: self.db_label.setText(
            f"{state.db.path.name}\n{len(state.tracks):,} tracks"))

        for keys, fn in (("Space", state.toggle), ("Ctrl+Right", state.next), ("Ctrl+Left", state.back),
                         ("Ctrl+D", state.dj_button), ("Ctrl+Shift+Right", state.dj_skip),
                         ("Ctrl+R", state.dj_reseed)):
            sc = QShortcut(QKeySequence(keys), self)
            sc.setContext(Qt.WindowShortcut)
            sc.activated.connect(lambda f=fn: None if isinstance(self.focusWidget(), QLineEdit) else f())

    def _title_track(self, tid):
        t = self.state.tracks.get(tid)
        self.setWindowTitle((f"{t.title} — {t.artist}" if t.artist else t.title) if t else "MuQ DJ · Player")

    def nativeEvent(self, kind, message):
        if self.thumbbar is not None and self.thumbbar.handle(message):
            return True, 0
        return super().nativeEvent(kind, message)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        compact = self.width() < 1100
        if compact != self.compact and hasattr(self, "mini"):
            self.compact = compact
            self.mini.set_compact(compact)
            self.albums.set_compact(compact)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.ActivationChange and self.isActiveWindow() and hasattr(self, "encoder"):
            self.encoder.check_for_changes()

    def go(self, i: int):
        self.tabs.button(i).setChecked(True)
        self.stack.setCurrentIndex(i)
        self.mini.setVisible(i != self.player_tab)

    def showEvent(self, e):
        super().showEvent(e)
        if sys.platform == "win32":
            from ..qtutil import dark_title_bar

            dark_title_bar(int(self.winId()))
            if self.thumbbar is not None:
                QTimer.singleShot(800, self.thumbbar.ensure)
