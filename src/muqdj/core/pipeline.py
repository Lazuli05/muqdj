"""The encoding job. No GUI code here, so the same job runs from the desktop
app, the command line, or a rented cloud GPU.

Flow per track::

    decode thread pool  ->  cut into clips  ->  model in batches  ->  mean  ->  SQLite
    (CPU, runs ahead)                          (GPU)

Decoding runs a few files ahead of the GPU so the GPU never waits on disk.
"""

from __future__ import annotations

import copy
import logging
import os
import threading
import time
import traceback
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from . import audio
from .config import SAMPLE_RATE, EncodeSettings, norm_path
from .db import Database, SettingsMismatch
from .model import MulanModel

log = logging.getLogger("muqdj.core.pipeline")


@dataclass
class Progress:
    stage: str = "idle"
    total: int = 0
    done: int = 0
    skipped: int = 0
    failed: int = 0
    clips: int = 0
    audio_seconds: float = 0.0
    elapsed: float = 0.0
    eta_seconds: float | None = None
    current: str = ""
    message: str = ""
    log: list[str] = field(default_factory=list)

    @property
    def clips_per_second(self) -> float:
        return self.clips / self.elapsed if self.elapsed > 0 else 0.0

    @property
    def realtime_factor(self) -> float:
        return self.audio_seconds / self.elapsed if self.elapsed > 0 else 0.0

    @property
    def eta(self) -> float | None:
        if self.eta_seconds is not None:
            return self.eta_seconds
        processed = self.done + self.failed
        if processed == 0 or self.elapsed <= 0:
            return None
        remaining = max(0, self.total - processed)
        return remaining * self.elapsed / processed


class EncodeJob:
    def __init__(
        self,
        db_path: str,
        roots: list[str],
        settings: EncodeSettings,
        get_model: Callable[[EncodeSettings], MulanModel],
        on_progress: Callable[[Progress], None],
        target_paths: list[str] | None = None,
    ):
        self.db_path = db_path
        self.roots = list(roots)
        self.settings = settings
        self.get_model = get_model
        self.on_progress = on_progress
        self.target_paths = list(target_paths) if target_paths else None
        self.stop_event = threading.Event()
        self.resume_event = threading.Event()
        self.resume_event.set()
        self.progress = Progress()
        self._pause_lock = threading.Lock()
        self._paused_at: float | None = None
        self._paused_total = 0.0
        self._recent_durations: deque[float] = deque(maxlen=25)

    def stop(self):
        self.stop_event.set()
        self.pause(False)

    def pause(self, paused: bool):
        with self._pause_lock:
            now = time.perf_counter()
            if paused:
                if self.resume_event.is_set():
                    self._paused_at = now
                    self.resume_event.clear()
            else:
                if self._paused_at is not None:
                    self._paused_total += max(0.0, now - self._paused_at)
                    self._paused_at = None
                self.resume_event.set()

    def _active_elapsed(self, start: float) -> float:
        with self._pause_lock:
            paused = self._paused_total
            if self._paused_at is not None:
                paused += max(0.0, time.perf_counter() - self._paused_at)
        return max(0.0, time.perf_counter() - start - paused)

    def _rolling_eta(self, remaining: int, elapsed: float, processed: int) -> float | None:
        if remaining <= 0:
            return 0.0
        if self._recent_durations:
            avg = sum(self._recent_durations) / len(self._recent_durations)
            return remaining * avg
        if processed > 0 and elapsed > 0:
            return remaining * elapsed / processed
        return None

    def _emit(self, **changes):
        for k, v in changes.items():
            setattr(self.progress, k, v)
        snap = copy.copy(self.progress)
        snap.log = list(self.progress.log)
        self.on_progress(snap)

    def _log(self, line: str):
        self.progress.log = [line]
        snap = copy.copy(self.progress)
        snap.log = [line]
        self.on_progress(snap)
        self.progress.log = []

    def _resolve_todo(self, db: Database, extensions: list[str]) -> tuple[int, list[tuple[str, str]]]:
        if self.target_paths is not None:
            roots = audio.deduplicate_roots(self.roots or db.library_roots())
            todo: list[tuple[str, str]] = []
            for p in self.target_paths:
                abs_p = os.path.abspath(p)
                if not os.path.isfile(abs_p):
                    continue
                chosen_root = os.path.dirname(abs_p)
                norm_p = norm_path(abs_p)
                for r in roots:
                    nr = norm_path(r)
                    if norm_p == nr or norm_p.startswith(nr.rstrip(os.sep) + os.sep):
                        chosen_root = r
                        break
                todo.append((chosen_root, abs_p))
            return len(todo), todo

        files = audio.scan(self.roots, extensions)
        known = db.known_files_normalized()
        todo = []
        for root, path in files:
            try:
                st = os.stat(path)
            except OSError:
                continue
            prev = known.get(norm_path(path))
            if prev is not None and prev[0] == st.st_size and abs(prev[1] - st.st_mtime) < 1e-3:
                continue
            todo.append((root, path))
        return len(files), todo

    def run(self):
        locked, runtime = self.settings.locked, self.settings.runtime
        db = Database(self.db_path)
        try:
            current = db.locked_settings()
            if current is not None and current != locked:
                raise SettingsMismatch(
                    f"This database was encoded with {current.describe()}, "
                    f"but the current settings are {locked.describe()}"
                )
            self._emit(stage="scanning", message="Scanning folders…")
            total_found, todo = self._resolve_todo(db, runtime.extensions)
            skipped = max(0, total_found - len(todo))
            self._emit(
                total=len(todo),
                skipped=skipped,
                message=f"{total_found} files found, {skipped} already encoded",
            )
            self._log(f"Found {total_found} audio files · {len(todo)} to encode")
            if not todo or self.stop_event.is_set():
                self._emit(stage="stopped" if self.stop_event.is_set() else "finished",
                           message="Stopped" if self.stop_event.is_set() else "Nothing to do")
                return

            self._emit(stage="loading", message="Loading MuQ-MuLan…")
            model = self.get_model(self.settings)
            if self.stop_event.is_set():
                self._emit(stage="stopped", message="Stopped before encoding started")
                return

            db.lock_settings(locked, model.dim)
            self._log(f"Model ready on {model.device} · {model.precision}")

            start = time.perf_counter()
            self._emit(stage="encoding", message="Encoding")
            clip_len = int(locked.clip_seconds * SAMPLE_RATE)
            # Bound decode lookahead so long mixes don't explode RAM
            ahead = min(max(2, runtime.decode_workers * 2), 6 if locked.max_minutes >= 15 or locked.max_minutes == 0 else 10)
            pool = ThreadPoolExecutor(max_workers=max(1, runtime.decode_workers))
            try:
                queue = deque()
                it = iter(todo)

                def fill():
                    while len(queue) < ahead and not self.stop_event.is_set():
                        nxt = next(it, None)
                        if nxt is None:
                            return
                        queue.append((nxt, pool.submit(self._load, nxt[0], nxt[1], locked.max_minutes)))

                fill()
                while queue and not self.stop_event.is_set():
                    while not self.resume_event.wait(0.2):
                        if self.stop_event.is_set():
                            break
                    if self.stop_event.is_set():
                        break
                    (root, path), fut = queue.popleft()
                    fill()
                    self._emit(current=path)
                    item_start = time.perf_counter()
                    try:
                        info, wav = fut.result()
                        if len(wav) < SAMPLE_RATE:
                            raise ValueError("less than one second of audio")
                        track_vec, starts, vecs = embed_waveform(
                            model, wav, locked.clip_seconds, locked.max_clips, runtime.batch_size
                        )
                        if not info.duration:
                            info.duration = len(wav) / SAMPLE_RATE
                        segs = []
                        if locked.store_segments:
                            span = min(clip_len, len(wav))
                            segs = [(s / SAMPLE_RATE, (s + span) / SAMPLE_RATE, v) for s, v in zip(starts, vecs)]
                        db.write_track(info, track_vec, segs, len(wav) / SAMPLE_RATE)
                        self._recent_durations.append(max(0.05, time.perf_counter() - item_start))
                        p = self.progress
                        elapsed = self._active_elapsed(start)
                        done = p.done + 1
                        remaining = max(0, p.total - done - p.failed)
                        self._emit(
                            done=done,
                            clips=p.clips + len(starts),
                            audio_seconds=p.audio_seconds + len(wav) / SAMPLE_RATE,
                            elapsed=elapsed,
                            eta_seconds=self._rolling_eta(remaining, elapsed, done + p.failed),
                        )
                    except Exception as e:
                        msg = f"{type(e).__name__}: {e}"
                        log.warning("Encode failed for %s: %s", path, msg)
                        db.write_failure(path, msg)
                        elapsed = self._active_elapsed(start)
                        failed = self.progress.failed + 1
                        remaining = max(0, self.progress.total - self.progress.done - failed)
                        self._emit(
                            failed=failed,
                            elapsed=elapsed,
                            eta_seconds=self._rolling_eta(remaining, elapsed, self.progress.done + failed),
                        )
                        self._log(f"FAILED {path}\n    {msg}")
                for _, fut in queue:
                    fut.cancel()
            finally:
                pool.shutdown(wait=not self.stop_event.is_set(), cancel_futures=True)

            stopped = self.stop_event.is_set()
            if not stopped and self.progress.done:
                from .labels import compute_label_vectors

                self._emit(stage="labeling", current="", message="Updating zero-shot genre labels…")
                db.write_labels("genre", compute_label_vectors(model))
            p = self.progress
            summary = (
                f"{p.done} encoded, {p.failed} failed, "
                f"{p.audio_seconds / 3600:.1f} h of audio in {p.elapsed / 60:.1f} min"
            )
            self._log(f"{'Stopped' if stopped else 'Finished'}: {summary}")
            self._emit(stage="stopped" if stopped else "finished", current="", eta_seconds=0.0, message=summary)
        except Exception as e:
            log.exception("Encode job failed")
            self._log(traceback.format_exc())
            self._emit(stage="error", current="", message=f"{type(e).__name__}: {e}")
        finally:
            db.close()

    @staticmethod
    def _load(root: str, path: str, max_minutes: float):
        return audio.read_info(root, path), audio.decode(path, max_minutes * 60)


def embed_waveform(model: MulanModel, wav: np.ndarray, clip_seconds: float, max_clips: int, batch_size: int):
    """Cut a waveform into clips, embed them lazily in batches, and average into one track vector.

    Returns ``(track_vector, clip_start_samples, clip_vectors)``.
    """
    clip_len = int(clip_seconds * SAMPLE_RATE)
    starts = audio.clip_starts(len(wav), clip_len, max_clips)
    bs = max(1, int(batch_size))
    out_batches: list[np.ndarray] = []
    if len(wav) >= clip_len:
        for i in range(0, len(starts), bs):
            batch_starts = starts[i:i + bs]
            batch = np.stack([wav[s:s + clip_len] for s in batch_starts])
            out_batches.append(model.embed_audio(batch))
    else:
        out_batches.append(model.embed_audio(wav[None, :]))
    vecs = np.concatenate(out_batches, axis=0)
    track = vecs.mean(axis=0).astype(np.float32, copy=False)
    norm = float(np.linalg.norm(track))
    if not np.isfinite(track).all() or norm < 1e-12:
        raise RuntimeError("Track embedding collapsed to zero or non-finite values")
    track /= norm
    return track, starts, vecs
