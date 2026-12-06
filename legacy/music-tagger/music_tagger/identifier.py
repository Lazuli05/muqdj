from __future__ import annotations

import difflib
import re
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import requests

from .audio_io import parse_hints_from_filename, parse_hints_from_folder
from .models import LocalTrack, TrackMetadata

USER_AGENT = "MusicTagger/1.0 (https://github.com/local/music-tagger)"
MB_BASE = "https://musicbrainz.org/ws/2"
ITUNES_SEARCH = "https://itunes.apple.com/search"
ITUNES_LOOKUP = "https://itunes.apple.com/lookup"


def _norm(s: Optional[str]) -> str:
    if not s:
        return ""
    s = s.lower()
    # Remove parenthetical features/remasters for better fuzzy comparison
    s = re.sub(r"\s*[\(\[](?:feat\.?|ft\.?|remaster(?:ed)?|explicit|clean|bonus track)[^\)\]]*[\)\]]", "", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _sim(a: Optional[str], b: Optional[str]) -> float:
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    # Handle containment for collaborations like "knock2" in "isoxo knock2" or "aarena" in "aarena knock2 remix"
    ta, tb = set(na.split()), set(nb.split())
    if ta and tb:
        overlap = len(ta & tb) / min(len(ta), len(tb))
        if overlap >= 0.85 and min(len(na), len(nb)) >= 4:
            ratio = max(ratio, 0.86)
    return ratio


def _is_generic_track_name(name: Optional[str]) -> bool:
    n = _norm(name)
    if not n:
        return True
    return bool(re.match(r"^(?:track|audio|song|untitled|disc\s*\d+\s*track)\s*\d*$", n)) or n.isdigit()


def _score_track_candidate(
    local_title: Optional[str],
    local_artist: Optional[str],
    cand_title: Optional[str],
    cand_artist: Optional[str],
    local_dur: float,
    cand_dur: float,
    allow_swap: bool = True,
) -> float:
    """Strictly score a candidate song match.

    Enforces hard title and artist gates so a matching duration can NEVER cause
    a completely unrelated song to be accepted. Also checks swapped (Title - Artist)
    filenames when allow_swap=True.
    """
    if not local_title or not cand_title:
        return 0.0

    def _eval(t_in: Optional[str], a_in: Optional[str]) -> tuple[float, float, float]:
        t_sim = _sim(t_in, cand_title)
        a_sim = _sim(a_in, cand_artist) if a_in else -1.0
        # Hard gate: title must genuinely resemble the candidate title
        if t_sim < 0.62:
            return 0.0, t_sim, a_sim
        # Hard gate: if artist is known, it must match candidate artist (or appear in candidate title, e.g. remix)
        if a_in:
            artist_in_title = _sim(a_in, cand_title) >= 0.70 or (_norm(a_in) and _norm(a_in) in _norm(cand_title))
            if a_sim < 0.55 and not artist_in_title:
                return 0.0, t_sim, a_sim
            eff_a = max(a_sim, 0.72 if artist_in_title else 0.0)
        else:
            # Without an artist hint, require an even stronger title match
            if t_sim < 0.78:
                return 0.0, t_sim, a_sim
            eff_a = 0.65

        dur_score = 0.65
        if local_dur > 0 and cand_dur > 0:
            diff = abs(local_dur - cand_dur)
            if diff <= 4:
                dur_score = 1.0
            elif diff <= 10:
                dur_score = 0.85
            elif diff <= 20:
                dur_score = 0.50
            elif diff <= 35:
                dur_score = 0.25
            else:
                # Huge duration mismatch (>35s) penalizes heavily unless title+artist are near-exact
                if t_sim < 0.90 or eff_a < 0.85:
                    return 0.0, t_sim, a_sim
                dur_score = 0.10

        combined = (t_sim * 0.52) + (eff_a * 0.33) + (dur_score * 0.15)
        return combined, t_sim, eff_a

    best_score, _, _ = _eval(local_title, local_artist)
    if allow_swap and local_artist and local_title:
        swapped_score, _, _ = _eval(local_artist, local_title)
        if swapped_score > best_score:
            best_score = swapped_score
    return best_score


def _majority(values: list[Optional[str]]) -> Optional[str]:
    cleaned = [v.strip() for v in values if v and v.strip()]
    if not cleaned:
        return None
    return Counter(cleaned).most_common(1)[0][0]


@dataclass
class _ReleaseTrack:
    title: str
    artist: str
    track_number: int
    total_tracks: int
    disc_number: int
    total_discs: int
    duration_sec: float
    recording_id: Optional[str] = None


@dataclass
class _ReleaseInfo:
    title: str
    artist: str
    year: Optional[str]
    genre: Optional[str]
    release_id: Optional[str]
    release_group_id: Optional[str]
    cover_url: Optional[str]
    tracks: list[_ReleaseTrack]


class MusicIdentifier:
    def __init__(self, timeout: float = 15.0) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self.timeout = timeout
        self._last_mb_call = 0.0

    def _mb_get(self, endpoint: str, params: dict[str, object]) -> Optional[dict]:
        # MusicBrainz enforces <= 1 request/second
        elapsed = time.monotonic() - self._last_mb_call
        if elapsed < 1.1:
            time.sleep(1.1 - elapsed)
        self._last_mb_call = time.monotonic()

        full_params = dict(params)
        full_params["fmt"] = "json"
        try:
            resp = self.session.get(f"{MB_BASE}/{endpoint}", params=full_params, timeout=self.timeout)
            if resp.status_code == 200:
                return resp.json()
        except Exception:
            pass
        return None

    def _format_artist_credit(self, credits: list[dict]) -> str:
        parts: list[str] = []
        for item in credits or []:
            if isinstance(item, dict):
                name = item.get("name") or (item.get("artist") or {}).get("name") or ""
                joinphrase = item.get("joinphrase") or ""
                parts.append(name + joinphrase)
        return "".join(parts).strip()

    def _fetch_mb_release(self, release_id: str) -> Optional[_ReleaseInfo]:
        data = self._mb_get(
            f"release/{release_id}",
            {"inc": "recordings+artist-credits+release-groups+genres"},
        )
        if not data:
            return None

        album_title = data.get("title") or ""
        album_artist = self._format_artist_credit(data.get("artist-credit", []))
        date_str = data.get("date") or (data.get("release-group") or {}).get("first-release-date") or ""
        year = date_str[:4] if len(date_str) >= 4 else None
        rg_id = (data.get("release-group") or {}).get("id")

        genres = data.get("genres") or (data.get("release-group") or {}).get("genres") or []
        genre = genres[0].get("name").title() if genres and isinstance(genres[0], dict) and genres[0].get("name") else None

        media = data.get("media") or []
        total_discs = len(media) or 1
        tracks: list[_ReleaseTrack] = []
        for disc_idx, medium in enumerate(media, start=1):
            disc_num = medium.get("position") or disc_idx
            m_tracks = medium.get("tracks") or []
            total_tracks = len(m_tracks)
            for t_idx, tr in enumerate(m_tracks, start=1):
                rec = tr.get("recording") or {}
                t_title = tr.get("title") or rec.get("title") or ""
                t_artist = (
                    self._format_artist_credit(tr.get("artist-credit", []))
                    or self._format_artist_credit(rec.get("artist-credit", []))
                    or album_artist
                )
                pos = tr.get("position")
                try:
                    t_num = int(pos) if pos is not None else t_idx
                except (ValueError, TypeError):
                    t_num = t_idx
                length_ms = tr.get("length") or rec.get("length") or 0
                dur_sec = float(length_ms) / 1000.0 if length_ms else 0.0
                tracks.append(
                    _ReleaseTrack(
                        title=t_title,
                        artist=t_artist,
                        track_number=t_num,
                        total_tracks=total_tracks,
                        disc_number=int(disc_num),
                        total_discs=total_discs,
                        duration_sec=dur_sec,
                        recording_id=rec.get("id"),
                    )
                )

        if not tracks:
            return None

        return _ReleaseInfo(
            title=album_title,
            artist=album_artist,
            year=year,
            genre=genre,
            release_id=release_id,
            release_group_id=rg_id,
            cover_url=None,
            tracks=tracks,
        )

    def _search_mb_release_ids(
        self,
        artist_hint: Optional[str],
        album_hint: Optional[str],
        track_hints: list[tuple[Optional[int], Optional[str], Optional[str]]],
    ) -> list[str]:
        release_ids: list[str] = []

        # 1. Search by album + artist
        if album_hint:
            q_parts = [f'release:"{album_hint}"']
            if artist_hint:
                q_parts.append(f'artist:"{artist_hint}"')
            data = self._mb_get("release", {"query": " AND ".join(q_parts), "limit": 5})
            if data and data.get("releases"):
                for rel in data["releases"]:
                    rid = rel.get("id")
                    if rid and rid not in release_ids:
                        release_ids.append(rid)

            # Broaden search if strict AND returned nothing
            if not release_ids and artist_hint:
                data = self._mb_get("release", {"query": f"{artist_hint} {album_hint}", "limit": 5})
                if data and data.get("releases"):
                    for rel in data["releases"]:
                        rid = rel.get("id")
                        if rid and rid not in release_ids:
                            release_ids.append(rid)

        # 2. If still empty, search by recording titles
        if not release_ids and track_hints:
            candidate_counts: Counter[str] = Counter()
            for _, t_artist, t_title in track_hints[:3]:
                if not t_title:
                    continue
                eff_artist = t_artist or artist_hint
                q = f'recording:"{t_title}"'
                if eff_artist:
                    q += f' AND artist:"{eff_artist}"'
                data = self._mb_get("recording", {"query": q, "limit": 5})
                if data and data.get("recordings"):
                    for rec in data["recordings"]:
                        for rel in rec.get("releases") or []:
                            rid = rel.get("id")
                            if rid:
                                candidate_counts[rid] += 1
            for rid, _ in candidate_counts.most_common(4):
                if rid not in release_ids:
                    release_ids.append(rid)

        return release_ids[:4]

    def _search_itunes_release(
        self,
        artist_hint: Optional[str],
        album_hint: Optional[str],
        track_hints: list[tuple[Optional[int], Optional[str], Optional[str]]],
    ) -> Optional[_ReleaseInfo]:
        term = None
        if artist_hint and album_hint:
            term = f"{artist_hint} {album_hint}"
        elif album_hint:
            term = album_hint
        elif track_hints:
            _, t_artist, t_title = track_hints[0]
            term = f"{t_artist or artist_hint or ''} {t_title or ''}".strip()

        if not term:
            return None

        try:
            resp = self.session.get(
                ITUNES_SEARCH,
                params={"term": term, "entity": "album", "limit": 3},
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                return None
            albums = resp.json().get("results") or []
        except Exception:
            return None

        for alb in albums:
            coll_id = alb.get("collectionId")
            if not coll_id:
                continue
            try:
                lresp = self.session.get(
                    ITUNES_LOOKUP,
                    params={"id": coll_id, "entity": "song"},
                    timeout=self.timeout,
                )
                if lresp.status_code != 200:
                    continue
                items = lresp.json().get("results") or []
            except Exception:
                continue

            tracks: list[_ReleaseTrack] = []
            for item in items:
                if item.get("wrapperType") != "track":
                    continue
                tracks.append(
                    _ReleaseTrack(
                        title=item.get("trackName") or "",
                        artist=item.get("artistName") or alb.get("artistName") or "",
                        track_number=int(item.get("trackNumber") or (len(tracks) + 1)),
                        total_tracks=int(item.get("trackCount") or alb.get("trackCount") or len(tracks) + 1),
                        disc_number=int(item.get("discNumber") or 1),
                        total_discs=int(item.get("discCount") or 1),
                        duration_sec=float(item.get("trackTimeMillis") or 0) / 1000.0,
                    )
                )
            if not tracks:
                continue

            rel_date = alb.get("releaseDate") or ""
            art_url = alb.get("artworkUrl100")
            hi_res = art_url.replace("100x100bb", "1000x1000bb") if art_url else None
            return _ReleaseInfo(
                title=alb.get("collectionName") or "",
                artist=alb.get("artistName") or "",
                year=rel_date[:4] if len(rel_date) >= 4 else None,
                genre=alb.get("primaryGenreName"),
                release_id=None,
                release_group_id=None,
                cover_url=hi_res,
                tracks=tracks,
            )

        return None

    def _score_pair(
        self,
        local: LocalTrack,
        fn_track: Optional[int],
        fn_title: Optional[str],
        rel_track: _ReleaseTrack,
        fn_artist: Optional[str] = None,
    ) -> float:
        local_title = local.existing.title or fn_title or local.path.stem
        local_artist = local.existing.artist or fn_artist
        local_track_num = local.existing.track_number or fn_track

        t_sim = _sim(local_title, rel_track.title)
        # Also allow swapped "Title - Artist" filename if existing title tag is empty
        if not local.existing.title and fn_artist:
            t_sim = max(t_sim, _sim(fn_artist, rel_track.title))

        # Hard gate: if the local file has a real title (not "Track 01"), never match a totally different song
        if not _is_generic_track_name(local_title) and t_sim < 0.55:
            return 0.0

        # If artist is known and completely incompatible with the release track's artist, reject
        if local_artist and rel_track.artist:
            a_sim = _sim(local_artist, rel_track.artist)
            swapped_a_sim = _sim(fn_title, rel_track.artist) if (not local.existing.artist and fn_title) else 0.0
            if max(a_sim, swapped_a_sim) < 0.45 and _norm(local_artist) not in _norm(rel_track.title):
                return 0.0

        dur_score = 0.5
        if local.duration_sec > 0 and rel_track.duration_sec > 0:
            diff = abs(local.duration_sec - rel_track.duration_sec)
            if diff <= 3:
                dur_score = 1.0
            elif diff <= 8:
                dur_score = 0.8
            elif diff <= 20:
                dur_score = 0.4
            else:
                dur_score = 0.0

        num_score = 0.5
        if local_track_num is not None:
            num_score = 1.0 if local_track_num == rel_track.track_number else 0.1

        if _is_generic_track_name(local_title):
            return (dur_score * 0.55) + (num_score * 0.45)

        return (t_sim * 0.65) + (dur_score * 0.20) + (num_score * 0.15)

    def _match_tracks_to_release(
        self,
        locals_list: list[LocalTrack],
        fn_hints: list[tuple[Optional[int], Optional[str], Optional[str]]],
        release: _ReleaseInfo,
    ) -> tuple[float, dict[Path, tuple[TrackMetadata, float]]]:
        pairs: list[tuple[float, int, int]] = []
        for li, local in enumerate(locals_list):
            fn_num, fn_artist, fn_title = fn_hints[li]
            for ri, rt in enumerate(release.tracks):
                sc = self._score_pair(local, fn_num, fn_title, rt, fn_artist=fn_artist)
                if sc >= 0.55:
                    pairs.append((sc, li, ri))

        pairs.sort(key=lambda x: x[0], reverse=True)
        used_local: set[int] = set()
        used_rel: set[int] = set()
        matched: dict[Path, tuple[TrackMetadata, float]] = {}

        for sc, li, ri in pairs:
            if li in used_local or ri in used_rel:
                continue
            used_local.add(li)
            used_rel.add(ri)
            rt = release.tracks[ri]
            meta = TrackMetadata(
                title=rt.title,
                artist=rt.artist or release.artist,
                album=release.title,
                album_artist=release.artist,
                track_number=rt.track_number,
                total_tracks=rt.total_tracks,
                disc_number=rt.disc_number,
                total_discs=rt.total_discs,
                year=release.year,
                genre=release.genre,
                mb_recording_id=rt.recording_id,
                mb_release_id=release.release_id,
                mb_release_group_id=release.release_group_id,
                cover_url=release.cover_url,
            )
            matched[locals_list[li].path] = (meta, sc)

        if not matched:
            return 0.0, {}

        avg_score = sum(sc for _, sc in matched.values()) / len(locals_list)
        count_diff = abs(len(release.tracks) - len(locals_list))
        if count_diff == 0 and len(matched) == len(locals_list):
            avg_score = min(1.0, avg_score + 0.04)
        return avg_score, matched

    def _identify_single_track_itunes(
        self,
        local: LocalTrack,
        fn_hint: tuple[Optional[int], Optional[str], Optional[str]],
        folder_artist: Optional[str],
        folder_album: Optional[str],
    ) -> tuple[TrackMetadata, float]:
        fn_num, fn_artist, fn_title = fn_hint
        title = local.existing.title or fn_title or local.path.stem
        artist = local.existing.artist or fn_artist or folder_artist
        allow_swap = not bool(local.existing.title and local.existing.artist)

        # Fallback metadata keeps only existing tags if no confident match is found
        best_meta = TrackMetadata()
        best_score = 0.0

        queries = []
        if artist and title:
            queries.append(f"{artist} {title}")
            if allow_swap:
                queries.append(f"{title} {artist}")
        else:
            queries.append(title)

        seen_ids: set[int] = set()
        for term in queries:
            try:
                resp = self.session.get(
                    ITUNES_SEARCH,
                    params={"term": term, "entity": "song", "limit": 8},
                    timeout=self.timeout,
                )
                if resp.status_code != 200:
                    continue
                for item in resp.json().get("results") or []:
                    tid = item.get("trackId")
                    if tid in seen_ids:
                        continue
                    if tid is not None:
                        seen_ids.add(tid)
                    dur = float(item.get("trackTimeMillis") or 0) / 1000.0
                    sc = _score_track_candidate(
                        local_title=title,
                        local_artist=artist,
                        cand_title=item.get("trackName"),
                        cand_artist=item.get("artistName"),
                        local_dur=local.duration_sec,
                        cand_dur=dur,
                        allow_swap=allow_swap,
                    )
                    if sc > best_score and sc >= 0.72:
                        best_score = sc
                        rel_date = item.get("releaseDate") or ""
                        art_url = item.get("artworkUrl100")
                        best_meta = TrackMetadata(
                            title=item.get("trackName") or title,
                            artist=item.get("artistName") or artist,
                            album=item.get("collectionName") or folder_album,
                            album_artist=item.get("artistName") or artist,
                            track_number=item.get("trackNumber") or fn_num,
                            total_tracks=item.get("trackCount"),
                            disc_number=item.get("discNumber") or 1,
                            total_discs=item.get("discCount") or 1,
                            year=rel_date[:4] if len(rel_date) >= 4 else None,
                            genre=item.get("primaryGenreName"),
                            cover_url=art_url.replace("100x100bb", "1000x1000bb") if art_url else None,
                        )
            except Exception:
                continue
            if best_score >= 0.88:
                break

        return best_meta, best_score

    def _is_likely_mixed_folder(
        self,
        folder: Path,
        tracks: list[LocalTrack],
        fn_hints: list[tuple[Optional[int], Optional[str], Optional[str]]],
    ) -> bool:
        """Heuristic: return True if the folder appears to contain assorted songs from different albums."""
        if len(tracks) <= 1:
            return False

        # 1. Existing album tags explicitly disagree (2+ distinct albums)
        distinct_albums = {_norm(t.existing.album) for t in tracks if _norm(t.existing.album)}
        if len(distinct_albums) >= 2:
            return True

        # 2. Filenames contain 2+ distinct "Artist - Title" prefixes and no shared album tag
        if not distinct_albums:
            fn_artists = {_norm(h[1]) for h in fn_hints if _norm(h[1])}
            if len(fn_artists) >= 2:
                return True

        # 3. Existing artist tags have 2+ distinct artists with no shared album or album_artist
        if not distinct_albums:
            album_artists = {_norm(t.existing.album_artist) for t in tracks if _norm(t.existing.album_artist)}
            track_artists = {_norm(t.existing.artist) for t in tracks if _norm(t.existing.artist)}
            if not album_artists and len(track_artists) >= 2:
                return True

        # 4. Generic folder name (e.g. Downloads, Favorites, Random, Misc) with no album tags
        generic_mixed_names = {
            "downloads", "desktop", "music", "songs", "favorites", "favourites",
            "playlist", "playlists", "random", "misc", "unsorted", "mix", "mp3", "flac", "new folder",
        }
        if not distinct_albums and folder.name.strip().lower() in generic_mixed_names:
            return True

        return False

    def _identify_single_track_mb(
        self,
        local: LocalTrack,
        fn_hint: tuple[Optional[int], Optional[str], Optional[str]],
        folder_artist: Optional[str],
        folder_album: Optional[str],
    ) -> tuple[Optional[TrackMetadata], float]:
        fn_num, fn_artist, fn_title = fn_hint
        title = local.existing.title or fn_title or local.path.stem
        artist = local.existing.artist or fn_artist or folder_artist
        allow_swap = not bool(local.existing.title and local.existing.artist)
        if not title:
            return None, 0.0

        queries = []
        if artist:
            queries.append(f'recording:"{title}" AND artist:"{artist}"')
            if allow_swap:
                queries.append(f'recording:"{artist}" AND artist:"{title}"')
        else:
            queries.append(f'recording:"{title}"')

        best_meta: Optional[TrackMetadata] = None
        best_score = 0.0
        for q in queries:
            data = self._mb_get("recording", {"query": q, "limit": 5})
            if not data or not data.get("recordings"):
                continue
            for rec in data["recordings"]:
                rec_title = rec.get("title") or ""
                rec_artist = self._format_artist_credit(rec.get("artist-credit", []))
                dur = float(rec.get("length") or 0) / 1000.0
                sc = _score_track_candidate(
                    local_title=title,
                    local_artist=artist,
                    cand_title=rec_title,
                    cand_artist=rec_artist,
                    local_dur=local.duration_sec,
                    cand_dur=dur,
                    allow_swap=allow_swap,
                )
                if sc > best_score and sc >= 0.72:
                    releases = rec.get("releases") or []
                    chosen_rel = releases[0] if releases else {}
                    rel_date = chosen_rel.get("date") or ""
                    rg = chosen_rel.get("release-group") or {}
                    best_score = sc
                    best_meta = TrackMetadata(
                        title=rec_title or title,
                        artist=rec_artist or artist,
                        album=chosen_rel.get("title") or local.existing.album or folder_album,
                        album_artist=rec_artist or artist,
                        track_number=local.existing.track_number or fn_num,
                        year=rel_date[:4] if len(rel_date) >= 4 else None,
                        mb_recording_id=rec.get("id"),
                        mb_release_id=chosen_rel.get("id"),
                        mb_release_group_id=rg.get("id"),
                    )
            if best_score >= 0.88:
                break
        return best_meta, best_score

    def identify_folder(
        self,
        folder: Path,
        tracks: list[LocalTrack],
        log: Optional[Callable[[str], None]] = None,
        on_track_status: Optional[Callable[[int, int, str], None]] = None,
    ) -> dict[Path, tuple[TrackMetadata, float]]:
        """Identify album and track metadata for all tracks in a single folder.

        Handles both single-album folders and folders of assorted/random songs cleanly.
        """
        if not tracks:
            return {}

        folder_artist, folder_album, folder_year = parse_hints_from_folder(folder)
        fn_hints = [parse_hints_from_filename(t.path) for t in tracks]
        total = len(tracks)

        # Assorted / random songs folder: identify each song individually!
        if self._is_likely_mixed_folder(folder, tracks, fn_hints):
            if log:
                log(f"Detected assorted songs in '{folder.name}' — identifying each song individually.")
            results: dict[Path, tuple[TrackMetadata, float]] = {}
            for idx, local in enumerate(tracks):
                if on_track_status:
                    on_track_status(idx + 1, total, f"Identifying '{local.path.name}'...")
                # Prefer fast iTunes song lookup first for loose tracks, fallback to MusicBrainz recording search
                meta, sc = self._identify_single_track_itunes(local, fn_hints[idx], None, None)
                if sc < 0.72:
                    mb_meta, mb_sc = self._identify_single_track_mb(local, fn_hints[idx], None, None)
                    if mb_meta and mb_sc > sc:
                        meta, sc = mb_meta, mb_sc
                results[local.path] = (meta, sc)
            return results

        artist_hint = (
            _majority([t.existing.album_artist for t in tracks])
            or _majority([t.existing.artist for t in tracks])
            or _majority([h[1] for h in fn_hints])
            or folder_artist
        )
        album_hint = _majority([t.existing.album for t in tracks]) or folder_album
        existing_mbid = _majority([t.existing.mb_release_id for t in tracks])

        if log:
            log(f"Identifying folder '{folder.name}' (hints: artist={artist_hint!r}, album={album_hint!r})")
        if on_track_status:
            on_track_status(1, total, f"Searching album for '{folder.name}'...")

        best_score = 0.0
        best_mapping: dict[Path, tuple[TrackMetadata, float]] = {}

        # 1. Try MusicBrainz releases
        candidate_ids: list[str] = []
        if existing_mbid:
            candidate_ids.append(existing_mbid)
        for rid in self._search_mb_release_ids(artist_hint, album_hint, fn_hints):
            if rid not in candidate_ids:
                candidate_ids.append(rid)

        for rid in candidate_ids[:3]:
            rel = self._fetch_mb_release(rid)
            if not rel:
                continue
            score, mapping = self._match_tracks_to_release(tracks, fn_hints, rel)
            if score > best_score:
                best_score = score
                best_mapping = mapping
            if best_score >= 0.85:
                break

        # 2. If MusicBrainz match is weak, try iTunes album lookup
        if best_score < 0.65:
            it_rel = self._search_itunes_release(artist_hint, album_hint, fn_hints)
            if it_rel:
                score, mapping = self._match_tracks_to_release(tracks, fn_hints, it_rel)
                if score > best_score:
                    best_score = score
                    best_mapping = mapping

        # 3. For any still-unmatched or low-confidence tracks, identify per song
        results: dict[Path, tuple[TrackMetadata, float]] = {}
        for idx, local in enumerate(tracks):
            matched = best_mapping.get(local.path)
            if matched and matched[1] >= 0.55:
                results[local.path] = matched
            else:
                if on_track_status:
                    on_track_status(idx + 1, total, f"Identifying '{local.path.name}'...")
                meta, sc = self._identify_single_track_itunes(local, fn_hints[idx], artist_hint, album_hint)
                if sc < 0.70:
                    mb_meta, mb_sc = self._identify_single_track_mb(local, fn_hints[idx], artist_hint, album_hint)
                    if mb_meta and mb_sc > sc:
                        meta, sc = mb_meta, mb_sc
                if not meta.year and folder_year:
                    meta.year = folder_year
                results[local.path] = (meta, sc)

        return results
