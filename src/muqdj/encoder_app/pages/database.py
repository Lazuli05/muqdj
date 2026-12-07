from __future__ import annotations

import csv
import datetime as dt
import os
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.db import Database, HealthReport
from ...core.labels import GENRES
from .. import theme
from ..state import AppState
from ..widgets import Card, EmptyState, Pill, StatTile, button, label, page_header, reveal_in_explorer

READABLE = {
    "format": "Format",
    "format_version": "Format version",
    "model": "Model",
    "embedding_dim": "Dimensions",
    "embedding_dtype": "Stored as",
    "byte_order": "Byte order",
    "normalized": "Normalised",
    "similarity": "Similarity",
    "sample_rate": "Sample rate",
    "clip_seconds": "Clip length (s)",
    "max_clips": "Max clips per track",
    "max_minutes": "Analysed minutes",
    "store_segments": "Per-clip vectors",
    "created_at": "Created",
}


def _db_disk_size(db_path: Path) -> int:
    return sum(p.stat().st_size for p in db_path.parent.glob(db_path.name + "*") if p.is_file())


class DatabasePage(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        inner = QWidget()
        inner.setObjectName("Root")
        scroll.setWidget(inner)

        root = QVBoxLayout(inner)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(16)
        root.addWidget(
            page_header(
                "Database",
                "Inspect metadata, relink moved library folders, retry failed files, and run safe async maintenance.",
            )
        )

        self.stack = QStackedWidget()
        self.stack.addWidget(EmptyState("database", "No database open", "Create or open one on the Encode page."))

        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(16)

        # Stats tile strip
        stats = Card()
        sl = QHBoxLayout()
        self.tiles = {
            k: StatTile(t)
            for k, t in [
                ("tracks", "Tracks"),
                ("hours", "Hours"),
                ("segments", "Clip vectors"),
                ("failures", "Failed files"),
                ("size", "File size"),
            ]
        }
        for t in self.tiles.values():
            sl.addWidget(t)
        stats.body.addLayout(sl)
        bl.addWidget(stats)

        # Format + Library Roots side by side
        mid = QHBoxLayout()
        mid.setSpacing(16)

        self.meta_card = Card("Format", "Stored in the meta table; readers should check these before using vectors.")
        self.meta_grid = QGridLayout()
        self.meta_grid.setHorizontalSpacing(24)
        self.meta_grid.setVerticalSpacing(6)
        self.meta_card.body.addLayout(self.meta_grid)
        self.meta_card.body.addStretch(1)
        mid.addWidget(self.meta_card, 1)

        roots_card = Card(
            "Library roots",
            "Tracked root folders in this database. Use Relink if you moved a music folder or changed drive letters.",
        )
        self.roots_list = QListWidget()
        self.roots_list.setMinimumHeight(110)
        self.roots_list.setMaximumHeight(190)
        self.roots_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.roots_list.customContextMenuRequested.connect(self._on_root_context)
        self.roots_list.itemDoubleClicked.connect(lambda _item: self._relink_selected_root())
        roots_card.body.addWidget(self.roots_list, 1)

        root_btns = QHBoxLayout()
        root_btns.setSpacing(8)
        self.relink_btn = button("Relink moved folder…", "link", "CompactBtn")
        self.relink_btn.clicked.connect(self._relink_selected_root)
        root_btns.addWidget(self.relink_btn)
        root_btns.addStretch(1)
        roots_card.body.addLayout(root_btns)
        mid.addWidget(roots_card, 1)
        bl.addLayout(mid)

        # Failed files card with retry/clear/export & context menu
        fail_card = Card(
            "Failed files",
            "Files that could not be decoded during encoding. Right-click any entry to copy error, reveal, retry, or dismiss.",
        )
        self.failures = QListWidget()
        self.failures.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.failures.setMinimumHeight(110)
        self.failures.setMaximumHeight(210)
        self.failures.setContextMenuPolicy(Qt.CustomContextMenu)
        self.failures.customContextMenuRequested.connect(self._on_failure_context)
        fail_card.body.addWidget(self.failures, 1)

        fail_btns = QHBoxLayout()
        fail_btns.setSpacing(8)
        self.retry_sel_btn = button("Retry selected", "refresh", "CompactBtn")
        self.retry_all_btn = button("Retry all failed", "refresh", "CompactBtn")
        self.clear_fail_btn = button("Clear failures", "trash", "CompactBtn")
        self.export_fail_btn = button("Export CSV…", "download", "CompactBtn")
        self.retry_sel_btn.clicked.connect(self._retry_selected_failures)
        self.retry_all_btn.clicked.connect(self._retry_all_failures)
        self.clear_fail_btn.clicked.connect(self._clear_all_failures)
        self.export_fail_btn.clicked.connect(self._export_failures_csv)
        for b in (self.retry_sel_btn, self.retry_all_btn, self.clear_fail_btn, self.export_fail_btn):
            fail_btns.addWidget(b)
        fail_btns.addStretch(1)
        fail_card.body.addLayout(fail_btns)
        bl.addWidget(fail_card)

        # Genres card
        genres = Card(
            "Genres",
            f"MuQ-MuLan's text tower scores every song against {len(GENRES)} zero-shot genre descriptions. "
            "Updating genres refreshes Library and Player genre assignments without re-encoding audio.",
        )
        gl = QHBoxLayout()
        self.genre_info = label("", "Muted", wrap=True)
        gl.addWidget(self.genre_info, 1)
        self.genre_btn = button("Update genres", "tag", "Primary")
        self.genre_btn.setToolTip("Loads the model and stores genre label vectors in this file.")
        self.genre_btn.clicked.connect(self._genres)
        gl.addWidget(self.genre_btn)
        genres.body.addLayout(gl)
        bl.addWidget(genres)

        # Maintenance & Health card
        maint = Card(
            "Maintenance & Health",
            "All operations run asynchronously off the UI thread. Remove Missing skips unmounted drives automatically.",
        )
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.prune_btn = button("Remove missing…", "trash")
        self.prune_btn.setToolTip("Preview and remove tracks whose files no longer exist (preserves unmounted drives).")
        self.compact_btn = button("Compact (VACUUM)", "refresh")
        self.compact_btn.setToolTip("Truncate WAL and reclaim unused SQLite pages.")
        self.health_btn = button("Health check", "shield")
        self.health_btn.setToolTip("Run SQLite quick_check plus embedding, NaN, segment, and library root checks.")
        self.backup_btn = button("Backup database…", "save")
        self.backup_btn.setToolTip("Create a WAL-safe online snapshot of this database.")
        self.reveal_btn = button("Show in folder", "folder")

        self.prune_btn.clicked.connect(self._prune)
        self.compact_btn.clicked.connect(self._compact)
        self.health_btn.clicked.connect(self._health_check)
        self.backup_btn.clicked.connect(self._backup)
        self.reveal_btn.clicked.connect(self._reveal_db)

        for b in (self.prune_btn, self.compact_btn, self.health_btn, self.backup_btn, self.reveal_btn):
            actions.addWidget(b)
        actions.addStretch(1)
        maint.body.addLayout(actions)

        health_row = QHBoxLayout()
        health_row.setSpacing(10)
        self.health_pill = Pill("NOT CHECKED")
        self.health_summary = label("Run Health check to verify SQLite integrity and embedding vectors.", "Faint", wrap=True)
        health_row.addWidget(self.health_pill, 0, Qt.AlignTop)
        health_row.addWidget(self.health_summary, 1)
        maint.body.addLayout(health_row)
        bl.addWidget(maint)

        bl.addStretch(1)
        self.stack.addWidget(body)
        root.addWidget(self.stack, 1)

        self._mutating_buttons = [
            self.relink_btn,
            self.retry_sel_btn,
            self.retry_all_btn,
            self.clear_fail_btn,
            self.genre_btn,
            self.prune_btn,
            self.compact_btn,
            self.health_btn,
            self.backup_btn,
        ]

        state.data_changed.connect(self._reload)
        state.db_changed.connect(self._on_db_changed)
        state.busy_changed.connect(self._update_enabled)
        self._on_db_changed()

    def _on_db_changed(self):
        self.health_pill.set_tone("muted", "NOT CHECKED")
        self.health_summary.setText("Run Health check to verify SQLite integrity and embedding vectors.")
        self._reload()

    def _reload(self):
        db = self.state.db
        if db is None:
            self.stack.setCurrentIndex(0)
            self._update_enabled()
            return
        self.stack.setCurrentIndex(1)

        st = db.stats()
        for k in ("tracks", "segments", "failures"):
            self.tiles[k].set(f"{st[k]:,}")
        self.tiles["hours"].set(f"{st['hours']:.1f}")
        size = _db_disk_size(db.path)
        self.tiles["size"].set(f"{size / 1e6:.1f} MB")

        # Meta table
        while self.meta_grid.count():
            w = self.meta_grid.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        meta = db.all_meta()
        keys = [k for k in READABLE if k in meta] + sorted(k for k in meta if k not in READABLE)
        for i, k in enumerate(keys):
            v = meta[k]
            if k == "created_at":
                try:
                    v = dt.datetime.fromtimestamp(float(v)).strftime("%Y-%m-%d %H:%M")
                except Exception:
                    pass
            if k == "max_clips" and v == "0":
                v = "all (whole track)"
            if k == "max_minutes" and v in ("0", "0.0"):
                v = "full track"
            if k == "store_segments":
                v = "yes" if v == "1" else "no"
            key_lbl = label(READABLE.get(k, k), "Muted")
            val_lbl = label(str(v))
            val_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.meta_grid.addWidget(key_lbl, i, 0)
            self.meta_grid.addWidget(val_lbl, i, 1)

        # Library roots
        self.roots_list.clear()
        for r in db.library_roots():
            exists = os.path.isdir(r)
            item = QListWidgetItem(r if exists else f"{r}   [missing / unmounted]")
            item.setData(Qt.UserRole, r)
            if not exists:
                item.setForeground(QColor(theme.WARN))
                item.setIcon(theme.icon("warning", theme.WARN, 14))
                item.setToolTip("Folder is currently unreachable. Select and click Relink if moved.")
            else:
                item.setIcon(theme.icon("folder", theme.ACCENT_2, 14))
                item.setToolTip(r)
            self.roots_list.addItem(item)

        # Genres summary
        names = db.labels("genre")[0]
        if names:
            preview = ", ".join(names[:12]) + ("…" if len(names) > 12 else "")
            self.genre_info.setText(f"{len(names)} genres stored: {preview}")
        else:
            self.genre_info.setText(
                "No genres stored yet. The player needs them for genre playlists and map colouring."
            )

        # Failures list
        self.failures.clear()
        for path, err in db.failures():
            item = QListWidgetItem(f"{path}\n    {err}")
            item.setData(Qt.UserRole, (path, err))
            item.setToolTip(f"{path}\n{err}")
            self.failures.addItem(item)

        self._update_enabled()

    def _update_enabled(self):
        has = self.state.db is not None
        busy = self.state.is_busy
        for b in self._mutating_buttons:
            b.setEnabled(has and not busy)
        has_roots = has and self.roots_list.count() > 0
        has_fails = has and self.failures.count() > 0
        self.relink_btn.setEnabled(has_roots and not busy)
        self.retry_sel_btn.setEnabled(has_fails and not busy)
        self.retry_all_btn.setEnabled(has_fails and not busy)
        self.clear_fail_btn.setEnabled(has_fails and not busy)
        self.export_fail_btn.setEnabled(has_fails)
        self.reveal_btn.setEnabled(has)

    # ── Library roots & relink ────────────────────────────────────────────────

    def _relink_selected_root(self, explicit_root: str | None = None):
        if self.state.db is None or self.state.is_busy:
            return
        old_root = explicit_root
        if old_root is None:
            item = self.roots_list.currentItem()
            if item is None and self.roots_list.count() == 1:
                item = self.roots_list.item(0)
            if item is None:
                self.state.toast.emit("Select a library root folder to relink.")
                return
            old_root = str(item.data(Qt.UserRole))

        start_dir = old_root if os.path.isdir(old_root) else str(Path.home())
        new_root = QFileDialog.getExistingDirectory(self, f"Select new location for {old_root}", start_dir)
        if not new_root:
            return

        def work(db: Database) -> int:
            return db.relink_library(old_root, new_root)

        def done(ok: bool, payload):
            if ok:
                self.state.toast.emit(f"Relinked {payload:,} track(s) to {Path(new_root).name}")
            else:
                self.state.toast.emit(f"Relink failed: {payload}")

        self.state.run_maintenance("relink", work, done, reload_after=True)

    def _on_root_context(self, pos: QPoint):
        item = self.roots_list.itemAt(pos)
        if item is None:
            return
        root_path = str(item.data(Qt.UserRole))
        menu = QMenu(self)
        act_relink = menu.addAction(theme.icon("link", theme.TEXT, 14), "Relink Moved Folder…")
        act_relink.setEnabled(not self.state.is_busy)
        act_open = menu.addAction(theme.icon("folder", theme.TEXT, 14), "Open Folder")
        act_copy = menu.addAction(theme.icon("copy", theme.TEXT, 14), "Copy Path")
        chosen = menu.exec(self.roots_list.viewport().mapToGlobal(pos))
        if chosen == act_relink:
            self._relink_selected_root(root_path)
        elif chosen == act_open:
            reveal_in_explorer(root_path)
        elif chosen == act_copy:
            QGuiApplication.clipboard().setText(root_path)
            self.state.toast.emit("Folder path copied")

    # ── Failures handling ─────────────────────────────────────────────────────

    def _all_failure_pairs(self) -> list[tuple[str, str]]:
        out = []
        for i in range(self.failures.count()):
            data = self.failures.item(i).data(Qt.UserRole)
            if data:
                out.append(data)
        return out

    def _retry_selected_failures(self):
        if self.state.db is None or self.state.is_busy:
            return
        items = self.failures.selectedItems()
        if not items:
            self.state.toast.emit("Select one or more failed files to retry.")
            return
        paths = [item.data(Qt.UserRole)[0] for item in items if item.data(Qt.UserRole)]
        if paths:
            self.state.retry_requested.emit(paths)

    def _retry_all_failures(self):
        if self.state.db is None or self.state.is_busy:
            return
        paths = [p for p, _ in self._all_failure_pairs()]
        if paths:
            self.state.retry_requested.emit(paths)

    def _clear_all_failures(self):
        if self.state.db is None or self.state.is_busy:
            return
        count = self.failures.count()
        if count == 0:
            return
        reply = QMessageBox.question(
            self,
            "Clear failures",
            f"Clear all {count:,} failure records from the database?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        def work(db: Database) -> int:
            return db.clear_failures()

        def done(ok: bool, payload):
            if ok:
                self.state.toast.emit(f"Cleared {payload:,} failure record(s)")
            else:
                self.state.toast.emit(f"Could not clear failures: {payload}")

        self.state.run_maintenance("clear_failures", work, done, reload_after=True)

    def _dismiss_failures(self, paths: list[str]):
        if self.state.db is None or self.state.is_busy or not paths:
            return

        def work(db: Database) -> int:
            return db.clear_failures(paths)

        def done(ok: bool, payload):
            if ok:
                self.state.toast.emit(f"Dismissed {payload:,} failure record(s)")
            else:
                self.state.toast.emit(f"Could not dismiss failure: {payload}")

        self.state.run_maintenance("clear_failures", work, done, reload_after=True)

    def _on_failure_context(self, pos: QPoint):
        item = self.failures.itemAt(pos)
        if item is None:
            return
        data = item.data(Qt.UserRole)
        if not data:
            return
        path, err = data
        menu = QMenu(self)
        act_retry = menu.addAction(theme.icon("refresh", theme.TEXT, 14), "Retry This Track")
        act_retry.setEnabled(not self.state.is_busy)
        act_reveal = menu.addAction(theme.icon("folder", theme.TEXT, 14), "Reveal File")
        act_copy = menu.addAction(theme.icon("copy", theme.TEXT, 14), "Copy Error")
        menu.addSeparator()
        act_dismiss = menu.addAction(theme.icon("trash", theme.DANGER, 14), "Dismiss Failure")
        act_dismiss.setEnabled(not self.state.is_busy)

        chosen = menu.exec(self.failures.viewport().mapToGlobal(pos))
        if chosen == act_retry:
            self.state.retry_requested.emit([path])
        elif chosen == act_reveal:
            reveal_in_explorer(path)
        elif chosen == act_copy:
            QGuiApplication.clipboard().setText(f"{path}\n{err}")
            self.state.toast.emit("Error copied to clipboard")
        elif chosen == act_dismiss:
            self._dismiss_failures([path])

    def _export_failures_csv(self):
        pairs = self._all_failure_pairs()
        if not pairs:
            self.state.toast.emit("No failures to export.")
            return
        stem = self.state.db.path.stem if self.state.db else "database"
        dest, _ = QFileDialog.getSaveFileName(
            self, "Export failures to CSV", str(Path.home() / f"{stem}_failures.csv"), "CSV files (*.csv)"
        )
        if not dest:
            return
        try:
            with open(dest, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["Path", "Error"])
                w.writerows(pairs)
            self.state.toast.emit(f"Exported {len(pairs):,} failures to {Path(dest).name}")
        except OSError as e:
            self.state.toast.emit(f"Could not export CSV: {e}")

    # ── Async Maintenance Actions ─────────────────────────────────────────────

    def _genres(self):
        if self.state.db is None or self.state.is_busy:
            return
        self.genre_info.setText("Loading the model and embedding genre descriptions…")
        self.state.update_genres(lambda msg: self.genre_info.setText(msg))

    def _prune(self):
        if self.state.db is None or self.state.is_busy:
            return
        self.state.toast.emit("Scanning for missing files…")

        def dry_run(db: Database) -> int:
            return db.remove_missing(dry_run=True, skip_unmounted=True)

        def after_dry(ok: bool, count):
            if not ok:
                self.state.toast.emit(f"Could not check missing files: {count}")
                return
            if count == 0:
                self.state.toast.emit("No missing tracks found (unmounted drives skipped).")
                return
            reply = QMessageBox.question(
                self,
                "Remove missing tracks",
                f"Found {count:,} track(s) whose audio files no longer exist on disk.\n\n"
                "Tracks belonging to currently unmounted drives or offline folders are preserved automatically.\n\n"
                "Remove these missing tracks from the database?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes or self.state.db is None:
                return

            def do_remove(db: Database) -> int:
                return db.remove_missing(dry_run=False, skip_unmounted=True)

            def after_remove(ok2: bool, removed):
                if ok2:
                    self.state.toast.emit(f"Removed {removed:,} missing track(s)")
                else:
                    self.state.toast.emit(f"Remove missing failed: {removed}")

            self.state.run_maintenance("prune", do_remove, after_remove, reload_after=True)

        self.state.run_maintenance("prune_scan", dry_run, after_dry, reload_after=False)

    def _compact(self):
        if self.state.db is None or self.state.is_busy:
            return
        db_path = self.state.db.path
        before = _db_disk_size(db_path)
        self.state.toast.emit("Compacting database (VACUUM)…")

        def work(db: Database) -> tuple[int, int]:
            db.vacuum()
            after = _db_disk_size(db.path)
            return before, after

        def done(ok: bool, payload):
            if ok:
                b, a = payload
                reclaimed = max(0, b - a) / 1e6
                self._reload()
                if reclaimed >= 0.05:
                    self.state.toast.emit(f"Compacted database · reclaimed {reclaimed:.1f} MB ({a / 1e6:.1f} MB)")
                else:
                    self.state.toast.emit(f"Database compacted ({a / 1e6:.1f} MB)")
            else:
                self.state.toast.emit(f"Compact failed: {payload}")

        self.state.run_maintenance("vacuum", work, done, reload_after=False)

    def _health_check(self):
        if self.state.db is None or self.state.is_busy:
            return
        self.health_pill.set_tone("busy", "CHECKING…")
        self.health_summary.setText("Running SQLite quick_check and verifying all stored vectors…")

        def work(db: Database) -> HealthReport:
            return db.health_check()

        def done(ok: bool, payload):
            if not ok:
                self.health_pill.set_tone("bad", "ERROR")
                self.health_summary.setText(f"Health check failed: {payload}")
                self.state.toast.emit(f"Health check failed: {payload}")
                return
            rep: HealthReport = payload
            if rep.ok and not rep.notes:
                self.health_pill.set_tone("ok", "HEALTHY")
                self.health_summary.setText(
                    f"Integrity: {rep.integrity} · {rep.tracks:,} tracks verified · 0 corrupt · 0 NaN · 0 orphaned segments."
                )
                self.state.toast.emit(f"Database healthy ({rep.tracks:,} tracks verified)")
            elif rep.ok:
                self.health_pill.set_tone("busy", "WARNINGS")
                self.health_summary.setText(
                    f"Integrity: {rep.integrity} · {rep.tracks:,} tracks OK · " + " ".join(rep.notes)
                )
                self.state.toast.emit("Health check passed with warnings")
            else:
                self.health_pill.set_tone("bad", "ISSUES FOUND")
                self.health_summary.setText(
                    f"Integrity: {rep.integrity} · corrupt: {rep.corrupt_embeddings}, NaN: {rep.nan_embeddings}, "
                    f"orphaned segments: {rep.orphaned_segments}. " + " ".join(rep.notes)
                )
                self.state.toast.emit("Database health check found issues")

        self.state.run_maintenance("health_check", work, done, reload_after=False)

    def _backup(self):
        if self.state.db is None or self.state.is_busy:
            return
        stamp = dt.datetime.now().strftime("%Y%m%d")
        default = self.state.db.path.parent / f"{self.state.db.path.stem}_backup_{stamp}.db"
        dest, _ = QFileDialog.getSaveFileName(
            self, "Backup database", str(default), "Embedding database (*.db)"
        )
        if not dest:
            return
        if not dest.lower().endswith(".db"):
            dest += ".db"
        self.state.toast.emit(f"Backing up to {Path(dest).name}…")

        def work(db: Database) -> Path:
            return db.backup_to(dest)

        def done(ok: bool, payload):
            if ok:
                self.state.toast.emit(f"Backup saved to {Path(payload).name}")
            else:
                self.state.toast.emit(f"Backup failed: {payload}")

        self.state.run_maintenance("backup", work, done, reload_after=False)

    def _reveal_db(self):
        if self.state.db is not None:
            reveal_in_explorer(str(self.state.db.path))
