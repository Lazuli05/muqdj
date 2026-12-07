"""Hand-painted widgets. Stylesheets can't do chrome blobs, recessed car-stereo LCDs,
Winamp LED peak-hold bars, spectrum trails, or beat meters, so these draw themselves with QPainter."""

from __future__ import annotations

import bisect
import hashlib

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QRadialGradient, QTextOption, QTransform)
from PySide6.QtWidgets import (QAbstractButton, QAbstractScrollArea, QLabel, QSizePolicy, QSlider, QStyle, QToolTip,
                               QWidget)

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
        self.label_font = theme.body_font(max(10, int((size - 4) * 0.32)), QFont.DemiBold)
        self.label_font.setLetterSpacing(QFont.AbsoluteSpacing, 0.4)
        w = size if not text else size + QFontMetrics(self.label_font).horizontalAdvance(text) + 18
        self.setFixedSize(QSize(int(w), size))

    def set_icon(self, name: str):
        if self.icon_name != name:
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
        p.setRenderHint(QPainter.TextAntialiasing)
        t = theme.active_theme()
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        rad = min(10.0, r.height() * 0.34) if (not t.glossy and self.text()) else (r.height() / 2.0)
        on = self.isChecked()
        down = self.isDown()
        enabled = self.isEnabled()

        if t.glossy:
            shadow = QPainterPath()
            shadow.addRoundedRect(r.translated(0, 1.5), rad, rad)
            p.fillPath(shadow, QColor(0, 0, 0, 55 if t.is_light else 120))

        body = QPainterPath()
        body.addRoundedRect(r, rad, rad)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        if not enabled:
            stops = t.btn_disabled
        elif on:
            stops = t.btn_on
        elif down:
            stops = t.btn_down
        elif self.hover:
            stops = t.btn_hover
        else:
            stops = t.btn_rest
        for pos, c in zip((0.0, 0.48, 0.52, 1.0), stops):
            g.setColorAt(pos, QColor(c))
        p.fillPath(body, g)

        bd_col = QColor(t.btn_on_border) if on else (QColor(t.edge) if not enabled else QColor(t.btn_border))
        p.setPen(QPen(bd_col, 1.1 if t.id in ("liquid", "kawaii") else 1.0))
        p.drawPath(body)

        if t.glossy:
            inner = r.adjusted(2.5, 2.5, -2.5, -2.5)
            ring = QPainterPath()
            ring.addRoundedRect(inner, max(1.0, inner.height() / 2.0), max(1.0, inner.height() / 2.0))
            if t.id == "pink":
                p.setPen(QPen(QColor(255, 255, 255, 195), 1.3))
            elif t.id == "liquid_metal":
                p.setPen(QPen(QColor(255, 255, 255, 185 if not on else 130), 1.3))
            elif t.id == "aero":
                p.setPen(QPen(QColor(255, 255, 255, 210), 1.2))
            elif t.is_light:
                p.setPen(QPen(QColor(255, 255, 255, 145), 1.0))
            else:
                p.setPen(QPen(QColor(0, 0, 0, 90), 1.0))
            p.drawPath(ring)

            ga = t.btn_gloss_alpha if (not down and enabled) else int(t.btn_gloss_alpha * 0.28)
            if ga > 0:
                gloss = QPainterPath()
                gr = QRectF(r.left() + rad * 0.30, r.top() + 2, max(0.0, r.width() - rad * 0.60), r.height() * 0.45)
                gloss.addRoundedRect(gr, gr.height() / 2.0, gr.height() / 2.0)
                gg = QLinearGradient(gr.topLeft(), gr.bottomLeft())
                gg.setColorAt(0.0, QColor(255, 255, 255, ga))
                gg.setColorAt(1.0, QColor(255, 255, 255, 0))
                p.fillPath(gloss, gg)

            if t.id == "aero" and not down and enabled:
                bot_g = QRadialGradient(QPointF(r.center().x(), r.bottom() - 2), r.width() * 0.55)
                bot_g.setColorAt(0.0, QColor(205, 252, 255, 110))
                bot_g.setColorAt(1.0, QColor(205, 252, 255, 0))
                p.fillPath(body, bot_g)

            if on and enabled:
                ac = QColor(t.accent)
                glow = QRadialGradient(r.center(), r.width() * 0.7)
                glow.setColorAt(0.0, shade(ac, 70))
                glow.setColorAt(1.0, shade(ac, 0))
                p.fillPath(body, glow)

        fg = t.btn_on_fg if on else (t.faint if not enabled else t.btn_fg)
        if not on and enabled and t.icon_variant == "apple" and self.icon_name in theme.APPLE_ICON_COLORS:
            fg = theme.APPLE_ICON_COLORS[self.icon_name]
        isz = max(8, int(r.height() * 0.46))
        pm = theme.icon_pixmap(self.icon_name, fg, isz, self.devicePixelRatioF())
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.text():
            x = round(r.left() + max(10.0, rad * 0.62))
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


class LcdTelemetryStrip(QWidget):
    """Recessed 2000s car-stereo aqua LCD readout strip.

    Displays audio format specs on the left and live DJ telemetry on the right,
    or scrolls a single headline in compact faceplate mode.
    """

    def __init__(self, height: int = 30, marquee: bool = False):
        super().__init__()
        self.setFixedHeight(height)
        self._left = "STANDBY"
        self._right = ""
        self._marquee = marquee
        self._scroll_px = 0.0
        self._active = False
        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self._step_marquee)

    def set_readout(self, left: str, right: str = ""):
        self._left = (left or "").upper()
        self._right = (right or "").upper()
        self._scroll_px = 0.0
        self._sync_marquee()
        self.update()

    def set_left(self, text: str):
        self._left = (text or "").upper()
        self._scroll_px = 0.0
        self._sync_marquee()
        self.update()

    def set_right(self, text: str):
        self._right = (text or "").upper()
        self.update()

    def set_active(self, active: bool):
        self._active = active
        self._sync_marquee()
        self.update()

    def _sync_marquee(self):
        if self._marquee and self._active and self.isVisible() and self._left:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, e):
        super().showEvent(e)
        self._sync_marquee()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._timer.stop()

    def _step_marquee(self):
        if not self.isVisible():
            self._timer.stop()
            return
        self._scroll_px += 1.25
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        rad = min(10.0, r.height() * 0.34)

        # Outer recessed chrome lip
        outer = QPainterPath()
        outer.addRoundedRect(r, rad, rad)
        bevel = QLinearGradient(r.topLeft(), r.bottomLeft())
        bevel.setColorAt(0.0, QColor("#05090d"))
        bevel.setColorAt(0.5, QColor("#182530"))
        bevel.setColorAt(1.0, QColor("#536373"))
        p.fillPath(outer, bevel)

        inner = r.adjusted(1.5, 1.5, -1.5, -1.5)
        in_path = QPainterPath()
        in_path.addRoundedRect(inner, max(2.0, rad - 1.5), max(2.0, rad - 1.5))

        bg = QLinearGradient(inner.topLeft(), inner.bottomLeft())
        bg.setColorAt(0.0, QColor("#020d12"))
        bg.setColorAt(0.5, QColor(theme.LCD_BG))
        bg.setColorAt(1.0, QColor("#061e27"))
        p.fillPath(in_path, bg)

        p.save()
        p.setClipPath(in_path)
        # Subtle scanlines & ghost segment grid
        p.setPen(QPen(QColor(theme.LCD_GHOST), 1))
        y = inner.top() + 3.0
        while y < inner.bottom():
            p.drawLine(QPointF(inner.left(), y), QPointF(inner.right(), y))
            y += 3.0

        # Subtle inner screen gloss
        gloss = QLinearGradient(inner.topLeft(), QPointF(inner.left(), inner.top() + inner.height() * 0.45))
        gloss.setColorAt(0.0, QColor(140, 240, 255, 22))
        gloss.setColorAt(1.0, QColor(140, 240, 255, 0))
        p.fillRect(QRectF(inner.left(), inner.top(), inner.width(), inner.height() * 0.45), gloss)

        font_px = max(8, min(11, int(inner.height() * 0.38)))
        f = theme.lcd_font(font_px)
        p.setFont(f)
        fm = QFontMetrics(f)
        pad = 12.0
        text_rect = inner.adjusted(pad, 0, -pad, 0)
        on_c = QColor(theme.LCD_ON)

        if self._marquee:
            msg = self._left or "MUQ·DJ READY"
            tw = fm.horizontalAdvance(msg)
            if tw <= text_rect.width():
                glow_text(p, text_rect, Qt.AlignLeft | Qt.AlignVCenter, msg, on_c, 65)
            else:
                gap = 48.0
                span = tw + gap
                off = self._scroll_px % span
                r1 = QRectF(text_rect.left() - off, text_rect.top(), tw + 8, text_rect.height())
                r2 = QRectF(text_rect.left() - off + span, text_rect.top(), tw + 8, text_rect.height())
                glow_text(p, r1, Qt.AlignLeft | Qt.AlignVCenter, msg, on_c, 65)
                glow_text(p, r2, Qt.AlignLeft | Qt.AlignVCenter, msg, on_c, 65)
        else:
            left_txt = self._left or "AUDIO READY"
            right_txt = self._right
            if right_txt:
                rw = min(text_rect.width() * 0.56, fm.horizontalAdvance(right_txt) + 6)
                lw = max(20.0, text_rect.width() - rw - 12.0)
                l_elided = fm.elidedText(left_txt, Qt.ElideRight, int(lw))
                r_elided = fm.elidedText(right_txt, Qt.ElideRight, int(rw))
                glow_text(p, QRectF(text_rect.left(), text_rect.top(), lw, text_rect.height()),
                          Qt.AlignLeft | Qt.AlignVCenter, l_elided, on_c, 55)
                glow_text(p, QRectF(text_rect.right() - rw, text_rect.top(), rw, text_rect.height()),
                          Qt.AlignRight | Qt.AlignVCenter, r_elided, QColor("#a6f7ff"), 60)
            else:
                elided = fm.elidedText(left_txt, Qt.ElideRight, int(text_rect.width()))
                glow_text(p, text_rect, Qt.AlignLeft | Qt.AlignVCenter, elided, on_c, 55)
        p.restore()

        p.setPen(QPen(QColor("#113a47"), 1))
        p.drawPath(in_path)


class Visualizer(QWidget):
    """The spectrum, drawn from frames computed ahead of time. Three styles:

    * ``led``: Segmented Winamp-style LED peak-hold bars with glowing caps.
    * ``bars``: Smooth rounded bars with a mirror reflection.
    * ``line``: A smooth glowing curve with an upward-drifting phosphor trail.

    Hover to reveal the subtle LED | BARS | TRAIL pill selector, or click to cycle.
    """

    STYLES = ("led", "bars", "line")
    STYLE_LABELS = {"led": "LED", "bars": "BARS", "line": "TRAIL"}
    BLEED = (60, 110, 60, 36)
    style_changed = Signal(str)

    def __init__(self, position_fn):
        super().__init__()
        self.position_fn = position_fn
        self.frames: np.ndarray | None = None
        self.fps = 30
        self._playing = False
        self.accent = QColor(theme.AQUA)
        self.style = "led"
        self.levels = np.zeros(24, np.float32)
        self.peaks = np.zeros(24, np.float32)
        self.peak_hold = np.zeros(24, np.int32)
        self.trail: QImage | None = None
        self.mask: QImage | None = None
        self._trail_quiet = 0
        self._hovered = False
        self._pill_rects: dict[str, QRectF] = {}
        self.overlay = _GlowLayer(self)
        self._beat_cb = None
        self.setMinimumHeight(90)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click to switch visualizer mode (LED / Bars / Trail)")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    @property
    def playing(self) -> bool:
        return self._playing

    @playing.setter
    def playing(self, value: bool):
        self.set_playing(bool(value))

    def set_playing(self, playing: bool):
        self._playing = playing
        if playing:
            self._trail_quiet = 0
            if self.isVisible() and not self.timer.isActive():
                self.timer.start(33)
        elif self.isVisible() and (self.levels.max() > 0.001 or self.peaks.max() > 0.001 or self.trail is not None):
            if not self.timer.isActive():
                self.timer.start(33)
        if self._beat_cb is not None:
            self._beat_cb()

    def set_frames(self, frames: np.ndarray | None):
        self.frames = frames
        if self._playing and self.isVisible() and not self.timer.isActive():
            self.timer.start(33)
        if self._beat_cb is not None:
            self._beat_cb()

    def set_style(self, style: str):
        self.style = style if style in self.STYLES else "led"
        self.trail = None
        self._trail_quiet = 0
        self.overlay.setVisible(self.style == "line" and self.isVisible())
        if self._playing and self.isVisible() and not self.timer.isActive():
            self.timer.start(33)
        self.update()

    def place_overlay(self):
        """Keep the glow layer lined up with this widget, plus the bleed margin, in our parent."""
        host = self.parentWidget()
        if host is None:
            self.overlay.hide()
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
        if self._playing or self.levels.max() > 0.001 or self.peaks.max() > 0.001:
            if not self.timer.isActive():
                self.timer.start(33)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()
        self.overlay.hide()

    def moveEvent(self, e):
        super().moveEvent(e)
        self.place_overlay()

    def enterEvent(self, e):
        self._hovered = True
        self.update()
        if self.style == "line":
            self.overlay.update()

    def leaveEvent(self, e):
        self._hovered = False
        self.update()
        if self.style == "line":
            self.overlay.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            pos = e.position()
            for st, rect in self._pill_rects.items():
                if rect.contains(pos):
                    if st != self.style:
                        self.set_style(st)
                        self.style_changed.emit(self.style)
                    return
            self.set_style(self.STYLES[(self.STYLES.index(self.style) + 1) % len(self.STYLES)])
            self.style_changed.emit(self.style)

    def resizeEvent(self, e):
        self.trail = None
        super().resizeEvent(e)
        self.place_overlay()

    def current_frame(self) -> int:
        if not self._playing or self.frames is None or not len(self.frames):
            return -1
        i = int(self.position_fn() / 1000 * self.fps)
        return i if 0 <= i < len(self.frames) else -1

    def _tick(self):
        if not self.isVisible():
            self.timer.stop()
            return
        i = self.current_frame()
        target = self.frames[i] if i >= 0 else np.zeros_like(self.levels)
        self.levels = np.maximum(target, np.maximum(0.0, self.levels - 0.055))
        # Peak-hold decay for LED mode
        rising = self.levels >= self.peaks
        self.peaks = np.where(rising, self.levels, self.peaks)
        self.peak_hold = np.where(rising, 11, np.maximum(0, self.peak_hold - 1))
        falling = (~rising) & (self.peak_hold == 0)
        self.peaks = np.where(falling, np.maximum(self.levels, self.peaks - 0.025), self.peaks)

        if self.style == "line":
            self._advance_trail()
            self.overlay.update()
            if not self._playing and float(self.levels.max()) < 0.002:
                self._trail_quiet += 1
                if self._trail_quiet > 28:
                    self.trail = None
                    self.overlay.update()
                    self.timer.stop()
            else:
                self._trail_quiet = 0
        else:
            self.update()
            if not self._playing and float(self.levels.max()) < 0.002 and float(self.peaks.max()) < 0.002:
                self.levels.fill(0.0)
                self.peaks.fill(0.0)
                self.update()
                self.timer.stop()

    def _curve(self, r: QRectF) -> QPainterPath:
        n = len(self.levels)
        base, tall = r.bottom() - 4, max(1.0, r.height() - 12)
        pts = [QPointF(r.left() + r.width() * k / max(1, n - 1), base - float(self.levels[k]) * tall) for k in range(n)]
        path = QPainterPath(pts[0])
        for k in range(n - 1):
            p0, p1, p2 = pts[max(0, k - 1)], pts[k], pts[k + 1]
            p3 = pts[min(n - 1, k + 2)]
            c1 = p1 + (p2 - p0) / 6
            c2 = p2 - (p3 - p1) / 6
            path.cubicTo(c1, c2, p2)
        return path

    def _core(self) -> QRectF:
        l, t, _, _ = self.BLEED
        return QRectF(l + 2, t + 2, max(10.0, self.width() - 4), max(10.0, self.height() - 4))

    def _edge_pen(self, r: QRectF, colour: QColor, width: float) -> QPen:
        g = QLinearGradient(r.left(), 0, r.right(), 0)
        g.setColorAt(0, shade(colour, 0))
        g.setColorAt(0.1, colour)
        g.setColorAt(0.9, colour)
        g.setColorAt(1, shade(colour, 0))
        return QPen(QBrush(g), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)

    def _fade_mask(self, size: QSize, ratio: float) -> QImage:
        w, h = max(1.0, size.width() / ratio), max(1.0, size.height() / ratio)
        l, t, r, b = self.BLEED
        mask = QImage(size, QImage.Format_ARGB32_Premultiplied)
        mask.setDevicePixelRatio(ratio)
        mask.fill(Qt.transparent)
        p = QPainter(mask)
        gx = QLinearGradient(0, 0, w, 0)
        gx.setColorAt(0, QColor(0, 0, 0, 0))
        gx.setColorAt(min(0.45, l * 1.4 / w), QColor(0, 0, 0, 255))
        gx.setColorAt(max(0.55, 1 - r * 1.4 / w), QColor(0, 0, 0, 255))
        gx.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), gx)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        gy = QLinearGradient(0, 0, 0, h)
        gy.setColorAt(0, QColor(0, 0, 0, 0))
        gy.setColorAt(min(0.45, t * 1.1 / h), QColor(0, 0, 0, 255))
        gy.setColorAt(max(0.55, 1 - b * 0.6 / h), QColor(0, 0, 0, 255))
        gy.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), gy)
        p.end()
        return mask

    def _advance_trail(self):
        layer = self.overlay
        ratio = layer.devicePixelRatioF()
        size = QSize(int(layer.width() * ratio), int(layer.height() * ratio))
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

    def _paint_mode_pills(self, p: QPainter, box: QRectF):
        self._pill_rects.clear()
        if not self._hovered:
            return
        f = theme.display_font(8, 1.0)
        p.setFont(f)
        fm = QFontMetrics(f)
        gap = 5.0
        widths = {st: fm.horizontalAdvance(self.STYLE_LABELS[st]) + 14.0 for st in self.STYLES}
        total_w = sum(widths.values()) + gap * (len(self.STYLES) - 1)
        x = box.right() - total_w - 4.0
        y = box.top() + 2.0
        h = 18.0
        for st in self.STYLES:
            w = widths[st]
            r = QRectF(x, y, w, h)
            # Store coordinates relative to Visualizer widget
            self._pill_rects[st] = QRectF(r.left() - box.left(), r.top() - box.top(), w, h)
            active = st == self.style
            path = QPainterPath()
            path.addRoundedRect(r, 9, 9)
            p.fillPath(path, shade(self.accent, 210) if active else QColor(12, 16, 22, 200))
            p.setPen(QPen(QColor("#e8fbff") if active else QColor(theme.EDGE_LIGHT), 1))
            p.drawPath(path)
            p.setPen(QColor("#03202c") if active else QColor(theme.MUTED))
            p.drawText(r, Qt.AlignCenter, self.STYLE_LABELS[st])
            x += w + gap

    def paintEvent(self, _):
        if self.style == "line":
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        if self.style == "led":
            self._paint_led(p, r)
        else:
            self._paint_bars(p, r)
        self._paint_mode_pills(p, QRectF(self.rect()))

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
        l, t, _, _ = self.BLEED
        self._paint_mode_pills(p, QRectF(l, t, self.width(), self.height()))

    def _paint_led(self, p: QPainter, r: QRectF):
        """Segmented LED spectrum analyzer adapted cleanly to each theme (zero retro green LCD look on Tuner)."""
        n = len(self.levels)
        if n <= 0 or r.width() <= 0 or r.height() <= 0:
            return
        t = theme.active_theme()
        tray = QPainterPath()
        rad = 14.0 if t.id in ("liquid_metal", "pink", "aero") else (8.0 if not t.glossy else 12.0)
        tray.addRoundedRect(r, rad, rad)
        if t.id == "aero":
            p.fillPath(tray, QColor(255, 255, 255, 115))
            p.setPen(QPen(QColor(255, 255, 255, 225), 1.3))
            p.drawPath(tray)
            ghost = QColor(110, 195, 232, 68)
            lo_c, mid_c, hi_c = QColor("#00a2f0"), QColor("#1dd49c"), QColor("#67ecff")
        elif t.id == "pink":
            p.fillPath(tray, QColor(255, 255, 255, 190))
            p.setPen(QPen(QColor(242, 165, 204, 185), 1.3))
            p.drawPath(tray)
            ghost = QColor(242, 182, 212, 80)
            lo_c, mid_c, hi_c = QColor("#ff66ad"), QColor("#ff9ad0"), QColor("#f23889")
        elif t.id == "liquid_metal":
            p.fillPath(tray, QColor(232, 238, 246, 175))
            p.setPen(QPen(QColor(130, 144, 162, 140), 1.2))
            p.drawPath(tray)
            ghost = QColor(125, 142, 164, 65)
            lo_c, mid_c, hi_c = QColor("#1670e8"), QColor("#49a8ff"), QColor("#0f3f9c")
        elif t.is_light:
            p.fillPath(tray, QColor(0, 0, 0, 12))
            p.setPen(QPen(QColor(t.edge), 1.0))
            p.drawPath(tray)
            ghost = QColor(0, 0, 0, 22)
            lo_c, mid_c, hi_c = QColor(t.accent), QColor(t.accent).lighter(120), QColor(t.accent_deep)
        else:
            p.fillPath(tray, QColor(18, 22, 28, 130))
            p.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
            p.drawPath(tray)
            ghost = QColor(255, 255, 255, 16)
            lo_c = self.accent
            mid_c = self.accent.lighter(125)
            hi_c = QColor("#ff66a8") if t.id == "tuner" else self.accent.lighter(145)

        inner = r.adjusted(8, 8, -8, -8)
        rows = 12
        bw = inner.width() / n
        w = max(2.0, bw * 0.72)
        cell_h = inner.height() / rows
        seg_h = max(2.0, cell_h * 0.68)

        p.setPen(Qt.NoPen)
        for i in range(n):
            x = inner.left() + i * bw + (bw - w) * 0.5
            lit = int(round(float(self.levels[i]) * rows))
            peak_row = int(round(float(self.peaks[i]) * rows)) - 1
            for row in range(rows):
                y = inner.bottom() - (row + 1) * cell_h + (cell_h - seg_h) * 0.5
                frac = row / max(1, rows - 1)
                c = _mix([lo_c, mid_c, hi_c], frac)
                cell = QRectF(x, y, w, seg_h)
                if row < lit:
                    p.setBrush(c)
                    p.drawRoundedRect(cell, 1.5, 1.5)
                elif row == peak_row and self.peaks[i] > 0.03:
                    p.setBrush(c.lighter(145))
                    p.drawRoundedRect(cell, 1.5, 1.5)
                else:
                    p.setBrush(ghost)
                    p.drawRoundedRect(cell, 1.2, 1.2)

    def _paint_bars(self, p: QPainter, r: QRectF):
        base = r.top() + r.height() * 0.74
        tall = max(1.0, base - r.top())
        n = len(self.levels)
        bw = r.width() / max(1, n)
        top_c = self.accent.lighter(150)
        p.setPen(Qt.NoPen)
        for i in range(n):
            lv = float(self.levels[i])
            x = r.left() + i * bw + bw * 0.16
            w = max(1.5, bw * 0.68)
            if lv < 0.015:
                # Subtle resting unlit slot (no harsh dashed-line look when paused)
                p.setBrush(shade(self.accent, 34))
                p.drawRoundedRect(QRectF(x, base - 2.5, w, 2.5), 1.25, 1.25)
                continue
            h = max(3.0, lv * tall)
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
    """Kick on the left, snare on the right: pills either side of centre that spike on beats."""

    NODES = 7

    def __init__(self, vis: Visualizer):
        super().__init__()
        self.vis = vis
        self.level = np.zeros(2, np.float32)
        self.setFixedHeight(36)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        vis._beat_cb = self.wake

    def wake(self):
        if self.isVisible() and (self.vis.playing or float(self.level.max()) > 0.002):
            if not self.timer.isActive():
                self.timer.start(33)

    def showEvent(self, e):
        super().showEvent(e)
        self.wake()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def _band(self, i: int, lo: int, hi: int, ratio: float, gain: float) -> float:
        f = self.vis.frames
        now = float(f[i, lo:hi].mean())
        past = f[max(0, i - 15) : max(1, i), lo:hi]
        avg = float(past.mean()) if len(past) else now
        return min(1.0, max(0.0, 0.22 * now + gain * max(0.0, now - avg * ratio)))

    def _tick(self):
        if not self.isVisible():
            self.timer.stop()
            return
        i = self.vis.current_frame()
        if i >= 0:
            target = np.array([self._band(i, 0, 3, 1.08, 1.7), self._band(i, 4, 10, 1.0, 5.0)], np.float32)
        else:
            target = np.zeros(2, np.float32)
        self.level = np.maximum(target, np.maximum(0.0, self.level - 0.07))
        self.update()
        if not self.vis.playing and float(self.level.max()) < 0.002:
            self.level.fill(0.0)
            self.update()
            self.timer.stop()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        t = theme.active_theme()
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        mid, cy = r.center().x(), r.center().y()
        n = self.NODES
        pad_lr = 18.0 if t.id == "tuner" else 6.0
        center_gap = 26.0 if t.id == "tuner" else 10.0
        pitch = max(4.0, (r.width() / 2.0 - center_gap - pad_lr) / n)
        w = min(pitch * 0.34, 9.0)
        hot = QColor("#ff4f8b")
        p.setPen(Qt.NoPen)
        for side, sign in ((0, -1), (1, 1)):
            fill = float(self.level[side]) * n
            for k in range(n):
                h = r.height() * (0.36 + 0.60 * (k + 1) / n)
                x = mid + sign * (center_gap + (k + 0.5) * pitch) - w / 2.0
                node = QRectF(x, cy - h / 2.0, w, h)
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
                p.drawRoundedRect(node, w / 2.0, w / 2.0)

        if t.id == "tuner":
            f = theme.display_font(7, 1.0)
            p.setFont(f)
            p.setPen(QColor(t.faint))
            p.drawText(QRectF(r.left(), r.top(), pad_lr - 2, r.height()), Qt.AlignCenter, "L")
            p.drawText(QRectF(r.right() - pad_lr + 2, r.top(), pad_lr - 2, r.height()), Qt.AlignCenter, "R")
            p.setPen(shade(QColor(self.vis.accent), 175))
            p.drawText(QRectF(mid - center_gap + 2, r.top(), (center_gap - 2) * 2, r.height()), Qt.AlignCenter, "BEAT")
        else:
            p.setBrush(shade(self.vis.accent, 160))
            p.drawEllipse(QPointF(mid, cy), 2.4, 2.4)


def _mix(cols: list[QColor], t: float) -> QColor:
    t = max(0.0, min(1.0, t)) * (len(cols) - 1)
    i = min(int(t), len(cols) - 2)
    f = t - i
    a, b = cols[i], cols[i + 1]
    return QColor(
        int(a.red() + (b.red() - a.red()) * f),
        int(a.green() + (b.green() - a.green()) * f),
        int(a.blue() + (b.blue() - a.blue()) * f),
    )


class LyricsView(QWidget):
    """Synced lyrics glide to the current line with word-wrap, click-to-seek, and sync offset."""

    seek_requested = Signal(int)
    offset_changed = Signal(float)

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
        self.offset_sec = 0.0
        self._playing = False
        self._last = -2
        self._hover_idx = -1
        self._line_rects: list[tuple[int, QRectF]] = []
        self._layout_w = -1
        self._timed_y: list[float] = []
        self._timed_h: list[float] = []
        self._plain_y: list[float] = []
        self._plain_h: list[float] = []
        self._plain_total = 0.0
        self.setMinimumHeight(120)
        self.setMouseTracking(True)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    def set_playing(self, playing: bool):
        self._playing = playing
        self._sync_timer()

    def _sync_timer(self):
        need = self.isVisible() and bool(self.timed) and (self._playing or abs(self.target - self.scroll) > 0.3)
        if need:
            if not self.timer.isActive():
                self.timer.start(33)
        else:
            self.timer.stop()

    def set_lyrics(self, timed, plain):
        self.timed = [(t, s) for t, s in timed]
        self.times = [t for t, _ in self.timed]
        self.plain = plain if not timed else []
        self.scroll = self.target = 0.0
        self.manual = False
        self.offset_sec = 0.0
        self._last = -2
        self._hover_idx = -1
        self._layout_w = -1
        self.setCursor(Qt.ArrowCursor)
        self._rebuild_layout()
        self._sync_timer()
        self.offset_changed.emit(0.0)
        self.update()

    def nudge_offset(self, delta_sec: float):
        self.offset_sec = round(max(-15.0, min(15.0, self.offset_sec + delta_sec)), 2)
        self._last = -2
        self._sync_timer()
        self.offset_changed.emit(self.offset_sec)
        self.update()

    def reset_offset(self):
        self.offset_sec = 0.0
        self._last = -2
        self._sync_timer()
        self.offset_changed.emit(0.0)
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        self._sync_timer()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._rebuild_layout()

    def _rebuild_layout(self):
        w = max(80, self.width() - 24)
        self._layout_w = w
        if self.timed:
            f = theme.body_font(18, QFont.DemiBold)
            fm = QFontMetrics(f)
            ys: list[float] = []
            hs: list[float] = []
            cur_y = 0.0
            for _, text in self.timed:
                br = fm.boundingRect(QRect(0, 0, w, 1000), int(self.align | Qt.TextWordWrap), text or "• • •")
                h = max(34.0, float(br.height()) + 12.0)
                ys.append(cur_y + h * 0.5)
                hs.append(h)
                cur_y += h
            self._timed_y = ys
            self._timed_h = hs
        else:
            self._timed_y = []
            self._timed_h = []

        if self.plain:
            f = theme.body_font(16)
            fm = QFontMetrics(f)
            ys = []
            hs = []
            cur_y = 12.0
            for line in self.plain:
                if not line.strip():
                    h = 18.0
                else:
                    br = fm.boundingRect(QRect(0, 0, w, 1000), int(self.align | Qt.TextWordWrap), line)
                    h = max(24.0, float(br.height()) + 6.0)
                ys.append(cur_y)
                hs.append(h)
                cur_y += h
            self._plain_y = ys
            self._plain_h = hs
            self._plain_total = cur_y + 24.0
        else:
            self._plain_y = []
            self._plain_h = []
            self._plain_total = 0.0

    def _current(self) -> int:
        if not self.times:
            return -1
        pos_sec = self.position_fn() / 1000.0 + 0.22 + self.offset_sec
        return bisect.bisect_right(self.times, pos_sec) - 1

    def _tick(self):
        if not self.isVisible() or not self.timed:
            self.timer.stop()
            return
        cur = self._current()
        if self.manual:
            if cur != self._last:
                self._last = cur
                self.update()
            if not self._playing:
                self.timer.stop()
            return
        if self._timed_y:
            idx = max(0, min(cur, len(self._timed_y) - 1))
            self.target = self._timed_y[idx]
        else:
            self.target = 0.0
        if abs(self.target - self.scroll) > 0.3:
            self.scroll += (self.target - self.scroll) * 0.16
            self.update()
        elif cur != self._last:
            self._last = cur
            self.update()
        elif not self._playing:
            self.scroll = self.target
            self.timer.stop()

    def wheelEvent(self, e):
        step = e.angleDelta().y() / 2.0
        if self.plain:
            limit = max(0.0, self._plain_total - self.height() + 20)
            self.scroll = max(0.0, min(limit, self.scroll - step))
            self.update()
        elif self.timed and self._timed_y:
            limit = self._timed_y[-1]
            self.scroll = max(0.0, min(limit, self.scroll - step))
            if not self.manual:
                self.manual = True
            self.update()

    def mouseMoveEvent(self, e):
        if not self.timed:
            return
        pos = e.position()
        hit = -1
        for idx, rr in self._line_rects:
            if rr.contains(pos):
                hit = idx
                break
        if hit != self._hover_idx:
            self._hover_idx = hit
            self.setCursor(Qt.PointingHandCursor if (hit >= 0 or self.manual) else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        if self._hover_idx != -1:
            self._hover_idx = -1
            self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        if self.timed:
            pos = e.position()
            # Check live-return pill first if in manual scroll mode
            if self.manual and self._live_pill_rect().contains(pos):
                self.manual = False
                self._sync_timer()
                self.update()
                return
            for idx, rr in self._line_rects:
                if rr.contains(pos) and 0 <= idx < len(self.times):
                    target_ms = max(0, int((self.times[idx] - self.offset_sec) * 1000))
                    self.manual = False
                    self.seek_requested.emit(target_ms)
                    self._sync_timer()
                    self.update()
                    return
            if self.manual:
                self.manual = False
                self._sync_timer()
                self.update()

    def _live_pill_rect(self) -> QRectF:
        f = theme.display_font(9, 1.5)
        text = "CLICK TO RETURN TO LIVE"
        w = QFontMetrics(f).horizontalAdvance(text) + 44
        return QRectF(8, self.height() - 34, w, 26)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        r = QRectF(self.rect())
        if not self.timed and not any(self.plain):
            p.setRenderHint(QPainter.TextAntialiasing)
            p.setFont(theme.body_font(12))
            mc = QColor(theme.MUTED)
            mc.setAlpha(140)
            p.setPen(mc)
            p.drawText(r.adjusted(4, 0, 0, 0), self.align | Qt.AlignVCenter, "No lyrics for this track")
            return
        if self._layout_w != max(80, self.width() - 24):
            self._rebuild_layout()
        ratio = self.devicePixelRatioF()
        img = QImage(QSize(max(1, int(self.width() * ratio)), max(1, int(self.height() * ratio))),
                     QImage.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(ratio)
        img.fill(Qt.transparent)
        screen = p
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        f = theme.body_font(16)
        wrap_flags = int(self.align | Qt.AlignVCenter | Qt.TextWordWrap)
        self._line_rects = []

        if self.timed and self._timed_y:
            cur = self._current()
            mid = r.height() * 0.42
            for i, (_, text) in enumerate(self.timed):
                cy = mid + self._timed_y[i] - self.scroll
                lh = self._timed_h[i]
                if cy + lh < -10 or cy - lh > r.height() + 10:
                    continue
                dist = abs(i - cur)
                is_cur = i == cur
                is_hov = i == self._hover_idx
                f.setPixelSize(18 if is_cur else 16)
                f.setWeight(QFont.DemiBold if (is_cur or is_hov) else QFont.Medium)
                p.setFont(f)
                rr = QRectF(r.left() + 8, cy - lh * 0.5, max(20.0, r.width() - 16), lh)
                self._line_rects.append((i, rr))
                if is_hov and not is_cur:
                    hp = QPainterPath()
                    hp.addRoundedRect(rr.adjusted(-4, 2, 4, -2), 8, 8)
                    p.fillPath(hp, QColor(255, 255, 255, 16))
                c = QColor(self.accent if is_cur else theme.TEXT)
                c.setAlpha(255 if is_cur else (220 if is_hov else max(35, 160 - dist * 28)))
                if is_cur:
                    glow_text(p, rr, wrap_flags, text or "• • •", c, 50)
                else:
                    p.setPen(c)
                    p.drawText(rr, wrap_flags, text or "• • •")
        else:
            f.setPixelSize(15)
            p.setFont(f)
            p.setPen(QColor(theme.TEXT))
            opt = QTextOption(self.align)
            opt.setWrapMode(QTextOption.WordWrap)
            for i, line in enumerate(self.plain):
                y = self._plain_y[i] - self.scroll
                lh = self._plain_h[i]
                if y + lh > -10 and y < r.height() + 10:
                    p.drawText(QRectF(8, y, max(20.0, r.width() - 16), lh), line, opt)

        fade = QLinearGradient(r.topLeft(), r.bottomLeft())
        edge = min(0.18, 32 / max(1.0, r.height()))
        fade.setColorAt(0, QColor(0, 0, 0, 0))
        fade.setColorAt(edge, QColor(0, 0, 0, 255))
        fade.setColorAt(1 - edge, QColor(0, 0, 0, 255))
        fade.setColorAt(1, QColor(0, 0, 0, 0))
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.fillRect(r, fade)
        p.end()
        screen.drawImage(0, 0, img)
        if self.manual:
            self._live_pill(screen)

    def _live_pill(self, p: QPainter):
        f = theme.display_font(9, 1.5)
        text = "CLICK TO RETURN TO LIVE"
        box = self._live_pill_rect()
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
    size = max(16, int(size))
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
    f = theme.display_font(max(8, int(size * 0.14)), 2)
    p.setFont(f)
    p.setPen(QColor(255, 255, 255, 170))
    initials = "".join(w[0] for w in title.split()[:2] if w[:1].isalnum()) or "MUQ"
    p.drawText(img.rect(), Qt.AlignCenter, initials)
    p.end()
    return img


class CoverArt(QWidget):
    """Cover with rounded corners, glossy sheen, mirror reflection, 3D tilt, and accent radial glow."""

    clicked = Signal()

    def __init__(self, reflection: float = 0.22, tilt: bool = True, clickable: bool = False):
        super().__init__()
        self.image: QImage | None = None
        self.accent = QColor(theme.AQUA)
        self.reflection = reflection
        self._cache: tuple | None = None
        self.tilt_on = tilt
        self.clickable = clickable
        self.tilt = [0.0, 0.0, 0.0]
        self.target = [0.0, 0.0, 0.0]
        self.setMouseTracking(tilt or clickable)
        if clickable:
            self.setCursor(Qt.PointingHandCursor)
        self._anim = QTimer(self)
        self._anim.timeout.connect(self._ease)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(160, 160)

    def _y_offset(self, side: int) -> float:
        t = theme.active_theme()
        if t.id == "liquid_metal":
            return max(0.0, (self.height() - side) / 2.0)
        return 0.0

    def mouseReleaseEvent(self, e):
        if self.clickable and e.button() == Qt.LeftButton:
            side = self._side()
            x = (self.width() - side) / 2
            y = self._y_offset(side)
            if QRectF(x, y, side, side).contains(e.position()):
                self.clicked.emit()
                e.accept()
                return
        super().mouseReleaseEvent(e)

    def set_image(self, img: QImage | None):
        self.image = img
        self._cache = None
        self.update()

    def set_accent(self, c: QColor):
        self.accent = QColor(c)
        self.update()

    def resizeEvent(self, e):
        self._cache = None
        super().resizeEvent(e)

    def hideEvent(self, e):
        super().hideEvent(e)
        self._anim.stop()

    def _eff_reflection(self) -> float:
        if self.reflection <= 0:
            return 0.0
        return theme.active_theme().cover_reflection

    def _side(self) -> int:
        return int(min(self.width(), self.height() / (1 + self._eff_reflection())))

    def mouseMoveEvent(self, e):
        if not self.tilt_on:
            return
        side = self._side()
        if side <= 0:
            return
        cx, cy = self.width() / 2, side / 2
        self.target = [
            max(-1.0, min(1.0, (e.position().x() - cx) / (side / 2))),
            max(-1.0, min(1.0, (e.position().y() - cy) / (side / 2))),
            1.0,
        ]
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
        t = theme.active_theme()
        eff_refl = self._eff_reflection()
        full_h = max(1, int(side * (1 + eff_refl)))
        px = QPixmap(max(1, int(side * ratio)), max(1, int(full_h * ratio)))
        px.fill(Qt.transparent)
        px.setDevicePixelRatio(ratio)
        p = QPainter(px)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = QRectF(0, 0, side, side)
        rad = 10 if not t.glossy else (18 if t.id in ("liquid_metal", "pink") else 14)
        clip = QPainterPath()
        clip.addRoundedRect(rect.adjusted(1, 1, -1, -1), rad, rad)
        img = self.image if self.image is not None and not self.image.isNull() else placeholder_cover("x", 512, "")
        p.save()
        p.setClipPath(clip)
        p.drawImage(rect, img)
        if t.cover_gloss:
            sheen = QLinearGradient(0, 0, side * 0.6, side)
            sheen.setColorAt(0, QColor(255, 255, 255, 76 if t.is_light else 65))
            sheen.setColorAt(0.35, QColor(255, 255, 255, 14))
            sheen.setColorAt(0.36, QColor(255, 255, 255, 0))
            p.fillRect(rect, sheen)
        p.restore()
        rim_c = QColor(255, 255, 255, 200 if t.is_light else (26 if not t.glossy else 60))
        p.setPen(QPen(rim_c, 1.5 if t.id == "pink" else 1.2))
        p.drawPath(clip)
        refl_h = side * eff_refl
        if refl_h >= 2.0:
            refl = QImage(max(1, int(side * ratio)), max(1, int(refl_h * ratio)), QImage.Format_ARGB32_Premultiplied)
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
            fade.setColorAt(0, QColor(0, 0, 0, 75 if t.is_light else 90))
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
        t = theme.active_theme()
        ratio = self.devicePixelRatioF()
        key = (side, ratio, id(self.image), t.id)
        if self._cache is None or self._cache[0] != key:
            self._cache = (key, self._render(side, ratio))
        p = QPainter(self)
        x = (self.width() - side) / 2
        y = self._y_offset(side)
        if t.glossy:
            glow = QRadialGradient(QPointF(self.width() / 2, y + side / 2), side * 0.75)
            glow.setColorAt(0, shade(self.accent, 28 if t.is_light else 34))
            glow.setColorAt(1, shade(self.accent, 0))
            p.fillRect(self.rect(), glow)
        tx, ty, amt = self.tilt
        if amt > 0.002:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            c = QPointF(self.width() / 2, y + side / 2)
            tr = QTransform()
            tr.translate(c.x(), c.y())
            tr.rotate(tx * (5 if not t.glossy else 9), Qt.YAxis, 2200)
            tr.rotate(-ty * (5 if not t.glossy else 9), Qt.XAxis, 2200)
            tr.scale(1 + 0.015 * amt, 1 + 0.015 * amt)
            tr.translate(-c.x(), -c.y())
            p.setTransform(tr)
        p.drawPixmap(QPointF(x, y), self._cache[1])
        if amt > 0.002:
            if t.cover_gloss:
                clip = QPainterPath()
                clip.addRoundedRect(QRectF(x + 1, y + 1, side - 2, side - 2), 14, 14)
                hl = QRadialGradient(QPointF(x + (tx + 1) / 2 * side, y + (ty + 1) / 2 * side), side * 0.8)
                hl.setColorAt(0, QColor(255, 255, 255, int(60 * amt)))
                hl.setColorAt(1, QColor(255, 255, 255, 0))
                p.fillPath(clip, hl)
            if self.clickable and side >= 180:
                p.save()
                p.setRenderHint(QPainter.Antialiasing)
                p.setRenderHint(QPainter.TextAntialiasing)
                f = theme.body_font(11, QFont.DemiBold)
                p.setFont(f)
                hint = "Up Next  ›"
                tw = QFontMetrics(f).horizontalAdvance(hint)
                pw, ph = tw + 22, 26
                pill = QRectF(x + side - pw - 12, y + side - ph - 12, pw, ph)
                pp = QPainterPath()
                pp.addRoundedRect(pill, ph / 2, ph / 2)
                p.fillPath(pp, QColor(255, 255, 255, int(220 * amt)) if t.is_light else QColor(10, 14, 20, int(195 * amt)))
                p.setPen(QPen(QColor(t.edge) if t.is_light else QColor(255, 255, 255, int(90 * amt)), 1))
                p.drawPath(pp)
                p.setPen(QColor(t.text) if t.is_light else QColor(235, 242, 250, int(235 * amt)))
                p.drawText(pill, Qt.AlignCenter, hint)
                p.restore()


def _fmt_ms(ms: int) -> str:
    s = max(0, int(ms // 1000))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


class SeekBar(QSlider):
    """Custom-painted 2006 Apple Aqua machined-glass scrubber with zero groove-bleed and hover timestamp."""

    seeked = Signal(int)

    def __init__(self):
        super().__init__(Qt.Horizontal)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setFixedHeight(20)
        self._dragging = False
        self._hovered = False
        self._accent = QColor(theme.AQUA)

    def set_accent(self, c: QColor):
        self._accent = QColor(c)
        self.update()

    def _pad(self) -> float:
        return 7.0

    def _val_at(self, x: float) -> int:
        lo, hi = self.minimum(), self.maximum()
        if hi <= lo:
            return lo
        pad = self._pad()
        span = max(1.0, self.width() - pad * 2)
        frac = max(0.0, min(1.0, (x - pad) / span))
        return int(round(lo + frac * (hi - lo)))

    def enterEvent(self, e):
        self._hovered = True
        self.update()
        super().enterEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._dragging = True
            self.setSliderDown(True)
            v = self._val_at(e.position().x())
            self.setValue(v)
            self.update()
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.maximum() > self.minimum():
            v = self._val_at(e.position().x())
            if self._dragging:
                self.setValue(v)
                self.update()
            tip_pos = self.mapToGlobal(QPoint(int(e.position().x()), -26))
            QToolTip.showText(tip_pos, _fmt_ms(v), self)
        if self._dragging:
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            v = self._val_at(e.position().x())
            self.setValue(v)
            self.setSliderDown(False)
            self.seeked.emit(v)
            self.update()
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def leaveEvent(self, e):
        self._hovered = False
        QToolTip.hideText()
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        t = theme.active_theme()
        pad = self._pad()
        w = max(2.0, self.width() - pad * 2)
        cy = self.height() / 2.0
        th = 4.0 if not t.glossy else 5.0
        track = QRectF(pad, cy - th / 2.0, w, th)

        # Recessed groove adapted to light/dark theme
        tp = QPainterPath()
        tp.addRoundedRect(track, th / 2.0, th / 2.0)
        p.fillPath(tp, QColor(0, 0, 0, 42) if t.is_light else QColor(4, 7, 11, 200))
        p.setPen(QPen(QColor(255, 255, 255, 190) if t.is_light else QColor(255, 255, 255, 28), 1))
        p.drawPath(tp)

        lo, hi = self.minimum(), self.maximum()
        frac = (self.value() - lo) / (hi - lo) if hi > lo else 0.0
        frac = max(0.0, min(1.0, frac))
        kx = pad + frac * w

        fill_col = QColor(t.accent) if (t.is_light or not t.glossy) else self._accent
        if kx > pad + 1.0:
            fill = QRectF(pad, cy - th / 2.0, kx - pad, th)
            fp = QPainterPath()
            fp.addRoundedRect(fill, th / 2.0, th / 2.0)
            g = QLinearGradient(fill.left(), 0, fill.right(), 0)
            g.setColorAt(0.0, fill_col.darker(125))
            g.setColorAt(1.0, fill_col.lighter(120))
            p.fillPath(fp, g)

        # Theme-specific scrubber knob
        rad = 6.5 if (self._hovered or self._dragging) else (5.5 if not t.glossy else 6.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 55 if t.is_light else 115))
        p.drawEllipse(QPointF(kx, cy + 1.2), rad, rad)

        if not t.glossy:
            p.setBrush(QColor("#ffffff" if (self._hovered or self._dragging) else "#dce0e6"))
            p.setPen(QPen(QColor(0, 0, 0, 90), 1))
            p.drawEllipse(QPointF(kx, cy), rad, rad)
        else:
            kg = QRadialGradient(kx - rad * 0.3, cy - rad * 0.35, rad * 1.6)
            if t.id == "pink":
                kg.setColorAt(0.0, QColor("#ffffff"))
                kg.setColorAt(0.55, QColor("#ffd2e8"))
                kg.setColorAt(1.0, QColor("#e373aa"))
            elif t.id == "aero":
                kg.setColorAt(0.0, QColor("#ffffff"))
                kg.setColorAt(0.55, QColor("#c9f2ff"))
                kg.setColorAt(1.0, QColor("#3fa6dc"))
            else:
                kg.setColorAt(0.0, QColor("#ffffff"))
                kg.setColorAt(0.45, QColor("#d5dee8" if (self._hovered or self._dragging) else "#c2ccd8"))
                kg.setColorAt(1.0, QColor("#535f6e"))
            p.setBrush(kg)
            p.setPen(QPen(QColor(t.edge), 1))
            p.drawEllipse(QPointF(kx, cy), rad, rad)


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


class LiquidChromePod(QWidget):
    """Sculpted 3D rounded brushed-silver liquid metal capsule container (Liquid Metal theme)."""

    def __init__(self, radius: float = 28.0, pill: bool = False):
        super().__init__()
        self._radius = radius
        self._pill = pill

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(3, 3, -3, -4)
        rad = min(r.height() / 2.0, r.width() / 2.0) if self._pill else min(self._radius, r.height() / 2.0, r.width() / 2.0)

        # Soft 3D outer drop shadow
        for expand, dy, alpha in ((3.0, 4.0, 28), (1.5, 2.5, 42)):
            sp = QPainterPath()
            sp.addRoundedRect(r.adjusted(-expand, dy, expand, dy + expand * 0.5), rad + expand * 0.3, rad + expand * 0.3)
            p.fillPath(sp, QColor(0, 0, 0, alpha))

        # Sculpted 3D cylindrical liquid-metal body (softer sheen on small pills so text stays crisp)
        body = QPainterPath()
        body.addRoundedRect(r, rad, rad)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        if self._pill and r.height() < 42.0:
            g.setColorAt(0.0, QColor("#f8fbff"))
            g.setColorAt(0.45, QColor("#e3eaf2"))
            g.setColorAt(0.85, QColor("#cfd8e4"))
            g.setColorAt(1.0, QColor("#eef3f9"))
        else:
            g.setColorAt(0.0, QColor("#f7fafe"))
            g.setColorAt(0.18, QColor("#e2e8f0"))
            g.setColorAt(0.49, QColor("#c6d0dd"))
            g.setColorAt(0.53, QColor("#aeb9c8"))
            g.setColorAt(0.86, QColor("#d1dae5"))
            g.setColorAt(1.0, QColor("#eef3f9"))
        p.fillPath(body, g)

        # Upper curved metallic specular sheen
        gloss = QPainterPath()
        gr = QRectF(r.left() + rad * 0.35, r.top() + 3, max(0.0, r.width() - rad * 0.7), min(22.0, r.height() * 0.34))
        gloss.addRoundedRect(gr, gr.height() / 2.0, gr.height() / 2.0)
        gg = QLinearGradient(gr.topLeft(), gr.bottomLeft())
        gg.setColorAt(0.0, QColor(255, 255, 255, 195))
        gg.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillPath(gloss, gg)

        # Double metallic chrome rim
        p.setPen(QPen(QColor("#697585"), 1.3))
        p.drawPath(body)
        inner = QPainterPath()
        inner.addRoundedRect(r.adjusted(1.5, 1.5, -1.5, -1.5), max(2.0, rad - 1.5), max(2.0, rad - 1.5))
        p.setPen(QPen(QColor(255, 255, 255, 170), 1.1))
        p.drawPath(inner)


class LiquidMergedConsole(QWidget):
    """3D rounded liquid-metal timeline bar physically merged with 3 protruding chrome spheres at center."""

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = float(self.width()), float(self.height())
        if w < 60 or h < 40:
            return
        bar_h = min(46.0, h * 0.50)
        bar_r = QRectF(4.0, 4.0, w - 8.0, bar_h)
        cx = w / 2.0
        cy_main = h - 38.0
        r_big = 36.0
        r_side = 27.0

        # Build ONE continuous merged blobject silhouette (timeline capsule + 3 bottom spheres)
        bar_path = QPainterPath()
        bar_path.addRoundedRect(bar_r, bar_h / 2.0, bar_h / 2.0)
        s_center = QPainterPath()
        s_center.addEllipse(QPointF(cx, cy_main), r_big, r_big)
        s_left = QPainterPath()
        s_left.addEllipse(QPointF(cx - 56.0, cy_main - 4.0), r_side, r_side)
        s_right = QPainterPath()
        s_right.addEllipse(QPointF(cx + 56.0, cy_main - 4.0), r_side, r_side)
        merged = bar_path.united(s_center).united(s_left).united(s_right)

        # Soft outer shadow
        p.save()
        p.translate(0, 3.5)
        p.fillPath(merged, QColor(0, 0, 0, 58))
        p.restore()

        # Seamless 3D brushed silver metallic fill across the whole merged silhouette
        g = QLinearGradient(0, 4.0, 0, h)
        g.setColorAt(0.0, QColor("#ffffff"))
        g.setColorAt(0.24, QColor("#d5dde8"))
        g.setColorAt(0.50, QColor("#aeb9c9"))
        g.setColorAt(0.78, QColor("#ced7e3"))
        g.setColorAt(1.0, QColor("#edf2f8"))
        p.fillPath(merged, g)

        # Top bar specular highlight strip
        gloss = QPainterPath()
        gr = QRectF(bar_r.left() + 24.0, bar_r.top() + 3.0, max(0.0, bar_r.width() - 48.0), bar_h * 0.40)
        gloss.addRoundedRect(gr, gr.height() / 2.0, gr.height() / 2.0)
        gg = QLinearGradient(gr.topLeft(), gr.bottomLeft())
        gg.setColorAt(0.0, QColor(255, 255, 255, 200))
        gg.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillPath(gloss, gg)

        p.setPen(QPen(QColor("#5f6b7c"), 1.4))
        p.drawPath(merged)


class PolaroidCoverFrame(QWidget):
    """Cute creamy-white Polaroid / sticker diary frame around the album art (Pink theme)."""

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(6, 10, -6, -6)
        # Soft pastel rose shadow
        for expand, dy, alpha in ((4.0, 5.0, 22), (2.0, 3.0, 36)):
            sp = QPainterPath()
            sp.addRoundedRect(r.adjusted(-expand, dy, expand, dy + expand * 0.5), 22, 22)
            p.fillPath(sp, QColor(215, 105, 160, alpha))
        card = QPainterPath()
        card.addRoundedRect(r, 20, 20)
        p.fillPath(card, QColor(255, 255, 255, 248))
        p.setPen(QPen(QColor("#f2a8cc"), 1.6))
        p.drawPath(card)
        # Dashed inner stitch border like a kawaii scrapbook page
        inner = QPainterPath()
        inner.addRoundedRect(r.adjusted(6, 6, -6, -6), 15, 15)
        pen = QPen(QColor(242, 145, 194, 155), 1.1, Qt.DashLine)
        p.setPen(pen)
        p.drawPath(inner)
        # Cute pastel pink masking tape strip across top center
        tape = QRectF(r.center().x() - 36, r.top() - 7, 72, 16)
        tp = QPainterPath()
        tp.addRoundedRect(tape, 4, 4)
        p.fillPath(tp, QColor(255, 178, 214, 195))
        p.setPen(QPen(QColor(255, 255, 255, 190), 1))
        p.drawPath(tp)
        # Tiny decorative SVG strawberry in bottom-right corner of Polaroid frame
        sb = theme.icon_pixmap("strawberry", "#f24495", 20, self.devicePixelRatioF())
        p.drawPixmap(QPointF(r.right() - 28, r.bottom() - 28), sb)
