"""The encoding job. No GUI code here, so the same job runs from the desktop
app, the command line, or a rented cloud GPU.

Flow per track::

    decode thread pool  ->  cut into clips  ->  model in batches  ->  mean  ->  SQLite
    (CPU, runs ahead)                          (GPU)

Decoding runs a few files ahead of the GPU so the GPU never waits on disk.
"""

from __future__ import annotations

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
from .config import SAMPLE_RATE, EncodeSettings
from .db import Database, SettingsMismatch
from .model import MulanModel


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
        if self.done == 0 or self.elapsed <= 0:
            return None
        return (self.total - self.done - self.failed) * self.elapsed / (self.done + self.failed)


class EncodeJob:
    def __init__(self, db_path: str, roots: list[str], settings: EncodeSettings,
                 get_model: Callable[[EncodeSettings], MulanModel], on_progress: Callable[[Progress], None]):
        self.db_path = db_path
        self.roots = roots
        self.settings = settings
        self.get_model = get_model
        self.on_progress = on_progress
        self.stop_event = threading.Event()
        self.resume_event = threading.Event()
        self.resume_event.set()
        self.progress = Progress()

    def stop(self):
        self.stop_event.set()
        self.resume_event.set()

    def pause(self, paused: bool):
        if paused:
            self.resume_event.clear()
        else:
            self.resume_event.set()

    def _emit(self, **changes):
        for k, v in changes.items():
            setattr(self.progress, k, v)
        self.on_progress(self.progress)

    def _log(self, line: str):
        self.progress.log.append(line)
        self.on_progress(self.progress)
        self.progress.log = []

    def run(self):
        locked, runtime = self.settings.locked, self.settings.runtime
        db = Database(self.db_path)
        try:
            current = db.locked_settings()
            if current is not None and current != locked:
                raise SettingsMismatch(f"This database was encoded with {current.describe()}, "
                                       f"but the current settings are {locked.describe()}")
            self._emit(stage="scanning", message="Scanning folders…")
            files = audio.scan(self.roots, runtime.extensions)
            known = db.known_files()
            todo = []
            for root, path in files:
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if known.get(os.path.abspath(path)) == (st.st_size, st.st_mtime):
                    continue
                todo.append((root, path))
            self._emit(total=len(todo), skipped=len(files) - len(todo),
                       message=f"{len(files)} files found, {len(files) - len(todo)} already encoded")
            self._log(f"Found {len(files)} audio files · {len(todo)} to encode")
            if not todo or self.stop_event.is_set():
                self._emit(stage="finished", message="Nothing to do" if not todo else "Stopped")
                return

            self._emit(stage="loading", message="Loading MuQ-MuLan…")
            model = self.get_model(self.settings)
            db.lock_settings(locked, model.dim)
            self._log(f"Model ready on {model.device} · {model.precision}")

            start = time.perf_counter()
            self._emit(stage="encoding", message="Encoding")
            clip_len = int(locked.clip_seconds * SAMPLE_RATE)
            ahead = max(2, runtime.decode_workers * 2)
            with ThreadPoolExecutor(max_workers=max(1, runtime.decode_workers)) as pool:
                queue = deque()
                it = iter(todo)

                def fill():
                    while len(queue) < ahead:
                        nxt = next(it, None)
                        if nxt is None:
                            return
                        queue.append((nxt, pool.submit(self._load, nxt[0], nxt[1], locked.max_minutes)))

                fill()
                while queue and not self.stop_event.is_set():
                    self.resume_event.wait()
                    if self.stop_event.is_set():
                        break
                    (root, path), fut = queue.popleft()
                    fill()
                    self._emit(current=path)
                    try:
                        info, wav = fut.result()
                        if len(wav) < SAMPLE_RATE:
                            raise ValueError("less than one second of audio")
                        track_vec, starts, vecs = embed_waveform(model, wav, locked.clip_seconds, locked.max_clips,
                                                                 runtime.batch_size)
                        if not info.duration:
                            info.duration = len(wav) / SAMPLE_RATE
                        segs = []
                        if locked.store_segments:
                            span = min(clip_len, len(wav))
                            segs = [(s / SAMPLE_RATE, (s + span) / SAMPLE_RATE, v) for s, v in zip(starts, vecs)]
                        db.write_track(info, track_vec, segs, len(wav) / SAMPLE_RATE)
                        p = self.progress
                        self._emit(done=p.done + 1, clips=p.clips + len(starts),
                                   audio_seconds=p.audio_seconds + len(wav) / SAMPLE_RATE,
                                   elapsed=time.perf_counter() - start)
                    except Exception as e:
                        msg = f"{type(e).__name__}: {e}"
                        db.write_failure(path, msg)
                        self._emit(failed=self.progress.failed + 1, elapsed=time.perf_counter() - start)
                        self._log(f"FAILED {path}\n    {msg}")
                for _, fut in queue:
                    fut.cancel()
            stopped = self.stop_event.is_set()
            if self.progress.done:
                from .labels import compute_label_vectors

                db.write_labels("genre", compute_label_vectors(model))
            p = self.progress
            summary = (f"{p.done} encoded, {p.failed} failed, "
                       f"{p.audio_seconds / 3600:.1f} h of audio in {p.elapsed / 60:.1f} min")
            self._log(f"{'Stopped' if stopped else 'Finished'}: {summary}")
            self._emit(stage="stopped" if stopped else "finished", current="", message=summary)
        except Exception as e:
            self._log(traceback.format_exc())
            self._emit(stage="error", message=f"{type(e).__name__}: {e}")
        finally:
            db.close()

    @staticmethod
    def _load(root: str, path: str, max_minutes: float):
        return audio.read_info(root, path), audio.decode(path, max_minutes * 60)


def embed_waveform(model: MulanModel, wav: np.ndarray, clip_seconds: float, max_clips: int, batch_size: int):
    """Cut a waveform into clips, embed them, and average into one track vector.

    Returns (track_vector, clip_start_samples, clip_vectors).
    """
    clip_len = int(clip_seconds * SAMPLE_RATE)
    starts = audio.clip_starts(len(wav), clip_len, max_clips)
    if len(wav) >= clip_len:
        clips = np.stack([wav[s:s + clip_len] for s in starts])
    else:
        clips = wav[None, :]
    vecs = np.concatenate([model.embed_audio(clips[i:i + batch_size]) for i in range(0, len(clips), batch_size)])
    track = vecs.mean(axis=0)
    track /= max(float(np.linalg.norm(track)), 1e-12)
    return track, starts, vecs
