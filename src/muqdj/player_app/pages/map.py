"""Sonic Map 2.0: cached HiDPI scatter map with live DJ trail, glowing neighbor filaments,
search highlight, visual hold-to-pickup ring, and a floating glass Track Inspector Card."""

from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QDrag, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QRadialGradient, QTransform)
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QPushButton, QToolButton, QVBoxLayout, QWidget)

from .. import theme
from ..state import PlayerState
from ..tracks import MIME, ask_new_playlist, mime_tracks, track_menu, track_mime
from ..widgets import BlobButton, SmoothScroll, label, placeholder_cover

EXTENT = 1.15
GRID = 300
SIGMA = 0.05
THRESHOLD = 0.42
SHARE_MIN = 0.22
SHARE_RAMP = 0.12
HOLD_MS = 320

_AXIS = np.linspace(-EXTENT, EXTENT, GRID, dtype=np.float32)

_CASES = {
    1: [(3, 2)], 2: [(2, 1)], 3: [(3, 1)], 4: [(0, 1)], 5: [(3, 0), (2, 1)], 6: [(0, 2)], 7: [(3, 0)],
    8: [(3, 0)], 9: [(0, 2)], 10: [(3, 2), (0, 1)], 11: [(0, 1)], 12: [(3, 1)], 13: [(2, 1)], 14: [(3, 2)],
}


def zone_field(xy: np.ndarray) -> np.ndarray:
    gx = np.exp(-((_AXIS[None, :] - xy[:, 0:1]) ** 2) / (2 * SIGMA ** 2))
    gy = np.exp(-((_AXIS[None, :] - xy[:, 1:2]) ** 2) / (2 * SIGMA ** 2))
    return gy.T @ gx


def zone_fill(field: np.ndarray, colour: QColor) -> QImage:
    alpha = (np.clip((field - THRESHOLD) / 0.3, 0, 1) * 60).astype(np.float32)
    rgba = np.zeros((GRID, GRID, 4), np.uint8)
    a = alpha / 255
    rgba[..., 0] = colour.blue() * a
    rgba[..., 1] = colour.green() * a
    rgba[..., 2] = colour.red() * a
    rgba[..., 3] = alpha
    rgba = np.ascontiguousarray(rgba[::-1])
    return QImage(rgba.data, GRID, GRID, GRID * 4, QImage.Format_ARGB32_Premultiplied).copy()


def zone_outline(field: np.ndarray) -> QPainterPath:
    """Trace the THRESHOLD contour of a field into a path in map coordinates."""
    above = field > THRESHOLD
    case = (above[:-1, :-1] * 8 + above[:-1, 1:] * 4 + above[1:, 1:] * 2 + above[1:, :-1] * 1).astype(np.int8)
    n = GRID

    def edge_point(eid: int) -> tuple[float, float]:
        if eid < n * n:
            y, x = divmod(eid, n)
            a, b = field[y, x], field[y, x + 1]
            t = (THRESHOLD - a) / (b - a) if b != a else 0.5
            gx, gy = x + t, y
        else:
            y, x = divmod(eid - n * n, n)
            a, b = field[y, x], field[y + 1, x]
            t = (THRESHOLD - a) / (b - a) if b != a else 0.5
            gx, gy = x, y + t
        step = 2 * EXTENT / (n - 1)
        return -EXTENT + gx * step, -EXTENT + gy * step

    links: dict[int, list[int]] = {}
    ys, xs = np.nonzero((case > 0) & (case < 15))
    for y, x in zip(ys.tolist(), xs.tolist()):
        ids = (y * n + x, n * n + y * n + x + 1, (y + 1) * n + x, n * n + y * n + x)
        for e1, e2 in _CASES[int(case[y, x])]:
            a, b = ids[e1], ids[e2]
            links.setdefault(a, []).append(b)
            links.setdefault(b, []).append(a)

    path = QPainterPath()
    seen: set[int] = set()
    for start in links:
        if start in seen:
            continue
        seen.add(start)
        path.moveTo(*edge_point(start))
        prev, cur = None, start
        while True:
            nxt = next((e for e in links[cur] if e != prev and e not in seen), None)
            if nxt is None:
                if start in links[cur] and cur != start:
                    path.closeSubpath()
                break
            seen.add(nxt)
            path.lineTo(*edge_point(nxt))
            prev, cur = cur, nxt
    return path


def dot_icon(colour: QColor, size: int = 14) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QRadialGradient(size * 0.38, size * 0.35, size * 0.6)
    g.setColorAt(0, colour.lighter(160))
    g.setColorAt(1, colour)
    p.setBrush(g)
    p.setPen(QPen(QColor(0, 0, 0, 140), 1))
    p.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    p.end()
    return pm


class TrackInspectorCard(QFrame):
    """Floating glass inspector card for the currently selected dot on the Sonic Map."""

    neighbors_toggled = Signal(bool)
    closed = Signal()

    def __init__(self, state: PlayerState, parent=None):
        super().__init__(parent)
        self.state = state
        self.tid: int | None = None
        self.setObjectName("InspectorCard")
        self.setFixedWidth(330)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.thumb = QLabel()
        self.thumb.setFixedSize(56, 56)
        self.thumb.setStyleSheet("border: 1px solid #4a5462; border-radius: 8px; background: #0b0e12;")
        top.addWidget(self.thumb)

        info = QVBoxLayout()
        info.setSpacing(2)
        self.title = label("", wrap=False)
        self.title.setStyleSheet(f"color: {theme.TEXT}; font-weight: 700; font-size: 13px;")
        self.artist = label("", "Sub")
        self.artist.setStyleSheet(f"color: {theme.AQUA}; font-size: 12px;")
        self.genres = label("", "Faint")
        info.addWidget(self.title)
        info.addWidget(self.artist)
        info.addWidget(self.genres)
        top.addLayout(info, 1)

        close_btn = QToolButton()
        close_btn.setIcon(theme.icon("close", theme.MUTED, size=14))
        close_btn.setFixedSize(24, 24)
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setStyleSheet("QToolButton { border: none; background: transparent; }")
        close_btn.clicked.connect(self._close)
        top.addWidget(close_btn, 0, Qt.AlignTop)
        lay.addLayout(top)

        btns = QHBoxLayout()
        btns.setSpacing(6)
        self.play_btn = QPushButton("PLAY")
        self.play_btn.setObjectName("PillAqua")
        self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.clicked.connect(lambda: self.tid is not None and state.play_list([self.tid]))

        self.dj_btn = QPushButton("DJ")
        self.dj_btn.setObjectName("Pill")
        self.dj_btn.setCursor(Qt.PointingHandCursor)
        self.dj_btn.clicked.connect(lambda: self.tid is not None and state.start_dj(self.tid))

        self.pl_btn = QPushButton("+ PLAYLIST")
        self.pl_btn.setObjectName("Pill")
        self.pl_btn.setCursor(Qt.PointingHandCursor)
        self.pl_btn.clicked.connect(self._playlist_menu)

        for b in (self.play_btn, self.dj_btn, self.pl_btn):
            btns.addWidget(b)
        lay.addLayout(btns)

        self.nb_btn = QPushButton("SHOW NEIGHBORS (TOP 10)")
        self.nb_btn.setObjectName("MiniChip")
        self.nb_btn.setCheckable(True)
        self.nb_btn.setCursor(Qt.PointingHandCursor)
        self.nb_btn.toggled.connect(self.neighbors_toggled)
        lay.addWidget(self.nb_btn)

        state.covers.ready.connect(lambda *_: self.isVisible() and self.tid is not None and self._update_thumb())
        self.hide()

    def show_track(self, tid: int):
        t = self.state.tracks.get(tid)
        if t is None:
            self.hide()
            return
        self.tid = tid
        fm = self.title.fontMetrics()
        self.title.setText(fm.elidedText(t.title, Qt.ElideRight, 190))
        self.artist.setText(self.artist.fontMetrics().elidedText(t.artist or "Unknown artist", Qt.ElideRight, 190))
        gs = " · ".join(self.state.genres_of.get(tid, [])) or "No auto genre"
        self.genres.setText(self.genres.fontMetrics().elidedText(gs, Qt.ElideRight, 190))
        self._update_thumb()
        self.adjustSize()
        self.show()
        self.raise_()

    def _update_thumb(self):
        if self.tid is None:
            return
        alb = self.state.album_of.get(self.tid)
        img = self.state.covers.get(alb, 300) if alb else None
        if img is None or img.isNull():
            img = placeholder_cover(alb.key if alb else str(self.tid), 120, alb.title if alb else "♪")
        self.thumb.setPixmap(QPixmap.fromImage(img).scaled(54, 54, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))

    def _playlist_menu(self):
        if self.tid is None:
            return
        m = QMenu(self)
        m.addAction(theme.icon("plus"), "New playlist…", lambda: ask_new_playlist(self.state, self, [self.tid]))
        users = [p for p in self.state.playlists if p.kind == "user"]
        if users:
            m.addSeparator()
            for p in users:
                m.addAction(theme.icon("playlists"), p.name.replace("&", "&&"),
                            lambda pid=p.id: self.state.add_to_playlist(pid, [self.tid]))
        m.exec(self.pl_btn.mapToGlobal(QPoint(0, self.pl_btn.height() + 4)))

    def _close(self):
        self.nb_btn.setChecked(False)
        self.hide()
        self.closed.emit()


class MapCanvas(QWidget):
    selected = Signal(int)
    cleared_selection = Signal()
    focus_changed = Signal(object)
    play_genre = Signal(str)

    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.zoom, self.offset = 1.0, QPointF()
        self.ids = np.zeros(0, np.int64)
        self.xy = np.zeros((0, 2), np.float32)
        self.row: dict[int, int] = {}
        self.zones: dict[str, dict] = {}
        self.colours: dict[str, QColor] = {}
        self.show_zones = False
        self.focus: str | None = None
        self.hover = -1
        self.sel = -1
        self.press = None
        self.press_row = -1
        self.picked = -1
        self.panning = False
        self.drop_zone: str | None = None
        self.drag_pos = QPointF()
        self.search_rows: set[int] = set()
        self.show_neighbors = False
        self._neighbors: list[tuple[int, float]] = []

        # Cached static layer (HiDPI QPixmap)
        self._cache_pm: QPixmap | None = None
        self._cache_key: tuple | None = None
        self._data_rev = 0

        # Hold-to-pickup visual progress
        self._hold_start = 0.0
        self.hold = QTimer(self)
        self.hold.setSingleShot(True)
        self.hold.timeout.connect(self._pick_up)

        # Lightweight animation timer (active ONLY when visible + playing or holding)
        self._pulse_phase = 0.0
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(45)
        self._anim_timer.timeout.connect(self._anim_tick)

        state.playback_state_changed.connect(lambda *_: self._sync_anim())
        state.track_changed.connect(lambda *_: (self._sync_anim(), self.update()))
        state.mode_changed.connect(lambda *_: self.update())

    def _invalidate_cache(self):
        self._cache_key = None
        self._cache_pm = None

    def _sync_anim(self):
        playing = self.state.current()
        need = self.isVisible() and (self.hold.isActive() or (playing in self.row and self.state.is_playing()))
        if need:
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        else:
            self._anim_timer.stop()

    def _anim_tick(self):
        if not self.isVisible():
            self._anim_timer.stop()
            return
        self._pulse_phase = (self._pulse_phase + 0.14) % (math.tau)
        self.update()
        if not self.hold.isActive() and not (self.state.current() in self.row and self.state.is_playing()):
            self._anim_timer.stop()

    def showEvent(self, e):
        super().showEvent(e)
        self._sync_anim()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._anim_timer.stop()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._invalidate_cache()

    def rebuild(self):
        idx = self.state.index
        if idx is None:
            self.ids = np.zeros(0, np.int64)
            self.xy = np.zeros((0, 2), np.float32)
            self.row = {}
            self.zones = {}
            self.colours = {}
            self._neighbors = []
            self.sel = -1
            self._data_rev += 1
            self._invalidate_cache()
            self.update()
            return
        self.ids, self.xy = idx.ids, self.state.map_xy
        self.row = {int(t): i for i, t in enumerate(self.ids)}
        self.sel = -1
        self._neighbors = []
        self.rebuild_zones()

    def rebuild_zones(self):
        self.zones = {}
        self.colours = self._spread_colours()
        raw = {}
        for name, members in self.state.genre_zones().items():
            rows = [self.row[t] for t in members if t in self.row]
            if rows:
                raw[name] = (rows, zone_field(self.xy[rows]))
        if raw:
            total = sum(f for _, f in raw.values()) + 1e-6
            for name, (rows, whole) in sorted(raw.items()):
                field = whole * np.clip((whole / total - SHARE_MIN) / SHARE_RAMP, 0, 1)
                c = self.colours[name]
                gy, gx = np.unravel_index(int(np.argmax(field)), field.shape)
                self.zones[name] = {
                    "rows": set(rows), "field": field, "colour": c,
                    "visible": bool(field.max() > THRESHOLD),
                    "centre": np.array([_AXIS[gx], _AXIS[gy]]),
                    "fill": zone_fill(field, c), "outline": zone_outline(field),
                    "whole_fill": zone_fill(whole, c), "whole_outline": zone_outline(whole),
                    "whole_centre": np.median(self.xy[rows], axis=0),
                }
        self._data_rev += 1
        self._invalidate_cache()
        self.update()

    def _spread_colours(self) -> dict[str, QColor]:
        centres = {}
        for name, members in self.state.genre_zones().items():
            rows = [self.row[t] for t in members if t in self.row]
            if rows:
                centres[name] = np.median(self.xy[rows], axis=0)
        if not centres:
            return {}
        mid = np.mean(list(centres.values()), axis=0)
        order = sorted(centres, key=lambda n: np.arctan2(*(centres[n] - mid)[::-1]))
        n = len(order)
        stride = next(k for k in (7, 5, 11, 3, 1) if np.gcd(k, n) == 1 or k == 1)
        tones = ((165, 255), (110, 255), (215, 225))
        return {name: QColor.fromHsv(int((k * stride % n) * 360 / n), *tones[k % 3 if n > 18 else 0])
                for k, name in enumerate(order)}

    def set_focus(self, name):
        self.focus = name
        self._invalidate_cache()
        self.update()

    def set_search_rows(self, rows: set[int]):
        self.search_rows = rows
        self._invalidate_cache()
        self.update()

    def set_show_neighbors(self, on: bool):
        self.show_neighbors = on
        self._recompute_neighbors()
        self.update()

    def _recompute_neighbors(self):
        self._neighbors = []
        if not self.show_neighbors or self.sel < 0 or self.sel >= len(self.ids) or self.state.index is None:
            return
        tid = int(self.ids[self.sel])
        self._neighbors = self.state.index.neighbors_of(tid, k=10)

    def zoom_by(self, factor: float):
        new = min(80.0, max(0.6, self.zoom * factor))
        ratio = new / self.zoom
        self.offset = self.offset * ratio
        self.zoom = new
        self._invalidate_cache()
        self.update()

    def center_on_track(self, tid: int, select: bool = False):
        if tid not in self.row:
            return
        r = self.row[tid]
        if self.zoom < 1.8:
            self.zoom = 2.4
        s = self._scale()
        x, y = float(self.xy[r, 0]), float(self.xy[r, 1])
        self.offset = QPointF(-x * s, y * s)
        if select:
            self.sel = r
            self._recompute_neighbors()
            self.selected.emit(tid)
        self._invalidate_cache()
        self._sync_anim()
        self.update()

    def _scale(self) -> float:
        return min(self.width(), self.height()) * 0.44 * self.zoom

    def _transform(self) -> QTransform:
        s = self._scale()
        t = QTransform()
        t.translate(self.width() / 2 + self.offset.x(), self.height() / 2 + self.offset.y())
        t.scale(s, -s)
        return t

    def to_screen(self, x, y) -> QPointF:
        s = self._scale()
        return QPointF(self.width() / 2 + self.offset.x() + x * s, self.height() / 2 + self.offset.y() - y * s)

    def to_data(self, pt: QPointF):
        s = self._scale()
        if s <= 1e-6:
            return 0.0, 0.0
        return (pt.x() - self.width() / 2 - self.offset.x()) / s, -(pt.y() - self.height() / 2 - self.offset.y()) / s

    def zone_at(self, pt: QPointF, any_zone: bool = False) -> str | None:
        if not self.show_zones:
            return None
        x, y = self.to_data(pt)
        gx = int(round((x + EXTENT) / (2 * EXTENT) * (GRID - 1)))
        gy = int(round((y + EXTENT) / (2 * EXTENT) * (GRID - 1)))
        if not (0 <= gx < GRID and 0 <= gy < GRID):
            return None
        best, val = None, THRESHOLD
        for name, z in self.zones.items():
            if not any_zone and self.focus is not None and name != self.focus:
                continue
            v = z["field"][gy, gx]
            if v > val:
                best, val = name, v
        return best

    def _genres(self, tid: int) -> list[str]:
        return [n for n in self.state.genres_of.get(tid, []) if n in self.colours]

    def _dot_radius(self) -> float:
        n = len(self.ids)
        base = 2.6 if n > 3000 else 3.3 if n > 800 else 4.6
        return base * min(2.2, max(1.0, self.zoom ** 0.5))

    def _ensure_static_cache(self) -> QPixmap | None:
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return None
        ratio = self.devicePixelRatioF()
        key = (
            w, h, round(ratio, 2), round(self.zoom, 4), round(self.offset.x(), 2), round(self.offset.y(), 2),
            self.focus, self.show_zones, self.drop_zone, self._data_rev, len(self.search_rows),
        )
        if self._cache_pm is not None and self._cache_key == key:
            return self._cache_pm

        pm = QPixmap(max(1, int(w * ratio)), max(1, int(h * ratio)))
        pm.fill(Qt.transparent)
        pm.setDevicePixelRatio(ratio)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)

        g = QRadialGradient(w / 2, h / 2, max(w, h) * 0.65)
        g.setColorAt(0, QColor("#141b24"))
        g.setColorAt(1, QColor("#05070a"))
        p.fillRect(QRectF(0, 0, w, h), g)

        p.setPen(QPen(QColor(79, 216, 255, 11), 1))
        step = 40 * self.zoom
        while step < 24:
            step *= 2
        x = (w / 2 + self.offset.x()) % step
        while x < w:
            p.drawLine(QPointF(x, 0), QPointF(x, h))
            x += step
        y = (h / 2 + self.offset.y()) % step
        while y < h:
            p.drawLine(QPointF(0, y), QPointF(w, y))
            y += step

        if not len(self.ids):
            p.setPen(QColor(theme.FAINT))
            p.setFont(theme.display_font(13, 2))
            p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, "NO ENCODED TRACKS")
            p.end()
            self._cache_pm = pm
            self._cache_key = key
            return pm

        if self.show_zones:
            self._paint_zones(p)

        s = self._scale()
        pts_x = w / 2 + self.offset.x() + self.xy[:, 0] * s
        pts_y = h / 2 + self.offset.y() - self.xy[:, 1] * s
        r = self._dot_radius()
        has_search = bool(self.search_rows)

        for i in range(len(self.ids)):
            px, py = float(pts_x[i]), float(pts_y[i])
            if px < -12 or py < -12 or px > w + 12 or py > h + 12:
                continue
            gs = self._genres(int(self.ids[i]))
            search_hit = (not has_search) or (i in self.search_rows)
            dim = (self.focus is not None and self.focus not in gs) or (not search_hit)
            if not gs:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(200, 214, 230, 32 if dim else 145))
                p.drawEllipse(QPointF(px, py), r * 0.75, r * 0.75)
            elif len(gs) == 1:
                c = QColor(self.colours[gs[0]])
                c.setAlpha(35 if dim else 255)
                p.setPen(QPen(QColor(0, 0, 0, 45 if dim else 140), 0.8))
                p.setBrush(c)
                p.drawEllipse(QPointF(px, py), r, r)
            else:
                rect = QRectF(px - r, py - r, 2 * r, 2 * r)
                p.setPen(Qt.NoPen)
                part = 360 // len(gs[:3])
                for k, n in enumerate(gs[:3]):
                    c = QColor(self.colours[n])
                    c.setAlpha(35 if dim else 255)
                    p.setBrush(c)
                    p.drawPie(rect, (90 + part * k) * 16, part * 16)
                p.setPen(QPen(QColor(0, 0, 0, 45 if dim else 140), 0.8))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(rect)

            if has_search and search_hit:
                p.setPen(QPen(QColor(theme.AQUA), 1.6))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(px, py), r + 3.5, r + 3.5)

        if self.show_zones:
            self._paint_zone_labels(p)

        p.end()
        self._cache_pm = pm
        self._cache_key = key
        return pm

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)

        pm = self._ensure_static_cache()
        if pm is not None:
            p.drawPixmap(0, 0, pm)
        if not len(self.ids):
            return

        r = self._dot_radius()

        # 1. Live DJ Session Trail (aqua -> violet glowing path)
        if len(self.state.dj_history) >= 2:
            trail_pts = [self.to_screen(float(self.xy[self.row[t], 0]), float(self.xy[self.row[t], 1]))
                         for t in self.state.dj_history if t in self.row]
            if len(trail_pts) >= 2:
                path = QPainterPath(trail_pts[0])
                for pt in trail_pts[1:]:
                    path.lineTo(pt)
                grad = QLinearGradient(trail_pts[0], trail_pts[-1])
                grad.setColorAt(0.0, QColor(theme.IRIS_A))
                grad.setColorAt(1.0, QColor(theme.AQUA))
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(79, 216, 255, 65), 6.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPath(path)
                p.setPen(QPen(grad, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPath(path)
                # Seed node diamond/ring
                p.setPen(QPen(QColor("#d0b4ff"), 1.8))
                p.setBrush(QColor(theme.IRIS_A))
                p.drawEllipse(trail_pts[0], r + 2.0, r + 2.0)

        # 2. Glowing Aqua Neighbor Filaments when Show Neighbors is active
        if self.show_neighbors and self.sel >= 0 and self._neighbors:
            origin = self.to_screen(float(self.xy[self.sel, 0]), float(self.xy[self.sel, 1]))
            f_pct = theme.display_font(8, 0.5)
            for nb_tid, score in self._neighbors:
                nb_row = self.row.get(nb_tid)
                if nb_row is None:
                    continue
                dst = self.to_screen(float(self.xy[nb_row, 0]), float(self.xy[nb_row, 1]))
                alpha = int(85 + 150 * max(0.0, min(1.0, score)))
                p.setPen(QPen(QColor(79, 216, 255, alpha // 3), 4.5, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(origin, dst)
                p.setPen(QPen(QColor(120, 236, 255, alpha), 1.4, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(origin, dst)
                p.setBrush(QColor(theme.AQUA))
                p.setPen(QPen(QColor("#ffffff"), 1.0))
                p.drawEllipse(dst, r + 1.5, r + 1.5)
                mid = QPointF((origin.x() + dst.x()) * 0.5, (origin.y() + dst.y()) * 0.5)
                p.setFont(f_pct)
                p.setPen(QColor(theme.LCD_ON))
                p.drawText(QRectF(mid.x() - 18, mid.y() - 8, 36, 16), Qt.AlignCenter, f"{int(round(score * 100))}%")

        # 3. Pulsing Active Playing Ring
        playing = self.state.current()
        if playing in self.row:
            pr = self.row[playing]
            pt = self.to_screen(float(self.xy[pr, 0]), float(self.xy[pr, 1]))
            pulse = (math.sin(self._pulse_phase) + 1.0) * 0.5 if self.state.is_playing() else 0.0
            rad_outer = r + 6.0 + pulse * 6.0
            p.setPen(QPen(QColor(79, 216, 255, int(200 - pulse * 120)), 1.8))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(pt, rad_outer, rad_outer)
            p.setPen(QPen(QColor(theme.AQUA), 2.2))
            p.drawEllipse(pt, r + 4.0, r + 4.0)

        # 4. Selected dot highlight
        if 0 <= self.sel < len(self.ids):
            pt = self.to_screen(float(self.xy[self.sel, 0]), float(self.xy[self.sel, 1]))
            p.setPen(QPen(QColor("#ffffff"), 2.0))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(pt, r + 3.5, r + 3.5)

        # 5. Hold-to-pickup progress ring
        if self.hold.isActive() and 0 <= self.press_row < len(self.ids):
            frac = min(1.0, (time.monotonic() - self._hold_start) / (HOLD_MS / 1000.0))
            pt = self.to_screen(float(self.xy[self.press_row, 0]), float(self.xy[self.press_row, 1]))
            ring_r = r + 10.0
            p.setPen(QPen(QColor(theme.AQUA), 2.6, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(QRectF(pt.x() - ring_r, pt.y() - ring_r, ring_r * 2, ring_r * 2), 90 * 16, int(-360 * 16 * frac))

        # 6. Picked dot / drop zone / hover tooltip
        if self.picked >= 0 and self.picked < len(self.ids):
            pt = self.to_screen(float(self.xy[self.picked, 0]), float(self.xy[self.picked, 1]))
            gs = self._genres(int(self.ids[self.picked]))
            c = QColor(self.colours[gs[0]]) if gs else QColor(theme.TEXT)
            glow = QRadialGradient(pt, r * 5)
            glow.setColorAt(0, QColor(c.red(), c.green(), c.blue(), 150))
            glow.setColorAt(1, QColor(c.red(), c.green(), c.blue(), 0))
            p.setPen(Qt.NoPen)
            p.setBrush(glow)
            p.drawEllipse(pt, r * 5, r * 5)
            p.setPen(QPen(QColor("white"), 2))
            p.setBrush(c)
            p.drawEllipse(pt, r * 1.9, r * 1.9)
            t = self.state.tracks.get(int(self.ids[self.picked]))
            self._bubble(
                p,
                pt + QPointF(14, -50),
                t.title if t else "",
                "Picked up · drag onto a genre in the list" + (" or a zone" if self.show_zones else ""),
            )
        elif self.drop_zone:
            self._bubble(p, self.drag_pos + QPointF(16, -50), f"Add to {self.drop_zone}", "Release to drop it in")
        elif 0 <= self.hover < len(self.ids):
            self._tag(p, self.hover)

    def _paint_zones(self, p: QPainter):
        tf = self._transform()
        tl, br = self.to_screen(-EXTENT, EXTENT), self.to_screen(EXTENT, -EXTENT)
        for name, z in self.zones.items():
            focused = self.focus == name
            if self.focus is not None and not focused and self.drop_zone != name:
                continue
            p.drawImage(QRectF(tl, br), z["whole_fill"] if focused else z["fill"])
        for name, z in self.zones.items():
            focused = self.focus == name
            if self.focus is not None and not focused and self.drop_zone != name:
                continue
            outline = z["whole_outline"] if focused else z["outline"]
            path = tf.map(outline)
            c = QColor(z["colour"])
            hot = self.drop_zone == name
            c.setAlpha(70)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(c, 6 if hot else 4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
            c.setAlpha(255 if hot or focused else 210)
            p.setPen(QPen(c, 2.2 if hot else 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)

    def _paint_zone_labels(self, p: QPainter):
        p.setFont(theme.display_font(9, 1.2))
        fm = p.fontMetrics()
        for name, z in self.zones.items():
            focused = self.focus == name
            if (self.focus is not None and not focused) or (self.focus is None and not z["visible"]):
                continue
            c = self.to_screen(*(z["whole_centre"] if focused else z["centre"]))
            w = fm.horizontalAdvance(name.upper()) + 20
            box = QRectF(c.x() - w / 2, c.y() - 11, w, 22)
            path = QPainterPath()
            path.addRoundedRect(box, 11, 11)
            p.fillPath(path, QColor(6, 9, 12, 200))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(z["colour"], 1.2))
            p.drawPath(path)
            p.setPen(z["colour"])
            p.drawText(box, Qt.AlignCenter, name)

    def _tag(self, p, row: int):
        t = self.state.tracks.get(int(self.ids[row]))
        if not t:
            return
        pt = self.to_screen(float(self.xy[row, 0]), float(self.xy[row, 1]))
        gs = " · ".join(self.state.genres_of.get(t.id, [])) or "no genre"
        self._bubble(p, pt + QPointF(12, -46), t.title, f"{t.artist}  —  {gs}")

    def _bubble(self, p, at: QPointF, line1: str, line2: str):
        f1 = theme.body_font(13, QFont.Bold)
        f2 = theme.body_font(12)
        w = max(QFontMetrics(f1).horizontalAdvance(line1), QFontMetrics(f2).horizontalAdvance(line2)) + 26
        box = QRectF(at.x(), at.y(), w, 44)
        if box.right() > self.width() - 6:
            box.moveRight(at.x() - 24)
        if box.top() < 6:
            box.moveTop(at.y() + 60)
        path = QPainterPath()
        path.addRoundedRect(box, 12, 12)
        p.fillPath(path, QColor(18, 23, 30, 238))
        p.setPen(QPen(QColor(theme.EDGE_LIGHT), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.setFont(f1)
        p.setPen(QColor(theme.TEXT))
        p.drawText(box.adjusted(12, 5, -8, -21), Qt.AlignLeft | Qt.AlignVCenter, line1)
        p.setFont(f2)
        p.setPen(QColor(theme.MUTED))
        p.drawText(box.adjusted(12, 22, -8, -4), Qt.AlignLeft | Qt.AlignVCenter, line2)

    def _nearest(self, pos: QPointF) -> int:
        if not len(self.ids):
            return -1
        s = self._scale()
        x = self.width() / 2 + self.offset.x() + self.xy[:, 0] * s
        y = self.height() / 2 + self.offset.y() - self.xy[:, 1] * s
        d = (x - pos.x()) ** 2 + (y - pos.y()) ** 2
        i = int(np.argmin(d))
        return i if d[i] < 12 ** 2 else -1

    def _pick_up(self):
        if self.press is not None and self.press_row >= 0 and not self.panning:
            self.picked = self.press_row
            self.setCursor(Qt.ClosedHandCursor)
            self._sync_anim()
            self.update()

    def mousePressEvent(self, e):
        self.press = e.position()
        self.press_row = self._nearest(e.position())
        if e.button() == Qt.RightButton:
            if self.press_row >= 0:
                track_menu(self.state, [int(self.ids[self.press_row])], self, e.globalPosition().toPoint())
            self.press = None
            return
        if e.button() == Qt.LeftButton and self.press_row >= 0:
            self._hold_start = time.monotonic()
            self.hold.start(HOLD_MS)
            self._sync_anim()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self.press is not None and e.buttons() & Qt.LeftButton:
            if self.picked >= 0:
                if (pos - self.press).manhattanLength() > 4:
                    self._start_drag()
                return
            if (pos - self.press).manhattanLength() > 5 or self.panning:
                self.hold.stop()
                self.panning = True
                self.offset += pos - self.press
                self.press = pos
                self.setCursor(Qt.SizeAllCursor)
                self._invalidate_cache()
                self.update()
            return
        h = self._nearest(pos)
        if h != self.hover:
            self.hover = h
            self.setCursor(Qt.OpenHandCursor if h >= 0 else Qt.ArrowCursor)
            self.update()

    def _start_drag(self):
        row = self.picked
        tid = int(self.ids[row])
        t = self.state.tracks.get(tid)
        gs = self._genres(tid)
        drag = QDrag(self)
        drag.setMimeData(track_mime([tid]))
        drag.setPixmap(self._drag_pixmap(t.title if t else "", self.colours[gs[0]] if gs else QColor(theme.TEXT)))
        drag.setHotSpot(QPoint(18, 18))
        drag.exec(Qt.CopyAction)
        self.picked, self.press, self.drop_zone = -1, None, None
        self.setCursor(Qt.ArrowCursor)
        self._invalidate_cache()
        self.update()

    def _drag_pixmap(self, title: str, c: QColor) -> QPixmap:
        f = theme.body_font(13, QFont.Bold)
        w = QFontMetrics(f).horizontalAdvance(title[:40]) + 52
        pm = QPixmap(int(w), 36)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(1, 1, w - 2, 34), 17, 17)
        p.fillPath(path, QColor(18, 23, 30, 235))
        p.setPen(QPen(c, 1.4))
        p.drawPath(path)
        p.drawPixmap(9, 9, dot_icon(c, 18))
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(34, 0, w - 40, 36), Qt.AlignVCenter | Qt.AlignLeft, title[:40])
        p.end()
        return pm

    def mouseReleaseEvent(self, e):
        self.hold.stop()
        if self.picked < 0 and not self.panning and self.press is not None and e.button() == Qt.LeftButton:
            h = self._nearest(e.position())
            self.sel = h
            self._recompute_neighbors()
            if h >= 0:
                self.selected.emit(int(self.ids[h]))
            else:
                self.cleared_selection.emit()
                if self.show_zones:
                    zone = self.zone_at(e.position(), any_zone=True)
                    self._focus(None if zone == self.focus else zone)
        self.press, self.panning, self.picked = None, False, -1
        self.setCursor(Qt.ArrowCursor)
        self._sync_anim()
        self.update()

    def mouseDoubleClickEvent(self, e):
        self.hold.stop()
        self.press = None
        h = self._nearest(e.position())
        if h >= 0:
            self.state.play_list([int(self.ids[h])])
            return
        zone = self.zone_at(e.position(), any_zone=True)
        if zone:
            self._focus(zone)
            self.play_genre.emit(zone)

    def _focus(self, name):
        if name != self.focus:
            self.set_focus(name)
            self.focus_changed.emit(name)

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def wheelEvent(self, e):
        factor = 1.15 ** (e.angleDelta().y() / 120)
        new = min(80.0, max(0.6, self.zoom * factor))
        factor = new / self.zoom
        c = QPointF(self.width() / 2, self.height() / 2)
        self.offset = (self.offset + c - e.position()) * factor - (c - e.position())
        self.zoom = new
        self._invalidate_cache()
        self.update()

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        self.drag_pos = e.position()
        zone = self.zone_at(e.position())
        if zone != self.drop_zone:
            self.drop_zone = zone
            self._invalidate_cache()
            self.update()
        if zone:
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self.drop_zone = None
        self._invalidate_cache()
        self.update()

    def dropEvent(self, e):
        zone = self.zone_at(e.position())
        if zone:
            self.state.add_to_genre(zone, mime_tracks(e.mimeData()))
            e.acceptProposedAction()
        self.drop_zone = None
        self._invalidate_cache()
        self.update()


class GenreLegend(QListWidget):
    focus = Signal(object)
    play_genre = Signal(str)

    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.setObjectName("Legend")
        self.itemDoubleClicked.connect(self._double)
        self.setAcceptDrops(True)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(14)
        self.smooth = SmoothScroll(self, step=90)
        self.itemClicked.connect(self._clicked)
        self._current = None

    def fill(self, colours: dict[str, QColor], counts: dict[str, int], focus):
        self.clear()
        top = QListWidgetItem("All genres")
        top.setData(Qt.UserRole, None)
        self.addItem(top)
        for name, c in colours.items():
            it = QListWidgetItem(dot_icon(c), f"{name}   {counts.get(name, 0)}")
            it.setData(Qt.UserRole, name)
            it.setForeground(c)
            self.addItem(it)
        self._current = focus
        for i in range(self.count()):
            if self.item(i).data(Qt.UserRole) == focus:
                self.setCurrentRow(i)

    def show_focus(self, name):
        self._current = name
        for i in range(self.count()):
            if self.item(i).data(Qt.UserRole) == name:
                self.setCurrentRow(i)

    def _double(self, item):
        name = item.data(Qt.UserRole)
        if not name:
            return
        self.show_focus(name)
        self.focus.emit(name)
        self.play_genre.emit(name)

    def _clicked(self, item):
        name = item.data(Qt.UserRole)
        if name == self._current and name is not None:
            name = None
            self.setCurrentRow(0)
        self._current = name
        self.focus.emit(name)

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        item = self.itemAt(e.position().toPoint())
        if item and item.data(Qt.UserRole):
            self.setCurrentItem(item)
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        item = self.itemAt(e.position().toPoint())
        name = item.data(Qt.UserRole) if item else None
        if name:
            self.state.add_to_genre(name, mime_tracks(e.mimeData()))
            e.acceptProposedAction()
        for i in range(self.count()):
            if self.item(i).data(Qt.UserRole) == self._current:
                self.setCurrentRow(i)


class MapPage(QWidget):
    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self._search_matches: list[int] = []
        self._search_idx = 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 20, 30, 14)
        lay.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(label("Map", "Title"))
        top.addSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find song or artist on map… (Enter to jump)")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(260)
        self.search.textChanged.connect(self._on_search)
        self.search.returnPressed.connect(self._jump_next_match)
        top.addWidget(self.search)
        top.addStretch(1)

        zoom_in = BlobButton("plus", 34, tip="Zoom in")
        zoom_out = BlobButton("minus", 34, tip="Zoom out")
        center_btn = BlobButton("locate", 34, "PLAYING", tip="Center map on currently playing track")
        self.toggle = BlobButton("sparkle", 34, "ZONES", checkable=True, tip="Outline each genre's territory")
        reset = BlobButton("map", 34, "RESET", tip="Reset zoom & pan")
        for b in (zoom_out, zoom_in, center_btn, self.toggle, reset):
            top.addWidget(b)
        lay.addLayout(top)

        body = QHBoxLayout()
        body.setSpacing(16)
        self.canvas = MapCanvas(state)
        self.frame = QWidget()
        self.frame.setObjectName("Glass")
        fl = QVBoxLayout(self.frame)
        fl.setContentsMargins(2, 2, 2, 2)
        fl.addWidget(self.canvas)
        body.addWidget(self.frame, 1)

        # Floating Glass Inspector Card over the canvas
        self.inspector = TrackInspectorCard(state, self.canvas)
        self.inspector.neighbors_toggled.connect(self.canvas.set_show_neighbors)
        self.inspector.closed.connect(self._inspector_closed)

        side = QVBoxLayout()
        side.setSpacing(6)
        side.addWidget(label("GENRES", "Section"))
        self.legend = GenreLegend(state)
        self.legend.setFixedWidth(220)
        self.legend.focus.connect(self.canvas.set_focus)
        self.canvas.focus_changed.connect(self.legend.show_focus)
        self.canvas.play_genre.connect(self._play_genre)
        self.legend.play_genre.connect(self._play_genre)
        self.canvas.selected.connect(self._on_track_selected)
        self.canvas.cleared_selection.connect(self._on_selection_cleared)
        side.addWidget(self.legend, 1)
        body.addLayout(side)
        lay.addLayout(body, 1)

        zoom_in.clicked.connect(lambda: self.canvas.zoom_by(1.4))
        zoom_out.clicked.connect(lambda: self.canvas.zoom_by(1 / 1.4))
        center_btn.clicked.connect(self._center_playing)
        self.toggle.toggled.connect(self._toggle)
        reset.clicked.connect(self._reset)

        self.dirty = True
        state.library_changed.connect(self._mark)
        state.playlists_changed.connect(self._zones_changed)
        state.track_changed.connect(lambda _: self.canvas.update())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_inspector()

    def _place_inspector(self):
        if self.inspector.isVisible():
            self.inspector.adjustSize()
            self.inspector.move(16, max(16, self.canvas.height() - self.inspector.height() - 16))

    def _on_track_selected(self, tid: int):
        self.inspector.show_track(tid)
        self._place_inspector()

    def _on_selection_cleared(self):
        self.inspector.nb_btn.setChecked(False)
        self.inspector.hide()

    def _inspector_closed(self):
        self.canvas.sel = -1
        self.canvas.set_show_neighbors(False)
        self.canvas.update()

    def focus_track(self, tid: int):
        if self.dirty:
            self._rebuild()
        if tid in self.canvas.row:
            self.canvas.center_on_track(tid, select=True)
            self._place_inspector()
        else:
            self.state.toast.emit("That track isn't encoded yet, so it's not on the map")

    def _center_playing(self):
        cur = self.state.current()
        if cur is not None and cur in self.canvas.row:
            self.canvas.center_on_track(cur, select=True)
            self._place_inspector()
        else:
            self.state.toast.emit("No encoded track currently playing")

    def _on_search(self, text: str):
        q = text.strip().lower()
        self._search_idx = 0
        if not q or not len(self.canvas.ids):
            self._search_matches = []
            self.canvas.set_search_rows(set())
            return
        hits: list[int] = []
        for row_idx, tid in enumerate(self.canvas.ids):
            t = self.state.tracks.get(int(tid))
            if t and (q in t.title.lower() or q in t.artist.lower() or q in t.album.lower()):
                hits.append(row_idx)
        self._search_matches = hits
        self.canvas.set_search_rows(set(hits))

    def _jump_next_match(self):
        if not self._search_matches:
            return
        row_idx = self._search_matches[self._search_idx % len(self._search_matches)]
        self._search_idx += 1
        self.canvas.center_on_track(int(self.canvas.ids[row_idx]), select=True)
        self._place_inspector()

    def _play_genre(self, name: str):
        z = self.canvas.zones.get(name)
        if z:
            self.state.play_list([int(self.canvas.ids[r]) for r in z["rows"]], shuffle=True)

    def _reset(self):
        self.canvas.zoom, self.canvas.offset = 1.0, QPointF()
        self.canvas._invalidate_cache()
        self.canvas.update()

    def _toggle(self, on: bool):
        self.canvas.show_zones = on
        self.canvas._invalidate_cache()
        self.canvas.update()

    def _mark(self):
        self.dirty = True
        if self.isVisible():
            self._rebuild()

    def _zones_changed(self):
        if self.isVisible() and not self.dirty:
            self.canvas.rebuild_zones()
            self._legend()
        else:
            self.dirty = True

    def showEvent(self, e):
        super().showEvent(e)
        if self.dirty:
            self._rebuild()
        self._place_inspector()

    def _rebuild(self):
        self.dirty = False
        self.canvas.rebuild()
        self._legend()
        if self.search.text().strip():
            self._on_search(self.search.text())

    def _legend(self):
        counts = {n: len(z["rows"]) for n, z in self.canvas.zones.items()}
        self.legend.fill(self.canvas.colours, counts, self.canvas.focus)
