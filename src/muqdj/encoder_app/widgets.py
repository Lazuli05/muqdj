"""Reusable building blocks: cards, stat tiles, dynamic pills, flow layout,
toast overlay, ranked result list, and the shared audio preview strip."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel,
    QModelIndex,
    QPoint,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QColor, QDesktopServices, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLayout,
    QListView,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStyle,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme


def fmt_time(seconds: float | None) -> str:
    if seconds is None or seconds != seconds or seconds < 0:
        return "–"
    s = int(seconds)
    if s >= 3600:
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"


def reveal_in_explorer(path: str):
    """Open the system file manager highlighting ``path`` when possible."""
    p = Path(path)
    if sys.platform == "win32":
        if p.exists():
            try:
                subprocess.Popen(["explorer", "/select,", os.path.normpath(str(p))])
                return
            except OSError:
                pass
    target = p if p.is_dir() else p.parent
    if target.exists():
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))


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
        ic_colour = "#03202c" if name == "Primary" else colour
        b.setIcon(theme.icon(icon, ic_colour, 16))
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
    """Status pill styled via dynamic QSS ``tone`` property (no inline stylesheet overrides)."""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self.setObjectName("Pill")
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.setFixedHeight(22)
        self.set_tone("muted", text)

    def set_tone(self, tone: str, text: str):
        valid = tone if tone in ("muted", "ok", "busy", "bad", "accent") else "muted"
        self.setText(text)
        if self.property("tone") != valid:
            self.setProperty("tone", valid)
            self.style().unpolish(self)
            self.style().polish(self)
        self.update()


class Segmented(QWidget):
    changed = Signal(int)

    def __init__(self, options: list[str]):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        n = len(options)
        for i, text in enumerate(options):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            if i == 0:
                b.setObjectName("SegL")
            elif i == n - 1:
                b.setObjectName("SegR")
            else:
                b.setObjectName("SegM")
            self.group.addButton(b, i)
            lay.addWidget(b)
        if n:
            self.group.button(0).setChecked(True)
        self.group.idClicked.connect(self.changed.emit)

    def index(self) -> int:
        return self.group.checkedId()

    def set_index(self, idx: int):
        btn = self.group.button(idx)
        if btn is not None:
            btn.setChecked(True)


class FlowLayout(QLayout):
    """Standard wrapping flow layout so chip bars wrap cleanly without clipping."""

    def __init__(self, parent=None, margin: int = 0, h_spacing: int = 6, v_spacing: int = 6):
        super().__init__(parent)
        self._items = []
        self._h_space = h_spacing
        self._v_space = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_h = 0
        for item in self._items:
            sz = item.sizeHint()
            next_x = x + sz.width() + self._h_space
            if next_x - self._h_space > eff.right() and line_h > 0:
                x = eff.x()
                y = y + line_h + self._v_space
                next_x = x + sz.width() + self._h_space
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), sz))
            x = next_x
            line_h = max(line_h, sz.height())
        return y + line_h - rect.y() + m.bottom()


class Toast(QLabel):
    """Sleek aqua-gloss floating capsule notification matching the Player app."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setStyleSheet(
            f"background: {theme.AQUA_GLOSS}; color: #03202c; border: 1px solid #8fe9ff; "
            f"border-top-color: #e6fbff; border-radius: 16px; padding: 8px 20px; "
            f"font-weight: 800; letter-spacing: 0.4px;"
        )
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.effect)
        self.hide()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def show_text(self, text: str, duration_ms: int = 3000):
        self.setText(text)
        self.adjustSize()
        self.reposition()
        self.raise_()
        self.show()
        self.timer.start(duration_ms)

    def reposition(self):
        p = self.parentWidget()
        if p is None:
            return
        max_w = max(180, p.width() - 80)
        if self.width() > max_w:
            self.setMaximumWidth(max_w)
            self.setWordWrap(True)
            self.adjustSize()
        self.move((p.width() - self.width()) // 2, max(16, p.height() - self.height() - 78))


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
        if not index.isValid() or not (0 <= index.row() < len(self.rows)):
            return None
        if role == Qt.UserRole:
            return self.rows[index.row()]
        if role == Qt.DisplayRole:
            return self.rows[index.row()][2]
        return None


class ResultDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(200, 54)

    def paint(self, p: QPainter, option, index):
        row = index.data(Qt.UserRole)
        if row is None:
            return
        track_id, score, title, sub, rank = row
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect).adjusted(4, 2, -4, -2)
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        if selected:
            p.setBrush(QColor(79, 216, 255, 40))
            p.setPen(QPen(QColor(79, 216, 255, 115), 1))
            p.drawRoundedRect(r, 10, 10)
        elif hovered:
            p.setBrush(QColor(255, 255, 255, 14))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r, 10, 10)

        f = QFont(option.font)
        p.setFont(f)
        p.setPen(QColor(theme.AQUA if selected else theme.FAINT))
        p.drawText(QRectF(r.left() + 8, r.top(), 28, r.height()), Qt.AlignVCenter | Qt.AlignRight, rank)

        bar_w = 82
        text_r = QRectF(r.left() + 46, r.top() + 7, max(40.0, r.width() - 46 - bar_w - 72), 20)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(
            text_r,
            Qt.AlignVCenter | Qt.AlignLeft,
            p.fontMetrics().elidedText(title, Qt.ElideRight, int(text_r.width())),
        )
        f.setWeight(QFont.Normal)
        f.setPointSizeF(f.pointSizeF() * 0.90)
        p.setFont(f)
        p.setPen(QColor(theme.MUTED))
        sub_r = text_r.translated(0, 20)
        p.drawText(
            sub_r,
            Qt.AlignVCenter | Qt.AlignLeft,
            p.fontMetrics().elidedText(sub, Qt.ElideRight, int(sub_r.width())),
        )

        bx = r.right() - bar_w - 54
        by = r.center().y() - 2.5
        track_path = QPainterPath()
        track_path.addRoundedRect(QRectF(bx, by, bar_w, 5), 2.5, 2.5)
        p.fillPath(track_path, QColor(theme.SURFACE_3))

        # Honest cosine similarity scaling: clip((score - 0.1) / 0.8, 0, 1)
        amount = max(0.0, min(1.0, (float(score) - 0.1) / 0.8))
        fill_w = max(4.0, bar_w * amount) if amount > 0.0 else 0.0
        if fill_w > 0.0:
            fill = QPainterPath()
            fill.addRoundedRect(QRectF(bx, by, fill_w, 5), 2.5, 2.5)
            grad = QLinearGradient(bx, by, bx + bar_w, by)
            grad.setColorAt(0.0, QColor(theme.IRIS_A))
            grad.setColorAt(1.0, QColor(theme.IRIS_B))
            p.fillPath(fill, grad)

        p.setPen(QColor(theme.AQUA if selected else theme.MUTED))
        p.drawText(QRectF(bx + bar_w + 8, r.top(), 44, r.height()), Qt.AlignVCenter | Qt.AlignLeft, f"{score:.2f}")
        p.restore()


class ResultList(QListView):
    picked = Signal(int)
    activated_track = Signal(int)
    context_requested = Signal(int, QPoint)

    def __init__(self):
        super().__init__()
        self.model_ = ResultModel()
        self.setModel(self.model_)
        self.setItemDelegate(ResultDelegate(self))
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.clicked.connect(self._on_clicked)
        self.doubleClicked.connect(self._on_double_clicked)
        self.customContextMenuRequested.connect(self._on_context)

    def _on_clicked(self, idx: QModelIndex):
        row = idx.data(Qt.UserRole)
        if row is not None:
            self.picked.emit(row[0])

    def _on_double_clicked(self, idx: QModelIndex):
        row = idx.data(Qt.UserRole)
        if row is not None:
            self.activated_track.emit(row[0])

    def _on_context(self, pos: QPoint):
        idx = self.indexAt(pos)
        if not idx.isValid():
            return
        self.setCurrentIndex(idx)
        row = idx.data(Qt.UserRole)
        if row is not None:
            self.context_requested.emit(row[0], self.viewport().mapToGlobal(pos))

    def show_results(self, results: list[tuple[int, float]], tracks: dict, numbered: bool = True):
        rows = []
        for n, (tid, score) in enumerate(results, 1):
            t = tracks.get(tid)
            if t is None:
                continue
            sub = " · ".join(x for x in (t.artist, t.album) if x) or t.path
            rows.append((tid, score, t.title, sub, str(n) if numbered else ""))
        self.model_.set_rows(rows)


class SeekBar(QSlider):
    """Click-to-seek slider matching the Player app."""

    seeked = Signal(int)

    def __init__(self):
        super().__init__(Qt.Horizontal)
        self.setCursor(Qt.PointingHandCursor)
        self.sliderReleased.connect(lambda: self.seeked.emit(self.value()))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.width() > 0:
            v = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(e.position().x()), self.width())
            self.setValue(v)
            self.seeked.emit(v)
        super().mousePressEvent(e)


class AudioPreviewBar(QFrame):
    """Shared slim chrome-and-aqua audio audition strip for Library and Search."""

    error_message = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PreviewBar")
        self.setFixedHeight(58)
        self._current_path: str = ""
        self._player = None
        self._audio = None
        self._init_media()

        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 6, 22, 6)
        lay.setSpacing(12)

        self.play_btn = QToolButton()
        self.play_btn.setObjectName("PreviewBtn")
        self.play_btn.setFixedSize(34, 34)
        self.play_btn.setIcon(theme.icon("play", theme.TEXT, 16))
        self.play_btn.setIconSize(QSize(16, 16))
        self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.setToolTip("Play / Pause preview")
        self.play_btn.setEnabled(False)
        self.play_btn.clicked.connect(self.toggle_play)

        self.stop_btn = QToolButton()
        self.stop_btn.setObjectName("PreviewBtn")
        self.stop_btn.setFixedSize(34, 34)
        self.stop_btn.setIcon(theme.icon("stop", theme.MUTED, 14))
        self.stop_btn.setIconSize(QSize(14, 14))
        self.stop_btn.setCursor(Qt.PointingHandCursor)
        self.stop_btn.setToolTip("Stop preview")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop)

        lay.addWidget(self.play_btn)
        lay.addWidget(self.stop_btn)

        info = QVBoxLayout()
        info.setSpacing(0)
        self.title_lbl = label("Double-click any track to preview", "Muted")
        self.title_lbl.setStyleSheet("font-weight: 600; font-size: 12px;")
        self.artist_lbl = label("", "Faint")
        info.addWidget(self.title_lbl)
        info.addWidget(self.artist_lbl)
        info_box = QWidget()
        info_box.setLayout(info)
        info_box.setMinimumWidth(160)
        info_box.setMaximumWidth(260)
        lay.addWidget(info_box)

        self.pos_lbl = label("0:00", "Faint")
        self.pos_lbl.setFixedWidth(40)
        self.pos_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.seek = SeekBar()
        self.seek.setRange(0, 0)
        self.seek.seeked.connect(self._on_seek)
        self.dur_lbl = label("0:00", "Faint")
        self.dur_lbl.setFixedWidth(40)
        lay.addWidget(self.pos_lbl)
        lay.addWidget(self.seek, 1)
        lay.addWidget(self.dur_lbl)

        vol_ic = QLabel()
        vol_ic.setPixmap(theme.icon_pixmap("volume", theme.MUTED, 16))
        lay.addWidget(vol_ic)
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(80)
        self.vol.setFixedWidth(86)
        self.vol.setCursor(Qt.PointingHandCursor)
        self.vol.setToolTip("Preview volume")
        self.vol.valueChanged.connect(self._on_volume)
        lay.addWidget(self.vol)

    def _init_media(self):
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

            self._audio = QAudioOutput(self)
            self._audio.setVolume(0.8)
            self._player = QMediaPlayer(self)
            self._player.setAudioOutput(self._audio)
            self._player.positionChanged.connect(self._on_pos)
            self._player.durationChanged.connect(self._on_dur)
            self._player.playbackStateChanged.connect(self._on_state)
            self._player.errorOccurred.connect(self._on_error)
        except Exception:
            self._player = None
            self._audio = None

    def is_playing(self) -> bool:
        if self._player is None:
            return False
        from PySide6.QtMultimedia import QMediaPlayer

        return self._player.playbackState() == QMediaPlayer.PlayingState

    def play_file(self, path: str, title: str = "", artist: str = ""):
        if self._player is None:
            self.error_message.emit("Audio preview backend is unavailable.")
            return
        p = Path(path)
        if not p.is_file():
            self.error_message.emit(f"Audio file not found: {p.name}")
            return
        self._current_path = str(p)
        disp_title = title or p.stem
        self.title_lbl.setText(self.title_lbl.fontMetrics().elidedText(disp_title, Qt.ElideRight, 240))
        self.title_lbl.setToolTip(str(p))
        self.artist_lbl.setText(artist or str(p.parent.name))
        self.play_btn.setEnabled(True)
        self.stop_btn.setEnabled(True)
        self._player.setSource(QUrl.fromLocalFile(str(p)))
        self._player.play()

    def toggle_play(self):
        if self._player is None or not self._current_path:
            return
        from PySide6.QtMultimedia import QMediaPlayer

        if self._player.playbackState() == QMediaPlayer.PlayingState:
            self._player.pause()
        else:
            self._player.play()

    def stop(self):
        if self._player is not None:
            self._player.stop()
        self.seek.setValue(0)
        self.pos_lbl.setText("0:00")

    def shutdown(self):
        if self._player is not None:
            try:
                self._player.stop()
                self._player.setSource(QUrl())
            except Exception:
                pass

    def _on_seek(self, ms: int):
        if self._player is not None:
            self._player.setPosition(ms)

    def _on_volume(self, val: int):
        if self._audio is not None:
            self._audio.setVolume(max(0.0, min(1.0, val / 100.0)))

    def _on_pos(self, ms: int):
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
        self.pos_lbl.setText(fmt_time(ms / 1000.0))

    def _on_dur(self, dur: int):
        self.seek.setRange(0, max(0, dur))
        self.dur_lbl.setText(fmt_time(dur / 1000.0))

    def _on_state(self, state):
        from PySide6.QtMultimedia import QMediaPlayer

        playing = state == QMediaPlayer.PlayingState
        self.play_btn.setIcon(theme.icon("pause" if playing else "play", theme.AQUA if playing else theme.TEXT, 16))

    def _on_error(self, _err, msg: str):
        if msg:
            self.error_message.emit(f"Preview error: {msg}")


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
