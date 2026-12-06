from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from mutagen.flac import FLAC, Picture
from mutagen.id3 import (
    APIC,
    ID3,
    ID3NoHeaderError,
    SYLT,
    TALB,
    TCON,
    TDRC,
    TIT2,
    TPE1,
    TPE2,
    TPOS,
    TRCK,
    TXXX,
    USLT,
)
from mutagen.mp3 import MP3

from .lyrics import is_synced_lyrics, read_text_file
from .models import LocalTrack, TrackMetadata

SUPPORTED_EXTENSIONS = {".mp3", ".flac"}

_TRACK_PREFIX_RE = re.compile(
    r"^\s*(?:(?P<disc>\d{1,2})\s*[-.]\s*)?(?P<track>\d{1,3})\s*(?:[-._)\]]\s*|\s+)(?P<rest>.+?)\s*$"
)
_LRC_LINE_RE = re.compile(r"^((?:\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\])+)\s*(.*)$")
_LRC_STAMP_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")


def _parse_int_pair(raw: Optional[str]) -> tuple[Optional[int], Optional[int]]:
    if not raw:
        return None, None
    parts = str(raw).strip().split("/")
    first = None
    second = None
    try:
        first = int(re.sub(r"\D", "", parts[0])) if parts[0] else None
    except ValueError:
        first = None
    if len(parts) > 1:
        try:
            second = int(re.sub(r"\D", "", parts[1])) if parts[1] else None
        except ValueError:
            second = None
    return first, second


def _first_str(val: object) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, (list, tuple)):
        if not val:
            return None
        val = val[0]
    s = str(val).strip()
    return s if s else None


def parse_hints_from_filename(path: Path) -> tuple[Optional[int], Optional[str], Optional[str]]:
    """Return (track_number, artist_hint, title_hint) inferred from filename stem."""
    stem = path.stem.strip()
    track_num: Optional[int] = None
    rest = stem

    m = _TRACK_PREFIX_RE.match(stem)
    if m:
        try:
            track_num = int(m.group("track"))
        except ValueError:
            track_num = None
        rest = m.group("rest").strip()

    if " - " in rest:
        left, right = rest.split(" - ", 1)
        if left.strip() and right.strip():
            return track_num, left.strip(), right.strip()

    return track_num, None, rest or stem


def parse_hints_from_folder(folder: Path) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Return (artist_hint, album_hint, year_hint) inferred from folder name and parent."""
    name = folder.name.strip()
    year: Optional[str] = None

    # Extract trailing (YYYY) or [YYYY]
    ym = re.search(r"[\(\[](\d{4})[\)\]]", name)
    if ym:
        year = ym.group(1)
        name = re.sub(r"\s*[\(\[]\d{4}[\)\]]\s*", " ", name).strip()

    # Strip common release tags like [FLAC], (320kbps), [24-96], etc.
    name = re.sub(
        r"\s*[\(\[](?:flac|mp3|320\s*kbps|v0|web|cd|vinyl|deluxe|remastered|24[-\s]?bit|16[-\s]?bit)[^\)\]]*[\)\]]",
        "",
        name,
        flags=re.IGNORECASE,
    ).strip(" -_")

    if " - " in name:
        artist, album = name.split(" - ", 1)
        return artist.strip() or None, album.strip() or None, year

    # Check if parent folder looks like an artist name (not a generic root folder)
    parent_name = folder.parent.name.strip() if folder.parent else ""
    generic_parents = {
        "", "music", "downloads", "desktop", "albums", "flac", "mp3",
        "audio", "songs", "library", "scratch", "users", "documents",
    }
    artist_hint = parent_name if parent_name.lower() not in generic_parents else None
    return artist_hint, name or None, year


def read_local_track(path: Path) -> LocalTrack:
    ext = path.suffix.lower()
    meta = TrackMetadata()
    duration = 0.0
    has_cover = False
    embedded_lyrics: Optional[str] = None

    if ext == ".mp3":
        audio = MP3(path)
        duration = float(getattr(audio.info, "length", 0.0) or 0.0)
        tags = audio.tags
        if tags is not None:
            meta.title = _first_str(tags.get("TIT2"))
            meta.artist = _first_str(tags.get("TPE1"))
            meta.album = _first_str(tags.get("TALB"))
            meta.album_artist = _first_str(tags.get("TPE2"))
            trck = _first_str(tags.get("TRCK"))
            meta.track_number, meta.total_tracks = _parse_int_pair(trck)
            tpos = _first_str(tags.get("TPOS"))
            meta.disc_number, meta.total_discs = _parse_int_pair(tpos)
            tdrc = _first_str(tags.get("TDRC"))
            if tdrc:
                meta.year = tdrc[:4]
            meta.genre = _first_str(tags.get("TCON"))

            apics = tags.getall("APIC")
            has_cover = any(bool(getattr(frame, "data", None)) for frame in apics)

            uslts = tags.getall("USLT")
            if uslts:
                embedded_lyrics = str(uslts[0].text or "").strip() or None

            for txxx in tags.getall("TXXX"):
                desc = (txxx.desc or "").lower()
                if desc == "musicbrainz album id":
                    meta.mb_release_id = _first_str(txxx.text)
                elif desc == "musicbrainz release group id":
                    meta.mb_release_group_id = _first_str(txxx.text)

    elif ext == ".flac":
        audio = FLAC(path)
        duration = float(getattr(audio.info, "length", 0.0) or 0.0)
        meta.title = _first_str(audio.get("title"))
        meta.artist = _first_str(audio.get("artist"))
        meta.album = _first_str(audio.get("album"))
        meta.album_artist = _first_str(audio.get("albumartist"))
        tn, tt = _parse_int_pair(_first_str(audio.get("tracknumber")))
        meta.track_number = tn
        meta.total_tracks = tt or _parse_int_pair(_first_str(audio.get("tracktotal")))[0]
        dn, dt = _parse_int_pair(_first_str(audio.get("discnumber")))
        meta.disc_number = dn
        meta.total_discs = dt or _parse_int_pair(_first_str(audio.get("disctotal")))[0]
        date_val = _first_str(audio.get("date")) or _first_str(audio.get("year"))
        if date_val:
            meta.year = date_val[:4]
        meta.genre = _first_str(audio.get("genre"))
        meta.mb_release_id = _first_str(audio.get("musicbrainz_albumid"))
        meta.mb_recording_id = _first_str(audio.get("musicbrainz_trackid"))
        meta.mb_release_group_id = _first_str(audio.get("musicbrainz_releasegroupid"))

        has_cover = any(bool(pic.data) for pic in audio.pictures)
        embedded_lyrics = (
            _first_str(audio.get("lyrics"))
            or _first_str(audio.get("unsyncedlyrics"))
            or _first_str(audio.get("syncedlyrics"))
        )
    else:
        raise ValueError(f"Unsupported audio format: {ext}")

    lrc_path = path.with_suffix(".lrc")
    has_synced_lrc = False
    has_unsynced_lrc = False
    if lrc_path.exists():
        lrc_text = read_text_file(lrc_path)
        if lrc_text and lrc_text.strip():
            if is_synced_lyrics(lrc_text):
                has_synced_lrc = True
            else:
                has_unsynced_lrc = True
    else:
        lrc_path = None

    return LocalTrack(
        path=path,
        extension=ext,
        duration_sec=duration,
        existing=meta,
        has_cover_art=has_cover,
        lrc_path=lrc_path,
        has_synced_lrc=has_synced_lrc,
        has_unsynced_lrc=has_unsynced_lrc,
        embedded_lyrics=embedded_lyrics,
    )


def merge_metadata(
    existing: TrackMetadata,
    identified: TrackMetadata,
    overwrite: bool = False,
) -> tuple[TrackMetadata, list[str]]:
    """Merge identified metadata into existing metadata.

    When overwrite=False, only fills fields that are missing in existing.
    Returns (merged_metadata, list_of_updated_field_names).
    """
    merged = TrackMetadata(
        title=existing.title,
        artist=existing.artist,
        album=existing.album,
        album_artist=existing.album_artist,
        track_number=existing.track_number,
        total_tracks=existing.total_tracks,
        disc_number=existing.disc_number,
        total_discs=existing.total_discs,
        year=existing.year,
        genre=existing.genre,
        mb_recording_id=existing.mb_recording_id,
        mb_release_id=existing.mb_release_id,
        mb_release_group_id=existing.mb_release_group_id,
        cover_url=identified.cover_url or existing.cover_url,
    )
    updated: list[str] = []

    fields = [
        "title",
        "artist",
        "album",
        "album_artist",
        "track_number",
        "total_tracks",
        "disc_number",
        "total_discs",
        "year",
        "genre",
        "mb_recording_id",
        "mb_release_id",
        "mb_release_group_id",
    ]
    for f in fields:
        new_val = getattr(identified, f)
        old_val = getattr(existing, f)
        if new_val is None or (isinstance(new_val, str) and not new_val.strip()):
            continue
        if overwrite or old_val is None or (isinstance(old_val, str) and not old_val.strip()):
            if new_val != old_val:
                setattr(merged, f, new_val)
                updated.append(f)

    return merged, updated


def write_metadata(path: Path, meta: TrackMetadata) -> None:
    ext = path.suffix.lower()
    if ext == ".mp3":
        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            tags = ID3()

        if meta.title:
            tags.delall("TIT2")
            tags.add(TIT2(encoding=3, text=[meta.title]))
        if meta.artist:
            tags.delall("TPE1")
            tags.add(TPE1(encoding=3, text=[meta.artist]))
        if meta.album:
            tags.delall("TALB")
            tags.add(TALB(encoding=3, text=[meta.album]))
        if meta.album_artist:
            tags.delall("TPE2")
            tags.add(TPE2(encoding=3, text=[meta.album_artist]))
        if meta.track_number is not None:
            trck = f"{meta.track_number}/{meta.total_tracks}" if meta.total_tracks else str(meta.track_number)
            tags.delall("TRCK")
            tags.add(TRCK(encoding=3, text=[trck]))
        if meta.disc_number is not None:
            tpos = f"{meta.disc_number}/{meta.total_discs}" if meta.total_discs else str(meta.disc_number)
            tags.delall("TPOS")
            tags.add(TPOS(encoding=3, text=[tpos]))
        if meta.year:
            tags.delall("TDRC")
            tags.add(TDRC(encoding=3, text=[meta.year]))
        if meta.genre:
            tags.delall("TCON")
            tags.add(TCON(encoding=3, text=[meta.genre]))
        if meta.mb_release_id:
            tags.add(TXXX(encoding=3, desc="MusicBrainz Album Id", text=[meta.mb_release_id]))
        if meta.mb_release_group_id:
            tags.add(TXXX(encoding=3, desc="MusicBrainz Release Group Id", text=[meta.mb_release_group_id]))

        tags.save(path, v2_version=3)

    elif ext == ".flac":
        audio = FLAC(path)
        if meta.title:
            audio["title"] = [meta.title]
        if meta.artist:
            audio["artist"] = [meta.artist]
        if meta.album:
            audio["album"] = [meta.album]
        if meta.album_artist:
            audio["albumartist"] = [meta.album_artist]
        if meta.track_number is not None:
            audio["tracknumber"] = [str(meta.track_number)]
        if meta.total_tracks is not None:
            audio["tracktotal"] = [str(meta.total_tracks)]
        if meta.disc_number is not None:
            audio["discnumber"] = [str(meta.disc_number)]
        if meta.total_discs is not None:
            audio["disctotal"] = [str(meta.total_discs)]
        if meta.year:
            audio["date"] = [meta.year]
        if meta.genre:
            audio["genre"] = [meta.genre]
        if meta.mb_release_id:
            audio["musicbrainz_albumid"] = [meta.mb_release_id]
        if meta.mb_recording_id:
            audio["musicbrainz_trackid"] = [meta.mb_recording_id]
        if meta.mb_release_group_id:
            audio["musicbrainz_releasegroupid"] = [meta.mb_release_group_id]
        audio.save()


def embed_cover_art(
    path: Path,
    image_bytes: bytes,
    mime: str,
    width: int,
    height: int,
) -> None:
    ext = path.suffix.lower()
    if ext == ".mp3":
        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            tags = ID3()
        tags.delall("APIC")
        tags.add(
            APIC(
                encoding=3,
                mime=mime,
                type=3,  # Front cover
                desc="Cover",
                data=image_bytes,
            )
        )
        tags.save(path, v2_version=3)
    elif ext == ".flac":
        audio = FLAC(path)
        audio.clear_pictures()
        pic = Picture()
        pic.type = 3  # Front cover
        pic.mime = mime
        pic.desc = "Cover"
        pic.width = width
        pic.height = height
        pic.depth = 24
        pic.data = image_bytes
        audio.add_picture(pic)
        audio.save()


def _parse_lrc_to_sylt(lrc_text: str) -> list[tuple[str, int]]:
    entries: list[tuple[str, int]] = []
    for line in lrc_text.splitlines():
        m = _LRC_LINE_RE.match(line.strip())
        if not m:
            continue
        stamps_str, lyric_text = m.group(1), m.group(2).strip()
        for sm in _LRC_STAMP_RE.finditer(stamps_str):
            mins = int(sm.group(1))
            secs = int(sm.group(2))
            frac = sm.group(3) or "0"
            ms = int(frac.ljust(3, "0")[:3])
            total_ms = (mins * 60 + secs) * 1000 + ms
            entries.append((lyric_text + "\n", total_ms))
    entries.sort(key=lambda item: item[1])
    return entries


def embed_lyrics(path: Path, lyrics_text: str) -> None:
    ext = path.suffix.lower()
    if ext == ".mp3":
        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            tags = ID3()
        tags.delall("USLT")
        tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics_text))
        if is_synced_lyrics(lyrics_text):
            sylt_entries = _parse_lrc_to_sylt(lyrics_text)
            if sylt_entries:
                tags.delall("SYLT")
                tags.add(
                    SYLT(
                        encoding=3,
                        lang="eng",
                        format=2,  # milliseconds
                        type=1,  # lyrics
                        desc="",
                        text=sylt_entries,
                    )
                )
        tags.save(path, v2_version=3)
    elif ext == ".flac":
        audio = FLAC(path)
        audio["lyrics"] = [lyrics_text]
        audio.save()
