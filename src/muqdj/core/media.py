"""Everything the player shows besides the audio: cover art, lyrics, and the
spectrum that drives the visualizer. No Qt here, so it is easy to test."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

import av
import numpy as np

from .config import SAMPLE_RATE
from .logging_util import app_data_dir

COVER_NAMES = ("cover", "front", "folder", "album", "albumart")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
MAX_COVER_BYTES = 20 * 1024 * 1024  # 20 MB safety cap
MIN_COVER_BYTES = 128

_FILTERBANK_CACHE: dict[tuple[int, int, float, float], np.ndarray] = {}


def _is_valid_image_bytes(data: bytes | None) -> bool:
    if not data or len(data) < MIN_COVER_BYTES or len(data) > MAX_COVER_BYTES:
        return False
    return (
        data.startswith(b"\xff\xd8\xff")  # JPEG
        or data.startswith(b"\x89PNG\r\n\x1a\n")  # PNG
        or (data.startswith(b"RIFF") and data[8:12] == b"WEBP")  # WebP
        or data.startswith(b"BM")  # BMP
        or data.startswith((b"GIF87a", b"GIF89a"))  # GIF
    )


def _cover_rank(filename: str) -> tuple[int, int, int, str]:
    low = filename.lower()
    stem = os.path.splitext(low)[0]
    is_small = 1 if ("small" in stem or "thumb" in stem) else 0
    is_back = 1 if ("back" in stem or "cd" in stem or "disc" in stem) else 0
    name_prio = len(COVER_NAMES)
    for idx, key in enumerate(COVER_NAMES):
        if stem == key:
            name_prio = idx
            break
        if key in stem:
            name_prio = min(name_prio, idx + len(COVER_NAMES))
    return (is_back, is_small, name_prio, low)


def find_cover(folder: str, track_path: str) -> bytes | None:
    """Cover image bytes: validated album folder picture first, then art embedded in the file."""
    try:
        images = [f for f in os.listdir(folder) if f.lower().endswith(IMAGE_EXTS)]
    except OSError:
        images = []
    if images:
        images.sort(key=_cover_rank)
        for name in images:
            p = Path(folder, name)
            try:
                if p.stat().st_size > MAX_COVER_BYTES:
                    continue
                data = p.read_bytes()
            except OSError:
                continue
            if _is_valid_image_bytes(data):
                return data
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
        for pic in (front + [p for p in pictures if p not in front]):
            if _is_valid_image_bytes(getattr(pic, "data", None)):
                return pic.data
    tags = f.tags or {}
    try:
        apics = [tags[k] for k in tags.keys() if str(k).startswith("APIC")]
        if apics:
            front = [a for a in apics if getattr(a, "type", 0) == 3]
            for a in (front + [a for a in apics if a not in front]):
                if _is_valid_image_bytes(getattr(a, "data", None)):
                    return a.data
        if "covr" in tags:
            for item in tags["covr"]:
                raw = bytes(item)
                if _is_valid_image_bytes(raw):
                    return raw
        if "metadata_block_picture" in tags:
            import base64
            from mutagen.flac import Picture

            pics = []
            for raw_b64 in tags["metadata_block_picture"]:
                try:
                    pics.append(Picture(base64.b64decode(raw_b64)))
                except Exception:
                    pass
            front = [p for p in pics if getattr(p, "type", 0) == 3]
            for p in (front + [p for p in pics if p not in front]):
                if _is_valid_image_bytes(p.data):
                    return p.data
        if "WM/Picture" in tags:
            for item in tags["WM/Picture"]:
                raw = getattr(item, "value", None)
                if isinstance(raw, (bytes, bytearray)):
                    # ASF WM/Picture binary layout: 1B type, 4B size, null-term UTF-16LE mime, null-term UTF-16LE desc, data
                    extracted = _extract_asf_picture(bytes(raw))
                    if _is_valid_image_bytes(extracted):
                        return extracted
    except Exception:
        return None
    return None


def _extract_asf_picture(raw: bytes) -> bytes | None:
    for sig in (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"RIFF"):
        pos = raw.find(sig)
        if pos != -1:
            return raw[pos:]
    return None


_STAMP = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
_ENHANCED_STAMP = re.compile(r"<\d+:\d+(?:[.:]\d+)?>")
_OFFSET_TAG = re.compile(r"^\[offset:\s*([+-]?\d+)\s*\]$", re.I)
_META_TAG = re.compile(r"^\[[a-zA-Z]+:.*\]$")


def parse_lrc(text: str) -> tuple[list[tuple[float, str]], list[str]]:
    """Returns (timed lines, plain lines). Timed is empty for unsynced lyrics.

    Supports ``[offset:±ms]`` global shifts, strips UTF-8 BOM and enhanced
    word-level ``<mm:ss.xx>`` timestamps cleanly.
    """
    if not text:
        return [], []
    clean = text.lstrip("\ufeff")
    offset_sec = 0.0
    timed: list[tuple[float, str]] = []
    plain: list[str] = []

    for raw in clean.splitlines():
        stripped = raw.strip()
        m_off = _OFFSET_TAG.match(stripped)
        if m_off:
            try:
                offset_sec = int(m_off.group(1)) / 1000.0
            except ValueError:
                pass
            continue
        stamps = _STAMP.findall(raw)
        line = _ENHANCED_STAMP.sub("", _STAMP.sub("", raw)).strip()
        if stamps:
            for m, s in stamps:
                t = max(0.0, int(m) * 60 + float(s.replace(":", ".")) + offset_sec)
                timed.append((t, line))
        elif not _META_TAG.match(stripped):
            plain.append(stripped)

    timed.sort(key=lambda x: x[0])
    while plain and not plain[0]:
        plain.pop(0)
    while plain and not plain[-1]:
        plain.pop()
    return timed, plain


def _read_text_auto(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp1252", "shift_jis", "gbk", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def load_lyrics(path: str) -> tuple[list[tuple[float, str]], list[str]]:
    p = Path(path)
    for cand in (p.with_suffix(".lrc"), Path(str(p) + ".lrc"), p.with_suffix(".txt")):
        if cand.exists():
            try:
                timed, plain = parse_lrc(_read_text_auto(cand))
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
    # Prefer ID3 SYLT (synced lyrics) when present
    try:
        for key in tags.keys():
            if str(key).startswith("SYLT"):
                frame = tags[key]
                lines = []
                for txt, ts in getattr(frame, "text", []) or []:
                    sec = float(ts) / 1000.0
                    m, s = divmod(max(0.0, sec), 60.0)
                    lines.append(f"[{int(m):02d}:{s:05.2f}]{txt}")
                if lines:
                    return "\n".join(lines)
    except Exception:
        pass
    for key in ("lyrics", "LYRICS", "unsyncedlyrics", "UNSYNCEDLYRICS", "\xa9lyr", "WM/Lyrics"):
        try:
            if key in tags:
                v = tags[key]
                val = v[0] if isinstance(v, list) else v
                text = str(getattr(val, "value", val))
                if text.strip():
                    return text
        except Exception:
            pass
    try:
        for key in tags.keys():
            if str(key).startswith("USLT"):
                txt = str(tags[key].text)
                if txt.strip():
                    return txt
    except Exception:
        pass
    return None


def _filterbank(n_fft: int, bands: int, fmin: float, fmax: float) -> np.ndarray:
    key = (n_fft, bands, fmin, fmax)
    fb = _FILTERBANK_CACHE.get(key)
    if fb is not None:
        return fb
    freqs = np.fft.rfftfreq(n_fft, 1.0 / SAMPLE_RATE)
    edges = np.geomspace(fmin, fmax, bands + 2)
    fb = np.zeros((len(freqs), bands), dtype=np.float32)
    for b in range(bands):
        lo, mid, hi = edges[b], edges[b + 1], edges[b + 2]
        up = (freqs >= lo) & (freqs <= mid)
        dn = (freqs > mid) & (freqs <= hi)
        if up.any():
            fb[up, b] = (freqs[up] - lo) / max(mid - lo, 1e-6)
        if dn.any():
            fb[dn, b] = (hi - freqs[dn]) / max(hi - mid, 1e-6)
        s = float(fb[:, b].sum())
        if s > 1e-9:
            fb[:, b] /= s
        else:
            idx = int(np.clip(np.searchsorted(freqs, mid), 0, len(freqs) - 1))
            fb[idx, b] = 1.0
    _FILTERBANK_CACHE[key] = fb
    return fb


def _spectrum_cache_path(path: str, fps: int, bands: int, fmin: float, fmax: float) -> Path | None:
    if os.environ.get("MUQDJ_NO_SPECTRUM_CACHE") == "1":
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = f"v2|{os.path.abspath(path)}|{st.st_size}|{st.st_mtime_ns}|{fps}|{bands}|{fmin}|{fmax}"
    digest = hashlib.sha1(key.encode("utf-8", errors="ignore")).hexdigest()
    d = app_data_dir() / "cache" / "spectrum"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{digest}.npz"


def spectrum(path: str, fps: int = 30, bands: int = 24, fmin: float = 40.0, fmax: float = 11000.0) -> np.ndarray:
    """Loudness per frequency band, ``fps`` frames per second, values 0..1.

    Streams audio directly through PyAV in small chunks (constant memory even
    for multi-hour DJ mixes), applies a precomputed log-spaced triangular
    filterbank, enforces a silence floor so silent tracks stay at 0, and
    caches compact quantized results on disk.
    """
    cache_path = _spectrum_cache_path(path, fps, bands, fmin, fmax)
    if cache_path is not None and cache_path.exists():
        try:
            with np.load(cache_path) as data:
                arr = data["s"]
                if arr.ndim == 2 and arr.shape[1] == bands:
                    return (arr.astype(np.float32) / 255.0)
        except Exception:
            pass

    hop = max(1, int(round(SAMPLE_RATE / max(1, fps))))
    n_fft = 2048
    window = np.hanning(n_fft).astype(np.float32)
    fb = _filterbank(n_fft, bands, fmin, fmax)

    # Stream-decode in chunks with a left-padded ring buffer so memory stays small
    buf = np.zeros(n_fft // 2, dtype=np.float32)
    frame_chunks: list[np.ndarray] = []
    block_frames = 512

    def _drain(flush: bool = False):
        nonlocal buf
        if flush:
            buf = np.concatenate([buf, np.zeros(n_fft, dtype=np.float32)])
        avail = (len(buf) - n_fft) // hop + 1 if len(buf) >= n_fft else 0
        if avail <= 0:
            return
        if not flush and avail < block_frames:
            return
        view = np.lib.stride_tricks.sliding_window_view(buf, n_fft)
        idx = np.arange(avail) * hop
        chunks = view[idx] * window
        power = np.abs(np.fft.rfft(chunks, axis=1)) ** 2
        frame_chunks.append((power @ fb).astype(np.float32, copy=False))
        consumed = avail * hop
        buf = buf[consumed:].copy() if not flush else np.zeros(0, dtype=np.float32)

    with av.open(path) as container:
        if not container.streams.audio:
            return np.zeros((1, bands), dtype=np.float32)
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                arr = out.to_ndarray().reshape(-1).astype(np.float32, copy=False)
                if len(arr):
                    buf = np.concatenate([buf, arr])
                    if len(buf) >= n_fft + block_frames * hop:
                        _drain(flush=False)
        for out in resampler.resample(None):
            arr = out.to_ndarray().reshape(-1).astype(np.float32, copy=False)
            if len(arr):
                buf = np.concatenate([buf, arr])
    _drain(flush=True)

    if not frame_chunks:
        return np.zeros((1, bands), dtype=np.float32)

    raw_power = np.concatenate(frame_chunks, axis=0)
    db = 10.0 * np.log10(np.maximum(raw_power, 0.0) + 1e-10)
    db += np.linspace(0.0, 9.0, bands, dtype=np.float32)
    # Absolute dBFS floor prevents completely silent audio from normalizing to 1.0
    top = max(float(np.percentile(db, 99.5)), -45.0)
    result = np.clip((db - (top - 50.0)) / 50.0, 0.0, 1.0).astype(np.float32)

    if cache_path is not None:
        try:
            q = np.clip(np.round(result * 255.0), 0, 255).astype(np.uint8)
            tmp = cache_path.with_suffix(".tmp.npz")
            np.savez_compressed(tmp, s=q)
            os.replace(tmp, cache_path)
        except Exception:
            pass

    return result
