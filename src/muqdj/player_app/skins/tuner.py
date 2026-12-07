"""Tuner: a Y2K car head unit dressed for the office. Dark gunmetal, chamfered keys with
ice-blue illumination, a brushed faceplate console with a precision scale, and a rotary
volume knob. No fake LCDs; the light is in the keys, the knob ring and the trim."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QConicalGradient, QFont, QFontMetrics, QPainter, QPainterPath, QPen

from .. import theme
from .base import CoverColumn, Skin, box, colour_label
from .paint import brushed_tile, chamfer, hgrad, inner_shadow, qc, radial, rrect, shadow, vgrad

ICE = QColor("#5fdcff")
INK = QColor("#e6edf4")
SUB = QColor("#8a97a6")
KEY = [(0, "#3c444f"), (0.08, "#2c333c"), (0.55, "#1d2229"), (1, "#262c34")]
KEY_DOWN = [(0, "#15191e"), (1, "#22282f")]


def glow_icon(p: QPainter, b, rect: QRectF, colour: QColor, scale: float, lit: bool):
    isz = max(8, int(rect.height() * scale))
    dpr = b.devicePixelRatioF()
    pt = QPointF(round(rect.center().x() - isz / 2), round(rect.center().y() - isz / 2))
    if lit:
        halo = theme.icon_pixmap(b.icon_name, colour.name(), isz, dpr)
        p.setOpacity(0.28)
        for dx, dy in ((-1.5, 0), (1.5, 0), (0, -1.5), (0, 1.5), (-1, -1), (1, 1), (1, -1), (-1, 1)):
            p.drawPixmap(pt + QPointF(dx, dy), halo)
        p.setOpacity(1.0)
    p.drawPixmap(pt, theme.icon_pixmap(b.icon_name, colour.name(), isz, dpr))


class TunerSkin(Skin):
    id = "tuner"
    nav = "top"
    top_height = 58
    nav_full_labels = True
    minibar_height = 80
    beat_height = 40
    seek_height = 26
    volume_kind = "knob"
    volume_size = (58, 58)
    cover_valign = "top"
    accent_from_cover = False

    def frame_ink(self, kind):
        return QColor(INK), QColor(SUB)

    def paint_backdrop(self, p, r):
        w, h = r.width(), r.height()
        p.fillRect(r, vgrad(0, h, [(0, "#14181d"), (0.55, "#0c0e12"), (1, "#07080a")]))
        sheen = QPainterPath()
        sheen.moveTo(w * 0.38, 0)
        sheen.lineTo(w * 0.62, 0)
        sheen.lineTo(w * 0.34, h)
        sheen.lineTo(w * 0.1, h)
        sheen.closeSubpath()
        p.fillPath(sheen, hgrad(w * 0.1, w * 0.62, [(0, qc("#ffffff", 0)), (0.5, qc("#9fb4c8", 10)), (1, qc("#ffffff", 0))]))
        for k, (y0, y1, a) in enumerate(((0.78, 0.6, 60), (0.82, 0.66, 28))):
            line = QPainterPath()
            line.moveTo(-10, h * y0)
            line.cubicTo(w * 0.35, h * (y0 + 0.04), w * 0.65, h * y1, w + 10, h * (y1 - 0.06))
            p.setPen(QPen(hgrad(0, w, [(0, qc(ICE, 0)), (0.55, qc(ICE, a)), (1, qc(ICE, 0))]), 1.2))
            p.setBrush(Qt.NoBrush)
            p.drawPath(line)
        p.fillRect(r, radial(QPointF(w * 0.5, h * 0.45), w * 0.8, [(0, qc("#000000", 0)), (1, qc("#000000", 120))]))

    def page_overlay(self, p, page):
        if self.ambient is None:
            return
        r = QRectF(page.rect())
        cw = page.cover
        c = QPointF(cw.mapTo(page, cw.rect().center()))
        col = QColor(self.ambient.pixelColor(2, 2))
        h, s, v, _ = col.getHsv()
        col = QColor.fromHsv(max(0, h), min(255, s + 40), max(120, v))
        p.fillRect(r, radial(c, max(r.width(), r.height()) * 0.55, [(0, qc(col, 60)), (0.6, qc(col, 14)), (1, qc(col, 0))]))

    def key(self, p: QPainter, r: QRectF, down=False, hover=False, lit=False, cut: float = 5.0):
        path = chamfer(r, cut)
        shadow(p, r, cut, 4, 2, QColor(0, 0, 0, 150))
        p.fillPath(path, vgrad(r.top(), r.bottom(), KEY_DOWN if down else KEY))
        if hover and not down:
            p.fillPath(path, qc("#ffffff", 12))
        p.save()
        p.setClipPath(path)
        p.setPen(QPen(qc("#ffffff", 46 if not down else 10), 1))
        p.drawLine(QPointF(r.left() + cut, r.top() + 0.8), QPointF(r.right() - cut, r.top() + 0.8))
        if lit:
            p.fillRect(QRectF(r.left(), r.bottom() - 2.5, r.width(), 2.5), hgrad(r.left(), r.right(), [
                (0, qc(ICE, 0)), (0.5, qc(ICE, 230)), (1, qc(ICE, 0))]))
        p.restore()
        p.setPen(QPen(QColor("#07090b"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

    def frame_nav_top(self, p, w, r):
        p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#1a1f25"), (1, "#101317")]))
        p.setPen(QPen(QColor("#000000"), 1))
        p.drawLine(QPointF(r.left(), r.bottom() - 0.5), QPointF(r.right(), r.bottom() - 0.5))
        p.setPen(QPen(qc("#ffffff", 14), 1))
        p.drawLine(QPointF(r.left(), r.bottom() - 1.5), QPointF(r.right(), r.bottom() - 1.5))

    def nav_button_size(self, b):
        fm = QFontMetrics(theme.body_font(14, QFont.DemiBold))
        return fm.horizontalAdvance(b.label) + 50, 58

    def nav_button(self, p, b):
        r = QRectF(b.rect())
        on = b.isChecked()
        col = ICE if on else (QColor("#ffffff") if b.hover else QColor("#b4c0cc"))
        if on:
            p.fillRect(QRectF(r.left(), r.top(), r.width(), r.height()),
                       vgrad(r.top(), r.bottom(), [(0, qc(ICE, 0)), (1, qc(ICE, 26))]))
            p.fillRect(QRectF(r.left() + 8, r.bottom() - 3, r.width() - 16, 2),
                       hgrad(r.left(), r.right(), [(0, qc(ICE, 0)), (0.5, ICE), (1, qc(ICE, 0))]))
        isz = 16
        f = theme.body_font(14, QFont.DemiBold)
        fm = QFontMetrics(f)
        label = b.label
        tw = isz + 8 + fm.horizontalAdvance(label)
        x = r.center().x() - tw / 2
        glow_icon(p, b, QRectF(x, r.center().y() - isz / 2, isz, isz), col, 1.0, on)
        p.setFont(f)
        p.setPen(col)
        p.drawText(QRectF(x + isz + 8, r.top(), r.width(), r.height()), Qt.AlignVCenter | Qt.AlignLeft, label)

    def style_nav(self, win):
        super().style_nav(win)
        win._top_logo.setPixmap(theme.icon_pixmap(win._brand_icon, ICE.name(), 24))
        win._top_brand.setFont(theme.display_font(11, 2.0))
        colour_label(win._top_brand, INK)
        win._top_nav_layout.setContentsMargins(24, 0, 24, 0)
        win._top_lib_lbl.setFont(theme.display_font(8, 1.2))
        colour_label(win._top_lib_lbl, SUB)

    def frame_panel(self, p, w, r):
        rr = r.adjusted(1, 1, -1, -1)
        path = chamfer(rr, 14)
        p.fillPath(path, vgrad(rr.top(), rr.bottom(), [(0, qc("#1c2229", 215)), (1, qc("#0d1014", 225))]))
        p.save()
        p.setClipPath(path)
        p.fillRect(QRectF(rr.left(), rr.top(), rr.width(), 40), vgrad(rr.top(), rr.top() + 40, [
            (0, qc("#ffffff", 14)), (1, qc("#ffffff", 0))]))
        p.restore()
        p.setPen(QPen(QColor("#2a323c"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.fillRect(QRectF(rr.left() + 14, rr.top(), rr.width() * 0.35, 1.5),
                   hgrad(rr.left() + 14, rr.left() + 14 + rr.width() * 0.35, [(0, ICE), (1, qc(ICE, 0))]))

    def beat(self, p, m):
        r = QRectF(m.rect()).adjusted(2, 2, -2, -2)
        mid, cy = r.center().x(), r.center().y()
        n = 12
        gap = 44.0
        pad = 18.0
        pitch = (r.width() / 2 - gap - pad) / n
        hot = QColor("#ff4f8b")
        for side, sign in ((0, -1), (1, 1)):
            fill = float(m.level[side]) * n
            for k in range(n):
                h = r.height() * (0.34 + 0.62 * (k + 1) / n)
                x = mid + sign * (gap + (k + 0.5) * pitch)
                bw = max(3.0, pitch * 0.55)
                seg = QPainterPath()
                sk = 3.0
                seg.moveTo(x - bw / 2 + sk, cy - h / 2)
                seg.lineTo(x + bw / 2 + sk, cy - h / 2)
                seg.lineTo(x + bw / 2 - sk, cy + h / 2)
                seg.lineTo(x - bw / 2 - sk, cy + h / 2)
                seg.closeSubpath()
                on = max(0.0, min(1.0, fill - k))
                c = ICE if k < n * 0.75 else hot
                p.fillPath(seg, QColor("#141920"))
                if on > 0:
                    p.fillPath(seg, qc(c, int(255 * on)))
                    p.fillRect(QRectF(x - bw, cy - h / 2 - 2, bw * 2, h + 4), radial(QPointF(x, cy), h * 0.7, [
                        (0, qc(c, int(50 * on))), (1, qc(c, 0))]))
        f = theme.display_font(8, 1.6)
        p.setFont(f)
        p.setPen(SUB)
        p.drawText(QRectF(r.left(), r.top(), pad, r.height()), Qt.AlignCenter, "L")
        p.drawText(QRectF(r.right() - pad, r.top(), pad, r.height()), Qt.AlignCenter, "R")
        p.setPen(qc(ICE, 150 + int(105 * max(self.kick, self.snare))))
        p.drawText(QRectF(mid - gap, r.top(), gap * 2, r.height()), Qt.AlignCenter, "BEAT")

    def button(self, p, b):
        r = QRectF(b.rect())
        on, down, hover, en = b.isChecked(), b.isDown(), b.hover, b.isEnabled()
        if b.role == "play":
            rr = r.adjusted(2, 4, -2, -4)
            self.key(p, rr, down, hover, True, cut=9)
            ring = rrect(rr.adjusted(6, 6, -6, -6), 4)
            p.setPen(QPen(qc(ICE, 90 + int(150 * self.kick)), 1 + 1.5 * self.kick))
            p.drawPath(ring)
            glow_icon(p, b, rr, ICE, 0.42, True)
            return
        rr = r.adjusted(1, 3, -1, -3)
        if b.text():
            self.key(p, rr, down, hover, on, cut=5)
            fg = ICE if on else INK
            isz = int(rr.height() * 0.5)
            x = rr.left() + 10
            p.drawPixmap(QPointF(x, rr.center().y() - isz / 2),
                         theme.icon_pixmap(b.icon_name, fg.name(), isz, b.devicePixelRatioF()))
            p.setFont(theme.body_font(12, QFont.DemiBold))
            p.setPen(fg)
            p.drawText(QRectF(x + isz + 6, rr.top(), rr.width(), rr.height()), Qt.AlignVCenter | Qt.AlignLeft, b.text())
            return
        self.key(p, rr, down, hover, on, cut=5 if b.role != "skip" else 7)
        fg = ICE if on else (QColor("#5b6572") if not en else (QColor("#ffffff") if hover else QColor("#c9d2dc")))
        glow_icon(p, b, rr, fg, 0.5 if b.role == "skip" else 0.52, on)

    def seek_geometry(self, s):
        return 6.0, s.width() - 12.0

    def seek(self, p, s):
        pad, w = self.seek_geometry(s)
        cy = s.height() / 2 - 3
        track = QRectF(pad, cy - 2, w, 4)
        p.fillPath(rrect(track, 2), QColor("#05070a"))
        p.setPen(QPen(qc("#ffffff", 22), 1))
        p.drawLine(QPointF(track.left(), track.bottom() + 0.5), QPointF(track.right(), track.bottom() + 0.5))
        for i in range(41):
            x = pad + w * i / 40
            big = i % 10 == 0
            p.setPen(QPen(qc("#9aa6b4", 120 if big else 55), 1))
            p.drawLine(QPointF(x, cy + 5), QPointF(x, cy + (11 if big else 8)))
        kx = pad + s.fraction() * w
        if kx > pad:
            fill = QRectF(pad, cy - 1.5, kx - pad, 3)
            p.fillRect(fill, hgrad(fill.left(), fill.right(), [(0, qc(ICE, 120)), (1, ICE)]))
            p.fillRect(QRectF(pad, cy - 4, kx - pad, 8), hgrad(pad, kx, [(0, qc(ICE, 0)), (1, qc(ICE, 40))]))
        needle = QRectF(kx - 1.5, cy - 8, 3, 16)
        p.fillRect(needle.adjusted(-3, 0, 3, 0), qc(ICE, 50 if (s.hovered or s.dragging) else 30))
        p.fillRect(needle, QColor("#ffffff"))

    def volume(self, p, v):
        r = QRectF(v.rect())
        c = r.center()
        rad = min(r.width(), r.height()) / 2 - 2
        frac = v.fraction()
        start = 225.0
        span = 270.0
        for i in range(25):
            f = i / 24
            ang = math.radians(start - span * f)
            lit = f <= frac + 1e-6
            x1 = c.x() + math.cos(ang) * (rad - 1)
            y1 = c.y() - math.sin(ang) * (rad - 1)
            p.setPen(Qt.NoPen)
            p.setBrush(ICE if lit else QColor("#2a323c"))
            p.drawEllipse(QPointF(x1, y1), 1.4, 1.4)
        kr = rad - 7
        shadow(p, QRectF(c.x() - kr, c.y() - kr, kr * 2, kr * 2), kr, 5, 3, QColor(0, 0, 0, 200), True)
        p.setBrush(vgrad(c.y() - kr, c.y() + kr, [(0, "#4a535e"), (1, "#14181d")]))
        p.setPen(QPen(QColor("#050608"), 1))
        p.drawEllipse(c, kr, kr)
        cap = kr - 4
        cg = QConicalGradient(c, 90)
        for pos, col in ((0, "#d9e0e7"), (0.125, "#6d7681"), (0.25, "#c3ccd5"), (0.375, "#5a636e"),
                         (0.5, "#d9e0e7"), (0.625, "#6d7681"), (0.75, "#c3ccd5"), (0.875, "#5a636e"), (1, "#d9e0e7")):
            cg.setColorAt(pos, QColor(col))
        p.setBrush(cg)
        p.setPen(QPen(QColor("#0b0d10"), 1))
        p.drawEllipse(c, cap, cap)
        p.setBrush(radial(QPointF(c.x(), c.y() - cap * 0.4), cap, [(0, qc("#ffffff", 70)), (1, qc("#ffffff", 0))]))
        p.setPen(Qt.NoPen)
        p.drawEllipse(c, cap, cap)
        ang = math.radians(start - span * frac)
        a = QPointF(c.x() + math.cos(ang) * cap * 0.35, c.y() - math.sin(ang) * cap * 0.35)
        b = QPointF(c.x() + math.cos(ang) * cap * 0.88, c.y() - math.sin(ang) * cap * 0.88)
        p.setPen(QPen(qc(ICE, 80), 5, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(a, b)
        p.setPen(QPen(ICE, 2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(a, b)

    def cover(self, p, img, box_):
        r = box_.adjusted(8, 4, -8, -16)
        p.fillRect(QRectF(r.left() + r.width() * 0.1, r.bottom() - 4, r.width() * 0.8, 14),
                   radial(QPointF(r.center().x(), r.bottom() + 2), r.width() * 0.45,
                          [(0, qc(ICE, 90)), (1, qc(ICE, 0))]))
        shadow(p, r, 6, 14, 8, QColor(0, 0, 0, 220))
        clip = rrect(r, 6)
        p.save()
        p.setClipPath(clip)
        p.drawImage(r, img)
        p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, qc("#ffffff", 22)), (0.4, qc("#ffffff", 0)),
                                                  (1, qc("#000000", 40))]))
        p.restore()
        p.setPen(QPen(qc("#ffffff", 50), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(clip)
        p.setPen(QPen(qc(ICE, 160), 1.2))
        p.drawLine(QPointF(r.left() + 14, r.bottom() + 0.5), QPointF(r.right() - 14, r.bottom() + 0.5))

    def cover_hint_inset(self, side):
        return 22

    def frame_console(self, p, w, r):
        rr = r.adjusted(14, 8, -14, -10)
        path = chamfer(rr, 14)
        shadow(p, rr, 12, 14, 6, QColor(0, 0, 0, 230))
        p.fillPath(path, vgrad(rr.top(), rr.bottom(), [(0, "#2f363f"), (0.05, "#20262d"), (0.6, "#151a1f"),
                                                       (1, "#1b2027")]))
        p.save()
        p.setClipPath(path)
        p.setOpacity(0.22)
        p.drawTiledPixmap(rr.toAlignedRect(), _px(brushed_tile(512, 256, 11, 1.0)))
        p.setOpacity(1)
        p.setPen(QPen(qc("#ffffff", 40), 1))
        p.drawLine(QPointF(rr.left() + 14, rr.top() + 1), QPointF(rr.right() - 14, rr.top() + 1))
        p.fillRect(QRectF(rr.left() + rr.width() * 0.18, rr.top() + 0.5, rr.width() * 0.64, 1.6),
                   hgrad(rr.left() + rr.width() * 0.18, rr.right() - rr.width() * 0.18,
                         [(0, qc(ICE, 0)), (0.5, qc(ICE, 220)), (1, qc(ICE, 0))]))
        p.restore()
        p.setPen(QPen(QColor("#030405"), 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.setPen(QPen(qc("#ffffff", 14), 1))
        p.drawPath(chamfer(rr.adjusted(3, 3, -3, -3), 12))

    def frame_minibar(self, p, w, r):
        p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#20262d"), (1, "#101317")]))
        p.save()
        p.setOpacity(0.2)
        p.drawTiledPixmap(r.toAlignedRect(), _px(brushed_tile(512, 256, 11, 1.0)))
        p.restore()
        p.setPen(QPen(QColor("#000000"), 1))
        p.drawLine(QPointF(r.left(), 0.5), QPointF(r.right(), 0.5))
        p.fillRect(QRectF(r.width() * 0.25, 1, r.width() * 0.5, 1.4),
                   hgrad(r.width() * 0.25, r.width() * 0.75, [(0, qc(ICE, 0)), (0.5, qc(ICE, 200)), (1, qc(ICE, 0))]))

    def style_now_playing(self, page, compact):
        page.title.setFont(theme.title_font(24 if compact else 34, QFont.DemiBold))
        page.artist_btn.setFont(theme.body_font(16 if compact else 19))
        page.album_btn.setFont(theme.body_font(13))
        for w_ in (page.specs_lbl, page.dj_match_lbl):
            w_.setFont(theme.display_font(9, 1.4))
        for w_ in (page.pos, page.dur):
            w_.setFont(theme.display_font(9, 1.2))
        colour_label(page.title, INK)
        colour_label(page.artist_btn, ICE)
        colour_label(page.album_btn, SUB)
        colour_label(page.specs_lbl, "#9aa7b5")
        colour_label(page.dj_match_lbl, ICE)
        colour_label(page.pos, "#b9c4cf")
        colour_label(page.dur, "#9aa7b5")

    def style_accent(self, page, c):
        colour_label(page.artist_btn, ICE)

    def vis_colours(self):
        return QColor(ICE), QColor("#ffffff")

    def layout_player(self, page, holder, compact):
        from ..widgets import SkinFrame

        outer = box("v", (0, 0, 0, 0), 0, holder)
        body = box("h", (40, 26, 40, 10) if not compact else (18, 14, 18, 6), 40 if not compact else 18)
        page.vis.setFixedHeight(78 if not compact else 56)
        body.addWidget(CoverColumn(page.cover, [page.vis], 10), 0)
        right = box("v")
        right.addLayout(self.info_block(page))
        right.addSpacing(20)
        right.addWidget(page.beat)
        page.beat.show()
        right.addSpacing(12)
        panel = SkinFrame("panel")
        pl = box("v", (16, 14, 10, 8), 0, panel)
        pl.addWidget(page.deck, 1)
        right.addWidget(panel, 1)
        body.addLayout(right, 1)
        outer.addLayout(body, 1)
        console = SkinFrame("console")
        cl = box("v", (40, 18, 40, 20), 4, console)
        cl.addLayout(self.seek_row(page, 14, 56))
        cl.addWidget(page.transport)
        page.transport.show()
        outer.addWidget(console)

    def layout_minibar(self, mb, holder, compact):
        lay = box("h", (16, 10, 18, 10), 12, holder)
        lay.addWidget(mb.thumb)
        lay.addWidget(mb.info_box)
        lay.addWidget(mb.transport)
        lay.addWidget(mb.pos)
        lay.addWidget(mb.seek, 1)
        lay.addWidget(mb.dur)
        lay.addWidget(mb.heart)
        lay.addWidget(mb.mini_btn)
        lay.addWidget(mb.vol)

    def style_minibar(self, mb):
        super().style_minibar(mb)
        mb.mute_btn.hide()
        mb.title.setFont(theme.title_font(14, QFont.DemiBold))
        for w_ in (mb.pos, mb.dur):
            w_.setFont(theme.display_font(8, 1.0))
        mb.thumb.setStyleSheet("QToolButton { border: 1px solid #39414b; border-radius: 3px; background: #0b0d10; }"
                               "QToolButton:hover { border-color: #5fdcff; }")

    def extra_qss(self):
        key = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #3c444f, stop:0.08 #2c333c, stop:0.55 #1d2229, stop:1 #262c34)"
        return f"""
#Title {{ font-family: "Exo 2"; font-weight: 600; font-size: 26px; color: #e6edf4; }}
#Section {{ color: #5fdcff; font-family: "Michroma"; font-size: 8px; letter-spacing: 1.6px; }}
QTableView, QTreeView, QListView {{ background: rgba(8,10,13,170); border: 1px solid #262d36; border-radius: 3px; }}
QHeaderView::section {{ background: {key}; color: #8a97a6; border: none; border-right: 1px solid #0a0c0f;
    font-family: "Michroma"; font-size: 8px; letter-spacing: 1px; padding: 7px 10px; }}
QTableView::item:selected, QTreeView::item:selected {{ background: rgba(95,220,255,40); color: #ffffff; }}
QListWidget::item:selected {{ background: rgba(95,220,255,38); color: #ffffff; border-left: 2px solid #5fdcff; border-radius: 0px; }}
QLineEdit {{ background: #07090c; border: 1px solid #2c333d; border-radius: 3px; color: #e6edf4; }}
QLineEdit:focus {{ border-color: #5fdcff; }}
QMenu {{ background: #161a20; border: 1px solid #2c333d; border-radius: 4px; }}
QMenu::item:selected {{ background: rgba(95,220,255,45); color: #ffffff; }}
QPushButton#Pill, QPushButton#MiniChip, QPushButton#SubTab, QPushButton#Seg, QPushButton#GhostPill, QPushButton#DbBadge {{
    background: {key}; color: #c9d2dc; border: 1px solid #07090b; border-top-color: #4a535e; border-radius: 3px;
    font-family: "Bahnschrift"; font-weight: 600; }}
QPushButton#Pill:checked, QPushButton#MiniChip:checked, QPushButton#SubTab:checked, QPushButton#Seg:checked,
QPushButton#GhostPill:checked, QPushButton#PillAqua {{ background: {key}; color: #5fdcff; border: 1px solid #07090b;
    border-bottom: 2px solid #5fdcff; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: #2c333d; border-radius: 2px; }}
"""


_PX: dict = {}


def _px(img):
    from PySide6.QtGui import QPixmap
    k = img.cacheKey()
    if k not in _PX:
        _PX[k] = QPixmap.fromImage(img)
    return _PX[k]
