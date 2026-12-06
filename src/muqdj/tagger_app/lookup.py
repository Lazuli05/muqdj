"""Online sources: MusicBrainz, iTunes Search, Cover Art Archive and LRCLIB.
No keys needed. Network problems are collected in `errors` so the app can say
'offline' instead of quietly reporting 'not found'."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage

from .match import lucene, norm, score_song, sim
from .tags import is_synced

UA = "MuQDJ-Tagger/0.1 (desktop music tagger)"
MB = "https://musicbrainz.org/ws/2/"
ITUNES = "https://itunes.apple.com/"
LRCLIB = "https://lrclib.net/api/"
_mb_lock = threading.Lock()
_mb_last = [0.0]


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


class Net:
    def __init__(self, timeout: float = 12.0, cancel=None):
        self.timeout = timeout
        self.cancel = cancel or threading.Event()
        self.errors: list[str] = []

    def _check(self):
        if self.cancel.is_set():
            raise Cancelled()

    def _fail(self, host: str, exc):
        msg = f"{host}: {exc}"
        if msg not in self.errors:
            self.errors.append(msg)

    def get(self, url: str, params: dict | None = None) -> bytes | None:
        self._check()
        if params:
            url += "?" + urllib.parse.urlencode(params)
        host = urllib.parse.urlparse(url).netloc
        is_mb = host == "musicbrainz.org"
        for attempt in range(3):
            if is_mb:
                with _mb_lock:
                    wait = 1.1 - (time.monotonic() - _mb_last[0])
                    if wait > 0:
                        time.sleep(wait)
                    _mb_last[0] = time.monotonic()
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return r.read()
            except urllib.error.HTTPError as exc:
                if exc.code in (429, 503) and attempt < 2:
                    time.sleep(2.0 * (attempt + 1))
                    self._check()
                    continue
                if exc.code != 404:
                    self._fail(host, f"HTTP {exc.code}")
                return None
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                self._fail(host, getattr(exc, "reason", exc))
                return None
        return None

    def json(self, url: str, params: dict | None = None):
        raw = self.get(url, params)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except ValueError:
            return None


def _credit(credits) -> str:
    return "".join((c.get("name") or (c.get("artist") or {}).get("name") or "") + (c.get("joinphrase") or "")
                   for c in credits or [] if isinstance(c, dict)).strip()


def _top_genre(data: dict) -> str:
    genres = data.get("genres") or (data.get("release-group") or {}).get("genres") or []
    genres = sorted((g for g in genres if isinstance(g, dict) and g.get("name")), key=lambda g: -g.get("count", 0))
    return genres[0]["name"].title() if genres else ""


def best_release(rels: list[dict]) -> dict:
    """Prefer the earliest official studio album over singles, live albums and compilations."""
    def rank(r):
        rg = r.get("release-group") or {}
        return ((r.get("status") or "").lower() != "official", (rg.get("primary-type") or "") != "Album",
                bool(rg.get("secondary-types")), r.get("date") or "9999")
    return min(rels, key=rank) if rels else {}


def mb_release(net: Net, rid: str) -> Release | None:
    data = net.json(MB + f"release/{rid}", {"inc": "recordings+artist-credits+release-groups+genres", "fmt": "json"})
    if not data:
        return None
    album_artist = _credit(data.get("artist-credit"))
    rg = data.get("release-group") or {}
    date = rg.get("first-release-date") or data.get("date") or ""
    media = data.get("media") or []
    rel = Release(data.get("title") or "", album_artist, date[:4], _top_genre(data), rid, rg.get("id") or "", "",
                  "MusicBrainz")
    for d_idx, medium in enumerate(media, 1):
        tracks = medium.get("tracks") or []
        for t_idx, tr in enumerate(tracks, 1):
            rec = tr.get("recording") or {}
            try:
                num = int(tr.get("position") or t_idx)
            except (TypeError, ValueError):
                num = t_idx
            length = tr.get("length") or rec.get("length") or 0
            rel.tracks.append(RTrack(tr.get("title") or rec.get("title") or "",
                                     _credit(tr.get("artist-credit")) or _credit(rec.get("artist-credit")) or album_artist,
                                     num, len(tracks), int(medium.get("position") or d_idx), len(media),
                                     length / 1000.0, rec.get("id") or ""))
    return rel if rel.tracks else None


def mb_release_ids(net: Net, artist: str, album: str, songs: list[tuple[str, str]]) -> list[str]:
    ids: list[str] = []

    def add(data, key="releases"):
        for r in (data or {}).get(key) or []:
            if r.get("id") and r["id"] not in ids and r.get("score", 100) >= 70:
                ids.append(r["id"])

    if album:
        q = f'release:"{lucene(album)}"' + (f' AND artist:"{lucene(artist)}"' if artist else "")
        add(net.json(MB + "release", {"query": q, "limit": 5, "fmt": "json"}))
    if not ids:
        counts: dict[str, int] = {}
        for a, t in songs[:3]:
            if not t:
                continue
            q = f'recording:"{lucene(t)}"' + (f' AND artist:"{lucene(a or artist)}"' if (a or artist) else "")
            data = net.json(MB + "recording", {"query": q, "limit": 5, "fmt": "json"})
            for rec in (data or {}).get("recordings") or []:
                for r in rec.get("releases") or []:
                    if r.get("id"):
                        counts[r["id"]] = counts.get(r["id"], 0) + 1
        ids += [r for r, _ in sorted(counts.items(), key=lambda kv: -kv[1])[:3]]
    return ids[:3]


def _hires(url: str | None) -> str:
    return url.replace("100x100bb", "1000x1000bb") if url else ""


def itunes_release(net: Net, artist: str, album: str) -> Release | None:
    """An album from iTunes, only when its name and artist really resemble the hints."""
    if not album:
        return None
    data = net.json(ITUNES + "search", {"term": f"{artist} {album}".strip(), "entity": "album", "limit": 5})
    for alb in (data or {}).get("results") or []:
        if sim(album, alb.get("collectionName")) < 0.6 or (artist and sim(artist, alb.get("artistName")) < 0.5):
            continue
        items = (net.json(ITUNES + "lookup", {"id": alb.get("collectionId"), "entity": "song"}) or {}).get("results") or []
        songs = [i for i in items if i.get("wrapperType") == "track"]
        if not songs:
            continue
        date = alb.get("releaseDate") or ""
        rel = Release(alb.get("collectionName") or "", alb.get("artistName") or "", date[:4],
                      alb.get("primaryGenreName") or "", "", "", _hires(alb.get("artworkUrl100")), "iTunes")
        for i, s in enumerate(songs, 1):
            rel.tracks.append(RTrack(s.get("trackName") or "", s.get("artistName") or rel.artist,
                                     int(s.get("trackNumber") or i), int(s.get("trackCount") or len(songs)),
                                     int(s.get("discNumber") or 1), int(s.get("discCount") or 1),
                                     (s.get("trackTimeMillis") or 0) / 1000.0))
        return rel
    return None


def find_song(net: Net, title: str, artist: str, duration: float, allow_swap: bool = True) -> Song | None:
    """Best single-song match from iTunes, then MusicBrainz. None below 0.72."""
    if not title:
        return None
    best: Song | None = None
    terms = [f"{artist} {title}".strip()] + ([f"{title} {artist}"] if artist and allow_swap else [])
    seen = set()
    for term in terms:
        for it in (net.json(ITUNES + "search", {"term": term, "entity": "song", "limit": 10}) or {}).get("results") or []:
            if it.get("trackId") in seen:
                continue
            seen.add(it.get("trackId"))
            sc = score_song(title, artist, duration, it.get("trackName") or "", it.get("artistName") or "",
                            (it.get("trackTimeMillis") or 0) / 1000.0, allow_swap)
            if sc >= 0.72 and (best is None or sc > best.score):
                date = it.get("releaseDate") or ""
                best = Song({"title": it.get("trackName") or "", "artist": it.get("artistName") or "",
                             "album": it.get("collectionName") or "", "albumartist": it.get("collectionArtistName")
                             or it.get("artistName") or "", "track": str(it.get("trackNumber") or ""),
                             "tracktotal": str(it.get("trackCount") or ""), "disc": str(it.get("discNumber") or ""),
                             "disctotal": str(it.get("discCount") or ""), "date": date[:4],
                             "genre": it.get("primaryGenreName") or ""}, sc, "iTunes", _hires(it.get("artworkUrl100")))
        if best and best.score >= 0.88:
            return best
    queries = [(title, artist)] + ([(artist, title)] if artist and allow_swap else [])
    for t, a in queries:
        q = f'recording:"{lucene(t)}"' + (f' AND artist:"{lucene(a)}"' if a else "")
        for rec in (net.json(MB + "recording", {"query": q, "limit": 5, "fmt": "json"}) or {}).get("recordings") or []:
            r_artist = _credit(rec.get("artist-credit"))
            sc = score_song(title, artist, duration, rec.get("title") or "", r_artist, (rec.get("length") or 0) / 1000.0,
                            allow_swap)
            if sc >= 0.72 and (best is None or sc > best.score + 0.02):
                rel = best_release(rec.get("releases") or [])
                rg = rel.get("release-group") or {}
                best = Song({"title": rec.get("title") or "", "artist": r_artist, "album": rel.get("title") or "",
                             "albumartist": _credit(rel.get("artist-credit")) or r_artist,
                             "date": (rel.get("date") or "")[:4], "mb_trackid": rec.get("id") or "",
                             "mb_albumid": rel.get("id") or "", "mb_releasegroupid": rg.get("id") or ""},
                            sc, "MusicBrainz")
        if best and best.score >= 0.88:
            break
    return best


def normalise_image(raw: bytes, source: str, max_dim: int = 1200) -> Cover | None:
    img = QImage.fromData(QByteArray(raw))
    if img.isNull() or img.width() < 50 or img.height() < 50:
        return None
    if max(img.width(), img.height()) > max_dim:
        img = img.scaled(max_dim, max_dim, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    png = img.hasAlphaChannel()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    if png:
        img.save(buf, "PNG")
    else:
        img.convertToFormat(QImage.Format_RGB888).save(buf, "JPEG", 92)
    return Cover(bytes(buf.data()), "image/png" if png else "image/jpeg", img.width(), img.height(), source)


class Covers:
    def __init__(self, net: Net):
        self.net = net
        self.cache: dict[str, Cover | None] = {}
        self.lock = threading.Lock()

    def _download(self, url: str, source: str) -> Cover | None:
        raw = self.net.get(url)
        return normalise_image(raw, source) if raw else None

    def fetch(self, local: Cover | None, release_id: str = "", group_id: str = "", url: str = "",
              artist: str = "", album: str = "") -> Cover | None:
        key = release_id or group_id or url or f"{norm(artist)}|{norm(album)}"
        if key in self.cache:
            return self.cache[key] or local
        cover = None
        if release_id:
            cover = self._download(f"https://coverartarchive.org/release/{release_id}/front-1200", "Cover Art Archive")
        if not cover and group_id:
            cover = self._download(f"https://coverartarchive.org/release-group/{group_id}/front-1200",
                                   "Cover Art Archive")
        if not cover and local:
            return local
        if not cover and url:
            cover = self._download(url, "iTunes")
        if not cover and album:
            data = self.net.json(ITUNES + "search", {"term": f"{artist} {album}".strip(), "entity": "album", "limit": 5})
            for item in (data or {}).get("results") or []:
                if sim(album, item.get("collectionName")) >= 0.7 and (not artist or sim(artist, item.get("artistName")) >= 0.6):
                    cover = self._download(_hires(item.get("artworkUrl100")), "iTunes")
                    if cover:
                        break
        self.cache[key] = cover
        return cover or local


class LyricsMisses:
    """Songs LRCLIB had no synced lyrics for, remembered for a while so a rescan doesn't ask again."""

    DAYS = 14

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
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
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps(self.seen), encoding="utf-8")
            except OSError:
                pass


def fetch_lyrics(net: Net, title: str, artist: str, album: str, duration: float, misses: LyricsMisses | None = None
                 ) -> str | None:
    """Synced lyrics from LRCLIB. A search hit must match title, artist and length closely."""
    if not title or not artist:
        return None
    key = LyricsMisses.key(title, artist)
    if misses is not None and key in misses:
        return None
    errors = len(net.errors)
    found = _lrclib(net, title, artist, album, duration)
    if found is None and misses is not None and len(net.errors) == errors:
        misses.add(key)
    return found


def _lrclib(net: Net, title: str, artist: str, album: str, duration: float) -> str | None:
    params = {"track_name": title, "artist_name": artist}
    if album:
        params["album_name"] = album
    if duration > 0:
        params["duration"] = int(round(duration))
    data = net.json(LRCLIB + "get", params)
    if isinstance(data, dict) and is_synced(data.get("syncedLyrics")):
        return data["syncedLyrics"].strip() + "\n"
    best, best_score = None, 0.0
    results = net.json(LRCLIB + "search", {"track_name": title, "artist_name": artist})
    for it in results if isinstance(results, list) else []:
        lrc = it.get("syncedLyrics")
        if not is_synced(lrc):
            continue
        ts, a_s = sim(title, it.get("trackName")), sim(artist, it.get("artistName"))
        d = it.get("duration")
        if ts < 0.85 or a_s < 0.7:
            continue
        if duration > 0 and isinstance(d, (int, float)) and d > 0 and abs(d - duration) > 5:
            continue
        sc = ts * 0.6 + a_s * 0.4
        if sc > best_score:
            best, best_score = lrc.strip() + "\n", sc
    return best
