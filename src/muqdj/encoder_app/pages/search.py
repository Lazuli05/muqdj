from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLineEdit, QSizePolicy, QVBoxLayout, QWidget

from ...core import audio
from ...core.pipeline import embed_waveform
from .. import theme
from ..state import AppState
from ..widgets import Pill, ResultList, button, label, page_header

EXAMPLES = ["dreamy shoegaze", "80s synth-pop", "late-night lo-fi", "heavy metal riffs", "sad acoustic guitar",
            "festival EDM drop", "jazz piano trio", "R&B ballad"]


class SearchPage(QWidget):
    results_ready = Signal(object, str)

    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 20)
        root.setSpacing(14)
        head = QHBoxLayout()
        head.addWidget(page_header("Search", "MuQ-MuLan embeds text and music in the same space, so you can describe "
                                             "what you want to hear, or drop in any audio file and find its neighbours."), 1)
        self.model_pill = Pill("Model not loaded")
        head.addWidget(self.model_pill, 0, Qt.AlignBottom)
        root.addLayout(head)

        row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setObjectName("SearchBig")
        self.query.setPlaceholderText("Describe the music…")
        self.query.addAction(theme.icon("sparkle", theme.ACCENT, 18), QLineEdit.LeadingPosition)
        self.query.returnPressed.connect(self._text_search)
        row.addWidget(self.query, 1)
        go = button("Search", "search", "Primary")
        go.clicked.connect(self._text_search)
        by_file = button("Search by audio file…", "file")
        by_file.clicked.connect(self._file_search)
        row.addWidget(go)
        row.addWidget(by_file)
        root.addLayout(row)

        chips = QHBoxLayout()
        chips.setSpacing(6)
        for ex in EXAMPLES:
            b = button(ex.replace("&", "&&"), name="Chip")
            b.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            b.clicked.connect(lambda _=False, t=ex: (self.query.setText(t), self._text_search()))
            chips.addWidget(b)
        chips.addStretch(1)
        root.addLayout(chips)

        self.status = label("", "Faint")
        root.addWidget(self.status)
        self.results = ResultList()
        root.addWidget(self.results, 1)

        self.results_ready.connect(self._show)
        state.models.status.connect(self._model_status)
        self._model_status(state.models.state, "")

    def _model_status(self, st: str, detail: str):
        tone = {"ready": "ok", "loading": "busy", "error": "bad"}.get(st, "muted")
        text = {"unloaded": "Model loads on first search", "loading": detail or "Loading model…"}.get(st, detail)
        self.model_pill.set_tone(tone, text)
        if st == "error":
            self.status.setText(detail)

    def _model_args(self):
        s = self.state.encode_settings()
        model_id = (self.state.db.locked_settings().model_id if self.state.db and self.state.db.locked_settings()
                    else s.locked.model_id)
        return model_id, s.runtime.device, s.runtime.precision

    def _ready(self) -> bool:
        if self.state.index is None or not len(self.state.index):
            self.status.setText("Open a database with encoded tracks first.")
            return False
        return True

    def _text_search(self):
        text = self.query.text().strip()
        if not text or not self._ready():
            return
        self.status.setText(f"Searching for “{text}”…")

        def work():
            try:
                m = self.state.models.get(*self._model_args())
                vec = m.embed_text([text])[0]
                self.results_ready.emit(self.state.index.nearest(vec, 100), f"Top matches for “{text}”")
            except Exception as e:
                self.results_ready.emit([], f"Search failed: {e}")

        threading.Thread(target=work, daemon=True).start()

    def _file_search(self):
        if not self._ready():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Find music like…", str(Path.home()),
                                              "Audio (" + " ".join("*" + e for e in self.state.encode_settings().runtime.extensions) + ")")
        if not path:
            return
        self.status.setText(f"Listening to {Path(path).name}…")
        locked = self.state.db.locked_settings()

        def work():
            try:
                m = self.state.models.get(*self._model_args())
                wav = audio.decode(path, locked.max_minutes * 60)
                vec, _, _ = embed_waveform(m, wav, locked.clip_seconds, locked.max_clips, 8)
                self.results_ready.emit(self.state.index.nearest(vec, 100), f"Tracks that sound like {Path(path).name}")
            except Exception as e:
                self.results_ready.emit([], f"Search failed: {e}")

        threading.Thread(target=work, daemon=True).start()

    def _show(self, results, message):
        self.status.setText(message)
        self.results.show_results(results, self.state.tracks)
