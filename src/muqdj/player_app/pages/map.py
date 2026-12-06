"""The library map: every song is a dot, coloured by the genre MuQ-MuLan hears.

Genre zones are optional. Each genre's songs add soft gaussian bumps to a
density field; a zone is where that field is strong *and* that genre owns a
big share of all the density there, so busy areas split into territories
instead of one blob. Outlines are traced from the field with marching squares
into vector paths, so they stay crisp at any zoom.

To move a song into a genre: press and hold its dot until it lifts, then drop
it on a genre in the list or on a zone. A normal drag always pans.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QDrag, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
                           QTransform)
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from .. import theme
from ..state import PlayerState
from ..tracks import MIME, mime_tracks, track_mime, track_menu
from ..widgets import BlobButton, SmoothScroll, label

EXTENT = 1.15
GRID = 300
SIGMA = 0.05
THRESHOLD = 0.42
SHARE_MIN = 0.22
SHARE_RAMP = 0.12
HOLD_MS = 320

_AXIS = np.linspace(-EXTENT, EXTENT, GRID, dtype=np.float32)

# Marching squares: corner bits tl=8 tr=4 br=2 bl=1 -> pairs of crossed edges (0 top, 1 right, 2 bottom, 3 left).
_CASES = {1: [(3, 2)], 2: [(2, 1)], 3: [(3, 1)], 4: [(0, 1)], 5: [(3, 0), (2, 1)], 6: [(0, 2)], 7: [(3, 0)],
          8: [(3, 0)], 9: [(0, 2)], 10: [(3, 2), (0, 1)], 11: [(0, 1)], 12: [(3, 1)], 13: [(2, 1)], 14: [(3, 2)]}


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


class MapCanvas(QWidget):
    selected = Signal(int)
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
        self.hold = QTimer(self)
        self.hold.setSingleShot(True)
        self.hold.timeout.connect(self._pick_up)

    def rebuild(self):
        idx = self.state.index
        if idx is None:
            return
        self.ids, self.xy = idx.ids, self.state.map_xy
        self.row = {int(t): i for i, t in enumerate(self.ids)}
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
        self.update()

    def _spread_colours(self) -> dict[str, QColor]:
        """Walk the genres around the map's centre and hop round the colour wheel,
        so genres that sit next to each other never get similar colours."""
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
        self.update()

    def _scale(self):
        return min(self.width(), self.height()) * 0.44 * self.zoom

    def _transform(self) -> QTransform:
        s = self._scale()
        t = QTransform()
        t.translate(self.width() / 2 + self.offset.x(), self.height() / 2 + self.offset.y())
        t.scale(s, -s)
        return t

    def to_screen(self, x, y):
        s = self._scale()
        return QPointF(self.width() / 2 + self.offset.x() + x * s, self.height() / 2 + self.offset.y() - y * s)

    def to_data(self, pt: QPointF):
        s = self._scale()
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

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        g = QRadialGradient(self.width() / 2, self.height() / 2, max(self.width(), self.height()) * 0.65)
        g.setColorAt(0, QColor("#141b24"))
        g.setColorAt(1, QColor("#05070a"))
        p.fillRect(self.rect(), g)
        p.setPen(QPen(QColor(79, 216, 255, 10), 1))
        step = 40 * self.zoom
        while step < 24:
            step *= 2
        x = (self.width() / 2 + self.offset.x()) % step
        while x < self.width():
            p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
            x += step
        y = (self.height() / 2 + self.offset.y()) % step
        while y < self.height():
            p.drawLine(QPointF(0, y), QPointF(self.width(), y))
            y += step
        if not len(self.ids):
            p.setPen(QColor(theme.FAINT))
            p.setFont(theme.display_font(13, 2))
            p.drawText(self.rect(), Qt.AlignCenter, "NO TRACKS")
            return

        if self.show_zones:
            self._paint_zones(p)

        s = self._scale()
        pts = np.column_stack([self.width() / 2 + self.offset.x() + self.xy[:, 0] * s,
                               self.height() / 2 + self.offset.y() - self.xy[:, 1] * s])
        base = 2.6 if len(pts) > 3000 else 3.3 if len(pts) > 800 else 4.6
        r = base * min(2.2, max(1.0, self.zoom ** 0.5))
        for i, (x, y) in enumerate(pts):
            if x < -10 or y < -10 or x > self.width() + 10 or y > self.height() + 10 or i == self.picked:
                continue
            gs = self._genres(int(self.ids[i]))
            dim = self.focus is not None and self.focus not in gs
            if not gs:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(200, 214, 230, 40 if dim else 130))
                p.drawEllipse(QPointF(x, y), r * 0.75, r * 0.75)
            elif len(gs) == 1:
                c = QColor(self.colours[gs[0]])
                c.setAlpha(45 if dim else 255)
                p.setPen(QPen(QColor(0, 0, 0, 60 if dim else 140), 0.8))
                p.setBrush(c)
                p.drawEllipse(QPointF(x, y), r, r)
            else:
                rect = QRectF(x - r, y - r, 2 * r, 2 * r)
                p.setPen(Qt.NoPen)
                part = 360 // len(gs[:3])
                for k, n in enumerate(gs[:3]):
                    c = QColor(self.colours[n])
                    c.setAlpha(45 if dim else 255)
                    p.setBrush(c)
                    p.drawPie(rect, (90 + part * k) * 16, part * 16)
                p.setPen(QPen(QColor(0, 0, 0, 60 if dim else 140), 0.8))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(rect)

        playing = self.state.current()
        if playing in self.row:
            x, y = pts[self.row[playing]]
            p.setPen(QPen(QColor(theme.AQUA), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(x, y), r + 6, r + 6)

        if self.show_zones:
            self._paint_zone_labels(p)

        if self.picked >= 0:
            x, y = pts[self.picked]
            gs = self._genres(int(self.ids[self.picked]))
            c = QColor(self.colours[gs[0]]) if gs else QColor(theme.TEXT)
            glow = QRadialGradient(QPointF(x, y), r * 5)
            glow.setColorAt(0, QColor(c.red(), c.green(), c.blue(), 150))
            glow.setColorAt(1, QColor(c.red(), c.green(), c.blue(), 0))
            p.setPen(Qt.NoPen)
            p.setBrush(glow)
            p.drawEllipse(QPointF(x, y), r * 5, r * 5)
            p.setPen(QPen(QColor("white"), 2))
            p.setBrush(c)
            p.drawEllipse(QPointF(x, y), r * 1.9, r * 1.9)
            t = self.state.tracks.get(int(self.ids[self.picked]))
            self._bubble(p, QPointF(x, y) + QPointF(14, -50), t.title if t else "",
                         "Picked up · drag onto a genre in the list" + (" or a zone" if self.show_zones else ""))
        elif self.drop_zone:
            self._bubble(p, self.drag_pos + QPointF(16, -50), f"Add to {self.drop_zone}", "Release to drop it in")

        for row, bold in ((self.sel, True), (self.hover, False)):
            if row >= 0 and row != self.picked and (row != self.sel or bold):
                self._tag(p, row, pts)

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

    def _tag(self, p, row, pts):
        t = self.state.tracks.get(int(self.ids[row]))
        if not t:
            return
        gs = " · ".join(self.state.genres_of.get(t.id, [])) or "no genre"
        self._bubble(p, QPointF(*pts[row]) + QPointF(12, -46), t.title, f"{t.artist}  —  {gs}")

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
        return i if d[i] < 11 ** 2 else -1

    def _pick_up(self):
        if self.press is not None and self.press_row >= 0 and not self.panning:
            self.picked = self.press_row
            self.setCursor(Qt.ClosedHandCursor)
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
            self.hold.start(HOLD_MS)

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
            if h >= 0:
                self.selected.emit(int(self.ids[h]))
            elif self.show_zones:
                zone = self.zone_at(e.position(), any_zone=True)
                self._focus(None if zone == self.focus else zone)
        self.press, self.panning, self.picked = None, False, -1
        self.setCursor(Qt.ArrowCursor)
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
        self.update()

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        self.drag_pos = e.position()
        zone = self.zone_at(e.position())
        if zone != self.drop_zone:
            self.drop_zone = zone
            self.update()
        if zone:
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self.drop_zone = None
        self.update()

    def dropEvent(self, e):
        zone = self.zone_at(e.position())
        if zone:
            self.state.add_to_genre(zone, mime_tracks(e.mimeData()))
            e.acceptProposedAction()
        self.drop_zone = None
        self.update()


class GenreLegend(QListWidget):
    """Colour key for the dots. Click a genre to highlight it; drop songs on one to add them to it."""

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
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 24, 30, 14)
        lay.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(label("Map", "Title"))
        top.addSpacing(10)
        hint = label("Songs that sound alike sit close together, coloured by genre. Drag to pan, scroll to zoom, "
                     "double-click a song (or a genre) to play it. Press and hold a song to pick it up, then drop it on a genre.",
                     "Faint", wrap=True)
        top.addWidget(hint, 1)
        self.toggle = BlobButton("sparkle", 34, "ZONES", checkable=True, tip="Outline each genre's territory")
        self.toggle.toggled.connect(self._toggle)
        reset = BlobButton("map", 34, "RESET VIEW")
        top.addWidget(self.toggle)
        top.addWidget(reset)
        lay.addLayout(top)

        body = QHBoxLayout()
        body.setSpacing(16)
        self.canvas = MapCanvas(state)
        frame = QWidget()
        frame.setObjectName("Glass")
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(2, 2, 2, 2)
        fl.addWidget(self.canvas)
        body.addWidget(frame, 1)
        side = QVBoxLayout()
        side.setSpacing(6)
        side.addWidget(label("GENRES", "Section"))
        self.legend = GenreLegend(state)
        self.legend.setFixedWidth(220)
        self.legend.focus.connect(self.canvas.set_focus)
        self.canvas.focus_changed.connect(self.legend.show_focus)
        self.canvas.play_genre.connect(self._play_genre)
        self.legend.play_genre.connect(self._play_genre)
        side.addWidget(self.legend, 1)
        body.addLayout(side)
        lay.addLayout(body, 1)

        reset.clicked.connect(self._reset)
        self.dirty = True
        state.library_changed.connect(self._mark)
        state.playlists_changed.connect(self._zones_changed)
        state.track_changed.connect(lambda _: self.canvas.update())

    def _play_genre(self, name: str):
        z = self.canvas.zones.get(name)
        if z:
            self.state.play_list([int(self.canvas.ids[r]) for r in z["rows"]], shuffle=True)

    def _reset(self):
        self.canvas.zoom, self.canvas.offset = 1.0, QPointF()
        self.canvas.update()

    def _toggle(self, on: bool):
        self.canvas.show_zones = on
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

    def _rebuild(self):
        self.dirty = False
        self.canvas.rebuild()
        self._legend()

    def _legend(self):
        counts = {n: len(z["rows"]) for n, z in self.canvas.zones.items()}
        self.legend.fill(self.canvas.colours, counts, self.canvas.focus)
