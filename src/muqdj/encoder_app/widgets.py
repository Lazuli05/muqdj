"""Reusable building blocks: cards, stat tiles, the ranked result list."""

from __future__ import annotations

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListView, QPushButton, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget, QButtonGroup)

from . import theme


def fmt_time(seconds: float | None) -> str:
    if seconds is None or seconds != seconds:
        return "–"
    s = int(seconds)
    if s >= 3600:
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"


def label(text: str = "", name: str | None = None, wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def button(text: str, icon: str | None = None, name: str | None = None, colour: str = theme.TEXT) -> QPushButton:
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    if icon:
        b.setIcon(theme.icon(icon, "white" if name == "Primary" else colour, 16))
    b.setCursor(Qt.PointingHandCursor)
    return b


class Card(QFrame):
    def __init__(self, title: str = "", hint: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(18, 16, 18, 18)
        self.body.setSpacing(12)
        if title:
            head = QVBoxLayout()
            head.setSpacing(2)
            head.addWidget(label(title, "CardTitle"))
            if hint:
                head.addWidget(label(hint, "CardHint", wrap=True))
            self.body.addLayout(head)


class StatTile(QWidget):
    def __init__(self, caption: str, value: str = "–"):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.value = label(value, "StatValue")
        lay.addWidget(self.value)
        lay.addWidget(label(caption, "StatLabel"))

    def set(self, value: str):
        self.value.setText(value)


class Pill(QLabel):
    def __init__(self, text: str = ""):
        super().__init__(text)
        self.setObjectName("Pill")
        self.set_tone("muted", text)

    def set_tone(self, tone: str, text: str):
        colours = {"muted": theme.MUTED, "ok": theme.ACCENT_2, "busy": theme.WARN, "bad": theme.DANGER, "accent": theme.ACCENT}
        c = QColor(colours[tone])
        self.setText(text)
        self.setStyleSheet(f"color: {c.name()}; background: rgba({c.red()},{c.green()},{c.blue()},30); "
                           f"border: 1px solid rgba({c.red()},{c.green()},{c.blue()},90); border-radius: 9px; padding: 3px 10px;")


class Segmented(QWidget):
    changed = Signal(int)

    def __init__(self, options: list[str]):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        for i, text in enumerate(options):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setObjectName("SegL" if i == 0 else "SegR")
            self.group.addButton(b, i)
            lay.addWidget(b)
        self.group.button(0).setChecked(True)
        self.group.idClicked.connect(self.changed.emit)

    def index(self) -> int:
        return self.group.checkedId()


class ResultModel(QAbstractListModel):
    """Rows of (track_id, score, title, subtitle, rank_label)."""

    def __init__(self):
        super().__init__()
        self.rows: list[tuple[int, float, str, str, str]] = []
        self.top = 1.0

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.top = max((r[1] for r in rows), default=1.0)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if role == Qt.UserRole:
            return self.rows[index.row()]
        if role == Qt.DisplayRole:
            return self.rows[index.row()][2]
        return None


class ResultDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(200, 52)

    def paint(self, p: QPainter, option, index):
        track_id, score, title, sub, rank = index.data(Qt.UserRole)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = option.rect.adjusted(2, 2, -2, -2)
        if option.state & QStyle.State_Selected:
            p.setBrush(QColor(theme.SURFACE_3))
        elif option.state & QStyle.State_MouseOver:
            p.setBrush(QColor(theme.SURFACE_2))
        else:
            p.setBrush(Qt.NoBrush)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(r, 8, 8)

        f = QFont(option.font)
        p.setFont(f)
        p.setPen(QColor(theme.FAINT))
        p.drawText(QRect(r.left() + 8, r.top(), 26, r.height()), Qt.AlignVCenter | Qt.AlignRight, rank)

        bar_w = 70
        text_r = QRect(r.left() + 46, r.top() + 7, r.width() - 46 - bar_w - 70, 20)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(text_r, Qt.AlignVCenter | Qt.AlignLeft, p.fontMetrics().elidedText(title, Qt.ElideRight, text_r.width()))
        f.setWeight(QFont.Normal)
        f.setPointSizeF(f.pointSizeF() * 0.92)
        p.setFont(f)
        p.setPen(QColor(theme.MUTED))
        sub_r = text_r.translated(0, 19)
        p.drawText(sub_r, Qt.AlignVCenter | Qt.AlignLeft, p.fontMetrics().elidedText(sub, Qt.ElideRight, sub_r.width()))

        bx = r.right() - bar_w - 56
        by = r.center().y() - 2
        track = QPainterPath()
        track.addRoundedRect(QRectF(bx, by, bar_w, 4), 2, 2)
        p.fillPath(track, QColor(theme.SURFACE_3))
        fill = QPainterPath()
        top = index.model().top
        amount = max(0.0, min(1.0, score / top)) if top > 0 else 0.0
        fill.addRoundedRect(QRectF(bx, by, max(4.0, bar_w * amount), 4), 2, 2)
        p.fillPath(fill, QColor(theme.ACCENT))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRect(bx + bar_w + 6, r.top(), 46, r.height()), Qt.AlignVCenter | Qt.AlignLeft, f"{score:.2f}")
        p.restore()


class ResultList(QListView):
    picked = Signal(int)
    activated_track = Signal(int)

    def __init__(self):
        super().__init__()
        self.model_ = ResultModel()
        self.setModel(self.model_)
        self.setItemDelegate(ResultDelegate(self))
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.clicked.connect(lambda i: self.picked.emit(i.data(Qt.UserRole)[0]))
        self.doubleClicked.connect(lambda i: self.activated_track.emit(i.data(Qt.UserRole)[0]))

    def show_results(self, results: list[tuple[int, float]], tracks: dict, numbered: bool = True):
        rows = []
        for n, (tid, score) in enumerate(results, 1):
            t = tracks.get(tid)
            if t is None:
                continue
            sub = " · ".join(x for x in (t.artist, t.album) if x) or t.path
            rows.append((tid, score, t.title, sub, str(n) if numbered else ""))
        self.model_.set_rows(rows)


class EmptyState(QWidget):
    def __init__(self, icon_name: str, title: str, text: str):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.addStretch(1)
        ic = QLabel()
        ic.setPixmap(theme.icon_pixmap(icon_name, theme.FAINT, 40))
        ic.setAlignment(Qt.AlignCenter)
        lay.addWidget(ic)
        t = label(title, "Big")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)
        s = label(text, "Muted", wrap=True)
        s.setAlignment(Qt.AlignCenter)
        lay.addWidget(s)
        lay.addStretch(1)


def page_header(title: str, subtitle: str) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    lay.addWidget(label(title, "PageTitle"))
    lay.addWidget(label(subtitle, "PageSub", wrap=True))
    return w
