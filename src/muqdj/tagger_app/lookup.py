"""Online sources: MusicBrainz, iTunes Search, Cover Art Archive and LRCLIB.
No keys needed. Per-host rate limits, retries, instant cancel, and per-request
network error tracking prevent cache poisoning and respect API guidelines."""

from __future__ import annotations

import email.utils
import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage

from .. import __version__
from .match import lucene, norm, score_song, sim
from .tags import is_synced

UA = f"MuQDJ-Tagger/{__version__} (https://github.com/muqdj)"
MB = "https://musicbrainz.org/ws/2/"
ITUNES = "https://itunes.apple.com/"
LRCLIB = "https://lrclib.net/api/"
MAX_RESPONSE_BYTES = 25 * 1024 * 1024  # 25 MB cap
_RETRY_CODES = {429, 500, 502, 503, 504}


class _Pacer:
    """Thread-safe minimum-interval rate limiter that reserves slots without holding its lock during wait."""

    def __init__(self, interval: float, burst: int = 1):
        self.interval = interval
        self.burst = max(1, burst)
        self._lock = threading.Lock()
        self._next = 0.0
        self._tokens = float(self.burst)
        self._last = time.monotonic()

    def wait(self, cancel: threading.Event):
        if self.burst <= 1:
            with self._lock:
                now = time.monotonic()
                slot = max(now, self._next)
                self._next = slot + self.interval
            delay = slot - now
        else:
            with self._lock:
                now = time.monotonic()
                elapsed = now - self._last
                self._last = now
                self._tokens = min(float(self.burst), self._tokens + elapsed / self.interval)
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    delay = 0.0
                else:
                    need = (1.0 - self._tokens) * self.interval
                    self._tokens = 0.0
                    delay = need
        if delay > 0:
            if cancel.wait(delay):
                raise Cancelled()


_HOST_PACERS = {
    "musicbrainz.org": _Pacer(1.1, burst=1),          # Strictly <= 1 req/s per MusicBrainz policy
    "itunes.apple.com": _Pacer(3.35, burst=3),        # ~18 req/min steady-state with small burst
}
_HOST_SEMAPHORES = {
    "lrclib.net": threading.Semaphore(4),
    "coverartarchive.org": threading.Semaphore(4),
}

# Genre acronym / special-casing table
_GENRE_SPECIAL = {
    "r&b": "R&B",
    "rnb": "R&B",
    "r&b/soul": "R&B/Soul",
    "edm": "EDM",
    "idm": "IDM",
    "dnb": "DnB",
    "d&b": "D&B",
    "ebm": "EBM",
    "mpb": "MPB",
    "ost": "OST",
    "aor": "AOR",
    "nwobhm": "NWOBHM",
    "uk": "UK",
    "us": "US",
    "dj": "DJ",
    "k-pop": "K-Pop",
    "j-pop": "J-Pop",
    "j-rock": "J-Rock",
    "c-pop": "C-Pop",
    "hip-hop": "Hip-Hop",
    "lo-fi": "Lo-Fi",
    "hi-nrg": "Hi-NRG",
    "nu-disco": "Nu-Disco",
    "post-punk": "Post-Punk",
    "post-rock": "Post-Rock",
    "synth-pop": "Synth-Pop",
    "alt-rock": "Alt-Rock",
    "art-rock": "Art-Rock",
    "prog-rock": "Prog-Rock",
    "trip-hop": "Trip-Hop",
    "and": "and",
    "of": "of",
    "the": "the",
}


def format_genre(raw: str) -> str:
    """Format a MusicBrainz/tag genre string cleanly while preserving acronyms like R&B, EDM, UK Garage."""
    s = (raw or "").strip()
    if not s:
        return ""
    low = s.lower()
    if low in _GENRE_SPECIAL:
        return _GENRE_SPECIAL[low]
    words = s.split()
    out = []
    for idx, w in enumerate(words):
        wl = w.lower()
        if wl in _GENRE_SPECIAL:
            val = _GENRE_SPECIAL[wl]
            out.append(val.title() if idx == 0 and wl in ("and", "of", "the") else val)
        elif "/" in w:
            parts = [format_genre(p) for p in w.split("/")]
            out.append("/".join(parts))
        elif "-" in w:
            parts = w.split("-")
            out.append("-".join(_GENRE_SPECIAL.get(p.lower(), p.capitalize()) for p in parts))
        else:
            out.append(w.capitalize())
    return " ".join(out)


class Cancelled(Exception):
    pass


@dataclass
class Cover:
    data: bytes
    mime: str
    width: int
    height: int
    source: str


@dataclass
class LyricsResult:
    text: str | None = None
    synced: bool = False
    instrumental: bool = False
    source: str = ""


@dataclass
class RTrack:
    title: str
    artist: str
    number: int
    total: int
    disc: int
    discs: int
    duration: float
    recording_id: str = ""


@dataclass
class Release:
    title: str
    artist: str
    year: str
    genre: str
    release_id: str
    group_id: str
    cover_url: str
    source: str
    tracks: list[RTrack] = field(default_factory=list)


@dataclass
class Song:
    tags: dict[str, str]
    score: float
    source: str
    cover_url: str = ""


def _parse_retry_after(header_val: str | None) -> float | None:
    if not header_val:
        return None
    val = header_val.strip()
    try:
        return max(0.5, min(30.0, float(val)))
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(val)
        return max(0.5, min(30.0, dt.timestamp() - time.time()))
    except Exception:
        return None


class Net:
    def __init__(self, timeout: float = 12.0, cancel=None):
        self.timeout = timeout
        self.cancel = cancel or threading.Event()
        self.errors: list[str] = []
        self._err_lock = threading.Lock()

    def _check(self):
        if self.cancel.is_set():
            raise Cancelled()

    def _fail(self, host: str, exc):
        msg = f"{host}: {exc}"
        with self._err_lock:
            if msg not in self.errors:
                self.errors.append(msg)

    def _sleep(self, seconds: float):
        if seconds > 0 and self.cancel.wait(seconds):
            raise Cancelled()
        self._check()

    def get_ex(self, url: str, params: dict | None = None, accept: str | None = None) -> tuple[bytes | None, bool]:
        """Fetch raw bytes, returning (data_or_None, had_network_error)."""
        self._check()
        if params:
            url += "?" + urllib.parse.urlencode(params)
        host = urllib.parse.urlparse(url).netloc.lower()
        pacer = _HOST_PACERS.get(host)
        sem = _HOST_SEMAPHORES.get(host)
        headers = {"User-Agent": UA}
        if accept:
            headers["Accept"] = accept

        max_attempts = 4
        for attempt in range(max_attempts):
            self._check()
            if pacer is not None:
                pacer.wait(self.cancel)
            self._check()
            req = urllib.request.Request(url, headers=headers)
            if sem is not None:
                sem.acquire()
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    cl = resp.headers.get("Content-Length")
                    if cl and cl.isdigit() and int(cl) > MAX_RESPONSE_BYTES:
                        self._fail(host, "Response too large")
                        return None, True
                    chunks = []
                    total = 0
                    while True:
                        self._check()
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > MAX_RESPONSE_BYTES:
                            self._fail(host, "Response exceeded 25 MB limit")
                            return None, True
                        chunks.append(chunk)
                    return b"".join(chunks), False
            except urllib.error.HTTPError as exc:
                retryable = exc.code in _RETRY_CODES or (exc.code == 403 and host == "itunes.apple.com")
                if retryable and attempt < max_attempts - 1:
                    ra = _parse_retry_after(exc.headers.get("Retry-After") if exc.headers else None)
                    delay = ra if ra is not None else (1.5 * (2 ** attempt) + random.uniform(0.1, 0.6))
                    self._sleep(delay)
                    continue
                if exc.code != 404:
                    self._fail(host, f"HTTP {exc.code}")
                    return None, True
                return None, False
            except Cancelled:
                raise
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt < max_attempts - 1:
                    delay = 1.0 * (2 ** attempt) + random.uniform(0.1, 0.5)
                    self._sleep(delay)
                    continue
                self._fail(host, getattr(exc, "reason", exc))
                return None, True
            finally:
                if sem is not None:
                    sem.release()
        return None, True

    def get(self, url: str, params: dict | None = None, accept: str | None = None) -> bytes | None:
        raw, _ = self.get_ex(url, params=params, accept=accept)
        return raw

    def json_ex(self, url: str, params: dict | None = None) -> tuple[object | None, bool]:
        raw, had_err = self.get_ex(url, params=params, accept="application/json")
        if raw is None:
            return None, had_err
        try:
            return json.loads(raw), False
        except ValueError:
            return None, True

    def json(self, url: str, params: dict | None = None):
        data, _ = self.json_ex(url, params=params)
        return data


def _credit(credits) -> str:
    return "".join(
        (c.get("name") or (c.get("artist") or {}).get("name") or "") + (c.get("joinphrase") or "")
        for c in credits or []
        if isinstance(c, dict)
    ).strip()


def _top_genre(data: dict) -> str:
    rg = data.get("release-group") or {}
    for bucket in (data.get("genres"), rg.get("genres"), data.get("tags"), rg.get("tags")):
        items = [g for g in (bucket or []) if isinstance(g, dict) and g.get("name")]
        if items:
            items.sort(key=lambda g: -int(g.get("count", 0) or 0))
            return format_genre(items[0]["name"])
    return ""


def best_release(rels: list[dict], track_count: int = 0) -> dict:
    """Prefer the earliest official studio album matching track_count over singles, live albums and compilations."""
    def rank(r):
        rg = r.get("release-group") or {}
        tc = int(r.get("track-count") or 0)
        tc_diff = abs(tc - track_count) if (track_count > 0 and tc > 0) else 999
        return (
            (r.get("status") or "").lower() != "official",
            (rg.get("primary-type") or "") != "Album",
            bool(rg.get("secondary-types")),
            tc_diff,
            r.get("date") or "9999",
        )
    return min(rels, key=rank) if rels else {}


def mb_release(net: Net, rid: str) -> Release | None:
    data = net.json(
        MB + f"release/{rid}",
        {"inc": "recordings+artist-credits+release-groups+genres+tags", "fmt": "json"},
    )
    if not isinstance(data, dict):
        return None
    album_artist = _credit(data.get("artist-credit"))
    rg = data.get("release-group") or {}
    date = rg.get("first-release-date") or data.get("date") or ""
    media = data.get("media") or []
    rel = Release(
        data.get("title") or "",
        album_artist,
        date[:4],
        _top_genre(data),
        rid,
        rg.get("id") or "",
        "",
        "MusicBrainz",
    )
    for d_idx, medium in enumerate(media, 1):
        tracks = medium.get("tracks") or []
        for t_idx, tr in enumerate(tracks, 1):
            rec = tr.get("recording") or {}
            try:
                num = int(tr.get("position") or t_idx)
            except (TypeError, ValueError):
                num = t_idx
            length = tr.get("length") or rec.get("length") or 0
            rel.tracks.append(
                RTrack(
                    tr.get("title") or rec.get("title") or "",
                    _credit(tr.get("artist-credit")) or _credit(rec.get("artist-credit")) or album_artist,
                    num,
                    len(tracks),
                    int(medium.get("position") or d_idx),
                    len(media),
                    length / 1000.0,
                    rec.get("id") or "",
                )
            )
    return rel if rel.tracks else None


def mb_release_ids(net: Net, artist: str, album: str, songs: list[tuple[str, str]],
                   track_count: int = 0) -> list[str]:
    candidates: list[dict] = []
    seen_ids: set[str] = set()

    if album:
        q = f'release:"{lucene(album)}"' + (f' AND artist:"{lucene(artist)}"' if artist else "")
        data = net.json(MB + "release", {"query": q, "limit": 12, "fmt": "json"})
        for r in (data or {}).get("releases") or []:
            rid = r.get("id")
            if rid and rid not in seen_ids and int(r.get("score", 100)) >= 70:
                seen_ids.add(rid)
                candidates.append(r)

    if candidates:
        def rank(r: dict):
            rg = r.get("release-group") or {}
            tc = int(r.get("track-count") or 0)
            tc_diff = abs(tc - track_count) if (track_count > 0 and tc > 0) else 50
            official = (r.get("status") or "").lower() == "official"
            is_album = (rg.get("primary-type") or "") == "Album"
            has_sec = bool(rg.get("secondary-types"))
            score = int(r.get("score", 0))
            return (
                0 if official else 1,
                tc_diff,
                0 if (track_count < 4 or is_album) else 1,
                1 if has_sec else 0,
                -score,
            )

        candidates.sort(key=rank)
        return [r["id"] for r in candidates[:4]]

    counts: dict[str, int] = {}
    meta: dict[str, dict] = {}
    for a, t in songs[:3]:
        if not t:
            continue
        q = f'recording:"{lucene(t)}"' + (f' AND artist:"{lucene(a or artist)}"' if (a or artist) else "")
        data = net.json(MB + "recording", {"query": q, "limit": 5, "fmt": "json"})
        for rec in (data or {}).get("recordings") or []:
            for r in rec.get("releases") or []:
                rid = r.get("id")
                if rid:
                    counts[rid] = counts.get(rid, 0) + 1
                    meta.setdefault(rid, r)

    def rec_rank(rid: str):
        r = meta[rid]
        tc = int(r.get("track-count") or 0)
        tc_diff = abs(tc - track_count) if (track_count > 0 and tc > 0) else 50
        official = 0 if (r.get("status") or "").lower() == "official" else 1
        return (-counts[rid], official, tc_diff)

    return sorted(counts, key=rec_rank)[:4]


def _hires(url: str | None) -> str:
    return url.replace("100x100bb", "1000x1000bb") if url else ""


def itunes_release(net: Net, artist: str, album: str, track_count: int = 0) -> Release | None:
    """An album from iTunes, ranked by similarity and track-count closeness."""
    if not album:
        return None
    data = net.json(ITUNES + "search", {"term": f"{artist} {album}".strip(), "entity": "album", "limit": 10})
    good = []
    for alb in (data or {}).get("results") or []:
        alb_sim = sim(album, alb.get("collectionName"))
        art_sim = sim(artist, alb.get("artistName")) if artist else 0.8
        if alb_sim < 0.6 or (artist and art_sim < 0.5):
            continue
        tc = int(alb.get("trackCount") or 0)
        tc_diff = abs(tc - track_count) if (track_count > 0 and tc > 0) else 50
        good.append((tc_diff, -(alb_sim * 0.65 + art_sim * 0.35), alb))
    good.sort(key=lambda x: (x[0], x[1]))
    for _, _, alb in good[:3]:
        items = (net.json(ITUNES + "lookup", {"id": alb.get("collectionId"), "entity": "song"}) or {}).get("results") or []
        songs = [i for i in items if i.get("wrapperType") == "track"]
        if not songs:
            continue
        date = alb.get("releaseDate") or ""
        rel = Release(
            alb.get("collectionName") or "",
            alb.get("artistName") or "",
            date[:4],
            format_genre(alb.get("primaryGenreName") or ""),
            "",
            "",
            _hires(alb.get("artworkUrl100")),
            "iTunes",
        )
        for i, s in enumerate(songs, 1):
            rel.tracks.append(
                RTrack(
                    s.get("trackName") or "",
                    s.get("artistName") or rel.artist,
                    int(s.get("trackNumber") or i),
                    int(s.get("trackCount") or len(songs)),
                    int(s.get("discNumber") or 1),
                    int(s.get("discCount") or 1),
                    (s.get("trackTimeMillis") or 0) / 1000.0,
                )
            )
        return rel
    return None


def find_song(net: Net, title: str, artist: str, duration: float, allow_swap: bool = True,
              album: str = "") -> Song | None:
    """Best single-song match from iTunes, then MusicBrainz. None below 0.72."""
    if not title:
        return None
    best: Song | None = None
    album = (album or "").strip()
    terms = []
    if album:
        terms.append(f"{artist} {title} {album}".strip())
    base_term = f"{artist} {title}".strip()
    if base_term not in terms:
        terms.append(base_term)
    if artist and allow_swap:
        swapped = f"{title} {artist}".strip()
        if swapped not in terms:
            terms.append(swapped)
    seen = set()
    for term in terms:
        for it in (net.json(ITUNES + "search", {"term": term, "entity": "song", "limit": 10}) or {}).get("results") or []:
            if it.get("trackId") in seen:
                continue
            seen.add(it.get("trackId"))
            sc = score_song(
                title, artist, duration,
                it.get("trackName") or "", it.get("artistName") or "",
                (it.get("trackTimeMillis") or 0) / 1000.0, allow_swap,
            )
            if sc >= 0.72 and album and sim(album, it.get("collectionName")) >= 0.75:
                sc = min(1.0, sc + 0.04)
            if sc >= 0.72 and (best is None or sc > best.score):
                date = it.get("releaseDate") or ""
                best = Song(
                    {
                        "title": it.get("trackName") or "",
                        "artist": it.get("artistName") or "",
                        "album": it.get("collectionName") or "",
                        "albumartist": it.get("collectionArtistName") or it.get("artistName") or "",
                        "track": str(it.get("trackNumber") or ""),
                        "tracktotal": str(it.get("trackCount") or ""),
                        "disc": str(it.get("discNumber") or ""),
                        "disctotal": str(it.get("discCount") or ""),
                        "date": date[:4],
                        "genre": format_genre(it.get("primaryGenreName") or ""),
                    },
                    sc,
                    "iTunes",
                    _hires(it.get("artworkUrl100")),
                )
        if best and best.score >= 0.90:
            return best

    queries = [(title, artist)] + ([(artist, title)] if artist and allow_swap else [])
    for t, a in queries:
        q = f'recording:"{lucene(t)}"' + (f' AND artist:"{lucene(a)}"' if a else "")
        if album:
            q += f' AND release:"{lucene(album)}"'
        recs = (net.json(MB + "recording", {"query": q, "limit": 6, "fmt": "json"}) or {}).get("recordings") or []
        if not recs and album:
            q_plain = f'recording:"{lucene(t)}"' + (f' AND artist:"{lucene(a)}"' if a else "")
            recs = (net.json(MB + "recording", {"query": q_plain, "limit": 6, "fmt": "json"}) or {}).get("recordings") or []
        for rec in recs:
            r_artist = _credit(rec.get("artist-credit"))
            sc = score_song(
                title, artist, duration,
                rec.get("title") or "", r_artist, (rec.get("length") or 0) / 1000.0, allow_swap,
            )
            if sc < 0.72:
                continue
            rels = rec.get("releases") or []
            if album:
                matching = [r for r in rels if sim(album, r.get("title")) >= 0.7]
                rel = best_release(matching) if matching else best_release(rels)
                if matching:
                    sc = min(1.0, sc + 0.04)
            else:
                rel = best_release(rels)
            if best is None or sc > best.score + 0.02:
                rg = rel.get("release-group") or {}
                best = Song(
                    {
                        "title": rec.get("title") or "",
                        "artist": r_artist,
                        "album": rel.get("title") or "",
                        "albumartist": _credit(rel.get("artist-credit")) or r_artist,
                        "date": (rel.get("date") or "")[:4],
                        "mb_trackid": rec.get("id") or "",
                        "mb_albumid": rel.get("id") or "",
                        "mb_releasegroupid": rg.get("id") or "",
                    },
                    sc,
                    "MusicBrainz",
                )
        if best and best.score >= 0.90:
            break
    return best


def _has_real_transparency(img: QImage) -> bool:
    """True only if the image actually contains any pixel with alpha < 255."""
    if not img.hasAlphaChannel():
        return False
    rgba = img.convertToFormat(QImage.Format_RGBA8888)
    raw = rgba.constBits()
    # raw is a memoryview over W*H*4 bytes; every 4th byte starting at index 3 is alpha.
    try:
        mv = memoryview(raw)
        alphas = mv[3::4]
        return any(a < 255 for a in alphas)
    except Exception:
        return True


def normalise_image(raw: bytes, source: str, max_dim: int = 1200, min_dim: int = 200,
                    max_bytes: int = 4 * 1024 * 1024, allow_small: bool = False) -> Cover | None:
    """Decode, validate, flatten opaque alpha, resize and encode cover art. Never returns 0-byte Cover."""
    if not raw:
        return None
    img = QImage.fromData(QByteArray(raw))
    if img.isNull() or img.width() < 50 or img.height() < 50:
        return None
    if not allow_small and (img.width() < min_dim or img.height() < min_dim):
        return None
    if max(img.width(), img.height()) > max_dim:
        img = img.scaled(max_dim, max_dim, Qt.KeepAspectRatio, Qt.SmoothTransformation)

    use_png = _has_real_transparency(img)

    def encode(cur_img: QImage, png: bool, quality: int = 92) -> bytes | None:
        buf = QBuffer()
        if not buf.open(QIODevice.WriteOnly):
            return None
        if png:
            ok = cur_img.save(buf, "PNG")
        else:
            ok = cur_img.convertToFormat(QImage.Format_RGB888).save(buf, "JPEG", quality)
        buf.close()
        if not ok:
            return None
        data = bytes(buf.data())
        return data if data else None

    data = encode(img, use_png, 92)
    if data is None:
        return None

    # Enforce max_bytes cap by stepping down JPEG quality or gently downscaling
    if len(data) > max_bytes:
        if not use_png:
            for q in (84, 76, 68):
                cand = encode(img, False, q)
                if cand and len(cand) <= max_bytes:
                    data = cand
                    break
        cur = img
        while len(data) > max_bytes and max(cur.width(), cur.height()) > 400:
            nw = max(400, int(cur.width() * 0.8))
            nh = max(400, int(cur.height() * 0.8))
            cur = cur.scaled(nw, nh, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            cand = encode(cur, use_png, 80)
            if cand is None:
                break
            img, data = cur, cand

    if not data:
        return None
    return Cover(data, "image/png" if use_png else "image/jpeg", img.width(), img.height(), source)


class Covers:
    """Thread-safe cover art downloader & cache shared across folders in a scan."""

    def __init__(self, net: Net):
        self.net = net
        self.cache: dict[str, Cover | None] = {}
        self.lock = threading.Lock()

    def _download(self, net: Net, url: str, source: str, allow_small: bool = False) -> Cover | None:
        raw = net.get(url, accept="image/*")
        if not raw:
            return None
        return normalise_image(raw, source, allow_small=allow_small)

    def _download_caa(self, net: Net, base_url: str) -> Cover | None:
        """Try Cover Art Archive /front-1200, then /front, then /front-500."""
        small_fallback: Cover | None = None
        for suffix in ("front-1200", "front", "front-500"):
            raw = net.get(f"{base_url}/{suffix}", accept="image/*")
            if not raw:
                continue
            cov = normalise_image(raw, "Cover Art Archive", allow_small=False)
            if cov:
                return cov
            if small_fallback is None:
                small_fallback = normalise_image(raw, "Cover Art Archive", allow_small=True)
        return small_fallback

    def fetch(self, local: Cover | None, release_id: str = "", group_id: str = "", url: str = "",
              artist: str = "", album: str = "", net: Net | None = None) -> Cover | None:
        active_net = net or self.net
        key = release_id or group_id or url or f"{norm(artist)}|{norm(album)}"
        with self.lock:
            if key in self.cache:
                return self.cache[key] or local

        cover: Cover | None = None
        if release_id:
            cover = self._download_caa(active_net, f"https://coverartarchive.org/release/{release_id}")
        if not cover and group_id:
            cover = self._download_caa(active_net, f"https://coverartarchive.org/release-group/{group_id}")
        if not cover and local:
            return local
        if not cover and url:
            cover = self._download(active_net, url, "iTunes")
        if not cover and album:
            data = active_net.json(ITUNES + "search", {"term": f"{artist} {album}".strip(), "entity": "album", "limit": 5})
            for item in (data or {}).get("results") or []:
                if sim(album, item.get("collectionName")) >= 0.7 and (not artist or sim(artist, item.get("artistName")) >= 0.6):
                    cover = self._download(active_net, _hires(item.get("artworkUrl100")), "iTunes")
                    if cover:
                        break
        with self.lock:
            self.cache[key] = cover
        return cover or local


class LyricsMisses:
    """Songs LRCLIB had no synced lyrics for, remembered for a while so a rescan doesn't ask again."""

    DAYS = 14

    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        cutoff = time.time() - self.DAYS * 86400
        self.seen: dict[str, float] = {k: v for k, v in raw.items() if isinstance(v, (int, float)) and v > cutoff}

    @staticmethod
    def key(title: str, artist: str) -> str:
        return f"{norm(artist)}|{norm(title)}"

    def __contains__(self, key: str) -> bool:
        with self.lock:
            return key in self.seen

    def add(self, key: str):
        with self.lock:
            self.seen[key] = time.time()

    def save(self):
        with self.lock:
            payload = json.dumps(self.seen)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass


def fetch_lyrics_ex(net: Net, title: str, artist: str, album: str, duration: float,
                    misses: LyricsMisses | None = None, allow_plain: bool = False) -> LyricsResult:
    """Fetch lyrics from LRCLIB with instrumental detection, optional plain-lyrics fallback,
    and per-request network error tracking so transient failures never poison LyricsMisses."""
    if not title or not artist:
        return LyricsResult()
    key = LyricsMisses.key(title, artist)
    if not allow_plain and misses is not None and key in misses:
        return LyricsResult()
    res, had_net_err = _lrclib(net, title, artist, album, duration, allow_plain=allow_plain)
    if res.text is None and not res.instrumental and misses is not None and not had_net_err:
        misses.add(key)
    return res


def fetch_lyrics(net: Net, title: str, artist: str, album: str, duration: float,
                 misses: LyricsMisses | None = None) -> str | None:
    """Synced lyrics from LRCLIB. A search hit must match title, artist and length closely."""
    return fetch_lyrics_ex(net, title, artist, album, duration, misses=misses, allow_plain=False).text


def _lrclib(net: Net, title: str, artist: str, album: str, duration: float,
            allow_plain: bool = False) -> tuple[LyricsResult, bool]:
    params: dict[str, object] = {"track_name": title, "artist_name": artist}
    if album:
        params["album_name"] = album
    if duration > 0:
        params["duration"] = int(round(duration))
    data, err1 = net.json_ex(LRCLIB + "get", params)
    plain_fallback: str | None = None
    if isinstance(data, dict):
        if data.get("instrumental"):
            return LyricsResult(instrumental=True, source="LRCLIB"), False
        if is_synced(data.get("syncedLyrics")):
            return LyricsResult(text=data["syncedLyrics"].strip() + "\n", synced=True, source="LRCLIB"), False
        if allow_plain and (data.get("plainLyrics") or "").strip():
            plain_fallback = data["plainLyrics"].strip() + "\n"

    best_synced, best_score = None, 0.0
    best_plain, best_plain_score = plain_fallback, (0.95 if plain_fallback else 0.0)
    instrumental_hit = False
    results, err2 = net.json_ex(LRCLIB + "search", {"track_name": title, "artist_name": artist})
    for it in results if isinstance(results, list) else []:
        if not isinstance(it, dict):
            continue
        ts, a_s = sim(title, it.get("trackName")), sim(artist, it.get("artistName"))
        d = it.get("duration")
        if ts < 0.85 or a_s < 0.7:
            continue
        if duration > 0 and isinstance(d, (int, float)) and d > 0 and abs(d - duration) > 5:
            continue
        sc = ts * 0.6 + a_s * 0.4
        if it.get("instrumental") and sc >= 0.88:
            instrumental_hit = True
            continue
        lrc = it.get("syncedLyrics")
        if is_synced(lrc):
            if sc > best_score:
                best_synced, best_score = lrc.strip() + "\n", sc
        elif allow_plain and (it.get("plainLyrics") or "").strip():
            if sc > best_plain_score:
                best_plain, best_plain_score = it["plainLyrics"].strip() + "\n", sc

    had_err = err1 or err2
    if best_synced:
        return LyricsResult(text=best_synced, synced=True, source="LRCLIB"), False
    if instrumental_hit:
        return LyricsResult(instrumental=True, source="LRCLIB"), False
    if allow_plain and best_plain:
        return LyricsResult(text=best_plain, synced=False, source="LRCLIB"), False
    return LyricsResult(), had_err
