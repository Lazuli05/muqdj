"""Frutiger Aero: sunlit sky over glossy green hills, floating bubbles and light swooshes.
Panels are real frosted glass (the scenery behind them, blurred), tabs are gel pills, and the
transport is a glowing orb sitting in a glass capsule."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap

from .. import theme
from .base import Skin, beat_cells, box, colour_label
from .paint import blur_image, bubble, hgrad, qc, radial, rrect, shadow, star4, vgrad

INK = QColor("#08324d")
SUB = QColor("#2b6584")
GEL = [(0, "#d9fbff"), (0.45, "#5fd0f5"), (0.5, "#16a6e6"), (1, "#7fe6ff")]
GREEN = [(0, "#e4ffd6"), (0.45, "#7fdc62"), (0.5, "#36b53a"), (1, "#9cf07a")]


class AeroSkin(Skin):
    id = "aero"
    nav = "top"
    top_height = 64
    minibar_height = 88
    seek_height = 24
    beat_height = 30
    volume_size = (104, 24)
    cover_reflection = 0.16
    cover_valign = "top"

    def __init__(self):
        super().__init__()
        self._blur: tuple | None = None

    def frame_ink(self, kind):
        return QColor(INK), QColor(SUB)

    def paint_backdrop(self, p, r):
        w, h = r.width(), r.height()
        p.fillRect(r, vgrad(0, h, [(0, "#9fe2ff"), (0.35, "#c8f1ff"), (0.62, "#e9fbff"), (1, "#bfeaff")]))
        sun = QPointF(w * 0.12, h * 0.02)
        p.save()
        for i in range(14):
            a = math.radians(-8 + i * 7.5)
            ray = QPainterPath()
            ray.moveTo(sun)
            L = max(w, h) * 1.3
            ray.lineTo(sun.x() + math.cos(a - 0.03) * L, sun.y() + math.sin(a - 0.03) * L)
            ray.lineTo(sun.x() + math.cos(a + 0.03) * L, sun.y() + math.sin(a + 0.03) * L)
            ray.closeSubpath()
            p.fillPath(ray, radial(sun, L * 0.6, [(0, qc("#ffffff", 70)), (1, qc("#ffffff", 0))]))
        p.restore()
        p.fillRect(r, radial(sun, w * 0.45, [(0, qc("#ffffff", 230)), (0.3, qc("#ffffff", 90)), (1, qc("#ffffff", 0))]))
        for cx, cy, rw, rh, a in ((0.62, 0.16, 0.22, 0.06, 110), (0.82, 0.24, 0.16, 0.045, 90), (0.36, 0.3, 0.14, 0.04, 70)):
            c = QPointF(w * cx, h * cy)
            p.setPen(Qt.NoPen)
            p.setBrush(radial(c, w * rw, [(0, qc("#ffffff", a)), (1, qc("#ffffff", 0))]))
            p.drawEllipse(c, w * rw, h * rh * 2.2)
        back = QPainterPath()
        back.moveTo(0, h * 0.74)
        back.cubicTo(w * 0.25, h * 0.6, w * 0.55, h * 0.66, w * 0.78, h * 0.7)
        back.cubicTo(w * 0.9, h * 0.72, w * 0.97, h * 0.68, w, h * 0.66)
        back.lineTo(w, h)
        back.lineTo(0, h)
        back.closeSubpath()
        p.fillPath(back, vgrad(h * 0.6, h, [(0, "#a9e98a"), (0.3, "#5cc24a"), (1, "#2c8f3a")]))
        front = QPainterPath()
        front.moveTo(0, h * 0.86)
        front.cubicTo(w * 0.3, h * 0.76, w * 0.6, h * 0.9, w, h * 0.8)
        front.lineTo(w, h)
        front.lineTo(0, h)
        front.closeSubpath()
        p.fillPath(front, vgrad(h * 0.76, h, [(0, "#c5f59a"), (0.25, "#6fd34f"), (1, "#249b33")]))
        p.save()
        p.setClipPath(front)
        p.fillRect(QRectF(0, h * 0.74, w, h * 0.08), vgrad(h * 0.74, h * 0.82, [(0, qc("#ffffff", 120)), (1, qc("#ffffff", 0))]))
        p.restore()
        for k, (y0, amp, alpha, width) in enumerate(((0.52, 0.12, 150, 3.0), (0.58, 0.1, 110, 2.0), (0.47, 0.08, 80, 7.0))):
            sw = QPainterPath()
            sw.moveTo(-20, h * (y0 + amp))
            sw.cubicTo(w * 0.3, h * (y0 - amp), w * 0.6, h * (y0 + amp * 1.4), w + 20, h * (y0 - amp * 0.4))
            p.setPen(QPen(hgrad(0, w, [(0, qc("#ffffff", 0)), (0.4, qc("#ffffff", alpha)), (1, qc("#ffffff", 10))]),
                          width, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawPath(sw)
        for fx, fy, fr, a in ((0.06, 0.5, 36, 0.9), (0.14, 0.64, 16, 0.8), (0.985, 0.52, 40, 0.85), (0.88, 0.32, 18, 0.8),
                              (0.97, 0.46, 12, 0.7), (0.44, 0.08, 14, 0.7), (0.52, 0.6, 22, 0.6),
                              (0.78, 0.55, 10, 0.6)):
            bubble(p, QPointF(w * fx, h * fy), fr, a)
        for fx, fy, s in ((0.18, 0.1, 7), (0.9, 0.62, 6), (0.6, 0.06, 5)):
            p.fillPath(star4(QPointF(w * fx, h * fy), s), qc("#ffffff", 220))

    def _blurred(self, win: QWidget) -> tuple[QPixmap, float] | None:
        dpr = win.devicePixelRatioF()
        key = (win.width(), win.height(), round(dpr, 2))
        if self._blur is None or self._blur[0] != key:
            base = self.backdrop_pixmap(win.width(), win.height(), dpr).toImage()
            img = blur_image(base, 14)
            px = QPixmap.fromImage(img)
            px.setDevicePixelRatio(dpr)
            self._blur = (key, px)
        return self._blur[1], dpr

    def glass(self, p: QPainter, w, r: QRectF, rad: float, tint: int = 120, lift: bool = True):
        path = rrect(r, rad)
        if lift:
            shadow(p, r, rad, 12, 6, QColor(0, 60, 110, 70))
        win = w.window()
        bl = self._blurred(win)
        if bl is not None:
            px, dpr = bl
            off = w.mapTo(win, r.topLeft().toPoint())
            p.save()
            p.setClipPath(path)
            p.drawPixmap(r.topLeft(), px, QRectF(off.x() * dpr, off.y() * dpr, r.width() * dpr, r.height() * dpr))
            p.restore()
        p.fillPath(path, vgrad(r.top(), r.bottom(), [(0, qc("#ffffff", tint + 60)), (0.5, qc("#ffffff", tint)),
                                                     (0.52, qc("#eafaff", tint - 25)), (1, qc("#ffffff", tint + 30))]))
        gl = QRectF(r.left() + 2, r.top() + 2, r.width() - 4, min(r.height() * 0.42, 60))
        p.fillPath(rrect(gl, min(rad - 2, gl.height() / 2)), vgrad(gl.top(), gl.bottom(), [(0, qc("#ffffff", 150)),
                                                                                           (1, qc("#ffffff", 0))]))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(qc("#ffffff", 240), 1.4))
        p.drawPath(path)
        p.setPen(QPen(qc("#3aa6d8", 90), 1))
        p.drawPath(rrect(r.adjusted(-1, -1, 1, 1), rad + 1))

    def frame_card(self, p, w, r):
        self.glass(p, w, r.adjusted(6, 4, -6, -10), w.opts.get("radius", 22), w.opts.get("tint", 110))

    frame_queue = frame_card

    def frame_nav_top(self, p, w, r):
        rr = r.adjusted(14, 8, -14, -2)
        self.glass(p, w, rr, rr.height() / 2, 95)

    def nav_button_size(self, b):
        fm = QFontMetrics(theme.body_font(13, QFont.DemiBold))
        return fm.horizontalAdvance(b.label) + 54, 38

    def nav_button(self, p, b):
        r = QRectF(b.rect()).adjusted(2, 2, -2, -2)
        path = rrect(r, r.height() / 2)
        if b.isChecked():
            shadow(p, r, r.height() / 2, 6, 2, QColor(0, 110, 180, 110))
            p.fillPath(path, vgrad(r.top(), r.bottom(), GEL))
            p.fillPath(rrect(QRectF(r.left() + 4, r.top() + 2, r.width() - 8, r.height() * 0.45), r.height() * 0.22),
                       vgrad(r.top(), r.center().y(), [(0, qc("#ffffff", 220)), (1, qc("#ffffff", 40))]))
            p.fillPath(path, radial(QPointF(r.center().x(), r.bottom()), r.width() * 0.5,
                                    [(0, qc("#b9ffef", 150)), (1, qc("#b9ffef", 0))]))
            p.setPen(QPen(QColor("#0b7fbf"), 1))
            p.drawPath(path)
            fg = QColor("#03324f")
        else:
            if b.hover:
                p.fillPath(path, radial(r.center(), r.width() * 0.6, [(0, qc("#ffffff", 170)), (1, qc("#ffffff", 30))]))
                p.setPen(QPen(qc("#ffffff", 230), 1))
                p.drawPath(path)
            fg = INK
        self.nav_content(p, b, r, fg, QColor("#03324f") if b.isChecked() else QColor("#0c86c9"), 16,
                         theme.body_font(13, QFont.DemiBold), align_left=False)

    def style_nav(self, win):
        super().style_nav(win)
        win._top_logo.setPixmap(theme.icon_pixmap(win._brand_icon, "#0c86c9", 26))
        win._top_brand.setFont(theme.body_font(17, QFont.Light))
        win._top_nav_layout.setContentsMargins(34, 6, 34, 0)

    def gel_ball(self, p, c: QPointF, rad: float, stops, hover=False, down=False, ring=True):
        if ring:
            p.setPen(Qt.NoPen)
            p.setBrush(radial(c, rad * 1.45, [(0.62, qc("#7fe6ff", 150 if hover else 90)), (1, qc("#7fe6ff", 0))]))
            p.drawEllipse(c, rad * 1.45, rad * 1.45)
        shadow(p, QRectF(c.x() - rad, c.y() - rad, rad * 2, rad * 2), rad, rad * 0.3, rad * 0.12,
               QColor(0, 70, 120, 120), True)
        body = QRectF(c.x() - rad, c.y() - rad, rad * 2, rad * 2)
        p.setPen(QPen(QColor("#0a6ea8"), 1.2))
        p.setBrush(radial(QPointF(c.x(), c.y() + rad * 0.6), rad * 1.3,
                          [(0, QColor(stops[-1][1]) if not down else QColor(stops[1][1])), (0.5, QColor(stops[2][1])),
                           (1, QColor(stops[2][1]).darker(140))]))
        p.drawEllipse(body)
        hl = QRectF(c.x() - rad * 0.7, c.y() - rad * 0.94, rad * 1.4, rad * 0.9)
        p.setPen(Qt.NoPen)
        p.setBrush(vgrad(hl.top(), hl.bottom(), [(0, qc("#ffffff", 240 if not down else 120)), (1, qc("#ffffff", 25))]))
        p.drawEllipse(hl)
        p.setBrush(radial(QPointF(c.x(), c.y() + rad * 0.75), rad * 0.6, [(0, qc("#d6fff5", 170)), (1, qc("#d6fff5", 0))]))
        p.drawEllipse(QPointF(c.x(), c.y() + rad * 0.62), rad * 0.62, rad * 0.32)

    def button(self, p, b):
        r = QRectF(b.rect())
        on, down, hover, en = b.isChecked(), b.isDown(), b.hover, b.isEnabled()
        if b.role == "play":
            c = r.center()
            rad = min(r.width(), r.height()) / 2 - 6
            if self.kick > 0.05:
                p.setPen(Qt.NoPen)
                p.setBrush(radial(c, rad * 1.6, [(0.6, qc("#9ff0ff", int(200 * self.kick))), (1, qc("#9ff0ff", 0))]))
                p.drawEllipse(c, rad * 1.6, rad * 1.6)
            self.gel_ball(p, c, rad, GEL, hover, down)
            self.draw_icon(p, b, r, QColor("#ffffff"), 0.36)
            return
        if b.role == "skip":
            c = r.center()
            rad = min(r.width(), r.height()) / 2 - 3
            bubble(p, c, rad, 1.0 if not hover else 1.0, "#2ab7f0")
            p.setPen(QPen(qc("#0a6ea8", 120), 1))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(c, rad, rad)
            self.draw_icon(p, b, r, QColor("#075b8c"), 0.42)
            return
        rr = r.adjusted(2, 3, -2, -3)
        if b.text():
            path = rrect(rr, rr.height() / 2)
            shadow(p, rr, rr.height() / 2, 4, 2, QColor(0, 80, 140, 70))
            if on:
                p.fillPath(path, vgrad(rr.top(), rr.bottom(), GREEN))
                p.setPen(QPen(QColor("#2b8a2f"), 1))
            else:
                p.fillPath(path, vgrad(rr.top(), rr.bottom(), [(0, qc("#ffffff", 235)), (0.5, qc("#f0fbff", 190)),
                                                               (0.52, qc("#d4f2ff", 180)), (1, qc("#ffffff", 220))]))
                p.setPen(QPen(qc("#4fb6e2", 200), 1))
            p.drawPath(path)
            fg = QColor("#ffffff") if on else INK
            self.draw_icon(p, b, rr, fg, 0.52)
            return
        c = rr.center()
        rad = min(rr.width(), rr.height()) / 2
        if on:
            self.gel_ball(p, c, rad, GREEN, hover, down, ring=False)
        else:
            bubble(p, c, rad, 1.0, "#5fd0f5" if hover else "#8fdcf7")
            p.setPen(QPen(qc("#2b93c9", 150), 1))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(c, rad, rad)
        fg = QColor("#ffffff") if on else (QColor("#7fb0c8") if not en else QColor("#0b5b88"))
        self.draw_icon(p, b, rr, fg, 0.5)

    def seek_geometry(self, s):
        return 12.0, s.width() - 24.0

    def _tube(self, p, s, h, knob):
        pad, w = self.seek_geometry(s)
        cy = s.height() / 2
        track = QRectF(pad - h / 2, cy - h / 2, w + h, h)
        path = rrect(track, h / 2)
        p.fillPath(path, vgrad(track.top(), track.bottom(), [(0, qc("#5d8fae", 120)), (1, qc("#ffffff", 200))]))
        kx = pad + s.fraction() * w
        if kx > pad:
            fill = QRectF(track.left() + 1, track.top() + 1, kx - track.left() + h / 2 - 1, h - 2)
            p.fillPath(rrect(fill, fill.height() / 2), hgrad(fill.left(), fill.right(), [(0, "#20b14a"), (1, "#16a6e6")]))
            p.fillPath(rrect(QRectF(fill.left() + 3, fill.top() + 1, fill.width() - 6, fill.height() * 0.45), 2),
                       qc("#ffffff", 160))
        p.setPen(QPen(qc("#ffffff", 230), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        bubble(p, QPointF(kx, cy), knob + (1 if s.hovered or s.dragging else 0), 1.0, "#16a6e6")
        p.setPen(QPen(qc("#0a6ea8", 160), 1))
        p.drawEllipse(QPointF(kx, cy), knob, knob)

    def seek(self, p, s):
        self._tube(p, s, 8, 9)

    def volume(self, p, v):
        self._tube(p, v, 6, 8)

    def cover(self, p, img, box_):
        r = box_.adjusted(10, 8, -10, -12)
        p.fillRect(box_, radial(r.center(), r.width() * 0.75, [(0.6, qc("#ffffff", 150)), (1, qc("#ffffff", 0))]))
        shadow(p, r, 14, 14, 8, QColor(0, 70, 120, 110))
        clip = rrect(r, 14)
        p.save()
        p.setClipPath(clip)
        p.drawImage(r, img)
        p.fillRect(QRectF(r.left(), r.top(), r.width(), r.height() * 0.46),
                   vgrad(r.top(), r.top() + r.height() * 0.46, [(0, qc("#ffffff", 80)), (1, qc("#ffffff", 8))]))
        p.restore()
        p.setPen(QPen(qc("#ffffff", 240), 2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(clip)

    def cover_reflection_paint(self, p, img, box_, area, radius=14, strength=90, inset=0.0):
        super().cover_reflection_paint(p, img, box_.adjusted(10, 8, -10, -12), area, 14, 55, 0)

    def cover_hint_inset(self, side):
        return 24

    def frame_console(self, p, w, r):
        rr = r.adjusted(20, 6, -20, -14)
        self.glass(p, w, rr, 30, 105)
        page = w.opts.get("page")
        if page is None:
            return
        tr = page.transport
        if tr.back.isVisible() and tr.next.isVisible():
            a = QPointF(tr.back.mapTo(w, tr.back.rect().center()))
            b = QPointF(tr.next.mapTo(w, tr.next.rect().center()))
            h = tr.back.height() + 10
            cap = QRectF(a.x() - h / 2, a.y() - h / 2, b.x() - a.x() + h, h)
            path = rrect(cap, h / 2)
            shadow(p, cap, h / 2, 6, 3, QColor(0, 70, 120, 80))
            p.fillPath(path, vgrad(cap.top(), cap.bottom(), [(0, qc("#ffffff", 230)), (0.5, qc("#e6f8ff", 200)),
                                                              (0.52, qc("#bfeaff", 200)), (1, qc("#f2fcff", 230))]))
            p.setPen(QPen(qc("#3aa6d8", 200), 1.2))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)

    def frame_minibar(self, p, w, r):
        rr = r.adjusted(16, 6, -16, -12)
        self.glass(p, w, rr, rr.height() / 2, 110)

    def style_now_playing(self, page, compact):
        page.title.setFont(theme.title_font(28 if compact else 40, QFont.Light))
        page.artist_btn.setFont(theme.body_font(17 if compact else 20, QFont.DemiBold))
        page.album_btn.setFont(theme.body_font(14))
        for w_ in (page.specs_lbl, page.dj_match_lbl):
            w_.setFont(theme.body_font(11))
        for w_ in (page.pos, page.dur):
            w_.setFont(theme.body_font(12, QFont.DemiBold))
        colour_label(page.title, INK)
        colour_label(page.artist_btn, "#0a86c4")
        colour_label(page.album_btn, SUB)
        colour_label(page.specs_lbl, SUB)
        colour_label(page.dj_match_lbl, "#1f9a3a")
        colour_label(page.pos, INK)
        colour_label(page.dur, SUB)

    def style_accent(self, page, c):
        colour_label(page.artist_btn, "#0a86c4")

    def vis_colours(self):
        return QColor("#16a6e6"), QColor("#7fdc62")

    def beat(self, p, m):
        r = QRectF(m.rect()).adjusted(0, 1, 0, -1)
        for side, k, c, pitch, on in beat_cells(m, r, 9, 18, 6):
            base = min(pitch * 0.32, r.height() * 0.2)
            rad = base * (1.0 + 0.9 * on)
            if on > 0:
                p.setPen(Qt.NoPen)
                p.setBrush(radial(c, rad * 2.2, [(0, qc("#7fe6ff", int(120 * on))), (1, qc("#7fe6ff", 0))]))
                p.drawEllipse(c, rad * 2.2, rad * 2.2)
            bubble(p, c, rad, 0.55 + 0.45 * on, "#16a6e6" if k < 6 else "#36b53a")
        c = r.center()
        rad = r.height() * (0.28 + 0.14 * self.kick)
        self.gel_ball(p, c, rad, GEL, ring=False)

    def layout_player(self, page, holder, compact):
        from ..widgets import SkinFrame

        outer = box("v", parent=holder)
        body = box("h", (40, 24, 40, 4) if not compact else (20, 12, 20, 4), 30 if not compact else 14)
        page.cover.setMinimumSize(220, 220)
        body.addWidget(page.cover, 5)
        card = SkinFrame("card", radius=26, tint=105)
        cl = box("v", (36, 30, 36, 30), 0, card)
        cl.addLayout(self.info_block(page))
        cl.addSpacing(10)
        cl.addWidget(page.beat)
        page.beat.show()
        cl.addSpacing(6)
        page.vis.setFixedHeight(64 if not compact else 48)
        cl.addWidget(page.vis)
        cl.addSpacing(10)
        cl.addWidget(page.deck, 1)
        body.addWidget(card, 6)
        outer.addLayout(body, 1)
        console = SkinFrame("console")
        cl2 = box("v", (48, 16, 48, 24), 4, console)
        cl2.addLayout(self.seek_row(page, 12, 50))
        cl2.addWidget(page.transport)
        page.transport.show()
        console.opts["page"] = page
        outer.addWidget(console)

    def layout_minibar(self, mb, holder, compact):
        lay = box("h", (34, 12, 34, 18), 12, holder)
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
        mb.thumb.setStyleSheet("QToolButton { border: 2px solid rgba(255,255,255,230); border-radius: 9px; background: rgba(255,255,255,120); }"
                               "QToolButton:hover { border-color: #16a6e6; }")
        for w_ in (mb.pos, mb.dur):
            w_.setFont(theme.body_font(12, QFont.DemiBold))
            colour_label(w_, "#0a4a70")

    def icon_colour(self, name):
        return None

    def extra_qss(self):
        glass = ("qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(255,255,255,215), stop:0.5 rgba(255,255,255,160), "
                 "stop:0.52 rgba(225,247,255,150), stop:1 rgba(255,255,255,190))")
        gel = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #d9fbff, stop:0.45 #5fd0f5, stop:0.5 #16a6e6, stop:1 #7fe6ff)"
        return f"""
#Title {{ font-family: "Segoe UI"; font-weight: 300; font-size: 30px; color: #08324d; }}
#Sub, #Faint, #Crumb {{ color: #2b6584; }}
#Section {{ color: #0a86c4; font-family: "Segoe UI"; font-size: 11px; font-weight: 700; letter-spacing: 0.5px; }}
#Glass, #Popover, #WelcomeCard, #InspectorCard, #AppleCard, #AeroStageCard {{ background: {glass}; border: 1px solid rgba(255,255,255,240); border-radius: 20px; }}
QTableView, QTreeView, QListView {{ background: rgba(250,254,255,215); alternate-background-color: rgba(232,246,253,215);
    border: 1px solid rgba(255,255,255,240); border-radius: 18px; color: #08324d; }}
QHeaderView::section {{ background: rgba(255,255,255,120); color: #2b6584; border: none; border-bottom: 1px solid rgba(58,166,216,90); padding: 6px 10px; }}
QTableView::item:selected, QTreeView::item:selected {{ background: rgba(22,166,230,70); color: #08324d; }}
QListWidget::item {{ color: #08324d; }}
QListWidget::item:selected {{ background: {gel}; color: white; }}
QLineEdit {{ background: rgba(255,255,255,210); border: 1px solid rgba(58,166,216,160); border-radius: 15px; color: #08324d; }}
QLineEdit:focus {{ border: 2px solid #16a6e6; }}
QMenu {{ background: {glass}; border: 1px solid rgba(255,255,255,240); border-radius: 14px; }}
QMenu::item {{ color: #08324d; }}
QMenu::item:selected {{ background: {gel}; color: white; }}
QPushButton#Pill, QPushButton#MiniChip, QPushButton#SubTab, QPushButton#Seg, QPushButton#GhostPill, QPushButton#DbBadge {{
    background: {glass}; color: #08324d; border: 1px solid rgba(58,166,216,170); }}
QPushButton#Pill:checked, QPushButton#MiniChip:checked, QPushButton#SubTab:checked, QPushButton#Seg:checked,
QPushButton#GhostPill:checked, QPushButton#PillAqua {{ background: {gel}; color: white; border-color: #0b7fbf; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: {gel}; border-radius: 4px; }}
"""
