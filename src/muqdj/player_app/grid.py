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

    def _draw_soft_shadow(self, p: QPainter, rect: QRectF, rad: float, base_col: QColor, lift: float = 0.0):
        """Multi-pass feathered rounded drop shadow that never clips to a harsh rectangle."""
        p.save()
        p.setPen(Qt.NoPen)
        for step, expand, dy, mult in (
            (0, 5.0 + 2.0 * lift, 5.0 + 2.0 * lift, 0.25),
            (1, 3.0 + 1.5 * lift, 3.5 + 1.5 * lift, 0.45),
            (2, 1.2 + 0.8 * lift, 2.0 + 1.0 * lift, 0.70),
        ):
            c = QColor(base_col)
            c.setAlpha(int(base_col.alpha() * mult))
            sp = QPainterPath()
            sp.addRoundedRect(rect.adjusted(-expand, -expand * 0.4 + dy, expand, expand * 0.6 + dy), rad + expand * 0.4, rad + expand * 0.4)
            p.fillPath(sp, c)
        p.restore()

    def paint(self, p: QPainter, option, index):
        tile: Tile = index.data(Qt.UserRole)
        if tile is None:
            return
        t = theme.active_theme()
        r = QRectF(option.rect)
        tx, ty, hx, hy, amt = self.view.tilt_of(index.row())
        hovered = bool(option.state & QStyle.State_MouseOver)
        selected = bool(option.state & QStyle.State_Selected)

        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.TextAntialiasing)

        # Framed card themes (Pink Polaroid sticker, Frutiger Aero Glass Tile, Liquid Metal 3D Chrome Frame)
        framed = t.id in ("pink", "aero", "liquid_metal")
        if framed:
            card = r.adjusted(7, 8, -7, -7)
            card_rad = 20.0 if t.id == "pink" else (20.0 if t.id == "liquid_metal" else 16.0)
            sh_col = (
                QColor(215, 110, 160, 38)
                if t.id == "pink"
                else (QColor(18, 108, 168, 34) if t.id == "aero" else QColor(0, 0, 0, 52 if t.mode == "dark" else 36))
            )
            self._draw_soft_shadow(p, card, card_rad, sh_col, amt)

            cp = QPainterPath()
            cp.addRoundedRect(card, card_rad, card_rad)
            if t.id == "pink":
                cg = QLinearGradient(card.topLeft(), card.bottomLeft())
                cg.setColorAt(0.0, QColor(255, 255, 255, 248))
                cg.setColorAt(1.0, QColor(255, 244, 250, 242))
                p.fillPath(cp, cg)
                p.setPen(QPen(QColor(t.accent if (hovered or selected) else "#f2b7d4"), 1.6 if hovered else 1.3))
                p.drawPath(cp)
                # Tiny pastel pink masking-tape accent on top center of Polaroid sticker
                tape = QRectF(card.center().x() - 22, card.top() - 4, 44, 9)
                tp = QPainterPath()
                tp.addRoundedRect(tape, 3, 3)
                p.fillPath(tp, QColor(255, 178, 214, 195))
            elif t.id == "aero":
                cg = QLinearGradient(card.topLeft(), card.bottomLeft())
                cg.setColorAt(0.0, QColor(255, 255, 255, 215))
                cg.setColorAt(0.48, QColor(230, 250, 255, 172))
                cg.setColorAt(1.0, QColor(198, 238, 255, 180))
                p.fillPath(cp, cg)
                p.setPen(QPen(QColor(t.accent if (hovered or selected) else "#ffffff"), 1.6 if hovered else 1.4))
                p.drawPath(cp)
            else:  # liquid_metal — thick 3D rounded brushed liquid-silver housing
                cg = QLinearGradient(card.topLeft(), card.bottomLeft())
                cg.setColorAt(0.0, QColor("#ffffff"))
                cg.setColorAt(0.22, QColor("#dce3ec"))
                cg.setColorAt(0.50, QColor("#b6c2d1"))
                cg.setColorAt(0.84, QColor("#d2dbe6"))
                cg.setColorAt(1.0, QColor("#eff4fa"))
                p.fillPath(cp, cg)
                p.setPen(QPen(QColor(t.accent if (hovered or selected) else "#6b7788"), 1.8 if hovered else 1.3))
                p.drawPath(cp)
                inner = QPainterPath()
                inner.addRoundedRect(card.adjusted(1.5, 1.5, -1.5, -1.5), card_rad - 1.5, card_rad - 1.5)
                p.setPen(QPen(QColor(255, 255, 255, 180), 1.1))
                p.drawPath(inner)

            inset = 11.0
            side = max(10.0, min(card.width() - inset * 2, card.height() - inset * 2 - 42))
            cx0 = card.left() + (card.width() - side) / 2.0
            cover = QRectF(cx0, card.top() + inset, side, side)
            text_left = card.left() + inset
            text_w = card.width() - inset * 2
            text_top = cover.bottom() + 8
        else:
            pad = 14.0
            side = max(10.0, r.width() - pad * 2)
            cover = QRectF(r.left() + pad, r.top() + pad, side, side)
            sh_col = (
                QColor(0, 0, 0, 32 if t.is_light else 64)
                if t.id == "apple"
                else QColor(0, 0, 0, 26 if t.is_light else (48 if not t.glossy else 68))
            )
            self._draw_soft_shadow(p, cover, 10.0, sh_col, amt)
            text_left = r.left() + pad
            text_w = side
            text_top = cover.bottom() + 11

        p.save()
        c = cover.center()
        if amt > 0.002:
            deg = 6.0 if not t.glossy else TILT_DEG
            tr = QTransform()
            tr.translate(c.x(), c.y())
            tr.rotate(tx * deg, Qt.YAxis, 1400)
            tr.rotate(-ty * deg, Qt.XAxis, 1400)
            s = 1 + (0.02 if not t.glossy else LIFT) * amt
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

        if amt > 0.01 and t.cover_gloss:
            hl = QRadialGradient(
                QPointF(front.left() + (hx + 1) / 2 * front.width(), front.top() + (hy + 1) / 2 * front.height()),
                side * 0.75,
            )
            hl.setColorAt(0, QColor(255, 255, 255, int(85 * amt)))
            hl.setColorAt(0.5, QColor(255, 255, 255, int(16 * amt)))
            hl.setColorAt(1, QColor(255, 255, 255, 0))
            p.fillPath(path, hl)
        if (hovered or selected) and not framed:
            p.setPen(QPen(QColor(t.accent), 2 if selected else 1.4))
            p.drawPath(path)
        p.restore()

        # Crisp theme-consistent album title & artist
        f = theme.body_font(13, QFont.DemiBold)
        p.setFont(f)
        text_r = QRectF(text_left, text_top, text_w, 18)
        p.setPen(QColor(t.accent if hovered else t.text))
        title_txt = p.fontMetrics().elidedText(tile.title, Qt.ElideRight, int(text_w - (18 if (t.id == "pink" and hovered) else 0)))
        p.drawText(text_r, Qt.AlignLeft | Qt.AlignVCenter, title_txt)
        if t.id == "pink" and hovered:
            pm = theme.icon_pixmap("strawberry", t.accent, 15)
            p.drawPixmap(QPointF(text_r.right() - 15, text_r.center().y() - 7.5), pm)
        f = theme.body_font(11)
        p.setFont(f)
        p.setPen(QColor(t.muted))
        p.drawText(
            text_r.translated(0, 18),
            Qt.AlignLeft | Qt.AlignVCenter,
            p.fontMetrics().elidedText(tile.subtitle, Qt.ElideRight, int(text_w)),
        )
        p.restore()

    def _draw_cover(self, p: QPainter, rect: QRectF, img: QImage, dim: bool = False) -> QPainterPath:
        t = theme.active_theme()
        rad = 12.0 if t.id == "pink" else (14.0 if t.id == "liquid_metal" else (8.0 if not t.glossy else 10.0))
        path = QPainterPath()
        path.addRoundedRect(rect, rad, rad)
        p.save()
        p.setClipPath(path)
        p.drawImage(rect, img)
        if dim:
            p.fillRect(rect, QColor(0, 0, 0, 85))
        if t.cover_gloss:
            if t.id == "aero":
                gloss = QPainterPath()
                gloss.moveTo(rect.left(), rect.top())
                gloss.lineTo(rect.right(), rect.top())
                gloss.lineTo(rect.right(), rect.top() + rect.height() * 0.44)
                gloss.quadTo(rect.center().x(), rect.top() + rect.height() * 0.58, rect.left(), rect.top() + rect.height() * 0.44)
                gloss.closeSubpath()
                g = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + rect.height() * 0.58))
                g.setColorAt(0, QColor(255, 255, 255, 100))
                g.setColorAt(1, QColor(255, 255, 255, 8))
                p.fillPath(gloss, g)
            else:
                gloss = QRectF(rect.left(), rect.top(), rect.width(), rect.height() * 0.46)
                g = QLinearGradient(gloss.topLeft(), gloss.bottomLeft())
                g.setColorAt(0, QColor(255, 255, 255, 44))
                g.setColorAt(1, QColor(255, 255, 255, 0))
                p.fillRect(gloss, g)
        p.restore()
        rim = QColor(255, 255, 255, 18 if not t.glossy else (95 if t.is_light else 50))
        p.setPen(QPen(rim, 1))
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
