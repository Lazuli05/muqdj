from __future__ import annotations

import csv
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPoint, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMenu,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ...core.db import TrackRow
from ...core.labels import assign
from .. import theme
from ..state import AppState
from ..widgets import Card, EmptyState, button, fmt_time, page_header, reveal_in_explorer

COLUMNS = ["Title", "Artist", "Album", "Tag genre", "MuQ genres", "Year", "Length", "Clips"]


class TrackTable(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.rows: list[TrackRow] = []
        self.row_of: dict[int, int] = {}
        self.muq: dict[int, str] = {}
        self.muq_list: dict[int, list[str]] = {}

    def set_tracks(
        self,
        tracks: list[TrackRow],
        muq: dict[int, str] | None = None,
        muq_list: dict[int, list[str]] | None = None,
    ):
        self.beginResetModel()
        self.muq = muq or {}
        self.muq_list = muq_list or {}
        self.rows = list(tracks)
        self.row_of = {t.id: i for i, t in enumerate(self.rows)}
        self.endResetModel()

    def track_at(self, row: int) -> TrackRow | None:
        if 0 <= row < len(self.rows):
            return self.rows[row]
        return None

    def rowCount(self, parent=QModelIndex()):
        return len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLUMNS[section]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self.rows)):
            return None
        t = self.rows[index.row()]
        c = index.column()
        if role == Qt.DisplayRole:
            return [
                t.title,
                t.artist,
                t.album,
                t.genre,
                self.muq.get(t.id, ""),
                t.year or "",
                fmt_time(t.duration),
                t.n_segments,
            ][c]
        if role == Qt.UserRole:
            return [
                t.title.lower(),
                t.artist.lower(),
                t.album.lower(),
                t.genre.lower(),
                self.muq.get(t.id, "").lower(),
                t.year or 0,
                t.duration,
                t.n_segments,
            ][c]
        if role == Qt.UserRole + 1:
            return t.id
        if role == Qt.FontRole and c == 0:
            f = QFont()
            f.setWeight(QFont.Medium)
            return f
        if role == Qt.ForegroundRole and c > 0:
            return QColor(theme.MUTED)
        if role == Qt.TextAlignmentRole and c >= 5:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ToolTipRole:
            return t.path
        return None


class TrackFilterProxy(QSortFilterProxyModel):
    """Filters tracks by substring across title/artist/album/full tag genres/MuQ genres/path
    AND optional exact MuQ genre dropdown filter."""

    def __init__(self):
        super().__init__()
        self._query = ""
        self._genre = ""
        self.setSortRole(Qt.UserRole)
        self.setDynamicSortFilter(True)

    def set_query(self, text: str):
        q = text.strip().lower()
        if q != self._query:
            self._query = q
            self.invalidateFilter()

    def set_genre(self, genre: str):
        g = genre.strip()
        if g != self._genre:
            self._genre = g
            self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model: TrackTable = self.sourceModel()
        t = model.track_at(source_row)
        if t is None:
            return False
        if self._genre:
            genres = model.muq_list.get(t.id, [])
            if self._genre not in genres:
                return False
        if not self._query:
            return True
        hay = " ".join(
            (
                t.title,
                t.artist,
                t.album,
                t.genre,
                model.muq.get(t.id, ""),
                t.path,
            )
        ).lower()
        return self._query in hay


class LibraryPage(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self._total_hours = 0.0

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 16)
        root.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(10)
        self.header = page_header("Library", "No database open")
        self.subtitle_lbl = self.header.layout().itemAt(1).widget()
        head.addWidget(self.header, 1)

        self.genre_filter = QComboBox()
        self.genre_filter.setMinimumWidth(160)
        self.genre_filter.setMaximumWidth(210)
        self.genre_filter.addItem("All MuQ genres", "")
        self.genre_filter.currentIndexChanged.connect(self._on_genre_changed)
        head.addWidget(self.genre_filter, 0, Qt.AlignBottom)

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter title, artist, album, genre, path…")
        self.filter.setClearButtonEnabled(True)
        self.filter.setMinimumWidth(220)
        self.filter.setMaximumWidth(320)
        self.filter.textChanged.connect(self._on_filter_changed)
        head.addWidget(self.filter, 0, Qt.AlignBottom)

        self.export_btn = button("Export CSV…", "download")
        self.export_btn.setToolTip("Export currently visible library tracks to CSV.")
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self._export_csv)
        head.addWidget(self.export_btn, 0, Qt.AlignBottom)
        root.addLayout(head)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.empty = EmptyState("library", "Nothing here yet", "Open a database or encode a folder on the Encode page.")
        self.stack.addWidget(self.empty)

        card = Card()
        card.body.setContentsMargins(6, 6, 6, 6)
        self.table_model = TrackTable()
        self.proxy = TrackFilterProxy()
        self.proxy.setSourceModel(self.table_model)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(1, Qt.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.table.setWordWrap(False)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.doubleClicked.connect(self._on_double_click)
        self.table.customContextMenuRequested.connect(self._on_context_menu)

        h = self.table.horizontalHeader()
        h.setHighlightSections(False)
        h.setSectionResizeMode(QHeaderView.Interactive)
        h.setStretchLastSection(False)
        h.setMinimumSectionSize(52)
        for i, w in enumerate([240, 165, 165, 115, 185, 58, 68, 56]):
            self.table.setColumnWidth(i, w)
        card.body.addWidget(self.table)
        self.stack.addWidget(card)

        state.data_changed.connect(self._reload)
        state.db_changed.connect(self._reload)
        self._reload()

    def _reload(self):
        tracks = list(self.state.tracks.values())
        muq_str, muq_list = self._muq_genres()
        self.table_model.set_tracks(tracks, muq_str, muq_list)
        self._total_hours = sum(t.duration for t in tracks) / 3600.0

        # Refresh MuQ genre dropdown while preserving current selection if still present
        prev_genre = self.genre_filter.currentData() or ""
        unique_genres = sorted({g for gs in muq_list.values() for g in gs})
        self.genre_filter.blockSignals(True)
        self.genre_filter.clear()
        self.genre_filter.addItem("All MuQ genres", "")
        for g in unique_genres:
            self.genre_filter.addItem(g, g)
        idx = self.genre_filter.findData(prev_genre)
        self.genre_filter.setCurrentIndex(max(0, idx))
        self.genre_filter.setEnabled(bool(unique_genres))
        self.genre_filter.blockSignals(False)
        self.proxy.set_genre(self.genre_filter.currentData() or "")

        self.stack.setCurrentIndex(1 if tracks else 0)
        self.export_btn.setEnabled(bool(tracks))
        self._update_count_label()

    def _on_filter_changed(self, text: str):
        self.proxy.set_query(text)
        self._update_count_label()

    def _on_genre_changed(self, _idx: int):
        self.proxy.set_genre(self.genre_filter.currentData() or "")
        self._update_count_label()

    def _update_count_label(self):
        total = self.table_model.rowCount()
        if total == 0:
            self.subtitle_lbl.setText("No encoded tracks yet" if self.state.db else "No database open")
            return
        shown = self.proxy.rowCount()
        if shown == total and not self.filter.text().strip() and not (self.genre_filter.currentData() or ""):
            self.subtitle_lbl.setText(f"{total:,} tracks · {self._total_hours:.1f} hours of music")
        else:
            self.subtitle_lbl.setText(f"Showing {shown:,} of {total:,} tracks · {self._total_hours:.1f} h total")

    def _muq_genres(self) -> tuple[dict[int, str], dict[int, list[str]]]:
        idx, db = self.state.index, self.state.db
        if db is None or idx is None or not len(idx.ids):
            return {}, {}
        names, labels = db.labels("genre")
        if not names or labels is None or not len(labels):
            return {}, {}
        tag_genres = [self.state.tracks[int(t)].genre if int(t) in self.state.tracks else "" for t in idx.ids]
        picks = assign(idx.vectors, labels, label_names=names, tag_genres=tag_genres)
        as_list = {int(t): [names[g] for g in gs] for t, gs in zip(idx.ids, picks)}
        as_str = {tid: ", ".join(gs) for tid, gs in as_list.items()}
        return as_str, as_list

    def _track_from_proxy_index(self, proxy_idx: QModelIndex) -> TrackRow | None:
        if not proxy_idx.isValid():
            return None
        src = self.proxy.mapToSource(proxy_idx)
        return self.table_model.track_at(src.row())

    def _on_double_click(self, proxy_idx: QModelIndex):
        t = self._track_from_proxy_index(proxy_idx)
        if t is not None:
            self.state.preview_requested.emit(t.path, t.title, t.artist)

    def _on_context_menu(self, pos: QPoint):
        idx = self.table.indexAt(pos)
        t = self._track_from_proxy_index(idx)
        if t is None:
            return
        menu = QMenu(self)
        act_play = menu.addAction(theme.icon("play", theme.TEXT, 14), "Preview Audio")
        act_sim = menu.addAction(theme.icon("search", theme.TEXT, 14), "Find Similar Tracks")
        menu.addSeparator()
        act_reveal = menu.addAction(theme.icon("folder", theme.TEXT, 14), "Reveal in File Explorer")
        act_copy = menu.addAction(theme.icon("copy", theme.TEXT, 14), "Copy Path")

        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen == act_play:
            self.state.preview_requested.emit(t.path, t.title, t.artist)
        elif chosen == act_sim:
            self.state.find_similar_requested.emit(t.id)
        elif chosen == act_reveal:
            reveal_in_explorer(t.path)
        elif chosen == act_copy:
            QGuiApplication.clipboard().setText(t.path)
            self.state.toast.emit("Path copied to clipboard")

    def _export_csv(self):
        rows = self.proxy.rowCount()
        if rows == 0:
            self.state.toast.emit("No visible tracks to export.")
            return
        stem = self.state.db.path.stem if self.state.db else "library"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export library to CSV", str(Path.home() / f"{stem}_tracks.csv"), "CSV files (*.csv)"
        )
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["Title", "Artist", "Album", "Tag Genre", "MuQ Genres", "Year", "Duration (s)", "Clips", "Path"])
                for r in range(rows):
                    src_row = self.proxy.mapToSource(self.proxy.index(r, 0)).row()
                    t = self.table_model.track_at(src_row)
                    if t is None:
                        continue
                    w.writerow([
                        t.title,
                        t.artist,
                        t.album,
                        t.genre,
                        self.table_model.muq.get(t.id, ""),
                        t.year or "",
                        f"{t.duration:.1f}",
                        t.n_segments,
                        t.path,
                    ])
            self.state.toast.emit(f"Exported {rows:,} tracks to {Path(path).name}")
        except OSError as e:
            self.state.toast.emit(f"Could not export CSV: {e}")
