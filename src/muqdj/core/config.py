"""Encoding settings and shared normalization helpers.

Settings are split in two groups:

* *Locked* settings change what the embeddings mean (which model, how a
  track is cut into clips). They are written into the database's ``meta``
  table the first time you encode, and every later run on that database
  must use the same values, otherwise nearest-neighbour distances between
  old and new tracks would be meaningless.
* *Runtime* settings only change how fast the work happens (device, batch
  size, threads). They can be different on every run, which is what lets a
  laptop start a database and a rented cloud GPU finish it.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field, fields

DEFAULT_MODEL = "OpenMuQ/MuQ-MuLan-large"
SAMPLE_RATE = 24_000
AUDIO_EXTENSIONS = (".mp3", ".flac", ".wav", ".ogg", ".opus", ".m4a", ".aac", ".wma", ".aiff", ".aif", ".alac", ".webm")

_ARTIST_SPLIT = re.compile(r"\s*(?:;|,|&|\b(?:feat\.?|ft\.?|featuring|with|x)(?=\s|$)|/)\s*", re.I)


def norm_path(path: str) -> str:
    """Canonical path key for equality comparisons (case-folded on Windows)."""
    return os.path.normcase(os.path.abspath(str(path)))


def artist_names(raw: str) -> list[str]:
    """Split a multi-artist tag into normalized individual artist names."""
    if not raw or not raw.strip():
        return []
    parts = [p.strip() for p in _ARTIST_SPLIT.split(raw) if p and p.strip()]
    seen: list[str] = []
    seen_lower: set[str] = set()
    for p in parts:
        low = p.lower()
        if low not in seen_lower:
            seen_lower.add(low)
            seen.append(p)
    return seen


@dataclass
class LockedSettings:
    model_id: str = DEFAULT_MODEL
    clip_seconds: float = 10.0
    max_clips: int = 0
    max_minutes: float = 30.0
    storage_dtype: str = "float16"
    store_segments: bool = True

    def __post_init__(self):
        if not self.model_id or not str(self.model_id).strip():
            raise ValueError("model_id must not be empty")
        if self.clip_seconds <= 0:
            raise ValueError(f"clip_seconds must be > 0 (got {self.clip_seconds})")
        if self.max_clips < 0:
            raise ValueError(f"max_clips must be >= 0 (got {self.max_clips})")
        if self.max_minutes < 0:
            raise ValueError(f"max_minutes must be >= 0 (got {self.max_minutes})")
        if self.storage_dtype not in ("float16", "float32"):
            raise ValueError(f"storage_dtype must be 'float16' or 'float32' (got {self.storage_dtype!r})")

    def describe(self) -> str:
        clips = "all clips" if self.max_clips <= 0 else f"up to {self.max_clips} clips"
        dur = "full track" if self.max_minutes <= 0 else f"first {self.max_minutes:g} min"
        segs = "segments on" if self.store_segments else "no segments"
        return f"{self.model_id} · {self.clip_seconds:g}s clips · {clips} · {dur} · {self.storage_dtype} · {segs}"


@dataclass
class RuntimeSettings:
    device: str = "auto"
    precision: str = "bf16"
    batch_size: int = 8
    decode_workers: int = 4
    extensions: list[str] = field(default_factory=lambda: list(AUDIO_EXTENSIONS))

    def __post_init__(self):
        if self.precision not in ("bf16", "fp32"):
            self.precision = "bf16"
        self.batch_size = max(1, int(self.batch_size))
        self.decode_workers = max(1, int(self.decode_workers))
        self.extensions = [e.lower() if e.startswith(".") else f".{e.lower()}" for e in self.extensions if e]


@dataclass
class EncodeSettings:
    locked: LockedSettings = field(default_factory=LockedSettings)
    runtime: RuntimeSettings = field(default_factory=RuntimeSettings)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def from_json(cls, text: str) -> "EncodeSettings":
        raw = json.loads(text)
        return cls(locked=_load(LockedSettings, raw.get("locked", {})), runtime=_load(RuntimeSettings, raw.get("runtime", {})))


def _load(kind, raw: dict):
    names = {f.name for f in fields(kind)}
    return kind(**{k: v for k, v in raw.items() if k in names})
