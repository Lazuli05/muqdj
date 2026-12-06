"""Shared application state: the open database, the search index, the
loaded model and the running encode job.

Pages never talk to each other directly; they listen to these signals.
Heavy work (model loading, encoding, text search) runs on Python threads
and reports back through Qt signals, which Qt delivers on the GUI thread.
"""

from __future__ import annotations

import copy
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, Qt, Signal

from ..core.config import EncodeSettings
from ..core.db import Database, TrackRow
from ..core.labels import compute_label_vectors
from ..core.model import MulanModel
from ..core.pipeline import EncodeJob, Progress
from ..core.search import Index


class ModelService(QObject):
    status = Signal(str, str)

    def __init__(self):
        super().__init__()
        self.model: MulanModel | None = None
        self._key = None
        self._lock = threading.Lock()
        self.state = "unloaded"

    def _set(self, state: str, detail: str = ""):
        self.state = state
        self.status.emit(state, detail)

    def get(self, model_id: str, device: str, precision: str) -> MulanModel:
        key = (model_id, device, precision)
        with self._lock:
            if self.model is not None and self._key == key:
                return self.model
            if self.model is not None:
                self.model.unload()
                self.model = None
            self._set("loading", f"Loading {model_id.split('/')[-1]}…")
            try:
                self.model = MulanModel(model_id, device, precision)
            except Exception as e:
                self._set("error", f"{type(e).__name__}: {e}")
                raise
            self._key = key
            self._set("ready", f"{model_id.split('/')[-1]} · {self.model.device} · {self.model.precision}")
            return self.model

    def get_async(self, model_id: str, device: str, precision: str, done=None):
        def work():
            try:
                m = self.get(model_id, device, precision)
            except Exception:
                return
            if done:
                done(m)

        threading.Thread(target=work, daemon=True).start()


class AppState(QObject):
    db_changed = Signal()
    data_changed = Signal()
    progress = Signal(object)
    job_running = Signal(bool)
    toast = Signal(str)
    genres_done = Signal(str)

    def __init__(self):
        super().__init__()
        self.settings_store = QSettings("muqdj", "encoder")
        self.db: Database | None = None
        self.index: Index | None = None
        self.tracks: dict[int, TrackRow] = {}
        self.models = ModelService()
        self.job: EncodeJob | None = None

    def close_db(self):
        if self.db is not None and self.job is None:
            self.db.close()
            self.db = None

    def open_db(self, path: str):
        if self.job is not None:
            return
        self.close_db()
        self.db = Database(path)
        self.settings_store.setValue("last_db", str(Path(path).resolve()))
        self.reload()
        self.db_changed.emit()

    def reload(self):
        if self.db is None:
            return
        self.tracks = {t.id: t for t in self.db.tracks()}
        self.index = Index(self.db)
        self.data_changed.emit()

    def encode_settings(self) -> EncodeSettings:
        raw = self.settings_store.value("encode_settings")
        try:
            return EncodeSettings.from_json(raw) if raw else EncodeSettings()
        except Exception:
            return EncodeSettings()

    def save_encode_settings(self, s: EncodeSettings):
        self.settings_store.setValue("encode_settings", s.to_json())

    def folders(self) -> list[str]:
        v = self.settings_store.value("folders") or []
        return [v] if isinstance(v, str) else list(v)

    def save_folders(self, folders: list[str]):
        self.settings_store.setValue("folders", folders)

    def start_job(self, folders: list[str], settings: EncodeSettings):
        if self.db is None or self.job is not None:
            return

        def report(p: Progress):
            self.progress.emit(copy.copy(p))

        r = settings.runtime
        job = EncodeJob(str(self.db.path), folders, settings,
                        lambda s: self.models.get(s.locked.model_id, r.device, r.precision), report)
        self.job = job

        def run():
            job.run()
            try:
                db = Database(str(self.db.path))
                if not db.labels("genre")[0] and db.stats()["tracks"]:
                    db.write_labels("genre", compute_label_vectors(
                        self.models.get(settings.locked.model_id, r.device, r.precision)))
                db.close()
            except Exception:
                pass
            self.job = None
            self.job_running.emit(False)

        self.job_running.emit(True)
        threading.Thread(target=run, daemon=True).start()

    def update_genres(self, done):
        """Re-embed the genre descriptions with the model and store them; the player assigns songs from these."""
        if self.db is None or self.job is not None:
            return
        s = self.encode_settings()
        locked = self.db.locked_settings()
        model_id = locked.model_id if locked else s.locked.model_id
        path = str(self.db.path)

        def work():
            try:
                labels = compute_label_vectors(self.models.get(model_id, s.runtime.device, s.runtime.precision))
                db = Database(path)
                db.write_labels("genre", labels)
                db.close()
                self.genres_done.emit(f"Stored {len(labels)} genres. The player sorts songs into them next time it opens this file.")
            except Exception as e:
                self.genres_done.emit(f"Could not update genres: {e}")

        self.genres_done.connect(done, Qt.SingleShotConnection)
        threading.Thread(target=work, daemon=True).start()
