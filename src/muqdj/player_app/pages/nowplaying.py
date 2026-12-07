from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRectF, QSize, QVariantAnimation, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPixmap, QRadialGradient, QTransform)
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QSizePolicy, QSlider, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from ...core.audio import AudioSpecs
from ...core.dj import DJ_PRESETS, DJPickReason, DJSettings
from .. import theme
from ..state import PlayerState
from ..tracks import ask_new_playlist, fmt_time, track_menu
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


class CoverBackPanel(QFrame):
    """Back side of the flippable album cover: DJ Queue + Lookahead, or Album/Folder Tracklist."""

    flip_back = Signal()

    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.setObjectName("Glass")
        self._mode = "queue"  # "dj", "album", "queue"
        self._album_ids: list[int] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(6)
        self.heading = label("UP NEXT", "Section")
        head.addWidget(self.heading, 1)

        self.reroll_btn = QPushButton("RE-ROLL")
        self.reroll_btn.setObjectName("MiniChip")
        self.reroll_btn.setCursor(Qt.PointingHandCursor)
        self.reroll_btn.clicked.connect(state.reroll_dj_lookahead)
        head.addWidget(self.reroll_btn)

        self.save_btn = QPushButton("SAVE")
        self.save_btn.setObjectName("MiniChip")
        self.save_btn.setCursor(Qt.PointingHandCursor)
        self.save_btn.setToolTip("Save current queue as a playlist")
        self.save_btn.clicked.connect(self._save_playlist)
        head.addWidget(self.save_btn)

        self.flip_btn = QPushButton("COVER")
        self.flip_btn.setObjectName("MiniChip")
        self.flip_btn.setCursor(Qt.PointingHandCursor)
        self.flip_btn.setToolTip("Flip back to album cover")
        self.flip_btn.clicked.connect(self.flip_back.emit)
        head.addWidget(self.flip_btn)
        lay.addLayout(head)

        self.sub = label("", "Faint")
        lay.addWidget(self.sub)

        self.list = QueueListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideRight)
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

    def _save_playlist(self):
        s = self.state
        if self._mode == "album" and self._album_ids:
            ids = list(self._album_ids)
        elif s.dj_on:
            ids = list(s.queue[s.pos :]) if s.pos >= 0 else []
            ids += [tid for tid, _ in s.dj_lookahead if tid not in ids]
        else:
            ids = list(s.queue)
        if ids:
            ask_new_playlist(s, self, ids)

    def refresh(self):
        s = self.state
        cur = s.current()
        self.list.blockSignals(True)
        self.list.clear()
        self._album_ids = []

        if s.dj_on:
            self._mode = "dj"
            self.list.setDragEnabled(False)
            self.heading.setText("UP NEXT · AI DJ")
            self.sub.setText("Double-click any upcoming pick to play now")
            self.reroll_btn.setVisible(True)
            self.save_btn.setVisible(bool(cur or s.dj_lookahead))

            if cur is not None and cur in s.tracks:
                t = s.tracks[cur]
                it = QListWidgetItem(f">  {t.title}  —  {t.artist or 'Unknown'}  ({fmt_time(t.duration)})")
                it.setData(Qt.UserRole, ("cur", cur))
                it.setForeground(QColor(theme.AQUA))
                f = it.font()
                f.setBold(True)
                it.setFont(f)
                self.list.addItem(it)

            upcoming_manual = s.queue[s.pos + 1 :] if s.pos >= 0 else []
            for offset, tid in enumerate(upcoming_manual, start=1):
                t = s.tracks.get(tid)
                if not t:
                    continue
                it = QListWidgetItem(f"{offset}.  {t.title}  —  {t.artist or 'Unknown'}  ({fmt_time(t.duration)})")
                it.setData(Qt.UserRole, ("queue", s.pos + offset, tid))
                self.list.addItem(it)

            for rank, (tid, reason) in enumerate(s.dj_lookahead, start=1):
                t = s.tracks.get(tid)
                if not t:
                    continue
                badge = f"VIBE {reason.vibe_pct}%"
                if reason.used_blend:
                    badge += f" · BLEND {reason.blend_pct}%"
                it = QListWidgetItem(f"+{rank}  {t.title}  —  {t.artist or 'Unknown'}   [{badge}]")
                it.setData(Qt.UserRole, ("lookahead", tid))
                it.setForeground(QColor(theme.TEXT if rank == 1 else theme.MUTED))
                self.list.addItem(it)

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
                self.heading.setText(alb.title.upper()[:34])
                self.sub.setText(f"{alb.artist}  ·  {len(alb.track_ids)} tracks")
                self.save_btn.setVisible(True)
                for idx, tid in enumerate(alb.track_ids):
                    t = s.tracks.get(tid)
                    if not t:
                        continue
                    is_cur = tid == cur
                    num = t.track_no or (idx + 1)
                    prefix = ">  " if is_cur else f"{num:02d}.  "
                    it = QListWidgetItem(f"{prefix}{t.title}   ({fmt_time(t.duration)})")
                    it.setData(Qt.UserRole, ("album", idx, tid))
                    if is_cur:
                        it.setForeground(QColor(theme.AQUA))
                        f = it.font()
                        f.setBold(True)
                        it.setFont(f)
                    self.list.addItem(it)
            elif s.queue:
                self._mode = "queue"
                self.list.setDragEnabled(True)
                self.heading.setText("QUEUE")
                self.sub.setText(f"{len(s.queue)} tracks · drag to reorder")
                self.save_btn.setVisible(True)
                for idx, tid in enumerate(s.queue):
                    t = s.tracks.get(tid)
                    if not t:
                        continue
                    is_cur = idx == s.pos
                    prefix = ">  " if is_cur else f"{idx + 1}.  "
                    it = QListWidgetItem(f"{prefix}{t.title}  —  {t.artist or 'Unknown'}  ({fmt_time(t.duration)})")
                    it.setData(Qt.UserRole, ("queue", idx, tid))
                    if is_cur:
                        it.setForeground(QColor(theme.AQUA))
                        f = it.font()
                        f.setBold(True)
                        it.setFont(f)
                    elif idx < s.pos:
                        it.setForeground(QColor(theme.FAINT))
                    self.list.addItem(it)
            else:
                self._mode = "queue"
                self.list.setDragEnabled(False)
                self.heading.setText("QUEUE")
                self.sub.setText("Nothing queued yet")
                self.save_btn.setVisible(False)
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

        self.title.setFont(theme.display_font(18 if compact else 24, 1.0))
        self.artist_btn.setFont(theme.body_font(16 if compact else 19, QFont.DemiBold))
        self.title.setMaximumHeight(56 if compact else 74)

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
        self.dj_match_lbl.setStyleSheet(f"color: {c.lighter(120).name()};")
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
        self.title.setFont(theme.display_font(18 if compact else 24, 1.0))
        self.artist_btn.setFont(theme.body_font(16 if compact else 19, QFont.DemiBold))
        self.album_btn.setFont(theme.body_font(14))
        self.specs_lbl.setFont(theme.display_font(9, 1.1))
        self.dj_match_lbl.setFont(theme.display_font(9, 1.1))
        for t in (self.pos, self.dur):
            t.setFont(theme.display_font(10, 1.0))
        self.chips.update()
        self.lyrics.update()
        self.vis.update()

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
