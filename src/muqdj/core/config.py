"""Encoding settings.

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
from dataclasses import asdict, dataclass, field, fields

DEFAULT_MODEL = "OpenMuQ/MuQ-MuLan-large"
SAMPLE_RATE = 24_000
AUDIO_EXTENSIONS = (".mp3", ".flac", ".wav", ".ogg", ".opus", ".m4a", ".aac", ".wma", ".aiff", ".aif", ".alac", ".webm")


@dataclass
class LockedSettings:
    model_id: str = DEFAULT_MODEL
    clip_seconds: float = 10.0
    max_clips: int = 0
    max_minutes: float = 30.0
    storage_dtype: str = "float16"
    store_segments: bool = True

    def describe(self) -> str:
        clips = "all clips" if self.max_clips <= 0 else f"up to {self.max_clips} clips"
        return f"{self.model_id} · {self.clip_seconds:g}s clips · {clips} · first {self.max_minutes:g} min"


@dataclass
class RuntimeSettings:
    device: str = "auto"
    precision: str = "bf16"
    batch_size: int = 8
    decode_workers: int = 4
    extensions: list[str] = field(default_factory=lambda: list(AUDIO_EXTENSIONS))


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
