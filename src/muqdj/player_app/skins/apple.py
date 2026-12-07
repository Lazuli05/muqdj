"""Apple: OS X El Capitan, around 2015. A unified light toolbar with the traffic lights, thin line
icons and a centred status display, text tabs centred under it, and a Now Playing page lit by a
blurred wash of the album art behind frosted vibrancy."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen

from .. import theme
from .base import CoverColumn, Skin, beat_cells, box, colour_label
from .paint import qc, rrect, shadow, vgrad


class AppleSkin(Skin):
    id = "apple"
    nav = "top"
    nav_full_labels = True
    top_height = 40
    minibar_top = True
    minibar_height = 64
    console_on_player = False
    seek_height = 12
    volume_size = (90, 16)
    cover_valign = "top"
    beat_height = 18

    def dark(self) -> bool:
        return self.t.mode == "dark"

    def ink(self, on_frame=True):
        return QColor("#ececec") if self.dark() else QColor("#1d1d1f")

    def sub(self) -> QColor:
        return QColor("#9a9a9f") if self.dark() else QColor("#86868b")

    def hair(self) -> QColor:
        return QColor(255, 255, 255, 26) if self.dark() else QColor(0, 0, 0, 30)

    def red(self) -> QColor:
        return QColor(self.t.accent)

    def frame_ink(self, kind):
        return self.ink(), self.sub()

    def paint_backdrop(self, p, r):
        p.fillRect(r, QColor("#1e1e1e") if self.dark() else QColor("#f5f5f7"))

    def page_overlay(self, p, page):
        if self.ambient is None:
            return
        r = QRectF(page.rect())
        p.save()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setOpacity(0.55 if not self.dark() else 0.5)
        p.drawImage(r.adjusted(-r.width() * 0.2, -r.height() * 0.2, r.width() * 0.2, r.height() * 0.2), self.ambient)
        p.restore()
        p.fillRect(r, QColor(245, 245, 247, 185) if not self.dark() else QColor(24, 24, 26, 190))

    def _toolbar(self, p, r, top: bool):
        if self.dark():
            stops = [(0, "#3d3d3f"), (1, "#323234")] if top else [(0, "#323234"), (1, "#2a2a2c")]
            line = QColor("#0e0e0e")
        else:
            stops = [(0, "#ececec"), (1, "#e2e2e2")] if top else [(0, "#e2e2e2"), (1, "#d6d6d6")]
            line = QColor("#b4b4b4")
        p.fillRect(r, vgrad(r.top(), r.bottom(), stops))
        if not top:
            p.setPen(QPen(line, 1))
            p.drawLine(QPointF(r.left(), r.bottom() - 0.5), QPointF(r.right(), r.bottom() - 0.5))

    def frame_nav_top(self, p, w, r):
        self._toolbar(p, r, True)

    def frame_minibar(self, p, w, r):
        self._toolbar(p, r, False)

    def nav_button_size(self, b):
        fm = QFontMetrics(theme.body_font(13, QFont.DemiBold))
        return fm.horizontalAdvance(b.label) + 28, 26

    def nav_button(self, p, b):
        r = QRectF(b.rect()).adjusted(1, 1, -1, -1)
        if b.isChecked():
            p.fillPath(rrect(r, 5), QColor(0, 0, 0, 34) if not self.dark() else QColor(255, 255, 255, 34))
        elif b.hover:
            p.fillPath(rrect(r, 5), QColor(0, 0, 0, 14) if not self.dark() else QColor(255, 255, 255, 14))
        p.setFont(theme.body_font(13, QFont.DemiBold if b.isChecked() else QFont.Normal))
        p.setPen(self.ink() if b.isChecked() else (QColor("#c9c9cc") if self.dark() else QColor("#3a3a3c")))
        p.drawText(r, Qt.AlignCenter, b.label)

    def style_nav(self, win):
        super().style_nav(win)
        win._traffic.show()
        win._top_logo.hide()
        win._top_brand.hide()
        win._top_nav_layout.setStretch(win._top_lead_idx, 1)
        win._top_nav_layout.setContentsMargins(12, 0, 16, 0)
        win._top_lib_lbl.setFont(theme.body_font(12))
        colour_label(win._top_lib_lbl, self.sub())

    def frame_display(self, p, w, r):
        rr = r.adjusted(0.5, 0.5, -0.5, -0.5)
        path = rrect(rr, 5)
        if self.dark():
            p.fillPath(path, QColor("#2b2b2d"))
            p.setPen(QPen(QColor("#4a4a4c"), 1))
        else:
            p.fillPath(path, vgrad(rr.top(), rr.bottom(), [(0, "#fbfbfb"), (1, "#f2f2f2")]))
            p.setPen(QPen(QColor("#c3c3c3"), 1))
        p.drawPath(path)

    def button(self, p, b):
        r = QRectF(b.rect())
        on, down, hover, en = b.isChecked(), b.isDown(), b.hover, b.isEnabled()
        ink = self.ink()
        if b.role == "play":
            if self.kick > 0.05:
                c = r.center()
                rad = min(r.width(), r.height()) / 2 - 2
                p.setPen(Qt.NoPen)
                p.setBrush(qc(self.red(), int(60 * self.kick)))
                p.drawEllipse(c, rad, rad)
            self.draw_icon(p, b, r, ink.darker(130) if down else ink, 0.56)
            return
        if b.role == "skip":
            self.draw_icon(p, b, r, ink.darker(130) if down else (ink if hover else qc(ink, 200)), 0.5)
            return
        if b.text():
            rr = r.adjusted(1, 3, -1, -3)
            path = rrect(rr, 5)
            if on:
                p.fillPath(path, self.red())
            else:
                p.fillPath(path, QColor(255, 255, 255, 200) if not self.dark() else QColor(255, 255, 255, 14))
                p.setPen(QPen(QColor("#c6c6c8") if not self.dark() else QColor("#4a4a4c"), 1))
                p.drawPath(path)
            fg = QColor("#ffffff") if on else (ink if en else qc(ink, 90))
            self.draw_icon(p, b, rr, fg, 0.5)
            return
        if hover or down:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 22 if down else 12) if not self.dark() else QColor(255, 255, 255, 22 if down else 12))
            c = r.center()
            rad = min(r.width(), r.height()) / 2 - 3
            p.drawEllipse(c, rad, rad)
        fg = self.red() if on else (qc(ink, 80) if not en else (ink if hover else qc(ink, 190)))
        self.draw_icon(p, b, r, fg, 0.5)

    def seek_geometry(self, s):
        return 6.0, s.width() - 12.0

    def seek(self, p, s):
        pad, w = self.seek_geometry(s)
        cy = s.height() / 2
        p.fillRect(QRectF(pad, cy - 1.5, w, 3), self.hair() if not self.dark() else QColor(255, 255, 255, 40))
        kx = pad + s.fraction() * w
        p.fillRect(QRectF(pad, cy - 1.5, kx - pad, 3), QColor("#8e8e93") if not self.dark() else QColor("#c7c7cc"))
        if s.hovered or s.dragging:
            p.setPen(QPen(QColor(0, 0, 0, 60), 0.8))
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(QPointF(kx, cy), 5, 5)
        else:
            p.fillRect(QRectF(kx - 0.75, cy - 5, 1.5, 10), self.ink())

    def volume(self, p, v):
        pad, w = self.seek_geometry(v)
        cy = v.height() / 2
        track = QRectF(pad, cy - 1.5, w, 3)
        p.fillPath(rrect(track, 1.5), QColor(0, 0, 0, 40) if not self.dark() else QColor(255, 255, 255, 40))
        kx = pad + v.fraction() * w
        p.fillPath(rrect(QRectF(pad, cy - 1.5, kx - pad, 3), 1.5), QColor("#8e8e93") if not self.dark() else QColor("#d1d1d6"))
        shadow(p, QRectF(kx - 6, cy - 6, 12, 12), 6, 2, 1, QColor(0, 0, 0, 70), True)
        p.setPen(QPen(QColor(0, 0, 0, 50), 0.6))
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(kx, cy), 6, 6)

    def cover(self, p, img, box_):
        side = min(box_.width(), box_.height()) - 28
        r = QRectF(box_.center().x() - side / 2, box_.top() + 6, side, side)
        shadow(p, r, 6, 24, 12, QColor(0, 0, 0, 80 if not self.dark() else 150))
        clip = rrect(r, 6)
        p.save()
        p.setClipPath(clip)
        p.drawImage(r, img)
        p.restore()
        p.setPen(QPen(QColor(0, 0, 0, 30), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(clip)

    def cover_hint_inset(self, side):
        return 22

    def beat(self, p, m):
        r = QRectF(m.rect()).adjusted(0, 3, 0, -3)
        n = 8
        side = min(r.height(), 12.0)
        off = QColor(0, 0, 0, 30) if not self.dark() else QColor(255, 255, 255, 30)
        onc = self.ink()
        p.setPen(Qt.NoPen)
        cells = beat_cells(m, QRectF(r.left(), r.top(), min(r.width(), 300), r.height()), n, 8, 0)
        for s_, k, c, pitch, on in cells:
            q = QRectF(c.x() - side / 2, c.y() - side / 2, side, side)
            p.setBrush(off)
            p.drawRoundedRect(q, 2, 2)
            if on > 0:
                col = self.red() if k >= n - 2 else onc
                p.setBrush(qc(col, int(230 * on)))
                p.drawRoundedRect(q, 2, 2)

    def style_now_playing(self, page, compact):
        page.title.setFont(theme.title_font(26 if compact else 34, QFont.DemiBold))
        page.artist_btn.setFont(theme.body_font(16 if compact else 19, QFont.Normal))
        page.album_btn.setFont(theme.body_font(14))
        for w_ in (page.specs_lbl, page.dj_match_lbl):
            w_.setFont(theme.body_font(11))
        colour_label(page.title, self.ink())
        colour_label(page.artist_btn, self.red())
        colour_label(page.album_btn, self.sub())
        colour_label(page.specs_lbl, self.sub())
        colour_label(page.dj_match_lbl, self.red())

    def style_accent(self, page, c):
        colour_label(page.artist_btn, self.red())

    def vis_colours(self):
        return (QColor("#8e8e93"), self.red()) if not self.dark() else (QColor("#c7c7cc"), self.red())

    def frame_list(self, p, w, r):
        path = rrect(r.adjusted(0.5, 0.5, -0.5, -0.5), 8)
        p.fillPath(path, QColor(255, 255, 255, 170) if not self.dark() else QColor(40, 40, 42, 170))
        p.setPen(QPen(self.hair(), 1))
        p.drawPath(path)

    def layout_player(self, page, holder, compact):
        from ..widgets import SkinFrame

        outer = box("v", parent=holder)
        body = box("h", (44, 30, 44, 26) if not compact else (20, 16, 20, 14), 44 if not compact else 20)
        page.vis.setFixedHeight(48 if not compact else 36)
        body.addWidget(CoverColumn(page.cover, [page.vis], 8, 0.52), 0)
        right = box("v")
        right.addLayout(self.info_block(page, chips=True, spacing=3))
        right.addSpacing(14)
        right.addWidget(page.beat)
        page.beat.show()
        right.addSpacing(16)
        card = SkinFrame("list")
        cl = box("v", (14, 12, 8, 6), 6, card)
        cl.addWidget(page.deck, 1)
        right.addWidget(card, 1)
        body.addLayout(right, 1)
        outer.addLayout(body, 1)

    def layout_minibar(self, mb, holder, compact):
        from ..widgets import SkinFrame

        from PySide6.QtWidgets import QGridLayout
        grid = QGridLayout(holder)
        grid.setContentsMargins(20, 6, 20, 8)
        grid.setHorizontalSpacing(16)
        left = box("h", spacing=10)
        mb.transport.show()
        left.addWidget(mb.transport)
        left.addSpacing(8)
        left.addWidget(mb.mute_btn)
        left.addWidget(mb.vol)
        left.addStretch(1)
        disp = SkinFrame("display")
        disp.setFixedHeight(48)
        disp.setMinimumWidth(300)
        disp.setMaximumWidth(520)
        dl = box("h", (0, 0, 12, 0), 10, disp)
        mb.thumb.setFixedSize(48, 48)
        mb.thumb.setIconSize(QSize(48, 48))
        dl.addWidget(mb.thumb)
        col = box("v", (0, 4, 0, 2), 0)
        col.addWidget(mb.info_box)
        srow = box("h", spacing=6)
        srow.addWidget(mb.pos)
        srow.addWidget(mb.seek, 1)
        srow.addWidget(mb.dur)
        col.addLayout(srow)
        dl.addLayout(col, 1)
        right = box("h", spacing=10)
        right.addStretch(1)
        right.addWidget(mb.heart)
        right.addWidget(mb.mini_btn)
        grid.addLayout(left, 0, 0)
        grid.addWidget(disp, 0, 1)
        grid.addLayout(right, 0, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 3)
        grid.setColumnStretch(2, 1)
        m = max(left.sizeHint().width(), right.sizeHint().width())
        grid.setColumnMinimumWidth(0, m)
        grid.setColumnMinimumWidth(2, m)

    def style_minibar(self, mb):
        super().style_minibar(mb)
        mb.info_box.setMinimumWidth(0)
        mb.info_box.setMaximumWidth(16777215)
        mb.title.setFont(theme.body_font(12, QFont.DemiBold))
        mb.artist.setFont(theme.body_font(11))
        mb.title.setAlignment(Qt.AlignCenter)
        mb.artist.setAlignment(Qt.AlignCenter)
        colour_label(mb.title, self.ink())
        colour_label(mb.artist, self.sub())
        for w_ in (mb.pos, mb.dur):
            w_.setFont(theme.body_font(10))
            colour_label(w_, self.sub())
        mb.thumb.setFixedSize(48, 48)
        mb.thumb.setIconSize(QSize(48, 48))
        mb.thumb.setStyleSheet("QToolButton { border: none; border-top-left-radius: 5px; border-bottom-left-radius: 5px;"
                               " background: transparent; }")

    def icon_colour(self, name):
        return None

    def extra_qss(self):
        d = self.dark()
        text = "#ececec" if d else "#1d1d1f"
        sub = "#9a9a9f" if d else "#86868b"
        card = "rgba(44,44,46,235)" if d else "rgba(255,255,255,235)"
        line = "rgba(255,255,255,22)" if d else "rgba(0,0,0,22)"
        red = self.t.accent
        field = "#2c2c2e" if d else "#ffffff"
        btn = "#3a3a3c" if d else "#ffffff"
        btn_bd = "#4a4a4c" if d else "#c6c6c8"
        return f"""
#Title {{ font-family: "Segoe UI Variable Display", "Segoe UI"; font-weight: 700; font-size: 28px; color: {text}; }}
#Sub, #Faint, #Crumb {{ color: {sub}; }}
#Section {{ color: {sub}; font-size: 11px; font-weight: 600; letter-spacing: 0.3px; }}
#Glass, #Popover, #WelcomeCard, #InspectorCard {{ background: {card}; border: 1px solid {line}; border-radius: 10px; }}
QTableView, QTreeView, QListView {{ background: {card}; alternate-background-color: {line}; border: 1px solid {line};
    border-radius: 8px; color: {text}; }}
QHeaderView::section {{ background: transparent; color: {sub}; border: none; border-bottom: 1px solid {line};
    padding: 6px 10px; font-weight: 600; }}
QTableView::item:selected, QTreeView::item:selected, QListWidget::item:selected {{ background: {red}; color: white; }}
QLineEdit {{ background: {field}; border: 1px solid {btn_bd}; border-radius: 6px; color: {text}; padding: 3px 8px; }}
QLineEdit:focus {{ border: 2px solid rgba(250,45,72,140); }}
QMenu {{ background: {card}; border: 1px solid {line}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ color: {text}; padding: 4px 18px; border-radius: 4px; }}
QMenu::item:selected {{ background: {red}; color: white; }}
QPushButton#Pill, QPushButton#MiniChip, QPushButton#SubTab, QPushButton#Seg, QPushButton#GhostPill, QPushButton#DbBadge {{
    background: {btn}; color: {text}; border: 1px solid {btn_bd}; border-radius: 6px; font-weight: 500; }}
QPushButton#Pill:hover, QPushButton#MiniChip:hover, QPushButton#SubTab:hover, QPushButton#Seg:hover {{ background: {line}; }}
QPushButton#Pill:checked, QPushButton#MiniChip:checked, QPushButton#SubTab:checked, QPushButton#Seg:checked,
QPushButton#GhostPill:checked, QPushButton#PillAqua {{ background: {red}; color: white; border-color: {red}; }}
QScrollBar:vertical {{ background: transparent; width: 8px; }}
QScrollBar::handle:vertical {{ background: rgba(128,128,128,110); border-radius: 4px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; }}
QScrollBar::handle:horizontal {{ background: rgba(128,128,128,110); border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
"""
