from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLineEdit, QStackedWidget, QTableView,
                               QVBoxLayout, QWidget)

from ...core.labels import assign
from .. import theme
from ..state import AppState
from ..widgets import Card, EmptyState, fmt_time, page_header

COLUMNS = ["Title", "Artist", "Album", "Tag genre", "MuQ genres", "Year", "Length", "Clips"]


class TrackTable(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.row_of = {}
        self.muq: dict[int, str] = {}

    def set_tracks(self, tracks, muq: dict[int, str] | None = None):
        self.beginResetModel()
        self.muq = muq or {}
        self.rows = list(tracks)
        self.row_of = {t.id: i for i, t in enumerate(self.rows)}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLUMNS[section]
        return None

    def data(self, index, role=Qt.DisplayRole):
        t = self.rows[index.row()]
        c = index.column()
        if role == Qt.DisplayRole:
            return [t.title, t.artist, t.album, t.genre.split(";")[0], self.muq.get(t.id, ""), t.year or "", fmt_time(t.duration), t.n_segments][c]
        if role == Qt.UserRole:
            return [t.title.lower(), t.artist.lower(), t.album.lower(), t.genre.lower(), self.muq.get(t.id, ""), t.year or 0, t.duration, t.n_segments][c]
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


class LibraryPage(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 20)
        root.setSpacing(16)
        head = QHBoxLayout()
        self.header = page_header("Library", "")
        head.addWidget(self.header, 1)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter by title, artist, album…")
        self.filter.setClearButtonEnabled(True)
        self.filter.setFixedWidth(300)
        head.addWidget(self.filter, 0, Qt.AlignBottom)
        root.addLayout(head)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.empty = EmptyState("library", "Nothing here yet", "Open a database or encode a folder on the Encode page.")
        self.stack.addWidget(self.empty)

        card = Card()
        card.body.setContentsMargins(6, 6, 6, 6)
        self.table_model = TrackTable()
        self.proxy = QSortFilterProxyModel()
        self.proxy.setSourceModel(self.table_model)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.proxy.setFilterKeyColumn(-1)
        self.proxy.setSortRole(Qt.UserRole)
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
        self.table.setWordWrap(False)
        h = self.table.horizontalHeader()
        h.setHighlightSections(False)
        h.setSectionResizeMode(QHeaderView.Interactive)
        h.setStretchLastSection(False)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        h.setMinimumSectionSize(44)
        for i, w in enumerate([0, 170, 170, 110, 190, 56, 64, 56]):
            if w:
                self.table.setColumnWidth(i, w)
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        card.body.addWidget(self.table)
        self.stack.addWidget(card)

        self.filter.textChanged.connect(self.proxy.setFilterFixedString)
        state.data_changed.connect(self._reload)

    def _reload(self):
        tracks = list(self.state.tracks.values())
        self.table_model.set_tracks(tracks, self._muq_genres())
        hours = sum(t.duration for t in tracks) / 3600
        self.header.layout().itemAt(1).widget().setText(f"{len(tracks):,} tracks · {hours:.1f} hours of music")
        self.stack.setCurrentIndex(1 if tracks else 0)

    def _muq_genres(self) -> dict[int, str]:
        idx, db = self.state.index, self.state.db
        names, labels = db.labels("genre") if db else ([], None)
        if not names or idx is None or not len(idx.ids):
            return {}
        picks = assign(idx.vectors, labels)
        return {int(t): ", ".join(names[g] for g in gs) for t, gs in zip(idx.ids, picks)}
