from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout,
                               QHBoxLayout, QListWidget, QMessageBox, QPlainTextEdit, QProgressBar, QScrollArea,
                               QSpinBox, QVBoxLayout, QWidget)

from ...core.config import EncodeSettings, LockedSettings, RuntimeSettings
from .. import theme
from ..state import AppState
from ..widgets import Card, Pill, StatTile, button, fmt_time, label, page_header


class EncodePage(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self._last_reload = 0.0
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
        root.addWidget(page_header("Encode", "Turn a music folder into a searchable embedding database with MuQ-MuLan."))

        top = QHBoxLayout()
        top.setSpacing(18)
        top.addWidget(self._db_card(), 1)
        top.addWidget(self._folders_card(), 1)
        root.addLayout(top)
        root.addWidget(self._settings_card())
        root.addWidget(self._run_card())
        root.addStretch(1)

        self._load_settings(state.encode_settings())
        for f in state.folders():
            self.folders.addItem(f)
        state.db_changed.connect(self._db_changed)
        state.progress.connect(self._progress)
        state.job_running.connect(self._running)
        self._db_changed()

    def _db_card(self):
        c = Card("Database", "A single SQLite file. Re-running skips tracks that are already encoded.")
        self.db_label = label("No database open", "Big")
        self.db_path = label("", "Faint", wrap=True)
        self.db_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        c.body.addWidget(self.db_label)
        c.body.addWidget(self.db_path)
        row = QHBoxLayout()
        new = self.new_btn = button("New…", "new")
        opn = self.open_btn = button("Open…", "file")
        new.clicked.connect(self._new_db)
        opn.clicked.connect(self._open_db)
        row.addWidget(new)
        row.addWidget(opn)
        row.addStretch(1)
        c.body.addLayout(row)
        c.body.addStretch(1)
        return c

    def _folders_card(self):
        c = Card("Music folders", "Scanned recursively for audio files.")
        self.folders = QListWidget()
        self.folders.setMinimumHeight(76)
        self.folders.setMaximumHeight(110)
        c.body.addWidget(self.folders, 1)
        row = QHBoxLayout()
        add = button("Add folder", "plus")
        rem = button("Remove", "minus")
        add.clicked.connect(self._add_folder)
        rem.clicked.connect(lambda: [self.folders.takeItem(self.folders.row(i)) for i in self.folders.selectedItems()] and self._save_folders())
        row.addWidget(add)
        row.addWidget(rem)
        row.addStretch(1)
        c.body.addLayout(row)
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
        self.max_minutes = QDoubleSpinBox(minimum=1, maximum=600, singleStep=5, suffix=" min", decimals=0)
        self.dtype = QComboBox()
        self.dtype.addItem("float16 · half the size", "float16")
        self.dtype.addItem("float32 · exact", "float32")
        self.segments = QCheckBox("Store per-clip vectors")
        self.segments.setToolTip("Keeps one vector per clip as well as the track average. Needed for intro/outro transition matching.")
        lf.addRow("Model", self.model_id)
        lf.addRow("Clip length", self.clip)
        lf.addRow("Clips per track", self.max_clips)
        lf.addRow("Analyse at most", self.max_minutes)
        lf.addRow("Storage", self.dtype)
        lf.addRow("", self.segments)
        left.addLayout(lf)
        self.locked_widgets = [self.model_id, self.clip, self.max_clips, self.max_minutes, self.dtype, self.segments]

        right = QVBoxLayout()
        right.addWidget(label("PERFORMANCE", "StatLabel"))
        rf = QFormLayout()
        rf.setHorizontalSpacing(18)
        rf.setVerticalSpacing(10)
        self.device = QComboBox()
        self.device.addItem("Auto", "auto")
        self._fill_devices()
        self.precision = QComboBox()
        self.precision.addItem("bfloat16 · ~2× faster", "bf16")
        self.precision.addItem("float32 · exact", "fp32")
        self.precision.setToolTip("bfloat16 vectors are within 0.996 cosine of float32 ones. Falls back to float32 on CPUs and older GPUs.")
        self.batch = QSpinBox(minimum=1, maximum=256)
        self.workers = QSpinBox(minimum=1, maximum=32)
        rf.addRow("Device", self.device)
        rf.addRow("Precision", self.precision)
        rf.addRow("Clips per batch", self.batch)
        rf.addRow("Decode threads", self.workers)
        right.addLayout(rf)
        right.addWidget(label("Lower the batch size if you run out of GPU memory. Performance settings can change between runs; "
                              "embedding settings are fixed once a database has tracks.", "CardHint", wrap=True))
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
        self.stop_btn.clicked.connect(lambda: self.state.job and self.state.job.stop())
        for b in (self.pause_btn, self.stop_btn, self.start_btn):
            head.addWidget(b)
        c.body.addLayout(head)
        self.current = label("", "Faint")
        c.body.addWidget(self.current)
        self.bar = QProgressBar()
        self.bar.setFixedHeight(8)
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
        self.log = QPlainTextEdit()
        self.log.setObjectName("Log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.log.setMinimumHeight(150)
        c.body.addWidget(self.log)
        self._running(False)
        return c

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
            LockedSettings(self.model_id.currentText().strip(), self.clip.value(), self.max_clips.value(),
                           self.max_minutes.value(), self.dtype.currentData(), self.segments.isChecked()),
            RuntimeSettings(self.device.currentData(), self.precision.currentData(), self.batch.value(), self.workers.value(),
                            self._extensions),
        )

    def _db_changed(self):
        db = self.state.db
        has = db is not None
        self.db_label.setText(db.path.name if has else "No database open")
        self.db_path.setText(str(db.path.parent) if has else "Create a new .db file or open an existing one.")
        locked = db.locked_settings() if has else None
        if locked:
            self._load_settings(EncodeSettings(locked, self.settings().runtime))
            self.lock_pill.set_tone("accent", "Locked by database")
            self.lock_pill.setToolTip("These settings define what the stored vectors mean, so they must match for every track in this file.")
        else:
            self.lock_pill.set_tone("muted", "Editable")
            self.lock_pill.setToolTip("")
        for w in self.locked_widgets:
            w.setEnabled(locked is None)
        self.start_btn.setEnabled(has and self.state.job is None)

    def _new_db(self):
        path, _ = QFileDialog.getSaveFileName(self, "New embedding database", str(Path.home() / "music.db"), "Embedding database (*.db)")
        if path:
            self.state.close_db()
            for suffix in ("", "-wal", "-shm"):
                Path(path + suffix).unlink(missing_ok=True)
            self.state.open_db(path)

    def _open_db(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open embedding database", str(Path.home()), "Embedding database (*.db);;All files (*)")
        if path:
            try:
                self.state.open_db(path)
            except Exception as e:
                QMessageBox.warning(self, "Could not open", str(e))

    def _add_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Add music folder", str(Path.home()))
        if path and not self.folders.findItems(path, Qt.MatchExactly):
            self.folders.addItem(path)
            self._save_folders()

    def _save_folders(self):
        self.state.save_folders([self.folders.item(i).text() for i in range(self.folders.count())])

    def _start(self):
        folders = [self.folders.item(i).text() for i in range(self.folders.count())]
        if not folders:
            QMessageBox.information(self, "No folders", "Add at least one music folder first.")
            return
        s = self.settings()
        self.state.save_encode_settings(s)
        self.log.clear()
        self.state.start_job(folders, s)

    def _pause(self, paused: bool):
        if self.state.job:
            self.state.job.pause(paused)
            self.pause_btn.setText("Resume" if paused else "Pause")
            self.pause_btn.setIcon(theme.icon("play" if paused else "pause", theme.TEXT, 16))
            self.stage.setText("Paused" if paused else "Encoding")

    def _running(self, running: bool):
        self.start_btn.setEnabled(not running and self.state.db is not None)
        self.pause_btn.setEnabled(running)
        self.stop_btn.setEnabled(running)
        self.new_btn.setEnabled(not running)
        self.open_btn.setEnabled(not running)
        if not running:
            self.pause_btn.setChecked(False)
            self.state.reload()
            self._db_changed()

    def _progress(self, p):
        for line in p.log:
            self.log.appendPlainText(line)
        titles = {"scanning": "Scanning…", "loading": "Loading model…", "encoding": "Encoding",
                  "finished": "Finished", "stopped": "Stopped", "error": "Error"}
        if not self.pause_btn.isChecked():
            self.stage.setText(titles.get(p.stage, p.stage))
        if p.stage == "error":
            self.current.setText(p.message)
            self.current.setStyleSheet(f"color: {theme.DANGER};")
        else:
            self.current.setStyleSheet("")
            self.current.setText(p.current or p.message)
        self.bar.setMaximum(max(1, p.total))
        self.bar.setValue(p.done + p.failed)
        self.s_done.set(f"{p.done:,} / {p.total:,}")
        self.s_skip.set(f"{p.skipped:,}")
        self.s_fail.set(f"{p.failed:,}")
        self.s_speed.set(f"{p.clips_per_second:.1f}")
        self.s_rt.set(f"{p.realtime_factor:.0f}×" if p.realtime_factor else "–")
        self.s_eta.set(fmt_time(p.eta) if p.eta is not None and p.stage == "encoding" else "–")
        if p.stage == "encoding" and time.monotonic() - self._last_reload > 20:
            self._last_reload = time.monotonic()
            self.state.reload()
