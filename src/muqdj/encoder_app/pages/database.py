from __future__ import annotations

import datetime as dt

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QListWidget, QMessageBox, QStackedWidget, QVBoxLayout,
                               QWidget)

from ..state import AppState
from ..widgets import Card, EmptyState, StatTile, button, label, page_header

READABLE = {
    "format": "Format", "format_version": "Format version", "model": "Model", "embedding_dim": "Dimensions",
    "embedding_dtype": "Stored as", "byte_order": "Byte order", "normalized": "Normalised", "similarity": "Similarity",
    "sample_rate": "Sample rate", "clip_seconds": "Clip length (s)", "max_clips": "Max clips per track",
    "max_minutes": "Analysed minutes", "store_segments": "Per-clip vectors", "created_at": "Created",
}


class DatabasePage(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 20)
        root.setSpacing(16)
        root.addWidget(page_header("Database", "What's inside the .db file. It is plain SQLite: open it from any "
                                               "language, see docs/DB_FORMAT.md for the layout."))
        self.stack = QStackedWidget()
        self.stack.addWidget(EmptyState("database", "No database open", "Create or open one on the Encode page."))
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(16)

        stats = Card()
        sl = QHBoxLayout()
        self.tiles = {k: StatTile(t) for k, t in [("tracks", "Tracks"), ("hours", "Hours"), ("segments", "Clip vectors"),
                                                  ("failures", "Failed files"), ("size", "File size")]}
        for t in self.tiles.values():
            sl.addWidget(t)
        stats.body.addLayout(sl)
        bl.addWidget(stats)

        row = QHBoxLayout()
        row.setSpacing(16)
        self.meta_card = Card("Format", "Stored in the meta table; readers should check these before using the vectors.")
        self.meta_grid = QGridLayout()
        self.meta_grid.setHorizontalSpacing(24)
        self.meta_grid.setVerticalSpacing(6)
        self.meta_card.body.addLayout(self.meta_grid)
        self.meta_card.body.addStretch(1)
        row.addWidget(self.meta_card, 1)

        fail = Card("Failed files", "Files that could not be decoded. They are retried on the next run.")
        self.failures = QListWidget()
        fail.body.addWidget(self.failures, 1)
        row.addWidget(fail, 1)
        bl.addLayout(row, 1)

        genres = Card("Genres", "MuQ-MuLan's text side scores every song against 50 genre descriptions. The player "
                                "puts each song in its best genre, plus up to two more that are nearly as strong.")
        gl = QHBoxLayout()
        self.genre_info = label("", "Muted", wrap=True)
        gl.addWidget(self.genre_info, 1)
        self.genre_btn = button("Update genres", "tag", "Primary")
        self.genre_btn.setToolTip("Loads the model and stores the genre descriptions in this file. Your music is not re-encoded.")
        self.genre_btn.clicked.connect(self._genres)
        gl.addWidget(self.genre_btn)
        genres.body.addLayout(gl)
        bl.addWidget(genres)

        actions = QHBoxLayout()
        prune = button("Remove missing files", "trash")
        prune.setToolTip("Delete tracks whose audio file no longer exists on disk.")
        compact = button("Compact")
        reveal = button("Show in folder", "folder")
        prune.clicked.connect(self._prune)
        compact.clicked.connect(self._compact)
        reveal.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.state.db.path.parent))))
        for b in (prune, compact, reveal):
            actions.addWidget(b)
        actions.addStretch(1)
        bl.addLayout(actions)
        self.stack.addWidget(body)
        root.addWidget(self.stack, 1)
        state.data_changed.connect(self._reload)
        state.db_changed.connect(self._reload)

    def _reload(self):
        db = self.state.db
        if db is None:
            self.stack.setCurrentIndex(0)
            return
        self.stack.setCurrentIndex(1)
        st = db.stats()
        for k in ("tracks", "segments", "failures"):
            self.tiles[k].set(f"{st[k]:,}")
        self.tiles["hours"].set(f"{st['hours']:.1f}")
        size = sum(p.stat().st_size for p in db.path.parent.glob(db.path.name + "*") if p.is_file())
        self.tiles["size"].set(f"{size / 1e6:.1f} MB")
        while self.meta_grid.count():
            w = self.meta_grid.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        meta = db.all_meta()
        keys = [k for k in READABLE if k in meta] + sorted(k for k in meta if k not in READABLE)
        for i, k in enumerate(keys):
            v = meta[k]
            if k == "created_at":
                v = dt.datetime.fromtimestamp(float(v)).strftime("%Y-%m-%d %H:%M")
            if k == "max_clips" and v == "0":
                v = "all (whole track)"
            if k == "store_segments":
                v = "yes" if v == "1" else "no"
            key = label(READABLE.get(k, k), "Muted")
            val = label(v)
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.meta_grid.addWidget(key, i, 0)
            self.meta_grid.addWidget(val, i, 1)
        names = db.labels("genre")[0]
        self.genre_info.setText(f"{len(names)} genres stored: " + ", ".join(names[:12]) + ("…" if len(names) > 12 else "")
                                if names else "No genres stored yet. The player needs them for genre playlists and the map colours.")
        self.failures.clear()
        for path, err in db.failures():
            self.failures.addItem(f"{path}\n    {err}")

    def _prune(self):
        if self.state.job:
            return
        n = self.state.db.remove_missing()
        self.state.reload()
        QMessageBox.information(self, "Removed", f"Removed {n} tracks whose files are gone.")

    def _compact(self):
        if self.state.job:
            return
        self.state.db.vacuum()
        self._reload()

    def _genres(self):
        if self.state.job:
            return
        self.genre_btn.setEnabled(False)
        self.genre_info.setText("Loading the model and embedding the genre descriptions…")

        def done(msg):
            self.genre_btn.setEnabled(True)
            self._reload()
            self.genre_info.setText(msg)

        self.state.update_genres(done)
