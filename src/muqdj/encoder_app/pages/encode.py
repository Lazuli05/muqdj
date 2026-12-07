from __future__ import annotations

import datetime as dt
import os
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...core import audio
from ...core.config import EncodeSettings, LockedSettings, RuntimeSettings, norm_path
from ...core.model import vram_stats
from .. import theme
from ..state import AppState
from ..widgets import Card, Pill, Segmented, StatTile, button, fmt_time, label, page_header


class FolderListWidget(QListWidget):
    """Folder list with drag-and-drop directory support, multi-select, and Delete key."""

    folders_dropped = Signal(list)
    db_dropped = Signal(str)
    delete_pressed = Signal()

    def __init__(self):
        super().__init__()
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setAcceptDrops(True)
        self.setMinimumHeight(80)
        self.setMaximumHeight(120)

    def _set_drop_active(self, active: bool):
        if self.property("dropActive") != active:
            self.setProperty("dropActive", active)
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()

    def _extract_drops(self, mime) -> tuple[list[str], str | None]:
        dirs: list[str] = []
        db_file: str | None = None
        if mime.hasUrls():
            for url in mime.urls():
                if not url.isLocalFile():
                    continue
                p = url.toLocalFile()
                if os.path.isdir(p):
                    dirs.append(os.path.abspath(p))
                elif os.path.isfile(p) and p.lower().endswith(".db") and db_file is None:
                    db_file = os.path.abspath(p)
        return dirs, db_file

    def dragEnterEvent(self, e):
        dirs, db_file = self._extract_drops(e.mimeData())
        if dirs or db_file:
            e.acceptProposedAction()
            self._set_drop_active(True)
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        dirs, db_file = self._extract_drops(e.mimeData())
        if dirs or db_file:
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self._set_drop_active(False)
        super().dragLeaveEvent(e)

    def dropEvent(self, e):
        self._set_drop_active(False)
        dirs, db_file = self._extract_drops(e.mimeData())
        if dirs:
            self.folders_dropped.emit(dirs)
            e.acceptProposedAction()
        elif db_file:
            self.db_dropped.emit(db_file)
            e.acceptProposedAction()
        else:
            e.ignore()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.isEnabled():
            self.delete_pressed.emit()
            return
        super().keyPressEvent(e)


def _classify_log(line: str) -> str:
    low = line.lower()
    if any(k in low for k in ("failed", "traceback", "error:", "exception", "permissionerror")):
        return "error"
    if any(k in low for k in ("warn", "missing", "backing off", "non-finite")):
        return "warn"
    return "info"


class EncodePage(QWidget):
    _scan_ready = Signal(int, str, str)  # req_id, tone, text

    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self._scan_id = 0
        self._log_entries: list[tuple[str, str, str]] = []  # (ts, level, text)
        self._log_level_filter = 0  # 0=All, 1=Warn, 2=Error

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
        root.setSpacing(18)
        root.addWidget(
            page_header(
                "Encode",
                "Turn music folders into a searchable embedding database with MuQ-MuLan. Drop folders or a .db file anywhere.",
            )
        )

        top = QHBoxLayout()
        top.setSpacing(18)
        top.addWidget(self._db_card(), 1)
        top.addWidget(self._folders_card(), 1)
        root.addLayout(top)
        root.addWidget(self._settings_card())
        root.addWidget(self._run_card())
        root.addStretch(1)

        self._load_settings(state.encode_settings())
        self._populate_folders(state.folders())

        self._scan_ready.connect(self._on_scan_ready)
        state.db_changed.connect(self._db_changed)
        state.progress.connect(self._progress)
        state.job_running.connect(self._running)
        state.busy_changed.connect(self._busy_changed)
        state.models.status.connect(self._model_status)

        self._vram_timer = QTimer(self)
        self._vram_timer.timeout.connect(self._poll_vram)
        self._vram_timer.start(2000)

        self._db_changed()
        self._model_status(state.models.state, state.models.detail)
        self._poll_vram()

    # ── Cards ─────────────────────────────────────────────────────────────────

    def _db_card(self):
        c = Card("Database", "A single SQLite file. Re-running skips tracks that are already encoded.")
        self.db_label = label("No database open", "Big")
        self.db_path = label("", "Faint", wrap=True)
        self.db_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        c.body.addWidget(self.db_label)
        c.body.addWidget(self.db_path)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.new_btn = button("New…", "new")
        self.open_btn = button("Open…", "file")
        self.recent_btn = button("Recent", "clock")
        self.recent_menu = QMenu(self)
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        self.recent_btn.setMenu(self.recent_menu)

        self.new_btn.clicked.connect(self._new_db)
        self.open_btn.clicked.connect(self._open_db)
        row.addWidget(self.new_btn)
        row.addWidget(self.open_btn)
        row.addWidget(self.recent_btn)
        row.addStretch(1)
        c.body.addLayout(row)
        c.body.addStretch(1)
        return c

    def _folders_card(self):
        c = Card("Music folders", "Scanned recursively for audio files. Drag & drop folders here; press Delete to remove.")
        self.folders = FolderListWidget()
        self.folders.folders_dropped.connect(self._add_folders)
        self.folders.db_dropped.connect(self._open_db_path)
        self.folders.delete_pressed.connect(self._remove_selected_folders)
        c.body.addWidget(self.folders, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.add_folder_btn = button("Add folder", "plus")
        self.rem_folder_btn = button("Remove", "minus")
        self.scan_btn = button("Scan preview", "scan")
        self.scan_btn.setToolTip("Count audio files and see how many new tracks would be encoded.")
        self.add_folder_btn.clicked.connect(self._add_folder_dialog)
        self.rem_folder_btn.clicked.connect(self._remove_selected_folders)
        self.scan_btn.clicked.connect(self._scan_preview)
        row.addWidget(self.add_folder_btn)
        row.addWidget(self.rem_folder_btn)
        row.addWidget(self.scan_btn)
        row.addStretch(1)
        c.body.addLayout(row)

        self.scan_pill = Pill("")
        self.scan_pill.hide()
        c.body.addWidget(self.scan_pill, 0, Qt.AlignLeft)
        return c

    def _settings_card(self):
        c = Card("Encoding settings")
        grid = QHBoxLayout()
        grid.setSpacing(36)

        left = QVBoxLayout()
        head = QHBoxLayout()
        head.addWidget(label("EMBEDDING", "StatLabel"))
        self.lock_pill = Pill()
        head.addWidget(self.lock_pill)
        head.addStretch(1)
        left.addLayout(head)

        lf = QFormLayout()
        lf.setLabelAlignment(Qt.AlignLeft)
        lf.setHorizontalSpacing(18)
        lf.setVerticalSpacing(10)
        self.model_id = QComboBox()
        self.model_id.setEditable(True)
        self.model_id.addItems(["OpenMuQ/MuQ-MuLan-large"])
        self.clip = QDoubleSpinBox(minimum=2, maximum=30, singleStep=1, suffix=" s", decimals=1)
        self.max_clips = QSpinBox(minimum=0, maximum=500, specialValueText="All (whole track)")
        self.max_minutes = QDoubleSpinBox(
            minimum=0, maximum=600, singleStep=5, suffix=" min", decimals=0, specialValueText="Full track"
        )
        self.max_minutes.setToolTip("Maximum minutes decoded per track. Set to 0 for the full track.")
        self.dtype = QComboBox()
        self.dtype.addItem("float16 · half the size", "float16")
        self.dtype.addItem("float32 · exact", "float32")
        self.segments = QCheckBox("Store per-clip vectors")
        self.segments.setToolTip(
            "Keeps one vector per clip as well as the track average. Needed for intro/outro transition matching."
        )
        lf.addRow("Model", self.model_id)
        lf.addRow("Clip length", self.clip)
        lf.addRow("Clips per track", self.max_clips)
        lf.addRow("Analyse at most", self.max_minutes)
        lf.addRow("Storage", self.dtype)
        lf.addRow("", self.segments)
        left.addLayout(lf)
        self.locked_widgets = [self.model_id, self.clip, self.max_clips, self.max_minutes, self.dtype, self.segments]

        right = QVBoxLayout()
        rhead = QHBoxLayout()
        rhead.addWidget(label("PERFORMANCE & GPU", "StatLabel"))
        self.device_pill = Pill("IDLE")
        rhead.addWidget(self.device_pill)
        rhead.addStretch(1)
        right.addLayout(rhead)

        rf = QFormLayout()
        rf.setHorizontalSpacing(18)
        rf.setVerticalSpacing(10)
        self.device = QComboBox()
        self.device.addItem("Auto", "auto")
        self._fill_devices()
        self.precision = QComboBox()
        self.precision.addItem("bfloat16 · ~2× faster", "bf16")
        self.precision.addItem("float32 · exact", "fp32")
        self.precision.setToolTip(
            "bfloat16 vectors are within 0.996 cosine of float32 ones. Falls back to float32 on CPUs and older GPUs."
        )
        self.batch = QSpinBox(minimum=1, maximum=256)
        self.workers = QSpinBox(minimum=1, maximum=32)
        rf.addRow("Device", self.device)
        rf.addRow("Precision", self.precision)
        rf.addRow("Clips per batch", self.batch)
        rf.addRow("Decode threads", self.workers)
        right.addLayout(rf)
        self.runtime_widgets = [self.device, self.precision, self.batch, self.workers]

        # Live VRAM meter + Unload Model control
        vram_row = QHBoxLayout()
        vram_row.setSpacing(10)
        self.vram_pill = Pill("VRAM · —")
        self.vram_bar = QProgressBar()
        self.vram_bar.setFixedHeight(7)
        self.vram_bar.setRange(0, 100)
        self.vram_bar.setValue(0)
        self.unload_btn = button("Unload model", "power", "CompactBtn")
        self.unload_btn.setToolTip("Release the loaded MuQ-MuLan model from GPU VRAM / RAM.")
        self.unload_btn.clicked.connect(self.state.unload_model)
        vram_row.addWidget(self.vram_pill)
        vram_row.addWidget(self.vram_bar, 1)
        vram_row.addWidget(self.unload_btn)
        right.addLayout(vram_row)

        right.addWidget(
            label(
                "CUDA OOM automatically backs off batch size. Performance settings can change between runs; "
                "embedding settings lock once the database contains tracks.",
                "CardHint",
                wrap=True,
            )
        )
        right.addStretch(1)

        grid.addLayout(left, 1)
        grid.addLayout(right, 1)
        c.body.addLayout(grid)
        return c

    def _fill_devices(self):
        try:
            import torch

            for i in range(torch.cuda.device_count()):
                self.device.addItem(f"GPU · {torch.cuda.get_device_name(i)}", f"cuda:{i}")
        except Exception:
            pass
        self.device.addItem("CPU", "cpu")

    def _run_card(self):
        c = Card()
        head = QHBoxLayout()
        self.stage = label("Ready", "Big")
        head.addWidget(self.stage)
        head.addStretch(1)
        self.start_btn = button("Start encoding", "play", "Primary")
        self.pause_btn = button("Pause", "pause")
        self.pause_btn.setCheckable(True)
        self.stop_btn = button("Stop", "stop", "Danger", theme.DANGER)
        self.start_btn.clicked.connect(self._start)
        self.pause_btn.toggled.connect(self._pause)
        self.stop_btn.clicked.connect(self._stop)
        for b in (self.pause_btn, self.stop_btn, self.start_btn):
            head.addWidget(b)
        c.body.addLayout(head)

        self.current = label("", "Faint")
        c.body.addWidget(self.current)

        self.bar = QProgressBar()
        self.bar.setFixedHeight(8)
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        c.body.addWidget(self.bar)

        stats = QGridLayout()
        self.s_done = StatTile("Encoded")
        self.s_skip = StatTile("Already in DB")
        self.s_fail = StatTile("Failed")
        self.s_speed = StatTile("Clips / sec")
        self.s_rt = StatTile("× realtime")
        self.s_eta = StatTile("Time left")
        for i, t in enumerate((self.s_done, self.s_skip, self.s_fail, self.s_speed, self.s_rt, self.s_eta)):
            stats.addWidget(t, 0, i)
        c.body.addLayout(stats)

        # Upgraded log viewer toolbar
        log_bar = QHBoxLayout()
        log_bar.setSpacing(8)
        log_bar.addWidget(label("ACTIVITY LOG", "StatLabel"))
        self.log_level = Segmented(["All", "Warn", "Error"])
        self.log_level.changed.connect(self._set_log_level)
        log_bar.addWidget(self.log_level)

        self.log_search = QLineEdit()
        self.log_search.setPlaceholderText("Filter log…")
        self.log_search.setClearButtonEnabled(True)
        self.log_search.setMaximumWidth(210)
        self.log_search.textChanged.connect(self._render_log)
        log_bar.addWidget(self.log_search)

        self.autoscroll = QCheckBox("Auto-scroll")
        self.autoscroll.setChecked(True)
        log_bar.addWidget(self.autoscroll)
        log_bar.addStretch(1)

        copy_btn = button("Copy", "copy", "CompactBtn")
        save_btn = button("Save…", "save", "CompactBtn")
        clear_btn = button("Clear", "trash", "CompactBtn")
        copy_btn.clicked.connect(self._copy_log)
        save_btn.clicked.connect(self._save_log)
        clear_btn.clicked.connect(self._clear_log)
        for b in (copy_btn, save_btn, clear_btn):
            log_bar.addWidget(b)
        c.body.addLayout(log_bar)

        self.log = QPlainTextEdit()
        self.log.setObjectName("Log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.log.setMinimumHeight(160)
        c.body.addWidget(self.log)

        self._running(False)
        return c

    # ── Settings & DB state ───────────────────────────────────────────────────

    def _load_settings(self, s: EncodeSettings):
        self.model_id.setCurrentText(s.locked.model_id)
        self.clip.setValue(s.locked.clip_seconds)
        self.max_clips.setValue(s.locked.max_clips)
        self.max_minutes.setValue(s.locked.max_minutes)
        self.dtype.setCurrentIndex(max(0, self.dtype.findData(s.locked.storage_dtype)))
        self.segments.setChecked(s.locked.store_segments)
        self.device.setCurrentIndex(max(0, self.device.findData(s.runtime.device)))
        self.precision.setCurrentIndex(max(0, self.precision.findData(s.runtime.precision)))
        self.batch.setValue(s.runtime.batch_size)
        self.workers.setValue(s.runtime.decode_workers)
        self._extensions = s.runtime.extensions

    def settings(self) -> EncodeSettings:
        return EncodeSettings(
            LockedSettings(
                self.model_id.currentText().strip() or "OpenMuQ/MuQ-MuLan-large",
                self.clip.value(),
                self.max_clips.value(),
                self.max_minutes.value(),
                self.dtype.currentData(),
                self.segments.isChecked(),
            ),
            RuntimeSettings(
                self.device.currentData(),
                self.precision.currentData(),
                self.batch.value(),
                self.workers.value(),
                self._extensions,
            ),
        )

    def _db_changed(self):
        db = self.state.db
        has = db is not None
        self.db_label.setText(db.path.name if has else "No database open")
        self.db_path.setText(str(db.path.parent) if has else "Create a new .db file, open one, or drop a .db here.")
        locked = db.locked_settings() if has else None
        if locked:
            self._load_settings(EncodeSettings(locked, self.settings().runtime))
            self.lock_pill.set_tone("accent", "Locked by database")
            self.lock_pill.setToolTip(
                "These settings define what the stored vectors mean, so they must match for every track in this file."
            )
        else:
            self.lock_pill.set_tone("muted", "Editable")
            self.lock_pill.setToolTip("")
        self._populate_folders(self.state.folders())
        self.scan_pill.hide()
        self._update_enabled_states()

    def _update_enabled_states(self):
        busy = self.state.is_busy
        running = self.state.job is not None
        db = self.state.db
        has = db is not None
        locked = db.locked_settings() if has else None

        for w in self.locked_widgets:
            w.setEnabled(not busy and locked is None)
        for w in self.runtime_widgets:
            w.setEnabled(not busy)

        self.new_btn.setEnabled(not busy)
        self.open_btn.setEnabled(not busy)
        self.recent_btn.setEnabled(not busy)
        self.folders.setEnabled(not busy)
        self.add_folder_btn.setEnabled(not busy)
        self.rem_folder_btn.setEnabled(not busy)
        self.scan_btn.setEnabled(not busy and self.folders.count() > 0)

        self.start_btn.setEnabled(has and not busy)
        self.pause_btn.setEnabled(running)
        self.stop_btn.setEnabled(running)
        self.unload_btn.setEnabled(not busy and self.state.models.is_loaded())

    def _busy_changed(self, _busy: bool):
        self._update_enabled_states()

    # ── Database actions ──────────────────────────────────────────────────────

    def _fill_recent_menu(self):
        self.recent_menu.clear()
        recents = self.state.recent_dbs()
        if not recents:
            act = self.recent_menu.addAction("No recent databases")
            act.setEnabled(False)
            return
        for p in recents:
            path = Path(p)
            exists = path.is_file()
            text = f"{path.name}   ({path.parent})" if exists else f"{path.name}   [missing]"
            act = self.recent_menu.addAction(text)
            act.setEnabled(exists)
            act.setToolTip(str(path))
            act.triggered.connect(lambda _=False, target=str(path): self._open_db_path(target))
        self.recent_menu.addSeparator()
        clr = self.recent_menu.addAction("Clear recent list")
        clr.triggered.connect(lambda: (self.state.clear_recent_dbs(), self.state.toast.emit("Cleared recent databases")))

    def _new_db(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "New embedding database", str(Path.home() / "music.db"), "Embedding database (*.db)"
        )
        if not path:
            return
        if not path.lower().endswith(".db"):
            path += ".db"
        try:
            self.state.new_db(path)
            self.state.toast.emit(f"Created {Path(path).name}")
        except PermissionError:
            msg = f"Cannot overwrite {Path(path).name} — it is open in another app (e.g. MuQ DJ Player)."
            self.state.toast.emit(msg)
            self._append_log(f"ERROR: {msg}")
            self.current.setText(msg)
            self.current.setStyleSheet(f"color: {theme.DANGER};")
        except Exception as e:
            msg = f"Could not create database: {e}"
            self.state.toast.emit(msg)
            self._append_log(f"ERROR: {msg}")

    def _open_db(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open embedding database", str(Path.home()), "Embedding database (*.db);;All files (*)"
        )
        if path:
            self._open_db_path(path)

    def _open_db_path(self, path: str):
        try:
            self.state.open_db(path)
            self.state.toast.emit(f"Opened {Path(path).name}")
        except Exception as e:
            self.state.toast.emit(f"Could not open {Path(path).name}: {e}")

    # ── Folder management & scan preview ──────────────────────────────────────

    def _make_folder_item(self, path: str) -> QListWidgetItem:
        abs_p = os.path.abspath(path)
        exists = os.path.isdir(abs_p)
        item = QListWidgetItem(abs_p if exists else f"{abs_p}   [missing]")
        item.setData(Qt.UserRole, abs_p)
        if not exists:
            item.setForeground(QColor(theme.WARN))
            item.setIcon(theme.icon("warning", theme.WARN, 14))
            item.setToolTip("Folder does not currently exist on disk (unmounted drive or moved folder).")
        else:
            item.setIcon(theme.icon("folder", theme.MUTED, 14))
            item.setToolTip(abs_p)
        return item

    def _populate_folders(self, folders: list[str]):
        self.folders.clear()
        seen: set[str] = set()
        for f in folders:
            if not f:
                continue
            key = norm_path(f)
            if key in seen:
                continue
            seen.add(key)
            self.folders.addItem(self._make_folder_item(f))
        self._update_enabled_states()

    def _folder_paths(self) -> list[str]:
        return [str(self.folders.item(i).data(Qt.UserRole)) for i in range(self.folders.count())]

    def _add_folders(self, paths: list[str]):
        if self.state.is_busy:
            return
        existing = {norm_path(p) for p in self._folder_paths()}
        added = 0
        for p in paths:
            if not p or not os.path.isdir(p):
                continue
            key = norm_path(p)
            if key not in existing:
                existing.add(key)
                self.folders.addItem(self._make_folder_item(p))
                added += 1
        if added:
            self._save_folders()
            self.scan_pill.hide()
            self.state.toast.emit(f"Added {added} folder{'s' if added != 1 else ''}")

    def _add_folder_dialog(self):
        path = QFileDialog.getExistingDirectory(self, "Add music folder", str(Path.home()))
        if path:
            self._add_folders([path])

    def _remove_selected_folders(self):
        if self.state.is_busy:
            return
        selected = self.folders.selectedItems()
        if not selected:
            return
        for item in selected:
            self.folders.takeItem(self.folders.row(item))
        self._save_folders()
        self.scan_pill.hide()

    def _save_folders(self):
        self.state.save_folders(self._folder_paths())
        self._update_enabled_states()

    def _scan_preview(self):
        roots = self._folder_paths()
        if not roots:
            self.state.toast.emit("Add at least one folder first.")
            return
        self._scan_id += 1
        req_id = self._scan_id
        exts = list(self._extensions)
        known = self.state.db.known_files_normalized() if self.state.db is not None else {}
        self.scan_pill.set_tone("busy", "Scanning folders…")
        self.scan_pill.show()

        def work():
            try:
                files = audio.scan(roots, exts)
                total = len(files)
                new_count = 0
                for _, p in files:
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    prev = known.get(norm_path(p))
                    if prev is None or prev[0] != st.st_size or abs(prev[1] - st.st_mtime) >= 1e-3:
                        new_count += 1
                skipped = max(0, total - new_count)
                if total == 0:
                    self._scan_ready.emit(req_id, "muted", "No supported audio files found")
                elif new_count == 0:
                    self._scan_ready.emit(req_id, "ok", f"{total:,} files · all up to date")
                else:
                    self._scan_ready.emit(
                        req_id, "accent", f"{total:,} audio files · {new_count:,} to encode ({skipped:,} already in DB)"
                    )
            except Exception as e:
                self._scan_ready.emit(req_id, "bad", f"Scan failed: {e}")

        threading.Thread(target=work, daemon=True).start()

    def _on_scan_ready(self, req_id: int, tone: str, text: str):
        if req_id != self._scan_id:
            return
        self.scan_pill.set_tone(tone, text)
        self.scan_pill.show()

    # ── Telemetry (model status + live VRAM) ──────────────────────────────────

    def _model_status(self, st: str, detail: str):
        tone = {"ready": "ok", "loading": "busy", "error": "bad"}.get(st, "muted")
        if st == "ready":
            badge = self.state.models.device_summary().upper() or "READY"
        elif st == "loading":
            badge = "LOADING…"
        elif st == "error":
            badge = "ERROR"
        else:
            badge = "UNLOADED"
        self.device_pill.set_tone(tone, badge)
        self.device_pill.setToolTip(detail or "Model loads automatically when encoding or searching.")
        self._update_enabled_states()
        self._poll_vram()

    def _poll_vram(self):
        if not self.isVisible():
            return
        stats = vram_stats()
        if stats is None:
            self.vram_pill.set_tone("muted", "CPU / NO CUDA")
            self.vram_bar.setRange(0, 100)
            self.vram_bar.setValue(0)
            self.vram_bar.setVisible(False)
            return
        used_b, total_b = stats
        used_gb = used_b / (1024**3)
        total_gb = total_b / (1024**3)
        pct = int(round(100.0 * used_b / max(1, total_b)))
        tone = "bad" if pct >= 90 else "busy" if pct >= 75 else "accent"
        self.vram_pill.set_tone(tone, f"VRAM {used_gb:.1f} / {total_gb:.1f} GB")
        self.vram_bar.setVisible(True)
        self.vram_bar.setRange(0, 100)
        self.vram_bar.setValue(max(0, min(100, pct)))

    # ── Encode job controls ───────────────────────────────────────────────────

    def _start(self):
        if self.state.db is None:
            self.state.toast.emit("Open or create a database first.")
            return
        folders = self._folder_paths()
        if not folders:
            self.state.toast.emit("Add at least one music folder first.")
            return
        try:
            s = self.settings()
        except ValueError as e:
            self.state.toast.emit(str(e))
            return
        self.state.save_encode_settings(s)
        self._clear_log()
        self._append_log(f"Starting encode on {self.state.db.path.name} ({len(folders)} folder(s))")
        self.state.start_job(folders, s)

    def start_retry(self, paths: list[str]):
        """Start a selective retry encode job for specific failed file paths."""
        if self.state.db is None:
            self.state.toast.emit("Open a database first.")
            return
        if self.state.is_busy:
            self.state.toast.emit(f"Busy: {self.state.busy_reason}.")
            return
        existing = [p for p in paths if os.path.isfile(p)]
        if not existing:
            self.state.toast.emit("None of the selected failed files exist on disk.")
            return
        try:
            s = self.settings()
        except ValueError as e:
            self.state.toast.emit(str(e))
            return
        self.state.save_encode_settings(s)
        self._append_log(f"Retrying {len(existing)} failed track(s)…")
        self.state.start_job(self._folder_paths(), s, target_paths=existing)

    def _pause(self, paused: bool):
        if self.state.job:
            self.state.job.pause(paused)
            self.pause_btn.setText("Resume" if paused else "Pause")
            self.pause_btn.setIcon(
                theme.icon("play" if paused else "pause", "#03202c" if paused else theme.TEXT, 16)
            )
            self.stage.setText("Paused" if paused else "Encoding")

    def _stop(self):
        if self.state.job:
            self.stage.setText("Stopping…")
            self.current.setText("Waiting for current clip batch to finish…")
            self.pause_btn.setEnabled(False)
            self.stop_btn.setEnabled(False)
            self.state.job.stop()

    def _reset_pause_btn(self):
        self.pause_btn.blockSignals(True)
        self.pause_btn.setChecked(False)
        self.pause_btn.setText("Pause")
        self.pause_btn.setIcon(theme.icon("pause", theme.TEXT, 16))
        self.pause_btn.blockSignals(False)

    def _running(self, running: bool):
        if not running:
            self._reset_pause_btn()
            if self.bar.maximum() == 0:
                self.bar.setRange(0, 1)
                self.bar.setValue(0)
            self._db_changed()
        else:
            self.stage.setText("Starting…")
            self.current.setStyleSheet("")
            self.bar.setRange(0, 0)  # Indeterminate until scan reports total
        self._update_enabled_states()

    def _progress(self, p):
        for line in p.log:
            self._append_log(line)

        titles = {
            "scanning": "Scanning…",
            "loading": "Loading model…",
            "encoding": "Encoding",
            "labeling": "Updating genre labels…",
            "finished": "Finished",
            "stopped": "Stopped",
            "error": "Error",
        }
        if (not self.pause_btn.isChecked() and self.stage.text() != "Stopping…") or p.stage in ("finished", "stopped", "error"):
            self.stage.setText(titles.get(p.stage, p.stage))

        if p.stage == "error":
            self.current.setText(p.message)
            self.current.setStyleSheet(f"color: {theme.DANGER};")
        else:
            self.current.setStyleSheet("")
            self.current.setText(p.current or p.message)

        if p.stage in ("scanning", "loading", "labeling"):
            self.bar.setRange(0, 0)
        else:
            total = max(1, p.total)
            self.bar.setRange(0, total)
            self.bar.setValue(min(total, p.done + p.failed))

        self.s_done.set(f"{p.done:,} / {p.total:,}")
        self.s_skip.set(f"{p.skipped:,}")
        self.s_fail.set(f"{p.failed:,}")
        self.s_speed.set(f"{p.clips_per_second:.1f}")
        self.s_rt.set(f"{p.realtime_factor:.0f}×" if p.realtime_factor else "–")
        self.s_eta.set(fmt_time(p.eta) if p.eta is not None and p.stage == "encoding" else "–")

        if p.stage == "finished":
            self.state.toast.emit(f"Encoding finished · {p.done:,} encoded, {p.failed:,} failed")
        elif p.stage == "stopped":
            self.state.toast.emit(f"Encoding stopped · {p.done:,} saved")
        elif p.stage == "error":
            self.state.toast.emit(f"Encode error: {p.message}")

    # ── Upgraded Log Viewer ───────────────────────────────────────────────────

    def _entry_matches(self, level: str, formatted: str) -> bool:
        if self._log_level_filter == 1 and level not in ("warn", "error"):
            return False
        if self._log_level_filter == 2 and level != "error":
            return False
        q = self.log_search.text().strip().lower()
        if q and q not in formatted.lower():
            return False
        return True

    def _format_entry(self, ts: str, level: str, text: str) -> str:
        tag = {"error": "ERR", "warn": "WRN", "info": "INF"}.get(level, "INF")
        return f"[{ts}] [{tag}] {text}"

    def _append_log(self, text: str):
        ts = dt.datetime.now().strftime("%H:%M:%S")
        level = _classify_log(text)
        self._log_entries.append((ts, level, text))
        if len(self._log_entries) > 5000:
            self._log_entries = self._log_entries[-5000:]
        formatted = self._format_entry(ts, level, text)
        if self._entry_matches(level, formatted):
            sb = self.log.verticalScrollBar()
            old_val = sb.value()
            self.log.appendPlainText(formatted)
            if self.autoscroll.isChecked():
                sb.setValue(sb.maximum())
            else:
                sb.setValue(old_val)

    def _set_log_level(self, idx: int):
        self._log_level_filter = idx
        self._render_log()

    def _render_log(self):
        lines = []
        for ts, level, text in self._log_entries:
            formatted = self._format_entry(ts, level, text)
            if self._entry_matches(level, formatted):
                lines.append(formatted)
        self.log.setPlainText("\n".join(lines))
        if self.autoscroll.isChecked():
            sb = self.log.verticalScrollBar()
            sb.setValue(sb.maximum())

    def _copy_log(self):
        text = self.log.toPlainText()
        if not text:
            self.state.toast.emit("Log is empty.")
            return
        QGuiApplication.clipboard().setText(text)
        self.state.toast.emit("Log copied to clipboard")

    def _save_log(self):
        text = self.log.toPlainText()
        if not text:
            self.state.toast.emit("Log is empty.")
            return
        default_name = f"muqdj_encode_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        path, _ = QFileDialog.getSaveFileName(
            self, "Save activity log", str(Path.home() / default_name), "Log files (*.log *.txt);;All files (*)"
        )
        if not path:
            return
        try:
            Path(path).write_text(text + "\n", encoding="utf-8")
            self.state.toast.emit(f"Saved log to {Path(path).name}")
        except OSError as e:
            self.state.toast.emit(f"Could not save log: {e}")

    def _clear_log(self):
        self._log_entries.clear()
        self.log.clear()
