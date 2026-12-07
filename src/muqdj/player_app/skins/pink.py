"""Pink: a kawaii notebook. Ruled paper with a margin line and pen doodles, pastel divider
tabs across the top, the cover taped in as a polaroid with a handwritten caption, a
scalloped note card for lyrics, and a strawberry for the play button."""

from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QTransform

from .. import theme
from .base import CoverColumn, Skin, beat_cells, box, colour_label
from .paint import heart_path, qc, radial, rrect, shadow, star4, star5, strawberry_path, vgrad

PINK = QColor("#f0569a")
DEEP = QColor("#c22d72")
INK = QColor("#6b1f45")
SUB = QColor("#a8577f")
PAPER = QColor("#fff7fa")
RULE = QColor("#f3c3d6")
TABS = ["#ffb3d1", "#ffd1b3", "#d9c2ff", "#bff0d8", "#fff0a8", "#bfe3ff", "#ffc2c2", "#e8d4ff"]

GLYPHS = {
    "albums": '<path d="M7.5 11.2s-3.6-2.3-4.4-4.3c-.7-1.7.4-3.4 2.1-3.4 1 0 1.8.5 2.3 1.2.5-.7 1.3-1.2 2.3-1.2 1.7 0 2.8 1.7 2.1 3.4-.8 2-4.4 4.3-4.4 4.3z"/><path d="M16.5 11.2s-3.6-2.3-4.4-4.3c-.7-1.7.4-3.4 2.1-3.4 1 0 1.8.5 2.3 1.2.5-.7 1.3-1.2 2.3-1.2 1.7 0 2.8 1.7 2.1 3.4-.8 2-4.4 4.3-4.4 4.3z"/><path d="M7.5 20.4s-3.6-2.3-4.4-4.3c-.7-1.7.4-3.4 2.1-3.4 1 0 1.8.5 2.3 1.2.5-.7 1.3-1.2 2.3-1.2 1.7 0 2.8 1.7 2.1 3.4-.8 2-4.4 4.3-4.4 4.3z"/><path d="M16.5 20.4s-3.6-2.3-4.4-4.3c-.7-1.7.4-3.4 2.1-3.4 1 0 1.8.5 2.3 1.2.5-.7 1.3-1.2 2.3-1.2 1.7 0 2.8 1.7 2.1 3.4-.8 2-4.4 4.3-4.4 4.3z"/>',
    "settings": '<path d="M12 12c-2.6-3.6-6.8-5.2-8-3.6-1.3 1.7 1 5.6 4.2 5 1.6-.3 2.9-.9 3.8-1.4zM12 12c2.6-3.6 6.8-5.2 8-3.6 1.3 1.7-1 5.6-4.2 5-1.6-.3-2.9-.9-3.8-1.4z"/><circle cx="12" cy="12" r="1.8" fill="currentColor"/><path d="M11 13.4 8.6 19.2M13 13.4l2.4 5.8"/>',
    "map": '<path d="M7 3.5l1.1 2.9 2.9 1.1-2.9 1.1L7 11.5 5.9 8.6 3 7.5l2.9-1.1z" fill="currentColor"/><path d="M16.5 9.5l1.5 3.9 3.9 1.5-3.9 1.5-1.5 3.9-1.5-3.9-3.9-1.5 3.9-1.5z"/><circle cx="6.5" cy="17.5" r="1.6" fill="currentColor"/>',
    "playlists": '<path d="M4.5 6.5h9M4.5 11h7M4.5 15.5h5"/><path d="M17.2 20s-3.6-2.3-4.4-4.3c-.7-1.7.4-3.4 2.1-3.4 1 0 1.8.5 2.3 1.2.5-.7 1.3-1.2 2.3-1.2 1.7 0 2.8 1.7 2.1 3.4-.8 2-4.4 4.3-4.4 4.3z" fill="currentColor"/>',
    "tag": '<path d="M12.5 4.5h6.5a.5.5 0 0 1 .5.5v6.5l-8.6 8.6a1 1 0 0 1-1.4 0l-5.6-5.6a1 1 0 0 1 0-1.4z"/><path d="M16.2 9.6s-1.5-1-1.8-1.8c-.3-.7.2-1.4.9-1.4.4 0 .7.2.9.5.2-.3.5-.5.9-.5.7 0 1.2.7.9 1.4-.3.8-1.8 1.8-1.8 1.8z" fill="currentColor"/>',
    "encode": '<path d="M12 3.5l1.6 4.4 4.4 1.6-4.4 1.6L12 15.5l-1.6-4.4L6 9.5l4.4-1.6z"/><path d="M18.5 15l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z" fill="currentColor"/><path d="M5.5 16l.6 1.6 1.6.6-1.6.6-.6 1.6-.6-1.6L3.3 18.2l1.6-.6z" fill="currentColor"/>',
}


def wobble_path(path: QPainterPath, amt: float, seed: int) -> QPainterPath:
    rng = random.Random(seed)
    out = QPainterPath()
    poly = path.toSubpathPolygons()
    for pg in poly:
        pts = [pg.at(i) for i in range(pg.count())]
        if not pts:
            continue
        out.moveTo(pts[0] + QPointF(rng.uniform(-amt, amt), rng.uniform(-amt, amt)))
        for pt in pts[1:]:
            out.lineTo(pt + QPointF(rng.uniform(-amt, amt), rng.uniform(-amt, amt)))
    return out


def scallop(r: QRectF, bump: float = 9.0) -> QPainterPath:
    path = QPainterPath()
    nx = max(2, int(r.width() / (bump * 2)))
    ny = max(2, int(r.height() / (bump * 2)))
    sx = r.width() / nx
    sy = r.height() / ny
    path.moveTo(r.topLeft())
    for i in range(nx):
        x0 = r.left() + i * sx
        path.arcTo(QRectF(x0, r.top() - sx / 2, sx, sx), 180, -180)
    for i in range(ny):
        y0 = r.top() + i * sy
        path.arcTo(QRectF(r.right() - sy / 2, y0, sy, sy), 90, -180)
    for i in range(nx):
        x0 = r.right() - (i + 1) * sx
        path.arcTo(QRectF(x0, r.bottom() - sx / 2, sx, sx), 0, -180)
    for i in range(ny):
        y0 = r.bottom() - (i + 1) * sy
        path.arcTo(QRectF(r.left() - sy / 2, y0, sy, sy), 270, -180)
    path.closeSubpath()
    return path


def washi(p: QPainter, c: QPointF, w: float, h: float, angle: float, colour: str, pattern: str = "dots"):
    p.save()
    p.translate(c)
    p.rotate(angle)
    r = QRectF(-w / 2, -h / 2, w, h)
    edge = QPainterPath()
    zig = 3.0
    edge.moveTo(r.left(), r.top())
    edge.lineTo(r.right(), r.top())
    y = r.top()
    i = 0
    while y < r.bottom():
        y2 = min(r.bottom(), y + zig)
        edge.lineTo(r.right() + (2 if i % 2 == 0 else 0), y2)
        y = y2
        i += 1
    edge.lineTo(r.left(), r.bottom())
    y = r.bottom()
    while y > r.top():
        y2 = max(r.top(), y - zig)
        edge.lineTo(r.left() - (2 if i % 2 == 0 else 0), y2)
        y = y2
        i += 1
    edge.closeSubpath()
    p.fillPath(edge, qc(colour, 205))
    p.setClipPath(edge)
    if pattern == "dots":
        p.setPen(Qt.NoPen)
        p.setBrush(qc("#ffffff", 190))
        yy = r.top() + 4
        row = 0
        while yy < r.bottom():
            xx = r.left() + (3 if row % 2 else 8)
            while xx < r.right():
                p.drawEllipse(QPointF(xx, yy), 1.6, 1.6)
                xx += 10
            yy += 5
            row += 1
    else:
        p.setPen(QPen(qc("#ffffff", 150), 3))
        xx = r.left() - h
        while xx < r.right() + h:
            p.drawLine(QPointF(xx, r.bottom()), QPointF(xx + h, r.top()))
            xx += 9
    p.restore()


def strawberry(p: QPainter, c: QPointF, s: float, hover=False, down=False):
    body = strawberry_path(c + QPointF(0, s * 0.06), s)
    shadow(p, body.boundingRect(), s * 0.4, max(3, s * 0.12), s * 0.06, QColor(194, 45, 114, 110))
    top = "#ff7aa8" if not hover else "#ff8fb6"
    p.fillPath(body, radial(QPointF(c.x() - s * 0.2, c.y() - s * 0.15), s * 0.95,
                            [(0, top if not down else "#e9437f"), (0.7, "#f0356f"), (1, "#c81e5a")]))
    p.setPen(QPen(QColor("#a3154a"), max(1.0, s * 0.03)))
    p.setBrush(Qt.NoBrush)
    p.drawPath(body)
    rng = random.Random(7)
    p.setPen(Qt.NoPen)
    for i in range(14):
        a = rng.uniform(0, math.tau)
        rr = rng.uniform(0.15, 0.48) * s
        pt = QPointF(c.x() + math.cos(a) * rr * 0.95, c.y() + s * 0.12 + math.sin(a) * rr * 0.85)
        if not body.contains(pt):
            continue
        p.setBrush(QColor("#fff3a8"))
        p.drawEllipse(pt, s * 0.025, s * 0.04)
    leaves = QPainterPath()
    cy = c.y() - s * 0.4
    for i in range(5):
        a = math.radians(200 + i * 35)
        tip = QPointF(c.x() + math.cos(a) * s * 0.34, cy - math.sin(a) * s * 0.16 + s * 0.06)
        leaves.moveTo(c.x(), cy)
        leaves.quadTo(QPointF((c.x() + tip.x()) / 2 - s * 0.05, (cy + tip.y()) / 2 - s * 0.08), tip)
        leaves.quadTo(QPointF((c.x() + tip.x()) / 2 + s * 0.05, (cy + tip.y()) / 2 + s * 0.05), QPointF(c.x(), cy))
    p.fillPath(leaves, QColor("#4cc27a"))
    p.setPen(QPen(QColor("#2e8f55"), max(1.0, s * 0.025)))
    p.drawPath(leaves)
    p.setPen(QPen(QColor("#2e8f55"), max(1.5, s * 0.05), Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(c.x(), cy), QPointF(c.x() + s * 0.05, cy - s * 0.14))
    hl = QRectF(c.x() - s * 0.42, c.y() - s * 0.24, s * 0.3, s * 0.18)
    p.setPen(Qt.NoPen)
    p.setBrush(qc("#ffffff", 150 if not down else 60))
    p.drawEllipse(hl)


class PinkSkin(Skin):
    id = "pink"
    beat_height = 38
    nav = "top"
    top_height = 56
    minibar_height = 86
    seek_height = 28
    volume_size = (100, 26)
    cover_valign = "top"
    caption = ""

    def frame_ink(self, kind):
        return QColor(INK), QColor(SUB)

    def paint_backdrop(self, p, r):
        p.fillRect(r, PAPER)
        p.fillRect(r, radial(QPointF(r.width() * 0.5, r.height() * 0.4), r.width() * 0.8,
                             [(0, qc("#ffffff", 0)), (1, qc("#ffc9de", 90))]))
        p.setPen(QPen(qc(RULE, 150), 1))
        y = 84.0
        while y < r.height():
            p.drawLine(QPointF(0, y), QPointF(r.width(), y))
            y += 30.0
        p.setPen(QPen(qc("#ff7fb0", 150), 1.4))
        p.drawLine(QPointF(58, 0), QPointF(58, r.height()))
        p.setPen(QPen(qc("#ff7fb0", 90), 1.0))
        p.drawLine(QPointF(62, 0), QPointF(62, r.height()))
        for i in range(int(r.height() / 90) + 1):
            c = QPointF(26, 70 + i * 90)
            p.setPen(Qt.NoPen)
            p.setBrush(qc("#e8b7cb", 160))
            p.drawEllipse(c + QPointF(0, 1.5), 8, 8)
            p.setBrush(QColor("#fdf1f5"))
            p.drawEllipse(c, 8, 8)
        rng = random.Random(42)
        doodles = [(0.992, 0.52, "star", 8), (0.08, 0.95, "sparkle", 9), (0.5, 0.97, "star", 9)]
        for fx, fy, kind, s in doodles:
            c = QPointF(r.width() * fx, r.height() * fy)
            if kind == "heart":
                path = heart_path(c, s)
            elif kind == "star":
                path = star5(c, s, 0.5)
            else:
                path = star4(c, s)
            path = wobble_path(path, 0.6, rng.randint(0, 9999))
            p.setPen(QPen(qc("#ff6fa8", 170), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(qc("#ffd0e3", 120) if kind == "heart" else Qt.NoBrush)
            p.drawPath(path)

    def frame_nav_top(self, p, w, r):
        p.setPen(QPen(qc("#ff8dbb", 160), 1.4))
        p.drawLine(QPointF(r.left(), r.bottom() - 1), QPointF(r.right(), r.bottom() - 1))

    def nav_button_size(self, b):
        fm = QFontMetrics(theme.display_font(13))
        return fm.horizontalAdvance(b.label) + 58, 46

    def nav_button(self, p, b):
        r = QRectF(b.rect())
        on = b.isChecked()
        col = QColor(TABS[b.index % len(TABS)])
        lift = 0 if on else (5 if not b.hover else 2)
        tab = QRectF(r.left() + 2, r.top() + 6 + lift, r.width() - 4, r.height() - 6 - lift + 2)
        path = QPainterPath()
        rad = 12
        path.moveTo(tab.left(), tab.bottom())
        path.lineTo(tab.left() + 3, tab.top() + rad)
        path.quadTo(tab.left() + 4, tab.top(), tab.left() + rad + 4, tab.top())
        path.lineTo(tab.right() - rad - 4, tab.top())
        path.quadTo(tab.right() - 4, tab.top(), tab.right() - 3, tab.top() + rad)
        path.lineTo(tab.right(), tab.bottom())
        path.closeSubpath()
        if on:
            shadow(p, tab, 10, 5, -1, QColor(194, 45, 114, 70))
        fill = col if on else col.lighter(108)
        p.fillPath(path, vgrad(tab.top(), tab.bottom(), [(0, fill.lighter(106)), (1, fill)]))
        p.setPen(QPen(col.darker(135), 1.3))
        p.drawPath(path)
        if on:
            p.setPen(QPen(qc("#ffffff", 230), 1.2, Qt.DashLine))
            p.drawPath(QTransform().translate(0, 0).map(rrect(tab.adjusted(6, 5, -6, 4), 8)))
        icol = QColor("#c22d72") if on else col.darker(170)
        f = theme.display_font(13)
        self.nav_content(p, b, tab.adjusted(0, 0, 0, -2), INK if on else col.darker(190), icol, 17, f,
                         align_left=False)

    def style_nav(self, win):
        super().style_nav(win)
        win._top_logo.setPixmap(theme.icon_pixmap("strawberry", None, 30))
        win._top_brand.setFont(theme.display_font(18))
        colour_label(win._top_brand, DEEP)
        win._top_nav_layout.setContentsMargins(84, 0, 24, 0)
        win._top_lib_lbl.setFont(theme.display_font(11))

    def button(self, p, b):
        r = QRectF(b.rect())
        on, down, hover, en = b.isChecked(), b.isDown(), b.hover, b.isEnabled()
        if b.role == "play":
            s = min(r.width(), r.height()) * (0.72 + 0.08 * self.kick)
            c = QPointF(r.center().x(), r.center().y() + s * 0.02)
            strawberry(p, c, s, hover, down)
            isz = int(s * 0.34)
            pm = theme.icon_pixmap(b.icon_name, "#ffffff", isz, b.devicePixelRatioF())
            p.drawPixmap(QPointF(round(c.x() - isz / 2 + (1 if b.icon_name == "play" else 0)), round(c.y() - isz / 2 + s * 0.08)), pm)
            return
        rr = r.adjusted(2, 2, -2, -3)
        if b.text():
            path = rrect(rr, rr.height() / 2)
            shadow(p, rr, rr.height() / 2, 3, 2, QColor(194, 45, 114, 70))
            p.fillPath(path, vgrad(rr.top(), rr.bottom(), [(0, "#ffffff"), (1, "#ffe1ee")]) if not on else
                       vgrad(rr.top(), rr.bottom(), [(0, "#ff9cc6"), (1, "#f0569a")]))
            p.setPen(QPen(qc("#f0569a", 200), 1.3, Qt.DashLine if not on else Qt.SolidLine))
            p.drawPath(rrect(rr.adjusted(2.5, 2.5, -2.5, -2.5), (rr.height() - 5) / 2))
            p.setPen(QPen(qc("#e06a9c"), 1.2))
            p.drawPath(path)
            fg = QColor("#ffffff") if on else DEEP
            b.label_font = theme.display_font(11)
            self.draw_icon(p, b, rr, fg, 0.5)
            return
        c = rr.center()
        rad = min(rr.width(), rr.height()) / 2 - 1
        shadow(p, QRectF(c.x() - rad, c.y() - rad, 2 * rad, 2 * rad), rad, 3, 2, QColor(194, 45, 114, 80), True)
        if on:
            stops = [(0, "#ffb0d2"), (1, "#f0569a")]
        elif down:
            stops = [(0, "#ffd3e5"), (1, "#ffc0da")]
        else:
            stops = [(0, "#ffffff"), (1, "#ffe0ed" if not hover else "#ffd0e4")]
        p.setPen(QPen(QColor("#ef8ab7"), 1.3))
        p.setBrush(vgrad(c.y() - rad, c.y() + rad, stops))
        p.drawEllipse(c, rad, rad)
        p.setPen(Qt.NoPen)
        p.setBrush(qc("#ffffff", 170))
        p.drawEllipse(QRectF(c.x() - rad * 0.55, c.y() - rad * 0.8, rad * 0.7, rad * 0.4))
        fg = QColor("#ffffff") if on else (QColor("#d9a3bb") if not en else DEEP)
        self.draw_icon(p, b, rr, fg, 0.5 if b.role == "skip" else 0.48)

    def seek_geometry(self, s):
        return 14.0, s.width() - 28.0

    def _ribbon(self, p, s, thick: float, knob: str):
        pad, w = self.seek_geometry(s)
        cy = s.height() / 2
        p.setPen(QPen(qc("#f39cc2", 200), 2.0, Qt.DotLine, Qt.RoundCap))
        p.drawLine(QPointF(pad, cy), QPointF(pad + w, cy))
        kx = pad + s.fraction() * w
        if kx > pad + 1:
            p.setPen(QPen(qc("#f0569a"), thick, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(pad, cy), QPointF(kx, cy))
            p.setPen(QPen(qc("#ffffff", 150), max(1.0, thick * 0.3), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(pad + 2, cy - thick * 0.18), QPointF(kx - 2, cy - thick * 0.18))
        if knob == "berry":
            strawberry(p, QPointF(kx, cy), 22 if (s.hovered or s.dragging) else 20)
        else:
            path = heart_path(QPointF(kx, cy + 1), 12 if (s.hovered or s.dragging) else 11)
            shadow(p, path.boundingRect(), 6, 3, 1.5, QColor(194, 45, 114, 90))
            p.fillPath(path, vgrad(cy - 10, cy + 10, [(0, "#ff9cc6"), (1, "#f0569a")]))
            p.setPen(QPen(QColor("#c22d72"), 1.1))
            p.drawPath(path)

    def seek(self, p, s):
        self._ribbon(p, s, 6, "berry")

    def volume(self, p, v):
        self._ribbon(p, v, 4, "heart")

    def cover(self, p, img, box_):
        side = box_.width()
        m = side * 0.07
        frame = QRectF(box_.left() + m, box_.top() + m * 0.9, side - 2 * m, side - 2 * m)
        bottom = frame.width() * 0.16
        pad = frame.width() * 0.05
        photo_side = frame.width() - 2 * pad
        frame.setHeight(photo_side + pad + bottom)
        scale = (side - 2 * m) / frame.height()
        p.save()
        c = box_.center()
        p.translate(c)
        p.rotate(-2.2)
        p.scale(scale, scale)
        p.translate(-frame.center())
        shadow(p, frame, 3, 10, 6, QColor(160, 40, 95, 90))
        p.fillRect(frame, QColor("#ffffff"))
        p.setPen(QPen(QColor("#f1d6e2"), 1))
        p.drawRect(frame)
        photo = QRectF(frame.left() + pad, frame.top() + pad, photo_side, photo_side)
        p.drawImage(photo, img)
        p.setPen(QPen(qc("#000000", 30), 1))
        p.drawRect(photo)
        target = getattr(self, "_caption_target", None)
        cap = (getattr(self, "caption", "") or "") if target is not None and getattr(self, "cover_widget", None) is target else ""
        if cap:
            f = theme.display_font(max(10, int(bottom * 0.42)))
            p.setFont(f)
            fm = QFontMetrics(f)
            txt = fm.elidedText(cap, Qt.ElideRight, int(photo_side - 40))
            p.setPen(QColor("#d1347b"))
            p.drawText(QRectF(photo.left() + 6, photo.bottom(), photo_side - 30, bottom + pad), Qt.AlignVCenter | Qt.AlignLeft, txt)
        hc = QPointF(frame.right() - pad - bottom * 0.3, photo.bottom() + (bottom + pad) / 2)
        hp = heart_path(hc, bottom * 0.3)
        p.fillPath(hp, QColor("#ff6fa8"))
        tw = frame.width() * 0.3
        washi(p, QPointF(frame.left() + tw * 0.32, frame.top() + 4), tw, frame.width() * 0.07, -38, "#ffb3d1", "dots")
        washi(p, QPointF(frame.right() - tw * 0.32, frame.top() + 4), tw, frame.width() * 0.07, 38, "#c8b3ff", "stripes")
        p.restore()

    def cover_hint_inset(self, side):
        return side * 0.12

    def frame_card(self, p, w, r):
        rr = r.adjusted(10, 12, -10, -10)
        path = scallop(rr, 8)
        shadow(p, rr, 10, 8, 4, QColor(194, 45, 114, 70))
        p.fillPath(path, QColor("#ffffff"))
        p.setPen(QPen(QColor("#f6a9c9"), 1.3))
        p.drawPath(path)
        inner = rrect(rr.adjusted(8, 8, -8, -8), 10)
        p.setPen(QPen(qc("#f0569a", 140), 1.2, Qt.DashLine))
        p.drawPath(inner)
        washi(p, QPointF(rr.center().x(), rr.top() - 2), 90, 18, -3, "#bff0d8", "stripes")

    def frame_info(self, p, w, r):
        title = w.opts.get("title")
        if title is None or not title.text():
            return
        fm = QFontMetrics(title.font())
        tw = min(title.width(), fm.horizontalAdvance(title.text()) + 12)
        g = title.geometry()
        y = g.top() + g.height() * 0.58
        hl = QPainterPath()
        hl.moveTo(g.left() - 6, y)
        hl.lineTo(g.left() + tw, y - 4)
        hl.lineTo(g.left() + tw + 4, y + g.height() * 0.3)
        hl.lineTo(g.left() - 4, y + g.height() * 0.34)
        hl.closeSubpath()
        p.fillPath(hl, qc("#ffd0e3", 210))

    def frame_console(self, p, w, r):
        rr = r.adjusted(84, 10, -24, -12)
        path = rrect(rr, 26)
        shadow(p, rr, 26, 10, 5, QColor(194, 45, 114, 80))
        p.fillPath(path, vgrad(rr.top(), rr.bottom(), [(0, "#ffffff"), (1, "#fff0f6")]))
        p.save()
        p.setClipPath(path)
        p.setPen(QPen(qc("#ffd6e7", 80), 6))
        x = rr.left() - rr.height()
        while x < rr.right():
            p.drawLine(QPointF(x, rr.bottom()), QPointF(x + rr.height(), rr.top()))
            x += 22
        p.restore()
        p.setPen(QPen(QColor("#f08cb9"), 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.setPen(QPen(qc("#f0569a", 170), 1.3, Qt.DashLine))
        p.drawPath(rrect(rr.adjusted(6, 6, -6, -6), 21))

    def frame_minibar(self, p, w, r):
        rr = r.adjusted(84, 8, -20, -10)
        path = rrect(rr, rr.height() / 2)
        shadow(p, rr, rr.height() / 2, 8, 4, QColor(194, 45, 114, 80))
        p.fillPath(path, vgrad(rr.top(), rr.bottom(), [(0, "#ffffff"), (1, "#ffeef5")]))
        p.setPen(QPen(QColor("#f08cb9"), 1.4))
        p.drawPath(path)
        p.setPen(QPen(qc("#f0569a", 160), 1.2, Qt.DashLine))
        p.drawPath(rrect(rr.adjusted(5, 5, -5, -5), (rr.height() - 10) / 2))

    def style_now_playing(self, page, compact):
        page.title.setFont(theme.title_font(24 if compact else 32, QFont.Bold))
        page.artist_btn.setFont(theme.body_font(17 if compact else 20, QFont.Bold))
        page.album_btn.setFont(theme.body_font(14))
        for w_ in (page.specs_lbl, page.dj_match_lbl):
            w_.setFont(theme.body_font(11))
        for w_ in (page.pos, page.dur):
            w_.setFont(theme.body_font(12, QFont.Bold))
        colour_label(page.title, INK)
        colour_label(page.artist_btn, DEEP)
        colour_label(page.album_btn, SUB)
        colour_label(page.specs_lbl, SUB)
        colour_label(page.dj_match_lbl, DEEP)
        colour_label(page.pos, DEEP)
        colour_label(page.dur, DEEP)

    def style_accent(self, page, c):
        colour_label(page.artist_btn, DEEP)
        cur = page.state.current()
        t = page.state.tracks.get(cur) if cur is not None else None
        cap = (t.album or "") if t else ""
        self._caption_target = page.cover.front
        if cap != self.caption:
            self.caption = cap
            page.cover.front._cache = None
            page.cover.front.update()

    def vis_colours(self):
        return QColor("#f0569a"), QColor("#ffb3d1")

    def beat(self, p, m):
        r = QRectF(m.rect()).adjusted(0, 2, 0, -2)
        span = QRectF(r.left(), r.top(), min(r.width(), 520), r.height())
        cols = ["#ffc2dc", "#ffa8cc", "#ff8fbe", "#ff74ae", "#f9579d", "#ee3d8c", "#de2a7a"]
        for side, k, c, pitch, on in beat_cells(m, span, 7, 22, 4):
            s_ = min(pitch * 0.85, r.height() * 0.72) * (0.8 + 0.3 * on)
            path = heart_path(QPointF(c.x(), c.y() + s_ * 0.06), s_)
            p.fillPath(path, QColor("#f9cfe0"))
            if on > 0:
                p.fillPath(path, qc(cols[k], int(255 * on)))
            p.setPen(QPen(qc(DEEP, 90), 0.9))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        mid = QPointF(span.center().x(), span.center().y() + 1)
        big = r.height() * (0.62 + 0.3 * self.kick)
        path = heart_path(mid, big)
        p.fillPath(path, PINK)
        p.setPen(QPen(DEEP, 1.1))
        p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(qc("#ffffff", 170))
        p.drawEllipse(QPointF(mid.x() - big * 0.18, mid.y() - big * 0.12), big * 0.09, big * 0.06)

    def layout_player(self, page, holder, compact):
        from ..widgets import SkinFrame

        outer = box("v", parent=holder)
        body = box("h", (92, 22, 36, 4) if not compact else (76, 12, 16, 4), 34 if not compact else 16)
        page.cover.setMinimumSize(220, 220)
        page.vis.setFixedHeight(60 if not compact else 46)
        body.addWidget(CoverColumn(page.cover, [page.vis], 6), 0)
        right = box("v")
        info = SkinFrame("info", title=page.title)
        il = box("v", (4, 6, 4, 0), 0, info)
        il.addLayout(self.info_block(page))
        right.addWidget(info)
        right.addWidget(page.beat)
        page.beat.show()
        right.addSpacing(4)
        card = SkinFrame("card")
        cl = box("v", (30, 30, 30, 24), 8, card)
        cl.addWidget(page.deck, 1)
        right.addWidget(card, 1)
        body.addLayout(right, 1)
        outer.addLayout(body, 1)
        console = SkinFrame("console")
        cl2 = box("v", (112, 18, 50, 20), 2, console)
        cl2.addLayout(self.seek_row(page, 12, 52))
        cl2.addWidget(page.transport)
        page.transport.show()
        outer.addWidget(console)

    def layout_minibar(self, mb, holder, compact):
        lay = box("h", (104, 14, 40, 16), 12, holder)
        lay.addWidget(mb.thumb)
        lay.addWidget(mb.info_box)
        lay.addWidget(mb.transport)
        lay.addWidget(mb.pos)
        lay.addWidget(mb.seek, 1)
        lay.addWidget(mb.dur)
        lay.addWidget(mb.heart)
        lay.addWidget(mb.mute_btn)
        lay.addWidget(mb.vol)
        lay.addWidget(mb.mini_btn)

    def style_minibar(self, mb):
        super().style_minibar(mb)
        mb.title.setFont(theme.display_font(13))
        mb.thumb.setFixedSize(48, 48)
        mb.thumb.setStyleSheet("QToolButton { border: 3px solid #ffffff; border-radius: 4px; background: #ffffff; }"
                               "QToolButton:hover { border-color: #ffb3d1; }")

    def glyph(self, name):
        return GLYPHS.get(name) or (theme._ICONS["strawberry"] if name in ("player", "dj") else None)

    def icon_colour(self, name):
        return "#c22d72"

    def extra_qss(self):
        return """
#Title { font-family: "Segoe Print"; font-size: 28px; font-weight: 700; color: #c22d72; }
#Sub, #Faint, #Crumb { color: #a8577f; }
#Section { color: #f0569a; font-family: "Segoe Print"; font-size: 12px; font-weight: 700; letter-spacing: 0px; }
#Glass, #Popover, #WelcomeCard, #InspectorCard, #AppleCard { background: #ffffff; border: 2px dashed #f6a9c9; border-radius: 18px; }
QTableView, QTreeView, QListView { background: rgba(255,255,255,215); alternate-background-color: rgba(255,214,231,90);
    border: 2px solid #f6b5d0; border-radius: 16px; color: #6b1f45; }
QHeaderView::section { background: #ffe0ed; color: #c22d72; border: none; border-bottom: 2px dotted #f39cc2;
    font-family: "Segoe Print"; font-size: 12px; font-weight: 700; padding: 4px 10px; }
QTableView::item:selected, QTreeView::item:selected { background: #ffc6dd; color: #6b1f45; }
QListWidget::item { color: #6b1f45; }
QListWidget::item:selected { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ff9cc6, stop:1 #f0569a); color: white; }
QLineEdit { background: #ffffff; border: 2px dashed #f39cc2; border-radius: 15px; color: #6b1f45; }
QLineEdit:focus { border: 2px solid #f0569a; }
QMenu { background: #fff7fa; border: 2px solid #f6a9c9; border-radius: 14px; }
QMenu::item { color: #6b1f45; }
QMenu::item:selected { background: #ffc6dd; color: #6b1f45; }
QPushButton#Pill, QPushButton#MiniChip, QPushButton#SubTab, QPushButton#Seg, QPushButton#GhostPill, QPushButton#DbBadge {
    background: #ffffff; color: #c22d72; border: 2px solid #f6b5d0; font-family: "Segoe Print"; font-weight: 700; }
QPushButton#Pill:checked, QPushButton#MiniChip:checked, QPushButton#SubTab:checked, QPushButton#Seg:checked,
QPushButton#GhostPill:checked, QPushButton#PillAqua { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ff9cc6, stop:1 #f0569a);
    color: white; border-color: #e0478c; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal { background: #ffb3d1; border-radius: 4px; }
QToolTip { background: #fff7fa; color: #6b1f45; border: 2px solid #f6a9c9; border-radius: 10px; }
"""
