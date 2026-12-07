from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRectF, QSize, QVariantAnimation, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QRadialGradient, QTransform)
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QSizePolicy, QSlider, QStackedWidget, QStyle,
                               QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget)

from ...core.audio import AudioSpecs
from ...core.dj import DJ_PRESETS, DJPickReason, DJSettings
from .. import theme
from ..state import PlayerState
from ..tracks import fmt_time, track_menu
from ..widgets import (BeatMeter, BlobButton, CoverArt, LyricsView, SeekBar, SkinFrame, SmoothScroll, Visualizer,
                       VolumeSlider, accent_of, label, shade)

KNOBS = [
    ("variety", "VARIETY", "Safe picks", "Adventurous",
     "How far down the list of good matches the DJ is willing to reach."),
    ("drift", "DRIFT", "Stay near the seed", "Wander off",
     "How free the set is to travel away from the song that started it."),
    ("seamless", "SEAMLESS", "Any order", "Smooth blends",
     "How much the next song's opening should match this song's ending."),
    ("artist_mix", "ARTIST MIX", "Same artists OK", "Always switch",
     "How hard it avoids playing the same artist again soon."),
    ("kinship", "KINSHIP", "Sound only", "Stay in the scene",
     "How much related artists, the album and shared genres count, not just how songs sound."),
]


class WeightBar(QWidget):
    """Visual 3-segment bar showing Vibe / Blend / Anchor percentages."""

    def __init__(self):
        super().__init__()
        self._weights = {"vibe": 0.4, "blend": 0.2, "anchor": 0.2, "scene": 0.2}
        self.setFixedHeight(32)

    def set_weights(self, w: dict[str, float]):
        self._weights = w
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        v = self._weights.get("vibe", 0.25)
        b = self._weights.get("blend", 0.25)
        a = self._weights.get("anchor", 0.25)
        sc = self._weights.get("scene", 0.25)
        vp, bp, ap = int(round(v * 100)), int(round(b * 100)), int(round(a * 100))
        sp = max(0, 100 - vp - bp - ap)

        f = theme.display_font(8, 0.8)
        p.setFont(f)
        p.setPen(QColor(theme.LCD_ON))
        p.drawText(QRectF(r.left(), r.top(), r.width(), 14), Qt.AlignLeft | Qt.AlignVCenter,
                   f"VIBE {vp}%  ·  BLEND {bp}%  ·  ANCHOR {ap}%  ·  SCENE {sp}%")

        bar = QRectF(r.left(), r.top() + 18, r.width(), 10)
        clip = QPainterPath()
        clip.addRoundedRect(bar, 5, 5)
        p.save()
        p.setClipPath(clip)
        p.fillRect(bar, QColor("#070b10"))
        x = bar.left()
        for frac, col in ((v, theme.AQUA), (b, theme.IRIS_A), (a, "#4df0b8"), (sc, "#ffb347")):
            w = bar.width() * frac
            p.fillRect(QRectF(x, bar.top(), w, bar.height()), QColor(col))
            x += w
        p.restore()
        p.setPen(QColor(theme.EDGE_LIGHT))
        p.drawPath(clip)


class DjSettingsPopup(QWidget):
    """Floating glass card with DJ presets, weight telemetry, knobs, crossfade & ReplayGain."""

    def __init__(self, state: PlayerState, parent=None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.state = state
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("Popover")
        outer.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(6)

        head = QHBoxLayout()
        head.addWidget(label("DJ & AUDIO ENGINE", "Section"))
        head.addStretch(1)
        reset = BlobButton("reset", 28, "DEFAULTS", tip="Reset DJ knobs to balanced defaults")
        reset.clicked.connect(self._defaults)
        head.addWidget(reset)
        lay.addLayout(head)

        ai_head = QHBoxLayout()
        ai_t = QLabel("AI DJ")
        ai_t.setFont(theme.display_font(9, 1.4))
        ai_head.addWidget(ai_t)
        ai_head.addWidget(label("a small local language model picks genres & artists", "Faint"))
        ai_head.addStretch(1)
        lay.addLayout(ai_head)
        ai_row = QHBoxLayout()
        ai_row.setSpacing(6)
        self.ai_mood = QLineEdit()
        self.ai_mood.setPlaceholderText("Mood (optional): late-night drive, 90s soul…")
        self.ai_mood.returnPressed.connect(self._ai_start)
        ai_row.addWidget(self.ai_mood, 1)
        self.ai_btn = QPushButton("Start")
        self.ai_btn.setObjectName("MiniChip")
        self.ai_btn.setCheckable(True)
        self.ai_btn.setCursor(Qt.PointingHandCursor)
        self.ai_btn.clicked.connect(self._ai_clicked)
        ai_row.addWidget(self.ai_btn)
        lay.addLayout(ai_row)
        self.ai_status = label("", "Faint", wrap=True)
        lay.addWidget(self.ai_status)
        state.ai_dj_changed.connect(self._sync_ai)
        self._sync_ai()
        lay.addSpacing(4)

        # Preset pills (2 rows)
        self.preset_btns: dict[str, QPushButton] = {}
        preset_names = list(DJ_PRESETS.keys())
        for row_names in (preset_names[:3], preset_names[3:]):
            prow = QHBoxLayout()
            prow.setSpacing(6)
            for name in row_names:
                btn = QPushButton(name)
                btn.setObjectName("MiniChip")
                btn.setCheckable(True)
                btn.setCursor(Qt.PointingHandCursor)
                btn.clicked.connect(lambda _=False, n=name: self._apply_preset(n))
                self.preset_btns[name] = btn
                prow.addWidget(btn)
            prow.addStretch(1)
            lay.addLayout(prow)

        lay.addSpacing(4)
        self.weight_bar = WeightBar()
        lay.addWidget(self.weight_bar)

        self.sliders: dict[str, QSlider] = {}
        for key, title, lo, hi, desc in KNOBS:
            lay.addSpacing(4)
            t = QLabel(title)
            t.setFont(theme.display_font(9, 1.4))
            lay.addWidget(t)
            d = label(desc, "Faint", wrap=True)
            lay.addWidget(d)
            sl = QSlider(Qt.Horizontal)
            sl.setRange(0, 100)
            sl.setCursor(Qt.PointingHandCursor)
            sl.valueChanged.connect(self._changed)
            self.sliders[key] = sl
            lay.addWidget(sl)
            ends = QHBoxLayout()
            ends.addWidget(label(lo, "Faint"))
            ends.addStretch(1)
            ends.addWidget(label(hi, "Faint"))
            lay.addLayout(ends)

        # Divider + Crossfade & ReplayGain
        lay.addSpacing(8)
        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {theme.EDGE};")
        lay.addWidget(sep)
        lay.addSpacing(4)

        xf_head = QHBoxLayout()
        xf_lbl = QLabel("CROSSFADE")
        xf_lbl.setFont(theme.display_font(9, 1.4))
        self.xf_val = QLabel("3.0s")
        self.xf_val.setFont(theme.display_font(9, 1.0))
        self.xf_val.setStyleSheet(f"color: {theme.AQUA};")
        xf_head.addWidget(xf_lbl)
        xf_head.addStretch(1)
        xf_head.addWidget(self.xf_val)
        lay.addLayout(xf_head)

        self.xf_slider = QSlider(Qt.Horizontal)
        self.xf_slider.setRange(0, 16)  # 0.0 to 8.0s in 0.5s increments
        self.xf_slider.setCursor(Qt.PointingHandCursor)
        self.xf_slider.valueChanged.connect(self._xf_changed)
        lay.addWidget(self.xf_slider)

        rg_row = QHBoxLayout()
        rg_row.addWidget(label("ReplayGain loudness normalization", "Faint"))
        rg_row.addStretch(1)
        self.rg_btn = QPushButton("ON")
        self.rg_btn.setObjectName("MiniChip")
        self.rg_btn.setCheckable(True)
        self.rg_btn.setCursor(Qt.PointingHandCursor)
        self.rg_btn.toggled.connect(self._rg_toggled)
        rg_row.addWidget(self.rg_btn)
        lay.addLayout(rg_row)

        self.setFixedWidth(368)
        self._load(state.dj_settings)

    def _load(self, s: DJSettings):
        for key, sl in self.sliders.items():
            sl.blockSignals(True)
            sl.setValue(int(round(getattr(s, key) * 100)))
            sl.blockSignals(False)
        self.weight_bar.set_weights(s.weights())
        self._sync_preset_pills(s)

        self.xf_slider.blockSignals(True)
        self.xf_slider.setValue(int(round(self.state.crossfade_sec * 2)))
        self.xf_slider.blockSignals(False)
        self._update_xf_label(self.state.crossfade_sec)

        self.rg_btn.blockSignals(True)
        self.rg_btn.setChecked(self.state.replaygain_on)
        self.rg_btn.setText("ON" if self.state.replaygain_on else "OFF")
        self.rg_btn.blockSignals(False)

    def _sync_preset_pills(self, s: DJSettings):
        for name, preset in DJ_PRESETS.items():
            match = s.matches(preset)
            btn = self.preset_btns[name]
            btn.blockSignals(True)
            btn.setChecked(match)
            btn.blockSignals(False)

    def _apply_preset(self, name: str):
        preset = DJ_PRESETS[name]
        self._load(preset)
        self.state.set_dj_settings(DJSettings(**preset.to_dict()))

    def _changed(self):
        s = DJSettings(**{k: sl.value() / 100.0 for k, sl in self.sliders.items()})
        self.weight_bar.set_weights(s.weights())
        self._sync_preset_pills(s)
        self.state.set_dj_settings(s)

    def _update_xf_label(self, sec: float):
        self.xf_val.setText("OFF" if sec < 0.1 else f"{sec:.1f}s")

    def _xf_changed(self, ticks: int):
        sec = ticks / 2.0
        self._update_xf_label(sec)
        self.state.set_crossfade(sec)

    def _rg_toggled(self, on: bool):
        self.rg_btn.setText("ON" if on else "OFF")
        self.state.set_replaygain(on)

    def _defaults(self):
        self._load(DJSettings())
        self._changed()

    def _ai_start(self):
        self.state.start_ai_dj(self.ai_mood.text())
        self._sync_ai()

    def _ai_clicked(self):
        if self.state.ai_on and self.ai_mood.text().strip() == self.state.ai_mood:
            self.state.stop_ai_dj()
        else:
            self.state.start_ai_dj(self.ai_mood.text())
        self._sync_ai()

    def _sync_ai(self):
        on = self.state.ai_on
        self.ai_btn.blockSignals(True)
        self.ai_btn.setChecked(on)
        self.ai_btn.setText("Stop" if on else "Start")
        self.ai_btn.blockSignals(False)
        if not self.state.ai_available():
            self.ai_status.setText("Needs torch and transformers in this Python environment.")
        else:
            self.ai_status.setText(self.state.ai_status if on else "Off: the DJ follows sound and kinship only.")
        if on and not self.ai_mood.hasFocus():
            self.ai_mood.setText(self.state.ai_mood)

    def show_above(self, anchor: QWidget):
        self._load(self.state.dj_settings)
        self._sync_ai()
        self.adjustSize()
        g = anchor.mapToGlobal(QPoint(anchor.width() // 2, 0))
        x = g.x() - self.width() // 2
        y = g.y() - self.height() - 12
        screen = QGuiApplication.screenAt(g) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = max(avail.left() + 8, min(x, avail.right() - self.width() - 8))
            if y < avail.top() + 8:
                below = anchor.mapToGlobal(QPoint(0, anchor.height())).y() + 12
                y = min(below, avail.bottom() - self.height() - 8)
            y = max(avail.top() + 8, min(y, avail.bottom() - self.height() - 8))
        self.move(x, y)
        self.show()


class Transport(QWidget):
    """DJ controls on the left, back · play · skip centred, repeat/shuffle/favorites on the right."""

    def __init__(self, state: PlayerState, big: bool = True, right: tuple[QWidget, ...] | None = None):
        super().__init__()
        self.state = state
        s = 46 if big else 36
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10 if big else 7)

        self.shuf = BlobButton("shuffle", s - 10, checkable=True, tip="Toggle shuffle for current queue")
        self.repeat = BlobButton("repeat", s - 10, checkable=True, tip="Repeat mode: off / all / one")
        self.back = BlobButton("prev", s, tip="Back (restart, or previous song)")
        self.play = BlobButton("play", s + 22 if big else s + 6, tip="Play / pause (Space)")
        self.next = BlobButton("next", s, tip="Skip (Ctrl+Right)")
        self.djskip = BlobButton("djskip", s - 10, tip="DJ skip: jump to a new random seed and keep the DJ going")
        self.dj = BlobButton(
            "dj",
            s - 8,
            "DJ" if big else "",
            checkable=True,
            tip="DJ: from silence picks a random start; while playing, plays more like this song",
        )
        self.reseed = BlobButton("reseed", s - 10, tip="DJ reseed: anchor the DJ around this song")
        self.tune = BlobButton("tune", s - 10, tip="DJ & audio settings: presets, crossfade, ReplayGain")
        self.heart = BlobButton("heart", s - 10, checkable=True, tip="Favorite track (F)")
        self._big = big
        self.play.role = "play"
        self.back.role = "skip"
        self.next.role = "skip"

        if big:
            lay.setSpacing(0)
            sides = []
            for group in (
                (self.dj, self.djskip, self.reseed, self.tune),
                (self.back, self.play, self.next),
                (self.heart, self.repeat, self.shuf) + tuple(right or ()),
            ):
                box = QWidget()
                bl = QHBoxLayout(box)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.setSpacing(9)
                for b in group:
                    bl.addWidget(b, 0, Qt.AlignVCenter)
                sides.append((box, bl))
            self.groups = [bl for _, bl in sides]
            sides[0][1].addStretch(1)
            sides[2][1].insertStretch(0, 1)
            lay.addWidget(sides[0][0], 1)
            lay.addWidget(sides[1][0], 0)
            lay.addWidget(sides[2][0], 1)
        else:
            for b in (self.back, self.play, self.next, self.dj, self.djskip, self.tune):
                lay.addWidget(b, 0, Qt.AlignVCenter)

        self.popup = DjSettingsPopup(state, self)
        self.shuf.clicked.connect(state.toggle_shuffle)
        self.repeat.clicked.connect(state.cycle_repeat)
        self.heart.clicked.connect(lambda: state.toggle_favorite())
        self.back.clicked.connect(state.back)
        self.play.clicked.connect(state.toggle)
        self.next.clicked.connect(state.next)
        self.djskip.clicked.connect(state.dj_skip)
        self.reseed.clicked.connect(state.dj_reseed)
        self.dj.clicked.connect(lambda: (state.dj_button(), self.dj.setChecked(state.dj_on)))
        self.tune.clicked.connect(lambda: self.popup.show_above(self.tune))

        if not state.dj_enabled:
            for b in (self.dj, self.djskip, self.reseed, self.tune):
                b.hide()

        state.playback_state_changed.connect(self._sync)
        state.mode_changed.connect(self._sync)
        state.track_changed.connect(self._sync)
        state.stats_changed.connect(self._sync)
        self._sync()

    def set_compact(self, compact: bool):
        for bl in getattr(self, "groups", []):
            bl.setSpacing(5 if compact else 9)
        self.layout().setSpacing(6 if compact else 0)

    def _sync(self, *_):
        playing = self.state.is_playing()
        dj_allowed = self.state.dj_enabled
        dj_on = self.state.dj_on and dj_allowed
        self.play.set_icon("pause" if playing else "play")
        self.dj.setVisible(dj_allowed)
        self.tune.setVisible(dj_allowed)
        self.dj.setChecked(dj_on)
        # Progressive disclosure: only show DJ-only skip/reseed controls when DJ is active
        self.djskip.setVisible(dj_on)
        if self._big:
            self.reseed.setVisible(dj_on)
        self.shuf.setChecked(self.state.shuffle)
        rm = self.state.repeat_mode
        self.repeat.set_icon("repeat_one" if rm == "one" else "repeat")
        self.repeat.setChecked(rm != "off")
        self.repeat.setToolTip({"off": "Repeat: off", "all": "Repeat: all", "one": "Repeat: one"}[rm])
        fav = self.state.is_favorite(self.state.current())
        self.heart.setChecked(fav)
        self.heart.set_icon("heart_filled" if fav else "heart")


class ModeChips(QWidget):
    """Quiet, refined playback context line above the track title (no redundant orphan badges)."""

    def __init__(self):
        super().__init__()
        self.modes: dict[str, bool] = {
            "DJ": False,
            "SHUFFLE": False,
            "REPEAT": False,
            "LIBRARY": False,
            "SYNCED LYRICS": False,
            "LYRICS": False,
        }
        self.info = ""
        self.accent = QColor(theme.AQUA)
        self.setFixedHeight(20)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        parts: list[str] = []
        t = theme.active_theme()
        if self.modes.get("DJ"):
            parts.append("AI DJ")
        if self.modes.get("LIBRARY"):
            parts.append("Library Shuffle")
        elif self.modes.get("SHUFFLE"):
            parts.append("Shuffle")
        if self.modes.get("REPEAT"):
            parts.append("Repeat")
        if self.info:
            parts.append(self.info)
        if not parts:
            parts.append("Now Playing")
        text = "   ·   ".join(parts)
        f = theme.body_font(11, QFont.DemiBold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 0.4)
        p.setFont(f)
        p.setPen(self.accent.lighter(120) if (self.modes.get("DJ") and not t.is_light) else (QColor(t.accent) if self.modes.get("DJ") else QColor(t.muted)))
        fm = QFontMetrics(f)
        p.drawText(
            QRectF(0, 0, self.width(), self.height()),
            Qt.AlignLeft | Qt.AlignVCenter,
            fm.elidedText(text, Qt.ElideRight, max(10, self.width())),
        )


def remove_rect(row: QRectF) -> QRectF:
    r = row.adjusted(4, 2, -4, -2)
    return QRectF(r.right() - 30, r.center().y() - 12, 24, 24)


class QueueListWidget(QListWidget):
    """Drag-to-reorder queue list that notifies PlayerState when items move and detects empty-area clicks.
    Rows marked removable get an x on the right that drops them from the queue."""

    reordered = Signal(int, int)
    empty_clicked = Signal()
    remove_clicked = Signal(int)

    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(16)
        self.smooth = SmoothScroll(self, step=90)
        self._drag_row = -1
        self._pressed_empty = False
        self._empty_clickable = True
        self.x_hover = -1
        self.viewport().setMouseTracking(True)

    def _x_row(self, pos: QPoint) -> int:
        it = self.itemAt(pos)
        if it is None:
            return -1
        meta = it.data(Qt.UserRole + 1)
        if not meta or not meta.get("removable"):
            return -1
        rect = QRectF(self.visualItemRect(it))
        return self.row(it) if remove_rect(rect).adjusted(-3, -3, 3, 3).contains(QPointF(pos)) else -1

    def leaveEvent(self, e):
        if self.x_hover != -1:
            self.x_hover = -1
            self.viewport().update()
        super().leaveEvent(e)

    def set_empty_clickable(self, enabled: bool):
        self._empty_clickable = enabled
        if not enabled:
            self.viewport().unsetCursor()

    def _is_song_at(self, pos: QPoint) -> bool:
        it = self.itemAt(pos)
        return it is not None and bool(it.flags() & Qt.ItemIsEnabled)

    def mouseMoveEvent(self, e):
        xr = self._x_row(e.position().toPoint())
        if xr != self.x_hover:
            self.x_hover = xr
            self.viewport().update()
        if xr >= 0:
            self.viewport().setCursor(Qt.PointingHandCursor)
            super().mouseMoveEvent(e)
            return
        if self._empty_clickable:
            self.viewport().setCursor(
                Qt.ArrowCursor if self._is_song_at(e.position().toPoint()) else Qt.PointingHandCursor
            )
        super().mouseMoveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            xr = self._x_row(e.position().toPoint())
            if xr >= 0:
                self.x_hover = -1
                self.remove_clicked.emit(xr)
                e.accept()
                return
        if e.button() == Qt.LeftButton and self._empty_clickable and not self._is_song_at(e.position().toPoint()):
            self._pressed_empty = True
            e.accept()
            return
        self._pressed_empty = False
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self._x_row(e.position().toPoint()) >= 0:
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def mouseReleaseEvent(self, e):
        if self._pressed_empty and e.button() == Qt.LeftButton:
            self._pressed_empty = False
            if self._empty_clickable and not self._is_song_at(e.position().toPoint()):
                self.empty_clicked.emit()
                e.accept()
                return
        self._pressed_empty = False
        super().mouseReleaseEvent(e)

    def startDrag(self, actions):
        self._drag_row = self.currentRow()
        super().startDrag(actions)

    def dropEvent(self, e):
        src = self._drag_row
        super().dropEvent(e)
        dst = self.currentRow()
        if src >= 0 and dst >= 0 and src != dst:
            self.reordered.emit(src, dst)


class _FlipHeaderBar(QFrame):
    """Full-width clickable header bar on the back of the cover: click anywhere to flip back."""

    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("FlipHeaderBar")
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click anywhere on this bar to flip back to album cover")
        self._hovered = False
        self._pressed = False
        self.apply_style()

    def apply_style(self):
        t = theme.active_theme()
        rad = 13 if not t.glossy else 19
        bd = t.accent if self._hovered else ("rgba(0,0,0,22)" if t.is_light else "rgba(255,255,255,22)")
        bg = t.header_bar_hover if self._hovered else t.header_bar_bg
        self.setStyleSheet(
            f"#FlipHeaderBar {{ background: {bg}; border: none; border-bottom: 1px solid {bd};"
            f" border-top-left-radius: {rad}px; border-top-right-radius: {rad}px; }}"
        )

    def enterEvent(self, e):
        self._hovered = True
        self.apply_style()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hovered = False
        self.apply_style()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._pressed = True
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if self._pressed and e.button() == Qt.LeftButton:
            self._pressed = False
            if self.rect().contains(e.position().toPoint()):
                self.clicked.emit()
            e.accept()
            return
        self._pressed = False
        super().mouseReleaseEvent(e)


class _CoverTrackDelegate(QStyledItemDelegate):
    """Apple Cover Flow back-side track row: crisp elision, right-aligned badge/time, zero overflow."""

    def sizeHint(self, option, index):
        meta = index.data(Qt.UserRole + 1)
        has_sub = bool(meta and meta.get("sub"))
        return QSize(0, 46 if has_sub else 34)

    def paint(self, p: QPainter, option, index):
        meta = index.data(Qt.UserRole + 1)
        if not meta:
            super().paint(p, option, index)
            return
        t = theme.active_theme()
        ac = QColor(t.accent)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        r = QRectF(option.rect).adjusted(4, 2, -4, -2)
        hovered = bool(option.state & QStyle.State_MouseOver)
        selected = bool(option.state & QStyle.State_Selected)
        is_cur = bool(meta.get("cur"))
        is_past = bool(meta.get("past"))

        if selected or is_cur or hovered:
            bg_path = QPainterPath()
            bg_path.addRoundedRect(r, 10, 10)
            if is_cur:
                p.fillPath(bg_path, shade(ac, 36 if t.is_light else 30))
                p.setPen(QPen(shade(ac, 110 if t.is_light else 75), 1))
                p.drawPath(bg_path)
            elif hovered or selected:
                p.fillPath(bg_path, QColor(255, 255, 255, 110) if t.is_light else QColor(255, 255, 255, 16))

        # Subtle hairline divider
        p.setPen(QPen(QColor(0, 0, 0, 18) if t.is_light else QColor(255, 255, 255, 10), 1))
        p.drawLine(QPointF(r.left() + 10, option.rect.bottom()), QPointF(r.right() - 10, option.rect.bottom()))

        prefix = meta.get("prefix", "")
        title = meta.get("title", "")
        sub = meta.get("sub", "")
        right = meta.get("right", "")
        right_pill = bool(meta.get("right_pill"))
        removable = bool(meta.get("removable"))
        x_hot = removable and getattr(option.widget, "x_hover", -1) == index.row()
        if removable:
            xr = remove_rect(QRectF(option.rect))
            if x_hot:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 90, 110, 46 if t.is_light else 60))
                p.drawEllipse(xr.center(), 11, 11)
            xc = QColor("#e0384f") if x_hot else (QColor(t.muted) if hovered else QColor(t.faint))
            p.setPen(QPen(xc, 1.6, Qt.SolidLine, Qt.RoundCap))
            c = xr.center()
            a = 4.2
            p.drawLine(QPointF(c.x() - a, c.y() - a), QPointF(c.x() + a, c.y() + a))
            p.drawLine(QPointF(c.x() - a, c.y() + a), QPointF(c.x() + a, c.y() - a))
            r = r.adjusted(0, 0, -30, 0)

        rf = theme.body_font(10 if right_pill else 12, QFont.DemiBold if right_pill else QFont.Normal)
        rfm = QFontMetrics(rf)
        rw = (rfm.horizontalAdvance(right) + (18 if right_pill else 8)) if right else 0

        pad_l = 10.0
        pref_w = 28.0 if prefix else 0.0
        text_left = r.left() + pad_l + pref_w
        text_w = max(24.0, r.right() - 10.0 - rw - text_left)

        if prefix:
            pf = theme.body_font(12, QFont.Bold if is_cur else QFont.DemiBold)
            p.setFont(pf)
            p.setPen(ac if is_cur else QColor(t.muted))
            p.drawText(QRectF(r.left() + pad_l, r.top(), pref_w - 4, r.height()), Qt.AlignLeft | Qt.AlignVCenter, prefix)

        tf = theme.body_font(13, QFont.DemiBold if is_cur else QFont.Medium)
        p.setFont(tf)
        tfm = QFontMetrics(tf)
        p.setPen(ac if is_cur else QColor(t.faint if is_past else t.text))
        if sub:
            tr = QRectF(text_left, r.top() + 4, text_w, 19)
            p.drawText(tr, Qt.AlignLeft | Qt.AlignVCenter, tfm.elidedText(title, Qt.ElideRight, int(text_w)))
            sf = theme.body_font(11)
            p.setFont(sf)
            sfm = QFontMetrics(sf)
            p.setPen(QColor(t.faint if is_past else t.muted))
            sr = QRectF(text_left, r.top() + 23, text_w, 16)
            p.drawText(sr, Qt.AlignLeft | Qt.AlignVCenter, sfm.elidedText(sub, Qt.ElideRight, int(text_w)))
        else:
            p.drawText(
                QRectF(text_left, r.top(), text_w, r.height()),
                Qt.AlignLeft | Qt.AlignVCenter,
                tfm.elidedText(title, Qt.ElideRight, int(text_w)),
            )

        if right:
            p.setFont(rf)
            rr = QRectF(r.right() - 8.0 - rw, r.center().y() - 10.0, rw, 20.0)
            if right_pill:
                pp = QPainterPath()
                pp.addRoundedRect(rr, 10, 10)
                p.fillPath(pp, shade(ac, 32 if t.is_light else 24))
                p.setPen(QPen(shade(ac, 110 if t.is_light else 70), 1))
                p.drawPath(pp)
                p.setPen(QColor(t.accent_deep) if t.is_light else ac)
                p.drawText(rr, Qt.AlignCenter, right)
            else:
                p.setPen(ac if is_cur else QColor(t.muted))
                p.drawText(rr, Qt.AlignRight | Qt.AlignVCenter, right)
        p.restore()


class CoverBackPanel(QFrame):
    """Back side of the flippable album cover — also reusable as a standalone or swappable Queue panel."""

    flip_back = Signal()

    def __init__(self, state: PlayerState, standalone: bool = False):
        super().__init__()
        self.state = state
        self._standalone = standalone
        self._swap_hint: str | None = None
        self.setObjectName("StandaloneQueue" if standalone else "Glass")
        if standalone:
            self.setStyleSheet("#StandaloneQueue { background: transparent; border: none; }")
        self._mode = "queue"  # "dj", "album", "queue"
        self._album_ids: list[int] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 10)
        lay.setSpacing(6)

        # Entire top bar flips back to the cover (or swaps Lyrics/Queue in Apple theme)
        self.header_bar = _FlipHeaderBar()
        self.header_bar.clicked.connect(self._on_header_click)
        hl = QHBoxLayout(self.header_bar)
        hl.setContentsMargins(16, 10, 14, 10)
        hl.setSpacing(10)

        self.chev = QLabel()
        self.chev.setPixmap(theme.icon_pixmap("back", theme.AQUA, 15))
        self.chev.setAttribute(Qt.WA_TransparentForMouseEvents)
        hl.addWidget(self.chev, 0, Qt.AlignVCenter)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(1)
        self.heading = QLabel("Up Next")
        self.heading.setFont(theme.body_font(13, QFont.DemiBold))
        self.heading.setStyleSheet(f"color: {theme.TEXT}; background: transparent;")
        self.heading.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.sub = QLabel("")
        self.sub.setFont(theme.body_font(11))
        self.sub.setStyleSheet(f"color: {theme.MUTED}; background: transparent;")
        self.sub.setAttribute(Qt.WA_TransparentForMouseEvents)
        title_col.addWidget(self.heading)
        title_col.addWidget(self.sub)
        hl.addLayout(title_col, 1)

        self.reroll_btn = QPushButton("Re-roll")
        self.reroll_btn.setObjectName("MiniChip")
        self.reroll_btn.setCursor(Qt.PointingHandCursor)
        self.reroll_btn.setToolTip("Generate a fresh set of upcoming DJ picks")
        self.reroll_btn.clicked.connect(state.reroll_dj_lookahead)
        hl.addWidget(self.reroll_btn, 0, Qt.AlignVCenter)

        self.flip_hint = QLabel("Cover")
        self.flip_hint.setFont(theme.body_font(11, QFont.DemiBold))
        self.flip_hint.setStyleSheet(f"color: {theme.MUTED}; background: transparent; padding-left: 4px;")
        self.flip_hint.setAttribute(Qt.WA_TransparentForMouseEvents)
        hl.addWidget(self.flip_hint, 0, Qt.AlignVCenter)
        lay.addWidget(self.header_bar)

        self.list = QueueListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setItemDelegate(_CoverTrackDelegate(self.list))
        self.list.setStyleSheet("QListWidget { padding: 0 8px; } QListWidget::item { padding: 0; margin: 0; }")
        self.list.itemDoubleClicked.connect(self._activated)
        self.list.reordered.connect(self._reordered)
        self.list.empty_clicked.connect(self._on_header_click)
        self.list.remove_clicked.connect(self._remove_row)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.list, 1)

        self._bg_pressed = False
        if standalone:
            self.set_swap_mode(None)
        else:
            self.setCursor(Qt.PointingHandCursor)

        state.queue_changed.connect(self.refresh)
        state.track_changed.connect(lambda _: self.refresh())
        state.dj_lookahead_changed.connect(self.refresh)
        state.mode_changed.connect(self.refresh)
        self.refresh()

    def _can_flip(self) -> bool:
        return (not self._standalone) or (self._swap_hint is not None)

    def _on_header_click(self):
        if self._can_flip():
            self.flip_back.emit()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._can_flip():
            self._bg_pressed = True
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        if self._bg_pressed and e.button() == Qt.LeftButton:
            self._bg_pressed = False
            if self._can_flip() and self.rect().contains(e.position().toPoint()):
                self.flip_back.emit()
            e.accept()
            return
        self._bg_pressed = False
        super().mouseReleaseEvent(e)

    def set_swap_mode(self, swap_hint: str | None):
        """Configure standalone header: None = static Queue header; str = clickable swap bar."""
        self._swap_hint = swap_hint
        if self._standalone:
            clickable = swap_hint is not None
            self.chev.setVisible(False)
            self.flip_hint.setVisible(clickable)
            self.list.set_empty_clickable(clickable)
            self.setCursor(Qt.PointingHandCursor if clickable else Qt.ArrowCursor)
            if clickable:
                self.flip_hint.setText(swap_hint)
                self.header_bar.setCursor(Qt.PointingHandCursor)
                self.header_bar.setToolTip("Click header or empty space to switch between Queue and Lyrics")
            else:
                self.header_bar.setCursor(Qt.ArrowCursor)
                self.header_bar.setToolTip("")

    def refresh_theme(self):
        t = theme.active_theme()
        self.header_bar.apply_style()
        if self._standalone and self._swap_hint is None:
            self.header_bar.setStyleSheet(
                f"#FlipHeaderBar {{ background: transparent; border: none; border-bottom: 1px solid rgba(90,105,125,70); }}"
            )
        self.chev.setPixmap(theme.icon_pixmap("back", t.accent, 15))
        self.heading.setFont(theme.body_font(13, QFont.DemiBold))
        self.sub.setFont(theme.body_font(11))
        self.flip_hint.setFont(theme.body_font(11, QFont.DemiBold))
        self.heading.setStyleSheet(f"color: {t.text}; background: transparent;")
        self.sub.setStyleSheet(f"color: {t.muted}; background: transparent;")
        self.flip_hint.setStyleSheet(f"color: {t.accent if self._swap_hint else t.muted}; background: transparent; padding-left: 4px;")
        self.list.viewport().update()

    def _add_row(self, payload, prefix: str, title: str, sub: str = "", right: str = "",
                 *, cur: bool = False, past: bool = False, right_pill: bool = False, removable: bool = False):
        it = QListWidgetItem(title)
        it.setData(Qt.UserRole, payload)
        it.setData(Qt.UserRole + 1, {
            "prefix": prefix,
            "title": title,
            "sub": sub,
            "right": right,
            "cur": cur,
            "past": past,
            "right_pill": right_pill,
            "removable": removable,
        })
        self.list.addItem(it)

    def refresh(self):
        s = self.state
        cur = s.current()
        self.list.blockSignals(True)
        self.list.clear()
        self._album_ids = []

        if s.dj_on:
            self._mode = "dj"
            self.list.setDragEnabled(False)
            self.heading.setText("Up Next · AI DJ")
            self.sub.setText("Double-click any pick to play now")
            self.reroll_btn.setVisible(True)

            if cur is not None and cur in s.tracks:
                t = s.tracks[cur]
                self._add_row(("cur", cur), ">", t.title, t.artist or "Unknown artist", fmt_time(t.duration), cur=True)

            upcoming_manual = s.queue[s.pos + 1 :] if s.pos >= 0 else []
            for offset, tid in enumerate(upcoming_manual, start=1):
                t = s.tracks.get(tid)
                if not t:
                    continue
                self._add_row(("queue", s.pos + offset, tid), f"{offset}", t.title, t.artist or "Unknown artist", fmt_time(t.duration),
                              removable=True)

            for rank, (tid, reason) in enumerate(s.dj_lookahead, start=1):
                t = s.tracks.get(tid)
                if not t:
                    continue
                badge = f"{reason.vibe_pct}% match"
                self._add_row(("lookahead", tid), f"+{rank}", t.title, t.artist or "Unknown artist", badge, right_pill=True,
                              removable=True)

            if self.list.count() == 0:
                empty = QListWidgetItem("Press DJ to start an AI mix")
                empty.setFlags(Qt.NoItemFlags)
                empty.setForeground(QColor(theme.FAINT))
                self.list.addItem(empty)
        else:
            alb = s.album_of.get(cur) if cur is not None else None
            use_album = alb is not None and (
                len(s.queue) <= 1 or (s.mode == "album" and set(s.queue).issubset(set(alb.track_ids)))
            )
            self.reroll_btn.setVisible(False)
            if use_album and alb is not None:
                self._mode = "album"
                self.list.setDragEnabled(False)
                self._album_ids = list(alb.track_ids)
                self.heading.setText(alb.title)
                self.sub.setText(f"{alb.artist}  ·  {len(alb.track_ids)} tracks")
                for idx, tid in enumerate(alb.track_ids):
                    t = s.tracks.get(tid)
                    if not t:
                        continue
                    is_cur = tid == cur
                    num = t.track_no or (idx + 1)
                    self._add_row(("album", idx, tid), ">" if is_cur else f"{num:02d}", t.title, "", fmt_time(t.duration), cur=is_cur)
            elif s.queue:
                self._mode = "queue"
                self.list.setDragEnabled(True)
                self.heading.setText("Up Next · Queue")
                self.sub.setText(f"{len(s.queue)} tracks  ·  Drag to reorder")
                for idx, tid in enumerate(s.queue):
                    t = s.tracks.get(tid)
                    if not t:
                        continue
                    is_cur = idx == s.pos
                    self._add_row(
                        ("queue", idx, tid),
                        ">" if is_cur else f"{idx + 1}",
                        t.title,
                        t.artist or "Unknown artist",
                        fmt_time(t.duration),
                        cur=is_cur,
                        past=idx < s.pos,
                        removable=idx > s.pos,
                    )
            else:
                self._mode = "queue"
                self.list.setDragEnabled(False)
                self.heading.setText("Up Next")
                self.sub.setText("Nothing queued yet")
                empty = QListWidgetItem("Play an album, playlist, or press DJ")
                empty.setFlags(Qt.NoItemFlags)
                empty.setForeground(QColor(theme.FAINT))
                self.list.addItem(empty)

        self.list.blockSignals(False)

    def _activated(self, it: QListWidgetItem):
        data = it.data(Qt.UserRole)
        if not data:
            return
        kind = data[0]
        if kind == "queue":
            self.state.jump_to_queue(data[1])
        elif kind == "lookahead":
            tid = data[1]
            if tid in self.state.tracks:
                self.state.play_next([tid])
                self.state.next(auto=True)
        elif kind == "album":
            idx = data[1]
            if self._album_ids and 0 <= idx < len(self._album_ids):
                self.state.play_list(self._album_ids, start=idx, mode="album")

    def _remove_row(self, row: int):
        it = self.list.item(row)
        data = it.data(Qt.UserRole) if it else None
        if not data:
            return
        if data[0] == "queue":
            self.state.remove_from_queue([data[1]])
        elif data[0] == "lookahead":
            self.state.remove_dj_pick(data[1])

    def _reordered(self, src: int, dst: int):
        if self._mode == "queue":
            self.state.move_queue_item(src, dst)

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        data = it.data(Qt.UserRole) if it else None
        if not data:
            return
        tid = data[-1]
        if not isinstance(tid, int) or tid not in self.state.tracks:
            return
        if data[0] == "queue" and data[1] != self.state.pos:
            idx = data[1]
            m = QMenu(self)
            m.addAction(theme.icon("play"), "Play now", lambda: self.state.jump_to_queue(idx))
            m.addAction(theme.icon("trash", "#ff7a8a"), "Remove from queue", lambda: self.state.remove_from_queue([idx]))
            m.addSeparator()
            m.addAction(
                theme.icon("dj", theme.AQUA),
                "Track options…",
                lambda: track_menu(self.state, [tid], self, self.list.viewport().mapToGlobal(pos)),
            )
            m.exec(self.list.viewport().mapToGlobal(pos))
        else:
            track_menu(self.state, [tid], self, self.list.viewport().mapToGlobal(pos))


class FlippableCover(QWidget):
    """Album cover on the front; click to 3D-flip smoothly to reveal the queue / album tracklist."""

    def __init__(self, state: PlayerState):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(200, 200)
        self._flipped = False
        self._angle = 0.0
        self._front_snap: QPixmap | None = None
        self._back_snap: QPixmap | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        self.front = CoverArt(0.18, tilt=True, clickable=True)
        self.front.setToolTip("Click cover to flip over and view queue / album tracks")
        self.back = CoverBackPanel(state)
        self.stack.addWidget(self.front)
        self.stack.addWidget(self.back)
        lay.addWidget(self.stack)

        self.front.clicked.connect(self.flip)
        self.back.flip_back.connect(self.flip)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(240)
        self._anim.setEasingCurve(QEasingCurve.InOutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self._anim.finished.connect(self._on_anim_done)

    def set_image(self, img: QImage | None):
        self.front.set_image(img)

    def set_accent(self, c: QColor):
        self.front.set_accent(c)

    def flip(self):
        if self._anim.state() == QVariantAnimation.Running:
            return
        self._front_snap = self.front.grab()
        self._back_snap = self.back.grab()
        self._flipped = not self._flipped
        self.stack.hide()
        self._anim.setStartValue(0.0 if self._flipped else 180.0)
        self._anim.setEndValue(180.0 if self._flipped else 0.0)
        self._anim.start()

    def _on_anim(self, val):
        self._angle = float(val)
        self.update()

    def _on_anim_done(self):
        self.stack.setCurrentIndex(1 if self._flipped else 0)
        self.stack.show()
        self._front_snap = None
        self._back_snap = None
        self.update()

    def paintEvent(self, _):
        if self._anim.state() != QVariantAnimation.Running:
            return
        snap = self._front_snap if self._angle < 90.0 else self._back_snap
        if snap is None or snap.isNull():
            return
        rot = self._angle if self._angle < 90.0 else self._angle - 180.0
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        tr = QTransform()
        tr.translate(cx, cy)
        tr.rotate(rot, Qt.YAxis)
        tr.translate(-cx, -cy)
        p.setTransform(tr)
        p.drawPixmap(0, 0, snap)


class PanelDeck(QWidget):
    """Lyrics and Up Next share one panel. With no lyrics for the track, Up Next takes the space."""

    def __init__(self, lyrics: QWidget, queue: QWidget):
        super().__init__()
        self.lyrics_view, self.queue_view = lyrics, queue
        self.pref = "lyrics"
        self.has_lyrics = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.tabs = QWidget()
        tl = QHBoxLayout(self.tabs)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(6)
        self.lyr_btn = BlobButton("note", 30, "Lyrics", checkable=True)
        self.next_btn = BlobButton("queue", 30, "Up Next", checkable=True)
        for b in (self.lyr_btn, self.next_btn):
            b.role = "tab"
            tl.addWidget(b)
        tl.addStretch(1)
        self.lyr_btn.clicked.connect(lambda: self._pick("lyrics"))
        self.next_btn.clicked.connect(lambda: self._pick("queue"))
        self.extra = QHBoxLayout()
        self.extra.setContentsMargins(0, 0, 0, 0)
        tl.addLayout(self.extra)
        lay.addWidget(self.tabs)
        if hasattr(queue, "heading"):
            queue.heading.hide()
            queue.header_bar.setStyleSheet("#FlipHeaderBar { background: transparent; border: none; }")
            queue.header_bar.layout().setContentsMargins(8, 0, 8, 4)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.adopt()

    def adopt(self):
        for w in (self.lyrics_view, self.queue_view):
            if self.stack.indexOf(w) < 0:
                self.stack.addWidget(w)
        self._sync()

    def _pick(self, which: str):
        self.pref = which
        self._sync()

    def set_has_lyrics(self, has: bool):
        self.has_lyrics = has
        self._sync()

    def showing(self) -> str:
        return "lyrics" if self.has_lyrics and self.pref == "lyrics" else "queue"

    def _sync(self):
        cur = self.showing()
        self.stack.setCurrentWidget(self.lyrics_view if cur == "lyrics" else self.queue_view)
        self.lyr_btn.setChecked(cur == "lyrics")
        self.next_btn.setChecked(cur == "queue")
        self.lyr_btn.setEnabled(self.has_lyrics)
        label = "Lyrics" if self.has_lyrics else "No lyrics"
        if self.lyr_btn.text() != label:
            self.lyr_btn.setText(label)
            fm = QFontMetrics(theme.body_font(max(10, int((self.lyr_btn.d - 4) * 0.32)), QFont.DemiBold))
            self.lyr_btn.setFixedWidth(self.lyr_btn.d + fm.horizontalAdvance(label) + 22)
        self.lyr_btn.setToolTip("" if self.has_lyrics else "No lyrics found for this track")


class NowPlayingPage(QWidget):
    faceplate_requested = Signal()

    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.accent = QColor(theme.AQUA)
        self.ambient: QImage | None = None
        self._last_specs: AudioSpecs | None = None
        self._apple_show_queue = False
        root = self.root = QVBoxLayout(self)
        root.setContentsMargins(46, 28, 46, 20)
        root.setSpacing(18)

        self.cover = FlippableCover(state)
        self.chips = ModeChips()
        self.title = QLabel("Nothing playing")
        self.title.setFont(theme.body_font(26, QFont.DemiBold))
        self.title.setWordWrap(True)
        self.title.setMaximumHeight(76)
        self.title.setStyleSheet(f"color: {theme.TEXT};")

        empty_sub = "Press DJ and let the music pick itself" if state.dj_enabled else "Pick a song from Albums or Playlists"
        self.artist_btn = QPushButton(empty_sub)
        self.artist_btn.setObjectName("LinkBtn")
        self.artist_btn.setFont(theme.body_font(17, QFont.DemiBold))
        self.artist_btn.setCursor(Qt.PointingHandCursor)
        self.artist_btn.clicked.connect(self._jump_artist)

        self.album_btn = QPushButton("")
        self.album_btn.setObjectName("LinkBtn")
        self.album_btn.setFont(theme.body_font(13))
        self.album_btn.setStyleSheet(f"color: {theme.MUTED};")
        self.album_btn.setCursor(Qt.PointingHandCursor)
        self.album_btn.clicked.connect(self._jump_album)

        self.specs_lbl = QLabel("")
        self.specs_lbl.setFont(theme.display_font(9, 1.0))
        self.specs_lbl.setStyleSheet(f"color: {theme.MUTED};")
        self.dj_match_lbl = QLabel("")
        self.dj_match_lbl.setFont(theme.display_font(9, 1.0))
        self.dj_match_lbl.setStyleSheet(f"color: {theme.AQUA};")
        self.dj_match_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.vis = Visualizer(lambda: state.position())
        self.vis.setFixedHeight(108)
        self.vis.set_style(str(state.settings.value("visualizer", "bars")))
        self.vis.style_changed.connect(lambda st: state.settings.setValue("visualizer", st))
        self.beat = BeatMeter(self.vis)

        self.lyrics = LyricsView(lambda: state.position())
        self.lyrics.seek_requested.connect(state.seek)

        # Dedicated side Queue panel (used by Liquid Metal's right pod and Apple's click-to-swap card)
        self.side_queue = CoverBackPanel(state, standalone=True)
        self.side_queue.flip_back.connect(self._toggle_apple_right)
        self.side_queue.set_swap_mode(None)
        self.deck = PanelDeck(self.lyrics, self.side_queue)

        # Clickable header for Lyrics side of Apple's Lyrics/Queue swap card
        self.apple_lyrics_bar = _FlipHeaderBar()
        self.apple_lyrics_bar.clicked.connect(self._toggle_apple_right)
        albl = QHBoxLayout(self.apple_lyrics_bar)
        albl.setContentsMargins(16, 10, 14, 10)
        self._apple_lyr_title = QLabel("Lyrics")
        self._apple_lyr_title.setFont(theme.body_font(13, QFont.DemiBold))
        self._apple_lyr_title.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._apple_lyr_hint = QLabel("Queue  ›")
        self._apple_lyr_hint.setFont(theme.body_font(11, QFont.DemiBold))
        self._apple_lyr_hint.setAttribute(Qt.WA_TransparentForMouseEvents)
        albl.addWidget(self._apple_lyr_title)
        albl.addStretch(1)
        albl.addWidget(self._apple_lyr_hint)
        self.apple_lyrics_bar.hide()

        self._apple_right_stack: QStackedWidget | None = None
        self._specs_pod: QWidget | None = None
        self.compact: bool | None = None
        self.body: QWidget | None = None

        self.pos = QLabel("0:00")
        self.dur = QLabel("0:00")
        self.seek = SeekBar()

        self.mute_btn = QToolButton()
        self.mute_btn.setFixedSize(28, 28)
        self.mute_btn.setCursor(Qt.PointingHandCursor)
        self.mute_btn.setToolTip("Mute / Unmute (M)")
        self.mute_btn.setStyleSheet("QToolButton { border: none; background: transparent; }")
        self.mute_btn.clicked.connect(state.toggle_mute)

        self.vol = VolumeSlider()
        self.vol.setValue(int(round(state.volume * 100)))
        self.vol.valueChanged.connect(lambda v: state.set_volume(v / 100.0))

        self.mini_btn = BlobButton("mini", 34, tip="Popup Mini-Player")
        self.mini_btn.clicked.connect(self.faceplate_requested.emit)

        self.transport = Transport(state, big=True, right=(self.mute_btn, self.vol, self.mini_btn))
        self._arrange(False)

        state.position_changed.connect(self._pos)
        state.duration_changed.connect(lambda d: (self.seek.setRange(0, d), self.dur.setText(fmt_time(d / 1000))))
        state.playback_state_changed.connect(self._on_playback_state)
        state.volume_changed.connect(self._sync_volume)
        self.seek.seeked.connect(state.seek)
        state.track_changed.connect(self._track)
        state.mode_changed.connect(self._modes)
        state.spectrum_ready.connect(lambda tid, f: tid == state.current() and self.vis.set_frames(f))
        state.lyrics_ready.connect(self._lyrics)
        state.audio_specs_ready.connect(self._on_specs)
        state.dj_reason_changed.connect(self._on_dj_reason)
        state.covers.ready.connect(self._cover_ready)
        self._sync_volume(state.volume, state.muted)
        self._apply_accent(None)
        self._refresh_info_line()

    def _jump_artist(self):
        cur = self.state.current()
        t = self.state.tracks.get(cur) if cur is not None else None
        if t and t.artist:
            self.state.navigate_artist.emit(t.artist)

    def _jump_album(self):
        cur = self.state.current()
        alb = self.state.album_of.get(cur) if cur is not None else None
        if alb is not None:
            self.state.navigate_album.emit(alb)

    def _on_playback_state(self, st):
        playing = st == QMediaPlayer.PlayingState
        self.vis.set_playing(playing)
        self.lyrics.set_playing(playing)

    def _sync_volume(self, vol: float, muted: bool):
        self.vol.blockSignals(True)
        self.vol.setValue(int(round(vol * 100)))
        self.vol.blockSignals(False)
        self.vol.update()
        ic = "mute" if (muted or vol <= 0.001) else "volume"
        _, sub = theme.skin().frame_ink("console")
        self.mute_btn.setIcon(theme.icon(ic, "#ff5a6e" if muted else sub.name(), size=18))

    def _toggle_apple_right(self):
        self._apple_show_queue = not self._apple_show_queue
        if self._apple_right_stack is not None:
            self._apple_right_stack.setCurrentIndex(1 if self._apple_show_queue else 0)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        compact = self.width() < 980
        if compact != self.compact:
            self._arrange(compact)

    def _arrange(self, compact: bool):
        sk = theme.skin()
        self.compact = compact
        self._specs_pod = None
        self._apple_right_stack = None
        persistent = (
            self.cover, self.chips, self.title, self.artist_btn, self.album_btn,
            self.specs_lbl, self.dj_match_lbl, self.vis, self.beat, self.deck,
            self.apple_lyrics_bar, self.seek, self.pos, self.dur, self.transport,
        )
        for w in persistent:
            w.setParent(self)
            w.hide()
        self.deck.adopt()
        for w in (self.cover, self.title, self.artist_btn, self.album_btn, self.deck):
            w.show()
        self.vis.setVisible(sk.show_vis)
        self.beat.setVisible(False)
        self.beat.setFixedHeight(sk.beat_height)
        self.beat.pulse_targets = [self.transport.play]
        self.title.setWordWrap(True)
        self.title.setMaximumHeight(16777215)
        self.vis.setMinimumHeight(40)
        self.vis.setMaximumHeight(16777215)
        self.cover.setMinimumSize(200, 200)
        self.cover.setMaximumSize(16777215, 16777215)
        self.seek.setFixedHeight(sk.seek_height)
        self.vol.apply_skin()
        self.root.setContentsMargins(0, 0, 0, 0)
        self.root.setSpacing(0)

        holder = QWidget()
        for w in (self.title, self.specs_lbl, self.dj_match_lbl, self.pos, self.dur, self.artist_btn, self.album_btn):
            w.setGraphicsEffect(None)
        sk.style_now_playing(self, compact)
        sk.layout_player(self, holder, compact)
        self.transport.set_compact(compact)
        old = self.body
        self.root.insertWidget(0, holder, 1)
        self.body = holder
        if old is not None:
            old.hide()
            old.setParent(None)
            old.deleteLater()
        self._refresh_info_line()
        self.vis.place_overlay()
        self.update()

    def _pos(self, ms):
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
        self.pos.setText(fmt_time(ms / 1000))

    def _track(self, tid):
        t = self.state.tracks.get(tid)
        if t is None:
            return
        a = self.state.album_of.get(tid)
        self.title.setText(t.title)
        self.artist_btn.setText(t.artist or "Unknown artist")
        self.album_btn.setText("  ·  ".join(str(x) for x in (t.album, t.year) if x))
        self.vis.set_frames(None)
        self.lyrics.set_lyrics([], [])
        self._last_specs = self.state.specs_cache.get(tid)
        self.chips.modes["SYNCED LYRICS"] = self.chips.modes["LYRICS"] = False
        img = self.state.covers.get(a, 600) if a else None
        self.cover.set_image(img)
        self._apply_accent(img)
        self._modes()
        self._refresh_info_line()

    def _on_specs(self, tid: int, specs: AudioSpecs):
        if tid == self.state.current():
            self._last_specs = specs
            self._refresh_info_line()

    def _on_dj_reason(self, _reason: DJPickReason | None):
        self._refresh_info_line()

    def _refresh_info_line(self):
        s = self.state
        left = self._last_specs.lcd_summary() if self._last_specs is not None else ""
        right = s.dj_reason.lcd_summary() if (s.dj_enabled and s.dj_on and s.dj_reason is not None) else ""
        self.specs_lbl.setText(left)
        self.specs_lbl.setVisible(bool(left))
        self.dj_match_lbl.setText(right)
        self.dj_match_lbl.setVisible(bool(right))
        if self._specs_pod is not None:
            self._specs_pod.setVisible(bool(left or right))

    def _cover_ready(self, key, size):
        self.update()
        a = self.state.album_of.get(self.state.current())
        if a and a.key == key and size == 600:
            img = self.state.covers.get(a, 600)
            self.cover.set_image(img)
            self._apply_accent(img)

    def _apply_accent(self, img: QImage | None):
        sk = theme.skin()
        t = theme.active_theme()
        c = accent_of(img)
        self.accent = c
        self.ambient = None
        if img is not None and not img.isNull():
            self.ambient = img.scaled(6, 6, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        eff_c = QColor(c) if sk.accent_from_cover else QColor(t.accent)
        sk.accent = QColor(eff_c)
        sk.ambient = self.ambient
        self.cover.set_accent(eff_c)
        vis_cols = sk.vis_colours()
        for w in (self.vis, self.lyrics, self.chips):
            w.accent = vis_cols[0] if (vis_cols and w is self.vis) else eff_c
            w.update()
        self.seek.set_accent(eff_c)
        self.vol.accent = QColor(eff_c)
        sk.style_accent(self, eff_c)
        self.update()

    def refresh_theme(self):
        self._arrange(bool(self.compact))
        cur = self.state.current()
        a = self.state.album_of.get(cur) if cur is not None else None
        img = self.state.covers.get(a, 600) if a is not None else None
        self._apply_accent(img)
        self._sync_volume(self.state.volume, self.state.muted)
        self.apple_lyrics_bar.apply_style()
        self.cover.back.refresh_theme()
        self.side_queue.refresh_theme()
        self.cover.front._cache = None
        self.cover.front.update()
        self.update()

    def _lyrics(self, tid, timed, plain):
        if tid != self.state.current():
            return
        self.lyrics.set_lyrics(timed, plain)
        self.deck.set_has_lyrics(bool(timed) or any(str(x).strip() for x in plain))
        self.chips.modes["SYNCED LYRICS"] = bool(timed)
        self.chips.modes["LYRICS"] = bool(not timed and any(plain))
        self.chips.update()

    def _modes(self):
        s = self.state
        self.chips.modes.update({
            "DJ": s.dj_on and s.dj_enabled,
            "SHUFFLE": s.shuffle and s.mode != "all",
            "REPEAT": s.repeat_mode != "off",
            "LIBRARY": s.mode == "all",
        })
        if s.dj_on:
            self.chips.info = ""
        else:
            self.chips.info = f"{s.pos + 1} / {len(s.queue)}" if s.queue else ""
        self.chips.update()
        self._refresh_info_line()

    def refresh_fonts(self):
        theme.skin().style_now_playing(self, bool(self.compact))
        self.cover.back.refresh_theme()
        self.side_queue.refresh_theme()
        self.chips.update()
        self.lyrics.update()
        self.vis.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        theme.skin().page_overlay(p, self)
