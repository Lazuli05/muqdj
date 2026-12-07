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
from ..widgets import (BeatMeter, BlobButton, CoverArt, LyricsView, SeekBar, SmoothScroll,
                       Visualizer, accent_of, label, shade)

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
        dj_on = self.state.dj_on
        self.play.set_icon("pause" if playing else "play")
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
        p.setPen(self.accent.lighter(120) if self.modes.get("DJ") else QColor(theme.MUTED))
        fm = QFontMetrics(f)
        p.drawText(
            QRectF(0, 0, self.width(), self.height()),
            Qt.AlignLeft | Qt.AlignVCenter,
            fm.elidedText(text, Qt.ElideRight, max(10, self.width())),
        )


class QueueListWidget(QListWidget):
    """Drag-to-reorder queue list that notifies PlayerState when items move."""

    reordered = Signal(int, int)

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

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
            e.accept()
            return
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
    """Back side of the flippable album cover: click anywhere on the top bar to flip back."""

    flip_back = Signal()

    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.setObjectName("Glass")
        self._mode = "queue"  # "dj", "album", "queue"
        self._album_ids: list[int] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 10)
        lay.setSpacing(6)

        # Entire top bar flips back to the cover on click (generous Apple HIG hit target)
        self.header_bar = _FlipHeaderBar()
        self.header_bar.clicked.connect(self.flip_back.emit)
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
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.list, 1)

        state.queue_changed.connect(self.refresh)
        state.track_changed.connect(lambda _: self.refresh())
        state.dj_lookahead_changed.connect(self.refresh)
        state.mode_changed.connect(self.refresh)
        self.refresh()

    def refresh_theme(self):
        t = theme.active_theme()
        self.header_bar.apply_style()
        self.chev.setPixmap(theme.icon_pixmap("back", t.accent, 15))
        self.heading.setStyleSheet(f"color: {t.text}; background: transparent;")
        self.sub.setStyleSheet(f"color: {t.muted}; background: transparent;")
        self.flip_hint.setStyleSheet(f"color: {t.muted}; background: transparent; padding-left: 4px;")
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


class NowPlayingPage(QWidget):
    faceplate_requested = Signal()

    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.accent = QColor(theme.AQUA)
        self.ambient: QImage | None = None
        self._last_specs: AudioSpecs | None = None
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

        self.artist_btn = QPushButton("Press DJ and let the music pick itself")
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

        # Clean plain info text directly against page background (no box, no RG/XF, no DJ SEED ACTIVE)
        self.info_row_widget = QWidget()
        irl = QHBoxLayout(self.info_row_widget)
        irl.setContentsMargins(0, 3, 0, 0)
        irl.setSpacing(12)
        self.specs_lbl = QLabel("")
        self.specs_lbl.setFont(theme.display_font(9, 1.1))
        self.specs_lbl.setStyleSheet(f"color: {theme.MUTED};")
        self.dj_match_lbl = QLabel("")
        self.dj_match_lbl.setFont(theme.display_font(9, 1.1))
        self.dj_match_lbl.setStyleSheet(f"color: {theme.AQUA};")
        self.dj_match_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        irl.addWidget(self.specs_lbl)
        irl.addStretch(1)
        irl.addWidget(self.dj_match_lbl)

        self.vis = Visualizer(lambda: state.position())
        self.vis.setFixedHeight(108)
        self.vis.set_style(str(state.settings.value("visualizer", "bars")))
        self.vis.style_changed.connect(lambda st: state.settings.setValue("visualizer", st))
        self.beat = BeatMeter(self.vis)

        self.lyrics = LyricsView(lambda: state.position())
        self.lyrics.seek_requested.connect(state.seek)

        self.compact: bool | None = None
        self.body: QWidget | None = None

        console = QFrame()
        console.setObjectName("Console")
        cl = QVBoxLayout(console)
        cl.setContentsMargins(28, 12, 28, 12)
        cl.setSpacing(6)
        bar = QHBoxLayout()
        bar.setSpacing(12)
        self.pos = QLabel("0:00")
        self.dur = QLabel("0:00")
        for t in (self.pos, self.dur):
            t.setFont(theme.display_font(10, 1.0))
            t.setStyleSheet(f"color: {theme.MUTED};")
            t.setFixedWidth(60)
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
        ic = "mute" if (muted or vol <= 0.001) else "volume"
        self.mute_btn.setIcon(theme.icon(ic, "#ff7a8a" if muted else theme.MUTED, size=18))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        compact = self.width() < 980
        if compact != self.compact:
            self._arrange(compact)

    def _arrange(self, compact: bool):
        self.compact = compact
        holder = QWidget()
        info = QVBoxLayout()
        info.setSpacing(0)
        info.addWidget(self.chips)
        info.addSpacing(8 if compact else 12)
        info.addWidget(self.title)
        info.addSpacing(4 if compact else 6)
        info.addWidget(self.artist_btn)
        info.addWidget(self.album_btn)
        info.addSpacing(6)
        info.addWidget(self.info_row_widget)

        self.title.setFont(theme.body_font(20 if compact else 26, QFont.DemiBold))
        self.artist_btn.setFont(theme.body_font(15 if compact else 17, QFont.DemiBold))
        self.title.setMaximumHeight(58 if compact else 76)

        rest = QVBoxLayout()
        rest.setSpacing(0)
        rest.addWidget(self.vis)
        rest.addSpacing(4)
        rest.addWidget(self.beat)
        rest.addSpacing(12 if compact else 16)
        rest.addWidget(self.lyrics, 1)

        if compact:
            lay = QVBoxLayout(holder)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(14)
            top = QHBoxLayout()
            top.setSpacing(20)
            self.cover.setFixedSize(220, 220)
            top.addWidget(self.cover, 0, Qt.AlignTop)
            info.addStretch(1)
            top.addLayout(info, 1)
            lay.addLayout(top)
            lay.addLayout(rest, 1)
            self.root.setContentsMargins(24, 18, 24, 14)
            self.root.setSpacing(14)
            self.console_layout.setContentsMargins(18, 10, 18, 10)
            self.vol.setFixedWidth(68)
        else:
            lay = QHBoxLayout(holder)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(44)
            self.cover.setMinimumSize(200, 200)
            self.cover.setMaximumSize(16777215, 16777215)
            lay.addWidget(self.cover, 5)
            right = QVBoxLayout()
            right.setSpacing(0)
            right.addLayout(info)
            right.addSpacing(14)
            right.addLayout(rest, 1)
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
            old.deleteLater()
        self.vis.place_overlay()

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
        right = s.dj_reason.lcd_summary() if (s.dj_on and s.dj_reason is not None) else ""
        self.specs_lbl.setText(left)
        self.dj_match_lbl.setText(right)
        self.info_row_widget.setVisible(bool(left or right))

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
        eff_c = QColor(t.accent) if (t.is_light or not t.glossy) else c
        self.cover.set_accent(eff_c)
        for w in (self.vis, self.lyrics, self.chips):
            w.accent = eff_c
            w.update()
        self.artist_btn.setStyleSheet(f"color: {eff_c.name()};")
        self.dj_match_lbl.setStyleSheet(f"color: {t.accent_deep if t.is_light else eff_c.lighter(120).name()};")
        self.seek.set_accent(eff_c)
        self.update()

    def refresh_theme(self):
        t = theme.active_theme()
        self.beat.setVisible(t.show_beat_meter)
        self.title.setStyleSheet(f"color: {t.text};")
        self.album_btn.setStyleSheet(f"color: {t.muted};")
        self.specs_lbl.setStyleSheet(f"color: {t.muted};")
        for lbl in (self.pos, self.dur):
            lbl.setStyleSheet(f"color: {t.muted};")
        cur = self.state.current()
        a = self.state.album_of.get(cur) if cur is not None else None
        img = self.state.covers.get(a, 600) if a is not None else None
        self._apply_accent(img)
        self.cover.back.refresh_theme()
        self.cover.front._cache = None
        self.cover.front.update()
        self.seek.update()
        self.transport.update()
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
            "DJ": s.dj_on,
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
        compact = bool(self.compact)
        self.title.setFont(theme.body_font(20 if compact else 26, QFont.DemiBold))
        self.artist_btn.setFont(theme.body_font(15 if compact else 17, QFont.DemiBold))
        self.album_btn.setFont(theme.body_font(13))
        self.specs_lbl.setFont(theme.display_font(9, 1.1))
        self.dj_match_lbl.setFont(theme.display_font(9, 1.1))
        for t in (self.pos, self.dur):
            t.setFont(theme.display_font(10, 1.0))
        self.cover.back.heading.setFont(theme.body_font(13, QFont.DemiBold))
        self.cover.back.sub.setFont(theme.body_font(11))
        self.cover.back.flip_hint.setFont(theme.body_font(11, QFont.DemiBold))
        self.chips.update()
        self.lyrics.update()
        self.vis.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        t = theme.active_theme()
        r = QRectF(self.rect())

        if t.id == "minimal":
            # Pure modern Apple matte dark graphite with whisper-soft album tint
            bg = QLinearGradient(r.topLeft(), r.bottomLeft())
            bg.setColorAt(0.0, QColor(t.bg_top))
            bg.setColorAt(1.0, QColor(t.bg_bottom))
            p.fillRect(r, bg)
            if self.ambient is not None:
                p.setOpacity(0.14)
                p.drawImage(r, self.ambient)
                p.setOpacity(1.0)
            return

        if t.id == "liquid":
            # Pure Y2K Liquid Metal: sculptural brushed platinum + radial Oakley/MiniDisc chrome bezel halo
            bg = QLinearGradient(r.topLeft(), r.bottomRight())
            bg.setColorAt(0.0, QColor("#eef3f8"))
            bg.setColorAt(0.35, QColor("#cdd6e2"))
            bg.setColorAt(0.7, QColor("#aeb9c9"))
            bg.setColorAt(1.0, QColor("#96a3b5"))
            p.fillRect(r, bg)
            # Diagonal liquid-chrome reflection band
            band = QLinearGradient(r.left(), r.top(), r.right(), r.bottom())
            band.setColorAt(0.0, QColor(255, 255, 255, 0))
            band.setColorAt(0.38, QColor(255, 255, 255, 70))
            band.setColorAt(0.46, QColor(255, 255, 255, 115))
            band.setColorAt(0.55, QColor(255, 255, 255, 0))
            p.fillRect(r, band)
            # Sculpted concentric chrome bezel ring behind cover area
            cx, cy = r.width() * 0.25, r.height() * 0.42
            for rad, alpha in ((r.height() * 0.44, 65), (r.height() * 0.36, 45), (r.height() * 0.52, 30)):
                p.setPen(QPen(QColor(255, 255, 255, alpha), 1.5))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(cx, cy), rad, rad)
            # Subtle cobalt ambient pulse
            glow = QRadialGradient(QPointF(cx, cy), max(10.0, r.width() * 0.42))
            glow.setColorAt(0.0, QColor(20, 115, 230, 38))
            glow.setColorAt(1.0, QColor(20, 115, 230, 0))
            p.fillRect(r, glow)
            return

        if t.id == "aero":
            # Frutiger Aero: luminous sunlit sky-water gradient + glass bokeh orbs + aurora sweep
            bg = QLinearGradient(r.topLeft(), r.bottomLeft())
            bg.setColorAt(0.0, QColor("#effcff"))
            bg.setColorAt(0.45, QColor("#bdebfa"))
            bg.setColorAt(1.0, QColor("#7ecbf0"))
            p.fillRect(r, bg)
            # Sunlit top-left Aero glow
            sun = QRadialGradient(QPointF(r.width() * 0.18, r.height() * 0.12), max(10.0, r.width() * 0.55))
            sun.setColorAt(0.0, QColor(255, 255, 255, 195))
            sun.setColorAt(0.5, QColor(180, 245, 255, 80))
            sun.setColorAt(1.0, QColor(180, 245, 255, 0))
            p.fillRect(r, sun)
            # Sweeping translucent Aero glass ribbon
            ribbon = QPainterPath()
            ribbon.moveTo(0, r.height() * 0.68)
            ribbon.cubicTo(r.width() * 0.3, r.height() * 0.44, r.width() * 0.68, r.height() * 0.82, r.width(), r.height() * 0.52)
            ribbon.lineTo(r.width(), r.height())
            ribbon.lineTo(0, r.height())
            ribbon.closeSubpath()
            rg = QLinearGradient(0, r.height() * 0.45, 0, r.height())
            rg.setColorAt(0.0, QColor(255, 255, 255, 95))
            rg.setColorAt(1.0, QColor(85, 210, 245, 45))
            p.fillPath(ribbon, rg)
            # Floating soft translucent glass bokeh circles
            p.setPen(QPen(QColor(255, 255, 255, 120), 1.2))
            for bx, by, br, al in (
                (0.78, 0.16, 56, 75),
                (0.86, 0.28, 28, 90),
                (0.66, 0.22, 22, 65),
                (0.90, 0.62, 42, 60),
                (0.54, 0.72, 18, 55),
            ):
                oc = QPointF(r.width() * bx, r.height() * by)
                og = QRadialGradient(oc - QPointF(br * 0.25, br * 0.25), br * 1.2)
                og.setColorAt(0.0, QColor(255, 255, 255, al + 45))
                og.setColorAt(0.7, QColor(210, 248, 255, al))
                og.setColorAt(1.0, QColor(255, 255, 255, 0))
                p.setBrush(og)
                p.drawEllipse(oc, br, br)
            return

        if t.id == "kawaii":
            # Strawberry Milk (Hello Kitty Y2K Pink): creamy pearl gradient + Y2K sparkles & pastel hearts
            bg = QLinearGradient(r.topLeft(), r.bottomLeft())
            bg.setColorAt(0.0, QColor("#fff9fc"))
            bg.setColorAt(0.55, QColor("#ffe3f0"))
            bg.setColorAt(1.0, QColor("#ffc6df"))
            p.fillRect(r, bg)
            # Soft rosy-pearl radial bloom
            bloom = QRadialGradient(QPointF(r.width() * 0.28, r.height() * 0.36), max(10.0, r.width() * 0.5))
            bloom.setColorAt(0.0, QColor(255, 255, 255, 190))
            bloom.setColorAt(0.6, QColor(255, 170, 212, 65))
            bloom.setColorAt(1.0, QColor(255, 170, 212, 0))
            p.fillRect(r, bloom)
            # Floating soft pearl dots
            p.setPen(Qt.NoPen)
            for bx, by, br, al in ((0.82, 0.18, 44, 110), (0.89, 0.32, 22, 125), (0.72, 0.72, 34, 90), (0.58, 0.14, 16, 115)):
                p.setBrush(QColor(255, 255, 255, al))
                p.drawEllipse(QPointF(r.width() * bx, r.height() * by), br, br)
            # Crisp 4-point Y2K sparkle stars
            for sx, sy, sz in ((0.76, 0.15, 11), (0.88, 0.22, 8), (0.64, 0.26, 7), (0.92, 0.54, 10), (0.52, 0.74, 8)):
                cx, cy = r.width() * sx, r.height() * sy
                star = QPainterPath()
                star.moveTo(cx, cy - sz)
                star.quadTo(cx, cy, cx + sz, cy)
                star.quadTo(cx, cy, cx, cy + sz)
                star.quadTo(cx, cy, cx - sz, cy)
                star.quadTo(cx, cy, cx, cy - sz)
                p.fillPath(star, QColor(255, 255, 255, 225))
            return

        # Default: 2006 Apple Tuner (dark ambient album bleed + radial glow)
        p.fillRect(r, QColor("#07090c"))
        if self.ambient is not None:
            p.setOpacity(0.55)
            p.drawImage(
                r.adjusted(-r.width() * 0.15, -r.height() * 0.15, r.width() * 0.15, r.height() * 0.15),
                self.ambient,
            )
            p.setOpacity(1.0)
        veil = QLinearGradient(r.topLeft(), r.bottomLeft())
        veil.setColorAt(0, QColor(8, 10, 14, 150))
        veil.setColorAt(0.55, QColor(7, 9, 12, 200))
        veil.setColorAt(1, QColor(5, 6, 9, 240))
        p.fillRect(r, veil)
        glow = QRadialGradient(QPointF(r.width() * 0.27, r.height() * 0.38), max(10.0, r.width() * 0.45))
        glow.setColorAt(0, shade(self.accent, 46))
        glow.setColorAt(1, shade(self.accent, 0))
        p.fillRect(r, glow)
        side = QLinearGradient(r.topLeft(), r.topRight())
        side.setColorAt(0, QColor(0, 0, 0, 90))
        side.setColorAt(0.08, QColor(0, 0, 0, 0))
        p.fillRect(r, side)
