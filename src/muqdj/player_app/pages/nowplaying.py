from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath,
                           QRadialGradient)
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QFrame, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QSlider, QStackedWidget, QToolButton, QVBoxLayout,
                               QWidget)

from ...core.audio import AudioSpecs
from ...core.dj import DJ_PRESETS, DJPickReason, DJSettings
from .. import theme
from ..state import PlayerState
from ..tracks import ask_new_playlist, fmt_time, track_menu
from ..widgets import (BeatMeter, BlobButton, CoverArt, LcdTelemetryStrip, LyricsView, SeekBar, SmoothScroll,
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
                btn = QPushButton(name.upper())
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
        self.reseed = BlobButton("reseed", s - 10, tip="DJ reseed: make this song the DJ's new baseline")
        self.tune = BlobButton("tune", s - 10, tip="DJ & audio settings: presets, crossfade, ReplayGain")
        self.shuf_all = BlobButton("shuffle", s - 10, "ALL" if big else "", tip="Shuffle the whole library")
        self.heart = BlobButton("heart", s - 10, checkable=True, tip="Favorite track (F)")

        if big:
            lay.setSpacing(0)
            sides = []
            for group in (
                (self.dj, self.djskip, self.reseed, self.tune),
                (self.back, self.play, self.next),
                (self.heart, self.repeat, self.shuf, self.shuf_all) + tuple(right or ()),
            ):
                box = QWidget()
                bl = QHBoxLayout(box)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.setSpacing(10)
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
        self.shuf_all.clicked.connect(state.shuffle_library)

        state.playback_state_changed.connect(self._sync)
        state.mode_changed.connect(self._sync)
        state.track_changed.connect(self._sync)
        state.stats_changed.connect(self._sync)
        self._sync()

    def set_compact(self, compact: bool):
        for bl in getattr(self, "groups", []):
            bl.setSpacing(5 if compact else 10)
        self.layout().setSpacing(6 if compact else 0)
        self.shuf_all.setVisible(not compact)

    def _sync(self, *_):
        playing = self.state.is_playing()
        self.play.set_icon("pause" if playing else "play")
        self.dj.setChecked(self.state.dj_on)
        self.shuf.setChecked(self.state.shuffle)
        rm = self.state.repeat_mode
        self.repeat.set_icon("repeat_one" if rm == "one" else "repeat")
        self.repeat.setChecked(rm != "off")
        self.repeat.setToolTip({"off": "Repeat: off", "all": "Repeat: all", "one": "Repeat: one"}[rm])
        fav = self.state.is_favorite(self.state.current())
        self.heart.setChecked(fav)
        self.heart.set_icon("heart_filled" if fav else "heart")


class ModeChips(QWidget):
    """Little lit capsules for what the player is doing: DJ, shuffle, repeat, crossfade, lyrics."""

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
        self.setFixedHeight(22)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = theme.display_font(8, 1.5)
        p.setFont(f)
        fm = QFontMetrics(f)
        x = 0.0
        for name, on in self.modes.items():
            if not on:
                continue
            w = fm.horizontalAdvance(name) + 20
            r = QRectF(x, 2, w, 18)
            path = QPainterPath()
            path.addRoundedRect(r, 9, 9)
            p.fillPath(path, shade(self.accent, 40))
            p.setPen(shade(self.accent, 170))
            p.drawPath(path)
            p.setPen(self.accent.lighter(130))
            p.drawText(r, Qt.AlignCenter, name)
            x += w + 7
        if x == 0:
            p.setPen(QColor(theme.FAINT))
            p.drawText(QRectF(0, 0, self.width(), 22), Qt.AlignLeft | Qt.AlignVCenter, "NOW PLAYING")
            x = fm.horizontalAdvance("NOW PLAYING") + 14
        if self.info and self.width() - x - 4 > 20:
            p.setPen(QColor(theme.MUTED))
            p.drawText(
                QRectF(x + 4, 0, self.width() - x - 4, 22),
                Qt.AlignLeft | Qt.AlignVCenter,
                fm.elidedText(self.info, Qt.ElideRight, int(self.width() - x - 4)),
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


class UpNextPanel(QWidget):
    """Queue manager with drag-to-reorder + live AI DJ 3-track lookahead."""

    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(6)

        self.queue_list = QueueListWidget()
        self.queue_list.itemDoubleClicked.connect(self._jump)
        self.queue_list.reordered.connect(self._reordered)
        self.queue_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.queue_list.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.queue_list, 3)

        self.dj_box = QFrame()
        self.dj_box.setObjectName("Glass")
        dl = QVBoxLayout(self.dj_box)
        dl.setContentsMargins(12, 8, 12, 8)
        dl.setSpacing(4)
        dh = QHBoxLayout()
        dh.addWidget(label("AI DJ LOOKAHEAD", "Section"))
        dh.addStretch(1)
        self.reroll_btn = QPushButton("RE-ROLL")
        self.reroll_btn.setObjectName("MiniChip")
        self.reroll_btn.setCursor(Qt.PointingHandCursor)
        self.reroll_btn.clicked.connect(state.reroll_dj_lookahead)
        dh.addWidget(self.reroll_btn)
        dl.addLayout(dh)

        self.lookahead_list = QListWidget()
        self.lookahead_list.setFixedHeight(96)
        self.lookahead_list.itemDoubleClicked.connect(self._play_lookahead)
        self.lookahead_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lookahead_list.customContextMenuRequested.connect(self._lookahead_menu)
        dl.addWidget(self.lookahead_list)
        lay.addWidget(self.dj_box, 0)

        state.queue_changed.connect(self.refresh)
        state.track_changed.connect(lambda _: self.refresh())
        state.dj_lookahead_changed.connect(self._refresh_lookahead)
        state.mode_changed.connect(self._refresh_lookahead)
        self.refresh()

    def refresh(self):
        s = self.state
        self.queue_list.blockSignals(True)
        self.queue_list.clear()
        if not s.queue:
            empty = QListWidgetItem("Queue is empty — press DJ or play an album")
            empty.setFlags(Qt.NoItemFlags)
            empty.setForeground(QColor(theme.FAINT))
            self.queue_list.addItem(empty)
        else:
            for idx, tid in enumerate(s.queue):
                t = s.tracks.get(tid)
                if not t:
                    continue
                is_cur = idx == s.pos
                prefix = ">  " if is_cur else f"{idx + 1}.  "
                txt = f"{prefix}{t.title}  —  {t.artist or 'Unknown'}  ({fmt_time(t.duration)})"
                it = QListWidgetItem(txt)
                it.setData(Qt.UserRole, (idx, tid))
                if is_cur:
                    it.setForeground(QColor(theme.AQUA))
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                elif idx < s.pos:
                    it.setForeground(QColor(theme.FAINT))
                self.queue_list.addItem(it)
            if 0 <= s.pos < self.queue_list.count():
                self.queue_list.scrollToItem(self.queue_list.item(s.pos))
        self.queue_list.blockSignals(False)
        self._refresh_lookahead()

    def _refresh_lookahead(self):
        s = self.state
        show = s.dj_on and bool(s.dj_lookahead)
        self.dj_box.setVisible(show)
        self.lookahead_list.clear()
        if not show:
            return
        for rank, (tid, reason) in enumerate(s.dj_lookahead, start=1):
            t = s.tracks.get(tid)
            if not t:
                continue
            badge = f"VIBE {reason.vibe_pct}%"
            if reason.used_blend:
                badge += f" · BLEND {reason.blend_pct}%"
            it = QListWidgetItem(f"+{rank}  {t.title}  —  {t.artist or 'Unknown'}   [{badge}]")
            it.setData(Qt.UserRole, tid)
            it.setForeground(QColor(theme.TEXT if rank == 1 else theme.MUTED))
            self.lookahead_list.addItem(it)

    def _jump(self, item: QListWidgetItem):
        data = item.data(Qt.UserRole)
        if data:
            self.state.jump_to_queue(data[0])

    def _reordered(self, src: int, dst: int):
        if self.state.queue:
            self.state.move_queue_item(src, dst)

    def _menu(self, pos):
        it = self.queue_list.itemAt(pos)
        data = it.data(Qt.UserRole) if it else None
        if not data:
            return
        idx, tid = data
        if idx != self.state.pos:
            m = QMenu(self)
            m.addAction(theme.icon("play"), "Jump to track", lambda: self.state.jump_to_queue(idx))
            m.addAction(theme.icon("trash", "#ff7a8a"), "Remove from queue", lambda: self.state.remove_from_queue([idx]))
            m.addSeparator()
            m.addAction(theme.icon("dj", theme.AQUA), "Track options…",
                        lambda: track_menu(self.state, [tid], self, self.queue_list.viewport().mapToGlobal(pos)))
            m.exec(self.queue_list.viewport().mapToGlobal(pos))
        else:
            track_menu(self.state, [tid], self, self.queue_list.viewport().mapToGlobal(pos))

    def _play_lookahead(self, item: QListWidgetItem):
        tid = item.data(Qt.UserRole)
        if tid in self.state.tracks:
            self.state.play_next([tid])
            self.state.next()

    def _lookahead_menu(self, pos):
        it = self.lookahead_list.itemAt(pos)
        tid = it.data(Qt.UserRole) if it else None
        if tid in self.state.tracks:
            track_menu(self.state, [tid], self, self.lookahead_list.viewport().mapToGlobal(pos))


class SimilarPanel(QWidget):
    """Top sonic neighbors for the playing track with similarity % bars and quick actions."""

    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(4)
        self.list = QListWidget()
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.verticalScrollBar().setSingleStep(16)
        self.smooth = SmoothScroll(self.list, step=90)
        self.list.itemDoubleClicked.connect(self._play_item)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.list, 1)
        state.track_changed.connect(self.refresh)
        state.library_changed.connect(lambda: self.refresh(state.current()))

    def refresh(self, tid: int | None = None):
        if tid is None:
            tid = self.state.current()
        self.list.clear()
        idx = self.state.index
        if tid is None or idx is None or tid not in self.state.encoded:
            it = QListWidgetItem("Play an encoded song to inspect sonic neighbors")
            it.setFlags(Qt.NoItemFlags)
            it.setForeground(QColor(theme.FAINT))
            self.list.addItem(it)
            return
        neighbors = idx.neighbors_of(tid, k=12)
        if not neighbors:
            it = QListWidgetItem("No other encoded tracks in this library yet")
            it.setFlags(Qt.NoItemFlags)
            it.setForeground(QColor(theme.FAINT))
            self.list.addItem(it)
            return
        for n_tid, score in neighbors:
            t = self.state.tracks.get(n_tid)
            if not t:
                continue
            pct = int(round(max(0.0, min(1.0, score)) * 100))
            it = QListWidgetItem()
            it.setData(Qt.UserRole, n_tid)
            it.setSizeHint(QSize(0, 42))
            self.list.addItem(it)
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(8, 3, 6, 3)
            rl.setSpacing(8)
            info = QVBoxLayout()
            info.setSpacing(0)
            tl = QLabel(t.title)
            tl.setStyleSheet(f"color: {theme.TEXT}; font-weight: 600; font-size: 12px;")
            al = QLabel(t.artist or "Unknown artist")
            al.setStyleSheet(f"color: {theme.MUTED}; font-size: 11px;")
            info.addWidget(tl)
            info.addWidget(al)
            rl.addLayout(info, 1)

            pct_lbl = QLabel(f"{pct}%")
            pct_lbl.setFont(theme.display_font(8, 0.5))
            pct_lbl.setStyleSheet(f"color: {theme.AQUA};")
            pct_lbl.setFixedWidth(36)
            pct_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            rl.addWidget(pct_lbl)

            for ic, tip, fn in (
                ("play", "Play now", lambda _=False, x=n_tid: self.state.play_list([x])),
                ("queue", "Play next", lambda _=False, x=n_tid: self.state.play_next([x])),
                ("dj", "Start DJ from this track", lambda _=False, x=n_tid: self.state.start_dj(x)),
            ):
                b = QToolButton()
                b.setIcon(theme.icon(ic, theme.MUTED, theme.AQUA, 14))
                b.setIconSize(QSize(14, 14))
                b.setFixedSize(24, 24)
                b.setCursor(Qt.PointingHandCursor)
                b.setToolTip(tip)
                b.setStyleSheet(
                    "QToolButton { border: 1px solid #2c3440; border-radius: 12px; background: rgba(14,18,24,180); }"
                    f"QToolButton:hover {{ border-color: {theme.AQUA}; background: rgba(79,216,255,35); }}"
                )
                b.clicked.connect(fn)
                rl.addWidget(b)
            self.list.setItemWidget(it, row)

    def _play_item(self, it: QListWidgetItem):
        tid = it.data(Qt.UserRole)
        if tid in self.state.tracks:
            self.state.play_list([tid])

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        tid = it.data(Qt.UserRole) if it else None
        if tid in self.state.tracks:
            track_menu(self.state, [tid], self, self.list.viewport().mapToGlobal(pos))


class NowPlayingPage(QWidget):
    faceplate_requested = Signal()

    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.accent = QColor(theme.AQUA)
        self.ambient: QImage | None = None
        self._user_pinned_tab: int | None = None
        self._last_specs: AudioSpecs | None = None
        root = self.root = QVBoxLayout(self)
        root.setContentsMargins(46, 28, 46, 20)
        root.setSpacing(18)

        self.cover = CoverArt(0.18)
        self.chips = ModeChips()
        self.title = QLabel("Nothing playing")
        self.title.setFont(theme.display_font(24, 1.0))
        self.title.setWordWrap(True)
        self.title.setMaximumHeight(74)
        self.title.setStyleSheet(f"color: {theme.TEXT};")

        self.artist_btn = QPushButton("Press DJ and let the music pick itself")
        self.artist_btn.setObjectName("LinkBtn")
        self.artist_btn.setFont(theme.body_font(19, QFont.DemiBold))
        self.artist_btn.setCursor(Qt.PointingHandCursor)
        self.artist_btn.clicked.connect(self._jump_artist)

        self.album_btn = QPushButton("")
        self.album_btn.setObjectName("LinkBtn")
        self.album_btn.setFont(theme.body_font(14))
        self.album_btn.setStyleSheet(f"color: {theme.MUTED};")
        self.album_btn.setCursor(Qt.PointingHandCursor)
        self.album_btn.clicked.connect(self._jump_album)

        # Recessed Car-Stereo Aqua LCD Telemetry Strip
        self.lcd = LcdTelemetryStrip(height=28)

        self.vis = Visualizer(lambda: state.position())
        self.vis.setFixedHeight(108)
        self.vis.set_style(str(state.settings.value("visualizer", "led")))
        self.vis.style_changed.connect(lambda st: state.settings.setValue("visualizer", st))
        self.beat = BeatMeter(self.vis)

        # Right panel switcher: LYRICS | UP NEXT | SIMILAR
        self.panel_bar = QWidget()
        pbl = QHBoxLayout(self.panel_bar)
        pbl.setContentsMargins(0, 0, 0, 0)
        pbl.setSpacing(6)
        self.panel_group = QButtonGroup(self)
        for idx, title in enumerate(("LYRICS", "UP NEXT", "SIMILAR")):
            btn = QPushButton(title)
            btn.setObjectName("SubTab")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            self.panel_group.addButton(btn, idx)
            pbl.addWidget(btn)
        self.panel_group.button(0).setChecked(True)
        self.panel_group.idClicked.connect(self._switch_panel_manual)
        pbl.addStretch(1)

        # Contextual controls for Lyrics (sync offset) and Up Next (Save / Clear)
        self.offset_box = QWidget()
        ol = QHBoxLayout(self.offset_box)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.setSpacing(4)
        self.off_minus = QPushButton("-0.5s")
        self.off_val = QPushButton("0.0s")
        self.off_plus = QPushButton("+0.5s")
        for b in (self.off_minus, self.off_val, self.off_plus):
            b.setObjectName("MiniChip")
            b.setCursor(Qt.PointingHandCursor)
            ol.addWidget(b)
        self.offset_box.hide()
        pbl.addWidget(self.offset_box)

        self.queue_ctrl_box = QWidget()
        ql = QHBoxLayout(self.queue_ctrl_box)
        ql.setContentsMargins(0, 0, 0, 0)
        ql.setSpacing(4)
        self.save_q_btn = QPushButton("SAVE PLAYLIST")
        self.save_q_btn.setObjectName("MiniChip")
        self.save_q_btn.setCursor(Qt.PointingHandCursor)
        self.save_q_btn.clicked.connect(lambda: state.queue and ask_new_playlist(state, self, list(state.queue)))
        self.clear_q_btn = QPushButton("CLEAR")
        self.clear_q_btn.setObjectName("MiniChip")
        self.clear_q_btn.setCursor(Qt.PointingHandCursor)
        self.clear_q_btn.clicked.connect(state.clear_upcoming)
        ql.addWidget(self.save_q_btn)
        ql.addWidget(self.clear_q_btn)
        self.queue_ctrl_box.hide()
        pbl.addWidget(self.queue_ctrl_box)

        self.lyrics = LyricsView(lambda: state.position())
        self.lyrics.seek_requested.connect(state.seek)
        self.lyrics.offset_changed.connect(self._on_offset_changed)
        self.off_minus.clicked.connect(lambda: self.lyrics.nudge_offset(-0.5))
        self.off_val.clicked.connect(self.lyrics.reset_offset)
        self.off_plus.clicked.connect(lambda: self.lyrics.nudge_offset(0.5))

        self.up_next = UpNextPanel(state)
        self.similar = SimilarPanel(state)

        self.right_stack = QStackedWidget()
        self.right_stack.addWidget(self.lyrics)
        self.right_stack.addWidget(self.up_next)
        self.right_stack.addWidget(self.similar)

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

        self.mini_btn = BlobButton("mini", 34, tip="Car-Stereo Faceplate Mini-Player Mode")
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
        self._refresh_lcd()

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

    def _switch_panel_manual(self, idx: int):
        self._user_pinned_tab = idx
        self._set_panel(idx)

    def _set_panel(self, idx: int):
        self.panel_group.button(idx).setChecked(True)
        self.right_stack.setCurrentIndex(idx)
        self.offset_box.setVisible(idx == 0 and bool(self.lyrics.timed))
        self.queue_ctrl_box.setVisible(idx == 1)
        if idx == 2:
            self.similar.refresh(self.state.current())

    def _on_offset_changed(self, sec: float):
        sign = "+" if sec > 0 else ""
        self.off_val.setText(f"{sign}{sec:.1f}s")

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
        info.addSpacing(8)
        info.addWidget(self.lcd)

        self.title.setFont(theme.display_font(18 if compact else 24, 1.0))
        self.artist_btn.setFont(theme.body_font(16 if compact else 19, QFont.DemiBold))
        self.title.setMaximumHeight(56 if compact else 74)

        rest = QVBoxLayout()
        rest.setSpacing(0)
        rest.addWidget(self.vis)
        rest.addSpacing(4)
        rest.addWidget(self.beat)
        rest.addSpacing(10 if compact else 14)
        rest.addWidget(self.panel_bar)
        rest.addSpacing(6)
        rest.addWidget(self.right_stack, 1)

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
        self.offset_box.hide()
        self._last_specs = self.state.specs_cache.get(tid)
        self.chips.modes["SYNCED LYRICS"] = self.chips.modes["LYRICS"] = False
        img = self.state.covers.get(a, 600) if a else None
        self.cover.set_image(img)
        self._apply_accent(img)
        self._modes()
        self._refresh_lcd()

    def _on_specs(self, tid: int, specs: AudioSpecs):
        if tid == self.state.current():
            self._last_specs = specs
            self._refresh_lcd()

    def _on_dj_reason(self, _reason: DJPickReason | None):
        self._refresh_lcd()

    def _refresh_lcd(self):
        s = self.state
        left_parts: list[str] = []
        if self._last_specs is not None:
            summary = self._last_specs.lcd_summary()
            if summary:
                left_parts.append(summary)
            if s.replaygain_on and self._last_specs.replaygain_db is not None:
                left_parts.append(f"RG {self._last_specs.replaygain_db:+.1f}")
        if s.crossfade_sec >= 0.3:
            xf = f"{s.crossfade_sec:g}"
            left_parts.append(f"XF {xf}S")
        left = " · ".join(left_parts) if left_parts else ("AUDIO STANDBY" if s.current() is None else "PLAYING")

        right = ""
        if s.dj_on:
            if s.dj_reason is not None:
                right = s.dj_reason.lcd_summary()
            else:
                right = "DJ SEED ACTIVE"
        elif s.queue:
            right = f"TRACK {s.pos + 1} / {len(s.queue)}"
        self.lcd.set_readout(left, right)

    def _cover_ready(self, key, size):
        a = self.state.album_of.get(self.state.current())
        if a and a.key == key and size == 600:
            img = self.state.covers.get(a, 600)
            self.cover.set_image(img)
            self._apply_accent(img)

    def _apply_accent(self, img: QImage | None):
        c = accent_of(img)
        self.accent = c
        self.ambient = None
        if img is not None and not img.isNull():
            self.ambient = img.scaled(6, 6, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self.cover.set_accent(c)
        for w in (self.vis, self.lyrics, self.chips):
            w.accent = c
            w.update()
        self.artist_btn.setStyleSheet(f"color: {c.name()};")
        lo, hi = c.darker(135).name(), c.lighter(125).name()
        self.seek.setStyleSheet(
            "QSlider::groove:horizontal { height: 6px; border-radius: 3px; background: rgba(0,0,0,110);"
            " border: 1px solid rgba(255,255,255,22); }"
            f"QSlider::sub-page:horizontal {{ border-radius: 3px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0,"
            f" stop:0 {lo}, stop:1 {hi}); }}"
        )
        self.update()

    def _lyrics(self, tid, timed, plain):
        if tid != self.state.current():
            return
        self.lyrics.set_lyrics(timed, plain)
        has_any = bool(timed or any(plain))
        self.chips.modes["SYNCED LYRICS"] = bool(timed)
        self.chips.modes["LYRICS"] = bool(not timed and any(plain))
        self.chips.update()
        self.offset_box.setVisible(self.right_stack.currentIndex() == 0 and bool(timed))
        # Smart auto-fallback if user hasn't pinned a panel
        if self._user_pinned_tab is None:
            self._set_panel(0 if has_any else 1)

    def _modes(self):
        s = self.state
        self.chips.modes.update({
            "DJ": s.dj_on,
            "SHUFFLE": s.shuffle and s.mode != "all",
            "REPEAT": s.repeat_mode != "off",
            "LIBRARY": s.mode == "all",
        })
        if s.dj_on and s.seed in s.tracks:
            self.chips.info = f"SEED  {s.tracks[s.seed].title}"
        else:
            self.chips.info = f"{s.pos + 1} / {len(s.queue)}" if s.queue else ""
        self.chips.update()
        self._refresh_lcd()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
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
