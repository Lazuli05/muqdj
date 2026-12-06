from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QRadialGradient
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget

from ...core.dj import DJSettings
from .. import theme
from ..state import PlayerState
from ..tracks import fmt_time
from ..widgets import BeatMeter, BlobButton, CoverArt, LyricsView, SeekBar, Visualizer, accent_of, label, shade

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


class DjSettingsPopup(QWidget):
    """A floating glass card with the four DJ knobs. Changes apply to the next pick."""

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
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(label("DJ SETTINGS", "Section"))
        head.addStretch(1)
        reset = BlobButton("djskip", 28, "DEFAULTS", tip="Back to the tuned defaults")
        reset.clicked.connect(self._defaults)
        head.addWidget(reset)
        lay.addLayout(head)
        self.sliders: dict[str, QSlider] = {}
        for key, title, lo, hi, desc in KNOBS:
            lay.addSpacing(8)
            t = QLabel(title)
            t.setFont(theme.display_font(10, 1.5))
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
        self.setFixedWidth(340)
        self._load(state.dj_settings)

    def _load(self, s: DJSettings):
        for key, sl in self.sliders.items():
            sl.blockSignals(True)
            sl.setValue(int(round(getattr(s, key) * 100)))
            sl.blockSignals(False)

    def _changed(self):
        self.state.set_dj_settings(DJSettings(**{k: sl.value() / 100 for k, sl in self.sliders.items()}))

    def _defaults(self):
        self._load(DJSettings())
        self._changed()

    def show_above(self, anchor: QWidget):
        self._load(self.state.dj_settings)
        self.adjustSize()
        g = anchor.mapToGlobal(QPoint(anchor.width() // 2, 0))
        self.move(g.x() - self.width() // 2, g.y() - self.height() - 12)
        self.show()


class Transport(QWidget):
    """DJ controls on the left, back · play · skip centred, shuffles and anything extra on the right."""

    def __init__(self, state: PlayerState, big: bool = True, right: tuple[QWidget, ...] | None = None):
        super().__init__()
        self.state = state
        s = 48 if big else 36
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12 if big else 8)
        self.shuf_album = BlobButton("shuffle", s - 10, tip="Shuffle this album")
        self.back = BlobButton("prev", s, tip="Back (restart, or previous song)")
        self.play = BlobButton("play", s + 24 if big else s + 6, tip="Play / pause")
        self.next = BlobButton("next", s, tip="Skip")
        self.djskip = BlobButton("djskip", s - 10, tip="DJ skip: jump to a new random seed and keep the DJ going")
        self.dj = BlobButton("dj", s - 8, "DJ" if big else "", checkable=True,
                             tip="DJ: from silence picks a random start; while playing, plays more like this song")
        self.reseed = BlobButton("reseed", s - 10, tip="DJ reseed: make this song the DJ's new baseline")
        self.tune = BlobButton("tune", s - 10, tip="DJ settings: variety, drift, seamless blends")
        self.shuf_all = BlobButton("shuffle", s - 8, "ALL" if big else "", tip="Shuffle the whole library")
        if big:
            lay.setSpacing(0)
            sides = []
            for group in ((self.dj, self.djskip, self.reseed, self.tune),
                          (self.back, self.play, self.next),
                          (self.shuf_album, self.shuf_all) + tuple(right or ())):
                box = QWidget()
                bl = QHBoxLayout(box)
                bl.setContentsMargins(0, 0, 0, 0)
                bl.setSpacing(12)
                for b in group:
                    bl.addWidget(b, 0, Qt.AlignVCenter)
                sides.append((box, bl))
            self.groups = [bl for _, bl in sides]
            sides[0][1].addStretch(1)
            sides[2][1].insertStretch(0, 1)
            sides[2][1].insertSpacing(3, 22)
            lay.addWidget(sides[0][0], 1)
            lay.addWidget(sides[1][0], 0)
            lay.addWidget(sides[2][0], 1)
        else:
            for b in (self.back, self.play, self.next, self.dj, self.reseed, self.djskip, self.tune):
                lay.addWidget(b, 0, Qt.AlignVCenter)
        self.popup = DjSettingsPopup(state, self)
        self.shuf_album.clicked.connect(self._shuffle_album)
        self.back.clicked.connect(state.back)
        self.play.clicked.connect(state.toggle)
        self.next.clicked.connect(state.next)
        self.djskip.clicked.connect(state.dj_skip)
        self.reseed.clicked.connect(state.dj_reseed)
        self.dj.clicked.connect(lambda: (state.dj_button(), self.dj.setChecked(state.dj_on)))
        self.tune.clicked.connect(lambda: self.popup.show_above(self.tune))
        self.shuf_all.clicked.connect(state.shuffle_library)
        state.media.playbackStateChanged.connect(self._sync)
        state.mode_changed.connect(self._sync)
        self._sync()

    def set_compact(self, compact: bool):
        for bl in getattr(self, "groups", []):
            bl.setSpacing(6 if compact else 12)
        self.layout().setSpacing(8 if compact else 0)

    def _shuffle_album(self):
        cur = self.state.current()
        album = self.state.album_of.get(cur) if cur is not None else None
        if album:
            self.state.play_album(album, shuffle=True)

    def _sync(self, *_):
        playing = self.state.media.playbackState() == QMediaPlayer.PlayingState
        self.play.set_icon("pause" if playing else "play")
        self.dj.setChecked(self.state.dj_on)


class ModeChips(QWidget):
    """Little lit capsules for what the player is doing: DJ, shuffle, lyrics, plus the DJ seed."""

    def __init__(self):
        super().__init__()
        self.modes: dict[str, bool] = {"DJ": False, "SHUFFLE": False, "LIBRARY": False, "SYNCED LYRICS": False,
                                       "LYRICS": False}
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
            w = fm.horizontalAdvance(name) + 22
            r = QRectF(x, 2, w, 18)
            path = QPainterPath()
            path.addRoundedRect(r, 9, 9)
            p.fillPath(path, shade(self.accent, 40))
            p.setPen(shade(self.accent, 170))
            p.drawPath(path)
            p.setPen(self.accent.lighter(130))
            p.drawText(r, Qt.AlignCenter, name)
            x += w + 8
        if x == 0:
            p.setPen(QColor(theme.FAINT))
            p.drawText(QRectF(0, 0, self.width(), 22), Qt.AlignLeft | Qt.AlignVCenter, "NOW PLAYING")
            x = fm.horizontalAdvance("NOW PLAYING") + 14
        if self.info:
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRectF(x + 4, 0, self.width() - x - 4, 22), Qt.AlignLeft | Qt.AlignVCenter,
                       fm.elidedText(self.info, Qt.ElideRight, int(self.width() - x - 4)))


class NowPlayingPage(QWidget):
    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.accent = QColor(theme.AQUA)
        self.ambient: QImage | None = None
        root = self.root = QVBoxLayout(self)
        root.setContentsMargins(46, 36, 46, 24)
        root.setSpacing(22)

        self.cover = CoverArt(0.18)
        self.chips = ModeChips()
        self.title = QLabel("Nothing playing")
        self.title.setFont(theme.display_font(25, 1.0))
        self.title.setWordWrap(True)
        self.title.setMaximumHeight(80)
        self.title.setStyleSheet(f"color: {theme.TEXT};")
        self.artist = QLabel("Press DJ and let the music pick itself")
        self.artist.setFont(theme.body_font(20, QFont.DemiBold))
        self.album = QLabel("")
        self.album.setFont(theme.body_font(15))
        self.album.setStyleSheet(f"color: {theme.MUTED};")
        self.vis = Visualizer(lambda: state.media.position())
        self.vis.setFixedHeight(118)
        self.vis.set_style(str(state.settings.value("visualizer", "bars")))
        self.vis.style_changed.connect(lambda st: state.settings.setValue("visualizer", st))
        self.beat = BeatMeter(self.vis)
        self.lyrics = LyricsView(lambda: state.media.position())
        self.compact: bool | None = None
        self.body: QWidget | None = None

        console = QFrame()
        console.setObjectName("Console")
        cl = QVBoxLayout(console)
        cl.setContentsMargins(30, 14, 30, 14)
        cl.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(14)
        self.pos = QLabel("0:00")
        self.dur = QLabel("0:00")
        for t in (self.pos, self.dur):
            t.setFont(theme.display_font(10, 1.0))
            t.setStyleSheet(f"color: {theme.MUTED};")
            t.setFixedWidth(64)
        self.pos.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.seek = SeekBar()
        bar.addWidget(self.pos)
        bar.addWidget(self.seek, 1)
        bar.addWidget(self.dur)
        cl.addLayout(bar)
        ic = label()
        ic.setPixmap(theme.icon_pixmap("volume", theme.MUTED, 16))
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setFixedWidth(120)
        self.vol.setValue(int(state.audio.volume() * 100))
        self.vol.valueChanged.connect(lambda v: state.set_volume(v / 100))
        self.transport = Transport(state, big=True, right=(ic, self.vol))
        cl.addWidget(self.transport)
        self.console_layout = cl
        root.addWidget(console)
        self._arrange(False)

        m = state.media
        m.positionChanged.connect(self._pos)
        m.durationChanged.connect(lambda d: (self.seek.setRange(0, d), self.dur.setText(fmt_time(d / 1000))))
        m.playbackStateChanged.connect(lambda st: setattr(self.vis, "playing", st == QMediaPlayer.PlayingState))
        self.seek.seeked.connect(m.setPosition)
        state.track_changed.connect(self._track)
        state.mode_changed.connect(self._modes)
        state.spectrum_ready.connect(lambda tid, f: tid == state.current() and self.vis.set_frames(f))
        state.lyrics_ready.connect(self._lyrics)
        state.covers.ready.connect(self._cover_ready)
        self._apply_accent(None)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        compact = self.width() < 980
        if compact != self.compact:
            self._arrange(compact)

    def _arrange(self, compact: bool):
        """Wide: cover on the left, everything else beside it. Narrow (half a screen):
        a smaller cover next to the song info, with the spectrum and lyrics full width below."""
        self.compact = compact
        holder = QWidget()
        info = QVBoxLayout()
        info.setSpacing(0)
        info.addWidget(self.chips)
        info.addSpacing(10 if compact else 14)
        info.addWidget(self.title)
        info.addSpacing(6 if compact else 8)
        info.addWidget(self.artist)
        info.addWidget(self.album)
        self.title.setFont(theme.display_font(19 if compact else 25, 1.0))
        self.artist.setFont(theme.body_font(17 if compact else 20, QFont.DemiBold))
        self.title.setMaximumHeight(60 if compact else 80)
        rest = QVBoxLayout()
        rest.setSpacing(0)
        rest.addWidget(self.vis)
        rest.addSpacing(6)
        rest.addWidget(self.beat)
        rest.addSpacing(14 if compact else 18)
        rest.addWidget(self.lyrics, 1)
        if compact:
            lay = QVBoxLayout(holder)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(18)
            top = QHBoxLayout()
            top.setSpacing(24)
            self.cover.setFixedSize(232, 232)
            top.addWidget(self.cover, 0, Qt.AlignTop)
            info.addStretch(1)
            top.addLayout(info, 1)
            lay.addLayout(top)
            lay.addLayout(rest, 1)
            self.root.setContentsMargins(26, 22, 26, 16)
            self.root.setSpacing(16)
            self.console_layout.setContentsMargins(20, 12, 20, 12)
            self.vol.setFixedWidth(72)
        else:
            lay = QHBoxLayout(holder)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(52)
            self.cover.setMinimumSize(200, 200)
            self.cover.setMaximumSize(16777215, 16777215)
            lay.addWidget(self.cover, 5)
            right = QVBoxLayout()
            right.setSpacing(0)
            right.addLayout(info)
            right.addSpacing(22)
            right.addLayout(rest, 1)
            lay.addLayout(right, 6)
            self.root.setContentsMargins(46, 36, 46, 24)
            self.root.setSpacing(22)
            self.console_layout.setContentsMargins(30, 14, 30, 14)
            self.vol.setFixedWidth(120)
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
        t = self.state.tracks[tid]
        a = self.state.album_of.get(tid)
        self.title.setText(t.title)
        self.artist.setText(t.artist or "Unknown artist")
        self.album.setText("  ·  ".join(str(x) for x in (t.album, t.year) if x))
        self.vis.set_frames(None)
        self.lyrics.set_lyrics([], [])
        self.chips.modes["SYNCED LYRICS"] = self.chips.modes["LYRICS"] = False
        img = self.state.covers.get(a, 600) if a else None
        self.cover.set_image(img)
        self._apply_accent(img)
        self._modes()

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
        for w in (self.vis, self.lyrics, self.chips):
            w.accent = c
            w.update()
        self.artist.setStyleSheet(f"color: {c.name()};")
        lo, hi = c.darker(135).name(), c.lighter(125).name()
        self.seek.setStyleSheet(
            "QSlider::groove:horizontal { height: 6px; border-radius: 3px; background: rgba(0,0,0,110);"
            " border: 1px solid rgba(255,255,255,22); }"
            f"QSlider::sub-page:horizontal {{ border-radius: 3px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0,"
            f" stop:0 {lo}, stop:1 {hi}); }}")
        self.update()

    def _lyrics(self, tid, timed, plain):
        if tid == self.state.current():
            self.lyrics.set_lyrics(timed, plain)
            self.chips.modes["SYNCED LYRICS"] = bool(timed)
            self.chips.modes["LYRICS"] = bool(not timed and any(plain))
            self.chips.update()

    def _modes(self):
        s = self.state
        self.chips.modes.update({"DJ": s.dj_on, "SHUFFLE": s.shuffle and s.mode != "all", "LIBRARY": s.mode == "all"})
        if s.dj_on and s.seed in s.tracks:
            self.chips.info = f"SEED  {s.tracks[s.seed].title}"
        else:
            self.chips.info = f"{s.pos + 1} / {len(s.queue)}" if s.queue else ""
        self.chips.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        p.fillRect(r, QColor("#07090c"))
        if self.ambient is not None:
            p.setOpacity(0.55)
            p.drawImage(r.adjusted(-r.width() * 0.15, -r.height() * 0.15, r.width() * 0.15, r.height() * 0.15),
                        self.ambient)
            p.setOpacity(1.0)
        veil = QLinearGradient(r.topLeft(), r.bottomLeft())
        veil.setColorAt(0, QColor(8, 10, 14, 150))
        veil.setColorAt(0.55, QColor(7, 9, 12, 200))
        veil.setColorAt(1, QColor(5, 6, 9, 240))
        p.fillRect(r, veil)
        glow = QRadialGradient(QPointF(r.width() * 0.27, r.height() * 0.38), r.width() * 0.45)
        glow.setColorAt(0, shade(self.accent, 46))
        glow.setColorAt(1, shade(self.accent, 0))
        p.fillRect(r, glow)
        side = QLinearGradient(r.topLeft(), r.topRight())
        side.setColorAt(0, QColor(0, 0, 0, 90))
        side.setColorAt(0.08, QColor(0, 0, 0, 0))
        p.fillRect(r, side)
