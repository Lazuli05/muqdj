"""The cover wall. Each tile tilts in 3D towards the mouse, with a glossy
highlight that follows the cursor, then eases back when the mouse leaves."""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient,
                           QTransform)
from PySide6.QtWidgets import QListView, QStyle, QStyledItemDelegate

from . import theme
from .state import Album, PlayerState
from .widgets import SmoothScroll, placeholder_cover

TILT_DEG = 13.0
LIFT = 0.045


@dataclass
class Tile:
    title: str
    subtitle: str
    albums: list[Album]
    payload: object = None
    tags: list[str] = field(default_factory=list)


class TileModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.tiles: list[Tile] = []

    def set_tiles(self, tiles: list[Tile]):
        self.beginResetModel()
        self.tiles = tiles
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return len(self.tiles)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.tiles):
            return None
        if role == Qt.UserRole:
            return self.tiles[index.row()]
        if role == Qt.DisplayRole:
            return self.tiles[index.row()].title
        return None


class TileDelegate(QStyledItemDelegate):
    def __init__(self, view: "CoverGrid", state: PlayerState):
        super().__init__(view)
        self.view = view
        self.state = state
        self._placeholders: dict[str, QImage] = {}

    def _image(self, album: Album) -> QImage:
        img = self.state.covers.get(album, 300)
        if img is None or img.isNull():
            ph = self._placeholders.get(album.key)
            if ph is None:
                if len(self._placeholders) > 300:
                    self._placeholders.clear()
                ph = self._placeholders[album.key] = placeholder_cover(album.key, 300, album.title)
            return ph
        return img

    def sizeHint(self, option, index):
        g = self.view.gridSize()
        return g if g.isValid() else QSize(self.view.min_tile, self.view.min_tile + 34)

    def paint(self, p: QPainter, option, index):
        tile: Tile = index.data(Qt.UserRole)
        if tile is None:
            return
        r = QRectF(option.rect)
        pad = 14
        side = max(10.0, r.width() - pad * 2)
        cover = QRectF(r.left() + pad, r.top() + pad, side, side)
        tx, ty, hx, hy, amt = self.view.tilt_of(index.row())
        hovered = bool(option.state & QStyle.State_MouseOver)
        selected = bool(option.state & QStyle.State_Selected)

        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)

        sh = QRadialGradient(QPointF(cover.center().x(), cover.bottom() + 4), side * 0.55)
        sh.setColorAt(0, QColor(0, 0, 0, 120 + int(60 * amt)))
        sh.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(cover.left() - 10, cover.bottom() - side * 0.25, side + 20, side * 0.45), sh)

        c = cover.center()
        if amt > 0.002:
            tr = QTransform()
            tr.translate(c.x(), c.y())
            tr.rotate(tx * TILT_DEG, Qt.YAxis, 1200)
            tr.rotate(-ty * TILT_DEG, Qt.XAxis, 1200)
            s = 1 + LIFT * amt
            tr.scale(s, s)
            tr.translate(-c.x(), -c.y())
            p.setTransform(tr, True)

        albums = tile.albums[:3]
        if len(tile.albums) > 1:
            for k, alb in reversed(list(enumerate(albums))):
                if k == 0:
                    continue
                p.save()
                p.translate(c)
                p.rotate((-7 if k == 1 else 7) * (1 + 0.3 * amt))
                p.translate(-c)
                back = cover.adjusted(side * 0.06, side * 0.06, -side * 0.06, -side * 0.06).translated(0, -side * 0.05 * k)
                self._draw_cover(p, back, self._image(alb), dim=True)
                p.restore()
            front = cover.adjusted(0, side * 0.02, 0, side * 0.02)
        else:
            front = cover
        img = self._image(albums[0]) if albums else placeholder_cover(tile.title, 300, tile.title)
        path = self._draw_cover(p, front, img)

        if amt > 0.01:
            hl = QRadialGradient(
                QPointF(front.left() + (hx + 1) / 2 * front.width(), front.top() + (hy + 1) / 2 * front.height()),
                side * 0.75,
            )
            hl.setColorAt(0, QColor(255, 255, 255, int(90 * amt)))
            hl.setColorAt(0.5, QColor(255, 255, 255, int(18 * amt)))
            hl.setColorAt(1, QColor(255, 255, 255, 0))
            p.fillPath(path, hl)
        if hovered or selected:
            p.setPen(QPen(QColor(theme.AQUA), 2 if selected else 1.4))
            p.drawPath(path)
        p.restore()

        p.save()
        f = QFont(option.font)
        f.setWeight(QFont.Bold)
        f.setPixelSize(13)
        p.setFont(f)
        text_r = QRectF(r.left() + pad, cover.bottom() + 12, side, 18)
        p.setPen(QColor(theme.AQUA if hovered else theme.TEXT))
        p.drawText(text_r, Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(tile.title, Qt.ElideRight, int(side)))
        f.setWeight(QFont.Normal)
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(theme.MUTED))
        p.drawText(
            text_r.translated(0, 18),
            Qt.AlignLeft | Qt.AlignVCenter,
            p.fontMetrics().elidedText(tile.subtitle, Qt.ElideRight, int(side)),
        )
        p.restore()

    def _draw_cover(self, p: QPainter, rect: QRectF, img: QImage, dim: bool = False) -> QPainterPath:
        path = QPainterPath()
        path.addRoundedRect(rect, 10, 10)
        p.save()
        p.setClipPath(path)
        p.drawImage(rect, img)
        if dim:
            p.fillRect(rect, QColor(0, 0, 0, 90))
        gloss = QRectF(rect.left(), rect.top(), rect.width(), rect.height() * 0.5)
        g = QLinearGradient(gloss.topLeft(), gloss.bottomLeft())
        g.setColorAt(0, QColor(255, 255, 255, 46))
        g.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillRect(gloss, g)
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 50), 1))
        p.drawPath(path)
        return path


class CoverGrid(QListView):
    opened = Signal(object)
    context = Signal(object, object)

    def __init__(self, state: PlayerState, min_tile: int = 196):
        super().__init__()
        self.state = state
        self.min_tile = min_tile
        self.m = TileModel()
        self.setModel(self.m)
        self.setItemDelegate(TileDelegate(self, state))
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setSelectionMode(QListView.SingleSelection)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(24)
        self.smooth = SmoothScroll(self, step=150)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSpacing(0)
        self.tilts: dict[int, list[float]] = {}
        self.hover_row = -1
        self.target = (0.0, 0.0)
        self.anim = QTimer(self)
        self.anim.timeout.connect(self._animate)
        self.clicked.connect(lambda i: self.opened.emit(i.data(Qt.UserRole)))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._ctx)
        state.covers.ready.connect(self._on_cover_ready)

    def _on_cover_ready(self, *_):
        if self.isVisible():
            self.viewport().update()

    def set_tiles(self, tiles: list[Tile]):
        self.tilts.clear()
        self.hover_row = -1
        self.anim.stop()
        self.m.set_tiles(tiles)
        self.scrollToTop()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.hover_row = -1
        self.tilts.clear()
        self.anim.stop()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        w = max(80, self.width() - 2 * self.frameWidth() - self.style().pixelMetric(QStyle.PM_ScrollBarExtent) - 4)
        cols = max(1, w // self.min_tile)
        tw = max(80, w // cols)
        if self.gridSize() != QSize(tw, tw + 34):
            self.setGridSize(QSize(tw, tw + 34))

    def tilt_of(self, row: int):
        t = self.tilts.get(row)
        return (t[0], t[1], t[2], t[3], t[4]) if t else (0.0, 0.0, 0.0, 0.0, 0.0)

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        idx = self.indexAt(e.position().toPoint())
        self.hover_row = idx.row() if idx.isValid() else -1
        if idx.isValid():
            r = self.visualRect(idx)
            if r.width() <= 0:
                return
            nx = max(-1.0, min(1.0, (e.position().x() - r.center().x()) / (r.width() / 2)))
            ny = max(-1.0, min(1.0, (e.position().y() - r.center().y() + 17) / (r.width() / 2)))
            self.target = (nx, ny)
            self.tilts.setdefault(self.hover_row, [0.0, 0.0, nx, ny, 0.0])
            if not self.anim.isActive():
                self.anim.start(16)

    def leaveEvent(self, e):
        self.hover_row = -1
        if self.tilts and not self.anim.isActive():
            self.anim.start(16)
        super().leaveEvent(e)

    def _animate(self):
        if not self.tilts or not self.isVisible():
            self.anim.stop()
            return
        done = []
        for row, t in self.tilts.items():
            active = row == self.hover_row
            tx, ty = self.target if active else (0.0, 0.0)
            k = 0.2
            t[0] += (tx - t[0]) * k
            t[1] += (ty - t[1]) * k
            if active:
                t[2], t[3] = self.target
            t[4] += ((1.0 if active else 0.0) - t[4]) * k
            if not active and abs(t[0]) < 0.003 and abs(t[1]) < 0.003 and t[4] < 0.01:
                done.append(row)
            idx = self.m.index(row)
            if idx.isValid():
                self.viewport().update(self.visualRect(idx).adjusted(-20, -20, 20, 20))
        for row in done:
            del self.tilts[row]
        if not self.tilts:
            self.anim.stop()

    def _ctx(self, pos):
        idx = self.indexAt(pos)
        if idx.isValid():
            self.context.emit(idx.data(Qt.UserRole), self.viewport().mapToGlobal(pos))
