"""Standard Dark / Light: a plain modern desktop app in the KDE Breeze manner.
Flat surfaces, a Places-style sidebar, 1px separators, one accent colour, nothing decorative."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from .. import theme
from .base import CoverColumn, Skin, box, colour_label
from .paint import qc, rrect, shadow


class StandardSkin(Skin):
    id = "standard"
    nav = "side"
    side_width = 210
    minibar_height = 68
    seek_height = 22
    volume_size = (104, 22)
    cover_valign = "top"

    def frame_ink(self, kind):
        t = self.t
        return QColor(t.text), QColor(t.muted)

    def _view(self) -> QColor:
        return QColor(self.t.panel)

    def paint_backdrop(self, p, r):
        p.fillRect(r, QColor(self.t.bg_top))

    def frame_nav_side(self, p, w, r):
        t = self.t
        p.fillRect(r, self._view())
        p.setPen(QPen(QColor(t.edge), 1))
        p.drawLine(QPointF(r.right() - 0.5, r.top()), QPointF(r.right() - 0.5, r.bottom()))

    def frame_console(self, p, w, r):
        t = self.t
        p.fillRect(r, QColor(t.bg_top))
        p.setPen(QPen(QColor(t.edge), 1))
        p.drawLine(QPointF(r.left(), 0.5), QPointF(r.right(), 0.5))

    def frame_minibar(self, p, w, r):
        self.frame_console(p, w, r)

    def frame_card(self, p, w, r):
        t = self.t
        path = rrect(r.adjusted(0.5, 0.5, -0.5, -0.5), 5)
        p.fillPath(path, self._view())
        p.setPen(QPen(QColor(t.edge), 1))
        p.drawPath(path)

    frame_queue = frame_card

    def frame_header(self, p, w, r):
        t = self.t
        p.setPen(QPen(QColor(t.edge), 1))
        p.drawLine(QPointF(r.left(), r.bottom() - 0.5), QPointF(r.right(), r.bottom() - 0.5))

    def nav_button(self, p, b):
        t = self.t
        r = QRectF(b.rect()).adjusted(0.5, 1.5, -0.5, -1.5)
        path = rrect(r, 4)
        acc = QColor(t.accent)
        if b.isChecked():
            p.fillPath(path, qc(acc, 64 if not t.is_light else 52))
            p.setPen(QPen(qc(acc, 255), 1))
            p.drawPath(path)
        elif b.hover:
            p.fillPath(path, qc(acc, 30))
            p.setPen(QPen(qc(acc, 120), 1))
            p.drawPath(path)
        self.nav_content(p, b, r, QColor(t.text), QColor(t.text), 18, theme.body_font(13), pad=10)

    def nav_button_size(self, b):
        return self.side_width - 20, 34

    def button(self, p, b):
        t = self.t
        r = QRectF(b.rect()).adjusted(1, 1, -1, -1)
        on, down, hover, en = b.isChecked(), b.isDown(), b.hover, b.isEnabled()
        acc = QColor(t.accent)
        if b.role == "play":
            c = r.center()
            rad = min(r.width(), r.height()) / 2 - 2
            p.setPen(Qt.NoPen)
            p.setBrush(acc.lighter(110) if hover and not down else (acc.darker(115) if down else acc))
            p.drawEllipse(c, rad, rad)
            self.draw_icon(p, b, r, QColor("#ffffff"), 0.4)
            return
        rad = 4 if b.text() else min(r.width(), r.height()) / 2
        path = rrect(r, rad)
        if on:
            p.fillPath(path, qc(acc, 56))
            p.setPen(QPen(acc, 1))
            p.drawPath(path)
        elif down:
            p.fillPath(path, qc(acc, 70))
        elif hover:
            p.fillPath(path, qc(acc, 28))
            p.setPen(QPen(qc(acc, 150), 1))
            p.drawPath(path)
        elif b.text():
            p.fillPath(path, qc(t.text, 14))
            p.setPen(QPen(QColor(t.edge), 1))
            p.drawPath(path)
        fg = QColor(t.faint) if not en else (acc if on and not t.is_light else (QColor(t.accent_deep) if on else QColor(t.text)))
        self.draw_icon(p, b, r, fg, 0.52 if b.role == "skip" else 0.5)

    def _slider(self, p, s, groove: float, knob: float):
        t = self.t
        pad, w = self.seek_geometry(s)
        cy = s.height() / 2
        track = QRectF(pad, cy - groove / 2, w, groove)
        p.fillPath(rrect(track, groove / 2), qc(t.text, 34 if not t.is_light else 28))
        kx = pad + s.fraction() * w
        if kx > pad:
            p.fillPath(rrect(QRectF(pad, cy - groove / 2, kx - pad, groove), groove / 2), QColor(t.accent))
        hot = s.hovered or s.dragging
        p.setPen(QPen(QColor(t.accent) if hot else qc(t.text, 90), 1.2))
        p.setBrush(QColor(t.bg_top) if not t.is_light else QColor("#ffffff"))
        p.drawEllipse(QPointF(kx, cy), knob, knob)

    def seek_geometry(self, s):
        return 9.0, s.width() - 18.0

    def seek(self, p, s):
        self._slider(p, s, 5, 8)

    def volume(self, p, v):
        self._slider(p, v, 4, 7)

    def cover(self, p, img, box_):
        r = box_.adjusted(6, 4, -6, -8)
        shadow(p, r, 3, 6, 2, QColor(0, 0, 0, 110 if not self.t.is_light else 55))
        clip = rrect(r, 3)
        p.save()
        p.setClipPath(clip)
        p.drawImage(r, img)
        p.restore()
        p.setPen(QPen(qc(self.t.text, 36), 1))
        p.drawPath(clip)

    def cover_hint_inset(self, side):
        return 16

    def style_now_playing(self, page, compact):
        super().style_now_playing(page, compact)
        page.title.setFont(theme.title_font(22 if compact else 30, QFont.DemiBold))
        page.artist_btn.setFont(theme.body_font(15 if compact else 18))

    def style_accent(self, page, c):
        t = self.t
        colour_label(page.artist_btn, t.accent_deep if t.is_light else t.accent)

    def layout_player(self, page, holder, compact):
        from ..widgets import SkinFrame

        outer = box("v", parent=holder)
        body = box("h", (40, 34, 40, 22) if not compact else (22, 18, 22, 12), 40 if not compact else 22)
        page.vis.setFixedHeight(64 if not compact else 50)
        body.addWidget(CoverColumn(page.cover, [page.vis], 14), 0)
        right = box("v")
        right.addLayout(self.info_block(page))
        right.addSpacing(12)
        right.addWidget(page.beat)
        page.beat.show()
        right.addSpacing(14)
        right.addWidget(page.deck, 1)
        body.addLayout(right, 1)
        outer.addLayout(body, 1)
        console = SkinFrame("console")
        self.build_console(page, console, (24, 10, 24, 10), 2)
        outer.addWidget(console)

    def style_nav(self, win):
        super().style_nav(win)
        win._brand1.setFont(theme.title_font(15, QFont.DemiBold))

    def extra_qss(self):
        t = self.t
        return f"""
QHeaderView::section {{ background: {t.panel}; color: {t.muted}; border: none; border-right: 1px solid {t.edge};
    border-bottom: 1px solid {t.edge}; padding: 6px 10px; font-weight: 600; }}
QTableView, QTreeView, QListView {{ background: {t.panel}; border: 1px solid {t.edge}; border-radius: 4px; }}
QTableView::item:selected, QTreeView::item:selected {{ background: {qc(t.accent, 70).name(QColor.HexArgb)}; color: {t.text}; }}
QListWidget::item:selected {{ background: {qc(t.accent, 70).name(QColor.HexArgb)}; color: {t.text}; border: 1px solid {t.accent}; }}
QMenu {{ border-radius: 5px; }}
QMenu::item:selected {{ background: {qc(t.accent, 80).name(QColor.HexArgb)}; color: {t.text}; }}
QPushButton#Pill, QPushButton#MiniChip, QPushButton#SubTab, QPushButton#Seg {{ border-radius: 4px; }}
QPushButton#Pill:checked, QPushButton#MiniChip:checked, QPushButton#SubTab:checked, QPushButton#Seg:checked,
QPushButton#GhostPill:checked {{ background: {qc(t.accent, 60).name(QColor.HexArgb)}; color: {t.text}; border: 1px solid {t.accent}; }}
QLineEdit {{ border-radius: 4px; }}
"""
