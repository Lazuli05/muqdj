"""The skin contract. Every theme subclasses Skin and overrides what makes it itself:
the backdrop, the material of panels, buttons, seek bar and volume, the cover frame,
the navigation shell, and how the Now Playing page and mini bar are laid out."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from .. import theme
from .paint import qc, rrect, shadow, vgrad, make_pixmap


def swap_holder(container: QWidget, holder: QWidget, attr: str = "_skin_holder", index: int = 0, stretch: int = 1):
    lay = container.layout()
    old = getattr(container, attr, None)
    lay.insertWidget(index, holder, stretch)
    setattr(container, attr, holder)
    if old is not None:
        old.hide()
        old.setParent(None)
        old.deleteLater()


def box(kind: str = "v", margins=(0, 0, 0, 0), spacing: int = 0, parent: QWidget | None = None):
    lay = QVBoxLayout(parent) if kind == "v" else QHBoxLayout(parent)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    return lay


def colour_label(w, colour, extra: str = ""):
    w.setStyleSheet(f"color: {qc(colour).name(QColor.HexArgb)}; background: transparent; {extra}")


class Skin:
    id = "base"
    nav = "side"
    nav_full_labels = True
    side_width = 200
    top_height = 52
    minibar_top = False
    minibar_height = 72
    seek_height = 22
    volume_kind = "slider"
    volume_size = (100, 22)
    cover_reflection = 0.0
    show_vis = True
    show_beat = True
    beat_height = 30
    console_on_player = True
    accent_from_cover = False
    cover_valign = "center"

    def __init__(self):
        self._bd_cache: dict = {}
        self.accent = QColor("#3daee9")
        self.ambient: QImage | None = None
        self.kick = 0.0
        self.snare = 0.0

    @property
    def t(self) -> theme.ThemeSpec:
        return theme.active_theme()

    def ink(self, on_frame: bool = True) -> QColor:
        return QColor(self.t.text)

    def frame_ink(self, kind: str) -> tuple[QColor, QColor]:
        return QColor(self.t.text), QColor(self.t.muted)

    def font(self, role: str, px: int, weight=QFont.Normal) -> QFont:
        if role in ("title", "display"):
            return theme.display_font(px) if role == "display" else theme.title_font(px, weight)
        return theme.body_font(px, weight)

    def backdrop_pixmap(self, w: int, h: int, dpr: float) -> QPixmap:
        key = (self.t.id, self.t.mode, w, h, round(dpr, 2))
        px = self._bd_cache.get(key)
        if px is None:
            if len(self._bd_cache) > 4:
                self._bd_cache.clear()
            px = make_pixmap(w, h, dpr)
            p = QPainter(px)
            p.setRenderHint(QPainter.Antialiasing)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            self.paint_backdrop(p, QRectF(0, 0, w, h))
            p.end()
            self._bd_cache[key] = px
        return px

    def paint_backdrop(self, p: QPainter, r: QRectF):
        p.fillRect(r, QColor(self.t.bg_top))

    def page_overlay(self, p: QPainter, page: QWidget):
        pass

    def frame(self, p: QPainter, w: QWidget, kind: str):
        fn = getattr(self, f"frame_{kind}", None)
        r = QRectF(w.rect())
        if fn is not None:
            fn(p, w, r)
        else:
            self.frame_card(p, w, r)

    def frame_card(self, p: QPainter, w: QWidget, r: QRectF):
        t = self.t
        path = rrect(r.adjusted(0.5, 0.5, -0.5, -0.5), 6)
        p.fillPath(path, QColor(t.panel))
        p.setPen(QPen(QColor(t.edge), 1))
        p.drawPath(path)

    def frame_plain(self, p, w, r):
        pass

    frame_cover = frame_plain
    frame_info = frame_plain
    frame_vis = frame_plain

    def frame_console(self, p, w, r):
        t = self.t
        p.fillRect(r, QColor(t.panel))
        p.setPen(QPen(QColor(t.edge), 1))
        p.drawLine(r.topLeft() + QPointF(0, 0.5), r.topRight() + QPointF(0, 0.5))

    def frame_minibar(self, p, w, r):
        self.frame_console(p, w, r)

    def frame_nav_side(self, p, w, r):
        t = self.t
        p.fillRect(r, QColor(t.sidebar_grad) if not t.sidebar_grad.startswith("q") else QColor(t.panel))
        p.setPen(QPen(QColor(t.sidebar_border), 1))
        p.drawLine(QPointF(r.right() - 0.5, r.top()), QPointF(r.right() - 0.5, r.bottom()))

    def frame_nav_top(self, p, w, r):
        t = self.t
        p.fillRect(r, QColor(t.panel))
        p.setPen(QPen(QColor(t.sidebar_border), 1))
        p.drawLine(QPointF(r.left(), r.bottom() - 0.5), QPointF(r.right(), r.bottom() - 0.5))

    def frame_queue(self, p, w, r):
        self.frame_card(p, w, r)

    def frame_lyrics(self, p, w, r):
        pass

    def button(self, p: QPainter, b):
        t = self.t
        r = QRectF(b.rect()).adjusted(1, 1, -1, -1)
        on, down, hover, en = b.isChecked(), b.isDown(), b.hover, b.isEnabled()
        role = b.role
        acc = QColor(t.accent)
        if role == "play":
            c = QPointF(r.center())
            rad = min(r.width(), r.height()) / 2 - 1
            p.setPen(Qt.NoPen)
            if self.kick > 0.05:
                p.setBrush(qc(acc, int(90 * self.kick)))
                p.drawEllipse(c, rad, rad)
                rad -= 3
            p.setBrush(acc.lighter(112) if hover else (acc.darker(112) if down else acc))
            p.drawEllipse(c, rad, rad)
            self.draw_icon(p, b, r, QColor(t.accent_fg), 0.42)
            return
        path = rrect(r, 4 if role == "pill" or b.text() else r.height() / 2)
        if on:
            p.fillPath(path, qc(acc, 60))
            p.setPen(QPen(qc(acc, 200), 1))
            p.drawPath(path)
        elif down:
            p.fillPath(path, qc(t.text, 40))
        elif hover:
            p.fillPath(path, qc(t.text, 22))
        elif b.text():
            p.setPen(QPen(QColor(t.edge), 1))
            p.drawPath(path)
        fg = acc if on else (QColor(t.faint) if not en else QColor(t.text))
        self.draw_icon(p, b, r, fg, 0.5 if role == "skip" else 0.5)

    def draw_icon(self, p: QPainter, b, r: QRectF, fg: QColor, scale: float = 0.46, dy: float = 0.0,
                  emboss: QColor | None = None):
        isz = max(8, int(r.height() * scale))
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if b.text():
            x = round(r.left() + max(10.0, r.height() * 0.3))
            y = round(r.center().y() - isz / 2 + dy)
            if emboss is not None:
                p.drawPixmap(QPointF(x, y + 1), theme.icon_pixmap(b.icon_name, emboss.name(), isz,
                                                                   b.devicePixelRatioF()))
            p.drawPixmap(QPointF(x, y), theme.icon_pixmap(b.icon_name, fg.name(), isz, b.devicePixelRatioF()))
            f = theme.body_font(max(10, int((b.d - 4) * 0.32)), QFont.DemiBold)
            f.setLetterSpacing(QFont.AbsoluteSpacing, 0.4)
            p.setFont(f)
            tr = QRectF(x + isz + 6, r.top() + dy, r.width(), r.height())
            if emboss is not None:
                p.setPen(emboss)
                p.drawText(tr.translated(0, 1), Qt.AlignVCenter | Qt.AlignLeft, b.text())
            p.setPen(fg)
            p.drawText(tr, Qt.AlignVCenter | Qt.AlignLeft, b.text())
        else:
            pt = QPointF(round(r.center().x() - isz / 2), round(r.center().y() - isz / 2 + dy))
            if emboss is not None:
                p.drawPixmap(pt + QPointF(0, 1), theme.icon_pixmap(b.icon_name, emboss.name(), isz,
                                                                   b.devicePixelRatioF()))
            p.drawPixmap(pt, theme.icon_pixmap(b.icon_name, fg.name(), isz, b.devicePixelRatioF()))

    def nav_button(self, p: QPainter, b):
        t = self.t
        r = QRectF(b.rect()).adjusted(2, 1, -2, -1)
        on, hover = b.isChecked(), b.hover
        path = rrect(r, 4)
        if on:
            p.fillPath(path, qc(t.accent, 70))
            p.setPen(QPen(qc(t.accent, 220), 1))
            p.drawPath(path)
        elif hover:
            p.fillPath(path, qc(t.text, 18))
        fg = QColor(t.text)
        self.nav_content(p, b, r, fg, fg)

    def nav_content(self, p: QPainter, b, r: QRectF, fg: QColor, icon_col: QColor, isz: int = 18,
                    font: QFont | None = None, align_left: bool = True, under: bool = False, pad: int = 12):
        dpr = b.devicePixelRatioF()
        f = font or theme.body_font(13, QFont.Normal)
        p.setFont(f)
        text = b.label
        if under:
            pm = theme.icon_pixmap(b.icon_name, icon_col.name(), isz, dpr)
            fm = QFontMetrics(f)
            total = isz + 4 + fm.height()
            y0 = r.center().y() - total / 2
            p.drawPixmap(QPointF(round(r.center().x() - isz / 2), round(y0)), pm)
            p.setPen(fg)
            p.drawText(QRectF(r.left(), y0 + isz + 4, r.width(), fm.height()), Qt.AlignHCenter | Qt.AlignTop, text)
            return
        x = r.left() + pad if align_left else None
        fm = QFontMetrics(f)
        if x is None:
            tw = (isz + 8 if b.show_icon else 0) + fm.horizontalAdvance(text)
            x = r.center().x() - tw / 2
        if b.show_icon:
            pm = theme.icon_pixmap(b.icon_name, icon_col.name(), isz, dpr)
            p.drawPixmap(QPointF(round(x), round(r.center().y() - isz / 2)), pm)
            x += isz + 8
        p.setPen(fg)
        p.drawText(QRectF(x, r.top(), r.right() - x, r.height()), Qt.AlignVCenter | Qt.AlignLeft, text)

    def nav_button_size(self, b) -> tuple[int, int]:
        if self.nav == "side":
            return self.side_width - 20, 36
        fm = QFontMetrics(theme.body_font(13))
        return fm.horizontalAdvance(b.label) + 58, 34

    def seek_geometry(self, s) -> tuple[float, float]:
        return 8.0, s.width() - 16.0

    def seek(self, p: QPainter, s):
        t = self.t
        pad, w = self.seek_geometry(s)
        cy = s.height() / 2
        track = QRectF(pad, cy - 2, w, 4)
        p.fillPath(rrect(track, 2), qc(t.text, 40))
        frac = s.fraction()
        kx = pad + frac * w
        if kx > pad:
            p.fillPath(rrect(QRectF(pad, cy - 2, kx - pad, 4), 2), QColor(t.accent))
        rad = 7 if (s.hovered or s.dragging) else 6
        p.setPen(QPen(QColor(t.accent), 1.2))
        p.setBrush(QColor(t.panel))
        p.drawEllipse(QPointF(kx, cy), rad, rad)

    def volume(self, p: QPainter, v):
        self.seek(p, v)

    def cover(self, p: QPainter, img: QImage, box: QRectF):
        r = box.adjusted(10, 6, -10, -14)
        shadow(p, r, 4, 8, 3, QColor(0, 0, 0, 90 if not self.t.is_light else 50))
        clip = rrect(r, 4)
        p.save()
        p.setClipPath(clip)
        p.drawImage(r, img)
        p.restore()
        p.setPen(QPen(qc(self.t.text, 30), 1))
        p.drawPath(clip)

    def cover_hint_inset(self, side: float) -> float:
        return 18.0

    def cover_reflection_paint(self, p: QPainter, img: QImage, box: QRectF, area: QRectF, radius: float = 4,
                               strength: int = 80, inset: float = 0.0):
        inner = box.adjusted(inset, inset, -inset, -inset)
        h = area.height()
        refl = QImage(max(1, int(inner.width())), max(1, int(h)), QImage.Format_ARGB32_Premultiplied)
        refl.fill(Qt.transparent)
        rp = QPainter(refl)
        rp.setRenderHint(QPainter.SmoothPixmapTransform)
        rp.setRenderHint(QPainter.Antialiasing)
        rp.scale(1, -1)
        rp.translate(0, -inner.height())
        rp.setClipPath(rrect(QRectF(0, 0, inner.width(), inner.height()), radius))
        rp.drawImage(QRectF(0, 0, inner.width(), inner.height()), img)
        rp.resetTransform()
        rp.setClipping(False)
        rp.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        rp.fillRect(refl.rect(), vgrad(0, h, [(0, QColor(0, 0, 0, strength)), (0.45, QColor(0, 0, 0, strength // 4)), (1, QColor(0, 0, 0, 0))]))
        rp.end()
        p.drawImage(QPointF(inner.left(), area.top() + 3 - (box.bottom() - inner.bottom())), refl)

    def beat(self, p: QPainter, m):
        t = self.t
        r = QRectF(m.rect()).adjusted(2, 4, -2, -4)
        acc = QColor(t.accent)
        base = qc(t.text, 28)
        p.setPen(Qt.NoPen)
        for side, k, c, pitch, on in beat_cells(m, r, 10, 10, 2):
            h = r.height() * (0.3 + 0.7 * (k + 1) / 10)
            w = min(pitch * 0.42, 6.0)
            cell = QRectF(c.x() - w / 2, c.y() - h / 2, w, h)
            p.setBrush(base)
            p.drawRoundedRect(cell, w / 2, w / 2)
            if on > 0:
                p.setBrush(qc(acc, int(255 * on)))
                p.drawRoundedRect(cell, w / 2, w / 2)
        p.setBrush(qc(acc, 120 + int(135 * max(self.kick, self.snare))))
        p.drawEllipse(r.center(), 2.5, 2.5)

    def glyph(self, name: str) -> str | None:
        return None

    def icon_colour(self, name: str) -> str | None:
        return None

    def extra_qss(self) -> str:
        return ""

    def vis_colours(self) -> tuple[QColor, QColor] | None:
        return None

    def style_now_playing(self, page, compact: bool):
        t = self.t
        for w in (page.title, page.specs_lbl, page.pos, page.dur, page.artist_btn, page.album_btn):
            w.setGraphicsEffect(None)
        page.title.setFont(theme.title_font(22 if compact else 30, QFont.DemiBold))
        page.artist_btn.setFont(theme.body_font(15 if compact else 17, QFont.Normal))
        page.album_btn.setFont(theme.body_font(13))
        for w in (page.specs_lbl, page.dj_match_lbl):
            w.setFont(theme.body_font(11))
        for w in (page.pos, page.dur):
            w.setFont(theme.body_font(11))
        ink, sub = self.frame_ink("info")
        colour_label(page.title, ink)
        colour_label(page.album_btn, sub)
        colour_label(page.specs_lbl, sub)
        colour_label(page.dj_match_lbl, t.accent)
        colour_label(page.artist_btn, t.accent)
        cink, csub = self.frame_ink("console")
        colour_label(page.pos, csub)
        colour_label(page.dur, csub)

    def info_block(self, page, align=Qt.AlignLeft, chips: bool = True, spacing: int = 2) -> QVBoxLayout:
        info = box("v", spacing=spacing)
        page.title.setAlignment(align | Qt.AlignVCenter)
        if chips:
            page.chips.show()
            info.addWidget(page.chips)
            info.addSpacing(6)
        info.addWidget(page.title)
        for w in (page.artist_btn, page.album_btn):
            row = box("h")
            if align == Qt.AlignHCenter:
                row.addStretch(1)
            row.addWidget(w)
            if align != Qt.AlignRight:
                row.addStretch(1)
            info.addLayout(row)
        srow = box("h", spacing=12)
        if align == Qt.AlignHCenter:
            srow.addStretch(1)
        srow.addWidget(page.specs_lbl)
        srow.addWidget(page.dj_match_lbl)
        srow.addStretch(1)
        info.addLayout(srow)
        return info

    def seek_row(self, page, spacing: int = 12, time_w: int = 52) -> QHBoxLayout:
        bar = box("h", spacing=spacing)
        for lbl in (page.pos, page.dur):
            lbl.setFixedWidth(time_w)
            lbl.show()
        page.pos.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        page.dur.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        bar.addWidget(page.pos)
        bar.addWidget(page.seek, 1)
        bar.addWidget(page.dur)
        page.seek.show()
        return bar

    def build_console(self, page, frame: QWidget, margins=(28, 10, 28, 12), spacing: int = 4):
        cl = box("v", margins, spacing, frame)
        cl.addLayout(self.seek_row(page))
        cl.addWidget(page.transport)
        page.transport.show()
        page.seek.show()
        return cl

    def layout_player(self, page, holder: QWidget, compact: bool):
        from ..widgets import SkinFrame

        outer = box("v", parent=holder)
        body = box("h", (40, 32, 40, 24) if not compact else (22, 18, 22, 14), 40 if not compact else 22)
        page.vis.setFixedHeight(72 if not compact else 54)
        body.addWidget(CoverColumn(page.cover, [page.vis, page.beat] if self.show_vis else [page.beat]), 0)
        right = box("v")
        right.addLayout(self.info_block(page))
        right.addSpacing(10)
        right.addWidget(page.deck, 1)
        body.addLayout(right, 1)
        outer.addLayout(body, 1)
        console = SkinFrame("console")
        self.build_console(page, console)
        outer.addWidget(console)

    def layout_minibar(self, mb, holder: QWidget, compact: bool):
        lay = box("h", (14, 8, 18, 8), 12, holder)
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

    def style_accent(self, page, c: QColor):
        colour_label(page.artist_btn, c if self.accent_from_cover else QColor(self.t.accent))

    def style_nav(self, win):
        t = self.t
        ink, sub = self.frame_ink("nav")
        icon = win._brand_icon
        win._logo.setPixmap(theme.icon_pixmap(icon, t.accent, 30))
        win._top_logo.setPixmap(theme.icon_pixmap(icon, t.accent, 22))
        for w in (win._brand1, win._top_brand):
            w.setFont(theme.title_font(15))
            colour_label(w, ink)
        win._brand2.setFont(theme.body_font(10))
        colour_label(win._brand2, sub)
        for w in (win._top_lib_lbl, win._side_lib_lbl):
            w.setFont(theme.body_font(11))
            colour_label(w, sub)
        win._brand2.setVisible(self.nav == "side")
        win._traffic.hide()
        win._top_logo.show()
        win._top_brand.show()
        win._top_nav_layout.setStretch(win._top_lead_idx, 0)
        win._side_layout.setContentsMargins(10, 18, 10, 14)
        win._top_nav_layout.setContentsMargins(18, 0, 18, 0)

    def style_minibar(self, mb):
        mb.info_box.setFixedWidth(155 if mb.compact else 240)
        mb.thumb.setFixedSize(50, 50)
        mb.thumb.setIconSize(mb.thumb.size() - QSize(4, 4))
        mb.title.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        mb.artist.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        ink, sub = self.frame_ink("minibar")
        mb.title.setFont(theme.body_font(13, QFont.DemiBold))
        mb.artist.setFont(theme.body_font(12))
        colour_label(mb.title, ink)
        colour_label(mb.artist, sub)
        colour_label(mb.pos, sub)
        colour_label(mb.dur, sub)
        mb.thumb.setStyleSheet(
            f"QToolButton {{ border: 1px solid {qc(self.t.text, 40).name(QColor.HexArgb)}; border-radius: 4px; background: transparent; }}"
            f"QToolButton:hover {{ border-color: {self.t.accent}; }}")


class CoverColumn(QWidget):
    """Keeps the cover square and as tall as the page allows, with fixed-height widgets stacked under it.
    Its width follows its height so there is no dead space around the art."""

    def __init__(self, cover: QWidget, below=(), spacing: int = 12, max_share: float = 0.5, parent=None):
        super().__init__(parent)
        self.cover = cover
        self.below = [w for w in below if w is not None]
        self.spacing = spacing
        self.max_share = max_share
        for w in [cover, *self.below]:
            w.setParent(self)
            w.show()
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self._last_h = -1

    def _below_h(self) -> int:
        return sum(w.height() if w.maximumHeight() > 4000 else w.maximumHeight() for w in self.below) +             self.spacing * len(self.below)

    def _refl(self) -> float:
        f = getattr(self.cover, "_eff_reflection", None)
        return float(f()) if f is not None else 0.0

    def _side(self, h: int) -> int:
        par = self.parentWidget()
        cap = int(par.width() * self.max_share) if par is not None and par.width() > 0 else 600
        return max(160, min(int((h - self._below_h()) / (1 + self._refl())), cap))

    def sizeHint(self):
        return QSize(self._side(max(self.height(), 300)), 300)

    def minimumSizeHint(self):
        return QSize(160, 160)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        h = self.height()
        side = min(self.width(), self._side(h))
        cover_h = int(round(side * (1 + self._refl())))
        self.cover.setGeometry(0, 0, self.width(), cover_h)
        y = cover_h + self.spacing
        for w in self.below:
            wh = w.maximumHeight() if w.maximumHeight() < 4000 else 60
            w.setGeometry(0, y, self.width(), wh)
            y += wh + self.spacing
        if h != self._last_h:
            self._last_h = h
            self.updateGeometry()


def beat_cells(m, r: QRectF, n: int = 8, center_gap: float = 12.0, pad: float = 4.0):
    """(side, k, centre, pitch, on) for each cell of a mirrored kick | snare meter; on runs 0..1."""
    mid, cy = r.center().x(), r.center().y()
    pitch = max(4.0, (r.width() / 2.0 - center_gap - pad) / n)
    out = []
    for side, sign in ((0, -1), (1, 1)):
        fill = float(m.level[side]) * n
        for k in range(n):
            x = mid + sign * (center_gap + (k + 0.5) * pitch)
            out.append((side, k, QPointF(x, cy), pitch, max(0.0, min(1.0, fill - k))))
    return out


def expanding(w: QWidget):
    w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    return w
