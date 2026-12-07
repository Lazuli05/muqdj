"""Pure matching helpers: text similarity, hints from file and folder names,
and the scores that decide whether a lookup result is really this song."""

from __future__ import annotations

import difflib
import re
import unicodedata
from collections import Counter
from pathlib import Path

# Require no spaces around the disc-track separator (1-03 or 1.03), so "03 - 100 Years" parses as track 3, "100 Years".
_TRACK_PREFIX = re.compile(
    r"^\s*(?:(?P<disc>\d{1,2})[-.](?P<track>\d{1,3})|(?P<track2>\d{1,3}))"
    r"\s*(?:[-._)\]]\s*|\s+)(?P<rest>.+?)\s*$"
)
_NOISE = re.compile(
    r"\s*[\(\[](?:feat\.?|ft\.?|featuring |with |remaster(?:ed)?|\d{4}\s*remaster(?:ed)?|"
    r"explicit|clean|bonus track|radio edit|deluxe(?: edition)?|album version|single version)"
    r"[^\)\]]*[\)\]]",
    re.I,
)
_UNBRACKETED_NOISE = re.compile(
    r"(?:\s+(?:feat\.?|ft\.?|featuring)\s+.+$"
    r"|\s+-\s+(?:\d{4}\s+)?(?:remaster(?:ed)?(?:\s+\d{4})?|radio edit|bonus track|deluxe(?: edition)?|single version|explicit|clean).*$)",
    re.I,
)
_RELEASE_TAGS = re.compile(
    r"\s*[\(\[](?:flac|mp3|aac|opus|ogg|wav|alac|320\s*kbps|v0|web|cd|vinyl|deluxe|remastered|\d+[-\s]?bit)"
    r"[^\)\]]*[\)\]]",
    re.I,
)
_DISC_FOLDER = re.compile(r"^(?:cd|disc|disk)\s*(\d{1,2})$", re.I)
_YEAR_PREFIX = re.compile(r"^(?P<year>(?:19|20)\d{2})\s*[-–—]\s*(?P<rest>.+)$")
_ARTIST_YEAR_ALBUM = re.compile(r"^(?P<artist>.+?)\s*[-–—]\s*(?P<year>(?:19|20)\d{2})\s*[-–—]\s*(?P<album>.+)$")
_LUCENE = re.compile(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)')

GENERIC_PARENTS = {
    "", "music", "downloads", "desktop", "albums", "flac", "mp3", "audio", "songs", "library",
    "users", "documents", "my music", "itunes", "media",
}
MIXED_NAMES = {
    "downloads", "desktop", "music", "songs", "favorites", "favourites", "playlist", "playlists",
    "random", "misc", "unsorted", "mix", "mp3", "flac", "new folder", "singles",
}


def _fold_diacritics(s: str) -> str:
    """Fold Latin combining diacritics while preserving CJK/Kana/Hangul characters."""
    s = unicodedata.normalize("NFKC", s)
    out = []
    for ch in unicodedata.normalize("NFD", s):
        if 0x0300 <= ord(ch) <= 0x036F:
            continue
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


def norm(s: str | None) -> str:
    if not s:
        return ""
    cleaned = _fold_diacritics(s).lower()
    cleaned = _NOISE.sub("", cleaned)
    cleaned = _UNBRACKETED_NOISE.sub("", cleaned)
    return re.sub(r"[^\w]+", " ", cleaned, flags=re.UNICODE).replace("_", " ").strip()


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


def file_hints_full(path: Path) -> tuple[int | None, int | None, str, str]:
    """(disc number, track number, artist, title) guessed from a file name like '1-03 - Artist - Title'."""
    stem = path.stem.strip()
    disc, num, rest = None, None, stem
    m = _TRACK_PREFIX.match(stem)
    if m:
        if m.group("disc"):
            disc = int(m.group("disc"))
            num = int(m.group("track"))
        else:
            num = int(m.group("track2"))
        rest = m.group("rest").strip()
    if disc is None:
        dm = _DISC_FOLDER.match(path.parent.name.strip())
        if dm:
            disc = int(dm.group(1))
    if " - " in rest:
        left, right = (x.strip() for x in rest.split(" - ", 1))
        if left and right:
            return disc, num, left, right
    return disc, num, "", rest or stem


def file_hints(path: Path) -> tuple[int | None, str, str]:
    """(track number, artist, title) guessed from a file name like '03 - Artist - Title'."""
    _, num, artist, title = file_hints_full(path)
    return num, artist, title


def folder_hints(folder: Path) -> tuple[str, str, str]:
    """(artist, album, year) guessed from 'Artist - Album (2004) [FLAC]', '2011 - Artist - Album',
    'Artist - Album/CD1', or Artist/Album."""
    cur = folder
    if _DISC_FOLDER.match(cur.name.strip()) and cur.parent != cur:
        cur = cur.parent
    name = cur.name.strip()
    year = ""
    ym = re.search(r"[\(\[]((?:19|20)\d{2})[\)\]]", name)
    if ym:
        year = ym.group(1)
        name = re.sub(r"\s*[\(\[](?:19|20)\d{2}[\)\]]\s*", " ", name).strip()
    name = _RELEASE_TAGS.sub("", name).strip(" -_")

    # Check "Artist - 2011 - Album"
    m_aya = _ARTIST_YEAR_ALBUM.match(name)
    if m_aya:
        return m_aya.group("artist").strip(), m_aya.group("album").strip(), year or m_aya.group("year")

    # Check "2011 - Artist - Album" or "2011 - Album"
    m_yp = _YEAR_PREFIX.match(name)
    if m_yp:
        year = year or m_yp.group("year")
        rest = m_yp.group("rest").strip()
        if " - " in rest:
            artist, album = (x.strip() for x in rest.split(" - ", 1))
            return artist, album, year
        parent = cur.parent.name.strip() if cur.parent != cur else ""
        return ("" if parent.lower() in GENERIC_PARENTS else parent), rest, year

    if " - " in name:
        artist, album = (x.strip() for x in name.split(" - ", 1))
        return artist, album, year
    parent = cur.parent.name.strip() if cur.parent != cur else ""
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
                      r_title: str, r_artist: str, r_number: int, r_dur: float,
                      disc: int | None = None, r_disc: int = 1) -> float:
    """How well a local file fits one track of a release."""
    ts = sim(title, r_title)
    if not generic and ts < 0.55:
        return 0.0
    if artist and r_artist and sim(artist, r_artist) < 0.45 and norm(artist) not in norm(r_title) \
            and norm(r_artist) not in norm(artist):
        return 0.0
    ds = duration_score(dur, r_dur)
    ds = 0.5 if ds is None else ds
    if number is None:
        ns = 0.5
    elif number == r_number:
        ns = 1.0 if (disc is None or disc == r_disc) else 0.2
    else:
        ns = 0.1
    if disc is not None and disc != r_disc:
        ns *= 0.25
    if generic:
        if ds < 0.5:
            return 0.0
        return ds * 0.55 + ns * 0.45
    return ts * 0.65 + ds * 0.2 + ns * 0.15


def assign(scores: list[list[float]], floor: float) -> dict[int, tuple[int, float]]:
    """Optimal one-to-one maximum-weight assignment (Hungarian / Kuhn-Munkres) over pairs >= floor.
    Returns {local index: (release index, score)}."""
    if not scores:
        return {}
    rows = len(scores)
    cols = max((len(r) for r in scores), default=0)
    if cols == 0:
        return {}

    # Build a square K x K cost matrix for minimization; edges < floor get weight 0 (dummy),
    # valid edges >= floor get weight scores[i][j] + eps so any valid match beats an unmatched dummy.
    k = max(rows, cols)
    max_w = 1.01
    cost = [[max_w] * (k + 1) for _ in range(k + 1)]
    for i in range(rows):
        row = scores[i]
        for j in range(len(row)):
            s = row[j]
            if s >= floor:
                cost[i + 1][j + 1] = max_w - (s + 1e-4)

    # Classic O(K^3) Jonker-Volgenant / Hungarian shortest augmenting path algorithm (1-indexed)
    u = [0.0] * (k + 1)
    v = [0.0] * (k + 1)
    p = [0] * (k + 1)
    way = [0] * (k + 1)
    inf = float("inf")

    for i in range(1, k + 1):
        p[0] = i
        j0 = 0
        minv = [inf] * (k + 1)
        used = [False] * (k + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = inf
            j1 = 0
            ci0 = cost[i0]
            ui0 = u[i0]
            for j in range(1, k + 1):
                if not used[j]:
                    cur = ci0[j] - ui0 - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(k + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    out: dict[int, tuple[int, float]] = {}
    for j in range(1, k + 1):
        i = p[j]
        if 1 <= i <= rows and 1 <= j <= cols:
            s = scores[i - 1][j - 1]
            if s >= floor:
                out[i - 1] = (j - 1, s)
    return out


def looks_mixed(folder: Path, albums: list[str], artists: list[str], album_artists: list[str],
                hint_artists: list[str]) -> bool:
    """True when a folder looks like loose songs rather than one album."""
    n = max(len(albums), len(artists), 1)
    norm_albums = [norm(a) for a in albums if norm(a)]
    distinct = set(norm_albums)
    if len(distinct) >= 2:
        return True
    # Only treat a single album tag as proof of a single-album folder when a majority of files share it
    if len(distinct) == 1 and len(norm_albums) > n / 2:
        return False
    if folder.name.strip().lower() in MIXED_NAMES:
        return True
    track_artists = {norm(a) for a in artists if norm(a)}
    if not any(norm(a) for a in album_artists) and len(track_artists) >= max(2, n // 2):
        return True
    hinted = {norm(a) for a in hint_artists if norm(a)}
    return len(hinted) >= max(2, n // 2)
