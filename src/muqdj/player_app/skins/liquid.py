"""Liquid Metal: molten chrome on a studio floor. Content sits on calm smoked glass so it stays
readable; the metal is saved for the things you touch and the things that move. Back, play and
skip are three mercury droplets fused by surface tension, the seek bar is a mercury thread that
ends in a droplet, the beat meter is a row of droplets that swell and run together on loud
passages, and the selected tab is a puddle of chrome. Everything metal is ray-shaded from a
distance field (true dome profiles, a studio environment with a softbox and rim light, and a
thin-film sheen at grazing angles) and cached as sprites, so nothing heavy happens per frame."""

from __future__ import annotations

from collections import OrderedDict

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen

from .. import theme
from .base import CoverColumn, Skin, box, colour_label
from .paint import qc, radial, rrect, shadow, vgrad

_CACHE: OrderedDict = OrderedDict()
_CAP = 220


def _cached(key, fn):
    img = _CACHE.get(key)
    if img is None:
        img = fn()
        _CACHE[key] = img
        if len(_CACHE) > _CAP:
            _CACHE.popitem(last=False)
    else:
        _CACHE.move_to_end(key)
    return img


def _sd_box(px, py, cx, cy, hw, hh, rad):
    rad = min(rad, hw, hh)
    qx = np.abs(px - cx) - hw + rad
    qy = np.abs(py - cy) - hh + rad
    return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - rad


def _smin(a, b, k):
    if k <= 0:
        return np.minimum(a, b)
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1 - h) + a * h - k * h * (1 - h)


def _shape(px, py, s):
    kind = s[0]
    if kind == "circle":
        _, cx, cy, r = s
        return np.hypot(px - cx, py - cy) - r, r
    if kind == "ring":
        _, x, y, w, h, rad, t = s
        d = np.abs(_sd_box(px, py, x + w / 2, y + h / 2, w / 2, h / 2, rad)) - t / 2
        return d, t / 2
    _, x, y, w, h, rad = s
    return _sd_box(px, py, x + w / 2, y + h / 2, w / 2, h / 2, rad), min(w, h) / 2


def _env(rx, ry, rz, dark, hz):
    up = np.clip(-ry, -1, 1)
    sky_hi = np.array([250, 252, 255], np.float32)
    sky_lo = np.array([198, 207, 220], np.float32)
    hor = np.array([30, 36, 46], np.float32) if dark else np.array([66, 74, 88], np.float32)
    ground = np.array([118, 128, 143], np.float32) if dark else np.array([168, 176, 189], np.float32)
    ground2 = np.array([66, 74, 86], np.float32) if dark else np.array([138, 146, 158], np.float32)
    knots = np.array([-1.0, -0.55 + hz * 0.5, -0.22 + hz, -0.08 + hz, 0.02 + hz, 0.22 + hz * 0.5, 0.6, 1.0],
                     np.float32)
    cols = np.stack([ground2, ground, ground * 0.92, hor, hor * 1.25, sky_lo, sky_hi, sky_hi])
    c = np.stack([np.interp(up, knots, cols[:, i]) for i in range(3)], -1)
    behind = (np.clip(-rz, 0, 1) * 0.85)[..., None]
    bg = np.array([20, 24, 31], np.float32) if dark else np.array([224, 229, 236], np.float32)
    c = c * (1 - behind) + bg * behind
    softbox = np.exp(-((up - 0.62) / 0.16) ** 2) * np.exp(-((rx + 0.28) / 0.22) ** 2)
    c += softbox[..., None] * 230
    strip = np.exp(-((rx - 0.82) / 0.07) ** 2) * np.clip(1 - np.abs(up) * 1.2, 0, 1)
    c += strip[..., None] * (190 if dark else 120)
    return c


def mercury(w: int, h: int, shapes, k: float = 12.0, z: float = 0.6, hz: float = -0.25, dark: bool = True,
            irid: float = 0.24, shadow_a: float = 0.42, ss: int = 2, neck: float | None = None,
            drop: float = 6.0, spread: float = 12.0) -> QImage:
    """Shade the smooth union of shapes as liquid chrome and return a premultiplied image of w x h."""
    w, h = max(1, int(w)), max(1, int(h))
    W, H = w * ss, h * ss
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    xs = (xs + 0.5) / ss
    ys = (ys + 0.5) / ss
    d_u = hgt = None
    for s in shapes:
        d, R = _shape(xs, ys, s)
        inside = np.clip(-d, 0, R)
        hi = np.sqrt(np.maximum(0, R * R - (R - inside) ** 2))
        d_u = d if d_u is None else _smin(d_u, d, k)
        hgt = hi if hgt is None else -_smin(-hgt, -hi, k * 0.8)
    nk = k * 0.9 if neck is None else neck
    ins = np.clip(-d_u, 0, nk)
    hn = np.sqrt(np.maximum(0, nk * nk - (nk - ins) ** 2))
    hgt = -_smin(-hgt, -hn, k * 0.6)
    hgt = np.where(d_u < 0, hgt, 0) * z
    gy, gx = np.gradient(hgt * ss)
    nz = 1.0 / np.sqrt(gx * gx + gy * gy + 1.0)
    nx, ny = -gx * nz, -gy * nz
    rx, ry, rz = 2 * nz * nx, 2 * nz * ny, 2 * nz * nz - 1
    col = _env(rx, ry, rz, dark, hz)
    f = np.clip(1 - nz, 0, 1)
    ph = f * 5.5
    film = np.stack([0.5 + 0.5 * np.cos(ph), 0.5 + 0.5 * np.cos(ph + 2.1), 0.5 + 0.5 * np.cos(ph + 4.2)], -1)
    amt = (irid * np.clip(f * 1.6, 0, 1))[..., None]
    col = col * (1 - amt) + (col.mean(-1, keepdims=True) * 0.6 + film * 140) * amt
    L = np.array([-0.4, -0.7, 0.6], np.float32)
    L /= np.linalg.norm(L)
    spec = np.clip(rx * L[0] + ry * L[1] + rz * L[2], 0, 1) ** 80
    col = np.clip(col + (spec * 255)[..., None], 0, 255)
    alpha = np.clip(0.5 - d_u * ss, 0, 1)
    off = max(1, int(round(drop * ss)))
    sds = np.empty_like(d_u)
    sds[off:] = d_u[:-off]
    sds[:off] = d_u[:1]
    shp = np.clip(1.0 - (sds + 1.0) / spread, 0, 1) ** 2 * shadow_a
    a = alpha + shp * (1 - alpha)
    out = np.empty((H, W, 4), np.float32)
    out[..., :3] = col * alpha[..., None]
    out[..., 3] = a * 255
    if ss > 1:
        out = out.reshape(h, ss, w, ss, 4).mean(axis=(1, 3))
    out = np.ascontiguousarray(np.clip(out, 0, 255).astype(np.uint8))
    return QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888_Premultiplied).copy()


class LiquidSkin(Skin):
    id = "liquid"
    nav = "top"
    top_height = 66
    minibar_height = 86
    seek_height = 28
    volume_size = (112, 28)
    cover_valign = "top"
    beat_height = 40
    show_vis = True

    def dark(self) -> bool:
        return self.t.mode == "dark"

    def pal(self) -> dict:
        if self.dark():
            return {"ink": "#eef2f7", "sub": "#a7b1be", "faint": "#7b8592", "acc": "#b3bfff",
                    "glass": (255, 255, 255, 13), "glass_hi": (255, 255, 255, 20), "edge": (255, 255, 255, 30),
                    "edge_lo": (0, 0, 0, 90), "shadow": (0, 0, 0, 150), "groove": (0, 0, 0, 120),
                    "groove_edge": (255, 255, 255, 34), "dot": (255, 255, 255, 30)}
        return {"ink": "#141920", "sub": "#4c5664", "faint": "#6d7886", "acc": "#4651c4",
                "glass": (255, 255, 255, 150), "glass_hi": (255, 255, 255, 205), "edge": (255, 255, 255, 235),
                "edge_lo": (30, 40, 60, 38), "shadow": (40, 50, 70, 46), "groove": (20, 30, 45, 40),
                "groove_edge": (255, 255, 255, 230), "dot": (30, 40, 60, 40)}

    def m(self, shapes, w, h, key, **kw):
        kw.setdefault("dark", self.dark())
        if not kw["dark"] and "shadow_a" in kw:
            kw["shadow_a"] *= 0.55
        return _cached(("m", key, int(w), int(h), kw["dark"]), lambda: mercury(w, h, shapes, **kw))

    def frame_ink(self, kind):
        pl = self.pal()
        return QColor(pl["ink"]), QColor(pl["sub"])

    def ink(self, on_frame: bool = True) -> QColor:
        return QColor(self.pal()["ink"])

    def paint_backdrop(self, p, r):
        w, h = r.width(), r.height()
        if self.dark():
            p.fillRect(r, vgrad(0, h, [(0, "#1b1f26"), (0.5, "#12151a"), (1, "#0a0c0f")]))
            p.fillRect(r, radial(QPointF(w * 0.32, -h * 0.25), w * 0.75, [(0, qc("#9fb0d6", 40)), (1, qc("#9fb0d6", 0))]))
            p.fillRect(r, radial(QPointF(w * 0.95, h * 1.05), w * 0.5, [(0, qc("#b3a0ff", 22)), (1, qc("#b3a0ff", 0))]))
        else:
            p.fillRect(r, vgrad(0, h, [(0, "#f7f8fb"), (0.55, "#eceff4"), (1, "#dde2e9")]))
            p.fillRect(r, radial(QPointF(w * 0.3, -h * 0.2), w * 0.8, [(0, qc("#ffffff", 230)), (1, qc("#ffffff", 0))]))
            p.fillRect(r, radial(QPointF(w * 0.95, h * 1.05), w * 0.5, [(0, qc("#c9c0ff", 60)), (1, qc("#c9c0ff", 0))]))

    def page_overlay(self, p, page):
        if self.ambient is None or not self.dark():
            return
        cw = getattr(page, "cover", None)
        if cw is None or not cw.isVisible():
            return
        c = QPointF(cw.mapTo(page, cw.rect().center()))
        col = QColor(self.ambient.pixelColor(2, 2))
        hh, s, v, _ = col.getHsv()
        col = QColor.fromHsv(max(0, hh), min(255, s + 30), max(110, v))
        rad = max(page.width(), page.height()) * 0.5
        p.fillRect(QRectF(page.rect()), radial(c, rad, [(0, qc(col, 46)), (0.6, qc(col, 10)), (1, qc(col, 0))]))

    def glass(self, p: QPainter, r: QRectF, rad: float, strong: bool = False):
        pl = self.pal()
        path = rrect(r, rad)
        shadow(p, r, rad, 18, 8, QColor(*pl["shadow"]))
        base = QColor(*pl["glass"])
        if strong:
            base.setAlpha(min(255, base.alpha() + (14 if self.dark() else 40)))
        top = QColor(*pl["glass_hi"])
        p.fillPath(path, vgrad(r.top(), r.bottom(), [(0, top), (0.35, base), (1, base)]))
        if self.dark():
            p.fillPath(path, QColor(12, 15, 20, 150))
            p.fillPath(path, vgrad(r.top(), r.bottom(), [(0, qc("#ffffff", 16)), (0.3, qc("#ffffff", 5)), (1, qc("#ffffff", 3))]))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(*pl["edge_lo"]), 1))
        p.drawPath(rrect(r.adjusted(-0.5, -0.5, 0.5, 0.5), rad + 0.5))
        p.setPen(QPen(QColor(*pl["edge"]), 1))
        p.drawPath(rrect(r.adjusted(0.5, 0.5, -0.5, -0.5), rad - 0.5))

    def frame_card(self, p, w, r):
        self.glass(p, r.adjusted(2, 2, -2, -4), 20)

    def frame_panel(self, p, w, r):
        self.glass(p, r.adjusted(1, 1, -1, -3), 24)

    frame_list = frame_panel

    def frame_nav_top(self, p, w, r):
        p.fillRect(QRectF(r.left(), r.bottom() - 1, r.width(), 1),
                   QColor(255, 255, 255, 14) if self.dark() else QColor(20, 30, 45, 22))

    def nav_button_size(self, b):
        fm = QFontMetrics(theme.body_font(13, QFont.DemiBold))
        return fm.horizontalAdvance(b.label) + 58, 44

    def pill_sprite(self, w: float, h: float) -> QImage:
        w, h = int(w), int(h)
        return self.m([("box", 3, 3, w - 6, h - 9, (h - 9) / 2)], w, h, ("pill",), k=4, z=0.2, hz=-0.3,
                      irid=0.3, shadow_a=0.35, drop=2, spread=4)

    def bead_sprite(self, d: float, on: bool = True) -> QImage:
        d = int(d)
        r = d / 2 - 4
        return self.m([("circle", d / 2, d / 2 - 1, r)], d, d, ("bead", on), k=4, z=0.55, hz=-0.25,
                      shadow_a=0.4, drop=2, spread=3.5)

    def nav_button(self, p, b):
        pl = self.pal()
        r = QRectF(b.rect()).adjusted(2, 6, -2, -4)
        f = theme.body_font(13, QFont.DemiBold)
        if b.isChecked():
            p.drawImage(QPointF(r.left(), r.top()), self.pill_sprite(r.width(), r.height() + 5))
            tr = QRectF(r.left(), r.top() + 3, r.width(), r.height() - 6)
            p.save()
            p.translate(0, 1)
            self.nav_content(p, b, tr, qc("#ffffff", 150), qc("#ffffff", 150), 16, f, align_left=False)
            p.restore()
            self.nav_content(p, b, tr, QColor("#0c1117"), QColor("#0c1117"), 16, f, align_left=False)
            return
        if b.hover:
            path = rrect(r.adjusted(3, 3, -3, -4), (r.height() - 7) / 2)
            p.fillPath(path, qc(pl["ink"], 18))
        col = QColor(pl["ink"]) if b.hover else qc(pl["ink"], 200)
        self.nav_content(p, b, r.adjusted(0, 0, 0, -1), col, col, 16, f, align_left=False)

    def style_nav(self, win):
        super().style_nav(win)
        pl = self.pal()
        win._top_brand.setFont(theme.title_font(19, QFont.ExtraBold))
        colour_label(win._top_brand, pl["ink"])
        win._top_logo.setPixmap(theme.icon_pixmap(win._brand_icon, pl["ink"], 26))
        win._top_lib_lbl.setFont(theme.body_font(12))
        colour_label(win._top_lib_lbl, pl["sub"])
        win._top_nav_layout.setContentsMargins(26, 0, 26, 0)

    def button(self, p, b):
        pl = self.pal()
        r = QRectF(b.rect())
        on, down, hover, en = b.isChecked(), b.isDown(), b.hover, b.isEnabled()
        dark_ink = QColor("#0c1117")
        if b.role in ("play", "skip"):
            c = r.center()
            rad = self._drop_radius(b)
            if hover or down:
                p.setPen(Qt.NoPen)
                p.setBrush(radial(QPointF(c.x(), c.y() - rad * 0.3), rad,
                                  [(0, qc("#ffffff", 70 if hover and not down else 0)), (1, qc("#ffffff", 0))]))
                p.drawEllipse(c, rad, rad)
                if down:
                    p.setBrush(QColor(0, 0, 0, 50))
                    p.drawEllipse(c, rad, rad)
            self.draw_icon(p, b, r, dark_ink, 0.38 if b.role == "play" else 0.42, emboss=qc("#ffffff", 140))
            return
        if b.text():
            rr = r.adjusted(1, 2, -1, -2)
            if on:
                p.drawImage(QPointF(rr.left() - 2, rr.top() - 2), self.pill_sprite(rr.width() + 4, rr.height() + 7))
                self.draw_icon(p, b, rr.adjusted(0, -1, 0, -1), dark_ink, 0.5, emboss=qc("#ffffff", 150))
                return
            path = rrect(rr, rr.height() / 2)
            p.fillPath(path, qc(pl["ink"], 26 if hover else 12))
            p.setPen(QPen(qc(pl["ink"], 60 if hover else 38), 1))
            p.drawPath(path)
            fg = QColor(pl["ink"]) if en else qc(pl["ink"], 90)
            self.draw_icon(p, b, rr, fg, 0.5)
            return
        c = r.center()
        rad = min(r.width(), r.height()) / 2 - 2
        if on:
            d = min(r.width(), r.height()) + 6
            p.drawImage(QPointF(c.x() - d / 2, c.y() - d / 2 + 1), self.bead_sprite(d))
            self.draw_icon(p, b, r, dark_ink, 0.44, emboss=qc("#ffffff", 150))
            return
        if hover or down:
            p.setPen(Qt.NoPen)
            p.setBrush(qc(pl["ink"], 34 if down else 20))
            p.drawEllipse(c, rad, rad)
        fg = qc(pl["ink"], 80) if not en else (QColor(pl["ink"]) if hover else QColor(pl["sub"]))
        self.draw_icon(p, b, r, fg, 0.5)

    def _drop_radius(self, b) -> float:
        base = min(b.width(), b.height()) / 2
        return base - (6 if b.role == "play" else 3)

    def transport_cluster(self, p: QPainter, host, kick: float = 0.0):
        from ..widgets import BlobButton

        drops = [b for b in host.findChildren(BlobButton) if b.role in ("play", "skip") and b.isVisible()]
        if not drops:
            return
        pts = []
        for b in drops:
            c = QPointF(b.mapTo(host, b.rect().center()))
            pts.append((c.x(), c.y(), self._drop_radius(b), b.role == "play"))
        x0 = min(x - r for x, _, r, _ in pts) - 20
        x1 = max(x + r for x, _, r, _ in pts) + 20
        y0 = min(y - r for _, y, r, _ in pts) - 16
        y1 = max(y + r for _, y, r, _ in pts) + 22
        kq = round(min(1.0, kick) * 5) / 5
        shapes = [("circle", x - x0, y - y0, r + (5 * kq if play else 0)) for x, y, r, play in pts]
        if len(pts) > 1:
            xs_ = [x - x0 for x, *_ in pts]
            cy_ = sum(y for _, y, *_ in pts) / len(pts) - y0
            th = max(6.0, min(r for *_, r, _ in pts) * 0.42)
            shapes.append(("box", min(xs_), cy_ - th / 2, max(xs_) - min(xs_), th, th / 2))
        key = ("cluster", tuple((round(x - x0), round(y - y0), round(r)) for x, y, r, _ in pts), kq)
        k = 16 if max(r for *_, r, _ in pts) > 24 else 11
        img = self.m(shapes, x1 - x0, y1 - y0, key, k=k, z=0.55, hz=-0.28, shadow_a=0.5, drop=5, spread=12)
        p.drawImage(QPointF(round(x0), round(y0)), img)

    def frame_console(self, p, w, r):
        rr = r.adjusted(24, 4, -24, -14)
        self.glass(p, rr, 30)
        self.transport_cluster(p, w, self.kick)

    def frame_minibar(self, p, w, r):
        rr = r.adjusted(16, 6, -16, -12)
        self.glass(p, rr, rr.height() / 2, strong=True)
        self.transport_cluster(p, w)

    def seek_geometry(self, s):
        return 14.0, s.width() - 28.0

    def _thread(self, p, s, thick: float, knob: float):
        pl = self.pal()
        pad, w = self.seek_geometry(s)
        cy = round(s.height() / 2) - 1
        groove = QRectF(pad - 2, cy - 2.5, w + 4, 5)
        p.fillPath(rrect(groove, 2.5), QColor(*pl["groove"]))
        p.setPen(QPen(QColor(*pl["groove_edge"]), 1))
        p.drawLine(QPointF(groove.left() + 3, groove.bottom() + 0.5), QPointF(groove.right() - 3, groove.bottom() + 0.5))
        kx = round(pad + s.fraction() * w)
        H = int(s.height()) + 12
        tail = 46
        th = thick
        tw = int(tail + knob + 12)
        prof = dict(k=9, z=0.7, hz=-0.25, shadow_a=0.4, drop=2, spread=6, neck=th * 0.8)
        thumb = self.m([("box", -30, H / 2 - th / 2, tail + 30, th, th / 2), ("circle", tail, H / 2, knob)], tw, H,
                       ("thumb", th, knob), **prof)
        capw = int(th + 6)
        cap = self.m([("box", 2, H / 2 - th / 2, capw + 20, th, th / 2)], capw, H, ("cap", th), **prof)
        top = cy - H / 2
        p.save()
        p.setClipRect(QRectF(pad - 2, top, max(0.0, kx - pad + knob + 14), H))
        p.drawImage(QPointF(pad - 4, top), cap)
        mid0 = pad - 4 + capw
        mid1 = kx - tail
        if mid1 > mid0:
            col = thumb.copy(4, 0, 1, H)
            p.drawImage(QRectF(mid0, top, mid1 - mid0, H), col)
        p.restore()
        p.save()
        p.setClipRect(QRectF(pad + th / 2, top, w + 40, H))
        p.drawImage(QPointF(kx - tail, top), thumb)
        p.restore()

    def seek(self, p, s):
        big = s.hovered or s.dragging
        self._thread(p, s, 7, 10.5 if big else 9)

    def volume(self, p, v):
        self._thread(p, v, 5, 8.5 if v.hovered else 7.5)

    def ring_params(self, side: float):
        if side >= 360:
            return 30.0, 14.0
        if side >= 240:
            return 24.0, 12.0
        return 18.0, 10.0

    def cover(self, p, img, box_):
        side = box_.width()
        rad, t = self.ring_params(side)
        m = 4.0
        outer = box_.adjusted(m, m, -m, -m - 6)
        line = outer.adjusted(t / 2, t / 2, -t / 2, -t / 2)
        art = line.adjusted(1, 1, -1, -1)
        clip = rrect(art, max(6.0, rad - t / 2))
        p.save()
        p.setClipPath(clip)
        p.drawImage(art, img)
        p.fillRect(art, vgrad(art.top(), art.bottom(), [(0, qc("#ffffff", 30)), (0.3, qc("#ffffff", 0)),
                                                        (1, qc("#000000", 30))]))
        p.restore()
        self._ring(p, outer, rad, t)

    def _ring(self, p: QPainter, outer: QRectF, rad: float, t: float):
        c = int(rad + t + 4)
        base = 2 * c + 24
        pad = 10
        S = base + pad * 2
        img = self.m([("ring", pad + t / 2, pad + t / 2, base - t, base - t, rad, t)], S, S, ("ring", rad, t),
                     k=4, z=0.75, hz=-0.22, irid=0.3, shadow_a=0.45, drop=4, spread=7, ss=2)
        src = [0, pad + c, S - pad - c, S]
        L, T = outer.left() - pad, outer.top() - pad
        R, B = outer.right() + pad, outer.bottom() + pad
        dst_x = [L, L + pad + c, R - pad - c, R]
        dst_y = [T, T + pad + c, B - pad - c, B]
        for i in range(3):
            for j in range(3):
                sr = QRectF(src[i], src[j], src[i + 1] - src[i], src[j + 1] - src[j])
                dr = QRectF(dst_x[i], dst_y[j], dst_x[i + 1] - dst_x[i], dst_y[j + 1] - dst_y[j])
                if dr.width() > 0 and dr.height() > 0 and not (i == 1 and j == 1):
                    p.drawImage(dr, img, sr)

    def cover_hint_inset(self, side):
        return self.ring_params(side)[1] + 12

    def beat(self, p, m):
        pl = self.pal()
        w, h = m.width(), m.height()
        if w < 80:
            return
        n = 8
        cy = h / 2 - 2
        mid = w / 2
        gap = 30.0
        pitch = (w / 2 - gap - 12) / n
        rmax = min(h / 2 - 7, pitch * 0.42)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(*pl["dot"]))
        for side, sign in ((0, -1), (1, 1)):
            for k in range(n):
                p.drawEllipse(QPointF(mid + sign * (gap + (k + 0.5) * pitch), cy), 2.2, 2.2)
        for side, sign in ((0, -1), (1, 1)):
            q = round(float(m.level[side]) * n * 2) / 2
            if q <= 0:
                continue
            hw = int(w / 2)
            shapes = []
            xs_ = []
            for k in range(n):
                on = max(0.0, min(1.0, q - k))
                if on <= 0:
                    continue
                x = gap + (k + 0.5) * pitch
                x = hw - x if sign < 0 else x
                xs_.append(x)
                shapes.append(("circle", x, h / 2, 3 + (rmax - 3) * on * (1 - 0.035 * k)))
            th = 3.0 + 3.0 * min(1.0, q / n)
            x_in = hw if sign < 0 else 0
            x_out = min(xs_) if sign < 0 else max(xs_)
            shapes.append(("box", min(x_in, x_out), h / 2 - th / 2, abs(x_out - x_in), th, th / 2))
            img = self.m(shapes, hw, h, ("beat", side, q, round(pitch, 1)), k=pitch * 0.3, z=0.5, hz=-0.3,
                         shadow_a=0.35, drop=2, spread=5)
            p.drawImage(QPointF(0 if sign < 0 else w - hw, cy - h / 2 + 2), img)
        pulse = round(max(self.kick, self.snare) * 5) / 5
        cr = 6 + 4 * pulse
        d = int(2 * cr + 16)
        img = self.m([("circle", d / 2, d / 2, cr)], d, d, ("core", pulse), k=4, z=0.6, hz=-0.25, shadow_a=0.35,
                     drop=2, spread=6)
        p.drawImage(QPointF(mid - d / 2, cy - d / 2 + 1), img)

    def style_now_playing(self, page, compact):
        pl = self.pal()
        page.title.setFont(theme.title_font(24 if compact else 34, QFont.ExtraBold))
        page.artist_btn.setFont(theme.body_font(16 if compact else 19, QFont.DemiBold))
        page.album_btn.setFont(theme.body_font(13 if compact else 14))
        for w_ in (page.specs_lbl, page.dj_match_lbl):
            w_.setFont(theme.display_font(9, 1.3))
        for w_ in (page.pos, page.dur):
            w_.setFont(theme.body_font(12, QFont.DemiBold))
        colour_label(page.title, pl["ink"])
        colour_label(page.artist_btn, pl["acc"])
        colour_label(page.album_btn, pl["sub"])
        colour_label(page.specs_lbl, pl["faint"])
        colour_label(page.dj_match_lbl, pl["acc"])
        colour_label(page.pos, pl["ink"])
        colour_label(page.dur, pl["sub"])

    def style_accent(self, page, c):
        colour_label(page.artist_btn, self.pal()["acc"])

    def vis_colours(self):
        return (QColor("#c9d2de"), QColor("#ffffff")) if self.dark() else (QColor("#6c7787"), QColor("#2a3340"))

    def layout_player(self, page, holder, compact):
        from ..widgets import SkinFrame

        outer = box("v", (0, 0, 0, 0), 0, holder)
        body = box("h", (40, 22, 40, 6) if not compact else (18, 12, 18, 4), 44 if not compact else 20)
        page.vis.setFixedHeight(70 if not compact else 52)
        body.addWidget(CoverColumn(page.cover, [page.vis], 8, 0.5), 0)
        right = box("v")
        right.addLayout(self.info_block(page))
        right.addSpacing(14 if not compact else 8)
        right.addWidget(page.beat)
        page.beat.show()
        right.addSpacing(12 if not compact else 6)
        panel = SkinFrame("panel")
        plo = box("v", (18, 16, 14, 10), 0, panel)
        plo.addWidget(page.deck, 1)
        right.addWidget(panel, 1)
        body.addLayout(right, 1)
        outer.addLayout(body, 1)
        console = SkinFrame("console")
        cl = box("v", (52, 16, 52, 22) if not compact else (36, 12, 36, 18), 6, console)
        cl.addLayout(self.seek_row(page, 14, 52))
        cl.addWidget(page.transport)
        page.transport.show()
        outer.addWidget(console)
        page.beat.pulse_targets = [page.transport.play, _Pulse(console, page.transport)]

    def layout_minibar(self, mb, holder, compact):
        lay = box("h", (30, 12, 32, 16), 12, holder)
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
        pl = self.pal()
        mb.title.setFont(theme.title_font(14, QFont.Bold))
        for w_ in (mb.pos, mb.dur):
            w_.setFont(theme.body_font(12, QFont.DemiBold))
        colour_label(mb.pos, pl["ink"])
        mb.thumb.setStyleSheet(f"QToolButton {{ border: 1px solid {'rgba(255,255,255,40)' if self.dark() else 'rgba(20,30,45,40)'};"
                               f" border-radius: 10px; background: transparent; }}"
                               f"QToolButton:hover {{ border-color: {pl['acc']}; }}")

    def extra_qss(self):
        pl = self.pal()
        d = self.dark()
        chrome = ("qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #fbfcfe, stop:0.4 #dfe5ec, stop:0.5 #9da8b6, "
                  "stop:0.6 #c8d0da, stop:1 #f3f5f8)")
        glass = "rgba(255,255,255,12)" if d else "rgba(255,255,255,165)"
        well = "rgba(9,11,15,150)" if d else "rgba(255,255,255,190)"
        line = "rgba(255,255,255,30)" if d else "rgba(20,30,45,34)"
        hover = "rgba(255,255,255,16)" if d else "rgba(20,30,45,12)"
        sel = "rgba(179,191,255,46)" if d else "rgba(70,81,196,34)"
        return f"""
#Title {{ font-family: "Exo 2"; font-weight: 800; color: {pl['ink']}; }}
#Sub {{ color: {pl['sub']}; }}
#Faint, #Crumb {{ color: {pl['faint']}; }}
#Section {{ color: {pl['acc']}; font-family: "Michroma"; font-size: 9px; letter-spacing: 1.4px; }}
#Glass, #Popover, #WelcomeCard, #InspectorCard, #Drop {{ background: {glass}; border: 1px solid {line}; border-radius: 22px; }}
QTableView, QTreeView, QListView {{ background: {well}; alternate-background-color: {hover}; border: 1px solid {line};
    border-radius: 18px; color: {pl['ink']}; }}
QHeaderView::section {{ background: transparent; color: {pl['sub']}; border: none; border-bottom: 1px solid {line};
    font-family: "Michroma"; font-size: 8px; letter-spacing: 1px; padding: 7px 10px; }}
QTableView::item:selected, QTreeView::item:selected, QListView::item:selected {{ background: {sel}; color: {pl['ink']}; }}
QTableView::item:hover, QTreeView::item:hover, QListView::item:hover {{ background: {hover}; }}
QLineEdit {{ background: {well}; border: 1px solid {line}; border-radius: 15px; color: {pl['ink']}; padding: 5px 12px; }}
QLineEdit:focus {{ border-color: {pl['acc']}; }}
QMenu {{ background: {'#1a1e25' if d else '#f7f8fb'}; border: 1px solid {line}; border-radius: 14px; padding: 6px; }}
QMenu::item {{ color: {pl['ink']}; border-radius: 9px; padding: 6px 18px; }}
QMenu::item:selected {{ background: {chrome}; color: #0c1117; }}
QPushButton#Pill, QPushButton#MiniChip, QPushButton#SubTab, QPushButton#Seg, QPushButton#GhostPill, QPushButton#DbBadge {{
    background: {glass}; color: {pl['ink']}; border: 1px solid {line}; }}
QPushButton#Pill:hover, QPushButton#MiniChip:hover, QPushButton#SubTab:hover, QPushButton#Seg:hover, QPushButton#GhostPill:hover {{
    background: {hover}; border-color: {pl['sub']}; }}
QPushButton#Pill:checked, QPushButton#MiniChip:checked, QPushButton#SubTab:checked, QPushButton#Seg:checked,
QPushButton#GhostPill:checked, QPushButton#PillAqua {{ background: {chrome}; color: #0c1117; border: 1px solid {'#05070a' if d else '#7d8796'};
    border-top-color: #ffffff; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: {chrome}; border-radius: 4px; }}
"""


class _Pulse:
    """Repaints only the mercury transport inside the console when the beat meter pulses."""

    def __init__(self, host, transport):
        self.host = host
        self.transport = transport

    def update(self):
        tr = self.transport.play
        if not tr.isVisible():
            return
        c = tr.mapTo(self.host, tr.rect().center())
        r = max(tr.width(), tr.height())
        self.host.update(c.x() - r - 70, c.y() - r, 2 * r + 140, 2 * r + 30)
