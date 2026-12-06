"""Everything the player shows besides the audio: cover art, lyrics, and the
spectrum that drives the visualizer. No Qt here, so it is easy to test."""

from __future__ import annotations

import os
import re
from pathlib import Path

import numpy as np

from . import audio
from .config import SAMPLE_RATE

COVER_NAMES = ("cover", "folder", "front", "album", "albumart")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")


def find_cover(folder: str, track_path: str) -> bytes | None:
    """Cover image bytes: a picture in the album folder first, then art embedded in the file."""
    try:
        images = [f for f in os.listdir(folder) if f.lower().endswith(IMAGE_EXTS)]
    except OSError:
        images = []
    if images:
        images.sort(key=lambda f: (not any(n in f.lower() for n in COVER_NAMES), "back" in f.lower(), f.lower()))
        try:
            return Path(folder, images[0]).read_bytes()
        except OSError:
            pass
    return embedded_cover(track_path)


def embedded_cover(path: str) -> bytes | None:
    try:
        import mutagen

        f = mutagen.File(path)
    except Exception:
        return None
    if f is None:
        return None
    pictures = getattr(f, "pictures", None)
    if pictures:
        front = [p for p in pictures if getattr(p, "type", 0) == 3]
        return (front or pictures)[0].data
    tags = f.tags or {}
    try:
        for key in tags.keys():
            if str(key).startswith("APIC"):
                return tags[key].data
        if "covr" in tags:
            return bytes(tags["covr"][0])
        if "metadata_block_picture" in tags:
            import base64

            from mutagen.flac import Picture

            return Picture(base64.b64decode(tags["metadata_block_picture"][0])).data
    except Exception:
        return None
    return None


_STAMP = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")


def parse_lrc(text: str) -> tuple[list[tuple[float, str]], list[str]]:
    """Returns (timed lines, plain lines). Timed is empty for unsynced lyrics."""
    timed, plain = [], []
    for raw in text.splitlines():
        stamps = _STAMP.findall(raw)
        line = _STAMP.sub("", raw).strip()
        if stamps:
            for m, s in stamps:
                timed.append((int(m) * 60 + float(s.replace(":", ".")), line))
        elif not re.match(r"^\[[a-zA-Z]+:.*\]$", raw.strip()):
            plain.append(raw.strip())
    timed.sort(key=lambda x: x[0])
    while plain and not plain[0]:
        plain.pop(0)
    return timed, plain


def load_lyrics(path: str) -> tuple[list[tuple[float, str]], list[str]]:
    p = Path(path)
    for cand in (p.with_suffix(".lrc"), Path(str(p) + ".lrc"), p.with_suffix(".txt")):
        if cand.exists():
            try:
                timed, plain = parse_lrc(cand.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if timed or any(plain):
                return timed, plain
    text = embedded_lyrics(path)
    return parse_lrc(text) if text else ([], [])


def embedded_lyrics(path: str) -> str | None:
    try:
        import mutagen

        f = mutagen.File(path)
    except Exception:
        return None
    if f is None or not f.tags:
        return None
    tags = f.tags
    for key in ("lyrics", "LYRICS", "unsyncedlyrics", "UNSYNCEDLYRICS", "\xa9lyr"):
        try:
            if key in tags:
                v = tags[key]
                return str(v[0] if isinstance(v, list) else v)
        except Exception:
            pass
    try:
        for key in tags.keys():
            if str(key).startswith("USLT"):
                return str(tags[key].text)
    except Exception:
        pass
    return None


def spectrum(path: str, fps: int = 30, bands: int = 24, fmin: float = 40.0, fmax: float = 11000.0) -> np.ndarray:
    """Loudness per frequency band, ``fps`` frames per second, values 0..1.

    Computed once per track ahead of time, then the visualizer just looks up
    the frame for the current playback position.
    """
    wav = audio.decode(path, 0)
    hop = SAMPLE_RATE // fps
    n_fft = 2048
    frames = max(1, len(wav) // hop)
    wav = np.pad(wav, (n_fft // 2, n_fft))
    freqs = np.fft.rfftfreq(n_fft, 1 / SAMPLE_RATE)
    edges = np.geomspace(fmin, fmax, bands + 1)
    bins = [np.where((freqs >= lo) & (freqs < hi))[0] for lo, hi in zip(edges[:-1], edges[1:])]
    bins = [b if len(b) else np.array([np.searchsorted(freqs, lo)]) for b, lo in zip(bins, edges[:-1])]
    window = np.hanning(n_fft).astype(np.float32)
    out = np.empty((frames, bands), np.float32)
    for start in range(0, frames, 1024):
        idx = np.arange(start, min(frames, start + 1024))
        chunk = np.lib.stride_tricks.sliding_window_view(wav, n_fft)[idx * hop] * window
        power = np.abs(np.fft.rfft(chunk, axis=1)) ** 2
        out[idx] = np.stack([power[:, b].mean(axis=1) for b in bins], axis=1)
    db = 10 * np.log10(out + 1e-10)
    db += np.linspace(0, 9, bands, dtype=np.float32)
    top = np.percentile(db, 99.5)
    return np.clip((db - (top - 50)) / 50, 0, 1).astype(np.float32)
