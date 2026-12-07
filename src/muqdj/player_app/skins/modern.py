"""Modern: the original MuQ·DJ look. A gunmetal sidebar of glossy tiles with the icon above the
label, an aqua-lit active tile, the page washed in the cover's colour, a large cover with a
floor reflection, a rounded glass console of round gunmetal keys and an iris volume slider."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen

from .. import theme
from .base import CoverColumn, Skin, box, colour_label
from .paint import hgrad, qc, radial, rrect, shadow, vgrad

AQUA = QColor("#4fd8ff")
AQUA_DEEP = QColor("#0a86c0")
IRIS_A = QColor("#8a5cff")
IRIS_B = QColor("#3fe0ff")
INK = QColor("#e3eaf2")
SUB = QColor("#8492a3")
FAINT = QColor("#566273")
KEY = [(0, "#4a5563"), (0.48, "#2a313b"), (0.52, "#1c222a"), (1, "#262d37")]
KEY_HOVER = [(0, "#5a6676"), (0.48, "#333b47"), (0.52, "#222932"), (1, "#2e3642")]
KEY_DOWN = [(0, "#161b21"), (1, "#232a33")]
LIT = [(0, "#a6f0ff"), (0.48, "#33bdf0"), (0.52, "#0a86c0"), (1, "#29b8ee")]
LIT_HOVER = [(0, "#c2f6ff"), (0.48, "#4fcaf5"), (0.52, "#1395d0"), (1, "#3cc4f3")]


class ModernSkin(Skin):
    id = "modern"
    nav = "side"
    nav_full_labels = False
    side_width = 112
    minibar_height = 76
    seek_height = 22
    volume_size = (124, 22)
    accent_from_cover = True
    cover_reflection = 0.2
    cover_valign = "top"

    def frame_ink(self, kind):
        return QColor(INK), QColor(SUB)

    def paint_backdrop(self, p, r):
        p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#161b22"), (1, "#06080b")]))

    def page_overlay(self, p, page):
        if self.ambient is None:
            return
        r = QRectF(page.rect())
        col = QColor(self.accent).darker(260)
        p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, qc(col, 150)), (0.6, qc(col, 70)), (1, qc(col, 10))]))
        cw = page.cover
        c = QPointF(cw.mapTo(page, cw.rect().center()))
        p.fillRect(r, radial(c, max(r.width(), r.height()) * 0.6, [(0, qc(col, 60)), (1, qc(col, 0))]))

    def frame_nav_side(self, p, w, r):
        p.fillRect(r, hgrad(r.left(), r.right(), [(0, "#1f2630"), (0.88, "#12171e"), (1, "#090c10")]))
        p.setPen(QPen(qc("#ffffff", 22), 1))
        p.drawLine(QPointF(r.right() - 0.5, r.top()), QPointF(r.right() - 0.5, r.bottom()))

    def nav_button_size(self, b):
        return 84, 74

    def tile(self, p: QPainter, r: QRectF, rad: float, lit=False, hover=False, down=False):
        path = rrect(r, rad)
        shadow(p, r, rad, 8, 3, QColor(0, 0, 0, 150))
        if down:
            stops = KEY_DOWN
        elif lit:
            stops = LIT_HOVER if hover else LIT
        else:
            stops = KEY_HOVER if hover else KEY
        p.fillPath(path, vgrad(r.top(), r.bottom(), stops))
        if lit:
            p.fillPath(path, radial(QPointF(r.center().x(), r.bottom()), r.width() * 0.6,
                                    [(0, qc("#ffffff", 70)), (1, qc("#ffffff", 0))]))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#e8f9ff") if lit else qc("#9aa6b5", 110), 1))
        p.drawPath(path)
        p.save()
        p.setClipPath(path)
        p.setPen(QPen(qc("#ffffff", 120 if lit else 50), 1))
        p.drawPath(rrect(r.adjusted(1, 1.5, -1, 0), rad))
        p.restore()

    def nav_button(self, p, b):
        r = QRectF(b.rect()).adjusted(1, 1, -1, -3)
        on = b.isChecked()
        self.tile(p, r, 18, on, b.hover)
        fg = QColor("#03202c") if on else (QColor("#ffffff") if b.hover else QColor("#c3ceda"))
        icon = QColor("#03202c") if on else (AQUA if b.hover else QColor("#c3ceda"))
        self.nav_content(p, b, r, fg, icon, 24, theme.display_font(8, 1.2), under=True)

    def style_nav(self, win):
        super().style_nav(win)
        win._logo.setPixmap(theme.icon_pixmap(win._brand_icon, AQUA.name(), 40))
        win._brand1.setFont(theme.display_font(12, 2.0))
        colour_label(win._brand1, INK)
        win._brand2.setFont(theme.display_font(7, 1.6))
        colour_label(win._brand2, AQUA)
        win._side_lib_lbl.setFont(theme.body_font(11))
        colour_label(win._side_lib_lbl, FAINT)
        win._side_layout.setContentsMargins(14, 20, 14, 16)
        win._side_tab_col.setSpacing(10)

    def frame_console(self, p, w, r):
        rr = r.adjusted(46, 6, -46, -22)
        rad = 32
        path = rrect(rr, rad)
        shadow(p, rr, rad, 18, 8, QColor(0, 0, 0, 190))
        p.fillPath(path, vgrad(rr.top(), rr.bottom(), [(0, qc("#485464", 132)), (0.48, qc("#181e26", 200)),
                                                       (1, qc("#0b0e13", 232))]))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(qc("#ffffff", 30), 1))
        p.drawPath(path)
        p.save()
        p.setClipPath(path)
        p.setPen(QPen(qc("#ffffff", 70), 1))
        p.drawPath(rrect(rr.adjusted(1, 1.5, -1, 0), rad))
        p.restore()

    def frame_minibar(self, p, w, r):
        p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, "#2c3440"), (0.06, "#1a2028"), (1, "#0c0f14")]))
        p.setPen(QPen(qc("#ffffff", 40), 1))
        p.drawLine(QPointF(r.left(), 0.5), QPointF(r.right(), 0.5))

    def frame_card(self, p, w, r):
        rr = r.adjusted(0.5, 0.5, -0.5, -0.5)
        path = rrect(rr, 14)
        p.fillPath(path, vgrad(rr.top(), rr.bottom(), [(0, qc("#242c38", 210)), (1, qc("#0c1016", 235))]))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(qc("#ffffff", 24), 1))
        p.drawPath(path)

    frame_panel = frame_card
    frame_queue = frame_card

    def button(self, p, b):
        r = QRectF(b.rect())
        on, down, hover, en = b.isChecked(), b.isDown(), b.hover, b.isEnabled()
        if b.role == "play":
            d = min(r.width(), r.height()) - 4
            rr = QRectF(r.center().x() - d / 2, r.center().y() - d / 2, d, d)
            if self.kick > 0.05:
                p.setPen(Qt.NoPen)
                p.setBrush(qc(self.accent, int(70 * self.kick)))
                p.drawEllipse(rr.center(), d / 2 + 2, d / 2 + 2)
            self.tile(p, rr, d / 2, False, hover, down)
            self.draw_icon(p, b, rr, QColor("#ffffff"), 0.38)
            return
        if b.text():
            f = theme.body_font(12, QFont.DemiBold)
            fm = QFontMetrics(f)
            rr = r.adjusted(1, 3, -1, -3)
            self.tile(p, rr, rr.height() / 2, on, hover, down)
            fg = QColor("#03202c") if on else (QColor(FAINT) if not en else QColor("#dfe7ef"))
            isz = int(rr.height() * 0.46)
            tw = isz + 6 + fm.horizontalAdvance(b.text())
            x = rr.center().x() - tw / 2
            p.drawPixmap(QPointF(round(x), round(rr.center().y() - isz / 2)),
                         theme.icon_pixmap(b.icon_name, fg.name(), isz, b.devicePixelRatioF()))
            p.setFont(f)
            p.setPen(fg)
            p.drawText(QRectF(x + isz + 6, rr.top(), rr.width(), rr.height()), Qt.AlignVCenter | Qt.AlignLeft, b.text())
            return
        d = min(r.width(), r.height()) - (4 if b.role == "skip" else 6)
        rr = QRectF(r.center().x() - d / 2, r.center().y() - d / 2, d, d)
        self.tile(p, rr, d / 2, on, hover, down)
        fg = QColor("#03202c") if on else (QColor(FAINT) if not en else QColor("#e9f2fa"))
        self.draw_icon(p, b, rr, fg, 0.44 if b.role == "skip" else 0.46)

    def _knob(self, p, c: QPointF, rad: float, hot: bool):
        shadow(p, QRectF(c.x() - rad, c.y() - rad, rad * 2, rad * 2), rad, 4, 2, QColor(0, 0, 0, 170), True)
        p.setPen(QPen(QColor("#5d6877"), 1))
        p.setBrush(vgrad(c.y() - rad, c.y() + rad, [(0, "#ffffff"), (0.5, "#cfd6de"), (1, "#8d98a5")]))
        p.drawEllipse(c, rad, rad)
        if hot:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(qc(self.accent, 160), 1.5))
            p.drawEllipse(c, rad + 2, rad + 2)

    def _groove(self, p, r: QRectF):
        path = rrect(r, r.height() / 2)
        p.fillPath(path, QColor("#05070a"))
        p.setPen(QPen(qc("#ffffff", 26), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

    def seek_geometry(self, s):
        return 9.0, s.width() - 18.0

    def seek(self, p, s):
        pad, w = self.seek_geometry(s)
        cy = s.height() / 2
        self._groove(p, QRectF(pad, cy - 3.5, w, 7))
        kx = pad + s.fraction() * w
        acc = QColor(self.accent)
        if kx > pad + 1:
            fill = QRectF(pad + 1, cy - 2.5, kx - pad - 1, 5)
            p.fillPath(rrect(fill, 2.5), hgrad(fill.left(), fill.right(), [(0, acc.darker(170)), (1, acc)]))
        self._knob(p, QPointF(kx, cy), 7, s.hovered or s.dragging)

    def volume(self, p, v):
        pad, w = self.seek_geometry(v)
        cy = v.height() / 2
        self._groove(p, QRectF(pad, cy - 3.5, w, 7))
        kx = pad + v.fraction() * w
        if kx > pad + 1:
            fill = QRectF(pad + 1, cy - 2.5, kx - pad - 1, 5)
            p.fillPath(rrect(fill, 2.5), hgrad(pad, pad + w, [(0, IRIS_A), (1, IRIS_B)]))
        self._knob(p, QPointF(kx, cy), 7, v.hovered or v.dragging)

    def cover(self, p, img, box_):
        r = box_.adjusted(8, 4, -8, -12)
        shadow(p, r, 12, 16, 8, QColor(0, 0, 0, 200))
        clip = rrect(r, 12)
        p.save()
        p.setClipPath(clip)
        p.drawImage(r, img)
        p.fillRect(r, vgrad(r.top(), r.bottom(), [(0, qc("#ffffff", 18)), (0.35, qc("#ffffff", 0))]))
        p.restore()
        p.setPen(QPen(qc("#ffffff", 40), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(clip)

    def cover_reflection_paint(self, p, img, box_, area, radius=12, strength=80, inset=0.0):
        super().cover_reflection_paint(p, img, box_.adjusted(8, 4, -8, -12), area, 12, 70, 0)

    def cover_hint_inset(self, side):
        return 22

    def beat(self, p, m):
        r = QRectF(m.rect()).adjusted(2, 4, -2, -4)
        acc = QColor(self.accent)
        for side, sign in ((0, -1), (1, 1)):
            n = 8
            fill = float(m.level[side]) * n
            pitch = (r.width() / 2 - 24) / n
            for k in range(n):
                x = r.center().x() + sign * (24 + (k + 0.5) * pitch)
                cell = QRectF(x - 4, r.top(), 8, r.height())
                path = rrect(cell, 4)
                p.fillPath(path, qc("#ffffff", 14))
                on = max(0.0, min(1.0, fill - k))
                if on > 0:
                    p.fillPath(path, vgrad(cell.top(), cell.bottom(), [(0, qc(acc.lighter(130), int(255 * on))),
                                                                        (1, qc(acc, int(200 * on)))]))
        p.setPen(Qt.NoPen)
        p.setBrush(qc(acc, 110 + int(145 * max(self.kick, self.snare))))
        p.drawEllipse(r.center(), 3, 3)

    def vis_colours(self):
        return None

    def style_now_playing(self, page, compact):
        super().style_now_playing(page, compact)
        f = theme.display_font(22 if compact else 28, 2.0)
        page.title.setFont(f)
        f = theme.body_font(17 if compact else 20, QFont.Bold)
        page.artist_btn.setFont(f)
        page.album_btn.setFont(theme.body_font(14))
        for w_ in (page.specs_lbl, page.dj_match_lbl, page.pos, page.dur):
            w_.setFont(theme.display_font(9, 1.4))
        colour_label(page.title, INK)
        colour_label(page.album_btn, "#aab6c3")
        colour_label(page.specs_lbl, SUB)
        colour_label(page.pos, "#aab6c3")
        colour_label(page.dur, "#aab6c3")

    def style_accent(self, page, c):
        colour_label(page.artist_btn, c)
        colour_label(page.dj_match_lbl, c)

    def layout_player(self, page, holder, compact):
        from ..widgets import SkinFrame

        outer = box("v", parent=holder)
        body = box("h", (46, 36, 46, 14) if not compact else (22, 18, 22, 8), 52 if not compact else 22)
        page.vis.setFixedHeight(70 if not compact else 50)
        body.addWidget(CoverColumn(page.cover, [page.vis], 12), 0)
        right = box("v")
        right.addLayout(self.info_block(page))
        right.addSpacing(16)
        right.addWidget(page.beat)
        page.beat.show()
        right.addSpacing(14)
        right.addWidget(page.deck, 1)
        body.addLayout(right, 1)
        outer.addLayout(body, 1)
        console = SkinFrame("console")
        self.build_console(page, console, (100, 22, 100, 34) if not compact else (70, 16, 70, 28), 6)
        outer.addWidget(console)

    def style_minibar(self, mb):
        super().style_minibar(mb)
        mb.title.setFont(theme.body_font(14, QFont.DemiBold))
        for w_ in (mb.pos, mb.dur):
            w_.setFont(theme.display_font(8, 1.0))
        mb.thumb.setFixedSize(54, 54)
        mb.thumb.setIconSize(QSize(50, 50))
        mb.thumb.setStyleSheet("QToolButton { border: 1px solid rgba(255,255,255,40); border-radius: 6px; background: transparent; }"
                               "QToolButton:hover { border-color: #4fd8ff; }")

    def extra_qss(self):
        key = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #4a5563, stop:0.48 #2a313b, stop:0.52 #1c222a, stop:1 #262d37)"
        lit = "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #a6f0ff, stop:0.48 #33bdf0, stop:0.52 #0a86c0, stop:1 #29b8ee)"
        return f"""
#Title {{ font-family: "Michroma"; font-size: 22px; letter-spacing: 2px; color: #e3eaf2; }}
#Section {{ color: #4fd8ff; font-family: "Michroma"; font-size: 8px; letter-spacing: 1.6px; }}
QTableView, QTreeView, QListView {{ background: rgba(10,13,18,170); border: 1px solid rgba(255,255,255,22); border-radius: 10px; }}
QHeaderView::section {{ background: {key}; color: #aab6c3; border: none; border-right: 1px solid #0a0c0f;
    font-family: "Michroma"; font-size: 8px; letter-spacing: 1px; padding: 7px 10px; }}
QTableView::item:selected, QTreeView::item:selected {{ background: rgba(79,216,255,42); color: #ffffff; }}
QListWidget::item:selected {{ background: rgba(79,216,255,40); color: #ffffff; border-radius: 8px; }}
QLineEdit {{ background: rgba(7,10,14,215); border: 1px solid #303946; border-radius: 14px; color: #e3eaf2; padding: 4px 12px; }}
QLineEdit:focus {{ border-color: #4fd8ff; }}
QMenu {{ background: #181e26; border: 1px solid #2c3440; border-radius: 10px; }}
QMenu::item:selected {{ background: rgba(79,216,255,45); color: #ffffff; border-radius: 6px; }}
QPushButton#Pill, QPushButton#MiniChip, QPushButton#SubTab, QPushButton#Seg, QPushButton#GhostPill, QPushButton#DbBadge {{
    background: {key}; color: #c3ceda; border: 1px solid rgba(154,166,181,110); border-radius: 13px;
    font-family: "Exo 2"; font-weight: 600; }}
QPushButton#Seg {{ font-family: "Michroma"; font-size: 8px; letter-spacing: 1px; }}
QPushButton#Pill:checked, QPushButton#MiniChip:checked, QPushButton#SubTab:checked, QPushButton#Seg:checked,
QPushButton#GhostPill:checked, QPushButton#PillAqua {{ background: {lit}; color: #03202c; border: 1px solid #e8f9ff; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: rgba(255,255,255,40); border-radius: 3px; }}
"""
