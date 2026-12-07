"""Shared QPainter helpers the skins build their materials from."""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient)


def qc(c, alpha: int | None = None) -> QColor:
    out = QColor(c)
    if alpha is not None:
        out.setAlpha(max(0, min(255, int(alpha))))
    return out


def rrect(r: QRectF, rad: float) -> QPainterPath:
    path = QPainterPath()
    rad = max(0.0, min(rad, r.width() / 2.0, r.height() / 2.0))
    path.addRoundedRect(r, rad, rad)
    return path


def ellipse(c: QPointF, rx: float, ry: float | None = None) -> QPainterPath:
    path = QPainterPath()
    path.addEllipse(c, rx, rx if ry is None else ry)
    return path


def chamfer(r: QRectF, cut: float) -> QPainterPath:
    path = QPainterPath()
    path.moveTo(r.left() + cut, r.top())
    path.lineTo(r.right() - cut, r.top())
    path.lineTo(r.right(), r.top() + cut)
    path.lineTo(r.right(), r.bottom() - cut)
    path.lineTo(r.right() - cut, r.bottom())
    path.lineTo(r.left() + cut, r.bottom())
    path.lineTo(r.left(), r.bottom() - cut)
    path.lineTo(r.left(), r.top() + cut)
    path.closeSubpath()
    return path


def vgrad(top: float, bottom: float, stops) -> QLinearGradient:
    g = QLinearGradient(0, top, 0, bottom)
    for pos, c in stops:
        g.setColorAt(pos, qc(c) if not isinstance(c, QColor) else c)
    return g


def hgrad(left: float, right: float, stops) -> QLinearGradient:
    g = QLinearGradient(left, 0, right, 0)
    for pos, c in stops:
        g.setColorAt(pos, qc(c) if not isinstance(c, QColor) else c)
    return g


def radial(c: QPointF, rad: float, stops, focal: QPointF | None = None) -> QRadialGradient:
    g = QRadialGradient(c, max(0.5, rad), focal or c)
    for pos, col in stops:
        g.setColorAt(pos, qc(col) if not isinstance(col, QColor) else col)
    return g


@lru_cache(maxsize=256)
def _shadow_image(w: int, h: int, rad: int, blur: int, rgba: int, round_: bool) -> QImage:
    pad = blur * 2
    scale = 0.25 if blur >= 6 else 0.5
    W, H = w + pad * 2, h + pad * 2
    small = QImage(max(1, int(W * scale)), max(1, int(H * scale)), QImage.Format_ARGB32_Premultiplied)
    small.fill(Qt.transparent)
    p = QPainter(small)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(scale, scale)
    p.setPen(Qt.NoPen)
    col = QColor.fromRgba(rgba)
    p.setBrush(col)
    r = QRectF(pad, pad, w, h)
    if round_:
        p.drawEllipse(r)
    else:
        p.drawRoundedRect(r, rad, rad)
    p.end()
    img = small
    for _ in range(2):
        img = img.scaled(max(1, img.width() // 2), max(1, img.height() // 2), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        img = img.scaled(small.width(), small.height(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return img.scaled(W, H, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def shadow(p: QPainter, r: QRectF, rad: float, blur: float = 10, dy: float = 4, colour=QColor(0, 0, 0, 90),
           round_: bool = False):
    if r.width() < 2 or r.height() < 2:
        return
    b = max(1, int(blur))
    img = _shadow_image(int(r.width()), int(r.height()), int(rad), b, qc(colour).rgba(), round_)
    p.drawImage(QPointF(r.left() - b * 2, r.top() - b * 2 + dy), img)


def inner_shadow(p: QPainter, path: QPainterPath, depth: float = 6, colour=QColor(0, 0, 0, 110), dy: float = 2.0):
    p.save()
    p.setClipPath(path, Qt.IntersectClip)
    p.setBrush(Qt.NoBrush)
    steps = max(2, int(depth))
    base = qc(colour)
    for i in range(steps):
        a = base.alpha() * (1 - i / steps) ** 2
        p.setPen(QPen(qc(base, a), (steps - i) * 2.0))
        p.drawPath(path.translated(0, dy * (1 - i / steps)))
    p.restore()


def gloss(p: QPainter, r: QRectF, rad: float, alpha: int = 170, height: float = 0.48, inset: float = 1.5):
    gr = QRectF(r.left() + inset, r.top() + inset, r.width() - inset * 2, r.height() * height)
    if gr.width() <= 1 or gr.height() <= 1:
        return
    path = rrect(gr, min(rad, gr.height()) if rad > 0 else 0)
    p.fillPath(path, vgrad(gr.top(), gr.bottom(), [(0, qc("#ffffff", alpha)), (1, qc("#ffffff", int(alpha * 0.12)))]))


CHROME = [(0.0, "#fbfcfd"), (0.22, "#e3e8ee"), (0.47, "#a9b3bf"), (0.5, "#7b8693"), (0.56, "#8d98a5"),
          (0.78, "#cfd6de"), (1.0, "#f4f7fa")]
SATIN = [(0.0, "#f6f8fa"), (0.35, "#dfe4ea"), (0.65, "#c5cdd6"), (1.0, "#e9edf1")]


def chrome_fill(p: QPainter, path: QPainterPath, r: QRectF, stops=CHROME, rim="#5d6672", rim_w: float = 1.2,
                hilite: int = 210):
    p.fillPath(path, vgrad(r.top(), r.bottom(), stops))
    p.save()
    p.setClipPath(path, Qt.IntersectClip)
    side = hgrad(r.left(), r.right(), [(0, qc("#000000", 38)), (0.12, qc("#000000", 0)), (0.88, qc("#000000", 0)),
                                       (1, qc("#000000", 38))])
    p.fillRect(r, side)
    p.restore()
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(qc(rim), rim_w))
    p.drawPath(path)
    p.save()
    p.setClipPath(path, Qt.IntersectClip)
    p.setPen(QPen(qc("#ffffff", hilite), 1.4))
    p.drawPath(path.translated(0, 1.3))
    p.restore()


@lru_cache(maxsize=8)
def brushed_tile(w: int, h: int, seed: int, strength: float = 1.0) -> QImage:
    rng = np.random.default_rng(seed)
    base = rng.normal(0.0, 1.0, (h, w)).astype(np.float32)
    k = 40
    ext = np.concatenate([base, base[:, :k]], axis=1)
    cs = np.cumsum(ext, axis=1)
    sm = (cs[:, k:k + w] - cs[:, :w]) / math.sqrt(k)
    sm = sm * 0.8 + rng.normal(0.0, 1.0, (h, 1)).astype(np.float32) * 0.6
    sm = np.clip(sm / 2.2, -1.0, 1.0)
    img = np.zeros((h, w, 4), np.uint8)
    img[..., 0:3] = np.where(sm[..., None] > 0, 255, 0)
    img[..., 3] = (np.abs(sm) * 30 * strength).astype(np.uint8)
    out = QImage(img.data, w, h, w * 4, QImage.Format_RGBA8888).copy()
    return out.convertToFormat(QImage.Format_ARGB32_Premultiplied)


@lru_cache(maxsize=8)
def noise_tile(w: int, h: int, seed: int, alpha: int = 14) -> QImage:
    rng = np.random.default_rng(seed)
    v = rng.random((h, w)).astype(np.float32)
    img = np.zeros((h, w, 4), np.uint8)
    img[..., 0:3] = np.where(v[..., None] > 0.5, 255, 0)
    img[..., 3] = (np.abs(v - 0.5) * 2 * alpha).astype(np.uint8)
    out = QImage(img.data, w, h, w * 4, QImage.Format_RGBA8888).copy()
    return out.convertToFormat(QImage.Format_ARGB32_Premultiplied)


def blur_image(img: QImage, factor: int = 10) -> QImage:
    if img.isNull():
        return img
    w, h = img.width(), img.height()
    small = img.scaled(max(1, w // factor), max(1, h // factor), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    mid = small.scaled(max(1, w // max(2, factor // 3)), max(1, h // max(2, factor // 3)), Qt.IgnoreAspectRatio,
                       Qt.SmoothTransformation)
    return mid.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def heart_path(c: QPointF, s: float) -> QPainterPath:
    x, y = c.x(), c.y()
    path = QPainterPath()
    path.moveTo(x, y + s * 0.42)
    path.cubicTo(x - s * 0.95, y - s * 0.18, x - s * 0.52, y - s * 0.86, x, y - s * 0.36)
    path.cubicTo(x + s * 0.52, y - s * 0.86, x + s * 0.95, y - s * 0.18, x, y + s * 0.42)
    path.closeSubpath()
    return path


def strawberry_path(c: QPointF, s: float) -> QPainterPath:
    x, y = c.x(), c.y()
    path = QPainterPath()
    path.moveTo(x, y + s * 0.62)
    path.cubicTo(x - s * 0.42, y + s * 0.5, x - s * 0.66, y + s * 0.02, x - s * 0.6, y - s * 0.26)
    path.cubicTo(x - s * 0.55, y - s * 0.52, x - s * 0.22, y - s * 0.56, x, y - s * 0.46)
    path.cubicTo(x + s * 0.22, y - s * 0.56, x + s * 0.55, y - s * 0.52, x + s * 0.6, y - s * 0.26)
    path.cubicTo(x + s * 0.66, y + s * 0.02, x + s * 0.42, y + s * 0.5, x, y + s * 0.62)
    path.closeSubpath()
    return path


def leaf_crown(c: QPointF, s: float) -> QPainterPath:
    x, y = c.x(), c.y() - s * 0.46
    path = QPainterPath()
    n = 5
    path.moveTo(x - s * 0.42, y + s * 0.04)
    for i in range(n):
        a0 = math.pi * (i / (n - 1))
        tipx = x - math.cos(a0) * s * 0.46
        tipy = y - math.sin(a0) * s * 0.2 + s * 0.12 * (1 if i in (0, n - 1) else 0)
        nx = x - math.cos(math.pi * ((i + 0.5) / (n - 1))) * s * 0.2
        path.quadTo(QPointF(tipx, tipy - s * 0.04), QPointF(nx, y + s * 0.06))
    path.closeSubpath()
    return path


def star4(c: QPointF, s: float) -> QPainterPath:
    x, y = c.x(), c.y()
    path = QPainterPath()
    path.moveTo(x, y - s)
    path.quadTo(x, y, x + s, y)
    path.quadTo(x, y, x, y + s)
    path.quadTo(x, y, x - s, y)
    path.quadTo(x, y, x, y - s)
    path.closeSubpath()
    return path


def star5(c: QPointF, s: float, inner: float = 0.45) -> QPainterPath:
    path = QPainterPath()
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rad = s if i % 2 == 0 else s * inner
        pt = QPointF(c.x() + math.cos(a) * rad, c.y() + math.sin(a) * rad)
        if i == 0:
            path.moveTo(pt)
        else:
            path.lineTo(pt)
    path.closeSubpath()
    return path


def bubble(p: QPainter, c: QPointF, rad: float, alpha: float = 1.0, tint="#7fe0ff"):
    a = max(0.0, min(1.0, alpha))
    t = qc(tint)
    body = radial(QPointF(c.x(), c.y() + rad * 0.15), rad, [
        (0.0, qc(t, 10 * a)), (0.7, qc(t, 40 * a)), (0.92, qc(t, 120 * a)), (1.0, qc("#ffffff", 170 * a))])
    p.setPen(Qt.NoPen)
    p.setBrush(body)
    p.drawEllipse(c, rad, rad)
    hl = QRectF(c.x() - rad * 0.62, c.y() - rad * 0.8, rad * 0.95, rad * 0.62)
    p.setBrush(vgrad(hl.top(), hl.bottom(), [(0, qc("#ffffff", 235 * a)), (1, qc("#ffffff", 0))]))
    p.drawEllipse(hl)
    p.setBrush(radial(QPointF(c.x() + rad * 0.42, c.y() + rad * 0.48), rad * 0.38,
                      [(0, qc("#ffffff", 150 * a)), (1, qc("#ffffff", 0))]))
    p.drawEllipse(QPointF(c.x() + rad * 0.42, c.y() + rad * 0.48), rad * 0.3, rad * 0.22)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(qc("#ffffff", 150 * a), max(0.8, rad * 0.03)))
    p.drawEllipse(c, rad, rad)


def orb(p: QPainter, c: QPointF, rad: float, base: str, glow: bool = False, pressed: bool = False):
    col = qc(base)
    if glow:
        p.setPen(Qt.NoPen)
        p.setBrush(radial(c, rad * 1.5, [(0.6, qc(col, 120)), (1, qc(col, 0))]))
        p.drawEllipse(c, rad * 1.5, rad * 1.5)
    dark = col.darker(170 if not pressed else 200)
    mid = col
    light = col.lighter(150)
    p.setPen(Qt.NoPen)
    p.setBrush(radial(QPointF(c.x(), c.y() + rad * 0.55), rad * 1.25,
                      [(0, light), (0.45, mid), (1, dark)]))
    p.drawEllipse(c, rad, rad)
    if not pressed:
        hl = QRectF(c.x() - rad * 0.72, c.y() - rad * 0.92, rad * 1.44, rad * 0.95)
        p.setBrush(vgrad(hl.top(), hl.bottom(), [(0, qc("#ffffff", 235)), (1, qc("#ffffff", 18))]))
        p.drawEllipse(hl)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(qc(dark.darker(130), 200), 1.0))
    p.drawEllipse(c, rad, rad)


def text_emboss(p: QPainter, r: QRectF, flags, text: str, colour, light=QColor(255, 255, 255, 190), dy: float = 1.0):
    p.setPen(qc(light) if not isinstance(light, QColor) else light)
    p.drawText(r.translated(0, dy), flags, text)
    p.setPen(qc(colour) if not isinstance(colour, QColor) else colour)
    p.drawText(r, flags, text)


def pixmap_cache_key(w, h, dpr, *extra):
    return (int(w), int(h), round(float(dpr), 2)) + tuple(extra)


def make_pixmap(w: int, h: int, dpr: float) -> QPixmap:
    px = QPixmap(max(1, int(w * dpr)), max(1, int(h * dpr)))
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.transparent)
    return px
