from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRectF, QSize, QVariantAnimation, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QRadialGradient, QTransform)
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QSizePolicy, QSlider, QStackedWidget, QStyle,
                               QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget)

from ...core.audio import AudioSpecs
from ...core.dj import DJ_PRESETS, DJPickReason, DJSettings
from .. import theme
from ..state import PlayerState
from ..tracks import fmt_time, track_menu
from ..widgets import (BeatMeter, BlobButton, CoverArt, LiquidChromePod, LiquidMergedConsole,
                       LyricsView, PolaroidCoverFrame, SeekBar, SmoothScroll, Visualizer,
                       accent_of, label, shade)

KNOBS = [
    ("variety", "VARIETY", "Safe picks", "Adventurous",
     "How far down the list of good matches the DJ is willing to reach."),
    ("drift", "DRIFT", "Stay near the seed", "Wander off",
     "How free the set is to travel away from the song that started it."),
    ("seamless", "SEAMLESS", "Any order", "Smooth blends",
     "How much the next song's opening should match this song's ending."),
    ("artist_mix", "ARTIST MIX", "Same artists OK", "Always switch",
     "How hard it avoids playing the same artist again soon."),
]


class WeightBar(QWidget):
    """Visual 3-segment bar showing Vibe / Blend / Anchor percentages."""

    def __init__(self):
        super().__init__()
        self._weights = {"vibe": 0.45, "blend": 0.25, "anchor": 0.30}
        self.setFixedHeight(32)

    def set_weights(self, w: dict[str, float]):
        self._weights = w
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        v = self._weights.get("vibe", 0.34)
        b = self._weights.get("blend", 0.33)
        a = self._weights.get("anchor", 0.33)
        vp, bp = int(round(v * 100)), int(round(b * 100))
        ap = max(0, 100 - vp - bp)

        f = theme.display_font(8, 0.8)
        p.setFont(f)
        p.setPen(QColor(theme.LCD_ON))
        p.drawText(QRectF(r.left(), r.top(), r.width(), 14), Qt.AlignLeft | Qt.AlignVCenter,
                   f"VIBE {vp}%   ·   BLEND {bp}%   ·   ANCHOR {ap}%")

        bar = QRectF(r.left(), r.top() + 18, r.width(), 10)
        clip = QPainterPath()
        clip.addRoundedRect(bar, 5, 5)
        p.save()
        p.setClipPath(clip)
        p.fillRect(bar, QColor("#070b10"))
        x = bar.left()
        for frac, col in ((v, theme.AQUA), (b, theme.IRIS_A), (a, "#4df0b8")):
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
            match = (
                abs(s.variety - preset.variety) < 0.02
                and abs(s.drift - preset.drift) < 0.02
                and abs(s.seamless - preset.seamless) < 0.02
                and abs(s.artist_mix - preset.artist_mix) < 0.02
            )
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

    def show_above(self, anchor: QWidget):
        self._load(self.state.dj_settings)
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


class QueueListWidget(QListWidget):
    """Drag-to-reorder queue list that notifies PlayerState when items move and detects empty-area clicks."""

    reordered = Signal(int, int)
    empty_clicked = Signal()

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
        self.viewport().setMouseTracking(True)

    def set_empty_clickable(self, enabled: bool):
        self._empty_clickable = enabled
        if not enabled:
            self.viewport().unsetCursor()

    def _is_song_at(self, pos: QPoint) -> bool:
        it = self.itemAt(pos)
        return it is not None and bool(it.flags() & Qt.ItemIsEnabled)

    def mouseMoveEvent(self, e):
        if self._empty_clickable:
            self.viewport().setCursor(
                Qt.ArrowCursor if self._is_song_at(e.position().toPoint()) else Qt.PointingHandCursor
            )
        super().mouseMoveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._empty_clickable and not self._is_song_at(e.position().toPoint()):
            self._pressed_empty = True
            e.accept()
            return
        self._pressed_empty = False
        super().mousePressEvent(e)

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

        rf = theme.body_font(10 if right_pill else 11, QFont.DemiBold if right_pill else QFont.Normal)
        rfm = QFontMetrics(rf)
        rw = (rfm.horizontalAdvance(right) + (18 if right_pill else 8)) if right else 0

        pad_l = 10.0
        pref_w = 28.0 if prefix else 0.0
        text_left = r.left() + pad_l + pref_w
        text_w = max(24.0, r.right() - 10.0 - rw - text_left)

        if prefix:
            pf = theme.body_font(11, QFont.Bold if is_cur else QFont.DemiBold)
            p.setFont(pf)
            p.setPen(ac if is_cur else QColor(t.faint))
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
                p.setPen(ac if is_cur else QColor(t.faint))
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
                 *, cur: bool = False, past: bool = False, right_pill: bool = False):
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
                self._add_row(("queue", s.pos + offset, tid), f"{offset}", t.title, t.artist or "Unknown artist", fmt_time(t.duration))

            for rank, (tid, reason) in enumerate(s.dj_lookahead, start=1):
                t = s.tracks.get(tid)
                if not t:
                    continue
                badge = f"{reason.vibe_pct}% match"
                self._add_row(("lookahead", tid), f"+{rank}", t.title, t.artist or "Unknown artist", badge, right_pill=True)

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


class _AdaptiveConsole(QFrame):
    """Playback console that renders as a QSS dock/bar normally, or as a fused 3D Liquid Metal blobject."""

    def __init__(self):
        super().__init__()
        self._transport: Transport | None = None
        self._seek: SeekBar | None = None

    def bind_controls(self, seek: SeekBar, transport: Transport):
        self._seek = seek
        self._transport = transport

    def paintEvent(self, e):
        t = theme.active_theme()
        if t.id != "liquid_metal":
            super().paintEvent(e)
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = float(self.width()), float(self.height())
        if w < 80 or h < 50:
            return
        # Position the upper 3D silver timeline bar cleanly around the SeekBar row
        if self._seek is not None and self._seek.isVisible():
            sp = self._seek.mapTo(self, QPoint(0, self._seek.height() // 2))
            bar_cy = float(sp.y())
        else:
            bar_cy = 24.0
        bar_h = 38.0
        bar_r = QRectF(4.0, max(2.0, bar_cy - bar_h / 2.0), w - 8.0, bar_h)

        merged = QPainterPath()
        merged.addRoundedRect(bar_r, bar_h / 2.0, bar_h / 2.0)

        # Fuse 3 protruding 3D chrome spheres dynamically behind Prev / Play-Pause / Next!
        if self._transport is not None and self._transport.isVisible():
            for btn, pad in (
                (self._transport.play, 7.0),
                (self._transport.back, 6.0),
                (self._transport.next, 6.0),
            ):
                if btn.isVisible():
                    c = btn.mapTo(self, btn.rect().center())
                    rad = max(btn.width(), btn.height()) / 2.0 + pad
                    sp_path = QPainterPath()
                    sp_path.addEllipse(QPointF(float(c.x()), float(c.y())), rad, rad)
                    merged = merged.united(sp_path)

        # Soft studio drop shadow
        p.save()
        p.translate(0.0, 3.5)
        p.fillPath(merged, QColor(0, 0, 0, 72 if t.mode == "dark" else 42))
        p.restore()

        # Seamless 3D brushed liquid-silver gradient across the merged blobject
        g = QLinearGradient(0.0, bar_r.top(), 0.0, h)
        g.setColorAt(0.0, QColor("#ffffff"))
        g.setColorAt(0.22, QColor("#dde4ee"))
        g.setColorAt(0.48, QColor("#b7c2d0"))
        g.setColorAt(0.76, QColor("#d4dde8"))
        g.setColorAt(1.0, QColor("#f0f5fa"))
        p.fillPath(merged, g)

        # Specular top reflection ribbon along the timeline pill
        gloss = QPainterPath()
        gr = QRectF(bar_r.left() + 20.0, bar_r.top() + 3.0, max(0.0, bar_r.width() - 40.0), bar_h * 0.42)
        gloss.addRoundedRect(gr, gr.height() / 2.0, gr.height() / 2.0)
        gg = QLinearGradient(gr.topLeft(), gr.bottomLeft())
        gg.setColorAt(0.0, QColor(255, 255, 255, 205))
        gg.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillPath(gloss, gg)

        p.setPen(QPen(QColor("#5f6b7c"), 1.4))
        p.drawPath(merged)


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
        self.side_queue.hide()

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
        self.compact: bool | None = None
        self._layout_theme: str | None = None
        self.body: QWidget | None = None

        self.console = console = _AdaptiveConsole()
        console.setObjectName("Console")
        cl = QVBoxLayout(console)
        cl.setContentsMargins(28, 12, 28, 12)
        cl.setSpacing(6)
        bar = QHBoxLayout()
        bar.setSpacing(12)
        self.pos = QLabel("0:00")
        self.dur = QLabel("0:00")
        for lbl in (self.pos, self.dur):
            lbl.setFont(theme.display_font(10, 1.0))
            lbl.setStyleSheet(f"color: {theme.MUTED};")
            lbl.setFixedWidth(60)
        self.pos.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.seek = SeekBar()
        bar.addWidget(self.pos)
        bar.addWidget(self.seek, 1)
        bar.addWidget(self.dur)
        cl.addLayout(bar)

        self.mute_btn = QToolButton()
        self.mute_btn.setFixedSize(28, 28)
        self.mute_btn.setCursor(Qt.PointingHandCursor)
        self.mute_btn.setToolTip("Mute / Unmute (M)")
        self.mute_btn.setStyleSheet("QToolButton { border: none; background: transparent; }")
        self.mute_btn.clicked.connect(state.toggle_mute)

        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setFixedWidth(100)
        self.vol.setCursor(Qt.PointingHandCursor)
        self.vol.setValue(int(round(state.volume * 100)))
        self.vol.valueChanged.connect(lambda v: state.set_volume(v / 100.0))

        self.mini_btn = BlobButton("mini", 34, tip="Popup Mini-Player")
        self.mini_btn.clicked.connect(self.faceplate_requested.emit)

        self.transport = Transport(state, big=True, right=(self.mute_btn, self.vol, self.mini_btn))
        cl.addWidget(self.transport)
        console.bind_controls(self.seek, self.transport)
        self.console_layout = cl
        root.addWidget(console)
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
        t = theme.active_theme()
        ic = "mute" if (muted or vol <= 0.001) else "volume"
        vol_col = "#e2e8f0" if (t.id == "liquid_metal" and t.mode == "dark") else t.muted
        self.mute_btn.setIcon(theme.icon(ic, "#ff7a8a" if muted else vol_col, size=18))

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
        t = theme.active_theme()
        self.compact = compact
        self._layout_theme = t.id
        self._specs_pod: QWidget | None = None
        self._apple_right_stack = None

        # Detach all persistent child widgets BEFORE discarding the old layout holder
        persistent = (
            self.cover, self.chips, self.title, self.artist_btn, self.album_btn,
            self.specs_lbl, self.dj_match_lbl, self.vis, self.beat, self.lyrics,
            self.side_queue, self.apple_lyrics_bar,
        )
        for w in persistent:
            w.setParent(self)
            w.hide()

        holder = QWidget()

        # Reset defaults on shared widgets
        self.title.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.title.setFont(theme.body_font(20 if compact else 26, QFont.DemiBold))
        self.title.setMaximumHeight(58 if compact else 78)
        self.artist_btn.setFont(theme.body_font(15 if compact else 17, QFont.DemiBold))
        self.album_btn.setFont(theme.body_font(13))
        self.specs_lbl.setFont(theme.display_font(9, 1.0))
        self.dj_match_lbl.setFont(theme.display_font(9, 1.0))
        self.specs_lbl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.dj_match_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.cover.setMinimumSize(200, 200)
        self.cover.setMaximumSize(16777215, 16777215)
        self.vis.setMinimumHeight(64)
        self.vis.setMaximumHeight(108)
        self.vis.setFixedHeight(104)
        self.vis.show()
        self.lyrics.show()
        self.cover.show()
        self.title.show()
        self.artist_btn.show()
        self.album_btn.show()
        self.beat.setVisible(t.show_beat_meter)

        # Console object name: LiquidConsole (transparent -> custom merged 3D blobject), FlatConsole (KDE Breeze), Console (dock)
        if t.id == "liquid_metal":
            console_obj = "LiquidConsole"
            self.console.setStyleSheet("#LiquidConsole { background: transparent; border: none; }")
        elif t.id in ("standard_dark", "standard_light"):
            console_obj = "FlatConsole"
            self.console.setStyleSheet("")
        else:
            console_obj = "Console"
            self.console.setStyleSheet("")
        if self.console.objectName() != console_obj:
            self.console.setObjectName(console_obj)
            self.console.style().unpolish(self.console)
            self.console.style().polish(self.console)

        if compact:
            # Compact fallback for narrow windows
            self.chips.show()
            lay = QVBoxLayout(holder)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(14)
            top = QHBoxLayout()
            top.setSpacing(20)
            self.cover.setFixedSize(210, 210)
            top.addWidget(self.cover, 0, Qt.AlignTop)
            info = QVBoxLayout()
            info.setSpacing(4)
            info.addWidget(self.chips)
            info.addWidget(self.title)
            info.addWidget(self.artist_btn)
            info.addWidget(self.album_btn)
            srow = QHBoxLayout()
            srow.addWidget(self.specs_lbl)
            srow.addStretch(1)
            srow.addWidget(self.dj_match_lbl)
            info.addLayout(srow)
            info.addStretch(1)
            top.addLayout(info, 1)
            lay.addLayout(top)
            self.vis.setFixedHeight(78)
            lay.addWidget(self.vis)
            if t.show_beat_meter:
                lay.addWidget(self.beat)
            lay.addWidget(self.lyrics, 1)
            self.root.setContentsMargins(24, 18, 24, 14)
            self.root.setSpacing(14)
            self.console_layout.setContentsMargins(18, 10, 18, 10)
            self.vol.setFixedWidth(68)

        elif t.id == "liquid_metal":
            # Mockup #1: 3D rounded brushed liquid-silver metal capsules around EVERYTHING + tall right Queue pod
            # + horizontal Visualizer pill below + merged silver timeline & 3 protruding transport spheres!
            self.title.setAlignment(Qt.AlignCenter)
            self.title.setFont(theme.body_font(22, QFont.DemiBold))
            self.title.setMaximumHeight(54)
            self.artist_btn.setFont(theme.body_font(14, QFont.DemiBold))
            self.album_btn.setFont(theme.body_font(12))
            self.specs_lbl.setAlignment(Qt.AlignCenter)

            outer = QHBoxLayout(holder)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.setSpacing(16)

            left_and_mid = QVBoxLayout()
            left_and_mid.setSpacing(12)

            upper = QHBoxLayout()
            upper.setSpacing(16)

            # Left: Thick sculpted liquid-metal frame around Album Art
            cover_pod = LiquidChromePod(radius=30.0)
            cpl = QVBoxLayout(cover_pod)
            cpl.setContentsMargins(18, 18, 18, 18)
            cpl.addWidget(self.cover)
            upper.addWidget(cover_pod, 5)

            # Center column: Title+Artist silver pill -> mini specs silver pill -> Lyrics silver pod
            mid_col = QVBoxLayout()
            mid_col.setSpacing(10)

            title_pod = LiquidChromePod(pill=True)
            tpl = QVBoxLayout(title_pod)
            tpl.setContentsMargins(26, 12, 26, 12)
            tpl.setSpacing(2)
            tpl.addWidget(self.title)
            sub_row = QHBoxLayout()
            sub_row.setSpacing(8)
            sub_row.addStretch(1)
            sub_row.addWidget(self.artist_btn)
            sub_row.addWidget(self.album_btn)
            sub_row.addStretch(1)
            tpl.addLayout(sub_row)
            mid_col.addWidget(title_pod)

            specs_row = QHBoxLayout()
            specs_row.addStretch(1)
            specs_pod = LiquidChromePod(pill=True)
            specs_pod.setMinimumHeight(32)
            spl = QHBoxLayout(specs_pod)
            spl.setContentsMargins(20, 6, 20, 6)
            spl.setSpacing(10)
            spl.addWidget(self.specs_lbl)
            if self.state.dj_enabled:
                spl.addWidget(self.dj_match_lbl)
            self._specs_pod = specs_pod
            specs_row.addWidget(specs_pod)
            specs_row.addStretch(1)
            mid_col.addLayout(specs_row)

            lyrics_pod = LiquidChromePod(radius=28.0)
            lpl = QVBoxLayout(lyrics_pod)
            lpl.setContentsMargins(20, 14, 20, 14)
            lpl.addWidget(self.lyrics, 1)
            mid_col.addWidget(lyrics_pod, 1)
            upper.addLayout(mid_col, 6)
            left_and_mid.addLayout(upper, 1)

            # Bottom horizontal silver pill for Visualizer (spanning under art + lyrics)
            vis_row = QHBoxLayout()
            vis_row.addSpacing(28)
            vis_pod = LiquidChromePod(pill=True)
            vpl = QVBoxLayout(vis_pod)
            vpl.setContentsMargins(24, 9, 24, 9)
            self.vis.setFixedHeight(58)
            vpl.addWidget(self.vis)
            vis_row.addWidget(vis_pod, 1)
            vis_row.addSpacing(12)
            left_and_mid.addLayout(vis_row)
            outer.addLayout(left_and_mid, 9)

            # Far right: Tall vertical 3D brushed silver Queue pod (always visible!)
            queue_pod = LiquidChromePod(radius=30.0)
            queue_pod.setMinimumWidth(240)
            queue_pod.setMaximumWidth(310)
            qpl = QVBoxLayout(queue_pod)
            qpl.setContentsMargins(10, 12, 10, 12)
            self.side_queue.set_swap_mode(None)
            self.side_queue.show()
            qpl.addWidget(self.side_queue, 1)
            outer.addWidget(queue_pod, 3)

            self.root.setContentsMargins(26, 14, 26, 12)
            self.root.setSpacing(10)
            self.console_layout.setContentsMargins(24, 12, 24, 8)
            self.vol.setFixedWidth(92)

        elif t.id == "apple":
            # Mockup #2: 2000s-2010s iMac OS X — floating album art, floating header + right-aligned specs,
            # frosted rounded Visualizer card in middle + swappable Lyrics/Queue card on right!
            lay = QHBoxLayout(holder)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(28)

            lay.addWidget(self.cover, 4)

            right = QVBoxLayout()
            right.setSpacing(14)

            # Top floating header: Title + Artist/Album on left, crisp specs on right
            head = QHBoxLayout()
            head.setSpacing(16)
            meta = QVBoxLayout()
            meta.setSpacing(2)
            meta.addWidget(self.title)
            sub_h = QHBoxLayout()
            sub_h.setSpacing(10)
            sub_h.addWidget(self.artist_btn)
            sub_h.addWidget(self.album_btn)
            sub_h.addStretch(1)
            meta.addLayout(sub_h)
            head.addLayout(meta, 1)

            spec_col = QVBoxLayout()
            spec_col.setSpacing(2)
            self.specs_lbl.setAlignment(Qt.AlignRight | Qt.AlignTop)
            spec_col.addWidget(self.specs_lbl, 0, Qt.AlignRight)
            spec_col.addWidget(self.dj_match_lbl, 0, Qt.AlignRight)
            spec_col.addStretch(1)
            head.addLayout(spec_col, 0)
            right.addLayout(head)

            # Side-by-side rounded frosted OS X cards: Visualizer (middle) + Lyrics/Queue click-to-swap (right)
            cards = QHBoxLayout()
            cards.setSpacing(18)

            vis_card = QFrame()
            vis_card.setObjectName("AppleCard")
            vcl = QVBoxLayout(vis_card)
            vcl.setContentsMargins(16, 16, 16, 16)
            self.vis.setMinimumHeight(180)
            self.vis.setMaximumHeight(16777215)
            vcl.addWidget(self.vis, 1)
            cards.addWidget(vis_card, 5)

            swap_card = QFrame()
            swap_card.setObjectName("AppleCard")
            scl = QVBoxLayout(swap_card)
            scl.setContentsMargins(0, 0, 0, 8)
            scl.setSpacing(0)

            stack = QStackedWidget()
            lyr_page = QWidget()
            lpl = QVBoxLayout(lyr_page)
            lpl.setContentsMargins(0, 0, 0, 0)
            lpl.setSpacing(6)
            self.apple_lyrics_bar.show()
            lpl.addWidget(self.apple_lyrics_bar)
            lyr_pad = QVBoxLayout()
            lyr_pad.setContentsMargins(14, 4, 14, 4)
            lyr_pad.addWidget(self.lyrics, 1)
            lpl.addLayout(lyr_pad, 1)
            stack.addWidget(lyr_page)

            self.side_queue.set_swap_mode("Lyrics  ›")
            self.side_queue.show()
            stack.addWidget(self.side_queue)
            stack.setCurrentIndex(1 if self._apple_show_queue else 0)
            self._apple_right_stack = stack
            scl.addWidget(stack, 1)
            cards.addWidget(swap_card, 6)

            right.addLayout(cards, 1)
            lay.addLayout(right, 7)

            self.root.setContentsMargins(36, 20, 36, 16)
            self.root.setSpacing(16)
            self.console_layout.setContentsMargins(28, 12, 28, 12)
            self.vol.setFixedWidth(96)

        elif t.id == "pink":
            # Kawaii Girls' Notebook: Polaroid sticker frame on left + creamy notebook card on right
            self.chips.show()
            lay = QHBoxLayout(holder)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(30)

            polaroid = PolaroidCoverFrame()
            pl = QVBoxLayout(polaroid)
            pl.setContentsMargins(20, 24, 20, 38)
            pl.addWidget(self.cover)
            lay.addWidget(polaroid, 5)

            card = QFrame()
            card.setObjectName("PinkNotebookCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(24, 20, 24, 18)
            cl.setSpacing(0)
            cl.addWidget(self.chips)
            cl.addSpacing(8)
            cl.addWidget(self.title)
            cl.addSpacing(4)
            cl.addWidget(self.artist_btn)
            cl.addWidget(self.album_btn)
            cl.addSpacing(4)
            srow = QHBoxLayout()
            srow.addWidget(self.specs_lbl)
            srow.addStretch(1)
            srow.addWidget(self.dj_match_lbl)
            cl.addLayout(srow)
            cl.addSpacing(12)
            self.vis.setFixedHeight(92)
            cl.addWidget(self.vis)
            cl.addSpacing(4)
            cl.addWidget(self.beat)
            cl.addSpacing(12)
            cl.addWidget(self.lyrics, 1)
            lay.addWidget(card, 6)

            self.root.setContentsMargins(40, 18, 36, 16)
            self.root.setSpacing(14)
            self.console_layout.setContentsMargins(26, 11, 26, 11)
            self.vol.setFixedWidth(96)

        elif t.id == "aero":
            # Frutiger Aero: floating luminous cover on left + heavy translucent Aero Glass stage pane on right
            self.chips.show()
            lay = QHBoxLayout(holder)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(32)
            lay.addWidget(self.cover, 5)

            glass_card = QFrame()
            glass_card.setObjectName("AeroStageCard")
            gl = QVBoxLayout(glass_card)
            gl.setContentsMargins(24, 20, 24, 18)
            gl.setSpacing(0)
            gl.addWidget(self.chips)
            gl.addSpacing(8)
            gl.addWidget(self.title)
            gl.addSpacing(4)
            gl.addWidget(self.artist_btn)
            gl.addWidget(self.album_btn)
            gl.addSpacing(4)
            srow = QHBoxLayout()
            srow.addWidget(self.specs_lbl)
            srow.addStretch(1)
            srow.addWidget(self.dj_match_lbl)
            gl.addLayout(srow)
            gl.addSpacing(12)
            self.vis.setFixedHeight(96)
            gl.addWidget(self.vis)
            gl.addSpacing(4)
            gl.addWidget(self.beat)
            gl.addSpacing(12)
            gl.addWidget(self.lyrics, 1)
            lay.addWidget(glass_card, 6)

            self.root.setContentsMargins(38, 18, 38, 16)
            self.root.setSpacing(14)
            self.console_layout.setContentsMargins(26, 11, 26, 11)
            self.vol.setFixedWidth(100)

        elif t.id in ("standard_dark", "standard_light"):
            # Kubuntu / KDE Breeze: flat, clean, modern, docked edge-to-edge bottom console, nothing fancy
            self.chips.show()
            lay = QHBoxLayout(holder)
            lay.setContentsMargins(42, 28, 42, 16)
            lay.setSpacing(40)
            lay.addWidget(self.cover, 5)

            right = QVBoxLayout()
            right.setSpacing(0)
            right.addWidget(self.chips)
            right.addSpacing(8)
            right.addWidget(self.title)
            right.addSpacing(4)
            right.addWidget(self.artist_btn)
            right.addWidget(self.album_btn)
            right.addSpacing(6)
            srow = QHBoxLayout()
            srow.addWidget(self.specs_lbl)
            srow.addStretch(1)
            srow.addWidget(self.dj_match_lbl)
            right.addLayout(srow)
            right.addSpacing(12)
            self.vis.setFixedHeight(74)
            right.addWidget(self.vis)
            right.addSpacing(12)
            right.addWidget(self.lyrics, 1)
            lay.addLayout(right, 6)

            self.root.setContentsMargins(0, 0, 0, 0)
            self.root.setSpacing(0)
            self.console_layout.setContentsMargins(28, 10, 28, 10)
            self.vol.setFixedWidth(96)

        else:
            # Business-casual Dark Y2K Car Stereo (Tuner): smoked titanium dock + mirrored L·BEAT·R meter
            self.chips.show()
            lay = QHBoxLayout(holder)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(44)
            lay.addWidget(self.cover, 5)

            right = QVBoxLayout()
            right.setSpacing(0)
            right.addWidget(self.chips)
            right.addSpacing(10)
            right.addWidget(self.title)
            right.addSpacing(5)
            right.addWidget(self.artist_btn)
            right.addWidget(self.album_btn)
            right.addSpacing(6)
            srow = QHBoxLayout()
            srow.addWidget(self.specs_lbl)
            srow.addStretch(1)
            srow.addWidget(self.dj_match_lbl)
            right.addLayout(srow)
            right.addSpacing(14)
            self.vis.setFixedHeight(104)
            right.addWidget(self.vis)
            right.addSpacing(4)
            right.addWidget(self.beat)
            right.addSpacing(14)
            right.addWidget(self.lyrics, 1)
            lay.addLayout(right, 6)

            self.root.setContentsMargins(42, 26, 42, 18)
            self.root.setSpacing(16)
            self.console_layout.setContentsMargins(28, 12, 28, 12)
            self.vol.setFixedWidth(100)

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
        self.console.update()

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
        a = self.state.album_of.get(self.state.current())
        if a and a.key == key and size == 600:
            img = self.state.covers.get(a, 600)
            self.cover.set_image(img)
            self._apply_accent(img)

    def _apply_accent(self, img: QImage | None):
        t = theme.active_theme()
        c = accent_of(img)
        self.accent = c
        self.ambient = None
        if img is not None and not img.isNull():
            self.ambient = img.scaled(6, 6, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        eff_c = QColor(t.accent) if (t.is_light or not t.glossy or t.id in ("liquid_metal", "apple")) else c
        self.cover.set_accent(eff_c)
        for w in (self.vis, self.lyrics, self.chips):
            w.accent = eff_c
            w.update()
        self.artist_btn.setStyleSheet(f"color: {eff_c.name()}; background: transparent;")
        self.dj_match_lbl.setStyleSheet(
            f"color: {t.accent_deep if (t.is_light or t.id == 'liquid_metal') else eff_c.lighter(120).name()}; background: transparent;"
        )
        self.seek.set_accent(eff_c)
        self.update()

    def refresh_theme(self):
        t = theme.active_theme()
        self.title.setStyleSheet(f"color: {t.text}; background: transparent;")
        self.album_btn.setStyleSheet(f"color: {t.muted}; background: transparent;")
        self.specs_lbl.setStyleSheet(f"color: {t.muted}; background: transparent;")
        for lbl in (self.pos, self.dur):
            lbl.setStyleSheet(f"color: {t.muted}; background: transparent;")
        self.apple_lyrics_bar.apply_style()
        self._apple_lyr_title.setStyleSheet(f"color: {t.text}; background: transparent;")
        self._apple_lyr_hint.setStyleSheet(f"color: {t.accent}; background: transparent;")
        self._arrange(bool(self.compact))
        self.refresh_fonts()
        cur = self.state.current()
        a = self.state.album_of.get(cur) if cur is not None else None
        img = self.state.covers.get(a, 600) if a is not None else None
        self._apply_accent(img)
        self._sync_volume(self.state.volume, self.state.muted)
        self.cover.back.refresh_theme()
        self.side_queue.refresh_theme()
        self.cover.front._cache = None
        self.cover.front.update()
        self.seek.update()
        self.transport.update()
        self.console.update()
        self.update()

    def _lyrics(self, tid, timed, plain):
        if tid != self.state.current():
            return
        self.lyrics.set_lyrics(timed, plain)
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
        t = theme.active_theme()
        compact = bool(self.compact)
        self.title.setFont(theme.body_font(20 if compact else (22 if t.id == "liquid_metal" else 26), QFont.DemiBold))
        self.artist_btn.setFont(theme.body_font(14 if t.id == "liquid_metal" else (15 if compact else 17), QFont.DemiBold))
        self.album_btn.setFont(theme.body_font(12 if t.id == "liquid_metal" else 13))
        self.specs_lbl.setFont(theme.display_font(9, 1.0))
        self.dj_match_lbl.setFont(theme.display_font(9, 1.0))
        self._apple_lyr_title.setFont(theme.body_font(13, QFont.DemiBold))
        self._apple_lyr_hint.setFont(theme.body_font(11, QFont.DemiBold))
        for lbl in (self.pos, self.dur):
            lbl.setFont(theme.display_font(10, 1.0))
        self.cover.back.refresh_theme()
        self.side_queue.refresh_theme()
        self.chips.update()
        self.lyrics.update()
        self.vis.update()

    def _draw_aero_bubble(self, p: QPainter, cx: float, cy: float, rad: float, alpha: int = 195):
        """Render a translucent 3D Frutiger Aero soap/water bubble with specular crescent & rim glow."""
        # Soft translucent interior with caustic edge
        bg = QRadialGradient(cx - rad * 0.22, cy - rad * 0.25, rad * 1.15)
        bg.setColorAt(0.0, QColor(255, 255, 255, min(255, int(alpha * 0.85))))
        bg.setColorAt(0.32, QColor(200, 246, 255, int(alpha * 0.22)))
        bg.setColorAt(0.76, QColor(86, 214, 255, int(alpha * 0.34)))
        bg.setColorAt(0.93, QColor(140, 255, 232, int(alpha * 0.65)))
        bg.setColorAt(1.0, QColor(255, 255, 255, int(alpha * 0.9)))
        p.setBrush(bg)
        p.setPen(QPen(QColor(255, 255, 255, int(alpha * 0.85)), 1.3))
        p.drawEllipse(QPointF(cx, cy), rad, rad)

        # Crisp upper-left curved glass dome specular reflection
        hl = QRadialGradient(cx - rad * 0.36, cy - rad * 0.36, rad * 0.42)
        hl.setColorAt(0.0, QColor(255, 255, 255, 235))
        hl.setColorAt(0.55, QColor(255, 255, 255, 115))
        hl.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(hl)
        p.drawEllipse(QPointF(cx - rad * 0.32, cy - rad * 0.34), rad * 0.38, rad * 0.24)

        # Lower-right aqua/emerald bounce light
        bl = QRadialGradient(cx + rad * 0.32, cy + rad * 0.34, rad * 0.36)
        bl.setColorAt(0.0, QColor(125, 255, 218, 130))
        bl.setColorAt(1.0, QColor(125, 255, 218, 0))
        p.setBrush(bl)
        p.drawEllipse(QPointF(cx + rad * 0.28, cy + rad * 0.30), rad * 0.34, rad * 0.22)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        t = theme.active_theme()
        r = QRectF(self.rect())

        if t.id in ("standard_dark", "standard_light"):
            # Kubuntu / KDE Breeze: clean flat solid surface, zero fuss
            p.fillRect(r, QColor(t.bg_top))
            return

        if t.id == "liquid_metal":
            # Studio background behind the 3D brushed liquid-silver capsules (Dark or Light mode)
            bg = QLinearGradient(r.topLeft(), r.bottomLeft())
            bg.setColorAt(0.0, QColor(t.bg_top))
            bg.setColorAt(1.0, QColor(t.bg_bottom))
            p.fillRect(r, bg)
            # Subtle soft studio overhead vignette
            spot = QRadialGradient(QPointF(r.width() * 0.5, r.height() * 0.2), max(10.0, r.width() * 0.65))
            if t.mode == "dark":
                spot.setColorAt(0.0, QColor(255, 255, 255, 20))
                spot.setColorAt(1.0, QColor(0, 0, 0, 40))
            else:
                spot.setColorAt(0.0, QColor(255, 255, 255, 95))
                spot.setColorAt(1.0, QColor(140, 155, 175, 25))
            p.fillRect(r, spot)
            return

        if t.id == "apple":
            # 2000s-2010s iMac OS X clean studio gradient (Light or Dark mode)
            bg = QLinearGradient(r.topLeft(), r.bottomLeft())
            bg.setColorAt(0.0, QColor(t.bg_top))
            bg.setColorAt(1.0, QColor(t.bg_bottom))
            p.fillRect(r, bg)
            if self.ambient is not None:
                p.setOpacity(0.08 if t.is_light else 0.16)
                p.drawImage(r, self.ambient)
                p.setOpacity(1.0)
            return

        if t.id == "aero":
            # Frutiger Aero: luminous sunlit sky-water aurora + emerald wave + floating 3D translucent bubbles
            bg = QLinearGradient(r.topLeft(), r.bottomLeft())
            bg.setColorAt(0.0, QColor("#eefcff"))
            bg.setColorAt(0.42, QColor("#b8ebfc"))
            bg.setColorAt(0.78, QColor("#74cdf2"))
            bg.setColorAt(1.0, QColor("#53c3d8"))
            p.fillRect(r, bg)

            # Sunlit top-left Aero sky flare
            sun = QRadialGradient(QPointF(r.width() * 0.14, r.height() * 0.10), max(10.0, r.width() * 0.58))
            sun.setColorAt(0.0, QColor(255, 255, 255, 215))
            sun.setColorAt(0.45, QColor(195, 250, 255, 95))
            sun.setColorAt(1.0, QColor(195, 250, 255, 0))
            p.fillRect(r, sun)

            # Sweeping luminous emerald-aqua Aero wave ribbon
            ribbon = QPainterPath()
            ribbon.moveTo(0, r.height() * 0.66)
            ribbon.cubicTo(r.width() * 0.28, r.height() * 0.42, r.width() * 0.66, r.height() * 0.84, r.width(), r.height() * 0.48)
            ribbon.lineTo(r.width(), r.height())
            ribbon.lineTo(0, r.height())
            ribbon.closeSubpath()
            rg = QLinearGradient(0, r.height() * 0.44, r.width(), r.height())
            rg.setColorAt(0.0, QColor(255, 255, 255, 115))
            rg.setColorAt(0.55, QColor(64, 224, 198, 95))
            rg.setColorAt(1.0, QColor(24, 192, 145, 78))
            p.fillPath(ribbon, rg)

            # Secondary sunlit caustic glass arc
            arc = QPainterPath()
            arc.moveTo(0, r.height() * 0.78)
            arc.cubicTo(r.width() * 0.35, r.height() * 0.60, r.width() * 0.72, r.height() * 0.92, r.width(), r.height() * 0.64)
            p.setPen(QPen(QColor(255, 255, 255, 160), 2.0))
            p.setBrush(Qt.NoBrush)
            p.drawPath(arc)

            # Floating 3D translucent Frutiger Aero bubbles across the backdrop
            for bx, by, br, al in (
                (0.08, 0.16, 42, 180),
                (0.14, 0.80, 26, 165),
                (0.42, 0.11, 24, 170),
                (0.47, 0.21, 14, 155),
                (0.76, 0.13, 54, 195),
                (0.85, 0.24, 28, 185),
                (0.92, 0.12, 18, 175),
                (0.91, 0.56, 46, 185),
                (0.84, 0.70, 22, 165),
                (0.52, 0.78, 30, 170),
            ):
                self._draw_aero_bubble(p, r.width() * bx, r.height() * by, br, al)
            return

        if t.id == "pink":
            # Kawaii Girls' Diary / Notebook Paper: soft blush gradient + horizontal ruled lines + rose margin rule
            bg = QLinearGradient(r.topLeft(), r.bottomLeft())
            bg.setColorAt(0.0, QColor("#fffafd"))
            bg.setColorAt(0.60, QColor("#ffedf5"))
            bg.setColorAt(1.0, QColor("#ffd8ea"))
            p.fillRect(r, bg)

            # Subtle notebook ruled horizontal lines every 28px
            p.setPen(QPen(QColor(235, 152, 194, 72), 1.0))
            y = 26.0
            while y < r.height():
                p.drawLine(QPointF(0, y), QPointF(r.width(), y))
                y += 28.0

            # Classic diary double vertical margin rule on the left
            p.setPen(QPen(QColor(242, 108, 168, 95), 1.4))
            p.drawLine(QPointF(44.0, 0), QPointF(44.0, r.height()))
            p.setPen(QPen(QColor(242, 108, 168, 55), 1.0))
            p.drawLine(QPointF(48.0, 0), QPointF(48.0, r.height()))

            # Delicate floating pastel hearts & 4-point Y2K sparkles
            for hx, hy, hs in ((0.06, 0.14, 16), (0.94, 0.18, 18), (0.91, 0.76, 15), (0.48, 0.08, 14)):
                hp = theme.icon_pixmap("heart_filled", "#ff9ac8", hs, self.devicePixelRatioF())
                p.setOpacity(0.55)
                p.drawPixmap(QPointF(r.width() * hx, r.height() * hy), hp)
            p.setOpacity(1.0)
            for sx, sy, sz in ((0.44, 0.14, 9), (0.95, 0.42, 10), (0.04, 0.72, 8), (0.88, 0.10, 7)):
                cx, cy = r.width() * sx, r.height() * sy
                star = QPainterPath()
                star.moveTo(cx, cy - sz)
                star.quadTo(cx, cy, cx + sz, cy)
                star.quadTo(cx, cy, cx, cy + sz)
                star.quadTo(cx, cy, cx - sz, cy)
                star.quadTo(cx, cy, cx, cy - sz)
                p.fillPath(star, QColor(255, 255, 255, 235))
            return

        # Default: Business-casual Dark Y2K Car Stereo (Tuner) — sleek dark ambient album bleed
        p.fillRect(r, QColor("#080a0e"))
        if self.ambient is not None:
            p.setOpacity(0.45)
            p.drawImage(
                r.adjusted(-r.width() * 0.15, -r.height() * 0.15, r.width() * 0.15, r.height() * 0.15),
                self.ambient,
            )
            p.setOpacity(1.0)
        veil = QLinearGradient(r.topLeft(), r.bottomLeft())
        veil.setColorAt(0, QColor(10, 13, 18, 165))
        veil.setColorAt(0.55, QColor(9, 11, 16, 210))
        veil.setColorAt(1, QColor(7, 9, 13, 244))
        p.fillRect(r, veil)
        glow = QRadialGradient(QPointF(r.width() * 0.27, r.height() * 0.38), max(10.0, r.width() * 0.45))
        glow.setColorAt(0, shade(self.accent, 38))
        glow.setColorAt(1, shade(self.accent, 0))
        p.fillRect(r, glow)
