"""Liquid Metal: everything sits inside rounded, polished silver. The cover gets a thick
chrome bezel, the title is stamped on a metal plate with the file info dripping off it as a
blob, and the timebar is a chrome tube with the transport spheres fused to its underside."""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QWidget

from .. import theme
from .base import Skin, box, colour_label
from .paint import brushed_tile, ellipse, hgrad, inner_shadow, qc, radial, rrect, shadow, vgrad

INK = QColor("#18202a")
SUB = QColor("#4b5664")
SKY = [(0.0, "#ffffff"), (0.18, "#eef2f6"), (0.44, "#c3ccd6"), (0.52, "#7f8a97"), (0.6, "#9aa5b2"),
       (0.84, "#d9e0e7"), (1.0, "#f6f8fa")]
PLATE = [(0.0, "#fdfdfe"), (0.3, "#e7ebf0"), (0.55, "#cbd2da"), (0.62, "#b8c1cb"), (1.0, "#e9edf1")]


def neck(path: QPainterPath, x0: float, x1: float, y: float, f: float, down: bool) -> QPainterPath:
    sgn = 1 if down else -1
    rect = QRectF(x0 - f, y - (0 if down else f) - 1, (x1 - x0) + 2 * f, f + 1)
    if not down:
        rect = QRectF(x0 - f, y - f, (x1 - x0) + 2 * f, f + 1)
    else:
        rect = QRectF(x0 - f, y - 1, (x1 - x0) + 2 * f, f + 1)
    filler = QPainterPath()
    filler.addRect(rect)
    cut = QPainterPath()
    cut.addEllipse(QPointF(x0 - f, y + sgn * f), f, f)
    cut.addEllipse(QPointF(x1 + f, y + sgn * f), f, f)
    return path.united(filler.subtracted(cut))


def fuse_circle(path: QPainterPath, c: QPointF, r: float, edge_y: float, f: float, down: bool) -> QPainterPath:
    dy = edge_y - c.y()
    if abs(dy) >= r:
        return path.united(ellipse(c, r))
    half = math.sqrt(max(0.0, r * r - dy * dy))
    out = path.united(ellipse(c, r))
    return neck(out, c.x() - half, c.x() + half, edge_y, f, down)


class LiquidSkin(Skin):
    id = "liquid"
    nav = "top"
    top_height = 74
    minibar_height = 84
    seek_height = 18
    volume_size = (96, 22)
    cover_valign = "center"

    def dark(self) -> bool:
        return self.t.mode == "dark"

    def frame_ink(self, kind):
        if kind == "nav":
            return (QColor("#eef2f6"), QColor("#a9b3bf")) if self.dark() else (QColor("#1e252e"), QColor("#566170"))
        return QColor(INK), QColor(SUB)

    def paint_backdrop(self, p, r):
        if self.dark():
            p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#34383e"), (0.55, "#202328"), (1, "#121417")]))
            p.fillRect(r, radial(QPointF(r.width() * 0.5, -r.height() * 0.15), r.width() * 0.75,
                                 [(0, qc("#ffffff", 46)), (0.6, qc("#ffffff", 8)), (1, qc("#ffffff", 0))]))
            floor = QRectF(0, r.height() * 0.78, r.width(), r.height() * 0.22)
            p.fillRect(floor, vgrad(floor.top(), floor.bottom(), [(0, qc("#000000", 0)), (1, qc("#000000", 90))]))
        else:
            p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#f7f8fa"), (0.6, "#e4e8ed"), (1, "#c9d0d8")]))
            p.fillRect(r, radial(QPointF(r.width() * 0.5, r.height() * 0.05), r.width() * 0.7,
                                 [(0, qc("#ffffff", 200)), (1, qc("#ffffff", 0))]))

    def metal(self, p: QPainter, path: QPainterPath, r: QRectF, stops=SKY, rim="#4c5561", rim_w: float = 1.3,
              brushed: bool = True):
        p.fillPath(path, vgrad(r.top(), r.bottom(), stops))
        p.save()
        p.setClipPath(path, Qt.IntersectClip)
        if brushed:
            tile = brushed_tile(512, 256, 7, 0.9)
            p.setOpacity(0.55)
            p.drawTiledPixmap(r.toAlignedRect(), _px(tile))
            p.setOpacity(1.0)
        p.fillRect(r, hgrad(r.left(), r.right(), [(0, qc("#1c2633", 50)), (0.08, qc("#1c2633", 0)),
                                                   (0.92, qc("#1c2633", 0)), (1, qc("#1c2633", 50))]))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(qc("#ffffff", 230), 1.6))
        p.drawPath(path.translated(0, 1.4))
        p.setPen(QPen(qc("#2b333d", 70), 1.6))
        p.drawPath(path.translated(0, -1.4))
        p.restore()
        p.setPen(QPen(qc(rim), rim_w))
        p.drawPath(path)

    def well(self, p: QPainter, r: QRectF, rad: float):
        path = rrect(r, rad)
        p.fillPath(path, vgrad(r.top(), r.bottom(), [(0, "#c3ccd6"), (0.25, "#dfe5eb"), (1, "#eef2f5")]))
        inner_shadow(p, path, 7, QColor(20, 30, 45, 110), 2.4)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(qc("#5b6672", 160), 1.0))
        p.drawPath(path)
        p.save()
        p.setClipRect(QRectF(r.left(), r.center().y(), r.width(), r.height() / 2 + 4))
        p.setPen(QPen(qc("#ffffff", 200), 1.2))
        p.drawPath(rrect(r.adjusted(-1, -1, 1, 1.2), rad + 1))
        p.restore()

    def bead(self, p: QPainter, c: QPointF, r: float, hover=False, down=False, on=False, rim=True, glow=None):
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
            stops = SKY if not hover else [(0.0, "#ffffff"), (0.4, "#dfe6ee"), (0.52, "#8a96a4"), (0.6, "#a8b3bf"),
                                           (1.0, "#ffffff")]
        p.fillPath(circle, vgrad(top, bot, stops))
        p.save()
        p.setClipPath(circle, Qt.IntersectClip)
        p.fillRect(QRectF(c.x() - r, top, 2 * r, 2 * r),
                   radial(c, r, [(0.55, qc("#000000", 0)), (0.9, qc("#0d1520", 60)), (1, qc("#0d1520", 120))]))
        hl = QRectF(c.x() - r * 0.6, top + r * 0.1, r * 1.2, r * 0.62)
        p.setPen(Qt.NoPen)
        p.setBrush(vgrad(hl.top(), hl.bottom(), [(0, qc("#ffffff", 235 if not down else 120)), (1, qc("#ffffff", 0))]))
        p.drawEllipse(hl)
        p.setBrush(radial(QPointF(c.x(), bot - r * 0.12), r * 0.6, [(0, qc("#ffffff", 150)), (1, qc("#ffffff", 0))]))
        p.drawEllipse(QPointF(c.x(), bot - r * 0.16), r * 0.55, r * 0.25)
        p.restore()
        if rim:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(qc("#3f4853"), 1.2))
            p.drawPath(circle)

    def frame_nav_top(self, p, w, r):
        from ..widgets import NavButton

        rects = [QRectF(b.geometry()) for b in w.findChildren(NavButton) if b.isVisible()]
        if not rects:
            return
        u = rects[0]
        for x in rects[1:]:
            u = u.united(x)
        cap = u.adjusted(-10, -7, 10, 7)
        shadow(p, cap, cap.height() / 2, 9, 4, QColor(0, 0, 0, 120 if self.dark() else 70))
        self.metal(p, rrect(cap, cap.height() / 2), cap)

    def nav_button_size(self, b):
        from PySide6.QtGui import QFontMetrics
        fm = QFontMetrics(theme.body_font(13, QFont.DemiBold))
        return fm.horizontalAdvance(b.label) + 54, 40

    def nav_button(self, p, b):
        r = QRectF(b.rect()).adjusted(2, 3, -2, -3)
        path = rrect(r, r.height() / 2)
        if b.isChecked():
            p.fillPath(path, vgrad(r.top(), r.bottom(), [(0, "#8994a1"), (0.5, "#b3bdc8"), (1, "#dce2e8")]))
            inner_shadow(p, path, 6, QColor(10, 20, 35, 150), 2.2)
            p.setPen(QPen(qc("#46505b"), 1))
            p.drawPath(path)
            fg = QColor("#0d3f86")
        elif b.hover:
            p.fillPath(path, qc("#ffffff", 90))
            fg = INK
        else:
            fg = QColor("#2a333e")
        f = theme.body_font(13, QFont.DemiBold)
        p.setPen(qc("#ffffff", 200))
        p.save()
        p.translate(0, 1)
        self.nav_content(p, b, r, qc("#ffffff", 210), qc("#ffffff", 210), 16, f, align_left=False)
        p.restore()
        self.nav_content(p, b, r, fg, fg, 16, f, align_left=False)

    def style_nav(self, win):
        super().style_nav(win)
        ink, sub = self.frame_ink("nav")
        win._top_brand.setFont(theme.title_font(18, QFont.ExtraBold))
        win._top_logo.setPixmap(theme.icon_pixmap(win._brand_icon, ink.name(), 26))
        win._top_nav_layout.setContentsMargins(26, 0, 26, 0)

    def button(self, p, b):
        r = QRectF(b.rect())
        hover, down, on, en = b.hover, b.isDown(), b.isChecked(), b.isEnabled()
        if b.role in ("play", "skip"):
            c = r.center()
            rad = min(r.width(), r.height()) / 2 - 1
            self.bead(p, c, rad, hover, down, False, rim=False)
            fg = QColor("#0f1720")
            self.draw_icon(p, b, r, fg, 0.36 if b.role == "play" else 0.4, emboss=qc("#ffffff", 220))
            return
        if b.text():
            rr = r.adjusted(2, 3, -2, -4)
            path = rrect(rr, rr.height() / 2)
            shadow(p, rr, rr.height() / 2, 4, 2, QColor(0, 0, 0, 90))
            if on:
                p.fillPath(path, vgrad(rr.top(), rr.bottom(), [(0, "#cde9ff"), (0.5, "#3d8ef0"), (1, "#9fd3ff")]))
                p.setPen(QPen(qc("#21497a"), 1.1))
                p.drawPath(path)
            else:
                self.metal(p, path, rr, SKY if not down else PLATE, rim_w=1.1)
            fg = QColor("#ffffff") if on else QColor(INK)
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
        p.fillPath(path, vgrad(track.top(), track.bottom(), [(0, "#7e8995"), (1, "#c5ccd4")]))
        inner_shadow(p, path, 4, QColor(0, 0, 0, 120), 1.6)
        kx = pad + s.fraction() * w
        if kx > pad:
            fill = QRectF(track.left() + 1.5, track.top() + 1.5, kx - track.left() - 1.5 + h / 2, h - 3)
            fp = rrect(fill, fill.height() / 2)
            p.fillPath(fp, vgrad(fill.top(), fill.bottom(), [(0, "#bfe4ff"), (0.45, "#3f97f3"), (0.55, "#1665d1"),
                                                            (1, "#62b4ff")]))
            p.fillPath(rrect(QRectF(fill.left() + 3, fill.top() + 1, fill.width() - 6, fill.height() * 0.4), 2),
                       qc("#ffffff", 130))
        p.setPen(QPen(qc("#ffffff", 210), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(rrect(track.adjusted(-0.5, -0.5, 0.5, 1), h / 2))
        return kx, cy

    def seek(self, p, s):
        kx, cy = self._groove(p, s, 10)
        self.bead(p, QPointF(kx, cy), 9.5 if (s.hovered or s.dragging) else 8.5, s.hovered)

    def volume(self, p, v):
        kx, cy = self._groove(p, v, 8)
        self.bead(p, QPointF(kx, cy), 8, v.hovered)

    def cover(self, p, img, box_):
        side = box_.width()
        t = max(14.0, side * 0.045)
        outer = box_.adjusted(6, 4, -6, -10)
        rad_o = max(20.0, side * 0.075)
        shadow(p, outer, rad_o, 14, 7, QColor(0, 0, 0, 150 if self.dark() else 90))
        bez = rrect(outer, rad_o)
        self.metal(p, bez, outer, SKY, rim="#3d4651", rim_w=1.4)
        lip = outer.adjusted(t * 0.45, t * 0.45, -t * 0.45, -t * 0.45)
        lip_path = rrect(lip, rad_o - t * 0.45)
        p.fillPath(lip_path, vgrad(lip.top(), lip.bottom(), [(0, "#9aa5b2"), (0.5, "#e3e8ee"), (1, "#ffffff")]))
        inner = outer.adjusted(t, t, -t, -t)
        clip = rrect(inner, max(8.0, rad_o - t))
        p.save()
        p.setClipPath(clip)
        p.drawImage(inner, img)
        p.restore()
        inner_shadow(p, clip, 9, QColor(0, 0, 0, 150), 3)
        p.save()
        p.setClipPath(clip)
        p.fillRect(inner, vgrad(inner.top(), inner.bottom(), [(0, qc("#ffffff", 50)), (0.4, qc("#ffffff", 0))]))
        p.restore()
        p.setPen(QPen(qc("#2c333c"), 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(clip)

    def cover_hint_inset(self, side):
        return max(14.0, side * 0.045) + 16

    def frame_plate(self, p, w, r):
        top = w.opts.get("top")
        blob = w.opts.get("blob")
        tr = QRectF(top.geometry()) if top is not None else r
        tr = tr.adjusted(0, 0, 0, 0)
        path = rrect(tr, min(tr.height() / 2, 30))
        if blob is not None and blob.isVisible():
            br = QRectF(blob.geometry())
            path = path.united(rrect(br, br.height() / 2))
            path = neck(path, br.left() + br.height() * 0.35, br.right() - br.height() * 0.35, tr.bottom(), 9, True)
        u = path.boundingRect()
        shadow(p, tr, min(tr.height() / 2, 30), 10, 5, QColor(0, 0, 0, 120 if self.dark() else 70))
        self.metal(p, path, u, PLATE)

    def frame_bezel(self, p, w, r):
        rr = r.adjusted(4, 3, -4, -8)
        rad = w.opts.get("radius", 30)
        shadow(p, rr, rad, 12, 5, QColor(0, 0, 0, 130 if self.dark() else 75))
        self.metal(p, rrect(rr, rad), rr, SKY)
        inset = w.opts.get("inset", 14)
        self.well(p, rr.adjusted(inset, inset, -inset, -inset), max(8, rad - inset))

    frame_queue = frame_bezel

    def frame_console(self, p, w, r):
        page = w.opts.get("page")
        tube_w = w.opts.get("tube")
        if page is None or tube_w is None:
            return
        tube = QRectF(tube_w.geometry()).adjusted(0, 0, 0, 0)
        path = rrect(tube, tube.height() / 2)
        tr = page.transport
        spans = []
        for btn, grow in ((tr.back, 4), (tr.play, 6), (tr.next, 4)):
            if not btn.isVisible():
                continue
            c = QPointF(btn.mapTo(w, btn.rect().center()))
            rad = btn.width() / 2 + grow
            path = path.united(ellipse(c, rad))
            dy = tube.bottom() - c.y()
            if abs(dy) < rad:
                half = math.sqrt(rad * rad - dy * dy)
                spans.append([c.x() - half, c.x() + half])
        spans.sort()
        merged = []
        for a, b in spans:
            if merged and a <= merged[-1][1] + 22:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        for a, b in merged:
            path = neck(path, a, b, tube.bottom(), 10, True)
        u = path.boundingRect()
        shadow(p, tube, tube.height() / 2, 12, 6, QColor(0, 0, 0, 140 if self.dark() else 80))
        for btn in (tr.back, tr.play, tr.next):
            if btn.isVisible():
                c = QPointF(btn.mapTo(w, btn.rect().center()))
                rad = btn.width() / 2 + 6
                shadow(p, QRectF(c.x() - rad, c.y() - rad, rad * 2, rad * 2), rad, 10, 7,
                       QColor(0, 0, 0, 120 if self.dark() else 70), round_=True)
        self.metal(p, path, u, SKY, rim="#38414b", rim_w=1.5)
        for btn, grow in ((tr.back, 4), (tr.play, 6), (tr.next, 4)):
            if btn.isVisible():
                c = QPointF(btn.mapTo(w, btn.rect().center()))
                rad = btn.width() / 2 + grow
                ring = QRectF(c.x() - rad + 3, c.y() - rad + 3, 2 * rad - 6, 2 * rad - 6)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(qc("#56616d", 160), 1.2))
                p.drawEllipse(ring)
                p.setPen(QPen(qc("#ffffff", 200), 1.0))
                p.drawEllipse(ring.translated(0, 1.2))

    def frame_minibar(self, p, w, r):
        rr = r.adjusted(14, 8, -14, -10)
        shadow(p, rr, rr.height() / 2, 10, 5, QColor(0, 0, 0, 130 if self.dark() else 70))
        self.metal(p, rrect(rr, rr.height() / 2), rr, SKY)

    def style_now_playing(self, page, compact):
        page.title.setFont(theme.title_font(20 if compact else 26, QFont.ExtraBold))
        page.artist_btn.setFont(theme.body_font(15, QFont.DemiBold))
        page.album_btn.setFont(theme.body_font(13))
        for w_ in (page.specs_lbl, page.dj_match_lbl):
            w_.setFont(theme.display_font(9, 1.4))
        for w_ in (page.pos, page.dur):
            w_.setFont(theme.display_font(10, 1.0))
        colour_label(page.title, INK)
        colour_label(page.album_btn, SUB)
        colour_label(page.specs_lbl, "#2c3540")
        colour_label(page.dj_match_lbl, "#0d4fa6")
        colour_label(page.artist_btn, "#0d4fa6")
        colour_label(page.pos, "#2c3540")
        colour_label(page.dur, "#2c3540")
        for w_ in (page.title, page.specs_lbl, page.pos, page.dur):
            eff = QGraphicsDropShadowEffect()
            eff.setOffset(0, 1)
            eff.setBlurRadius(0)
            eff.setColor(QColor(255, 255, 255, 210))
            w_.setGraphicsEffect(eff)

    def style_accent(self, page, c):
        colour_label(page.artist_btn, "#0d4fa6")

    def vis_colours(self):
        return QColor("#1b6fe0"), QColor("#9ccfff")

    def layout_player(self, page, holder, compact):
        from ..widgets import SkinFrame

        outer = box("v", (26, 18, 26, 14) if not compact else (14, 10, 14, 8), 10, holder)
        upper = box("h", spacing=22 if not compact else 12)
        page.cover.setMinimumSize(240, 240)
        upper.addWidget(page.cover, 6)

        mid = box("v", spacing=14)
        plate = SkinFrame("plate")
        pl = box("v", spacing=0, parent=plate)
        top = QWidget()
        tl = box("v", (34, 16, 34, 14), 2, top)
        page.title.setAlignment(Qt.AlignCenter)
        tl.addWidget(page.title)
        sub = box("h", spacing=10)
        sub.addStretch(1)
        sub.addWidget(page.artist_btn)
        sub.addWidget(page.album_btn)
        sub.addStretch(1)
        tl.addLayout(sub)
        pl.addWidget(top)
        blob_row = box("h")
        blob_row.addStretch(1)
        blob = QWidget()
        bl = box("h", (22, 6, 22, 7), 12, blob)
        page.specs_lbl.setAlignment(Qt.AlignCenter)
        bl.addWidget(page.specs_lbl)
        if page.state.dj_enabled:
            bl.addWidget(page.dj_match_lbl)
        blob_row.addWidget(blob)
        blob_row.addStretch(1)
        pl.addLayout(blob_row)
        pl.addSpacing(4)
        plate.opts.update(top=top, blob=blob)
        page._specs_pod = blob
        mid.addWidget(plate)

        screen = SkinFrame("bezel", radius=30, inset=13)
        sl = box("v", (30, 24, 30, 26), 8, screen)
        page.vis.setFixedHeight(64 if not compact else 48)
        sl.addWidget(page.vis)
        sl.addWidget(page.lyrics, 1)
        mid.addWidget(screen, 1)
        upper.addLayout(mid, 6)

        if not compact:
            q = SkinFrame("queue", radius=30, inset=13)
            q.setMinimumWidth(250)
            q.setMaximumWidth(320)
            ql = box("v", (20, 20, 20, 22), 0, q)
            page.side_queue.set_swap_mode(None)
            page.side_queue.show()
            ql.addWidget(page.side_queue, 1)
            upper.addWidget(q, 3)
        outer.addLayout(upper, 1)

        console = _TubeHost("console")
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
        console.opts.update(page=page, tube=tube)
        tube.lower()
        outer.addWidget(console)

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

    def style_minibar(self, mb):
        super().style_minibar(mb)
        mb.thumb.setStyleSheet("QToolButton { border: 2px solid #59636f; border-radius: 9px; background: #c3ccd6; }"
                               "QToolButton:hover { border-color: #1b6fe0; }")
        for w_ in (mb.pos, mb.dur):
            w_.setFont(theme.display_font(9, 1.0))

    def extra_qss(self):
        well = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #c4ccd6, stop:0.2 #dfe4ea, stop:1 #eef2f5)"
        metal = ("qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.45 #d3dae2, stop:0.52 #9aa5b2, "
                 "stop:0.6 #b3bdc8, stop:1 #eef1f4)")
        page_ink = "#eef2f6" if self.dark() else "#1e252e"
        page_sub = "#aab4c0" if self.dark() else "#566170"
        return f"""
#Title {{ font-family: "Exo 2"; font-weight: 800; color: {page_ink}; }}
#Sub {{ color: {page_sub}; }}
#Faint, #Crumb {{ color: {page_sub}; }}
#Section {{ color: {"#9fd0ff" if self.dark() else "#0d4fa6"}; font-family: "Michroma"; }}
QTableView, QTreeView, QListView {{ background: {well}; border: 2px solid #59636f; border-radius: 16px; color: #18202a; }}
QHeaderView::section {{ background: {metal}; color: #18202a; border: none; border-bottom: 1px solid #59636f; padding: 6px 10px; }}
QTableView::item:selected, QTreeView::item:selected {{ background: rgba(27,111,224,60); color: #0b1e38; }}
QListWidget::item {{ color: #2a333e; }}
QLineEdit {{ background: {well}; border: 2px solid #59636f; border-radius: 15px; color: #18202a; }}
QMenu {{ background: {metal}; border: 1px solid #4c5561; border-radius: 14px; }}
QMenu::item {{ color: #18202a; border-radius: 9px; }}
QMenu::item:selected {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #cde9ff, stop:0.5 #3d8ef0, stop:1 #9fd3ff); color: white; }}
QPushButton#Pill, QPushButton#MiniChip, QPushButton#SubTab, QPushButton#Seg, QPushButton#GhostPill, QPushButton#DbBadge {{
    background: {metal}; color: #18202a; border: 1px solid #4c5561; border-top-color: #ffffff; }}
QPushButton#Pill:checked, QPushButton#MiniChip:checked, QPushButton#SubTab:checked, QPushButton#Seg:checked, QPushButton#GhostPill:checked {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #cde9ff, stop:0.5 #3d8ef0, stop:0.52 #1665d1, stop:1 #8fcbff); color: white; border-color: #21497a; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: {metal}; border: 1px solid #59636f; border-radius: 4px; }}
"""


class _TubeHost(QWidget):
    def __init__(self, kind):
        from ..widgets import SkinFrame
        super().__init__()
        self.kind = kind
        self.opts = {}

    def resizeEvent(self, e):
        tube = self.opts.get("tube")
        if tube is not None:
            tube.setGeometry(4, 2, self.width() - 8, 46)
        super().resizeEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        theme.skin().frame(p, self, self.kind)


_PX_CACHE: dict = {}


def _px(img):
    from PySide6.QtGui import QPixmap
    key = img.cacheKey()
    px = _PX_CACHE.get(key)
    if px is None:
        px = QPixmap.fromImage(img)
        _PX_CACHE[key] = px
    return px
