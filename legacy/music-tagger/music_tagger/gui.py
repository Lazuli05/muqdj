from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .config import load_options, save_options
from .models import AlbumPlan, ProcessingOptions
from .processor import MIN_MATCH_CONFIDENCE, MusicProcessor, recompute_plan_names
from .renamer import preview_format

FORMAT_PRESETS = [
    "## - Song",
    "# - Song",
    "## - Artist - Song",
    "Disc-## - Song",
    "Artist - Song",
    "## - Song (Year)",
]

DARK_STYLESHEET = """
QMainWindow {
    background-color: #0e1016;
}
QWidget#CentralWidget {
    background-color: #0e1016;
    color: #e6e9f0;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}
QWidget {
    color: #e6e9f0;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}
QLabel, QCheckBox, QWidget#TransparentBox {
    background-color: transparent;
}
QFrame#DropZone {
    background-color: #151923;
    border: 1.5px dashed #344056;
    border-radius: 10px;
}
QFrame#DropZone[dragActive="true"] {
    background-color: #1a2438;
    border: 1.5px dashed #60a5fa;
}
QFrame#Card, QFrame#InspectorCard, QFrame#EmptyStateCard {
    background-color: #151923;
    border: 1px solid #242b3a;
    border-radius: 10px;
}
QLabel#SectionTitle {
    color: #8b96ab;
    font-weight: 600;
    font-size: 11px;
    letter-spacing: 0.6px;
}
QLabel#FolderArrowPill {
    background-color: #1a2438;
    color: #93c5fd;
    border: 1px solid #2a3c5e;
    border-radius: 5px;
    padding: 3px 9px;
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 12px;
}
QLabel#FolderUnchangedPill {
    background-color: #1b202b;
    color: #9aa5b8;
    border: 1px solid #2a3040;
    border-radius: 5px;
    padding: 3px 9px;
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 12px;
}
QLabel#CoverArtFrame {
    background-color: #1c2230;
    border: 1px solid #2d364a;
    border-radius: 8px;
    color: #6b768c;
    font-size: 11px;
}
QLabel#StepPill {
    background-color: #1a202d;
    border: 1px solid #283144;
    border-radius: 8px;
    color: #c2cad9;
    padding: 8px 14px;
    font-size: 12px;
}
QPushButton {
    background-color: #1f2636;
    color: #e6e9f0;
    border: 1px solid #303a4f;
    border-radius: 6px;
    padding: 6px 13px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #293247;
    border-color: #455473;
}
QPushButton:pressed {
    background-color: #19202e;
}
QPushButton:disabled {
    background-color: #161a24;
    color: #555f73;
    border-color: #212633;
}
QPushButton#PrimaryBtn {
    background-color: #2563eb;
    border: 1px solid #3b82f6;
    color: #ffffff;
}
QPushButton#PrimaryBtn:hover {
    background-color: #3b82f6;
}
QPushButton#PrimaryBtn:disabled {
    background-color: #1a2c4f;
    color: #6c88b8;
    border-color: #213761;
}
QPushButton#ApplyBtn {
    background-color: #166534;
    border: 1px solid #22c55e;
    color: #ecfdf5;
    padding: 3px 10px;
    font-size: 12px;
    border-radius: 5px;
}
QPushButton#ApplyBtn:hover {
    background-color: #15803d;
}
QPushButton#ApplyBtn:disabled {
    background-color: #16241d;
    color: #4f6b5c;
    border-color: #1f3328;
}
QPushButton#RejectBtn {
    background-color: #3b1d22;
    border: 1px solid #7f1d1d;
    color: #fca5a5;
    padding: 3px 10px;
    font-size: 12px;
    border-radius: 5px;
}
QPushButton#RejectBtn:hover {
    background-color: #54232a;
    border-color: #b91c1c;
}
QPushButton#RejectBtn:disabled {
    background-color: #201719;
    color: #5c484b;
    border-color: #2a1d20;
}
QPushButton#DangerBtn {
    background-color: #991b1b;
    border: 1px solid #dc2626;
    color: #ffffff;
}
QPushButton#DangerBtn:hover {
    background-color: #b91c1c;
}
QPushButton#GhostBtn {
    background-color: transparent;
    border: 1px solid #283042;
    color: #9aa5b8;
    padding: 4px 10px;
    font-size: 12px;
}
QPushButton#GhostBtn:hover {
    background-color: #1a202e;
    color: #e6e9f0;
}
QLineEdit, QComboBox {
    background-color: #0f1219;
    border: 1px solid #2d3648;
    border-radius: 6px;
    padding: 5px 10px;
    color: #e6e9f0;
    selection-background-color: #2563eb;
}
QLineEdit:focus, QComboBox:focus {
    border-color: #3b82f6;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border: none;
}
QComboBox QAbstractItemView {
    background-color: #151923;
    border: 1px solid #303a4f;
    selection-background-color: #2563eb;
    color: #e6e9f0;
    outline: none;
}
QTableWidget {
    background-color: #131720;
    alternate-background-color: #171c27;
    border: 1px solid #242b3a;
    border-radius: 8px;
    gridline-color: #1f2533;
    selection-background-color: #1d2d47;
    outline: none;
}
QTableWidget::item {
    padding: 4px 8px;
}
QHeaderView::section {
    background-color: #1a202c;
    color: #9aa5b8;
    padding: 7px 10px;
    border: none;
    border-right: 1px solid #242b3a;
    border-bottom: 1px solid #283042;
    font-weight: 600;
    font-size: 12px;
    text-align: left;
}
QHeaderView::section:last {
    border-right: none;
}
QPlainTextEdit {
    background-color: #0b0d12;
    border: 1px solid #242b3a;
    border-radius: 8px;
    padding: 6px 8px;
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 12px;
    color: #9aa5b8;
}
QProgressBar {
    background-color: #151923;
    border: 1px solid #242b3a;
    border-radius: 6px;
    text-align: center;
    height: 22px;
    font-size: 12px;
    color: #c7d0e0;
}
QProgressBar::chunk {
    background-color: #2563eb;
    border-radius: 5px;
}
QProgressBar[state="done"]::chunk {
    background-color: #1d3654;
    border-radius: 5px;
}
QSplitter::handle {
    background-color: transparent;
    width: 10px;
    height: 8px;
}
QListWidget#AlbumsList {
    background-color: #12151e;
    border: 1px solid #242b3a;
    border-radius: 8px;
    padding: 5px;
    outline: none;
}
QListWidget#AlbumsList::item {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    margin-bottom: 4px;
    padding: 0px;
}
QListWidget#AlbumsList::item:hover {
    background-color: #191f2d;
    border-color: #283247;
}
QListWidget#AlbumsList::item:selected {
    background-color: #1b2840;
    border: 1px solid #355485;
}
QScrollBar:vertical {
    background: #11141c;
    width: 10px;
    margin: 2px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #2d3648;
    min-height: 28px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #43506b;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: #11141c;
    height: 10px;
    margin: 2px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal {
    background: #2d3648;
    min-width: 28px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: #43506b;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
"""


class PreserveColorDelegate(QStyledItemDelegate):
    """Keeps each table cell's custom ForegroundRole color even when its row is selected."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        if option.state & QStyle.StateFlag.State_Selected:
            fg = index.data(Qt.ItemDataRole.ForegroundRole)
            if fg is not None:
                option.palette.setBrush(option.palette.ColorRole.HighlightedText, fg)


class CrispCheckBox(QCheckBox):
    """QCheckBox with a custom crisp vector checkmark that renders identically across all Windows DPIs."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        box_size = 16.0
        y_top = (self.height() - box_size) / 2.0
        box_rect = QRectF(1.0, y_top, box_size, box_size)

        checked = self.isChecked()
        hovered = self.underMouse()

        if checked:
            fill = QColor("#3b82f6") if hovered else QColor("#2563eb")
            border = QColor("#60a5fa") if hovered else QColor("#3b82f6")
        else:
            fill = QColor("#141925") if hovered else QColor("#0f1219")
            border = QColor("#60a5fa") if hovered else QColor("#475569")

        painter.setPen(QPen(border, 1.4))
        painter.setBrush(fill)
        painter.drawRoundedRect(box_rect, 4.0, 4.0)

        if checked:
            pen = QPen(QColor("#ffffff"), 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            p1 = QPointF(box_rect.left() + 3.8, box_rect.top() + 8.3)
            p2 = QPointF(box_rect.left() + 6.8, box_rect.top() + 11.4)
            p3 = QPointF(box_rect.left() + 12.2, box_rect.top() + 4.8)
            painter.drawPolyline([p1, p2, p3])

        painter.setPen(QColor("#d2d8e4") if self.isEnabled() else QColor("#647084"))
        text_rect = QRectF(box_size + 10.0, 0.0, self.width() - box_size - 10.0, float(self.height()))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        painter.end()


class CrispComboBox(QComboBox):
    """QComboBox that draws a clean custom chevron so it never disappears under dark QSS."""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor("#9aa5b8"), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = self.width() - 14.0
        cy = self.height() / 2.0
        painter.drawPolyline([
            QPointF(cx - 4.0, cy - 2.0),
            QPointF(cx, cy + 2.5),
            QPointF(cx + 4.0, cy - 2.0),
        ])
        painter.end()


def _rounded_pixmap(raw_bytes: bytes, size: int = 72, radius: int = 8) -> Optional[QPixmap]:
    src = QPixmap()
    if not src.loadFromData(raw_bytes):
        return None
    scaled = src.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(0, 0, size, size, radius, radius)
    painter.setClipPath(path)
    x_off = (size - scaled.width()) // 2
    y_off = (size - scaled.height()) // 2
    painter.drawPixmap(x_off, y_off, scaled)
    painter.end()
    return out


class IdentifyWorker(QThread):
    log_signal = Signal(str)
    progress_signal = Signal(int, int)
    status_signal = Signal(str)
    album_planned_signal = Signal(object)
    finished_signal = Signal(int)

    def __init__(self, paths: list[Path], options: ProcessingOptions) -> None:
        super().__init__()
        self.paths = paths
        self.options = options
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        processor = MusicProcessor()
        plans = processor.plan_inputs(
            inputs=self.paths,
            options=self.options,
            on_log=self.log_signal.emit,
            on_progress=self.progress_signal.emit,
            on_status=self.status_signal.emit,
            on_album_planned=self.album_planned_signal.emit,
            is_cancelled=self._cancel_event.is_set,
        )
        self.finished_signal.emit(len(plans))


class ApplyWorker(QThread):
    log_signal = Signal(str)
    progress_signal = Signal(int, int)
    status_signal = Signal(str)
    album_applied_signal = Signal(int)
    finished_signal = Signal(int)

    def __init__(self, items: list[tuple[int, AlbumPlan]], options: ProcessingOptions) -> None:
        super().__init__()
        self.items = items
        self.options = options
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        processor = MusicProcessor()
        total_tracks = sum(len(plan.tracks) for _, plan in self.items)
        done_tracks = 0
        applied_count = 0

        def _bump(n: int) -> None:
            nonlocal done_tracks
            done_tracks += n
            self.progress_signal.emit(done_tracks, max(total_tracks, 1))

        offset = 0
        for row_index, plan in self.items:
            if self._cancel_event.is_set():
                self.log_signal.emit("Apply cancelled by user.")
                break
            processor.apply_album_plan(
                plan,
                self.options,
                on_log=self.log_signal.emit,
                on_status=self.status_signal.emit,
                on_track_applied=_bump,
                track_offset=offset,
                grand_total=max(total_tracks, 1),
            )
            offset += len(plan.tracks)
            applied_count += 1
            self.album_applied_signal.emit(row_index)
        self.finished_signal.emit(applied_count)


class ReidentifyWorker(QThread):
    log_signal = Signal(str)
    status_signal = Signal(str)
    finished_signal = Signal(int, int, str)  # album_row, track_row, error_message

    def __init__(
        self,
        album_row: int,
        track_row: int,
        plan: AlbumPlan,
        title_query: str,
        artist_query: str,
        album_query: str,
        options: ProcessingOptions,
    ) -> None:
        super().__init__()
        self.album_row = album_row
        self.track_row = track_row
        self.plan = plan
        self.title_query = title_query
        self.artist_query = artist_query
        self.album_query = album_query
        self.options = options

    def run(self) -> None:
        err = ""
        try:
            processor = MusicProcessor()
            processor.reidentify_track(
                plan=self.plan,
                track_idx=self.track_row,
                title_query=self.title_query,
                artist_query=self.artist_query,
                album_query=self.album_query,
                options=self.options,
                apply_now=True,
                on_log=self.log_signal.emit,
                on_status=self.status_signal.emit,
            )
        except Exception as exc:
            err = str(exc)
            self.log_signal.emit(f"✗ Re-identify failed: {exc}")
        self.finished_signal.emit(self.album_row, self.track_row, err)


class ReidentifyDialog(QDialog):
    def __init__(self, filename: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Fix / Re-identify Song")
        self.setFixedWidth(450)
        self.setStyleSheet(DARK_STYLESHEET + "QDialog { background-color: #131720; }")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        lbl_file = QLabel(f"File:  {filename}")
        lbl_file.setStyleSheet("color: #7dd3fc; font-family: Consolas, monospace; font-size: 12px;")
        lbl_hint = QLabel(
            "Enter the real song title and artist. This ignores wrong embedded tags and "
            "immediately updates metadata, cover art, synced lyrics, and filename on disk."
        )
        lbl_hint.setStyleSheet("color: #9aa5b8; font-size: 12px;")
        lbl_hint.setWordWrap(True)

        form = QFormLayout()
        form.setSpacing(8)
        self.txt_title = QLineEdit()
        self.txt_title.setPlaceholderText("e.g. Aarena")
        self.txt_artist = QLineEdit()
        self.txt_artist.setPlaceholderText("e.g. Knock2")
        self.txt_album = QLineEdit()
        self.txt_album.setPlaceholderText("Optional (leave blank to auto-detect)")

        form.addRow("Song Title:", self.txt_title)
        form.addRow("Artist:", self.txt_artist)
        form.addRow("Album:", self.txt_album)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_ok = QPushButton("Re-identify & Apply")
        self.btn_ok.setObjectName("PrimaryBtn")
        self.btn_ok.setDefault(True)
        self.btn_ok.setAutoDefault(True)
        self.btn_ok.clicked.connect(self._on_accept)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(self.btn_ok)

        layout.addWidget(lbl_file)
        layout.addWidget(lbl_hint)
        layout.addLayout(form)
        layout.addLayout(btn_row)

        self.txt_title.setFocus()

    def _on_accept(self) -> None:
        if self.txt_title.text().strip() or self.txt_artist.text().strip():
            self.accept()


class DropZoneFrame(QFrame):
    paths_dropped = Signal(list)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(74)
        self.setMaximumHeight(82)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(14)

        badge = QLabel("♫")
        badge.setFixedSize(44, 44)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            "background-color: #1b2436; color: #60a5fa; border: 1px solid #2b3c5c; "
            "border-radius: 10px; font-size: 20px; font-weight: 700;"
        )

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        title = QLabel("Drop Album Folders or MP3 / FLAC Files Here")
        title_font = QFont()
        title_font.setPointSize(11)
        title_font.setBold(True)
        title.setFont(title_font)

        subtitle = QLabel(
            "Auto-identifies albums, cover art, and synced lyrics immediately — nothing changes on disk until you confirm."
        )
        subtitle.setStyleSheet("color: #8b96ab; font-size: 12px;")

        text_col.addWidget(title)
        text_col.addWidget(subtitle)

        layout.addWidget(badge)
        layout.addLayout(text_col, 1)

    def _set_drag_active(self, active: bool) -> None:
        self.setProperty("dragActive", active)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._set_drag_active(False)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drag_active(False)
        urls = event.mimeData().urls()
        paths = [Path(u.toLocalFile()) for u in urls if u.isLocalFile()]
        if paths:
            self.paths_dropped.emit(paths)
            event.acceptProposedAction()


class MainWindow(QMainWindow):
    def __init__(self, initial_paths: Optional[list[Path]] = None) -> None:
        super().__init__()
        self.setWindowTitle("Music Tagger — Identify, Review & Confirm")
        self.resize(1320, 840)
        self.setAcceptDrops(True)

        self.options = load_options()
        self.plans: list[AlbumPlan] = []
        self.selected_album_idx: int = -1
        self.identify_worker: Optional[IdentifyWorker] = None
        self.apply_worker: Optional[ApplyWorker] = None
        self.reid_worker: Optional[ReidentifyWorker] = None

        self._build_ui()
        self._apply_options_to_ui()

        if initial_paths:
            QTimer.singleShot(150, lambda: self.start_identifying(initial_paths))

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("CentralWidget")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        # 1. Drop Zone + Inline Action Controls
        top_row = QHBoxLayout()
        top_row.setSpacing(12)
        self.drop_zone = DropZoneFrame()
        self.drop_zone.paths_dropped.connect(self.start_identifying)
        top_row.addWidget(self.drop_zone, 1)

        pick_col = QVBoxLayout()
        pick_col.setSpacing(6)
        self.btn_add_folder = QPushButton("Select Folder...")
        self.btn_add_folder.setMinimumWidth(130)
        self.btn_add_folder.clicked.connect(self._pick_folder)
        self.btn_add_files = QPushButton("Select Files...")
        self.btn_add_files.setMinimumWidth(130)
        self.btn_add_files.clicked.connect(self._pick_files)
        pick_col.addWidget(self.btn_add_folder)
        pick_col.addWidget(self.btn_add_files)
        top_row.addLayout(pick_col)
        root.addLayout(top_row)

        # 2. Settings Card
        settings_card = QFrame()
        settings_card.setObjectName("Card")
        sg = QGridLayout(settings_card)
        sg.setContentsMargins(14, 11, 14, 11)
        sg.setHorizontalSpacing(16)
        sg.setVerticalSpacing(9)

        lbl_fmt = QLabel("Track Format")
        lbl_fmt.setStyleSheet("font-weight: 600; color: #b8c2d4;")

        self.txt_format = QLineEdit()
        self.txt_format.setToolTip(
            "Tokens: ## (01), # (1), Song, Artist, Album, Year, Disc, "
            "or {track:02d}, {title}, {artist}, {album}"
        )
        self.txt_format.textChanged.connect(self._on_format_changed)

        self.cmb_presets = CrispComboBox()
        self.cmb_presets.addItem("Presets")
        for p in FORMAT_PRESETS:
            self.cmb_presets.addItem(p)
        self.cmb_presets.currentTextChanged.connect(self._on_preset_selected)

        self.lbl_preview = QLabel()
        self.lbl_preview.setStyleSheet(
            "color: #7dd3fc; font-family: Consolas, monospace; font-size: 12px; "
            "background-color: #0f1420; border: 1px solid #222e45; border-radius: 5px; padding: 4px 10px;"
        )

        sg.addWidget(lbl_fmt, 0, 0)
        sg.addWidget(self.txt_format, 0, 1)
        sg.addWidget(self.cmb_presets, 0, 2)
        sg.addWidget(self.lbl_preview, 0, 3)
        sg.setColumnStretch(1, 2)
        sg.setColumnStretch(3, 2)

        self.chk_rename_folder = CrispCheckBox("Rename single-album folders to Artist - Album")
        self.chk_rename_files = CrispCheckBox("Rename audio + .lrc files")
        self.chk_only_missing_meta = CrispCheckBox("Only fill missing metadata")
        self.chk_only_missing_art = CrispCheckBox("Only embed missing cover art")
        self.chk_lyrics = CrispCheckBox("Upgrade unsynced/missing lyrics to synced .lrc")
        self.chk_embed_lyrics = CrispCheckBox("Embed synced lyrics in tags")

        for chk in (
            self.chk_rename_folder,
            self.chk_rename_files,
            self.chk_only_missing_meta,
            self.chk_only_missing_art,
            self.chk_lyrics,
            self.chk_embed_lyrics,
        ):
            chk.toggled.connect(self._on_options_changed)

        sg.addWidget(self.chk_rename_folder, 1, 0, 1, 2)
        sg.addWidget(self.chk_rename_files, 1, 2)
        sg.addWidget(self.chk_only_missing_meta, 1, 3)
        sg.addWidget(self.chk_lyrics, 2, 0, 1, 2)
        sg.addWidget(self.chk_embed_lyrics, 2, 2)
        sg.addWidget(self.chk_only_missing_art, 2, 3)

        root.addWidget(settings_card)

        # 3. Review Action Bar
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.lbl_summary = QLabel("No albums loaded — drop a folder above to begin.")
        self.lbl_summary.setStyleSheet("color: #9aa5b8; font-weight: 500;")

        self.btn_clear = QPushButton("Clear")
        self.btn_clear.setEnabled(False)
        self.btn_clear.clicked.connect(self._clear_all)

        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setObjectName("DangerBtn")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self._cancel_active)

        self.btn_reject_all = QPushButton("Reject All")
        self.btn_reject_all.setEnabled(False)
        self.btn_reject_all.clicked.connect(self._reject_all_pending)

        self.btn_apply_all = QPushButton("Apply All")
        self.btn_apply_all.setObjectName("PrimaryBtn")
        self.btn_apply_all.setEnabled(False)
        self.btn_apply_all.clicked.connect(self._apply_all_pending)

        bar.addWidget(self.lbl_summary, 1)
        bar.addWidget(self.btn_clear)
        bar.addWidget(self.btn_cancel)
        bar.addWidget(self.btn_reject_all)
        bar.addWidget(self.btn_apply_all)
        root.addLayout(bar)

        # 4. Content Stack: Page 0 = Welcoming Empty State, Page 1 = Albums + Inspector + Tracks Splitter
        self.content_stack = QStackedWidget()

        # Page 0: Empty State
        empty_card = QFrame()
        empty_card.setObjectName("EmptyStateCard")
        ec_layout = QVBoxLayout(empty_card)
        ec_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ec_layout.setSpacing(14)

        empty_icon = QLabel("♫")
        empty_icon.setFixedSize(64, 64)
        empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_icon.setStyleSheet(
            "background-color: #1a2234; color: #60a5fa; border: 1px solid #2a3b5c; "
            "border-radius: 16px; font-size: 28px; font-weight: 700;"
        )

        empty_title = QLabel("Ready to organize your music library")
        et_font = QFont()
        et_font.setPointSize(14)
        et_font.setBold(True)
        empty_title.setFont(et_font)
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        empty_sub = QLabel(
            "Drag one or more album folders anywhere into this window (or directly onto MusicTagger.exe)."
        )
        empty_sub.setStyleSheet("color: #8b96ab; font-size: 13px;")
        empty_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

        steps_row = QHBoxLayout()
        steps_row.setSpacing(10)
        steps_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for step_text in (
            "1. Auto-identify album & tracks",
            "2. Preview tags, cover art & synced .lrc",
            "3. Confirm per album or Apply All",
        ):
            pill = QLabel(step_text)
            pill.setObjectName("StepPill")
            steps_row.addWidget(pill)

        btn_empty_pick = QPushButton("Choose Album Folder...")
        btn_empty_pick.setObjectName("PrimaryBtn")
        btn_empty_pick.setFixedWidth(190)
        btn_empty_pick.clicked.connect(self._pick_folder)

        ec_layout.addWidget(empty_icon, 0, Qt.AlignmentFlag.AlignCenter)
        ec_layout.addWidget(empty_title)
        ec_layout.addWidget(empty_sub)
        ec_layout.addSpacing(4)
        ec_layout.addLayout(steps_row)
        ec_layout.addSpacing(6)
        ec_layout.addWidget(btn_empty_pick, 0, Qt.AlignmentFlag.AlignCenter)

        self.content_stack.addWidget(empty_card)

        # Page 1: Active Review Workspace — Side-by-Side Vertical Columns for maximum scroll height
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left Column: Scrollable Albums Sidebar
        albums_container = QWidget()
        albums_container.setObjectName("TransparentBox")
        albums_container.setMinimumWidth(290)
        al_layout = QVBoxLayout(albums_container)
        al_layout.setContentsMargins(0, 0, 0, 0)
        al_layout.setSpacing(6)
        self.lbl_albums_header = QLabel("IDENTIFIED FOLDERS")
        self.lbl_albums_header.setObjectName("SectionTitle")
        al_layout.addWidget(self.lbl_albums_header)

        self.albums_list = QListWidget()
        self.albums_list.setObjectName("AlbumsList")
        self.albums_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.albums_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.albums_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.albums_list.currentRowChanged.connect(self._on_album_row_changed)
        al_layout.addWidget(self.albums_list, 1)
        splitter.addWidget(albums_container)

        # Right Column: Selected Album Inspector + Full-Height Tracks Table
        tracks_container = QWidget()
        tracks_container.setObjectName("TransparentBox")
        tracks_container.setMinimumWidth(560)
        tr_layout = QVBoxLayout(tracks_container)
        tr_layout.setContentsMargins(0, 0, 0, 0)
        tr_layout.setSpacing(8)

        # Album Inspector Banner
        self.inspector_card = QFrame()
        self.inspector_card.setObjectName("InspectorCard")
        self.inspector_card.setVisible(False)
        ins_layout = QHBoxLayout(self.inspector_card)
        ins_layout.setContentsMargins(12, 10, 14, 10)
        ins_layout.setSpacing(14)

        self.lbl_cover_art = QLabel("No Art")
        self.lbl_cover_art.setObjectName("CoverArtFrame")
        self.lbl_cover_art.setFixedSize(68, 68)
        self.lbl_cover_art.setAlignment(Qt.AlignmentFlag.AlignCenter)

        ins_meta = QVBoxLayout()
        ins_meta.setSpacing(3)
        self.lbl_ins_title = QLabel("")
        ins_title_font = QFont()
        ins_title_font.setPointSize(13)
        ins_title_font.setBold(True)
        self.lbl_ins_title.setFont(ins_title_font)

        self.lbl_ins_subtitle = QLabel("")
        self.lbl_ins_subtitle.setStyleSheet("color: #9aa5b8; font-size: 12px;")

        folder_pill_row = QHBoxLayout()
        folder_pill_row.setContentsMargins(0, 2, 0, 0)
        folder_pill_row.setSpacing(8)
        self.lbl_ins_folder = QLabel("")
        self.lbl_ins_folder.setObjectName("FolderArrowPill")
        folder_pill_row.addWidget(self.lbl_ins_folder)
        folder_pill_row.addStretch(1)

        ins_meta.addWidget(self.lbl_ins_title)
        ins_meta.addWidget(self.lbl_ins_subtitle)
        ins_meta.addLayout(folder_pill_row)

        # Right-side quick actions for the selected album
        ins_actions = QHBoxLayout()
        ins_actions.setSpacing(8)
        self.btn_ins_apply = QPushButton("Apply Album")
        self.btn_ins_apply.setObjectName("ApplyBtn")
        self.btn_ins_apply.setMinimumHeight(30)
        self.btn_ins_apply.clicked.connect(lambda: self._apply_single_album(self.selected_album_idx))

        self.btn_ins_reject = QPushButton("Reject")
        self.btn_ins_reject.setObjectName("RejectBtn")
        self.btn_ins_reject.setMinimumHeight(30)
        self.btn_ins_reject.clicked.connect(lambda: self._reject_single_album(self.selected_album_idx))

        ins_actions.addWidget(self.btn_ins_apply)
        ins_actions.addWidget(self.btn_ins_reject)

        ins_layout.addWidget(self.lbl_cover_art)
        ins_layout.addLayout(ins_meta, 1)
        ins_layout.addLayout(ins_actions)
        tr_layout.addWidget(self.inspector_card)

        tracks_hdr_row = QHBoxLayout()
        tracks_hdr_row.setContentsMargins(0, 0, 0, 0)
        self.lbl_tracks_header = QLabel("TRACKS PREVIEW")
        self.lbl_tracks_header.setObjectName("SectionTitle")
        self.btn_fix_song = QPushButton("Fix / Re-identify Song...")
        self.btn_fix_song.setObjectName("GhostBtn")
        self.btn_fix_song.setEnabled(False)
        self.btn_fix_song.setToolTip("Double-click or right-click any song to manually re-identify and override wrong tags")
        self.btn_fix_song.clicked.connect(self._open_reidentify_for_selected)
        tracks_hdr_row.addWidget(self.lbl_tracks_header, 1)
        tracks_hdr_row.addWidget(self.btn_fix_song)
        tr_layout.addLayout(tracks_hdr_row)

        self.tracks_table = QTableWidget(0, 6)
        self.tracks_table.setItemDelegate(PreserveColorDelegate(self.tracks_table))
        self.tracks_table.setHorizontalHeaderLabels(
            ["Original File", "New Filename", "Match", "Metadata", "Cover Art", "Synced Lyrics"]
        )
        self.tracks_table.setAlternatingRowColors(True)
        self.tracks_table.setWordWrap(False)
        self.tracks_table.setShowGrid(False)
        self.tracks_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tracks_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tracks_table.setVerticalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self.tracks_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tracks_table.customContextMenuRequested.connect(self._on_tracks_context_menu)
        self.tracks_table.cellDoubleClicked.connect(lambda row, _col: self._open_reidentify_dialog(row))
        self.tracks_table.verticalHeader().setVisible(False)
        self.tracks_table.verticalHeader().setDefaultSectionSize(34)
        thdr = self.tracks_table.horizontalHeader()
        thdr.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        thdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        thdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        thdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        thdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        thdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        thdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.tracks_table.setColumnWidth(2, 78)
        self.tracks_table.setColumnWidth(3, 155)
        self.tracks_table.setColumnWidth(4, 155)
        self.tracks_table.setColumnWidth(5, 155)
        self.tracks_table.itemSelectionChanged.connect(self._on_track_selected)
        tr_layout.addWidget(self.tracks_table, 1)
        splitter.addWidget(tracks_container)

        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([315, 965])
        self.content_stack.addWidget(splitter)
        self.content_stack.setCurrentIndex(0)
        root.addWidget(self.content_stack, 1)

        # 5. Footer: Progress Bar + Collapsible Activity Log Toggle
        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.progress = QProgressBar()
        self.progress.setValue(0)
        self.progress.setFormat("Ready")

        self.btn_toggle_log = QPushButton("Log ▸")
        self.btn_toggle_log.setObjectName("GhostBtn")
        self.btn_toggle_log.setCheckable(True)
        self.btn_toggle_log.setChecked(False)
        self.btn_toggle_log.clicked.connect(self._toggle_log)

        footer.addWidget(self.progress, 1)
        footer.addWidget(self.btn_toggle_log)
        root.addLayout(footer)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(110)
        self.log_box.setPlaceholderText("Activity log...")
        self.log_box.setVisible(False)
        root.addWidget(self.log_box)

    def _set_progress_state(self, state: str) -> None:
        self.progress.setProperty("state", state)
        self.progress.style().unpolish(self.progress)
        self.progress.style().polish(self.progress)

    def _toggle_log(self, checked: bool) -> None:
        self.log_box.setVisible(checked)
        self.btn_toggle_log.setText("Log ▾" if checked else "Log ▸")

    def _apply_options_to_ui(self) -> None:
        widgets = (
            self.txt_format,
            self.chk_rename_folder,
            self.chk_rename_files,
            self.chk_only_missing_meta,
            self.chk_only_missing_art,
            self.chk_lyrics,
            self.chk_embed_lyrics,
        )
        for w in widgets:
            w.blockSignals(True)
        try:
            self.txt_format.setText(self.options.rename_format)
            self.chk_rename_folder.setChecked(self.options.rename_folder)
            self.chk_rename_files.setChecked(self.options.rename_files)
            self.chk_only_missing_meta.setChecked(not self.options.overwrite_metadata)
            self.chk_only_missing_art.setChecked(not self.options.overwrite_cover_art)
            self.chk_lyrics.setChecked(self.options.fetch_synced_lyrics)
            self.chk_embed_lyrics.setChecked(self.options.embed_synced_lyrics)
        finally:
            for w in widgets:
                w.blockSignals(False)
        self._update_preview()

    def _collect_options(self) -> ProcessingOptions:
        return ProcessingOptions(
            rename_format=self.txt_format.text().strip() or "## - Song",
            rename_files=self.chk_rename_files.isChecked(),
            rename_folder=self.chk_rename_folder.isChecked(),
            folder_format="Artist - Album",
            overwrite_metadata=not self.chk_only_missing_meta.isChecked(),
            overwrite_cover_art=not self.chk_only_missing_art.isChecked(),
            fetch_synced_lyrics=self.chk_lyrics.isChecked(),
            embed_synced_lyrics=self.chk_embed_lyrics.isChecked(),
            dry_run=False,
            auto_start_on_drop=True,
        )

    def _on_options_changed(self) -> None:
        self.options = self._collect_options()
        save_options(self.options)
        for idx, plan in enumerate(self.plans):
            if plan.status == "pending":
                recompute_plan_names(plan, self.options)
                self._refresh_album_row(idx)
        if 0 <= self.selected_album_idx < len(self.plans):
            self._populate_tracks_table(self.plans[self.selected_album_idx])

    def _on_format_changed(self) -> None:
        self._update_preview()
        self._on_options_changed()

    def _on_preset_selected(self, text: str) -> None:
        if text and text != "Presets":
            self.txt_format.setText(text)
            self.cmb_presets.setCurrentIndex(0)

    def _update_preview(self) -> None:
        self.lbl_preview.setText(f"Preview:  {preview_format(self.txt_format.text())}")

    def _is_busy(self) -> bool:
        return bool(
            (self.identify_worker and self.identify_worker.isRunning())
            or (self.apply_worker and self.apply_worker.isRunning())
            or (self.reid_worker and self.reid_worker.isRunning())
        )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        paths = [Path(u.toLocalFile()) for u in urls if u.isLocalFile()]
        if paths:
            self.start_identifying(paths)
            event.acceptProposedAction()

    def _pick_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Music Folder")
        if folder:
            self.start_identifying([Path(folder)])

    def _pick_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Audio Files",
            "",
            "Audio Files (*.mp3 *.flac)",
        )
        if files:
            self.start_identifying([Path(f) for f in files])

    def start_identifying(self, paths: list[Path]) -> None:
        if self._is_busy():
            self._append_log("Wait for the current operation to finish before dropping more folders.")
            return

        valid_paths = [p for p in paths if p.exists()]
        if not valid_paths:
            return

        self.options = self._collect_options()
        save_options(self.options)
        self._set_busy(True, "Identifying albums, cover art, and synced lyrics...")

        self.identify_worker = IdentifyWorker(valid_paths, self.options)
        self.identify_worker.log_signal.connect(self._append_log)
        self.identify_worker.progress_signal.connect(self._on_progress)
        self.identify_worker.status_signal.connect(self._on_song_status)
        self.identify_worker.album_planned_signal.connect(self._on_album_planned)
        self.identify_worker.finished_signal.connect(self._on_identify_finished)
        self.identify_worker.start()

    def _on_album_planned(self, plan: AlbumPlan) -> None:
        self.content_stack.setCurrentIndex(1)
        existing_idx = next(
            (i for i, p in enumerate(self.plans) if p.folder.resolve() == plan.folder.resolve()),
            None,
        )
        if existing_idx is not None:
            self.plans[existing_idx] = plan
            row = existing_idx
        else:
            row = len(self.plans)
            self.plans.append(plan)
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, 96))
            self.albums_list.addItem(item)

        self._refresh_album_row(row)
        self.lbl_albums_header.setText(f"IDENTIFIED FOLDERS ({len(self.plans)})")
        self._update_global_buttons()

        if self.selected_album_idx == -1:
            self.albums_list.setCurrentRow(row)

    def _album_summary_text(self, plan: AlbumPlan) -> str:
        n_tracks = len(plan.tracks)
        n_tags = sum(1 for t in plan.tracks if t.updated_fields)
        n_art = sum(1 for t in plan.tracks if t.needs_cover and t.cover_image is not None)
        n_lrc = sum(1 for t in plan.tracks if t.synced_lyrics)
        n_unmatched = sum(1 for t in plan.tracks if not t.error and t.confidence < MIN_MATCH_CONFIDENCE)
        parts = [f"{n_tracks} track{'s' if n_tracks != 1 else ''}"]
        if n_tags:
            parts.append(f"{n_tags} tag{'s' if n_tags != 1 else ''}")
        if n_art:
            parts.append(f"{n_art} art")
        if n_lrc:
            parts.append(f"{n_lrc} synced .lrc")
        if n_unmatched:
            parts.append(f"{n_unmatched} unmatched")
        return "  •  ".join(parts)

    def _refresh_album_row(self, row: int) -> None:
        if not (0 <= row < len(self.plans)):
            return
        plan = self.plans[row]
        item = self.albums_list.item(row)
        if item is None:
            return

        card = QWidget()
        card.setObjectName("TransparentBox")
        outer = QHBoxLayout(card)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(10)

        # Mini rounded cover art thumbnail
        thumb = QLabel("♫")
        thumb.setFixedSize(48, 48)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb.setStyleSheet(
            "background-color: #1c2230; color: #60a5fa; border: 1px solid #2a3448; "
            "border-radius: 7px; font-size: 16px;"
        )
        cover_bytes = next(
            (t.cover_image.data for t in plan.tracks if t.cover_image is not None and t.cover_image.data),
            None,
        )
        if cover_bytes:
            pix = _rounded_pixmap(cover_bytes, size=48, radius=7)
            if pix:
                thumb.setPixmap(pix)
                thumb.setText("")

        # Middle info + bottom action row
        info = QVBoxLayout()
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(2)

        title_text = plan.album or plan.folder.name
        lbl_title = QLabel(title_text)
        lbl_title.setStyleSheet("font-weight: 600; font-size: 13px; color: #eef2f7;")
        lbl_title.setToolTip(f"{plan.folder}\n{title_text}")

        if not plan.is_single_album:
            sub_text = f"{plan.folder.name}  •  Assorted (kept)"
            sub_color = "#8b96ab"
        elif plan.proposed_folder_name and plan.proposed_folder_name != plan.folder.name:
            sub_text = f"→ {plan.proposed_folder_name}"
            sub_color = "#7dd3fc" if plan.status == "pending" else "#4ade80"
        else:
            sub_text = f"{plan.folder.name}  (unchanged)"
            sub_color = "#8b96ab"

        lbl_sub = QLabel(sub_text)
        lbl_sub.setStyleSheet(f"font-size: 11px; color: {sub_color};")
        lbl_sub.setToolTip(sub_text)

        bottom_row = QHBoxLayout()
        bottom_row.setContentsMargins(0, 3, 0, 0)
        bottom_row.setSpacing(6)

        status_map = {
            "pending": ("● Pending", "#fbbf24"),
            "applying": ("● Applying...", "#60a5fa"),
            "applied": ("✓ Applied", "#4ade80"),
            "rejected": ("✕ Rejected", "#7a8599"),
            "error": ("! Error", "#f87171"),
        }
        st_label, st_color = status_map.get(plan.status, (plan.status, "#e6e9f0"))
        lbl_status = QLabel(f"{st_label}  •  {len(plan.tracks)}t")
        lbl_status.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {st_color};")

        btn_apply = QPushButton("Apply")
        btn_apply.setObjectName("ApplyBtn")
        btn_apply.setFixedHeight(22)
        btn_apply.setEnabled(plan.status == "pending" and not self._is_busy())
        btn_apply.clicked.connect(lambda _=False, r=row: self._apply_single_album(r))

        btn_reject = QPushButton("Reject")
        btn_reject.setObjectName("RejectBtn")
        btn_reject.setFixedHeight(22)
        btn_reject.setEnabled(plan.status == "pending" and not self._is_busy())
        btn_reject.clicked.connect(lambda _=False, r=row: self._reject_single_album(r))

        bottom_row.addWidget(lbl_status, 1)
        bottom_row.addWidget(btn_apply)
        bottom_row.addWidget(btn_reject)

        info.addWidget(lbl_title)
        info.addWidget(lbl_sub)
        info.addLayout(bottom_row)

        outer.addWidget(thumb, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(info, 1)

        item.setSizeHint(QSize(0, 86))
        self.albums_list.setItemWidget(item, card)

    def _on_album_row_changed(self, idx: int) -> None:
        if idx < 0 or idx >= len(self.plans):
            self.selected_album_idx = -1
            self.inspector_card.setVisible(False)
            self.tracks_table.setRowCount(0)
            self.lbl_tracks_header.setText("TRACKS PREVIEW")
            return
        self.selected_album_idx = idx
        self._populate_tracks_table(self.plans[idx])

    def _status_color(self, text: str) -> QColor:
        low = text.lower()
        if "error" in low or "unmatched" in low:
            return QColor("#f87171")
        if any(k in low for k in ("fill:", "override:", "embed (", "replace ", "replace (", "create ", "updated", "embedded")):
            return QColor("#4ade80")
        if "not found" in low or "⚠" in text:
            return QColor("#fbbf24")
        return QColor("#8b96ab")

    def _update_inspector(self, plan: AlbumPlan, track_idx: Optional[int] = None) -> None:
        self.inspector_card.setVisible(True)
        self.lbl_ins_title.setText(plan.album or "Unknown Album")
        sub_parts = [p for p in (plan.artist or "Unknown Artist", plan.year, self._album_summary_text(plan)) if p]
        self.lbl_ins_subtitle.setText("   •   ".join(sub_parts))

        if not plan.is_single_album:
            self.lbl_ins_folder.setObjectName("FolderUnchangedPill")
            self.lbl_ins_folder.setText(f"Folder:  {plan.folder.name}  (assorted albums — kept unchanged)")
        elif plan.proposed_folder_name and plan.proposed_folder_name != plan.folder.name:
            self.lbl_ins_folder.setObjectName("FolderArrowPill")
            self.lbl_ins_folder.setText(f"Folder:  {plan.folder.name}  →  {plan.proposed_folder_name}")
        else:
            self.lbl_ins_folder.setObjectName("FolderUnchangedPill")
            self.lbl_ins_folder.setText(f"Folder:  {plan.folder.name}  (unchanged)")
        self.lbl_ins_folder.style().unpolish(self.lbl_ins_folder)
        self.lbl_ins_folder.style().polish(self.lbl_ins_folder)

        can_act = plan.status == "pending" and not self._is_busy()
        self.btn_ins_apply.setText("Apply Folder" if not plan.is_single_album else "Apply Album")
        self.btn_ins_apply.setEnabled(can_act)
        self.btn_ins_reject.setEnabled(can_act)

        cover_bytes = None
        if track_idx is not None and 0 <= track_idx < len(plan.tracks):
            t = plan.tracks[track_idx]
            if t.cover_image is not None and t.cover_image.data:
                cover_bytes = t.cover_image.data
        if cover_bytes is None:
            cover_bytes = next(
                (t.cover_image.data for t in plan.tracks if t.cover_image is not None and t.cover_image.data),
                None,
            )
        pix = _rounded_pixmap(cover_bytes, size=72, radius=8) if cover_bytes else None
        if pix:
            self.lbl_cover_art.setPixmap(pix)
            self.lbl_cover_art.setText("")
        else:
            self.lbl_cover_art.setPixmap(QPixmap())
            self.lbl_cover_art.setText("No Art")

    def _on_track_selected(self) -> None:
        rows = self.tracks_table.selectionModel().selectedRows()
        has_sel = bool(rows) and (0 <= self.selected_album_idx < len(self.plans))
        self.btn_fix_song.setEnabled(has_sel and not self._is_busy())
        if not has_sel:
            return
        plan = self.plans[self.selected_album_idx]
        if not plan.is_single_album:
            self._update_inspector(plan, track_idx=rows[0].row())

    def _on_tracks_context_menu(self, pos) -> None:
        item = self.tracks_table.itemAt(pos)
        if item is None or self._is_busy():
            return
        row = item.row()
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background-color: #181d29; border: 1px solid #303a4f; padding: 4px; }"
            "QMenu::item { padding: 6px 14px; border-radius: 4px; }"
            "QMenu::item:selected { background-color: #2563eb; color: #ffffff; }"
        )
        act_fix = menu.addAction("Fix / Re-identify Song...")
        chosen = menu.exec(self.tracks_table.viewport().mapToGlobal(pos))
        if chosen == act_fix:
            self._open_reidentify_dialog(row)

    def _open_reidentify_for_selected(self) -> None:
        rows = self.tracks_table.selectionModel().selectedRows()
        if rows:
            self._open_reidentify_dialog(rows[0].row())

    def _open_reidentify_dialog(self, track_row: int) -> None:
        if self._is_busy() or not (0 <= self.selected_album_idx < len(self.plans)):
            return
        plan = self.plans[self.selected_album_idx]
        if not (0 <= track_row < len(plan.tracks)):
            return
        tp = plan.tracks[track_row]
        dlg = ReidentifyDialog(tp.local.path.name, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        self.options = self._collect_options()
        self._set_busy(True, f"Re-identifying '{tp.local.path.name}'...")
        self.reid_worker = ReidentifyWorker(
            album_row=self.selected_album_idx,
            track_row=track_row,
            plan=plan,
            title_query=dlg.txt_title.text(),
            artist_query=dlg.txt_artist.text(),
            album_query=dlg.txt_album.text(),
            options=self.options,
        )
        self.reid_worker.log_signal.connect(self._append_log)
        self.reid_worker.status_signal.connect(self._on_song_status)
        self.reid_worker.finished_signal.connect(self._on_reidentify_finished)
        self.reid_worker.start()

    def _on_reidentify_finished(self, album_row: int, track_row: int, error: str) -> None:
        if error:
            self._set_busy(False, f"Fix failed: {error}")
        else:
            fixed_name = ""
            if 0 <= album_row < len(self.plans) and 0 <= track_row < len(self.plans[album_row].tracks):
                fixed_name = self.plans[album_row].tracks[track_row].local.path.name
            self._set_busy(False, f"✓ Fixed & applied '{fixed_name}'" if fixed_name else "✓ Fixed & applied song")
        self._set_progress_state("done")
        self.progress.setMaximum(1)
        self.progress.setValue(1)
        if 0 <= album_row < len(self.plans):
            self._refresh_album_row(album_row)
            if self.selected_album_idx == album_row:
                self._populate_tracks_table(self.plans[album_row])
                if 0 <= track_row < self.tracks_table.rowCount():
                    self.tracks_table.selectRow(track_row)
        self._update_global_buttons()

    def _populate_tracks_table(self, plan: AlbumPlan) -> None:
        self._update_inspector(plan)
        self.lbl_tracks_header.setText(f"TRACKS PREVIEW ({len(plan.tracks)})")
        self.tracks_table.setRowCount(0)
        for tp in plan.tracks:
            row = self.tracks_table.rowCount()
            self.tracks_table.insertRow(row)

            if tp.error:
                match_text = "Error"
                match_color = QColor("#f87171")
                match_tip = tp.error
            elif tp.confidence < MIN_MATCH_CONFIDENCE:
                match_text = "Unmatched"
                match_color = QColor("#f87171")
                match_tip = "Low confidence — skipped to prevent wrong tagging"
            elif tp.confidence < 0.85:
                pct = int(round(tp.confidence * 100))
                match_text = f"{pct}% ⚠"
                match_color = QColor("#fbbf24")
                match_tip = f"Medium confidence ({pct}%) — double-check before applying"
            else:
                pct = int(round(tp.confidence * 100))
                match_text = f"{pct}%"
                match_color = QColor("#4ade80")
                match_tip = f"High confidence match ({pct}%)"

            cover_display = (tp.cover_status if not tp.error else "—").replace("Cover Art Archive", "CAA")
            cells = [
                tp.local.path.name,
                tp.proposed_filename if not tp.error else f"Error: {tp.error}",
                match_text,
                tp.metadata_status if not tp.error else "Error",
                cover_display,
                tp.lyrics_status if not tp.error else "—",
            ]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col == 2:
                    item.setToolTip(match_tip)
                elif col == 1 and not plan.is_single_album and tp.merged.album:
                    item.setToolTip(f"{text}\n{tp.merged.artist or ''} — {tp.merged.album}")
                else:
                    item.setToolTip(tp.cover_status if col == 4 else text)

                if col == 1 and text != tp.local.path.name and not tp.error:
                    item.setForeground(QColor("#7dd3fc"))
                elif col == 2:
                    item.setForeground(match_color)
                elif col >= 3 or tp.error:
                    item.setForeground(self._status_color(text))
                self.tracks_table.setItem(row, col, item)

    def _reject_single_album(self, row: int) -> None:
        if self._is_busy() or not (0 <= row < len(self.plans)):
            return
        plan = self.plans[row]
        if plan.status != "pending":
            return
        plan.status = "rejected"
        self._refresh_album_row(row)
        if self.selected_album_idx == row:
            self._update_inspector(plan)
        self._update_global_buttons()
        self._append_log(f"Rejected changes for '{plan.folder.name}'.")

    def _reject_all_pending(self) -> None:
        if self._is_busy():
            return
        count = 0
        for i, plan in enumerate(self.plans):
            if plan.status == "pending":
                plan.status = "rejected"
                self._refresh_album_row(i)
                count += 1
        if 0 <= self.selected_album_idx < len(self.plans):
            self._update_inspector(self.plans[self.selected_album_idx])
        self._update_global_buttons()
        if count:
            self._append_log(f"Rejected {count} pending album(s).")

    def _apply_single_album(self, row: int) -> None:
        if self._is_busy() or not (0 <= row < len(self.plans)):
            return
        plan = self.plans[row]
        if plan.status != "pending":
            return
        self._start_apply([(row, plan)])

    def _apply_all_pending(self) -> None:
        if self._is_busy():
            return
        pending = [(i, p) for i, p in enumerate(self.plans) if p.status == "pending"]
        if not pending:
            return
        self._start_apply(pending)

    def _start_apply(self, items: list[tuple[int, AlbumPlan]]) -> None:
        self.options = self._collect_options()
        save_options(self.options)
        for row, plan in items:
            plan.status = "applying"
            self._refresh_album_row(row)
        self._set_busy(True, f"Applying changes to {len(items)} album(s)...")

        self.apply_worker = ApplyWorker(items, self.options)
        self.apply_worker.log_signal.connect(self._append_log)
        self.apply_worker.progress_signal.connect(self._on_progress)
        self.apply_worker.status_signal.connect(self._on_song_status)
        self.apply_worker.album_applied_signal.connect(self._on_album_applied)
        self.apply_worker.finished_signal.connect(self._on_apply_finished)
        self.apply_worker.start()

    def _on_album_applied(self, row: int) -> None:
        if 0 <= row < len(self.plans):
            self._refresh_album_row(row)
            if self.selected_album_idx == row:
                self._populate_tracks_table(self.plans[row])

    def _on_identify_finished(self, count: int) -> None:
        self._set_busy(False, f"Identified {count} album(s) — review and click Apply or Reject")
        self._set_progress_state("done")
        self._refresh_all_album_rows()
        if 0 <= self.selected_album_idx < len(self.plans):
            self._update_inspector(self.plans[self.selected_album_idx])
        self._update_global_buttons()

    def _on_apply_finished(self, count: int) -> None:
        self._set_busy(False, f"Applied changes to {count} album(s)")
        self._set_progress_state("done")
        self._refresh_all_album_rows()
        if 0 <= self.selected_album_idx < len(self.plans):
            self._update_inspector(self.plans[self.selected_album_idx])
        self._update_global_buttons()

    def _refresh_all_album_rows(self) -> None:
        for i in range(len(self.plans)):
            self._refresh_album_row(i)

    def _update_global_buttons(self) -> None:
        pending_count = sum(1 for p in self.plans if p.status == "pending")
        applied_count = sum(1 for p in self.plans if p.status == "applied")
        busy = self._is_busy()

        self.btn_apply_all.setText(f"Apply All ({pending_count})" if pending_count else "Apply All")
        self.btn_apply_all.setEnabled(pending_count > 0 and not busy)
        self.btn_reject_all.setEnabled(pending_count > 0 and not busy)
        self.btn_clear.setEnabled(bool(self.plans) and not busy)

        if not self.plans:
            self.lbl_summary.setText("No albums loaded — drop a folder above to begin.")
        else:
            self.lbl_summary.setText(
                f"{len(self.plans)} album(s) loaded   •   {pending_count} pending review   •   {applied_count} applied"
            )

    def _set_busy(self, busy: bool, status_text: str) -> None:
        self.btn_add_folder.setEnabled(not busy)
        self.btn_add_files.setEnabled(not busy)
        self.btn_cancel.setVisible(busy)
        self.btn_cancel.setEnabled(busy)
        self.progress.setFormat(status_text)
        if busy:
            self._set_progress_state("active")
            self.progress.setValue(0)
        self._update_global_buttons()

    def _cancel_active(self) -> None:
        if self.identify_worker and self.identify_worker.isRunning():
            self.identify_worker.cancel()
        if self.apply_worker and self.apply_worker.isRunning():
            self.apply_worker.cancel()
        self.btn_cancel.setEnabled(False)
        self._append_log("Cancelling...")

    def _clear_all(self) -> None:
        if self._is_busy():
            return
        self.plans.clear()
        self.selected_album_idx = -1
        self.inspector_card.setVisible(False)
        self.albums_list.clear()
        self.lbl_albums_header.setText("IDENTIFIED FOLDERS")
        self.tracks_table.setRowCount(0)
        self.lbl_tracks_header.setText("TRACKS PREVIEW")
        self.content_stack.setCurrentIndex(0)
        self.log_box.clear()
        self.progress.setValue(0)
        self._set_progress_state("active")
        self.progress.setFormat("Ready")
        self._update_global_buttons()

    def _append_log(self, message: str) -> None:
        self.log_box.appendPlainText(message)

    def _on_progress(self, current: int, total: int) -> None:
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(current)

    def _on_song_status(self, message: str) -> None:
        self.progress.setFormat(message)


def launch_gui(initial_paths: Optional[list[Path]] = None) -> int:
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(DARK_STYLESHEET)
    window = MainWindow(initial_paths=initial_paths)
    window.show()
    return app.exec()
