from __future__ import annotations

import os
import threading
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMenu,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...core import audio
from ...core.config import AUDIO_EXTENSIONS
from ...core.pipeline import embed_waveform
from .. import theme
from ..state import AppState
from ..widgets import Card, FlowLayout, Pill, ResultList, button, label, page_header, reveal_in_explorer

EXAMPLES = [
    "dreamy shoegaze",
    "80s synth-pop",
    "late-night lo-fi",
    "heavy metal riffs",
    "sad acoustic guitar",
    "festival EDM drop",
    "jazz piano trio",
    "R&B ballad",
]


class SearchPage(QWidget):
    results_ready = Signal(int, object, str)  # req_id, results, message

    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self._search_id = 0
        self._searching = False
        self._last_results: list[tuple[int, float]] = []
        self._last_query_label: str = ""
        self.setAcceptDrops(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 16)
        root.setSpacing(12)

        head = QHBoxLayout()
        head.addWidget(
            page_header(
                "Search",
                "MuQ-MuLan embeds text and music in the same space. Describe what you want to hear, pick a library "
                "track, or drop any audio file onto this page to find its neighbours.",
            ),
            1,
        )
        self.model_pill = Pill("Model not loaded")
        head.addWidget(self.model_pill, 0, Qt.AlignBottom)
        root.addLayout(head)

        # Primary text search row
        row = QHBoxLayout()
        row.setSpacing(8)
        self.query = QLineEdit()
        self.query.setObjectName("SearchBig")
        self.query.setPlaceholderText("Describe the music…")
        self.query.addAction(theme.icon("sparkle", theme.ACCENT, 18), QLineEdit.LeadingPosition)
        self.query.returnPressed.connect(self._text_search)
        row.addWidget(self.query, 1)

        self.topk = QComboBox()
        for k in (25, 50, 100, 250):
            self.topk.addItem(f"Top {k}", k)
        self.topk.setCurrentIndex(2)  # Default 100
        self.topk.setToolTip("Number of nearest matches to return.")
        row.addWidget(self.topk)

        self.go_btn = button("Search", "search", "Primary")
        self.go_btn.clicked.connect(self._text_search)
        self.by_file_btn = button("Audio file…", "file")
        self.by_file_btn.setToolTip("Decode any external audio file and find similar tracks in your library.")
        self.by_file_btn.clicked.connect(self._file_search_dialog)
        row.addWidget(self.go_btn)
        row.addWidget(self.by_file_btn)
        root.addLayout(row)

        # Search by library track row
        track_row = QHBoxLayout()
        track_row.setSpacing(8)
        track_row.addWidget(label("SIMILAR TO TRACK", "StatLabel"))
        self.track_picker = QComboBox()
        self.track_picker.setEditable(True)
        self.track_picker.setInsertPolicy(QComboBox.NoInsert)
        self.track_picker.lineEdit().setPlaceholderText("Pick or type a library track…")
        self.track_picker.lineEdit().returnPressed.connect(self._search_selected_library_track)
        comp = self.track_picker.completer()
        if comp is not None:
            comp.setFilterMode(Qt.MatchContains)
            comp.setCaseSensitivity(Qt.CaseInsensitive)
            comp.setCompletionMode(QCompleter.PopupCompletion)
        self.track_picker.setMinimumWidth(260)
        track_row.addWidget(self.track_picker, 1)

        self.similar_btn = button("Find similar", "search", "CompactBtn")
        self.similar_btn.clicked.connect(self._search_selected_library_track)
        track_row.addWidget(self.similar_btn)
        root.addLayout(track_row)

        # Flow-wrapped example chips (never clip or overflow)
        chips_wrap = QWidget()
        chips_lay = FlowLayout(chips_wrap, margin=0, h_spacing=6, v_spacing=6)
        self.chip_buttons = []
        for ex in EXAMPLES:
            b = button(ex.replace("&", "&&"), name="Chip")
            b.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            b.clicked.connect(lambda _=False, t=ex: (self.query.setText(t), self._text_search()))
            chips_lay.addWidget(b)
            self.chip_buttons.append(b)
        root.addWidget(chips_wrap)

        # Status & result actions bar
        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self.status = label("Open a database with encoded tracks to search.", "Faint")
        status_row.addWidget(self.status, 1)
        self.save_pl_btn = button("Save as playlist…", "playlists", "CompactBtn")
        self.save_pl_btn.setToolTip("Write these results directly into the database so they appear in MuQ DJ Player.")
        self.save_pl_btn.setEnabled(False)
        self.save_pl_btn.clicked.connect(self._save_as_playlist)
        self.export_m3u_btn = button("Export M3U…", "download", "CompactBtn")
        self.export_m3u_btn.setEnabled(False)
        self.export_m3u_btn.clicked.connect(self._export_m3u)
        status_row.addWidget(self.save_pl_btn)
        status_row.addWidget(self.export_m3u_btn)
        root.addLayout(status_row)

        # Glass Card wrapper around ResultList
        self.results_card = Card()
        self.results_card.body.setContentsMargins(6, 6, 6, 6)
        self.results = ResultList()
        self.results.activated_track.connect(self._preview_track)
        self.results.context_requested.connect(self._on_result_context)
        self.results_card.body.addWidget(self.results)
        root.addWidget(self.results_card, 1)

        self.results_ready.connect(self._show)
        state.models.status.connect(self._model_status)
        state.data_changed.connect(self._refresh_tracks)
        state.db_changed.connect(self._on_db_changed)
        state.busy_changed.connect(self._update_controls)

        self._model_status(state.models.state, state.models.detail)
        self._refresh_tracks()

    # ── Drag & Drop audio files ───────────────────────────────────────────────

    def _supported_exts(self) -> set[str]:
        exts = set(AUDIO_EXTENSIONS)
        try:
            for e in self.state.encode_settings().runtime.extensions:
                exts.add(e.lower() if e.startswith(".") else f".{e.lower()}")
        except Exception:
            pass
        return exts

    def _extract_audio_file(self, mime) -> str | None:
        if not mime.hasUrls():
            return None
        exts = self._supported_exts()
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            p = url.toLocalFile()
            if os.path.isfile(p) and os.path.splitext(p)[1].lower() in exts:
                return p
        return None

    def _set_drop_active(self, active: bool):
        if self.results_card.property("dropActive") != active:
            self.results_card.setProperty("dropActive", active)
            self.results_card.style().unpolish(self.results_card)
            self.results_card.style().polish(self.results_card)
            self.results_card.update()

    def dragEnterEvent(self, e):
        if self._extract_audio_file(e.mimeData()):
            e.acceptProposedAction()
            self._set_drop_active(True)
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if self._extract_audio_file(e.mimeData()):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self._set_drop_active(False)
        super().dragLeaveEvent(e)

    def dropEvent(self, e):
        self._set_drop_active(False)
        path = self._extract_audio_file(e.mimeData())
        if path:
            e.acceptProposedAction()
            self._run_file_search(path)
        else:
            e.ignore()

    # ── State sync ────────────────────────────────────────────────────────────

    def _on_db_changed(self):
        # Invalidate any in-flight search against the previous DB
        self._search_id += 1
        self._searching = False
        self._last_results = []
        self._last_query_label = ""
        self.results.show_results([], {})
        self.save_pl_btn.setEnabled(False)
        self.export_m3u_btn.setEnabled(False)
        if self.state.db is None:
            self.status.setText("Open a database with encoded tracks to search.")
        else:
            self.status.setText(f"Ready to search {len(self.state.tracks):,} tracks.")
        self._refresh_tracks()

    def _refresh_tracks(self):
        tracks = sorted(
            self.state.tracks.values(),
            key=lambda t: (t.artist.lower(), t.title.lower()),
        )
        self.track_picker.blockSignals(True)
        self.track_picker.clear()
        for t in tracks:
            disp = f"{t.artist} — {t.title}" if t.artist else t.title
            self.track_picker.addItem(disp, t.id)
        self.track_picker.setCurrentIndex(-1)
        self.track_picker.lineEdit().clear()
        self.track_picker.blockSignals(False)
        self._update_controls()

    def _update_controls(self):
        has_index = self.state.index is not None and len(self.state.index) > 0
        busy_job = self.state.job is not None
        can_model = has_index and not self._searching and not busy_job
        self.go_btn.setEnabled(can_model)
        self.by_file_btn.setEnabled(can_model)
        self.query.setEnabled(not self._searching)
        for b in self.chip_buttons:
            b.setEnabled(can_model)
        self.track_picker.setEnabled(has_index)
        self.similar_btn.setEnabled(has_index)
        has_res = bool(self._last_results) and self.state.db is not None
        self.save_pl_btn.setEnabled(has_res and not self.state.is_busy)
        self.export_m3u_btn.setEnabled(bool(self._last_results))

    def _model_status(self, st: str, detail: str):
        tone = {"ready": "ok", "loading": "busy", "error": "bad"}.get(st, "muted")
        text = {"unloaded": "Model loads on first search", "loading": detail or "Loading model…"}.get(st, detail)
        self.model_pill.set_tone(tone, text)
        if st == "error":
            self.status.setText(detail)

    def _snapshot_search_context(self):
        """Snapshot all shared state on the GUI thread before launching a worker thread."""
        s = self.state.encode_settings()
        db = self.state.db
        locked = db.locked_settings() if db is not None else None
        if locked is None:
            locked = s.locked
        model_args = (locked.model_id, s.runtime.device, s.runtime.precision)
        batch_size = max(1, int(s.runtime.batch_size))
        index = self.state.index
        k = int(self.topk.currentData() or 100)
        return model_args, batch_size, locked, index, k

    def _ready(self) -> bool:
        if self.state.db is None or self.state.index is None or not len(self.state.index):
            self.status.setText("Open a database with encoded tracks first.")
            self.state.toast.emit("Open a database with encoded tracks first.")
            return False
        return True

    # ── Search operations ─────────────────────────────────────────────────────

    def _text_search(self):
        text = self.query.text().strip()
        if not text or not self._ready():
            return
        if self.state.job is not None:
            self.state.toast.emit("Wait for encoding to finish before running text search.")
            return

        self._search_id += 1
        req_id = self._search_id
        self._searching = True
        self._last_query_label = text
        model_args, _batch_size, _locked, index, k = self._snapshot_search_context()
        self.status.setText(f"Searching for “{text}”…")
        self._update_controls()

        def work():
            try:
                with self.state.models.acquire(*model_args) as m:
                    vec = m.embed_text([text])[0]
                hits = index.nearest(vec, k) if index is not None else []
                self.results_ready.emit(req_id, hits, f"Top {len(hits)} matches for “{text}”")
            except Exception as e:
                self.results_ready.emit(req_id, [], f"Search failed: {e}")

        threading.Thread(target=work, name="muqdj-text-search", daemon=True).start()

    def _file_search_dialog(self):
        if not self._ready():
            return
        exts = " ".join("*" + e for e in self.state.encode_settings().runtime.extensions)
        path, _ = QFileDialog.getOpenFileName(self, "Find music like…", str(Path.home()), f"Audio ({exts})")
        if path:
            self._run_file_search(path)

    def _run_file_search(self, path: str):
        if not self._ready():
            return
        if self.state.job is not None:
            self.state.toast.emit("Wait for encoding to finish before running audio search.")
            return
        if not os.path.isfile(path):
            self.state.toast.emit(f"File not found: {Path(path).name}")
            return

        self._search_id += 1
        req_id = self._search_id
        self._searching = True
        fname = Path(path).name
        self._last_query_label = f"Similar to {Path(path).stem}"
        model_args, batch_size, locked, index, k = self._snapshot_search_context()
        clip_seconds = locked.clip_seconds
        max_clips = locked.max_clips
        max_minutes = locked.max_minutes

        self.status.setText(f"Listening to {fname}…")
        self._update_controls()

        def work():
            try:
                wav = audio.decode(path, max_minutes * 60)
                if len(wav) == 0:
                    raise ValueError("Could not decode audio samples from file.")
                with self.state.models.acquire(*model_args) as m:
                    vec, _, _ = embed_waveform(m, wav, clip_seconds, max_clips, batch_size)
                hits = index.nearest(vec, k) if index is not None else []
                self.results_ready.emit(req_id, hits, f"Top {len(hits)} tracks that sound like {fname}")
            except Exception as e:
                self.results_ready.emit(req_id, [], f"Search failed: {e}")

        threading.Thread(target=work, name="muqdj-file-search", daemon=True).start()

    def _search_selected_library_track(self):
        idx = self.track_picker.currentIndex()
        tid = self.track_picker.itemData(idx) if idx >= 0 else None
        if tid is None:
            typed = self.track_picker.currentText().strip().lower()
            if typed:
                for i in range(self.track_picker.count()):
                    if typed in self.track_picker.itemText(i).lower():
                        tid = self.track_picker.itemData(i)
                        self.track_picker.setCurrentIndex(i)
                        break
        if tid is None:
            self.state.toast.emit("Select a track from your library first.")
            return
        self.search_similar_track(int(tid))

    def search_similar_track(self, track_id: int):
        """Instant cosine-similarity search from an already-encoded library track (no GPU needed)."""
        if not self._ready():
            return
        t = self.state.tracks.get(track_id)
        if t is None or self.state.index is None:
            self.state.toast.emit("Track not found in the current database.")
            return
        # Cancel/supersede any older async search
        self._search_id += 1
        req_id = self._search_id
        self._searching = False

        idx = self.track_picker.findData(track_id)
        if idx >= 0:
            self.track_picker.setCurrentIndex(idx)

        k = int(self.topk.currentData() or 100)
        hits = self.state.index.similar(track_id, k)
        name = f"{t.artist} — {t.title}" if t.artist else t.title
        self._last_query_label = f"Similar to {t.title}"
        self._show(req_id, hits, f"Top {len(hits)} tracks similar to {name}")

    def _show(self, req_id: int, results, message: str):
        if req_id != self._search_id:
            return
        self._searching = False
        self._last_results = list(results or [])
        self.status.setText(message)
        self.results.show_results(self._last_results, self.state.tracks)
        self._update_controls()

    # ── Result interactions & exports ─────────────────────────────────────────

    def _preview_track(self, track_id: int):
        t = self.state.tracks.get(track_id)
        if t is not None:
            self.state.preview_requested.emit(t.path, t.title, t.artist)

    def _on_result_context(self, track_id: int, global_pos: QPoint):
        t = self.state.tracks.get(track_id)
        if t is None:
            return
        menu = QMenu(self)
        act_play = menu.addAction(theme.icon("play", theme.TEXT, 14), "Preview Audio")
        act_sim = menu.addAction(theme.icon("search", theme.TEXT, 14), "Find Similar")
        menu.addSeparator()
        act_reveal = menu.addAction(theme.icon("folder", theme.TEXT, 14), "Reveal in File Explorer")
        act_copy = menu.addAction(theme.icon("copy", theme.TEXT, 14), "Copy Path")
        menu.addSeparator()
        act_m3u = menu.addAction(theme.icon("download", theme.TEXT, 14), "Export Results as M3U…")

        chosen = menu.exec(global_pos)
        if chosen == act_play:
            self._preview_track(track_id)
        elif chosen == act_sim:
            self.search_similar_track(track_id)
        elif chosen == act_reveal:
            reveal_in_explorer(t.path)
        elif chosen == act_copy:
            QGuiApplication.clipboard().setText(t.path)
            self.state.toast.emit("Path copied to clipboard")
        elif chosen == act_m3u:
            self._export_m3u()

    def _save_as_playlist(self):
        db = self.state.db
        if db is None or not self._last_results:
            return
        if self.state.is_busy:
            self.state.toast.emit(f"Busy: {self.state.busy_reason}.")
            return
        default_name = (self._last_query_label or "Search Results")[:60]
        name, ok = QInputDialog.getText(self, "Save Results as Playlist", "Playlist name:", text=default_name)
        if not ok or not name.strip():
            return
        clean_name = name.strip()
        track_ids = [tid for tid, _ in self._last_results if tid in self.state.tracks]
        if not track_ids:
            self.state.toast.emit("No valid tracks to save.")
            return
        try:
            pid = db.create_playlist(clean_name)
            db.add_to_playlist(pid, track_ids)
            self.state.toast.emit(f"Saved playlist “{clean_name}” ({len(track_ids)} tracks)")
        except Exception as e:
            self.state.toast.emit(f"Could not save playlist: {e}")

    def _export_m3u(self):
        if not self._last_results:
            self.state.toast.emit("No search results to export.")
            return
        safe_stem = "".join(c if c.isalnum() or c in (" ", "-", "_") else "_" for c in (self._last_query_label or "search")).strip() or "search"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export results as M3U", str(Path.home() / f"{safe_stem}.m3u8"), "M3U Playlist (*.m3u8 *.m3u)"
        )
        if not path:
            return
        try:
            lines = ["#EXTM3U"]
            count = 0
            for tid, _score in self._last_results:
                t = self.state.tracks.get(tid)
                if t is None:
                    continue
                disp = f"{t.artist} - {t.title}" if t.artist else t.title
                lines.append(f"#EXTINF:{int(round(t.duration))},{disp}")
                lines.append(t.path)
                count += 1
            Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.state.toast.emit(f"Exported {count} tracks to {Path(path).name}")
        except OSError as e:
            self.state.toast.emit(f"Could not export M3U: {e}")
