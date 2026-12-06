"""Pure matching helpers: text similarity, hints from file and folder names,
and the scores that decide whether a lookup result is really this song."""

from __future__ import annotations

import difflib
import re
from collections import Counter
from pathlib import Path

_TRACK_PREFIX = re.compile(r"^\s*(?:(?P<disc>\d{1,2})\s*[-.]\s*)?(?P<track>\d{1,3})\s*(?:[-._)\]]\s*|\s+)(?P<rest>.+?)\s*$")
_NOISE = re.compile(r"\s*[\(\[](?:feat\.?|ft\.?|with |remaster(?:ed)?|\d{4} remaster|explicit|clean|bonus track)"
                    r"[^\)\]]*[\)\]]", re.I)
_RELEASE_TAGS = re.compile(r"\s*[\(\[](?:flac|mp3|aac|320\s*kbps|v0|web|cd|vinyl|deluxe|remastered|\d+[-\s]?bit)"
                           r"[^\)\]]*[\)\]]", re.I)
_LUCENE = re.compile(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)')
GENERIC_PARENTS = {"", "music", "downloads", "desktop", "albums", "flac", "mp3", "audio", "songs", "library",
                   "users", "documents", "my music", "itunes", "media"}
MIXED_NAMES = {"downloads", "desktop", "music", "songs", "favorites", "favourites", "playlist", "playlists",
               "random", "misc", "unsorted", "mix", "mp3", "flac", "new folder", "singles"}


def norm(s: str | None) -> str:
    if not s:
        return ""
    return re.sub(r"[^\w]+", " ", _NOISE.sub("", s.lower()), flags=re.UNICODE).replace("_", " ").strip()


def sim(a: str | None, b: str | None) -> float:
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(na.split()), set(nb.split())
    if ta and tb and len(ta & tb) / min(len(ta), len(tb)) >= 0.85 and min(len(na), len(nb)) >= 4:
        ratio = max(ratio, 0.86)
    return ratio


def lucene(s: str) -> str:
    """Escape a value for a MusicBrainz search query, so quotes or colons in titles can't break it."""
    return _LUCENE.sub(r"\\\1", s)


def majority(values) -> str:
    vals = [v.strip() for v in values if v and v.strip()]
    return Counter(vals).most_common(1)[0][0] if vals else ""


def is_generic(name: str | None) -> bool:
    n = norm(name)
    return not n or n.isdigit() or bool(re.match(r"^(?:track|audio|song|untitled|disc \d+ track)\s*\d*$", n))


def file_hints(path: Path) -> tuple[int | None, str, str]:
    """(track number, artist, title) guessed from a file name like '03 - Artist - Title'."""
    stem = path.stem.strip()
    num, rest = None, stem
    m = _TRACK_PREFIX.match(stem)
    if m:
        num, rest = int(m.group("track")), m.group("rest").strip()
    if " - " in rest:
        left, right = (x.strip() for x in rest.split(" - ", 1))
        if left and right:
            return num, left, right
    return num, "", rest or stem


def folder_hints(folder: Path) -> tuple[str, str, str]:
    """(artist, album, year) guessed from 'Artist - Album (2004) [FLAC]' or Artist/Album."""
    name = folder.name.strip()
    year = ""
    ym = re.search(r"[\(\[](\d{4})[\)\]]", name)
    if ym:
        year = ym.group(1)
        name = re.sub(r"\s*[\(\[]\d{4}[\)\]]\s*", " ", name).strip()
    name = _RELEASE_TAGS.sub("", name).strip(" -_")
    if " - " in name:
        artist, album = (x.strip() for x in name.split(" - ", 1))
        return artist, album, year
    parent = folder.parent.name.strip() if folder.parent != folder else ""
    return ("" if parent.lower() in GENERIC_PARENTS else parent), name, year


def duration_score(a: float, b: float) -> float | None:
    """1 for a near-identical length, falling to 0; None when either length is unknown."""
    if a <= 0 or b <= 0:
        return None
    d = abs(a - b)
    return 1.0 if d <= 3 else 0.85 if d <= 8 else 0.5 if d <= 15 else 0.2 if d <= 30 else 0.0


def score_song(title: str, artist: str, dur: float, c_title: str, c_artist: str, c_dur: float,
               allow_swap: bool = True) -> float:
    """How sure we are that a search result is this song. Title and artist must both pass a gate,
    so a matching length can never make an unrelated song win."""

    def one(t: str, a: str) -> float:
        ts = sim(t, c_title)
        if ts < 0.62:
            return 0.0
        if a:
            a_in_title = norm(a) and (norm(a) in norm(c_title) or sim(a, c_title) >= 0.7)
            asim = sim(a, c_artist)
            if asim < 0.55 and not a_in_title:
                return 0.0
            eff_a = max(asim, 0.72 if a_in_title else 0.0)
        else:
            if ts < 0.8:
                return 0.0
            eff_a = 0.6
        ds = duration_score(dur, c_dur)
        if ds is not None and ds == 0.0 and (ts < 0.92 or eff_a < 0.85):
            return 0.0
        return ts * 0.52 + eff_a * 0.33 + (0.6 if ds is None else ds) * 0.15

    best = one(title, artist)
    if allow_swap and title and artist:
        best = max(best, one(artist, title))
    return best


def score_album_track(title: str, artist: str, number: int | None, dur: float, generic: bool,
                      r_title: str, r_artist: str, r_number: int, r_dur: float) -> float:
    """How well a local file fits one track of a release."""
    ts = sim(title, r_title)
    if not generic and ts < 0.55:
        return 0.0
    if artist and r_artist and sim(artist, r_artist) < 0.45 and norm(artist) not in norm(r_title) \
            and norm(r_artist) not in norm(artist):
        return 0.0
    ds = duration_score(dur, r_dur)
    ds = 0.5 if ds is None else ds
    ns = 0.5 if number is None else (1.0 if number == r_number else 0.1)
    if generic:
        if ds < 0.5:
            return 0.0
        return ds * 0.55 + ns * 0.45
    return ts * 0.65 + ds * 0.2 + ns * 0.15


def assign(scores: list[list[float]], floor: float) -> dict[int, tuple[int, float]]:
    """Greedy one-to-one assignment: best pairs first. Returns {local index: (release index, score)}."""
    pairs = sorted(((s, i, j) for i, row in enumerate(scores) for j, s in enumerate(row) if s >= floor), reverse=True)
    used_i, used_j, out = set(), set(), {}
    for s, i, j in pairs:
        if i in used_i or j in used_j:
            continue
        used_i.add(i)
        used_j.add(j)
        out[i] = (j, s)
    return out


def looks_mixed(folder: Path, albums: list[str], artists: list[str], album_artists: list[str],
                hint_artists: list[str]) -> bool:
    """True when a folder looks like loose songs rather than one album."""
    distinct = {norm(a) for a in albums if norm(a)}
    if len(distinct) >= 2:
        return True
    if distinct:
        return False
    if folder.name.strip().lower() in MIXED_NAMES:
        return True
    n = max(len(artists), 1)
    track_artists = {norm(a) for a in artists if norm(a)}
    if not any(norm(a) for a in album_artists) and len(track_artists) >= max(2, n // 2):
        return True
    hinted = {norm(a) for a in hint_artists if norm(a)}
    return len(hinted) >= max(2, n // 2)
