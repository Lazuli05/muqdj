"""Reading and writing tags with mutagen. Tags are a flat dict of strings so a
plan can show and edit them as a simple before/after table."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, SYLT, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TPOS, TRCK, TXXX, UFID, USLT
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm

SUPPORTED = {".mp3", ".flac", ".m4a"}

FIELDS = ("title", "artist", "album", "albumartist", "track", "tracktotal", "disc", "disctotal", "date", "genre")
IDS = ("mb_trackid", "mb_albumid", "mb_releasegroupid")
ALL_FIELDS = FIELDS + IDS
LABELS = {"title": "Title", "artist": "Artist", "album": "Album", "albumartist": "Album artist", "track": "Track",
          "tracktotal": "Tracks", "disc": "Disc", "disctotal": "Discs", "date": "Year", "genre": "Genre",
          "mb_trackid": "MB recording", "mb_albumid": "MB release", "mb_releasegroupid": "MB release group"}

_TXXX = {"mb_albumid": "MusicBrainz Album Id", "mb_releasegroupid": "MusicBrainz Release Group Id"}
_MP3_TEXT = {"title": TIT2, "artist": TPE1, "album": TALB, "albumartist": TPE2, "date": TDRC, "genre": TCON}
_VORBIS = {"title": "title", "artist": "artist", "album": "album", "albumartist": "albumartist",
           "track": "tracknumber", "tracktotal": "tracktotal", "disc": "discnumber", "disctotal": "disctotal",
           "date": "date", "genre": "genre", "mb_trackid": "musicbrainz_trackid",
           "mb_albumid": "musicbrainz_albumid", "mb_releasegroupid": "musicbrainz_releasegroupid"}
_MP4 = {"title": "\xa9nam", "artist": "\xa9ART", "album": "\xa9alb", "albumartist": "aART", "date": "\xa9day",
        "genre": "\xa9gen"}
_MP4_FREE = {"mb_trackid": "----:com.apple.iTunes:MusicBrainz Track Id",
             "mb_albumid": "----:com.apple.iTunes:MusicBrainz Album Id",
             "mb_releasegroupid": "----:com.apple.iTunes:MusicBrainz Release Group Id"}
_FRONT = {0, 3}
_STAMP = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
MB_UFID = "http://musicbrainz.org"


@dataclass
class TrackFile:
    path: Path
    duration: float = 0.0
    tags: dict[str, str] = field(default_factory=dict)
    has_cover: bool = False
    lyrics: str | None = None
    lrc: Path | None = None
    lrc_synced: bool = False


def is_synced(text: str | None) -> bool:
    """True when the text has LRC timestamps on more than one line (or is a short stamped snippet)."""
    if not text:
        return False
    lines = [ln for ln in text.splitlines() if ln.strip()]
    stamped = sum(1 for ln in lines if _STAMP.search(ln))
    return stamped >= 2 or (stamped == 1 and len(lines) <= 3)


def read_text(path: Path) -> str | None:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


def _pair(raw: str | None) -> tuple[str, str]:
    if not raw:
        return "", ""
    a, _, b = str(raw).partition("/")
    a, b = re.sub(r"\D", "", a), re.sub(r"\D", "", b)
    return (str(int(a)) if a else ""), (str(int(b)) if b else "")


def _first(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        v = v[0] if v else ""
    return str(v).strip()


def read(path: Path) -> TrackFile:
    """Read one file's tags, cover flag, lyrics and sibling .lrc. Raises on unreadable files."""
    path = Path(path)
    ext = path.suffix.lower()
    t: dict[str, str] = {}
    out = TrackFile(path)
    if ext == ".mp3":
        audio = MP3(path)
        tags = audio.tags
        if tags is not None:
            for k, frame in (("title", "TIT2"), ("artist", "TPE1"), ("album", "TALB"), ("albumartist", "TPE2"),
                             ("date", "TDRC")):
                t[k] = _first(tags.get(frame))
            tcon = tags.get("TCON")
            t["genre"] = (tcon.genres[0] if tcon and tcon.genres else "")
            t["track"], t["tracktotal"] = _pair(_first(tags.get("TRCK")))
            t["disc"], t["disctotal"] = _pair(_first(tags.get("TPOS")))
            for k, desc in _TXXX.items():
                t[k] = _first(tags.get(f"TXXX:{desc}"))
            uf = tags.get(f"UFID:{MB_UFID}")
            t["mb_trackid"] = uf.data.decode("ascii", "ignore") if uf else ""
            out.has_cover = any(f.data for f in tags.getall("APIC"))
            uslt = tags.getall("USLT")
            out.lyrics = (str(uslt[0].text).strip() or None) if uslt else None
    elif ext == ".flac":
        audio = FLAC(path)
        for k, key in _VORBIS.items():
            t[k] = _first(audio.get(key))
        t["track"], tt = _pair(t["track"])
        t["disc"], dt = _pair(t["disc"])
        t["tracktotal"] = _pair(t["tracktotal"] or _first(audio.get("totaltracks")))[0] or tt
        t["disctotal"] = _pair(t["disctotal"] or _first(audio.get("totaldiscs")))[0] or dt
        t["date"] = t["date"] or _first(audio.get("year"))
        out.has_cover = any(p.data for p in audio.pictures)
        out.lyrics = _first(audio.get("lyrics")) or _first(audio.get("unsyncedlyrics")) or None
    elif ext == ".m4a":
        audio = MP4(path)
        tags = audio.tags or {}
        for k, key in _MP4.items():
            t[k] = _first(tags.get(key))
        for k, key, tot in (("track", "trkn", "tracktotal"), ("disc", "disk", "disctotal")):
            n, total = (tags.get(key) or [(0, 0)])[0]
            t[k], t[tot] = (str(n) if n else ""), (str(total) if total else "")
        for k, key in _MP4_FREE.items():
            v = tags.get(key)
            t[k] = bytes(v[0]).decode("utf-8", "ignore") if v else ""
        out.has_cover = bool(tags.get("covr"))
        out.lyrics = _first(tags.get("\xa9lyr")) or None
    else:
        raise ValueError(f"Unsupported format: {ext}")
    out.duration = float(getattr(audio.info, "length", 0.0) or 0.0)
    out.tags = {k: t.get(k, "") for k in ALL_FIELDS}
    lrc = path.with_suffix(".lrc")
    if lrc.exists():
        out.lrc = lrc
        out.lrc_synced = is_synced(read_text(lrc))
    return out


def _sylt(lrc: str) -> list[tuple[str, int]]:
    entries = []
    for line in lrc.splitlines():
        stamps = list(_STAMP.finditer(line))
        if not stamps:
            continue
        text = _STAMP.sub("", line).strip()
        for m in stamps:
            ms = int((m.group(3) or "0").ljust(3, "0")[:3])
            entries.append((text, (int(m.group(1)) * 60 + int(m.group(2))) * 1000 + ms))
    return sorted(entries, key=lambda e: e[1])


def write(path: Path, final: dict[str, str], changed: set[str], cover: tuple[bytes, str] | None = None,
          lyrics: str | None = None) -> None:
    """Write only the changed fields (an empty value deletes the field). Other frames, other
    pictures (back covers etc.) and the file's ID3 version are left as they were."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".mp3":
        _write_mp3(path, final, changed, cover, lyrics)
    elif ext == ".flac":
        _write_flac(path, final, changed, cover, lyrics)
    elif ext == ".m4a":
        _write_mp4(path, final, changed, cover, lyrics)
    else:
        raise ValueError(f"Unsupported format: {ext}")


def _joined(final: dict[str, str], a: str, b: str) -> str:
    n, total = final.get(a, ""), final.get(b, "")
    return f"{n}/{total}" if n and total else n


def _write_mp3(path, final, changed, cover, lyrics):
    audio = MP3(path)
    new = audio.tags is None
    if new:
        audio.add_tags()
    tags = audio.tags
    version = 3 if new or tags.version < (2, 4, 0) else 4
    for k, cls in _MP3_TEXT.items():
        if k in changed:
            tags.delall(cls.__name__)
            if final.get(k):
                tags.add(cls(encoding=3, text=[final[k]]))
    for frame, cls, a, b in (("TRCK", TRCK, "track", "tracktotal"), ("TPOS", TPOS, "disc", "disctotal")):
        if changed & {a, b}:
            tags.delall(frame)
            value = _joined(final, a, b)
            if value:
                tags.add(cls(encoding=3, text=[value]))
    for k, desc in _TXXX.items():
        if k in changed:
            tags.delall(f"TXXX:{desc}")
            if final.get(k):
                tags.add(TXXX(encoding=3, desc=desc, text=[final[k]]))
    if "mb_trackid" in changed:
        tags.delall(f"UFID:{MB_UFID}")
        if final.get("mb_trackid"):
            tags.add(UFID(owner=MB_UFID, data=final["mb_trackid"].encode("ascii", "ignore")))
    if cover:
        for key in [k for k, f in tags.items() if k.startswith("APIC") and f.type in _FRONT]:
            del tags[key]
        tags.add(APIC(encoding=3, mime=cover[1], type=3, desc="Cover", data=cover[0]))
    if lyrics:
        tags.delall("USLT")
        tags.add(USLT(encoding=3, lang="eng", desc="", text=lyrics))
        entries = _sylt(lyrics)
        if entries:
            tags.delall("SYLT")
            tags.add(SYLT(encoding=3, lang="eng", format=2, type=1, desc="", text=entries))
    audio.save(v2_version=version)


def _write_flac(path, final, changed, cover, lyrics):
    audio = FLAC(path)
    if audio.tags is None:
        audio.add_tags()
    for k, tot, alias in (("track", "tracktotal", "totaltracks"), ("disc", "disctotal", "totaldiscs")):
        if changed & {k, tot}:
            changed = changed | {k, tot}
            if alias in audio:
                del audio[alias]
    if "date" in changed and "year" in audio:
        del audio["year"]
    for k in changed & set(ALL_FIELDS):
        key = _VORBIS[k]
        if final.get(k):
            audio[key] = [final[k]]
        elif key in audio:
            del audio[key]
    if cover:
        keep = [p for p in audio.pictures if p.type not in _FRONT]
        audio.clear_pictures()
        for p in keep:
            audio.add_picture(p)
        pic = Picture()
        pic.type, pic.mime, pic.desc, pic.data = 3, cover[1], "Cover", cover[0]
        audio.add_picture(pic)
    if lyrics:
        audio["lyrics"] = [lyrics]
    audio.save()


def _write_mp4(path, final, changed, cover, lyrics):
    audio = MP4(path)
    if audio.tags is None:
        audio.add_tags()
    tags = audio.tags
    for k, key in _MP4.items():
        if k in changed:
            if final.get(k):
                tags[key] = [final[k]]
            else:
                tags.pop(key, None)
    for k, key, tot in (("track", "trkn", "tracktotal"), ("disc", "disk", "disctotal")):
        if changed & {k, tot}:
            n, total = final.get(k, ""), final.get(tot, "")
            if n.isdigit() or total.isdigit():
                tags[key] = [(int(n) if n.isdigit() else 0, int(total) if total.isdigit() else 0)]
            else:
                tags.pop(key, None)
    for k, key in _MP4_FREE.items():
        if k in changed:
            if final.get(k):
                tags[key] = [MP4FreeForm(final[k].encode())]
            else:
                tags.pop(key, None)
    if cover:
        fmt = MP4Cover.FORMAT_PNG if cover[1] == "image/png" else MP4Cover.FORMAT_JPEG
        tags["covr"] = [MP4Cover(cover[0], imageformat=fmt)]
    if lyrics:
        tags["\xa9lyr"] = [lyrics]
    audio.save()
