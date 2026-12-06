"""Hand-painted widgets. Stylesheets can't do chrome blobs, spectrum bars or
beat meters, so these draw themselves with QPainter."""

from __future__ import annotations

import bisect
import hashlib

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QRadialGradient, QTransform)
from PySide6.QtWidgets import QAbstractButton, QAbstractScrollArea, QLabel, QSizePolicy, QSlider, QStyle, QWidget

from . import theme


class BlobButton(QAbstractButton):
    """A liquid-metal button: round, or a pill when given text."""

    def __init__(self, icon_name: str, size: int = 44, text: str = "", checkable: bool = False, tip: str = ""):
        super().__init__()
        self.icon_name = icon_name
        self.d = size
        self.setText(text)
        self.setCheckable(checkable)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tip)
        self.hover = False
        self.label_font = theme.display_font(max(8, int((size - 4) * 0.24)), 1.0)
        w = size if not text else size + QFontMetrics(self.label_font).horizontalAdvance(text) + 18
        self.setFixedSize(QSize(int(w), size))

    def set_icon(self, name: str):
        self.icon_name = name
        self.update()

    def enterEvent(self, e):
        self.hover = True
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        rad = r.height() / 2
        on = self.isChecked()
        down = self.isDown()

        shadow = QPainterPath()
        shadow.addRoundedRect(r.translated(0, 1.5), rad, rad)
        p.fillPath(shadow, QColor(0, 0, 0, 120))

        body = QPainterPath()
        body.addRoundedRect(r, rad, rad)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        if on:
            stops = ["#b8f3ff", "#3cc3f2", "#0a7fb8", "#2fb9ee"]
        elif down:
            stops = ["#2a313b", "#1e242c", "#161b21", "#20262f"]
        elif self.hover:
            stops = ["#8b97a6", "#4b5563", "#2b323c", "#3d4652"]
        else:
            stops = ["#727e8d", "#3b444f", "#232931", "#323a45"]
        for pos, c in zip((0, 0.48, 0.52, 1), stops):
            g.setColorAt(pos, QColor(c))
        p.fillPath(body, g)
        p.setPen(QPen(QColor("#e8f9ff" if on else "#9aa6b5"), 1))
        p.drawPath(body)

        inner = r.adjusted(3, 3, -3, -3)
        ring = QPainterPath()
        ring.addRoundedRect(inner, inner.height() / 2, inner.height() / 2)
        p.setPen(QPen(QColor(0, 0, 0, 90), 1))
        p.drawPath(ring)

        gloss = QPainterPath()
        gr = QRectF(r.left() + rad * 0.35, r.top() + 2, r.width() - rad * 0.7, r.height() * 0.42)
        gloss.addRoundedRect(gr, gr.height() / 2, gr.height() / 2)
        gg = QLinearGradient(gr.topLeft(), gr.bottomLeft())
        gg.setColorAt(0, QColor(255, 255, 255, 150 if not down else 40))
        gg.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillPath(gloss, gg)

        if on:
            glow = QRadialGradient(r.center(), r.width() * 0.7)
            glow.setColorAt(0, QColor(79, 216, 255, 60))
            glow.setColorAt(1, QColor(79, 216, 255, 0))
            p.fillPath(body, glow)

        fg = "#03202c" if on else "#e9f2fa"
        isz = int(r.height() * 0.46)
        pm = theme.icon_pixmap(self.icon_name, fg, isz, self.devicePixelRatioF())
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.text():
            x = round(r.left() + rad * 0.7)
            p.drawPixmap(QPointF(x, round(r.center().y() - isz / 2)), pm)
            p.setFont(self.label_font)
            p.setPen(QColor(fg))
            p.drawText(QRectF(x + isz + 6, r.top(), r.width(), r.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        else:
            p.drawPixmap(QPointF(round(r.center().x() - isz / 2), round(r.center().y() - isz / 2)), pm)


def glow_text(p: QPainter, rect: QRectF, flags, text: str, colour: QColor, glow: int = 70):
    g = QColor(colour)
    g.setAlpha(glow)
    p.setPen(g)
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        p.drawText(rect.translated(dx, dy), flags, text)
    p.setPen(colour)
    p.drawText(rect, flags, text)


def accent_of(img: QImage | None) -> QColor:
    """The cover's most vivid colour, brightened so it reads on a dark background."""
    if img is None or img.isNull():
        return QColor(theme.AQUA)
    small = img.convertToFormat(QImage.Format_RGB32).scaled(32, 32, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    arr = np.frombuffer(small.constBits(), np.uint8, count=32 * 32 * 4).reshape(32, 32, 4)[..., :3][..., ::-1]
    rgb = arr.reshape(-1, 3).astype(np.float32) / 255
    mx, mn = rgb.max(1), rgb.min(1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
    score = sat * np.sqrt(mx)
    if score.max() < 0.12:
        return QColor(theme.AQUA)
    pick = rgb[score >= np.quantile(score, 0.85)].mean(0)
    c = QColor.fromRgbF(*pick)
    h, s_, v, _ = c.getHsv()
    return QColor.fromHsv(max(h, 0), max(150, min(255, s_)), max(225, v))


def shade(c: QColor, alpha: int) -> QColor:
    out = QColor(c)
    out.setAlpha(alpha)
    return out


class Visualizer(QWidget):
    """The spectrum, drawn from frames computed ahead of time. Two styles:

    * ``bars``: rounded bars with a mirror reflection.
    * ``line``: a smooth glowing curve. Each frame the old picture fades and
      drifts up a pixel before the new curve is drawn on top, so the line
      leaves a trail of glow behind it. The line is painted on a see-through
      layer bigger than this widget (``BLEED``), so the glow can spill out and
      fade into the page instead of stopping at a hard edge.

    Click to switch styles.
    """

    STYLES = ("bars", "line")
    BLEED = (60, 110, 60, 36)
    style_changed = Signal(str)

    def __init__(self, position_fn):
        super().__init__()
        self.position_fn = position_fn
        self.frames: np.ndarray | None = None
        self.fps = 30
        self.playing = False
        self.accent = QColor(theme.AQUA)
        self.style = "bars"
        self.levels = np.zeros(24, np.float32)
        self.trail: QImage | None = None
        self.mask: QImage | None = None
        self.overlay = _GlowLayer(self)
        self.setMinimumHeight(90)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click to switch between bars and a glowing line")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)

    def set_frames(self, frames: np.ndarray | None):
        self.frames = frames

    def set_style(self, style: str):
        self.style = style if style in self.STYLES else "bars"
        self.trail = None
        self.overlay.setVisible(self.style == "line" and self.isVisible())
        self.update()

    def place_overlay(self):
        """Keep the glow layer lined up with this widget, plus the bleed margin, in our parent."""
        host = self.parentWidget()
        if host is None:
            return
        if self.overlay.parentWidget() is not host:
            self.overlay.setParent(host)
        l, t, r, b = self.BLEED
        top_left = self.mapTo(host, QPoint(0, 0))
        geo = QRect(top_left.x() - l, top_left.y() - t, self.width() + l + r, self.height() + t + b)
        if geo != self.overlay.geometry():
            self.overlay.setGeometry(geo)
            self.trail = self.mask = None
        self.overlay.raise_()
        self.overlay.setVisible(self.style == "line" and self.isVisible())

    def showEvent(self, e):
        super().showEvent(e)
        self.place_overlay()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.overlay.hide()

    def moveEvent(self, e):
        super().moveEvent(e)
        self.place_overlay()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.set_style(self.STYLES[(self.STYLES.index(self.style) + 1) % len(self.STYLES)])
            self.style_changed.emit(self.style)

    def resizeEvent(self, e):
        self.trail = None
        super().resizeEvent(e)
        self.place_overlay()

    def current_frame(self) -> int:
        if not self.playing or self.frames is None or not len(self.frames):
            return -1
        i = int(self.position_fn() / 1000 * self.fps)
        return i if 0 <= i < len(self.frames) else -1

    def _tick(self):
        if not self.isVisible():
            return
        i = self.current_frame()
        target = self.frames[i] if i >= 0 else np.zeros_like(self.levels)
        self.levels = np.maximum(target, self.levels - 0.05)
        if self.style == "line":
            self._advance_trail()
            self.overlay.update()
        else:
            self.update()

    def _curve(self, r: QRectF) -> QPainterPath:
        n = len(self.levels)
        base, tall = r.bottom() - 4, r.height() - 12
        pts = [QPointF(r.left() + r.width() * k / (n - 1), base - float(self.levels[k]) * tall) for k in range(n)]
        path = QPainterPath(pts[0])
        for k in range(n - 1):
            p0, p1, p2 = pts[max(0, k - 1)], pts[k], pts[k + 1]
            p3 = pts[min(n - 1, k + 2)]
            c1 = p1 + (p2 - p0) / 6
            c2 = p2 - (p3 - p1) / 6
            path.cubicTo(c1, c2, p2)
        return path

    def _core(self) -> QRectF:
        """Where the curve lives inside the glow layer: exactly this widget's own box."""
        l, t, _, _ = self.BLEED
        return QRectF(l + 2, t + 2, self.width() - 4, self.height() - 4)

    def _edge_pen(self, r: QRectF, colour: QColor, width: float) -> QPen:
        """A pen whose colour fades out towards both ends of the line."""
        g = QLinearGradient(r.left(), 0, r.right(), 0)
        g.setColorAt(0, shade(colour, 0))
        g.setColorAt(0.1, colour)
        g.setColorAt(0.9, colour)
        g.setColorAt(1, shade(colour, 0))
        return QPen(QBrush(g), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)

    def _fade_mask(self, size: QSize, ratio: float) -> QImage:
        """Alpha mask for the trail: solid in the middle, falling to nothing at the layer's edges."""
        w, h = size.width() / ratio, size.height() / ratio
        l, t, r, b = self.BLEED
        mask = QImage(size, QImage.Format_ARGB32_Premultiplied)
        mask.setDevicePixelRatio(ratio)
        mask.fill(Qt.transparent)
        p = QPainter(mask)
        gx = QLinearGradient(0, 0, w, 0)
        gx.setColorAt(0, QColor(0, 0, 0, 0))
        gx.setColorAt(l * 1.4 / w, QColor(0, 0, 0, 255))
        gx.setColorAt(1 - r * 1.4 / w, QColor(0, 0, 0, 255))
        gx.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), gx)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        gy = QLinearGradient(0, 0, 0, h)
        gy.setColorAt(0, QColor(0, 0, 0, 0))
        gy.setColorAt(t * 1.1 / h, QColor(0, 0, 0, 255))
        gy.setColorAt(1 - b * 0.6 / h, QColor(0, 0, 0, 255))
        gy.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), gy)
        p.end()
        return mask

    def _advance_trail(self):
        layer = self.overlay
        ratio = layer.devicePixelRatioF()
        size = layer.size() * ratio
        if size.isEmpty():
            return
        if self.mask is None or self.mask.size() != size:
            self.mask = self._fade_mask(size, ratio)
        old = self.trail
        img = QImage(size, QImage.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(ratio)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        if old is not None and old.size() == img.size():
            p.setOpacity(0.9)
            p.drawImage(QPointF(0, -1.0), old)
            p.setOpacity(1.0)
        core = self._core()
        path = self._curve(core)
        p.setPen(self._edge_pen(core, shade(self.accent, 60), 7))
        p.drawPath(path)
        p.setPen(self._edge_pen(core, shade(self.accent, 170), 2))
        p.drawPath(path)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.drawImage(QPointF(0, 0), self.mask)
        p.end()
        self.trail = img

    def paintEvent(self, _):
        if self.style == "line":
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self._paint_bars(p, QRectF(self.rect()).adjusted(2, 2, -2, -2))

    def paint_line(self, p: QPainter):
        p.setRenderHint(QPainter.Antialiasing)
        if self.trail is not None:
            p.drawImage(QPointF(0, 0), self.trail)
        r = self._core()
        path = self._curve(r)
        p.setPen(self._edge_pen(r, shade(self.accent, 80), 12))
        p.drawPath(path)
        p.setPen(self._edge_pen(r, self.accent.lighter(135), 2.6))
        p.drawPath(path)
        p.setPen(self._edge_pen(r, QColor(255, 255, 255, 170), 1))
        p.drawPath(path)

    def _paint_bars(self, p: QPainter, r: QRectF):
        base = r.top() + r.height() * 0.74
        tall = base - r.top()
        n = len(self.levels)
        bw = r.width() / n
        top_c = self.accent.lighter(150)
        p.setPen(Qt.NoPen)
        for i in range(n):
            x = r.left() + i * bw + bw * 0.16
            w = bw * 0.68
            h = max(2.0, float(self.levels[i]) * tall)
            g = QLinearGradient(0, base - tall, 0, base)
            g.setColorAt(0, top_c)
            g.setColorAt(1, shade(self.accent, 235))
            p.setBrush(g)
            p.drawRoundedRect(QRectF(x, base - h, w, h), w * 0.35, w * 0.35)
            rh = h * 0.42
            rg = QLinearGradient(0, base + 2, 0, base + 2 + rh)
            rg.setColorAt(0, shade(self.accent, 70))
            rg.setColorAt(1, shade(self.accent, 0))
            p.setBrush(rg)
            p.drawRoundedRect(QRectF(x, base + 2, w, rh), w * 0.35, w * 0.35)
        p.setPen(QPen(shade(self.accent, 60), 1))
        p.drawLine(QPointF(r.left(), base + 1), QPointF(r.right(), base + 1))


class _GlowLayer(QWidget):
    """See-through layer the line visualizer paints on, so its glow can spill past its own box."""

    def __init__(self, vis: "Visualizer"):
        super().__init__()
        self.vis = vis
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.hide()

    def paintEvent(self, _):
        p = QPainter(self)
        self.vis.paint_line(p)


class BeatMeter(QWidget):
    """Kick on the left, snare on the right: a few pills either side of the
    centre that grow taller towards the edges and light up outward on hits.

    Each side reacts to how much louder this moment is than the last half
    second, so it spikes on the beat instead of sitting at the volume level.
    """

    NODES = 7

    def __init__(self, vis: Visualizer):
        super().__init__()
        self.vis = vis
        self.level = np.zeros(2, np.float32)
        self.setFixedHeight(40)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)

    def _band(self, i: int, lo: int, hi: int, ratio: float, gain: float) -> float:
        f = self.vis.frames
        now = float(f[i, lo:hi].mean())
        past = f[max(0, i - 15):max(1, i), lo:hi]
        avg = float(past.mean()) if len(past) else now
        return min(1.0, max(0.0, 0.22 * now + gain * max(0.0, now - avg * ratio)))

    def _tick(self):
        if not self.isVisible():
            return
        i = self.vis.current_frame()
        if i >= 0:
            target = np.array([self._band(i, 0, 3, 1.08, 1.7), self._band(i, 4, 10, 1.0, 5.0)], np.float32)
        else:
            target = np.zeros(2, np.float32)
        self.level = np.maximum(target, self.level - 0.07)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        mid, cy = r.center().x(), r.center().y()
        n = self.NODES
        pitch = (r.width() / 2 - 10) / n
        w = min(pitch * 0.3, 9.0)
        hot = QColor("#ff4f8b")
        p.setPen(Qt.NoPen)
        for side, sign in ((0, -1), (1, 1)):
            fill = float(self.level[side]) * n
            for k in range(n):
                h = r.height() * (0.4 + 0.6 * (k + 1) / n)
                x = mid + sign * (10 + (k + 0.5) * pitch) - w / 2
                node = QRectF(x, cy - h / 2, w, h)
                on = max(0.0, min(1.0, fill - k))
                c = _mix([QColor(self.vis.accent), hot], max(0.0, (k - n * 0.6) / (n * 0.4)))
                if on > 0:
                    glow = QRadialGradient(node.center(), h * 0.75)
                    glow.setColorAt(0, shade(c, int(70 * on)))
                    glow.setColorAt(1, shade(c, 0))
                    p.setBrush(glow)
                    p.drawEllipse(node.center(), h * 0.75, h * 0.75)
                g = QLinearGradient(node.topLeft(), node.bottomLeft())
                g.setColorAt(0, shade(c.lighter(150), int(28 + 227 * on)))
                g.setColorAt(1, shade(c, int(22 + 233 * on)))
                p.setBrush(g)
                p.drawRoundedRect(node, w / 2, w / 2)
        p.setBrush(shade(self.vis.accent, 160))
        p.drawEllipse(QPointF(mid, cy), 2.4, 2.4)


def _mix(cols: list[QColor], t: float) -> QColor:
    t = max(0.0, min(1.0, t)) * (len(cols) - 1)
    i = min(int(t), len(cols) - 2)
    f = t - i
    a, b = cols[i], cols[i + 1]
    return QColor(int(a.red() + (b.red() - a.red()) * f), int(a.green() + (b.green() - a.green()) * f),
                  int(a.blue() + (b.blue() - a.blue()) * f))


class LyricsView(QWidget):
    """Synced lyrics glide to the current line. Scrolling the wheel takes over
    (the view stops following); one click goes back to the live line.
    Unsynced lyrics just scroll."""

    def __init__(self, position_fn):
        super().__init__()
        self.position_fn = position_fn
        self.timed: list[tuple[float, str]] = []
        self.times: list[float] = []
        self.plain: list[str] = []
        self.scroll = 0.0
        self.target = 0.0
        self.accent = QColor(theme.AQUA)
        self.align = Qt.AlignLeft
        self.manual = False
        self.setMinimumHeight(120)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)

    def set_lyrics(self, timed, plain):
        self.timed = [(t, s) for t, s in timed]
        self.times = [t for t, _ in self.timed]
        self.plain = plain if not timed else []
        self.scroll = self.target = 0.0
        self.manual = False
        self.setCursor(Qt.ArrowCursor)
        self.update()

    def _line_h(self):
        return 34.0

    def _current(self) -> int:
        if not self.times:
            return -1
        return bisect.bisect_right(self.times, self.position_fn() / 1000 + 0.25) - 1

    def _tick(self):
        if not self.isVisible() or not self.timed:
            return
        if self.manual:
            if self._current() != getattr(self, "_last", None):
                self._last = self._current()
                self.update()
            return
        self.target = max(0, self._current()) * self._line_h()
        if abs(self.target - self.scroll) > 0.3:
            self.scroll += (self.target - self.scroll) * 0.16
            self.update()
        elif self._current() != getattr(self, "_last", None):
            self._last = self._current()
            self.update()

    def wheelEvent(self, e):
        step = e.angleDelta().y() / 2
        if self.plain:
            limit = max(0.0, len(self.plain) * 26 - self.height() + 40)
            self.scroll = max(0.0, min(limit, self.scroll - step))
            self.update()
        elif self.timed:
            limit = (len(self.timed) - 1) * self._line_h()
            self.scroll = max(0.0, min(limit, self.scroll - step))
            if not self.manual:
                self.manual = True
                self.setCursor(Qt.PointingHandCursor)
            self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.manual:
            self.manual = False
            self.setCursor(Qt.ArrowCursor)
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        if not self.timed and not any(self.plain):
            p.setFont(theme.display_font(10, 2))
            p.setPen(QColor(theme.FAINT))
            p.drawText(r.adjusted(8, 0, 0, 0), self.align | Qt.AlignVCenter, "No lyrics for this track")
            return
        img = QImage(self.size() * self.devicePixelRatioF(), QImage.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(self.devicePixelRatioF())
        img.fill(Qt.transparent)
        screen = p
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        f = theme.body_font(16)
        flags = self.align | Qt.AlignVCenter
        if self.timed:
            cur = self._current()
            lh = self._line_h()
            mid = r.height() * 0.42
            for i, (_, text) in enumerate(self.timed):
                y = mid + i * lh - self.scroll
                if y < -lh or y > r.height() + lh:
                    continue
                dist = abs(i - cur)
                is_cur = i == cur
                f.setPixelSize(19 if is_cur else 17)
                f.setWeight(QFont.DemiBold if is_cur else QFont.Medium)
                p.setFont(f)
                c = QColor(self.accent if is_cur else theme.TEXT)
                c.setAlpha(255 if is_cur else max(30, 150 - dist * 30))
                rr = QRectF(r.left() + 8, y - lh / 2, r.width() - 16, lh)
                if is_cur:
                    glow_text(p, rr, flags, text or "♪", c, 50)
                else:
                    p.setPen(c)
                    p.drawText(rr, flags, text or "♪")
        else:
            f.setPixelSize(16)
            p.setFont(f)
            p.setPen(QColor(theme.TEXT))
            for i, line in enumerate(self.plain):
                y = 16 + i * 26 - self.scroll
                if -26 < y < r.height():
                    p.drawText(QRectF(8, y, r.width() - 16, 26), flags, line)
        fade = QLinearGradient(r.topLeft(), r.bottomLeft())
        edge = min(0.2, 36 / max(1.0, r.height()))
        fade.setColorAt(0, QColor(0, 0, 0, 0))
        fade.setColorAt(edge, QColor(0, 0, 0, 255))
        fade.setColorAt(1 - edge, QColor(0, 0, 0, 255))
        fade.setColorAt(1, QColor(0, 0, 0, 0))
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.fillRect(r, fade)
        p.end()
        screen.drawImage(0, 0, img)
        if self.manual:
            self._live_pill(screen, r)

    def _live_pill(self, p: QPainter, r: QRectF):
        f = theme.display_font(9, 1.5)
        text = "CLICK TO RETURN TO LIVE"
        w = QFontMetrics(f).horizontalAdvance(text) + 44
        box = QRectF(r.left() + 8, r.bottom() - 34, w, 26)
        path = QPainterPath()
        path.addRoundedRect(box, 13, 13)
        p.fillPath(path, QColor(10, 13, 17, 225))
        p.setPen(QPen(shade(self.accent, 200), 1.2))
        p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(self.accent)
        p.drawEllipse(QPointF(box.left() + 16, box.center().y()), 3.5, 3.5)
        p.setFont(f)
        p.setPen(self.accent.lighter(130))
        p.drawText(box.adjusted(28, 0, -8, 0), Qt.AlignLeft | Qt.AlignVCenter, text)


def placeholder_cover(key: str, size: int, title: str) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    h = int(hashlib.md5(key.encode()).hexdigest()[:6], 16)
    hue = h % 360
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, QColor.fromHsv(hue, 90, 120))
    g.setColorAt(0.5, QColor("#1b2028"))
    g.setColorAt(1, QColor.fromHsv((hue + 60) % 360, 120, 70))
    p.fillRect(img.rect(), g)
    rg = QRadialGradient(size * 0.5, size * 0.5, size * 0.42)
    rg.setColorAt(0, QColor(255, 255, 255, 40))
    rg.setColorAt(0.97, QColor(255, 255, 255, 8))
    rg.setColorAt(1, QColor(255, 255, 255, 0))
    p.setBrush(rg)
    p.setPen(QPen(QColor(255, 255, 255, 40), max(1, size // 150)))
    p.drawEllipse(QPointF(size / 2, size / 2), size * 0.38, size * 0.38)
    p.drawEllipse(QPointF(size / 2, size / 2), size * 0.06, size * 0.06)
    f = theme.display_font(int(size * 0.14), 2)
    p.setFont(f)
    p.setPen(QColor(255, 255, 255, 170))
    initials = "".join(w[0] for w in title.split()[:2] if w[:1].isalnum()) or "♪"
    p.drawText(img.rect(), Qt.AlignCenter, initials)
    p.end()
    return img


class CoverArt(QWidget):
    """Cover with rounded corners, a glossy sheen and a mirror reflection below."""

    def __init__(self, reflection: float = 0.22, tilt: bool = True):
        super().__init__()
        self.image: QImage | None = None
        self.reflection = reflection
        self._cache: tuple | None = None
        self.tilt_on = tilt
        self.tilt = [0.0, 0.0, 0.0]
        self.target = [0.0, 0.0, 0.0]
        self.setMouseTracking(tilt)
        self._anim = QTimer(self)
        self._anim.timeout.connect(self._ease)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(200, 200)

    def set_image(self, img: QImage | None):
        self.image = img
        self._cache = None
        self.update()

    def resizeEvent(self, e):
        self._cache = None
        super().resizeEvent(e)

    def _side(self) -> int:
        return int(min(self.width(), self.height() / (1 + self.reflection)))

    def mouseMoveEvent(self, e):
        if not self.tilt_on:
            return
        side = self._side()
        cx, cy = self.width() / 2, side / 2
        self.target = [max(-1, min(1, (e.position().x() - cx) / (side / 2))),
                       max(-1, min(1, (e.position().y() - cy) / (side / 2))), 1.0]
        if not self._anim.isActive():
            self._anim.start(16)

    def leaveEvent(self, e):
        self.target = [0.0, 0.0, 0.0]
        if not self._anim.isActive():
            self._anim.start(16)

    def _ease(self):
        done = True
        for i in range(3):
            self.tilt[i] += (self.target[i] - self.tilt[i]) * 0.14
            done &= abs(self.target[i] - self.tilt[i]) < 0.002
        if done:
            self._anim.stop()
        self.update()

    def _render(self, side: int, ratio: float) -> QPixmap:
        full_h = int(side * (1 + self.reflection))
        px = QPixmap(int(side * ratio), int(full_h * ratio))
        px.fill(Qt.transparent)
        px.setDevicePixelRatio(ratio)
        p = QPainter(px)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = QRectF(0, 0, side, side)
        clip = QPainterPath()
        clip.addRoundedRect(rect.adjusted(1, 1, -1, -1), 14, 14)
        img = self.image if self.image is not None and not self.image.isNull() else placeholder_cover("x", 512, "")
        p.save()
        p.setClipPath(clip)
        p.drawImage(rect, img)
        sheen = QLinearGradient(0, 0, side * 0.6, side)
        sheen.setColorAt(0, QColor(255, 255, 255, 70))
        sheen.setColorAt(0.35, QColor(255, 255, 255, 12))
        sheen.setColorAt(0.36, QColor(255, 255, 255, 0))
        p.fillRect(rect, sheen)
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 60), 1.2))
        p.drawPath(clip)
        refl_h = side * self.reflection
        refl = QImage(int(side * ratio), int(refl_h * ratio), QImage.Format_ARGB32_Premultiplied)
        refl.fill(Qt.transparent)
        rp = QPainter(refl)
        rp.setRenderHint(QPainter.SmoothPixmapTransform)
        rp.scale(ratio, -ratio)
        rp.translate(0, -side - 4)
        rp.setClipPath(clip)
        rp.drawImage(rect, img)
        rp.resetTransform()
        rp.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        fade = QLinearGradient(0, 0, 0, refl_h * ratio)
        fade.setColorAt(0, QColor(0, 0, 0, 90))
        fade.setColorAt(1, QColor(0, 0, 0, 0))
        rp.fillRect(refl.rect(), fade)
        rp.end()
        p.drawImage(QRectF(0, side + 4, side, refl_h), refl)
        p.end()
        return px

    def paintEvent(self, _):
        side = self._side()
        if side < 20:
            return
        ratio = self.devicePixelRatioF()
        key = (side, ratio, id(self.image))
        if self._cache is None or self._cache[0] != key:
            self._cache = (key, self._render(side, ratio))
        p = QPainter(self)
        x = (self.width() - side) / 2
        glow = QRadialGradient(QPointF(self.width() / 2, side / 2), side * 0.75)
        glow.setColorAt(0, QColor(79, 216, 255, 28))
        glow.setColorAt(1, QColor(79, 216, 255, 0))
        p.fillRect(self.rect(), glow)
        tx, ty, amt = self.tilt
        if amt > 0.002:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            c = QPointF(self.width() / 2, side / 2)
            tr = QTransform()
            tr.translate(c.x(), c.y())
            tr.rotate(tx * 9, Qt.YAxis, 2200)
            tr.rotate(-ty * 9, Qt.XAxis, 2200)
            tr.scale(1 + 0.02 * amt, 1 + 0.02 * amt)
            tr.translate(-c.x(), -c.y())
            p.setTransform(tr)
        p.drawPixmap(QPointF(x, 0), self._cache[1])
        if amt > 0.002:
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(x + 1, 1, side - 2, side - 2), 14, 14)
            hl = QRadialGradient(QPointF(x + (tx + 1) / 2 * side, (ty + 1) / 2 * side), side * 0.8)
            hl.setColorAt(0, QColor(255, 255, 255, int(60 * amt)))
            hl.setColorAt(1, QColor(255, 255, 255, 0))
            p.fillPath(clip, hl)


class SeekBar(QSlider):
    """A slider that jumps to where you click, instead of paging."""

    seeked = Signal(int)

    def __init__(self):
        super().__init__(Qt.Horizontal)
        self.setCursor(Qt.PointingHandCursor)
        self.sliderReleased.connect(lambda: self.seeked.emit(self.value()))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            v = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(e.position().x()), self.width())
            self.setValue(v)
            self.seeked.emit(v)
        super().mousePressEvent(e)


def label(text: str = "", name: str | None = None, wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


class SmoothScroll(QObject):
    """Mouse-wheel notches glide to their target instead of jumping. Touchpads
    already send pixel-sized steps, so those pass straight through."""

    def __init__(self, area: QAbstractScrollArea, step: int = 140, ease: float = 0.2):
        super().__init__(area)
        self.bar = area.verticalScrollBar()
        self.step, self.ease = step, ease
        self.pos = self.target = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(8)
        self.timer.timeout.connect(self._tick)
        self.bar.sliderPressed.connect(self.timer.stop)
        self.bar.rangeChanged.connect(lambda *_: self.timer.stop())
        area.viewport().installEventFilter(self)

    def eventFilter(self, obj, e):
        if e.type() != QEvent.Wheel or e.modifiers() & Qt.ControlModifier:
            return False
        if not e.pixelDelta().isNull() or e.angleDelta().y() == 0:
            self.timer.stop()
            return False
        if not self.timer.isActive():
            self.pos = self.target = float(self.bar.value())
        self.target -= e.angleDelta().y() / 120 * self.step
        self.target = max(float(self.bar.minimum()), min(float(self.bar.maximum()), self.target))
        self.timer.start()
        return True

    def _tick(self):
        self.pos += (self.target - self.pos) * self.ease
        if abs(self.target - self.pos) < 0.5:
            self.pos = self.target
            self.timer.stop()
        self.bar.setValue(round(self.pos))
