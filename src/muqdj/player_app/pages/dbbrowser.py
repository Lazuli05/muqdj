from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QHBoxLayout, QHeaderView, QLineEdit,
                               QListWidget, QMenu, QTableView, QVBoxLayout, QWidget)

from .. import theme
from ..state import PlayerState
from ..tracks import track_menu
from ..widgets import BlobButton, label

TABLES = [
    "tracks",
    "segments",
    "labels",
    "playlists",
    "playlist_tracks",
    "playlist_files",
    "track_stats",
    "libraries",
    "failures",
    "meta",
]
SEARCHABLE = {
    "tracks": ["title", "artist", "album", "genre", "path"],
    "failures": ["path", "error"],
    "playlists": ["name"],
    "labels": ["name", "prompt"],
    "meta": ["key", "value"],
    "libraries": ["root"],
}


class SqlModel(QAbstractTableModel):
    """Shows any table, pulling rows from SQLite 400 at a time as you scroll, with sorting and safe close."""

    def __init__(self):
        super().__init__()
        self.cols: list[str] = []
        self.rows: list[tuple] = []
        self.cursor = None
        self.more = False
        self.dtype_size = 2
        self._conn = None
        self._table = ""
        self._query = ""
        self._sort_col: str | None = None
        self._sort_order = Qt.AscendingOrder
        self.filtered_count = 0
        self.total_count = 0

    def _close_cursor(self):
        if self.cursor is not None:
            try:
                self.cursor.close()
            except Exception:
                pass
            self.cursor = None

    def clear(self):
        self.beginResetModel()
        self._close_cursor()
        self._conn = None
        self.cols = []
        self.rows = []
        self.more = False
        self.filtered_count = 0
        self.total_count = 0
        self.endResetModel()

    def load(self, conn, table: str, query: str, itemsize: int, sort_col: str | None = None,
             sort_order: Qt.SortOrder = Qt.AscendingOrder):
        self.beginResetModel()
        self._close_cursor()
        self._conn = conn
        self._table = table
        self._query = query
        self.dtype_size = max(1, int(itemsize))
        try:
            self.cols = [c[1] for c in conn.execute(f'PRAGMA table_info("{table}")')]
        except Exception:
            self.cols = []
            self.rows = []
            self.more = False
            self.filtered_count = self.total_count = 0
            self.endResetModel()
            return

        if not self.cols:
            self.rows = []
            self.more = False
            self.filtered_count = self.total_count = 0
            self.endResetModel()
            return

        self._sort_col = sort_col if sort_col in self.cols else None
        self._sort_order = sort_order

        where, params = "", ()
        q = query.strip()
        if q and table in SEARCHABLE:
            valid = [c for c in SEARCHABLE[table] if c in self.cols]
            if valid:
                where = " WHERE " + " OR ".join(f'"{c}" LIKE ?' for c in valid)
                params = tuple(f"%{q}%" for _ in valid)

        order_sql = ""
        if self._sort_col is not None:
            direction = "DESC" if self._sort_order == Qt.DescendingOrder else "ASC"
            order_sql = f' ORDER BY "{self._sort_col}" {direction}'

        self.total_count = int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
        self.filtered_count = (
            int(conn.execute(f'SELECT COUNT(*) FROM "{table}"{where}', params).fetchone()[0])
            if where else self.total_count
        )
        self.cursor = conn.execute(f'SELECT * FROM "{table}"{where}{order_sql}', params)
        self.rows = self.cursor.fetchmany(400)
        self.more = len(self.rows) == 400
        self.endResetModel()

    def sort(self, column: int, order=Qt.AscendingOrder):
        if self._conn is None or not (0 <= column < len(self.cols)):
            return
        self.load(self._conn, self._table, self._query, self.dtype_size, self.cols[column], order)

    def canFetchMore(self, parent=QModelIndex()):
        return self.more and self.cursor is not None

    def fetchMore(self, parent=QModelIndex()):
        if self.cursor is None:
            self.more = False
            return
        try:
            batch = self.cursor.fetchmany(400)
        except Exception:
            self.more = False
            return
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
        if role == Qt.DisplayRole and o == Qt.Horizontal and 0 <= s < len(self.cols):
            return self.cols[s]
        return None

    def format_value(self, v, col: str) -> str:
        if isinstance(v, bytes):
            return f"‹vector · {len(v) // self.dtype_size} floats›"
        if isinstance(v, float) and (col.endswith("_at") or col in ("file_mtime", "last_played")):
            return dt.datetime.fromtimestamp(v).strftime("%Y-%m-%d %H:%M") if v > 0 else "—"
        if isinstance(v, float):
            return f"{v:.2f}"
        return "" if v is None else str(v)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows) or index.column() >= len(self.cols):
            return None
        v = self.rows[index.row()][index.column()]
        col = self.cols[index.column()]
        if role == Qt.DisplayRole:
            return self.format_value(v, col)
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
        self.query.setFixedWidth(240)
        self.query.textChanged.connect(lambda _: self._load())
        row.addWidget(self.query)
        exp_btn = BlobButton("export", 32, "CSV", tip="Export current table rows to CSV")
        exp_btn.clicked.connect(self._export_csv)
        row.addWidget(exp_btn)
        main.addLayout(row)

        self.model = SqlModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSortingEnabled(True)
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
        main.addWidget(label("Click column headers to sort · Double-click a track row to play · Right-click to copy or queue", "Faint"))
        lay.addLayout(main, 1)

        state.before_db_close.connect(self.model.clear)
        state.library_changed.connect(self._db_changed)
        state.playlists_changed.connect(
            lambda: self.tables.currentItem() and self.tables.currentItem().text().startswith("playlist") and self._load()
        )

    def _db_changed(self):
        if self.state.db is None:
            self.model.clear()
            self.file.setText("No database open")
            self.info.setText("")
            return
        self.file.setText(str(self.state.db.path))
        if self.tables.currentRow() < 0:
            self.tables.setCurrentRow(0)
        else:
            self._load()

    def _load(self):
        db = self.state.db
        item = self.tables.currentItem()
        if db is None or item is None:
            self.model.clear()
            return
        table = item.text()
        self.model.load(db.conn, table, self.query.text(), db.dtype.itemsize)
        if self.query.text().strip():
            self.info.setText(f"{table}  ·  {self.model.filtered_count:,} matching of {self.model.total_count:,} rows")
        else:
            self.info.setText(f"{table}  ·  {self.model.total_count:,} rows")
        for i, c in enumerate(self.model.cols):
            self.table.setColumnWidth(i, 64 if c in ("id", "idx", "year", "track_no") else 220 if c in ("title", "path") else 140)

    def _track_id(self, row: int) -> int | None:
        item = self.tables.currentItem()
        if item is None or row >= len(self.model.rows):
            return None
        table = item.text()
        cols = self.model.cols
        key = "id" if table == "tracks" else "track_id" if "track_id" in cols else None
        if key is None or key not in cols:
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
        global_pos = self.table.viewport().mapToGlobal(pos)
        m = QMenu(self)
        cell_text = str(self.model.data(idx, Qt.DisplayRole) or "")
        row_vals = [self.model.format_value(v, c) for v, c in zip(self.model.rows[idx.row()], self.model.cols)]
        m.addAction("Copy Cell", lambda: (QApplication.clipboard().setText(cell_text), self.state.toast.emit("Copied cell")))
        m.addAction("Copy Row (TSV)", lambda: (QApplication.clipboard().setText("\t".join(row_vals)), self.state.toast.emit("Copied row")))
        if ids:
            m.addSeparator()
            m.addAction(
                theme.icon("play"),
                "Track actions…",
                lambda: track_menu(self.state, list(dict.fromkeys(ids)), self, global_pos),
            )
        m.exec(global_pos)

    def _export_csv(self):
        if self.state.db is None or not self.model.cols:
            self.state.toast.emit("Nothing to export")
            return
        table = self.tables.currentItem().text() if self.tables.currentItem() else "table"
        path, _ = QFileDialog.getSaveFileName(self, "Export table to CSV", str(Path.home() / f"{table}.csv"), "CSV (*.csv)")
        if not path:
            return
        try:
            # Fetch remaining rows if any
            while self.model.canFetchMore():
                self.model.fetchMore()
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh)
                w.writerow(self.model.cols)
                for row in self.model.rows:
                    w.writerow([self.model.format_value(v, c) for v, c in zip(row, self.model.cols)])
            self.state.toast.emit(f"Exported {len(self.model.rows):,} rows to {Path(path).name}")
        except OSError as exc:
            self.state.toast.emit(f"Export failed: {exc}")

    def _open(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open embedding database", str(Path.home()), "Embedding database (*.db);;All files (*)"
        )
        if path:
            self.state.open_db(path)
