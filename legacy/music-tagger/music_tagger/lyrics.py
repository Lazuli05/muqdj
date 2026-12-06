from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Optional

import requests

USER_AGENT = "MusicTagger/1.0 (https://github.com/local/music-tagger)"
LRCLIB_GET_URL = "https://lrclib.net/api/get"
LRCLIB_SEARCH_URL = "https://lrclib.net/api/search"

_TIMESTAMP_RE = re.compile(r"\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]")


def is_synced_lyrics(text: Optional[str]) -> bool:
    """Return True if the lyrics text contains LRC-style timestamps."""
    if not text or not text.strip():
        return False
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return False
    stamped = sum(1 for ln in lines if _TIMESTAMP_RE.search(ln))
    if stamped >= 2:
        return True
    if stamped == 1 and len(lines) <= 3:
        return True
    return False


def read_text_file(path: Path) -> Optional[str]:
    if not path.exists():
        return None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return path.read_text(encoding=enc)
        except Exception:
            continue
    return None


def _norm(s: Optional[str]) -> str:
    if not s:
        return ""
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _sim(a: Optional[str], b: Optional[str]) -> float:
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


class LyricsFetcher:
    def __init__(self, timeout: float = 12.0) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.timeout = timeout

    def fetch_synced_lyrics(
        self,
        title: Optional[str],
        artist: Optional[str],
        album: Optional[str] = None,
        duration_sec: float = 0.0,
    ) -> Optional[str]:
        if not title:
            return None

        # 1. Exact lookup via /api/get when artist is known
        if artist:
            params: dict[str, object] = {
                "track_name": title,
                "artist_name": artist,
            }
            if album:
                params["album_name"] = album
            if duration_sec and duration_sec > 0:
                params["duration"] = int(round(duration_sec))

            try:
                resp = self.session.get(LRCLIB_GET_URL, params=params, timeout=self.timeout)
                if resp.status_code == 200:
                    data = resp.json()
                    synced = data.get("syncedLyrics")
                    if synced and is_synced_lyrics(synced):
                        return synced.strip() + "\n"
            except Exception:
                pass

        # 2. Search fallback via /api/search
        search_queries = []
        if artist and title:
            search_queries.append({"track_name": title, "artist_name": artist})
            search_queries.append({"q": f"{artist} {title}"})
        else:
            search_queries.append({"q": title})

        best_lrc: Optional[str] = None
        best_score = 0.0

        for params in search_queries:
            try:
                resp = self.session.get(LRCLIB_SEARCH_URL, params=params, timeout=self.timeout)
                if resp.status_code != 200:
                    continue
                results = resp.json()
                if not isinstance(results, list):
                    continue
            except Exception:
                continue

            for item in results:
                synced = item.get("syncedLyrics")
                if not synced or not is_synced_lyrics(synced):
                    continue

                t_sim = _sim(title, item.get("trackName") or item.get("name"))
                a_sim = _sim(artist, item.get("artistName")) if artist else 0.7
                alb_sim = _sim(album, item.get("albumName")) if album else 0.5

                dur_score = 0.5
                item_dur = item.get("duration")
                if duration_sec > 0 and isinstance(item_dur, (int, float)) and item_dur > 0:
                    diff = abs(float(item_dur) - duration_sec)
                    if diff <= 3:
                        dur_score = 1.0
                    elif diff <= 8:
                        dur_score = 0.8
                    elif diff <= 20:
                        dur_score = 0.4
                    else:
                        dur_score = 0.0

                score = (t_sim * 0.45) + (a_sim * 0.30) + (dur_score * 0.15) + (alb_sim * 0.10)
                if score > best_score:
                    best_score = score
                    best_lrc = synced.strip() + "\n"

            if best_score >= 0.78 and best_lrc:
                return best_lrc

        if best_score >= 0.62 and best_lrc:
            return best_lrc
        return None
