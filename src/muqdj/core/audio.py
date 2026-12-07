"""Reading audio files: tags with mutagen, samples with PyAV (FFmpeg).

MuQ-MuLan expects mono float32 audio at 24 kHz, so every file is decoded
and resampled to exactly that, whatever its original format.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

import av
import numpy as np

from .config import SAMPLE_RATE, norm_path
from .db import TrackInfo

_YEAR_RE = re.compile(r"\b(1[0-9]{3}|2[0-9]{3})\b")
_DB_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)")


@dataclass
class AudioSpecs:
    codec: str = ""
    bitrate_kbps: int = 0
    sample_rate: int = 0
    bit_depth: int = 0
    channels: int = 0
    replaygain_db: float | None = None
    replaygain_peak: float | None = None

    def lcd_summary(self) -> str:
        parts = []
        if self.codec:
            parts.append(self.codec.upper())
        if self.bit_depth:
            parts.append(f"{self.bit_depth}B")
        if self.sample_rate:
            khz = self.sample_rate / 1000.0
            parts.append(f"{khz:.1f}KHZ" if khz % 1 else f"{int(khz)}KHZ")
        if self.bitrate_kbps:
            parts.append(f"{self.bitrate_kbps}K")
        return " · ".join(parts)


def deduplicate_roots(roots: list[str]) -> list[str]:
    """Remove duplicate or nested roots so overlapping folders are never scanned twice."""
    cleaned: list[tuple[str, str]] = []
    for r in roots:
        if not r:
            continue
        abs_r = os.path.abspath(r)
        cleaned.append((norm_path(abs_r), abs_r))
    # Shorter paths first so parent directories precede subdirectories
    cleaned.sort(key=lambda item: (len(item[0]), item[0]))
    kept: list[tuple[str, str]] = []
    sep = os.sep
    for np_r, abs_r in cleaned:
        prefix_hit = False
        for kept_np, _ in kept:
            if np_r == kept_np or np_r.startswith(kept_np.rstrip(sep) + sep):
                prefix_hit = True
                break
        if not prefix_hit:
            kept.append((np_r, abs_r))
    return [abs_r for _, abs_r in kept]


def scan(roots: list[str], extensions: list[str]) -> list[tuple[str, str]]:
    exts = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in extensions}
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for root in deduplicate_roots(roots):
        if not os.path.isdir(root):
            continue
        for dirpath, _, names in os.walk(root):
            for name in names:
                if os.path.splitext(name)[1].lower() in exts:
                    full = os.path.join(dirpath, name)
                    key = norm_path(full)
                    if key not in seen:
                        seen.add(key)
                        found.append((root, full))
    found.sort(key=lambda x: x[1].lower())
    return found


def decode(path: str, max_seconds: float) -> np.ndarray:
    limit = int(max_seconds * SAMPLE_RATE) if max_seconds > 0 else None
    chunks: list[np.ndarray] = []
    total = 0
    with av.open(path) as container:
        if not container.streams.audio:
            raise ValueError("No audio stream found in file")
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
    if limit:
        wav = wav[:limit]
    if not np.isfinite(wav).all():
        wav = np.nan_to_num(wav, nan=0.0, posinf=0.0, neginf=0.0)
    return wav


def read_info(root: str, path: str) -> TrackInfo:
    st = os.stat(path)
    tags: dict = {}
    duration = 0.0
    try:
        import mutagen

        f = mutagen.File(path, easy=True)
        if f is not None:
            duration = float(getattr(f.info, "length", 0.0) or 0.0)
            tags = {k.lower(): (v[0] if isinstance(v, list) and v else v) for k, v in (f.tags or {}).items()}
        if not tags:
            raw = mutagen.File(path)
            if raw is not None:
                if not duration:
                    duration = float(getattr(raw.info, "length", 0.0) or 0.0)
                if raw.tags:
                    for src_k, dst_k in (
                        ("TIT2", "title"),
                        ("TPE1", "artist"),
                        ("TPE2", "albumartist"),
                        ("TALB", "album"),
                        ("TCON", "genre"),
                        ("TDRC", "date"),
                        ("TYER", "year"),
                        ("TRCK", "tracknumber"),
                    ):
                        if src_k in raw.tags and dst_k not in tags:
                            tags[dst_k] = str(raw.tags[src_k])
    except Exception:
        pass

    abs_path = os.path.abspath(path)
    abs_root = os.path.abspath(root)
    try:
        rel_path = os.path.relpath(abs_path, abs_root).replace("\\", "/")
    except ValueError:
        rel_path = Path(abs_path).name

    return TrackInfo(
        path=abs_path,
        rel_path=rel_path,
        library_root=abs_root,
        file_size=st.st_size,
        file_mtime=st.st_mtime,
        title=str(tags.get("title") or Path(path).stem),
        artist=str(tags.get("artist") or tags.get("albumartist") or ""),
        album=str(tags.get("album") or ""),
        genre=str(tags.get("genre") or ""),
        year=_year(tags.get("date") or tags.get("year")),
        track_no=_int(tags.get("tracknumber")),
        duration=duration,
    )


def read_audio_specs(path: str) -> AudioSpecs:
    """Fast header-only audio format & ReplayGain metadata read via mutagen."""
    specs = AudioSpecs(codec=Path(path).suffix.lstrip(".").upper())
    try:
        import mutagen

        f = mutagen.File(path)
        if f is None:
            return specs
        info = getattr(f, "info", None)
        if info is not None:
            sr = getattr(info, "sample_rate", 0) or 0
            br = getattr(info, "bitrate", 0) or 0
            bd = getattr(info, "bits_per_sample", 0) or 0
            ch = getattr(info, "channels", 0) or 0
            specs.sample_rate = int(sr)
            specs.bitrate_kbps = int(round(br / 1000.0)) if br else 0
            specs.bit_depth = int(bd)
            specs.channels = int(ch)
            codec_name = getattr(info, "codec", None) or getattr(info, "codec_description", None)
            if codec_name:
                specs.codec = str(codec_name).split()[0].upper()[:8]
        tags = getattr(f, "tags", None)
        if tags:
            gain, peak = _extract_replaygain(tags)
            specs.replaygain_db = gain
            specs.replaygain_peak = peak
    except Exception:
        pass
    return specs


def _extract_replaygain(tags) -> tuple[float | None, float | None]:
    gain: float | None = None
    peak: float | None = None
    try:
        items = list(tags.items()) if hasattr(tags, "items") else []
    except Exception:
        return None, None
    for k, v in items:
        key = str(k).lower()
        raw = v
        if isinstance(raw, list) and raw:
            raw = raw[0]
        if hasattr(raw, "text"):
            raw = raw.text[0] if isinstance(raw.text, list) and raw.text else raw.text
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="ignore")
        text = str(raw).strip()
        if "replaygain_track_gain" in key and gain is None:
            m = _DB_RE.search(text)
            if m:
                gain = float(m.group(1))
        elif "replaygain_album_gain" in key and gain is None:
            m = _DB_RE.search(text)
            if m:
                gain = float(m.group(1))
        elif "replaygain_track_peak" in key and peak is None:
            m = _DB_RE.search(text)
            if m:
                peak = float(m.group(1))
        elif "replaygain_album_peak" in key and peak is None:
            m = _DB_RE.search(text)
            if m:
                peak = float(m.group(1))
    return gain, peak


def clip_starts(n_samples: int, clip: int, max_clips: int) -> list[int]:
    """Evenly spaced clip start positions that cover the whole track.

    The first clip starts at 0, the last one ends exactly at the end, and
    the rest are spread between them with no gaps. ``max_clips`` thins this
    down to fewer evenly spaced clips (0 = keep them all).
    """
    if clip <= 0:
        raise ValueError(f"clip length must be > 0 (got {clip})")
    if n_samples <= clip:
        return [0]
    count = -(-(n_samples - clip) // clip) + 1
    if max_clips > 0:
        count = min(count, max_clips)
    if count == 1:
        return [(n_samples - clip) // 2]
    return [round(i * (n_samples - clip) / (count - 1)) for i in range(count)]


def _year(value) -> int | None:
    if value is None:
        return None
    s = str(value).strip()
    m = _YEAR_RE.search(s)
    if m:
        return int(m.group(1))
    return _int(s)


def _int(value) -> int | None:
    if value is None:
        return None
    part = str(value).strip().split("/")[0].strip()
    digits = "".join(c for c in part[:6] if c.isdigit())
    return int(digits) if digits else None
