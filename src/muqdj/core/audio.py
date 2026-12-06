"""Reading audio files: tags with mutagen, samples with PyAV (FFmpeg).

MuQ-MuLan expects mono float32 audio at 24 kHz, so every file is decoded
and resampled to exactly that, whatever its original format.
"""

from __future__ import annotations

import os
from pathlib import Path

import av
import numpy as np

from .config import SAMPLE_RATE
from .db import TrackInfo


def scan(roots: list[str], extensions: list[str]) -> list[tuple[str, str]]:
    exts = {e.lower() for e in extensions}
    found = []
    for root in roots:
        for dirpath, _, names in os.walk(root):
            for name in names:
                if os.path.splitext(name)[1].lower() in exts:
                    found.append((root, os.path.join(dirpath, name)))
    found.sort(key=lambda x: x[1].lower())
    return found


def decode(path: str, max_seconds: float) -> np.ndarray:
    limit = int(max_seconds * SAMPLE_RATE) if max_seconds > 0 else None
    chunks: list[np.ndarray] = []
    total = 0
    with av.open(path) as container:
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                chunk = out.to_ndarray().reshape(-1)
                chunks.append(chunk)
                total += len(chunk)
            if limit and total >= limit:
                break
        else:
            for out in resampler.resample(None):
                chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, np.float32)
    wav = np.concatenate(chunks).astype(np.float32, copy=False)
    return wav[:limit] if limit else wav


def read_info(root: str, path: str) -> TrackInfo:
    st = os.stat(path)
    tags: dict = {}
    duration = 0.0
    try:
        import mutagen

        f = mutagen.File(path, easy=True)
        if f is not None:
            duration = float(getattr(f.info, "length", 0.0) or 0.0)
            tags = {k: (v[0] if isinstance(v, list) and v else v) for k, v in (f.tags or {}).items()}
    except Exception:
        pass
    return TrackInfo(
        path=os.path.abspath(path),
        rel_path=os.path.relpath(path, root).replace("\\", "/"),
        library_root=os.path.abspath(root),
        file_size=st.st_size,
        file_mtime=st.st_mtime,
        title=str(tags.get("title") or Path(path).stem),
        artist=str(tags.get("artist") or tags.get("albumartist") or ""),
        album=str(tags.get("album") or ""),
        genre=str(tags.get("genre") or ""),
        year=_int(tags.get("date") or tags.get("year")),
        track_no=_int(tags.get("tracknumber")),
        duration=duration,
    )


def clip_starts(n_samples: int, clip: int, max_clips: int) -> list[int]:
    """Evenly spaced clip start positions that cover the whole track.

    The first clip starts at 0, the last one ends exactly at the end, and
    the rest are spread between them with no gaps. ``max_clips`` thins this
    down to fewer evenly spaced clips (0 = keep them all).
    """
    if n_samples <= clip:
        return [0]
    count = -(-(n_samples - clip) // clip) + 1
    if max_clips > 0:
        count = min(count, max_clips)
    if count == 1:
        return [(n_samples - clip) // 2]
    return [round(i * (n_samples - clip) / (count - 1)) for i in range(count)]


def _int(value) -> int | None:
    if value is None:
        return None
    digits = "".join(c for c in str(value).split("/")[0][:4] if c.isdigit())
    return int(digits) if digits else None
