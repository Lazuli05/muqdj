"""Shared application state: the open database, the search index, the
loaded model, the running encode job, and async maintenance tasks.

Pages never talk to each other directly; they listen to these signals.
Heavy work (model loading, encoding, text search, maintenance) runs on Python
threads and reports back through Qt signals, which Qt delivers on the GUI thread.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import logging
import os
import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QSettings, Qt, Signal

from ..core.audio import deduplicate_roots
from ..core.config import EncodeSettings, norm_path
from ..core.db import Database, TrackRow
from ..core.labels import compute_label_vectors
from ..core.model import MulanModel
from ..core.pipeline import EncodeJob, Progress
from ..core.search import Index

log = logging.getLogger("muqdj.encoder.state")

MAX_RECENT_DBS = 10


class ModelService(QObject):
    status = Signal(str, str)

    def __init__(self):
        super().__init__()
        self.model: MulanModel | None = None
        self._key: tuple[str, str, str] | None = None
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._active_users = 0
        self._job_active = False
        self.state = "unloaded"
        self.detail = ""

    def _set(self, state: str, detail: str = ""):
        self.state = state
        self.detail = detail
        self.status.emit(state, detail)

    def is_loaded(self) -> bool:
        with self._lock:
            return self.model is not None

    def device_summary(self) -> str:
        with self._lock:
            if self.model is None:
                return ""
            return f"{self.model.device} · {self.model.precision}"

    def set_job_active(self, active: bool):
        with self._lock:
            self._job_active = active
            self._cond.notify_all()

    def get(self, model_id: str, device: str, precision: str, *, allow_during_job: bool = False) -> MulanModel:
        key = (model_id, device, precision)
        with self._lock:
            if self.model is not None and self._key == key:
                return self.model
            if self._job_active and not allow_during_job:
                raise RuntimeError("Cannot switch or reload model while an encode job is active.")
            if self._active_users > 0:
                raise RuntimeError("Model is currently in use by another operation.")
            if self.model is not None:
                self.model.unload()
                self.model = None
                self._key = None
            self._set("loading", f"Loading {model_id.split('/')[-1]}…")
            try:
                self.model = MulanModel(model_id, device, precision)
            except Exception as e:
                self._set("error", f"{type(e).__name__}: {e}")
                raise
            self._key = key
            self._set("ready", f"{model_id.split('/')[-1]} · {self.model.device} · {self.model.precision}")
            return self.model

    @contextlib.contextmanager
    def acquire(self, model_id: str, device: str, precision: str, *, allow_during_job: bool = False):
        """Hold a reference to the loaded model so it cannot be unloaded mid-inference."""
        m = self.get(model_id, device, precision, allow_during_job=allow_during_job)
        with self._lock:
            if self.model is not m:
                raise RuntimeError("Model was unloaded before inference started.")
            self._active_users += 1
        try:
            yield m
        finally:
            with self._lock:
                self._active_users = max(0, self._active_users - 1)
                self._cond.notify_all()

    def unload(self, force: bool = False) -> bool:
        """Unload the model and release VRAM. Returns False if refused because busy."""
        with self._lock:
            if not force and (self._job_active or self._active_users > 0):
                return False
            m = self.model
            self.model = None
            self._key = None
            if m is not None:
                m.unload()
        self._set("unloaded", "")
        return True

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
    busy_changed = Signal(bool)
    toast = Signal(str)
    genres_done = Signal(str)
    find_similar_requested = Signal(int)
    retry_requested = Signal(object)  # list[str]
    preview_requested = Signal(str, str, str)  # path, title, artist

    _job_finished = Signal()
    _task_finished = Signal(str, bool, object, bool, object)  # name, ok, payload, reload_after, callback

    def __init__(self):
        super().__init__()
        self.settings_store = QSettings("muqdj", "encoder")
        self.db: Database | None = None
        self.index: Index | None = None
        self.tracks: dict[int, TrackRow] = {}
        self.models = ModelService()
        self.job: EncodeJob | None = None
        self._job_thread: threading.Thread | None = None
        self._task_thread: threading.Thread | None = None
        self._active_task: str | None = None
        self._stopping = False
        self._last_busy = False

        self._job_finished.connect(self._on_job_finished, Qt.QueuedConnection)
        self._task_finished.connect(self._on_task_finished, Qt.QueuedConnection)

    @property
    def is_busy(self) -> bool:
        return self.job is not None or self._active_task is not None

    @property
    def busy_reason(self) -> str:
        if self.job is not None:
            return "Encoding is in progress"
        if self._active_task:
            return f"Maintenance task ({self._active_task}) is in progress"
        return ""

    def _emit_busy_if_changed(self):
        now = self.is_busy
        if now != self._last_busy:
            self._last_busy = now
            self.busy_changed.emit(now)

    # ── Database lifecycle ────────────────────────────────────────────────────

    def close_db(self) -> bool:
        if self.is_busy:
            return False
        if self.db is not None:
            self.db.close()
            self.db = None
        self.tracks = {}
        self.index = None
        self.data_changed.emit()
        self.db_changed.emit()
        return True

    def open_db(self, path: str):
        if self.is_busy:
            self.toast.emit(f"Cannot switch database: {self.busy_reason}.")
            return
        resolved = str(Path(path).resolve())
        same_as_open = self.db is not None and norm_path(str(self.db.path)) == norm_path(resolved)
        if same_as_open:
            self.db.close()
            self.db = None
        # Validate/open the target before discarding any previously open DB
        new_db = Database(resolved)
        if self.db is not None:
            self.db.close()
        self.db = new_db
        self.settings_store.setValue("last_db", resolved)
        self.add_recent_db(resolved)
        self.reload()
        self.db_changed.emit()

    def new_db(self, path: str):
        if self.is_busy:
            self.toast.emit(f"Cannot create database: {self.busy_reason}.")
            return
        resolved = str(Path(path).resolve())
        if self.db is not None and norm_path(str(self.db.path)) == norm_path(resolved):
            self.close_db()
        for suffix in ("", "-wal", "-shm"):
            p = Path(resolved + suffix)
            if p.exists():
                p.unlink()  # May raise PermissionError if locked by Player/another process
        self.open_db(resolved)

    def reload(self):
        if self.db is None:
            self.tracks = {}
            self.index = None
            self.data_changed.emit()
            return
        self.tracks = {t.id: t for t in self.db.tracks()}
        self.index = Index(self.db)
        self.data_changed.emit()

    # ── Recent databases & per-DB folder sync ─────────────────────────────────

    def recent_dbs(self) -> list[str]:
        raw = self.settings_store.value("recent_dbs") or []
        items = [raw] if isinstance(raw, str) else list(raw)
        seen: set[str] = set()
        out: list[str] = []
        for p in items:
            if not p:
                continue
            key = norm_path(str(p))
            if key not in seen:
                seen.add(key)
                out.append(str(p))
        return out[:MAX_RECENT_DBS]

    def add_recent_db(self, path: str):
        resolved = str(Path(path).resolve())
        key = norm_path(resolved)
        items = [p for p in self.recent_dbs() if norm_path(p) != key]
        items.insert(0, resolved)
        self.settings_store.setValue("recent_dbs", items[:MAX_RECENT_DBS])

    def clear_recent_dbs(self):
        self.settings_store.setValue("recent_dbs", [])

    def _db_folders_key(self, db_path: str) -> str:
        digest = hashlib.sha1(norm_path(db_path).encode("utf-8")).hexdigest()[:16]
        return f"db_folders/{digest}"

    def folders(self) -> list[str]:
        """Return synced folders for the open DB (merging library_roots + saved), or global fallback."""
        if self.db is not None:
            roots = self.db.library_roots()
            saved_raw = self.settings_store.value(self._db_folders_key(str(self.db.path)))
            if saved_raw is None:
                saved = []
            elif isinstance(saved_raw, str):
                saved = [saved_raw] if saved_raw else []
            else:
                saved = [str(x) for x in saved_raw if x]
            merged: list[str] = []
            seen: set[str] = set()
            for r in list(roots) + saved:
                if not r:
                    continue
                k = norm_path(r)
                if k not in seen:
                    seen.add(k)
                    merged.append(os.path.abspath(r))
            if merged:
                return merged
        v = self.settings_store.value("folders") or []
        raw_list = [v] if isinstance(v, str) else list(v)
        return [str(x) for x in raw_list if x]

    def save_folders(self, folders: list[str]):
        cleaned = deduplicate_roots(folders) if folders else []
        self.settings_store.setValue("folders", cleaned)
        if self.db is not None:
            self.settings_store.setValue(self._db_folders_key(str(self.db.path)), cleaned)

    # ── Settings persistence ──────────────────────────────────────────────────

    def encode_settings(self) -> EncodeSettings:
        raw = self.settings_store.value("encode_settings")
        try:
            return EncodeSettings.from_json(raw) if raw else EncodeSettings()
        except Exception:
            return EncodeSettings()

    def save_encode_settings(self, s: EncodeSettings):
        self.settings_store.setValue("encode_settings", s.to_json())

    # ── Model unload ──────────────────────────────────────────────────────────

    def unload_model(self) -> bool:
        if self.is_busy:
            self.toast.emit("Cannot unload model while a job is running.")
            return False
        if not self.models.is_loaded():
            self.toast.emit("Model is not currently loaded.")
            return True
        if self.models.unload(force=False):
            self.toast.emit("Model unloaded · VRAM freed")
            return True
        self.toast.emit("Model is busy and could not be unloaded right now.")
        return False

    # ── Encode job ────────────────────────────────────────────────────────────

    def start_job(
        self,
        folders: list[str],
        settings: EncodeSettings,
        target_paths: list[str] | None = None,
    ) -> bool:
        if self.db is None or self.is_busy:
            return False

        # Snapshot everything needed on the GUI thread before spawning worker
        db_path = str(self.db.path)
        roots = list(folders)
        r = settings.runtime
        device = r.device
        precision = r.precision

        def report(p: Progress):
            snap = copy.copy(p)
            snap.log = list(p.log)
            self.progress.emit(snap)

        job = EncodeJob(
            db_path,
            roots,
            settings,
            lambda s: self.models.get(s.locked.model_id, device, precision, allow_during_job=True),
            report,
            target_paths=target_paths,
        )
        self.job = job
        self.models.set_job_active(True)
        self.job_running.emit(True)
        self._emit_busy_if_changed()

        def run():
            try:
                job.run()
            finally:
                self._job_finished.emit()

        t = threading.Thread(target=run, name="muqdj-encode", daemon=True)
        self._job_thread = t
        t.start()
        return True

    def _on_job_finished(self):
        self.job = None
        self._job_thread = None
        self.models.set_job_active(False)
        self.job_running.emit(False)
        self._emit_busy_if_changed()
        if not self._stopping and self.db is not None:
            self.reload()

    # ── Async maintenance tasks ───────────────────────────────────────────────

    def run_maintenance(
        self,
        name: str,
        fn: Callable[[Database], Any],
        on_done: Callable[[bool, Any], None] | None = None,
        *,
        reload_after: bool = False,
    ) -> bool:
        """Run a database maintenance callable off the GUI thread under the unified busy lock."""
        if self.db is None:
            self.toast.emit("Open a database first.")
            return False
        if self.is_busy:
            self.toast.emit(f"Busy: {self.busy_reason}.")
            return False

        db = self.db
        self._active_task = name
        self._emit_busy_if_changed()

        def work():
            try:
                result = fn(db)
                self._task_finished.emit(name, True, result, reload_after, on_done)
            except Exception as e:
                log.exception("Maintenance task %s failed", name)
                self._task_finished.emit(name, False, e, False, on_done)

        t = threading.Thread(target=work, name=f"muqdj-{name}", daemon=True)
        self._task_thread = t
        t.start()
        return True

    def _on_task_finished(self, name: str, ok: bool, payload: Any, reload_after: bool, callback: Any):
        self._active_task = None
        self._task_thread = None
        self._emit_busy_if_changed()
        if ok and reload_after and not self._stopping and self.db is not None:
            self.reload()
        if callable(callback):
            try:
                callback(ok, payload)
            except Exception:
                log.exception("Maintenance callback failed for %s", name)

    def update_genres(self, done: Callable[[str], None] | None = None) -> bool:
        """Re-embed genre descriptions with the model and store them; refreshes Library immediately."""
        if self.db is None or self.is_busy:
            return False
        s = self.encode_settings()
        locked = self.db.locked_settings()
        model_id = locked.model_id if locked else s.locked.model_id
        device = s.runtime.device
        precision = s.runtime.precision

        def work(db: Database) -> int:
            with self.models.acquire(model_id, device, precision) as m:
                labels = compute_label_vectors(m)
            db.write_labels("genre", labels)
            return len(labels)

        def finish(ok: bool, payload: Any):
            if ok:
                msg = f"Stored {payload} genres. Library and Player genre tags are up to date."
                self.toast.emit(f"Updated {payload} MuQ genres")
            else:
                msg = f"Could not update genres: {payload}"
                self.toast.emit(msg)
            self.genres_done.emit(msg)
            if callable(done):
                done(msg)

        return self.run_maintenance("genres", work, finish, reload_after=True)

    # ── Clean shutdown ────────────────────────────────────────────────────────

    def shutdown(self, timeout: float = 5.0):
        """Stop active work, join worker threads with timeout, unload model, and close DB."""
        self._stopping = True
        job = self.job
        if job is not None:
            try:
                job.stop()
            except Exception:
                pass
        jt = self._job_thread
        if jt is not None and jt.is_alive():
            jt.join(timeout=timeout)
        tt = self._task_thread
        if tt is not None and tt.is_alive():
            tt.join(timeout=timeout)
        self.job = None
        self._job_thread = None
        self._active_task = None
        self._task_thread = None
        self.models.set_job_active(False)
        try:
            self.models.unload(force=True)
        except Exception:
            pass
        if self.db is not None:
            try:
                self.db.close()
            except Exception:
                pass
            self.db = None
        self.tracks = {}
        self.index = None
