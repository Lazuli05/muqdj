"""Liquid Metal: the Now Playing page is one poured mass of liquid chrome. Every part (the ring around
the cover, the title plate with its info drip, the lyrics pool, the transport tube and its spheres)
is a soft distance-field shape melted into its neighbours through gooey necks, shaded as a 3D surface
reflecting a studio environment. The beat meter is a mercury tube whose droplets swell on the kick
and snare."""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QWidget

from .. import theme
from .base import CoverColumn, Skin, box, colour_label
from .paint import ellipse, inner_shadow, qc, radial, rrect, shadow, vgrad

INK = QColor("#141b24")
SUB = QColor("#46515f")
BLUE = QColor("#0d4fa6")
SKY = [(0.0, "#ffffff"), (0.2, "#eef2f6"), (0.44, "#c3ccd6"), (0.52, "#76818e"), (0.6, "#98a3b0"),
       (0.84, "#d9e0e7"), (1.0, "#f6f8fa")]

_ENV_E = np.array([-2.0, -0.55, -0.18, -0.02, 0.05, 0.16, 0.45, 2.0], np.float32)
_ENV_C = np.array([[255, 255, 255], [244, 247, 251], [200, 209, 220], [128, 139, 153], [52, 60, 72],
                   [92, 104, 118], [196, 205, 215], [244, 247, 250]], np.float32)


def _sd_box(px, py, r: QRectF, rad: float):
    cx, cy = r.center().x(), r.center().y()
    hw, hh = r.width() / 2, r.height() / 2
    rad = min(rad, hw, hh)
    qx = np.abs(px - cx) - hw + rad
    qy = np.abs(py - cy) - hh + rad
    return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - rad


def _sd_circle(px, py, c: QPointF, rad: float):
    return np.hypot(px - c.x(), py - c.y()) - rad


def _smin(a, b, k: float):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1 - h) + a * h - k * h * (1 - h)


def _sdf(px, py, shapes, k):
    d = None
    for s in shapes:
        if s[0] == "box":
            e = _sd_box(px, py, s[1], s[2])
        else:
            e = _sd_circle(px, py, s[1], s[2])
        d = e if d is None else _smin(d, e, k)
    return d


def render_chrome(w: int, h: int, shapes, wells=(), k: float = 18.0, bevel: float = 16.0, shadow_a: float = 0.4,
                  pool=((222, 229, 236), (246, 248, 250))) -> QImage:
    """Shade the union of shapes as polished liquid chrome. Wells are recessed pools inside it."""
    w, h = max(1, int(w)), max(1, int(h))
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    xs += 0.5
    ys += 0.5
    sd = _sdf(xs, ys, shapes, k)
    inside = np.clip(-sd / bevel, 0.0, 1.0)
    prof = np.sqrt(1.0 - (1.0 - inside) ** 2)
    if wells:
        dw = None
        for s in wells:
            e = _sd_box(xs, ys, s[1], s[2])
            dw = e if dw is None else np.minimum(dw, e)
        wprof = np.sqrt(1.0 - (1.0 - np.clip(dw / (bevel * 0.8), 0.0, 1.0)) ** 2)
        prof = np.minimum(prof, wprof)
    else:
        dw = None
    hgt = prof * bevel
    gy, gx = np.gradient(hgt)
    nz = 1.0 / np.sqrt(gx * gx + gy * gy + 1.0)
    nx, ny = -gx * nz, -gy * nz
    rx, ry, rz = 2 * nz * nx, 2 * nz * ny, 2 * nz * nz - 1
    e = ry - 0.32 + 0.14 * (ys / h)
    col = np.stack([np.interp(e, _ENV_E, _ENV_C[:, i]) for i in range(3)], -1)
    col *= (1.0 - 0.22 * rx * rx)[..., None]
    L = np.array([-0.35, -0.75, 0.56], np.float32)
    L /= np.linalg.norm(L)
    spec = np.clip(rx * L[0] + ry * L[1] + rz * L[2], 0, 1) ** 48
    col += (spec * 255.0)[..., None]
    col[..., 2] += 6.0
    if dw is not None:
        well = dw < 0
        t = np.clip(ys / h, 0, 1)
        top, bot = np.array(pool[0], np.float32), np.array(pool[1], np.float32)
        base = top[None, None, :] * (1 - t[..., None]) + bot[None, None, :] * t[..., None]
        sh_edge = 1.0 - np.clip(-dw / 16.0, 0, 1)
        dws = np.roll(dw, 6, axis=0)
        sh_top = 1.0 - np.clip(-dws / 10.0, 0, 1)
        dark = np.clip(0.18 * sh_edge + 0.32 * sh_top, 0, 0.45)
        pool_col = base * (1 - dark[..., None])
        col = np.where(well[..., None], pool_col, col)
    col = np.clip(col, 0, 255)
    alpha = np.clip(0.5 - sd, 0.0, 1.0)
    sds = np.roll(sd, -9, axis=0)
    sds[-9:] = sds[-10:-9]
    sh = np.clip(1.0 - (sds + 2.0) / 22.0, 0, 1) ** 1.6 * shadow_a
    a = alpha + sh * (1 - alpha)
    out = np.empty((h, w, 4), np.uint8)
    out[..., :3] = (col * alpha[..., None]).astype(np.uint8)
    out[..., 3] = (a * 255).astype(np.uint8)
    img = QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888_Premultiplied).copy()
    return img


class LiquidSkin(Skin):
    id = "liquid"
    nav = "top"
    top_height = 72
    minibar_height = 92
    seek_height = 18
    volume_size = (96, 22)
    cover_valign = "top"
    beat_height = 34

    def __init__(self):
        super().__init__()
        self._body: tuple | None = None
        self._img_cache: dict = {}

    def dark(self) -> bool:
        return self.t.mode == "dark"

    def frame_ink(self, kind):
        if kind == "nav":
            return QColor(INK), QColor(SUB)
        return QColor(INK), QColor(SUB)

    def paint_backdrop(self, p, r):
        w, h = r.width(), r.height()
        if self.dark():
            p.fillRect(r, vgrad(0, h, [(0, "#3a3e45"), (0.55, "#22252a"), (1, "#121417")]))
            p.fillRect(r, radial(QPointF(w * 0.5, -h * 0.2), w * 0.8, [(0, qc("#ffffff", 50)), (1, qc("#ffffff", 0))]))
        else:
            p.fillRect(r, vgrad(0, h, [(0, "#fbfcfd"), (0.6, "#e6eaef"), (1, "#cdd4dc")]))
            p.fillRect(r, radial(QPointF(w * 0.5, h * 0.0), w * 0.7, [(0, qc("#ffffff", 220)), (1, qc("#ffffff", 0))]))
        drops = render_chrome(int(w), int(h), [("circle", QPointF(w * fx, h * fy), rr) for fx, fy, rr in
                                               ((0.012, 0.5, 18), (0.03, 0.555, 8), (0.99, 0.42, 22), (0.97, 0.47, 9))],
                             k=14, bevel=12, shadow_a=0.3)
        p.drawImage(r, drops)

    def _cached(self, key, fn):
        img = self._img_cache.get(key)
        if img is None:
            if len(self._img_cache) > 24:
                self._img_cache.clear()
            img = fn()
            self._img_cache[key] = img
        return img

    def _rect_in(self, w: QWidget, page: QWidget) -> QRectF:
        tl = w.mapTo(page, QPoint(0, 0))
        return QRectF(tl.x(), tl.y(), w.width(), w.height())

    def page_overlay(self, p, page):
        parts = getattr(page, "_liquid", None)
        if not parts:
            return
        shapes, wells = [], []
        cw = parts.get("cover")
        if cw is not None and cw.isVisible():
            cr = self._rect_in(cw, page)
            side = min(cr.width(), cr.height())
            sq = QRectF(cr.left() + (cr.width() - side) / 2, cr.top(), side, side)
            t_ = self.ring(side)
            shapes.append(("box", sq, side * 0.17))
            wells.append(("box", sq.adjusted(t_, t_, -t_, -t_), max(10.0, side * 0.17 - t_ * 0.7)))
            parts["_cover_sq"] = sq
        for key, rad_f in (("plate", 0.5), ("drip", 0.5)):
            wdg = parts.get(key)
            if wdg is not None and wdg.isVisible():
                r = self._rect_in(wdg, page)
                shapes.append(("box", r, r.height() * rad_f))
        pool = parts.get("pool")
        if pool is not None and pool.isVisible():
            r = self._rect_in(pool, page)
            shapes.append(("box", r, 44))
            wells.append(("box", r.adjusted(16, 16, -16, -16), 30))
        tube = parts.get("tube")
        if tube is not None and tube.isVisible():
            r = self._rect_in(tube, page)
            shapes.append(("box", r, r.height() / 2))
            tr = page.transport
            for btn, grow in ((tr.back, 5), (tr.play, 7), (tr.next, 5)):
                if btn.isVisible():
                    c = QPointF(btn.mapTo(page, btn.rect().center()))
                    shapes.append(("circle", c, btn.width() / 2 + grow))
        for a, b, wide in parts.get("bridges", ()):
            if a in parts and b in parts and parts[a].isVisible() and parts[b].isVisible():
                ra = self._rect_in(parts[a], page) if a != "cover" else parts.get("_cover_sq", self._rect_in(parts[a], page))
                rb = self._rect_in(parts[b], page)
                shapes.append(("box", self._bridge(ra, rb, wide), wide / 2))
        if not shapes:
            return
        key = ("body", page.width(), page.height(), self.dark(),
               tuple((s[0], round(s[1].x() if s[0] == "circle" else s[1].left()),
                      round(s[1].y() if s[0] == "circle" else s[1].top()),
                      round(0 if s[0] == "circle" else s[1].width()),
                      round(0 if s[0] == "circle" else s[1].height()), round(s[2])) for s in shapes))
        img = self._cached(key, lambda: render_chrome(page.width(), page.height(), shapes, wells, k=20, bevel=18,
                                                      shadow_a=0.55 if self.dark() else 0.35))
        p.drawImage(QPointF(0, 0), img)

    def _bridge(self, a: QRectF, b: QRectF, wide: float) -> QRectF:
        if b.left() >= a.right() - 4:
            y = max(a.top(), b.top()) + min(a.bottom() - max(a.top(), b.top()), b.height()) / 2
            return QRectF(a.right() - 30, y - wide / 2, b.left() - a.right() + 60, wide)
        if b.top() >= a.bottom() - 4:
            x = max(a.left(), b.left()) + (min(a.right(), b.right()) - max(a.left(), b.left())) / 2
            return QRectF(x - wide / 2, a.bottom() - 30, wide, b.top() - a.bottom() + 60)
        return QRectF()

    def ring(self, side: float) -> float:
        return max(18.0, side * 0.055)

    def metal(self, p: QPainter, path: QPainterPath, r: QRectF, stops=SKY, rim="#4c5561", rim_w: float = 1.2):
        p.fillPath(path, vgrad(r.top(), r.bottom(), stops))
        p.save()
        p.setClipPath(path, Qt.IntersectClip)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(qc("#ffffff", 230), 1.6))
        p.drawPath(path.translated(0, 1.4))
        p.restore()
        p.setPen(QPen(qc(rim), rim_w))
        p.drawPath(path)

    def bead(self, p: QPainter, c: QPointF, r: float, hover=False, down=False, on=False, rim=True):
        if rim:
            shadow(p, QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), r, max(3, r * 0.35), r * 0.16,
                   QColor(0, 0, 0, 110 if self.dark() else 70), round_=True)
        circle = ellipse(c, r)
        top, bot = c.y() - r, c.y() + r
        if on:
            stops = [(0, "#e9f6ff"), (0.4, "#7cc4ff"), (0.52, "#1f6fd6"), (0.6, "#2a7fe0"), (1, "#a9dcff")]
        elif down:
            stops = [(0, "#aeb8c4"), (0.45, "#c9d1da"), (0.55, "#8d98a5"), (1, "#e6ebf0")]
        else:
            stops = SKY if not hover else [(0.0, "#ffffff"), (0.4, "#e6ecf2"), (0.52, "#8a96a4"), (0.6, "#a8b3bf"),
                                           (1.0, "#ffffff")]
        p.fillPath(circle, vgrad(top, bot, stops))
        p.save()
        p.setClipPath(circle, Qt.IntersectClip)
        p.fillRect(QRectF(c.x() - r, top, 2 * r, 2 * r),
                   radial(c, r, [(0.55, qc("#000000", 0)), (0.9, qc("#0d1520", 55)), (1, qc("#0d1520", 110))]))
        hl = QRectF(c.x() - r * 0.62, top + r * 0.08, r * 1.24, r * 0.64)
        p.setPen(Qt.NoPen)
        p.setBrush(vgrad(hl.top(), hl.bottom(), [(0, qc("#ffffff", 240 if not down else 120)), (1, qc("#ffffff", 0))]))
        p.drawEllipse(hl)
        p.setBrush(radial(QPointF(c.x(), bot - r * 0.12), r * 0.6, [(0, qc("#ffffff", 160)), (1, qc("#ffffff", 0))]))
        p.drawEllipse(QPointF(c.x(), bot - r * 0.16), r * 0.55, r * 0.25)
        p.restore()
        if rim:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(qc("#3f4853", 150), 1.0))
            p.drawPath(circle)

    def frame_nav_top(self, p, w, r):
        from ..widgets import NavButton

        rects = [QRectF(b.geometry()) for b in w.findChildren(NavButton) if b.isVisible()]
        if not rects:
            return
        u = rects[0]
        for x in rects[1:]:
            u = u.united(x)
        cap = u.adjusted(-12, -8, 12, 8)
        logo = QRectF(w._logo_rect) if hasattr(w, "_logo_rect") else None
        shapes = [("box", cap, cap.height() / 2)]
        for b in w.findChildren(NavButton):
            if b.isVisible() and b.isChecked():
                g = QRectF(b.geometry())
                shapes.append(("circle", QPointF(g.center().x(), cap.bottom() + 2), 9))
        key = ("nav", int(r.width()), int(r.height()), round(cap.left()), round(cap.width()),
               tuple(round(s[1].x()) for s in shapes[1:]))
        img = self._cached(key, lambda: render_chrome(int(r.width()), int(r.height()), shapes, k=12, bevel=14,
                                                      shadow_a=0.5 if self.dark() else 0.3))
        p.drawImage(QPointF(0, 0), img)

    def nav_button_size(self, b):
        fm = QFontMetrics(theme.body_font(13, QFont.DemiBold))
        return fm.horizontalAdvance(b.label) + 54, 40

    def nav_button(self, p, b):
        r = QRectF(b.rect()).adjusted(3, 5, -3, -5)
        path = rrect(r, r.height() / 2)
        if b.isChecked():
            p.fillPath(path, vgrad(r.top(), r.bottom(), [(0, "#7f8a97"), (0.5, "#b2bcc7"), (1, "#e2e7ec")]))
            inner_shadow(p, path, 6, QColor(10, 20, 35, 160), 2.4)
            fg = BLUE
        elif b.hover:
            p.fillPath(path, qc("#ffffff", 80))
            fg = INK
        else:
            fg = QColor("#26303b")
        f = theme.body_font(13, QFont.DemiBold)
        p.save()
        p.translate(0, 1)
        self.nav_content(p, b, r, qc("#ffffff", 200), qc("#ffffff", 200), 16, f, align_left=False)
        p.restore()
        self.nav_content(p, b, r, fg, fg, 16, f, align_left=False)

    def style_nav(self, win):
        super().style_nav(win)
        page_ink = "#eef2f6" if self.dark() else "#1e252e"
        win._top_brand.setFont(theme.title_font(18, QFont.ExtraBold))
        colour_label(win._top_brand, page_ink)
        win._top_logo.setPixmap(theme.icon_pixmap(win._brand_icon, page_ink, 26))
        colour_label(win._top_lib_lbl, "#aab4c0" if self.dark() else "#566170")
        win._top_nav_layout.setContentsMargins(26, 0, 26, 0)

    def button(self, p, b):
        r = QRectF(b.rect())
        hover, down, on, en = b.hover, b.isDown(), b.isChecked(), b.isEnabled()
        if b.role in ("play", "skip"):
            c = r.center()
            rad = min(r.width(), r.height()) / 2 - 1
            if b.role == "play" and self.kick > 0.05:
                p.setPen(Qt.NoPen)
                p.setBrush(radial(c, rad + 6, [(0.7, qc("#5fb4ff", int(150 * self.kick))), (1, qc("#5fb4ff", 0))]))
                p.drawEllipse(c, rad + 6, rad + 6)
            self.bead(p, c, rad, hover, down, False, rim=False)
            self.draw_icon(p, b, r, QColor("#0f1720"), 0.36 if b.role == "play" else 0.4, emboss=qc("#ffffff", 220))
            return
        if b.text():
            rr = r.adjusted(2, 3, -2, -4)
            path = rrect(rr, rr.height() / 2)
            shadow(p, rr, rr.height() / 2, 4, 2, QColor(0, 0, 0, 80))
            if on:
                p.fillPath(path, vgrad(rr.top(), rr.bottom(), [(0, "#cde9ff"), (0.5, "#3d8ef0"), (1, "#9fd3ff")]))
                p.setPen(QPen(qc("#21497a"), 1.1))
                p.drawPath(path)
            else:
                self.metal(p, path, rr, SKY, rim_w=1.0)
            fg = QColor("#ffffff") if on else (INK if en else qc(INK, 110))
            self.draw_icon(p, b, rr, fg, 0.5, emboss=None if on else qc("#ffffff", 200))
            return
        c = r.center()
        rad = min(r.width(), r.height()) / 2 - 3
        self.bead(p, c, rad, hover, down, on)
        fg = QColor("#ffffff") if on else (QColor("#7d8793") if not en else INK)
        self.draw_icon(p, b, r, fg, 0.42, emboss=None if on else qc("#ffffff", 200))

    def seek_geometry(self, s):
        return 12.0, s.width() - 24.0

    def _groove(self, p, s, h):
        pad, w = self.seek_geometry(s)
        cy = s.height() / 2
        track = QRectF(pad - h / 2, cy - h / 2, w + h, h)
        path = rrect(track, h / 2)
        p.fillPath(path, vgrad(track.top(), track.bottom(), [(0, "#6f7a87"), (1, "#c8cfd7")]))
        inner_shadow(p, path, 4, QColor(0, 0, 0, 120), 1.6)
        kx = pad + s.fraction() * w
        if kx > pad:
            fill = QRectF(track.left() + 1.5, track.top() + 1.5, kx - track.left() - 1.5 + h / 2, h - 3)
            p.fillPath(rrect(fill, fill.height() / 2), vgrad(fill.top(), fill.bottom(), [
                (0, "#c6e7ff"), (0.45, "#3f97f3"), (0.55, "#1665d1"), (1, "#62b4ff")]))
            p.fillPath(rrect(QRectF(fill.left() + 3, fill.top() + 1, fill.width() - 6, fill.height() * 0.4), 2),
                       qc("#ffffff", 130))
        return kx, cy

    def seek(self, p, s):
        kx, cy = self._groove(p, s, 10)
        self.bead(p, QPointF(kx, cy), 9.5 if (s.hovered or s.dragging) else 8.5, s.hovered)

    def volume(self, p, v):
        kx, cy = self._groove(p, v, 8)
        self.bead(p, QPointF(kx, cy), 8, v.hovered)

    def cover(self, p, img, box_):
        side = box_.width()
        t_ = self.ring(side)
        inner = box_.adjusted(t_, t_, -t_, -t_)
        clip = rrect(inner, max(10.0, side * 0.17 - t_ * 0.7))
        p.save()
        p.setClipPath(clip)
        p.drawImage(inner, img)
        p.fillRect(inner, vgrad(inner.top(), inner.bottom(), [(0, qc("#ffffff", 45)), (0.35, qc("#ffffff", 0))]))
        p.restore()
        inner_shadow(p, clip, 10, QColor(0, 0, 0, 150), 3)

    def cover_hint_inset(self, side):
        return self.ring(side) + 14

    def beat(self, p, m):
        w, h = m.width(), m.height()
        if w < 40:
            return
        cy = h / 2
        q = [round(float(m.level[0]) * 8), round(float(m.level[1]) * 8)]
        key = ("beat", w, h, q[0], q[1])

        def make():
            shapes = [("box", QRectF(16, cy - 5, w - 32, 10), 5)]
            n = 5
            for side, sign in ((0, -1), (1, 1)):
                lv = q[side] / 8.0
                for k in range(n):
                    x = w / 2 + sign * (26 + k * (w / 2 - 50) / (n - 1))
                    grow = max(0.0, min(1.0, lv * n - k))
                    rr = 4 + 10 * grow * (1 - k * 0.08)
                    shapes.append(("circle", QPointF(x, cy), rr))
            shapes.append(("circle", QPointF(w / 2, cy), 9 + 5 * max(q) / 8.0))
            return render_chrome(w, h, shapes, k=8, bevel=7, shadow_a=0.35)

        p.drawImage(QPointF(0, 0), self._cached(key, make))

    def style_now_playing(self, page, compact):
        page.title.setFont(theme.title_font(22 if compact else 30, QFont.ExtraBold))
        page.artist_btn.setFont(theme.body_font(16, QFont.DemiBold))
        page.album_btn.setFont(theme.body_font(14))
        for w_ in (page.specs_lbl, page.dj_match_lbl):
            w_.setFont(theme.body_font(12, QFont.DemiBold))
        for w_ in (page.pos, page.dur):
            w_.setFont(theme.body_font(13, QFont.DemiBold))
        colour_label(page.title, INK)
        colour_label(page.album_btn, SUB)
        colour_label(page.specs_lbl, "#232b35")
        colour_label(page.dj_match_lbl, BLUE)
        colour_label(page.artist_btn, BLUE)
        colour_label(page.pos, "#0e141b")
        colour_label(page.dur, "#0e141b")
        for w_ in (page.title, page.specs_lbl, page.pos, page.dur):
            eff = QGraphicsDropShadowEffect()
            eff.setOffset(0, 1)
            eff.setBlurRadius(0)
            eff.setColor(QColor(255, 255, 255, 210))
            w_.setGraphicsEffect(eff)

    def style_accent(self, page, c):
        colour_label(page.artist_btn, BLUE)

    def vis_colours(self):
        return QColor("#1b6fe0"), QColor("#7cc0ff")

    def layout_player(self, page, holder, compact):
        outer = box("v", (28, 18, 28, 10) if not compact else (14, 10, 14, 6), 40 if not compact else 30, holder)
        upper = box("h", spacing=34 if not compact else 18)
        col = CoverColumn(page.cover, [], 0, 0.48)
        upper.addWidget(col, 0)

        mid = box("v", spacing=0)
        plate = QWidget()
        tl = box("v", (36, 14, 36, 14), 2, plate)
        page.title.setAlignment(Qt.AlignCenter)
        tl.addWidget(page.title)
        sub = box("h", spacing=10)
        sub.addStretch(1)
        sub.addWidget(page.artist_btn)
        sub.addWidget(page.album_btn)
        sub.addStretch(1)
        tl.addLayout(sub)
        mid.addWidget(plate)
        drip_row = box("h")
        drip_row.addStretch(1)
        drip = QWidget()
        dl = box("h", (28, 11, 28, 11), 12, drip)
        page.specs_lbl.setAlignment(Qt.AlignCenter)
        dl.addWidget(page.specs_lbl)
        if page.state.dj_enabled:
            dl.addWidget(page.dj_match_lbl)
        drip_row.addWidget(drip)
        drip_row.addStretch(1)
        mid.addLayout(drip_row)
        mid.addSpacing(10)
        mid.addWidget(page.beat)
        page.beat.show()
        mid.addSpacing(14)
        pool = QWidget()
        pl = box("v", (30, 26, 26, 22), 8, pool)
        page.vis.setFixedHeight(52 if not compact else 40)
        pl.addWidget(page.vis)
        pl.addWidget(page.deck, 1)
        mid.addWidget(pool, 1)
        upper.addLayout(mid, 1)
        outer.addLayout(upper, 1)

        console = _TubeHost()
        cl = box("v", (6, 30, 6, 6), 0, console)
        tube = QWidget(console)
        tl2 = box("h", (24, 0, 24, 0), 14, tube)
        page.pos.setFixedWidth(50)
        page.dur.setFixedWidth(50)
        page.pos.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        tl2.addWidget(page.pos)
        tl2.addWidget(page.seek, 1)
        tl2.addWidget(page.dur)
        for w_ in (page.pos, page.dur, page.seek):
            w_.show()
        trow = box("h", (18, 0, 18, 0))
        trow.addWidget(page.transport)
        page.transport.show()
        cl.addLayout(trow)
        console.tube = tube
        tube.lower()
        outer.addWidget(console)
        page._liquid = {"cover": page.cover, "plate": plate, "drip": drip, "pool": pool, "tube": tube,
                        "bridges": [("cover", "plate", 30), ("plate", "pool", 34), ("pool", "tube", 30)]}
        page._specs_pod = drip

    def layout_minibar(self, mb, holder, compact):
        lay = box("h", (30, 12, 34, 14), 12, holder)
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

    def frame_minibar(self, p, w, r):
        rr = r.adjusted(14, 8, -14, -12)
        key = ("mini", int(r.width()), int(r.height()))
        img = self._cached(key, lambda: render_chrome(int(r.width()), int(r.height()), [("box", rr, rr.height() / 2)],
                                                      k=10, bevel=16, shadow_a=0.5 if self.dark() else 0.3))
        p.drawImage(QPointF(0, 0), img)

    def style_minibar(self, mb):
        super().style_minibar(mb)
        mb.thumb.setStyleSheet("QToolButton { border: 2px solid #59636f; border-radius: 9px; background: #c3ccd6; }"
                               "QToolButton:hover { border-color: #1b6fe0; }")
        for w_ in (mb.pos, mb.dur):
            w_.setFont(theme.body_font(12, QFont.DemiBold))

    def extra_qss(self):
        well = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #d3dae2, stop:0.2 #e6ebf0, stop:1 #f4f6f8)"
        metal = ("qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.45 #d3dae2, stop:0.52 #9aa5b2, "
                 "stop:0.6 #b3bdc8, stop:1 #eef1f4)")
        page_ink = "#eef2f6" if self.dark() else "#1e252e"
        page_sub = "#aab4c0" if self.dark() else "#566170"
        return f"""
#Title {{ font-family: "Exo 2"; font-weight: 800; color: {page_ink}; }}
#Sub {{ color: {page_sub}; }}
#Faint, #Crumb {{ color: {page_sub}; }}
#Section {{ color: {"#9fd0ff" if self.dark() else "#0d4fa6"}; font-family: "Michroma"; }}
QTableView, QTreeView, QListView {{ background: {well}; border: 3px solid #8a95a2; border-radius: 22px; color: #18202a; }}
QHeaderView::section {{ background: {metal}; color: #18202a; border: none; border-bottom: 1px solid #59636f; padding: 6px 10px; }}
QTableView::item:selected, QTreeView::item:selected {{ background: rgba(27,111,224,60); color: #0b1e38; }}
QListWidget::item {{ color: #2a333e; }}
QLineEdit {{ background: {well}; border: 2px solid #7d8895; border-radius: 16px; color: #18202a; }}
QMenu {{ background: {metal}; border: 1px solid #4c5561; border-radius: 16px; }}
QMenu::item {{ color: #18202a; border-radius: 10px; }}
QMenu::item:selected {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #cde9ff, stop:0.5 #3d8ef0, stop:1 #9fd3ff); color: white; }}
QPushButton#Pill, QPushButton#MiniChip, QPushButton#SubTab, QPushButton#Seg, QPushButton#GhostPill, QPushButton#DbBadge {{
    background: {metal}; color: #18202a; border: 1px solid #4c5561; border-top-color: #ffffff; }}
QPushButton#Pill:checked, QPushButton#MiniChip:checked, QPushButton#SubTab:checked, QPushButton#Seg:checked, QPushButton#GhostPill:checked {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #cde9ff, stop:0.5 #3d8ef0, stop:0.52 #1665d1, stop:1 #8fcbff); color: white; border-color: #21497a; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: {metal}; border: 1px solid #59636f; border-radius: 4px; }}
"""


class _TubeHost(QWidget):
    def __init__(self):
        super().__init__()
        self.tube: QWidget | None = None

    def resizeEvent(self, e):
        if self.tube is not None:
            self.tube.setGeometry(4, 2, self.width() - 8, 46)
        super().resizeEvent(e)
