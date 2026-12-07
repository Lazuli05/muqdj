from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PySide6.QtCore import QByteArray, QEvent, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QKeySequence, QPainter, QPainterPath, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QApplication, QButtonGroup, QComboBox, QDoubleSpinBox,
                               QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QPlainTextEdit,
                               QPushButton, QSlider, QSpinBox, QStackedWidget, QTextEdit, QToolButton, QVBoxLayout,
                               QWidget)

from .. import __version__
from ..qtutil import app_icon, dark_title_bar
from ..tagger_app.window import TaggerPanel
from . import theme
from .pages.albums import AlbumsPage
from .pages.encoder import EncoderPage
from .pages.map import MapPage
from .pages.nowplaying import NowPlayingPage, Transport
from .pages.playlists import PlaylistsPage
from .pages.settings import SettingsPage
from .state import PlayerState
from .taskbar import ThumbBar
from .tracks import fmt_time
from .widgets import BlobButton, LcdTelemetryStrip, SeekBar, accent_of, label, placeholder_cover

_TEXT_INPUT_TYPES = (QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox)


class MiniBar(QFrame):
    faceplate_requested = Signal()

    def __init__(self, state: PlayerState, go_player):
        super().__init__()
        self.setObjectName("MiniBar")
        self.setFixedHeight(76)
        self.state = state
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 8, 18, 8)
        lay.setSpacing(12)

        self.thumb = QToolButton()
        self.thumb.setFixedSize(54, 54)
        self.thumb.setIconSize(QSize(50, 50))
        self.thumb.setCursor(Qt.PointingHandCursor)
        self.thumb.setStyleSheet(
            "QToolButton { border: 1px solid rgba(255,255,255,48); border-radius: 10px; background: #0b0e12; }"
            "QToolButton:hover { border-color: #4fd8ff; }"
        )
        self.thumb.setToolTip("Open Now Playing")
        self.thumb.clicked.connect(go_player)
        lay.addWidget(self.thumb)

        info = QVBoxLayout()
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(1)
        self.title = label("Nothing playing")
        self.title.setStyleSheet("font-weight: 600; font-size: 13px;")
        self.artist = label(
            "Press DJ to let the music pick itself" if state.dj_enabled else "Pick a song from Albums or Playlists",
            "Faint",
        )
        info.addWidget(self.title)
        info.addWidget(self.artist)
        box = self.info_box = QWidget()
        box.setLayout(info)
        box.setFixedWidth(240)
        box.setCursor(Qt.PointingHandCursor)
        box.mouseReleaseEvent = lambda e: go_player() if e.button() == Qt.LeftButton else None
        lay.addWidget(box)

        lay.addWidget(Transport(state, big=False))

        self.pos = label("0:00", "Faint")
        self.seek = SeekBar()
        self.dur = label("0:00", "Faint")
        lay.addWidget(self.pos)
        lay.addWidget(self.seek, 1)
        lay.addWidget(self.dur)

        self.heart = BlobButton("heart", 32, checkable=True, tip="Favorite track (F)")
        self.heart.clicked.connect(lambda: state.toggle_favorite())
        lay.addWidget(self.heart)

        self.mute_btn = QToolButton()
        self.mute_btn.setFixedSize(26, 26)
        self.mute_btn.setCursor(Qt.PointingHandCursor)
        self.mute_btn.setToolTip("Mute / Unmute (M)")
        self.mute_btn.setStyleSheet("QToolButton { border: none; background: transparent; }")
        self.mute_btn.clicked.connect(state.toggle_mute)
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setFixedWidth(74)
        self.vol.setCursor(Qt.PointingHandCursor)
        self.vol.setValue(int(round(state.volume * 100)))
        self.vol.valueChanged.connect(lambda v: state.set_volume(v / 100.0))
        self.mini_btn = BlobButton("mini", 32, tip="Popup Mini-Player")
        self.mini_btn.clicked.connect(self.faceplate_requested.emit)
        lay.addWidget(self.mute_btn)
        lay.addWidget(self.vol)
        lay.addWidget(self.mini_btn)

        state.position_changed.connect(
            lambda ms: (not self.seek.isSliderDown() and self.seek.setValue(ms), self.pos.setText(fmt_time(ms / 1000)))
        )
        state.duration_changed.connect(lambda d: (self.seek.setRange(0, d), self.dur.setText(fmt_time(d / 1000))))
        state.volume_changed.connect(self._sync_volume)
        state.stats_changed.connect(self._sync_heart)
        self.seek.seeked.connect(state.seek)
        state.track_changed.connect(self._track)
        state.covers.ready.connect(self._cover_ready)
        self._sync_volume(state.volume, state.muted)
        self._thumb()

    def refresh_theme(self):
        t = theme.active_theme()
        self.thumb.setStyleSheet(
            f"QToolButton {{ border: 1px solid {t.edge}; border-radius: 10px; background: {t.panel}; }}"
            f"QToolButton:hover {{ border-color: {t.accent}; }}"
        )
        self._sync_volume(self.state.volume, self.state.muted)
        self.seek.update()
        self.update()

    def set_compact(self, compact: bool):
        self.info_box.setFixedWidth(155 if compact else 250)
        self.pos.setVisible(not compact)
        self.dur.setVisible(not compact)
        self.vol.setVisible(not compact)
        if self.state.current() is not None:
            self._track(self.state.current())

    def _sync_volume(self, vol: float, muted: bool):
        self.vol.blockSignals(True)
        self.vol.setValue(int(round(vol * 100)))
        self.vol.blockSignals(False)
        ic = "mute" if (muted or vol <= 0.001) else "volume"
        self.mute_btn.setIcon(theme.icon(ic, "#ff7a8a" if muted else theme.MUTED, size=16))

    def _sync_heart(self):
        fav = self.state.is_favorite(self.state.current())
        self.heart.setChecked(fav)
        self.heart.set_icon("heart_filled" if fav else "heart")

    def _track(self, tid):
        t = self.state.tracks.get(tid)
        if t is None:
            return
        avail = max(40, self.info_box.width() - 10)
        self.title.setText(self.title.fontMetrics().elidedText(t.title, Qt.ElideRight, avail))
        self.artist.setText(self.artist.fontMetrics().elidedText(t.artist or "Unknown artist", Qt.ElideRight, avail))
        self._sync_heart()
        self._thumb()

    def _cover_ready(self, key: str, _size: int):
        a = self.state.album_of.get(self.state.current())
        if a and a.key == key:
            self._thumb()

    def _thumb(self):
        cur = self.state.current()
        a = self.state.album_of.get(cur) if cur is not None else None
        img = self.state.covers.get(a, 300) if a else None
        if img is None or img.isNull():
            if a is not None:
                img = placeholder_cover(a.key, 120, a.title)
            else:
                self.thumb.setIcon(theme.icon("dj" if self.state.dj_enabled else "player", theme.AQUA, size=26))
                return
        self.thumb.setIcon(QIcon(QPixmap.fromImage(img)))
        self.seek.set_accent(accent_of(img))


class Toast(QFrame):
    """Floating aqua gloss notification bar with optional Undo action button and resize tracking."""

    def __init__(self, parent):
        super().__init__(parent)
        self.refresh_theme()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 7, 14, 7)
        lay.setSpacing(12)
        self._lbl = QLabel("")
        self._btn = QPushButton("")
        self._btn.setCursor(Qt.PointingHandCursor)
        self._btn.hide()
        self._btn.clicked.connect(self._trigger_action)
        lay.addWidget(self._lbl)
        lay.addWidget(self._btn)
        self._cb = None
        self.hide()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def refresh_theme(self):
        t = theme.active_theme()
        self.setStyleSheet(
            f"QFrame {{ background: {t.aqua_gloss_css}; border: 1px solid {t.btn_on_border}; border-radius: 17px; }}"
            f"QLabel {{ color: {t.accent_fg}; font-weight: 700; letter-spacing: 0.2px; background: transparent; }}"
            f"QPushButton {{ background: rgba(0, 0, 0, 65); color: {t.accent_fg}; border: 1px solid rgba(255,255,255,60);"
            " border-radius: 10px; padding: 3px 10px; font-size: 10px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(0, 0, 0, 110); color: white; }"
        )

    def _trigger_action(self):
        cb = self._cb
        self._cb = None
        self.hide()
        if cb is not None:
            cb()

    def reposition(self):
        p = self.parentWidget()
        if p is None or not self.isVisible():
            return
        self.adjustSize()
        x = max(12, (p.width() - self.width()) // 2)
        y = max(12, p.height() - self.height() - 96)
        self.move(x, y)

    def show_text(self, text: str):
        self._cb = None
        self._btn.hide()
        self._lbl.setText(text)
        self.adjustSize()
        self.show()
        self.reposition()
        self.raise_()
        self.timer.start(2600)

    def show_action(self, text: str, action_label: str, callback):
        self._cb = callback
        self._lbl.setText(text)
        self._btn.setText(action_label)
        self._btn.show()
        self.adjustSize()
        self.show()
        self.reposition()
        self.raise_()
        self.timer.start(5200)


class MiniLedMeter(QWidget):
    """Compact 10-band Winamp LED meter for the Car-Stereo Faceplate Mini-Player."""

    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.frames: np.ndarray | None = None
        self.levels = np.zeros(10, np.float32)
        self.setFixedSize(96, 32)
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)
        state.spectrum_ready.connect(self._on_spec)
        state.playback_state_changed.connect(lambda *_: self._sync())
        state.track_changed.connect(lambda *_: setattr(self, "frames", None))

    def _on_spec(self, tid: int, frames):
        if tid == self.state.current():
            self.frames = frames
            self._sync()

    def _sync(self):
        if self.isVisible() and (self.state.is_playing() or float(self.levels.max()) > 0.01):
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, e):
        super().showEvent(e)
        self._sync()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._timer.stop()

    def _tick(self):
        if not self.isVisible():
            self._timer.stop()
            return
        if self.state.is_playing() and self.frames is not None and len(self.frames):
            i = int(self.state.position() / 1000.0 * 30)
            if 0 <= i < len(self.frames):
                row = self.frames[i]
                # Downsample 24 bands -> 10 bands
                idx = np.linspace(0, len(row) - 1, 10).astype(int)
                target = row[idx]
            else:
                target = np.zeros(10, np.float32)
        else:
            target = np.zeros(10, np.float32)
        self.levels = np.maximum(target, np.maximum(0.0, self.levels - 0.08))
        self.update()
        if not self.state.is_playing() and float(self.levels.max()) < 0.01:
            self.levels.fill(0.0)
            self.update()
            self._timer.stop()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.fillRect(r, QColor(theme.LCD_BG))
        p.setPen(QColor("#113a47"))
        p.drawRoundedRect(r, 6, 6)
        inner = r.adjusted(4, 4, -4, -4)
        n = len(self.levels)
        bw = inner.width() / n
        w = max(2.0, bw * 0.65)
        rows = 6
        ch = inner.height() / rows
        p.setPen(Qt.NoPen)
        for i in range(n):
            x = inner.left() + i * bw + (bw - w) * 0.5
            lit = int(round(float(self.levels[i]) * rows))
            for k in range(rows):
                y = inner.bottom() - (k + 1) * ch + 1
                c = QColor("#ff5298" if k == rows - 1 else (theme.IRIS_A if k >= rows - 2 else theme.LCD_ON))
                p.setBrush(c if k < lit else QColor(theme.LCD_GHOST))
                p.drawRoundedRect(QRectF(x, y, w, max(1.5, ch - 1.5)), 1, 1)


class FaceplateMiniWindow(QWidget):
    """Sleek always-on-top frosted-glass popup mini-player (no fake LCD)."""

    restore_requested = Signal()

    def __init__(self, state: PlayerState):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.state = state
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(446, 118)
        self._drag_offset: QPoint | None = None
        self._accent = QColor(theme.AQUA)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        self.plate = QFrame()
        self.plate.setObjectName("MiniFaceplate")
        outer.addWidget(self.plate)

        root = QHBoxLayout(self.plate)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        # Left: Rounded album art thumbnail
        self.thumb = QLabel()
        self.thumb.setFixedSize(82, 82)
        self.thumb.setCursor(Qt.PointingHandCursor)
        self.thumb.setToolTip("Double-click to restore full window")
        root.addWidget(self.thumb, 0, Qt.AlignVCenter)

        # Right column: Track title/artist + slim seekbar + clean chrome transport
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(6)
        meta = QVBoxLayout()
        meta.setSpacing(0)
        self.title_lbl = QLabel("Nothing playing")
        self.title_lbl.setFont(theme.body_font(13, QFont.DemiBold))
        self.title_lbl.setStyleSheet(f"color: {theme.TEXT};")
        self.artist_lbl = QLabel("Press DJ or play a song" if state.dj_enabled else "Play a song from your library")
        self.artist_lbl.setFont(theme.body_font(11))
        self.artist_lbl.setStyleSheet(f"color: {theme.MUTED};")
        meta.addWidget(self.title_lbl)
        meta.addWidget(self.artist_lbl)
        top.addLayout(meta, 1)

        self.restore_btn = QToolButton()
        self.restore_btn.setIcon(theme.icon("expand", theme.MUTED, theme.TEXT, 14))
        self.restore_btn.setIconSize(QSize(14, 14))
        self.restore_btn.setFixedSize(26, 26)
        self.restore_btn.setCursor(Qt.PointingHandCursor)
        self.restore_btn.setToolTip("Restore full player window")
        self.restore_btn.setStyleSheet(
            "QToolButton { border: 1px solid rgba(255,255,255,22); border-radius: 13px; background: rgba(255,255,255,10); }"
            "QToolButton:hover { border-color: #4fd8ff; background: rgba(79,216,255,35); }"
        )
        top.addWidget(self.restore_btn, 0, Qt.AlignTop)
        col.addLayout(top)

        seek_row = QHBoxLayout()
        seek_row.setSpacing(6)
        self.pos_lbl = QLabel("0:00")
        self.dur_lbl = QLabel("0:00")
        for lbl in (self.pos_lbl, self.dur_lbl):
            lbl.setFont(theme.body_font(10))
            lbl.setStyleSheet(f"color: {theme.FAINT};")
        self.seek = SeekBar()
        self.seek.setFixedHeight(18)
        self.seek.seeked.connect(state.seek)
        seek_row.addWidget(self.pos_lbl)
        seek_row.addWidget(self.seek, 1)
        seek_row.addWidget(self.dur_lbl)
        col.addLayout(seek_row)

        bot = QHBoxLayout()
        bot.setSpacing(7)
        self.back_btn = BlobButton("prev", 30, tip="Back")
        self.play_btn = BlobButton("play", 34, tip="Play / Pause")
        self.next_btn = BlobButton("next", 30, tip="Skip")
        self.dj_btn = BlobButton("dj", 30, "DJ", checkable=True, tip="AI DJ")
        self.heart_btn = BlobButton("heart", 30, checkable=True, tip="Favorite")
        for b in (self.back_btn, self.play_btn, self.next_btn):
            bot.addWidget(b)
        bot.addStretch(1)
        if state.dj_enabled:
            bot.addWidget(self.dj_btn)
        else:
            self.dj_btn.hide()
        bot.addWidget(self.heart_btn)
        col.addLayout(bot)
        root.addLayout(col, 1)

        self.back_btn.clicked.connect(state.back)
        self.play_btn.clicked.connect(state.toggle)
        self.next_btn.clicked.connect(state.next)
        self.dj_btn.clicked.connect(state.dj_button)
        self.heart_btn.clicked.connect(lambda: state.toggle_favorite())
        self.restore_btn.clicked.connect(self.restore_requested.emit)

        state.track_changed.connect(self._sync)
        state.playback_state_changed.connect(self._sync)
        state.mode_changed.connect(self._sync)
        state.stats_changed.connect(self._sync)
        state.covers.ready.connect(lambda *_: self._sync_thumb())
        state.position_changed.connect(self._on_pos)
        state.duration_changed.connect(self._on_dur)
        self._sync()

    def _on_pos(self, ms: int):
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
        self.pos_lbl.setText(fmt_time(ms / 1000.0))

    def _on_dur(self, d: int):
        self.seek.setRange(0, d)
        self.dur_lbl.setText(fmt_time(d / 1000.0))

    def _sync_thumb(self):
        cur = self.state.current()
        a = self.state.album_of.get(cur) if cur is not None else None
        img = self.state.covers.get(a, 160) if a is not None else None
        if img is None or img.isNull():
            img = placeholder_cover(a.key if a else "mini", 160, a.title if a else "MUQ")
        c = accent_of(img)
        self._accent = c
        px = QPixmap(82, 82)
        px.fill(Qt.transparent)
        p = QPainter(px)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, 82, 82), 12, 12)
        p.setClipPath(clip)
        p.drawImage(QRectF(0, 0, 82, 82), img)
        p.setPen(QColor(255, 255, 255, 45))
        p.drawPath(clip)
        p.end()
        self.thumb.setPixmap(px)
        self.seek.set_accent(c)

    def _sync(self, *_):
        s = self.state
        playing = s.is_playing()
        self.play_btn.set_icon("pause" if playing else "play")
        self.dj_btn.setChecked(s.dj_on)
        cur = s.current()
        fav = s.is_favorite(cur)
        self.heart_btn.setChecked(fav)
        self.heart_btn.set_icon("heart_filled" if fav else "heart")
        if cur is not None and cur in s.tracks:
            t = s.tracks[cur]
            self.title_lbl.setText(QFontMetrics(self.title_lbl.font()).elidedText(t.title, Qt.ElideRight, 285))
            self.artist_lbl.setText(
                QFontMetrics(self.artist_lbl.font()).elidedText(t.artist or "Unknown artist", Qt.ElideRight, 285)
            )
        else:
            self.title_lbl.setText("Nothing playing")
            self.artist_lbl.setText("Press DJ or play a song" if s.dj_enabled else "Play a song from your library")
        self._sync_thumb()

    def refresh_fonts(self):
        self.title_lbl.setFont(theme.body_font(13, QFont.DemiBold))
        self.artist_lbl.setFont(theme.body_font(11))
        for lbl in (self.pos_lbl, self.dur_lbl):
            lbl.setFont(theme.body_font(10))
        self._sync()

    def refresh_theme(self):
        t = theme.active_theme()
        self.title_lbl.setStyleSheet(f"color: {t.text};")
        self.artist_lbl.setStyleSheet(f"color: {t.muted};")
        for lbl in (self.pos_lbl, self.dur_lbl):
            lbl.setStyleSheet(f"color: {t.faint};")
        self.restore_btn.setIcon(theme.icon("expand", t.muted, t.text, 14))
        self.restore_btn.setStyleSheet(
            f"QToolButton {{ border: 1px solid {t.edge}; border-radius: 13px; background: {t.chip_bg}; }}"
            f"QToolButton:hover {{ border-color: {t.accent}; }}"
        )
        self.seek.update()
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag_offset = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag_offset is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_offset)
            e.accept()

    def mouseReleaseEvent(self, e):
        self._drag_offset = None
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, _):
        self.restore_requested.emit()


class WelcomeOverlay(QWidget):
    """Connect Library welcome view shown when no database or music folder is open."""

    open_requested = Signal()
    open_folder_requested = Signal()
    open_recent_requested = Signal(str)
    open_recent_folder_requested = Signal(str)
    encoder_requested = Signal()

    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)

        card = QFrame()
        card.setObjectName("WelcomeCard")
        card.setFixedWidth(540)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(36, 32, 36, 30)
        cl.setSpacing(14)

        ico = QLabel()
        ico.setPixmap(app_icon("player").pixmap(68, 68))
        ico.setAlignment(Qt.AlignCenter)
        cl.addWidget(ico)

        t1 = label("MUQ·DJ PLAYER" if state.dj_enabled else "MUQ PLAYER", "Title")
        t1.setAlignment(Qt.AlignCenter)
        t2 = label(
            (
                "Connect an embeddings database (.db) for AI DJ & Sonic Map, or open any music folder directly."
                if state.dj_enabled
                else "Open any folder containing your music (FLAC, MP3, M4A, OGG, WAV) to start listening."
            ),
            "Sub",
            wrap=True,
        )
        t2.setAlignment(Qt.AlignCenter)
        cl.addWidget(t1)
        cl.addWidget(t2)
        cl.addSpacing(6)

        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch(1)
        if state.dj_enabled:
            open_btn = QPushButton("Open Database (.db)…")
            open_btn.setObjectName("PillAqua")
            open_btn.setCursor(Qt.PointingHandCursor)
            open_btn.clicked.connect(self.open_requested.emit)
            row.addWidget(open_btn)

            folder_btn = QPushButton("Open Folder…")
            folder_btn.setObjectName("Pill")
            folder_btn.setCursor(Qt.PointingHandCursor)
            folder_btn.clicked.connect(self.open_folder_requested.emit)
            row.addWidget(folder_btn)

            enc_btn = QPushButton("Encoder")
            enc_btn.setObjectName("Pill")
            enc_btn.setCursor(Qt.PointingHandCursor)
            enc_btn.clicked.connect(self.encoder_requested.emit)
            row.addWidget(enc_btn)
        else:
            folder_btn = QPushButton("Open Music Folder…")
            folder_btn.setObjectName("PillAqua")
            folder_btn.setCursor(Qt.PointingHandCursor)
            folder_btn.clicked.connect(self.open_folder_requested.emit)
            row.addWidget(folder_btn)
        row.addStretch(1)
        cl.addLayout(row)

        self.recent_head = label("RECENT DATABASES" if state.dj_enabled else "RECENT FOLDERS", "Section")
        self.recent_head.setAlignment(Qt.AlignCenter)
        cl.addSpacing(8)
        cl.addWidget(self.recent_head)
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(6)
        cl.addLayout(self.recent_box)

        lay.addWidget(card)
        self.refresh_recent()

    def refresh_recent(self):
        while self.recent_box.count():
            item = self.recent_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if self.state.dj_enabled:
            rec = self.state.recent_dbs()
            self.recent_head.setVisible(bool(rec))
            for p in rec[:5]:
                btn = QPushButton(f"{Path(p).name}   —   {Path(p).parent}")
                btn.setObjectName("Pill")
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False, path=p: self.open_recent_requested.emit(path))
                self.recent_box.addWidget(btn)
        else:
            rec = self.state.recent_folders()
            self.recent_head.setVisible(bool(rec))
            for p in rec[:5]:
                btn = QPushButton(f"{Path(p).name}   —   {Path(p).parent}")
                btn.setObjectName("Pill")
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False, path=p: self.open_recent_folder_requested.emit(path))
                self.recent_box.addWidget(btn)


class MainWindow(QMainWindow):
    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self._base_title = "MuQ DJ · Player" if state.dj_enabled else "MuQ Player"
        self._brand_text = "MUQ·DJ" if state.dj_enabled else "MUQ"
        self._brand_icon = "dj" if state.dj_enabled else "player"
        self.setWindowTitle(self._base_title)
        self.setWindowIcon(app_icon("player"))
        self.resize(1440, 900)
        self.setMinimumSize(760, 680)
        self.compact: bool | None = None
        self._closed = False

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        t_cur = theme.active_theme()

        # --- Adaptive Top Navigation Bar (Top Text Bar for Apple; Top Pill Bar for Liquid Metal / Aero / Pink) ---
        self.top_nav = QFrame()
        self.top_nav.setObjectName("TopNavBar")
        self.top_nav.setFixedHeight(60)
        tnl = QHBoxLayout(self.top_nav)
        tnl.setContentsMargins(20, 6, 20, 6)
        tnl.setSpacing(10)
        self._top_nav_layout = tnl

        self._top_logo = label()
        self._top_logo.setPixmap(theme.icon_pixmap(self._brand_icon, t_cur.accent, 26))
        self._top_brand = label(self._brand_text, "Brand")
        tnl.addWidget(self._top_logo)
        tnl.addWidget(self._top_brand)
        tnl.addSpacing(12)
        tnl.addStretch(1)

        self.top_tabs = QButtonGroup(self)
        self._top_tab_row = QHBoxLayout()
        self._top_tab_row.setSpacing(6)
        tnl.addLayout(self._top_tab_row)
        tnl.addStretch(1)

        self._top_lib_lbl = label("", "Faint")
        tnl.addWidget(self._top_lib_lbl)
        outer.addWidget(self.top_nav)

        main = QHBoxLayout()
        main.setSpacing(0)
        outer.addLayout(main, 1)

        self.side = side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(112)
        self._side_layout = sl = QVBoxLayout(side)
        sl.setContentsMargins(14, 18, 14, 14)
        sl.setSpacing(9)
        self._logo = label()
        self._logo.setPixmap(theme.icon_pixmap(self._brand_icon, t_cur.accent, 38))
        self._logo.setAlignment(Qt.AlignCenter)
        sl.addWidget(self._logo)
        self._brand1 = label(self._brand_text, "Brand")
        self._brand1.setAlignment(Qt.AlignCenter)
        self._brand2 = label(f"PLAYER {__version__}", "BrandSub")
        self._brand2.setAlignment(Qt.AlignCenter)
        sl.addWidget(self._brand1)
        sl.addWidget(self._brand2)
        sl.addSpacing(14)

        self.stack = QStackedWidget()
        self.tabs = QButtonGroup(self)
        self.player = NowPlayingPage(state)
        self.albums = AlbumsPage(state)
        self.playlists = PlaylistsPage(state)
        self.settings_page = SettingsPage(state)

        self.map: MapPage | None = None
        self.tagger: TaggerPanel | None = None
        self.encoder: EncoderPage | None = None

        tabs: list[tuple[str, str, str, QWidget]] = [
            ("PLAYER", "Now Playing", "player", self.player),
            ("ALBUMS", "Albums", "albums", self.albums),
            ("PLAYLISTS", "Playlists", "playlists", self.playlists),
        ]
        self.player_tab = 0
        self.albums_tab = 1
        self.map_tab = -1
        self.tagger_tab = -1
        self.encoder_tab = -1

        if state.dj_enabled:
            self.map = MapPage(state)
            self.tagger = TaggerPanel(header=True)
            self.encoder = EncoderPage(state)
            if hasattr(self.tagger, "before_apply"):
                self.tagger.before_apply.connect(state.release_file_if_playing)
            if hasattr(self.tagger, "tags_applied"):
                self.tagger.tags_applied.connect(state.on_tagger_applied)
            self.map_tab = len(tabs)
            tabs.append(("MAP", "Sonic Map", "map", self.map))
            self.tagger_tab = len(tabs)
            tabs.append(("TAGGER", "Tagger", "tag", self.tagger))
            self.encoder_tab = len(tabs)
            tabs.append(("ENCODER", "Encoder", "encode", self.encoder))

        self.settings_tab = len(tabs)
        tabs.append(("SETTINGS", "Settings", "settings", self.settings_page))
        self._tab_specs = tabs

        for i, (short_name, full_name, ic, page) in enumerate(tabs):
            b = QToolButton()
            b.setObjectName("SideTab")
            b.setText(short_name)
            b.setIcon(theme.icon(ic, t_cur.muted, t_cur.accent_fg, 24))
            b.setIconSize(QSize(24, 24))
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(84, 70)
            self.tabs.addButton(b, i)
            sl.addWidget(b, 0, Qt.AlignHCenter)

            tb = QToolButton()
            tb.setObjectName("TopNavTab")
            tb.setText(" " + (full_name if i != 0 else "Player"))
            tb.setIcon(theme.icon(ic, t_cur.muted, t_cur.accent_fg, 16))
            tb.setIconSize(QSize(16, 16))
            tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            tb.setCheckable(True)
            tb.setCursor(Qt.PointingHandCursor)
            self.top_tabs.addButton(tb, i)
            self._top_tab_row.addWidget(tb)

            self.stack.addWidget(page)

        self.welcome = WelcomeOverlay(state)
        self.welcome.open_requested.connect(self.open_db_dialog)
        self.welcome.open_folder_requested.connect(self.open_folder_dialog)
        self.welcome.open_recent_requested.connect(self._open_db_safe)
        self.welcome.open_recent_folder_requested.connect(self._open_folder_safe)
        if self.encoder is not None:
            self.welcome.encoder_requested.connect(self.encoder.open_encoder)
        self.welcome_idx = self.stack.addWidget(self.welcome)

        # Wire unified Settings page signals
        self.settings_page.theme_requested.connect(self._apply_theme)
        self.settings_page.open_db_requested.connect(self.open_db_dialog)
        self.settings_page.open_folder_requested.connect(self.open_folder_dialog)
        self.settings_page.reload_requested.connect(self.reload_library)
        self.settings_page.miniplayer_requested.connect(self.enter_faceplate)
        self.settings_page.visualizer_changed.connect(self._set_visualizer_style)

        self.tabs.button(0).setChecked(True)
        self.top_tabs.button(0).setChecked(True)
        self.tabs.idClicked.connect(self.go)
        self.top_tabs.idClicked.connect(self.go)
        sl.addStretch(1)

        self._side_lib_lbl = label("", "Faint")
        self._side_lib_lbl.setAlignment(Qt.AlignCenter)
        self._side_lib_lbl.setWordWrap(True)
        sl.addWidget(self._side_lib_lbl)

        main.addWidget(side)
        main.addWidget(self.stack, 1)
        self._apply_nav_shell()

        self.mini = MiniBar(state, lambda: self.go(self.player_tab))
        self.mini.faceplate_requested.connect(self.enter_faceplate)
        self.player.faceplate_requested.connect(self.enter_faceplate)
        outer.addWidget(self.mini)

        self.faceplate = FaceplateMiniWindow(state)
        self.faceplate.restore_requested.connect(self.exit_faceplate)

        self.toast = Toast(root)
        state.toast.connect(self.toast.show_text)
        state.toast_action.connect(self.toast.show_action)
        state.track_changed.connect(self._title_track)
        state.library_changed.connect(self._on_library_changed)

        # Cross-page navigation signals from TrackList / NowPlaying
        state.navigate_album.connect(self._nav_album)
        state.navigate_artist.connect(self._nav_artist)
        state.navigate_map.connect(self._nav_map)
        state.navigate_tagger.connect(self._nav_tagger)

        self.thumbbar = ThumbBar(self, state) if sys.platform == "win32" else None

        # Restore persisted geometry & tab
        geo = state.settings.value("window_geometry")
        if isinstance(geo, QByteArray) and not geo.isEmpty():
            self.restoreGeometry(geo)
        try:
            saved_tab = int(state.settings.value("last_tab", 0))
        except (TypeError, ValueError):
            saved_tab = 0
        self._active_tab = saved_tab if 0 <= saved_tab < len(tabs) else 0
        self.go(self._active_tab)
        self._sync_welcome()

        # Global shortcuts (non-conflicting) + app-level eventFilter for Space / media keys / arrows
        shortcuts = [
            ("Ctrl+Right", state.next),
            ("Ctrl+Left", state.back),
            ("Ctrl+O", self.open_db_dialog if state.dj_enabled else self.open_folder_dialog),
        ]
        if state.dj_enabled:
            shortcuts.extend([
                ("Ctrl+D", state.dj_button),
                ("Ctrl+Shift+Right", state.dj_skip),
                ("Ctrl+R", state.dj_reseed),
            ])
        for keys, fn in shortcuts:
            sc = QShortcut(QKeySequence(keys), self)
            sc.setContext(Qt.WindowShortcut)
            sc.activated.connect(lambda f=fn: None if self._in_text_input() else f())

        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def _in_text_input(self) -> bool:
        fw = self.focusWidget()
        return isinstance(fw, _TEXT_INPUT_TYPES)

    def _is_descendant(self, widget: QWidget | None, ancestor: QWidget | None) -> bool:
        if ancestor is None:
            return False
        cur = widget
        while cur is not None:
            if cur is ancestor:
                return True
            cur = cur.parentWidget()
        return False

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and (self.isActiveWindow() or self.faceplate.isActiveWindow()):
            key = event.key()
            mods = event.modifiers()

            # Hardware media keys always work
            if key in (Qt.Key_MediaPlay, Qt.Key_MediaPause, Qt.Key_MediaTogglePlayPause):
                self.state.toggle()
                return True
            if key == Qt.Key_MediaNext:
                self.state.next()
                return True
            if key == Qt.Key_MediaPrevious:
                self.state.back()
                return True
            if key == Qt.Key_MediaStop:
                self.state.stop()
                return True

            fw = QApplication.focusWidget()
            if isinstance(fw, _TEXT_INPUT_TYPES):
                return False

            if key == Qt.Key_Space and mods == Qt.NoModifier:
                if isinstance(fw, QAbstractButton):
                    return False
                if isinstance(fw, QAbstractItemView) and self._is_descendant(fw, self.tagger):
                    return False
                self.state.toggle()
                return True

            if mods in (Qt.NoModifier, Qt.ShiftModifier) and not isinstance(fw, QAbstractItemView):
                if key == Qt.Key_Right:
                    self.state.seek_relative(15_000 if mods & Qt.ShiftModifier else 5_000)
                    return True
                if key == Qt.Key_Left:
                    self.state.seek_relative(-15_000 if mods & Qt.ShiftModifier else -5_000)
                    return True
            if mods == Qt.NoModifier:
                if key == Qt.Key_M:
                    self.state.toggle_mute()
                    return True
                if key == Qt.Key_F:
                    self.state.toggle_favorite()
                    return True
        return super().eventFilter(obj, event)

    def _nav_album(self, album):
        self.go(self.albums_tab)
        self.albums.open_album(album)

    def _nav_artist(self, artist: str):
        self.go(self.albums_tab)
        self.albums.open_artist_by_name(artist)

    def _nav_map(self, tid: int):
        if self.map is not None and self.map_tab >= 0:
            self.go(self.map_tab)
            self.map.focus_track(tid)

    def _nav_tagger(self, paths: list[str]):
        if self.tagger is not None and self.tagger_tab >= 0:
            self.go(self.tagger_tab)
            if hasattr(self.tagger, "scan"):
                self.tagger.scan([Path(p) for p in paths])

    def _set_visualizer_style(self, style: str):
        self.player.vis.set_style(style)
        self.state.settings.setValue("visualizer", style)

    def enter_faceplate(self):
        self.faceplate._sync()
        if not self.faceplate.isVisible():
            pos = self.pos()
            self.faceplate.move(max(24, pos.x() + 60), max(24, pos.y() + 60))
        self.hide()
        self.faceplate.show()
        self.faceplate.raise_()
        self.faceplate.activateWindow()

    def exit_faceplate(self):
        self.faceplate.hide()
        self.show()
        self.raise_()
        self.activateWindow()

    def _open_db_safe(self, path: str):
        try:
            self.state.open_db(path)
        except Exception as exc:
            self.state.toast.emit(f"Couldn't open database: {exc}")

    def _open_folder_safe(self, folder: str):
        try:
            self.state.open_folder(folder)
        except Exception as exc:
            self.state.toast.emit(f"Couldn't open folder: {exc}")

    def open_db_dialog(self):
        if not self.state.dj_enabled:
            self.open_folder_dialog()
            return
        start_dir = str(self.state.db.path.parent) if self.state.db else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self, "Open a MuQ DJ database", start_dir, "Embedding database (*.db);;All files (*)"
        )
        if path:
            self._open_db_safe(path)

    def open_folder_dialog(self):
        start_dir = str(self.state.folder_roots[0]) if self.state.folder_roots else str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Open a music folder", start_dir)
        if folder:
            self._open_folder_safe(folder)

    def reload_library(self):
        if self.state.db is not None and self.encoder is not None:
            self.encoder.reload()
        elif self.state.folder_roots:
            self._open_folder_safe(str(self.state.folder_roots[0]))
        else:
            self.state.toast.emit("No music library loaded yet")

    def _apply_nav_shell(self):
        """Adapt the window's navigation shell to the active theme (4 distinct structural modes)."""
        t = theme.active_theme()
        use_top_text = t.nav_mode == "top_text_bar"
        use_top = t.nav_mode in ("top_bar", "top_text_bar")
        use_list = t.nav_mode == "left_list"
        self.top_nav.setVisible(use_top)
        self.side.setVisible(not use_top)

        self._top_logo.setPixmap(theme.icon_pixmap(self._brand_icon, t.accent, 22 if use_top_text else 26))
        self._top_brand.setText(self._brand_text)
        self.top_nav.setFixedHeight(46 if use_top_text else 60)
        self._top_nav_layout.setContentsMargins(18, 4 if use_top_text else 7, 18, 4 if use_top_text else 7)
        self._top_tab_row.setSpacing(4 if use_top_text else 7)

        for i, (short_name, full_name, ic, _) in enumerate(self._tab_specs):
            tb = self.top_tabs.button(i)
            if tb is not None:
                if use_top_text:
                    # 2000s-2010s OS X top text menu bar with classic multi-colored icons!
                    tb.setObjectName("AppleTextTab")
                    tb.setText(" " + (full_name if i != 0 else "Player"))
                    ic_col = theme.APPLE_ICON_COLORS.get(ic, t.accent)
                    tb.setIcon(theme.icon(ic, ic_col, t.accent_fg, 15))
                    tb.setIconSize(QSize(15, 15))
                else:
                    tb.setObjectName("TopNavTab")
                    tb.setText(" " + (full_name if i != 0 else "Player"))
                    tb.setIcon(theme.icon(ic, t.muted, t.accent_fg, 16))
                    tb.setIconSize(QSize(16, 16))
                tb.style().unpolish(tb)
                tb.style().polish(tb)

        if use_list:
            # Modern flat KDE Breeze left sidebar
            self.side.setFixedWidth(188)
            self._side_layout.setContentsMargins(12, 18, 12, 14)
            self._side_layout.setSpacing(4)
            self._logo.setPixmap(theme.icon_pixmap(self._brand_icon, t.accent, 26))
            for i, (short_name, full_name, ic, _) in enumerate(self._tab_specs):
                btn = self.tabs.button(i)
                if btn is not None:
                    btn.setObjectName("MacSideTab")
                    btn.setText("  " + full_name)
                    btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
                    btn.setIconSize(QSize(17, 17))
                    btn.setIcon(theme.icon(ic, t.muted, t.accent_fg, 17))
                    btn.setFixedSize(164, 36)
                    btn.style().unpolish(btn)
                    btn.style().polish(btn)
        else:
            # Business-casual Y2K Tuner vertical tile rail
            self.side.setFixedWidth(112)
            self._side_layout.setContentsMargins(14, 18, 14, 14)
            self._side_layout.setSpacing(8)
            self._logo.setPixmap(theme.icon_pixmap(self._brand_icon, t.accent, 36))
            for i, (short_name, full_name, ic, _) in enumerate(self._tab_specs):
                btn = self.tabs.button(i)
                if btn is not None:
                    btn.setObjectName("SideTab")
                    btn.setText(short_name)
                    btn.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
                    btn.setIconSize(QSize(22, 22))
                    btn.setIcon(theme.icon(ic, t.muted, t.accent_fg, 22))
                    btn.setFixedSize(84, 64)
                    btn.style().unpolish(btn)
                    btn.style().polish(btn)

    def _apply_theme(self, theme_id: str, mode: str | None = None):
        key = theme.set_theme(theme_id, mode)
        t = theme.active_theme()
        self.state.settings.setValue("theme", key)
        if t.supports_mode_toggle:
            self.state.settings.setValue(f"theme_mode_{key}", t.mode)
        app = QApplication.instance()
        if app is not None:
            app.setFont(theme.ui_font())
            app.setStyleSheet(theme.build_stylesheet())
        self._apply_nav_shell()
        self.toast.refresh_theme()
        self.player.refresh_theme()
        self.mini.refresh_theme()
        self.faceplate.refresh_fonts()
        self.faceplate.refresh_theme()
        if self.map is not None:
            self.map.canvas._invalidate_cache()
            self.map.canvas.update()
        self.albums.refresh_theme()
        self.playlists._reload()
        self.playlists.update()
        self.settings_page.refresh()
        if self.tagger is not None and hasattr(self.tagger, "refresh_theme"):
            self.tagger.refresh_theme()
        if self.encoder is not None:
            self.encoder.open_btn.setIcon(theme.icon("encode", t.accent_fg, size=16))
        if sys.platform == "win32":
            dark_title_bar(int(self.winId()), caption=t.titlebar_bgr, enabled=not t.is_light)
        mode_tag = f" ({t.mode.title()})" if t.supports_mode_toggle else ""
        self.state.toast.emit(f"Theme: {t.name}{mode_tag}")

    def _on_library_changed(self):
        if self.state.db is not None:
            name = self.state.db.path.name
            self._top_lib_lbl.setText(f"{len(self.state.tracks):,} tracks")
            self._side_lib_lbl.setText(f"{name[:14]}\n{len(self.state.tracks):,} tracks")
        elif self.state.folder_roots:
            name = Path(self.state.folder_roots[0]).name
            self._top_lib_lbl.setText(f"{len(self.state.tracks):,} tracks")
            self._side_lib_lbl.setText(f"{name[:14]}\n{len(self.state.tracks):,} tracks")
        else:
            self._top_lib_lbl.setText("")
            self._side_lib_lbl.setText("")
        self.welcome.refresh_recent()
        self.settings_page.refresh()
        self._sync_welcome()

    def _sync_welcome(self):
        open_without_lib = {self.settings_tab}
        if self.tagger_tab >= 0:
            open_without_lib.add(self.tagger_tab)
        if self.encoder_tab >= 0:
            open_without_lib.add(self.encoder_tab)
        if not self.state.has_library() and self._active_tab not in open_without_lib:
            self.stack.setCurrentIndex(self.welcome_idx)
            self.mini.setVisible(False)
        else:
            self.stack.setCurrentIndex(self._active_tab)
            self.mini.setVisible(self._active_tab != self.player_tab)

    def _title_track(self, tid):
        t = self.state.tracks.get(tid)
        self.setWindowTitle((f"{t.title} — {t.artist}" if t.artist else t.title) if t else self._base_title)

    def nativeEvent(self, kind, message):
        if kind == b"windows_generic_MSG" and self.thumbbar is not None and self.thumbbar.handle(message):
            return True, 0
        return super().nativeEvent(kind, message)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        compact = self.width() < 1100
        if compact != self.compact and hasattr(self, "mini"):
            self.compact = compact
            self.mini.set_compact(compact)
            self.albums.set_compact(compact)
        if hasattr(self, "toast"):
            self.toast.reposition()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.ActivationChange and self.isActiveWindow() and getattr(self, "encoder", None) is not None:
            self.encoder.check_for_changes()

    def go(self, i: int):
        self._active_tab = i
        btn = self.tabs.button(i)
        if btn is not None:
            btn.setChecked(True)
        tbtn = self.top_tabs.button(i)
        if tbtn is not None:
            tbtn.setChecked(True)
        self.state.settings.setValue("last_tab", i)
        self._sync_welcome()

    def showEvent(self, e):
        super().showEvent(e)
        if sys.platform == "win32":
            t = theme.active_theme()
            dark_title_bar(int(self.winId()), caption=t.titlebar_bgr, enabled=not t.is_light)
            if self.thumbbar is not None:
                QTimer.singleShot(800, self.thumbbar.ensure)

    def closeEvent(self, e):
        if not self._closed:
            self._closed = True
            self.state.settings.setValue("window_geometry", self.saveGeometry())
            self.state.settings.setValue("last_tab", self._active_tab)
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            try:
                self.faceplate.close()
            except Exception:
                pass
            if self.tagger is not None and hasattr(self.tagger, "shutdown"):
                try:
                    self.tagger.shutdown()
                except Exception:
                    pass
            if self.thumbbar is not None:
                try:
                    self.thumbbar.close()
                except Exception:
                    pass
            self.state.shutdown()
        super().closeEvent(e)
