from __future__ import annotations

import datetime as dt
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView, QLineEdit, QListWidget,
                               QTableView, QVBoxLayout, QWidget)

from .. import theme
from ..state import PlayerState
from ..tracks import track_menu
from ..widgets import BlobButton, label

TABLES = ["tracks", "segments", "labels", "playlists", "playlist_tracks", "playlist_files", "libraries", "failures", "meta"]
SEARCHABLE = {"tracks": ["title", "artist", "album", "genre", "path"], "failures": ["path", "error"],
              "playlists": ["name"], "labels": ["name", "prompt"], "meta": ["key", "value"]}


class SqlModel(QAbstractTableModel):
    """Shows any table, pulling rows from SQLite 400 at a time as you scroll."""

    def __init__(self):
        super().__init__()
        self.cols: list[str] = []
        self.rows: list[tuple] = []
        self.cursor = None
        self.more = False
        self.dtype_size = 2

    def load(self, conn, table: str, query: str, itemsize: int):
        self.beginResetModel()
        self.dtype_size = itemsize
        self.cols = [c[1] for c in conn.execute(f"PRAGMA table_info({table})")]
        where, params = "", ()
        q = query.strip()
        if q and table in SEARCHABLE:
            where = " WHERE " + " OR ".join(f"{c} LIKE ?" for c in SEARCHABLE[table])
            params = tuple(f"%{q}%" for _ in SEARCHABLE[table])
        self.cursor = conn.execute(f"SELECT * FROM {table}{where}", params)
        self.rows = self.cursor.fetchmany(400)
        self.more = len(self.rows) == 400
        self.endResetModel()

    def canFetchMore(self, parent=QModelIndex()):
        return self.more

    def fetchMore(self, parent=QModelIndex()):
        batch = self.cursor.fetchmany(400)
        self.more = len(batch) == 400
        if batch:
            self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows) + len(batch) - 1)
            self.rows.extend(batch)
            self.endInsertRows()

    def rowCount(self, parent=QModelIndex()):
        return len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.cols)

    def headerData(self, s, o, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and o == Qt.Horizontal:
            return self.cols[s]
        return None

    def data(self, index, role=Qt.DisplayRole):
        v = self.rows[index.row()][index.column()]
        col = self.cols[index.column()]
        if role == Qt.DisplayRole:
            if isinstance(v, bytes):
                return f"‹vector · {len(v) // self.dtype_size} floats›"
            if isinstance(v, float) and (col.endswith("_at") or col == "file_mtime"):
                return dt.datetime.fromtimestamp(v).strftime("%Y-%m-%d %H:%M")
            if isinstance(v, float):
                return f"{v:.2f}"
            return "" if v is None else str(v)
        if role == Qt.ForegroundRole:
            return QColor(theme.AQUA if isinstance(v, bytes) else theme.TEXT if index.column() < 3 else theme.MUTED)
        if role == Qt.ToolTipRole and isinstance(v, str) and len(v) > 40:
            return v
        return None


class DbBrowser(QWidget):
    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 12)
        lay.setSpacing(18)
        side = QVBoxLayout()
        side.addWidget(label("TABLES", "Section"))
        self.tables = QListWidget()
        self.tables.setFixedWidth(180)
        self.tables.addItems(TABLES)
        self.tables.currentTextChanged.connect(lambda _: self._load())
        side.addWidget(self.tables, 1)
        side.addWidget(label("FILE", "Section"))
        self.file = label("", "Faint", wrap=True)
        side.addWidget(self.file)
        open_btn = BlobButton("folder", 34, "OPEN .DB")
        open_btn.clicked.connect(self._open)
        side.addWidget(open_btn)
        lay.addLayout(side)

        main = QVBoxLayout()
        row = QHBoxLayout()
        self.info = label("", "Sub")
        row.addWidget(self.info)
        row.addStretch(1)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Filter rows…")
        self.query.setClearButtonEnabled(True)
        self.query.setFixedWidth(260)
        self.query.textChanged.connect(lambda _: self._load())
        row.addWidget(self.query)
        main.addLayout(row)
        self.model = SqlModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setDefaultSectionSize(140)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.doubleClicked.connect(self._activate)
        frame = QWidget()
        frame.setObjectName("Glass")
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(8, 8, 8, 8)
        fl.addWidget(self.table)
        main.addWidget(frame, 1)
        main.addWidget(label("Double-click a track row to play it · right-click for DJ and playlists", "Faint"))
        lay.addLayout(main, 1)
        state.library_changed.connect(self._db_changed)
        state.playlists_changed.connect(lambda: self.tables.currentItem() and
                                        self.tables.currentItem().text().startswith("playlist") and self._load())

    def _db_changed(self):
        if self.state.db:
            self.file.setText(str(self.state.db.path))
        if self.tables.currentRow() < 0:
            self.tables.setCurrentRow(0)
        else:
            self._load()

    def _load(self):
        db = self.state.db
        item = self.tables.currentItem()
        if db is None or item is None:
            return
        table = item.text()
        self.model.load(db.conn, table, self.query.text(), db.dtype.itemsize)
        total = db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        self.info.setText(f"{table}  ·  {total:,} rows")
        for i, c in enumerate(self.model.cols):
            self.table.setColumnWidth(i, 60 if c in ("id", "idx", "year", "track_no") else 220 if c in ("title", "path") else 140)

    def _track_id(self, row: int) -> int | None:
        table = self.tables.currentItem().text()
        cols = self.model.cols
        key = "id" if table == "tracks" else "track_id" if "track_id" in cols else None
        if key is None:
            return None
        return self.model.rows[row][cols.index(key)]

    def _activate(self, index):
        tid = self._track_id(index.row())
        if tid in self.state.tracks:
            self.state.play_list([tid])

    def _menu(self, pos):
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()} | {idx.row()})
        ids = [t for t in (self._track_id(r) for r in rows) if t in self.state.tracks]
        track_menu(self.state, list(dict.fromkeys(ids)), self, self.table.viewport().mapToGlobal(pos))

    def _open(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open embedding database", str(Path.home()),
                                              "Embedding database (*.db);;All files (*)")
        if path:
            self.state.open_db(path)
