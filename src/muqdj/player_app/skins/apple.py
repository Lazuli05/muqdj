"""Apple: a 2005-2010 Mac OS X desktop app. A text menu bar across the top, a unified grey
toolbar with glossy round transport buttons and the centred status display, and the Now
Playing page as a Cover Flow stage with the queue fanned out either side above a striped list."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen, QTransform
from PySide6.QtWidgets import QButtonGroup, QPushButton, QStackedWidget, QWidget

from .. import theme
from .base import Skin, box, colour_label
from .paint import inner_shadow, qc, radial, rrect, shadow, vgrad

ICON_COLOURS = {
    "player": "#2a7de1", "albums": "#8e5bd6", "playlists": "#e8457a", "map": "#2fb457", "tag": "#f09a1a",
    "encode": "#18a9c6", "settings": "#6d7682", "dj": "#2a7de1", "heart": "#e8457a", "heart_filled": "#e8457a",
}
SELECT = [(0, "#6b9cf0"), (0.5, "#3a74e0"), (0.51, "#2f66d6"), (1, "#3d78e3")]
AQUA = [(0, "#c9e1ff"), (0.48, "#69a8f5"), (0.5, "#3b82ea"), (1, "#8fc4ff")]


class AppleSkin(Skin):
    id = "apple"
    nav = "top"
    nav_full_labels = True
    top_height = 30
    minibar_top = True
    minibar_height = 70
    console_on_player = False
    seek_height = 14
    volume_size = (92, 18)
    cover_reflection = 0.32
    cover_valign = "center"

    def dark(self) -> bool:
        return self.t.mode == "dark"

    def frame_ink(self, kind):
        if kind == "display":
            return QColor("#1a1a1a"), QColor("#4c4f44")
        if kind == "stage":
            return (QColor("#f2f2f2"), QColor("#9a9a9a")) if self.dark() else (QColor("#1c1c1c"), QColor("#6a6f76"))
        if self.dark():
            return QColor("#e8e8e8"), QColor("#a0a0a0")
        return QColor("#1c1c1c"), QColor("#5b5f66")

    def paint_backdrop(self, p, r):
        if self.dark():
            p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#2a2a2a"), (1, "#1c1c1c")]))
        else:
            p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#f4f5f7"), (1, "#e4e6e9")]))

    def frame_nav_top(self, p, w, r):
        if self.dark():
            p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#4a4a4a"), (1, "#353535")]))
            p.setPen(QPen(QColor("#151515"), 1))
        else:
            p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#fdfdfd"), (0.5, "#f1f1f1"), (1, "#e4e4e4")]))
            p.setPen(QPen(QColor("#a8a8a8"), 1))
        p.drawLine(QPointF(r.left(), r.bottom() - 0.5), QPointF(r.right(), r.bottom() - 0.5))

    def nav_button_size(self, b):
        fm = QFontMetrics(theme.body_font(13))
        return fm.horizontalAdvance(b.label) + 42, 30

    def nav_button(self, p, b):
        r = QRectF(b.rect())
        ink, _ = self.frame_ink("nav")
        if b.isChecked() or b.isDown():
            p.fillRect(r.adjusted(0, 0, 0, -1), vgrad(r.top(), r.bottom(), SELECT))
            fg = QColor("#ffffff")
            icol = QColor("#ffffff")
        else:
            if b.hover:
                p.fillRect(r.adjusted(0, 0, 0, -1), qc("#000000", 18) if not self.dark() else qc("#ffffff", 18))
            fg = ink
            icol = QColor(ICON_COLOURS.get(b.icon_name, "#2a7de1"))
        self.nav_content(p, b, r, fg, icol, 15, theme.body_font(13), align_left=False)

    def style_nav(self, win):
        super().style_nav(win)
        ink, sub = self.frame_ink("nav")
        win._top_logo.setPixmap(theme.icon_pixmap(win._brand_icon, ink.name(), 16))
        win._top_brand.setFont(theme.body_font(13, QFont.Bold))
        win._top_brand.setText("MuQ DJ" if win.state.dj_enabled else "MuQ")
        win._top_nav_layout.setContentsMargins(14, 0, 14, 0)
        win._top_lib_lbl.setFont(theme.body_font(12))

    def frame_minibar(self, p, w, r):
        if self.dark():
            p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#565656"), (0.5, "#404040"), (1, "#2d2d2d")]))
            p.setPen(QPen(QColor("#111111"), 1))
        else:
            p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#e8e8e8"), (0.5, "#d2d2d2"), (1, "#b9b9b9")]))
            p.setPen(QPen(QColor("#787878"), 1))
        p.drawLine(QPointF(r.left(), r.bottom() - 0.5), QPointF(r.right(), r.bottom() - 0.5))
        p.setPen(QPen(qc("#ffffff", 150 if not self.dark() else 40), 1))
        p.drawLine(QPointF(r.left(), 0.5), QPointF(r.right(), 0.5))

    def frame_display(self, p, w, r):
        rr = r.adjusted(1, 1, -1, -2)
        path = rrect(rr, 7)
        p.setPen(QPen(qc("#ffffff", 120 if not self.dark() else 30), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(rrect(rr.translated(0, 1), 7))
        p.fillPath(path, vgrad(rr.top(), rr.bottom(), [(0, "#f9faf0"), (0.5, "#eef0de"), (1, "#e2e6cc")]))
        inner_shadow(p, path, 4, QColor(0, 0, 0, 70), 1.2)
        p.setPen(QPen(QColor("#6f7166"), 1))
        p.drawPath(path)

    def button(self, p, b):
        r = QRectF(b.rect())
        on, down, hover, en = b.isChecked(), b.isDown(), b.hover, b.isEnabled()
        if b.role in ("play", "skip"):
            c = r.center()
            rad = min(r.width(), r.height()) / 2 - 2
            shadow(p, QRectF(c.x() - rad, c.y() - rad, rad * 2, rad * 2), rad, 3, 1.5, QColor(0, 0, 0, 90), True)
            body = QRectF(c.x() - rad, c.y() - rad, rad * 2, rad * 2)
            stops = [(0, "#ffffff"), (0.5, "#e6e6e6"), (0.51, "#d3d3d3"), (1, "#f4f4f4")]
            if down:
                stops = [(0, "#bdbdbd"), (0.5, "#c9c9c9"), (1, "#e2e2e2")]
            elif self.dark():
                stops = [(0, "#8a8a8a"), (0.5, "#5e5e5e"), (0.51, "#4d4d4d"), (1, "#6c6c6c")]
            p.setPen(QPen(QColor("#5b5b5b") if not self.dark() else QColor("#1a1a1a"), 1))
            p.setBrush(vgrad(body.top(), body.bottom(), stops))
            p.drawEllipse(body)
            hl = QRectF(c.x() - rad * 0.72, c.y() - rad * 0.9, rad * 1.44, rad * 0.8)
            p.setPen(Qt.NoPen)
            p.setBrush(vgrad(hl.top(), hl.bottom(), [(0, qc("#ffffff", 200 if not down else 80)), (1, qc("#ffffff", 20))]))
            p.drawEllipse(hl)
            fg = QColor("#1e1e1e") if not self.dark() else QColor("#f2f2f2")
            self.draw_icon(p, b, r, fg, 0.4 if b.role == "play" else 0.42)
            return
        rr = r.adjusted(2, 4, -2, -4) if not b.text() else r.adjusted(1, 4, -1, -4)
        path = rrect(rr, rr.height() / 2 if b.text() else 5)
        if on:
            p.fillPath(path, vgrad(rr.top(), rr.bottom(), AQUA))
            p.setPen(QPen(QColor("#2a5aa8"), 1))
        else:
            stops = [(0, "#ffffff"), (0.5, "#f0f0f0"), (0.51, "#e2e2e2"), (1, "#f3f3f3")]
            if down:
                stops = [(0, "#c4c4c4"), (1, "#dedede")]
            elif self.dark():
                stops = [(0, "#6e6e6e"), (0.5, "#555555"), (0.51, "#4a4a4a"), (1, "#5a5a5a")]
            p.fillPath(path, vgrad(rr.top(), rr.bottom(), stops))
            p.setPen(QPen(QColor("#8a8a8a") if not self.dark() else QColor("#1e1e1e"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        if on:
            fg = QColor("#ffffff")
        elif not en:
            fg = QColor("#9a9a9a")
        else:
            fg = QColor(ICON_COLOURS.get(b.icon_name, "#3a3a3a" if not self.dark() else "#eeeeee"))
            if b.icon_name not in ("heart", "heart_filled"):
                fg = QColor("#3a3a3a") if not self.dark() else QColor("#eeeeee")
        self.draw_icon(p, b, rr, fg, 0.6)

    def seek_geometry(self, s):
        return 6.0, s.width() - 12.0

    def seek(self, p, s):
        pad, w = self.seek_geometry(s)
        cy = s.height() / 2
        track = QRectF(pad, cy - 3.5, w, 7)
        path = rrect(track, 3.5)
        p.fillPath(path, vgrad(track.top(), track.bottom(), [(0, "#a8aa9c"), (1, "#d6d8c8")]))
        p.setPen(QPen(QColor("#5f6157"), 1))
        p.drawPath(path)
        kx = pad + s.fraction() * w
        if kx > pad:
            fill = QRectF(pad, cy - 3.5, kx - pad, 7)
            p.fillPath(rrect(fill, 3.5), vgrad(fill.top(), fill.bottom(), [(0, "#5a5c55"), (1, "#2c2d29")]))
        dia = QTransform().translate(kx, cy).rotate(45)
        p.save()
        p.setTransform(dia, True)
        p.setPen(QPen(QColor("#111111"), 1))
        p.setBrush(QColor("#2a2a2a"))
        p.drawRect(QRectF(-4, -4, 8, 8))
        p.restore()

    def volume(self, p, v):
        pad, w = self.seek_geometry(v)
        cy = v.height() / 2
        track = QRectF(pad, cy - 2.5, w, 5)
        path = rrect(track, 2.5)
        p.fillPath(path, vgrad(track.top(), track.bottom(), [(0, "#8f8f8f"), (1, "#c9c9c9")]))
        kx = pad + v.fraction() * w
        if kx > pad:
            fill = QRectF(pad, cy - 2.5, kx - pad, 5)
            p.fillPath(rrect(fill, 2.5), vgrad(fill.top(), fill.bottom(), AQUA))
        p.setPen(QPen(QColor("#6a6a6a"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        rad = 7
        knob = QRectF(kx - rad, cy - rad, rad * 2, rad * 2)
        shadow(p, knob, rad, 2, 1, QColor(0, 0, 0, 90), True)
        p.setBrush(vgrad(knob.top(), knob.bottom(), [(0, "#ffffff"), (0.5, "#ececec"), (0.51, "#dcdcdc"), (1, "#f8f8f8")]))
        p.setPen(QPen(QColor("#7a7a7a"), 1))
        p.drawEllipse(knob)

    def cover(self, p, img, box_):
        r = box_
        p.drawImage(r, img)
        p.setPen(QPen(qc("#000000", 50), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        if self.dark():
            p.fillRect(QRectF(r.left(), r.top(), r.width(), r.height() * 0.5),
                       vgrad(r.top(), r.top() + r.height() * 0.5, [(0, qc("#ffffff", 26)), (1, qc("#ffffff", 0))]))

    def cover_reflection_paint(self, p, img, box_, area, radius=0, strength=0, inset=0.0):
        super().cover_reflection_paint(p, img, box_, area, 0, 95 if self.dark() else 60, 0)

    def cover_hint_inset(self, side):
        return 12

    def _neighbours(self, page):
        st = page.state
        prev, nxt = [], []
        if st.queue:
            prev = [st.queue[i] for i in range(st.pos - 1, max(-1, st.pos - 4), -1) if 0 <= i < len(st.queue)]
            nxt = [st.queue[i] for i in range(st.pos + 1, min(len(st.queue), st.pos + 4))]
        if st.dj_on and st.dj_lookahead:
            nxt = [tid for tid, _ in st.dj_lookahead][:3]
        return prev, nxt

    def _cover_img(self, page, tid) -> QImage | None:
        a = page.state.album_of.get(tid)
        if a is None:
            return None
        img = page.state.covers.get(a, 300)
        if img is None or img.isNull():
            from ..widgets import placeholder_cover
            img = placeholder_cover(a.key, 200, a.title)
        return img

    def frame_stage(self, p, w, r):
        dark = self.dark()
        if dark:
            p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#000000"), (0.62, "#0b0b0b"), (1, "#1f1f1f")]))
        else:
            p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#ffffff"), (0.62, "#f1f2f4"), (1, "#d9dce1")]))
        page = w.opts.get("page")
        if page is None:
            return
        cw = page.cover
        refl = self.cover_reflection
        side = min(cw.width(), cw.height() / (1 + refl))
        if side < 40:
            return
        tl = cw.mapTo(w, cw.rect().topLeft())
        cx = tl.x() + cw.width() / 2
        y0 = tl.y() + (cw.height() - side * (1 + refl)) / 2
        prev, nxt = self._neighbours(page)
        p.save()
        p.setClipRect(r)
        for sign, ids in ((-1, prev), (1, nxt)):
            for k in reversed(range(len(ids))):
                img = self._cover_img(page, ids[k])
                if img is None:
                    continue
                s2 = side * 0.8
                gap = side * 0.5 + s2 * 0.34 + k * s2 * 0.26
                ccx = cx + sign * gap
                ccy = y0 + side - s2 / 2
                tr = QTransform()
                tr.translate(ccx, ccy)
                tr.rotate(-sign * 64, Qt.YAxis, 1024)
                p.setTransform(tr)
                rect = QRectF(-s2 / 2, -s2 / 2, s2, s2)
                p.drawImage(rect, img)
                tint = 60 + k * 50 if dark else 30 + k * 45
                p.fillRect(rect, qc("#000000" if dark else "#ffffff", min(210, tint)))
                p.drawImage(QRectF(-s2 / 2, s2 / 2 + 3, s2, s2 * refl), _reflection(img, refl, 80 if dark else 55))
                p.resetTransform()
        p.restore()

    def frame_list(self, p, w, r):
        rr = r.adjusted(0.5, 0.5, -0.5, -0.5)
        p.fillRect(rr, QColor("#ffffff") if not self.dark() else QColor("#1e1e1e"))
        p.setPen(QPen(QColor("#a5a5a5") if not self.dark() else QColor("#0c0c0c"), 1))
        p.drawLine(rr.topLeft(), rr.topRight())

    def frame_strip(self, p, w, r):
        if self.dark():
            p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#3a3a3a"), (1, "#2a2a2a")]))
            p.setPen(QPen(QColor("#0e0e0e"), 1))
        else:
            p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#f3f3f3"), (1, "#d9d9d9")]))
            p.setPen(QPen(QColor("#9b9b9b"), 1))
        p.drawLine(QPointF(r.left(), 0.5), QPointF(r.right(), 0.5))

    def style_now_playing(self, page, compact):
        page.title.setFont(theme.body_font(17 if not compact else 15, QFont.Bold))
        page.artist_btn.setFont(theme.body_font(13))
        page.album_btn.setFont(theme.body_font(13))
        for w_ in (page.specs_lbl, page.dj_match_lbl):
            w_.setFont(theme.body_font(10))
        ink, sub = self.frame_ink("stage")
        colour_label(page.title, ink)
        colour_label(page.artist_btn, sub)
        colour_label(page.album_btn, sub)
        colour_label(page.specs_lbl, sub)
        colour_label(page.dj_match_lbl, "#3a74e0")

    def style_accent(self, page, c):
        _, sub = self.frame_ink("stage")
        colour_label(page.artist_btn, sub)

    def layout_player(self, page, holder, compact):
        from ..widgets import SkinFrame

        outer = box("v", parent=holder)
        stage = SkinFrame("stage", page=page)
        sl = box("v", (40, 26, 40, 10), 4, stage)
        page.cover.setMinimumSize(180, 180)
        sl.addWidget(page.cover, 1)
        page.title.setAlignment(Qt.AlignCenter)
        page.title.setWordWrap(False)
        sl.addWidget(page.title)
        sub = box("h", spacing=14)
        sub.addStretch(1)
        sub.addWidget(page.artist_btn)
        sub.addWidget(page.album_btn)
        sub.addStretch(1)
        sl.addLayout(sub)
        srow = box("h", spacing=12)
        srow.addStretch(1)
        srow.addWidget(page.specs_lbl)
        srow.addWidget(page.dj_match_lbl)
        srow.addStretch(1)
        sl.addLayout(srow)
        outer.addWidget(stage, 13)

        strip = SkinFrame("strip")
        strip.setFixedHeight(34)
        stl = box("h", (12, 0, 12, 0), 0, strip)
        stl.addStretch(1)
        seg = _Segmented(["Up Next", "Lyrics"], 0)
        stl.addWidget(seg)
        stl.addStretch(1)
        outer.addWidget(strip)

        panel = SkinFrame("list")
        pl = box("v", (0, 0, 0, 0), 0, panel)
        stack = QStackedWidget()
        page.side_queue.set_swap_mode(None)
        page.side_queue.show()
        stack.addWidget(page.side_queue)
        lyr = QWidget()
        ll = box("v", (30, 12, 30, 12), 0, lyr)
        ll.addWidget(page.lyrics, 1)
        stack.addWidget(lyr)
        seg.changed.connect(stack.setCurrentIndex)
        stack.setCurrentIndex(seg.current)
        pl.addWidget(stack, 1)
        outer.addWidget(panel, 7)

    def layout_minibar(self, mb, holder, compact):
        from ..widgets import SkinFrame

        lay = box("h", (14, 8, 14, 10), 10, holder)
        mb.transport.show()
        lay.addWidget(mb.transport)
        lay.addSpacing(6)
        lay.addWidget(mb.mute_btn)
        lay.addWidget(mb.vol)
        lay.addStretch(1)
        disp = SkinFrame("display")
        disp.setFixedHeight(52)
        disp.setMinimumWidth(320)
        disp.setMaximumWidth(560)
        dl = box("h", (4, 3, 12, 3), 10, disp)
        mb.thumb.setFixedSize(44, 44)
        mb.thumb.setIconSize(mb.thumb.size())
        dl.addWidget(mb.thumb)
        col = box("v", spacing=1)
        col.addWidget(mb.info_box)
        srow = box("h", spacing=6)
        srow.addWidget(mb.pos)
        srow.addWidget(mb.seek, 1)
        srow.addWidget(mb.dur)
        col.addLayout(srow)
        dl.addLayout(col, 1)
        lay.addWidget(disp, 4)
        lay.addStretch(1)
        lay.addWidget(mb.heart)
        lay.addWidget(mb.mini_btn)

    def style_minibar(self, mb):
        ink, sub = self.frame_ink("display")
        mb.title.setFont(theme.body_font(12, QFont.Bold))
        mb.artist.setFont(theme.body_font(11))
        mb.title.setAlignment(Qt.AlignCenter)
        mb.artist.setAlignment(Qt.AlignCenter)
        colour_label(mb.title, ink)
        colour_label(mb.artist, sub)
        for w_ in (mb.pos, mb.dur):
            w_.setFont(theme.body_font(10))
            colour_label(w_, sub)
        mb.thumb.setStyleSheet("QToolButton { border: 1px solid #8a8c80; border-radius: 2px; background: #ffffff; }")
        mb.info_box.setFixedWidth(360)

    def glyph(self, name):
        return None

    def icon_colour(self, name):
        return None

    def extra_qss(self):
        d = self.dark()
        base = "#1e1e1e" if d else "#ffffff"
        alt = "#262626" if d else "#edf3fe"
        ink = "#e8e8e8" if d else "#1c1c1c"
        sub = "#a0a0a0" if d else "#5b5f66"
        line = "#0e0e0e" if d else "#b9b9b9"
        hdr = ("qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #4a4a4a, stop:1 #3a3a3a)" if d else
               "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.5 #f3f3f3, stop:0.51 #e9e9e9, stop:1 #f1f1f1)")
        btn = ("qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #6e6e6e, stop:0.5 #555555, stop:0.51 #4a4a4a, stop:1 #5a5a5a)" if d else
               "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ffffff, stop:0.5 #f1f1f1, stop:0.51 #e3e3e3, stop:1 #f4f4f4)")
        aqua = ("qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #c9e1ff, stop:0.48 #69a8f5, stop:0.5 #3b82ea, stop:1 #8fc4ff)")
        sel = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #6b9cf0, stop:1 #2f66d6)"
        return f"""
QWidget {{ color: {ink}; }}
#Title {{ font-family: "Lucida Grande", "Lucida Sans Unicode"; font-size: 20px; font-weight: 700; color: {ink}; }}
#Sub, #Faint, #Crumb {{ color: {sub}; }}
#Section {{ color: {sub}; font-family: "Lucida Grande", "Lucida Sans Unicode"; font-size: 11px; font-weight: 700; letter-spacing: 0px; }}
#Glass, #AppleCard, #Popover, #WelcomeCard, #InspectorCard {{ background: {base}; border: 1px solid {line}; border-radius: 6px; }}
QTableView, QTreeView, QListView {{ background: {base}; alternate-background-color: {alt}; border: 1px solid {line}; border-radius: 0px; color: {ink}; }}
QTableView::item:selected, QTreeView::item:selected, QListWidget::item:selected {{ background: {sel}; color: white; border-radius: 0px; }}
QHeaderView::section {{ background: {hdr}; color: {ink}; border: none; border-right: 1px solid {line}; border-bottom: 1px solid {line};
    padding: 3px 8px; font-size: 11px; font-weight: 400; }}
QListWidget::item {{ border-radius: 0px; }}
QLineEdit {{ background: {base}; border: 1px solid {line}; border-radius: 11px; min-height: 22px; max-height: 22px; font-size: 12px; }}
QLineEdit:focus {{ border: 2px solid #6b9cf0; }}
QMenu {{ background: {"rgba(40,40,40,245)" if d else "rgba(255,255,255,245)"}; border: 1px solid {line}; border-radius: 5px; padding: 4px 0; }}
QMenu::item {{ border-radius: 0px; padding: 4px 22px; color: {ink}; }}
QMenu::item:selected {{ background: {sel}; color: white; }}
QPushButton#Pill, QPushButton#MiniChip, QPushButton#SubTab, QPushButton#GhostPill, QPushButton#DbBadge {{
    background: {btn}; color: {ink}; border: 1px solid {"#1e1e1e" if d else "#8a8a8a"}; border-radius: 11px; min-height: 22px; max-height: 22px; font-weight: 400; }}
QPushButton#Seg {{ background: {btn}; color: {ink}; border: 1px solid {"#1e1e1e" if d else "#8a8a8a"}; min-height: 22px; max-height: 22px; font-weight: 400; }}
QPushButton#Seg[segPos="first"] {{ border-top-left-radius: 5px; border-bottom-left-radius: 5px; }}
QPushButton#Seg[segPos="last"] {{ border-top-right-radius: 5px; border-bottom-right-radius: 5px; }}
QPushButton#Pill:checked, QPushButton#MiniChip:checked, QPushButton#SubTab:checked, QPushButton#Seg:checked, QPushButton#GhostPill:checked,
QPushButton#PillAqua {{ background: {aqua}; color: white; border-color: #2a5aa8; }}
QScrollBar:vertical {{ background: {"#2a2a2a" if d else "#eeeeee"}; width: 15px; margin: 0; border-left: 1px solid {line}; }}
QScrollBar::handle:vertical {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #9fc6f7, stop:0.5 #3b82ea, stop:1 #7fb4f6);
    border: 1px solid #2a5aa8; border-radius: 6px; margin: 2px; min-height: 30px; }}
QScrollBar:horizontal {{ background: {"#2a2a2a" if d else "#eeeeee"}; height: 15px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #9fc6f7, stop:0.5 #3b82ea, stop:1 #7fb4f6);
    border: 1px solid #2a5aa8; border-radius: 6px; margin: 2px; min-width: 30px; }}
"""


class _Segmented(QWidget):
    changed = Signal(int)

    def __init__(self, labels: list[str], current: int = 0):
        super().__init__()
        self.labels = labels
        self.current = current
        f = theme.body_font(11)
        fm = QFontMetrics(f)
        self.widths = [fm.horizontalAdvance(t) + 30 for t in labels]
        self.setFixedSize(sum(self.widths) + 2, 24)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, e):
        x = e.position().x()
        acc = 0
        for i, w in enumerate(self.widths):
            if acc <= x < acc + w:
                if i != self.current:
                    self.current = i
                    self.changed.emit(i)
                    self.update()
                return
            acc += w

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        dark = theme.active_theme().mode == "dark"
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -1.5)
        path = rrect(r, 5)
        p.fillPath(path, vgrad(r.top(), r.bottom(), [(0, "#ffffff"), (0.5, "#f1f1f1"), (0.51, "#e3e3e3"), (1, "#f4f4f4")]
                               if not dark else [(0, "#6e6e6e"), (0.5, "#555555"), (0.51, "#4a4a4a"), (1, "#5a5a5a")]))
        x = r.left()
        f = theme.body_font(11)
        p.setFont(f)
        for i, (lbl, w) in enumerate(zip(self.labels, self.widths)):
            seg = QRectF(x, r.top(), w, r.height())
            if i == self.current:
                p.save()
                p.setClipPath(path)
                p.fillRect(seg, vgrad(seg.top(), seg.bottom(), AQUA))
                p.restore()
                p.setPen(QColor("#ffffff"))
            else:
                p.setPen(QColor("#1c1c1c") if not dark else QColor("#eeeeee"))
            p.drawText(seg, Qt.AlignCenter, lbl)
            if i:
                p.setPen(QPen(QColor("#8a8a8a"), 1))
                p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            x += w
        p.setPen(QPen(QColor("#8a8a8a") if not dark else QColor("#1e1e1e"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)


_REFL: dict = {}


def _reflection(img: QImage, frac: float, strength: int) -> QImage:
    key = (img.cacheKey(), round(frac, 2), strength)
    out = _REFL.get(key)
    if out is not None:
        return out
    if len(_REFL) > 40:
        _REFL.clear()
    w, h = img.width(), max(1, int(img.height() * frac))
    out = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.drawImage(0, 0, img.mirrored(False, True), 0, 0, w, h)
    p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    p.fillRect(out.rect(), vgrad(0, h, [(0, QColor(0, 0, 0, strength)), (1, QColor(0, 0, 0, 0))]))
    p.end()
    _REFL[key] = out
    return out
