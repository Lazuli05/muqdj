"""Reading and writing tags with mutagen. Tags are a flat dict of strings so a
plan can show and edit them as a simple before/after table."""

from __future__ import annotations

import base64
import re
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path

from mutagen.aiff import AIFF
from mutagen.asf import ASF, ASFByteArrayAttribute
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, SYLT, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TPOS, TRCK, TXXX, UFID, USLT
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE

SUPPORTED = {".mp3", ".flac", ".m4a", ".mp4", ".m4b", ".ogg", ".opus", ".wav", ".aiff", ".aif", ".wma"}
SUPPORTED_ORDER = (".mp3", ".flac", ".m4a", ".mp4", ".m4b", ".ogg", ".opus", ".wav", ".aiff", ".aif", ".wma")

FIELDS = ("title", "artist", "album", "albumartist", "track", "tracktotal", "disc", "disctotal", "date", "genre")
IDS = ("mb_trackid", "mb_albumid", "mb_releasegroupid")
ALL_FIELDS = FIELDS + IDS
NUMERIC_FIELDS = frozenset({"track", "tracktotal", "disc", "disctotal"})
LABELS = {
    "title": "Title",
    "artist": "Artist",
    "album": "Album",
    "albumartist": "Album artist",
    "track": "Track",
    "tracktotal": "Tracks",
    "disc": "Disc",
    "disctotal": "Discs",
    "date": "Year",
    "genre": "Genre",
    "mb_trackid": "MB recording",
    "mb_albumid": "MB release",
    "mb_releasegroupid": "MB release group",
}

_TXXX = {"mb_albumid": "MusicBrainz Album Id", "mb_releasegroupid": "MusicBrainz Release Group Id"}
_MP3_TEXT = {"title": TIT2, "artist": TPE1, "album": TALB, "albumartist": TPE2, "date": TDRC, "genre": TCON}
_VORBIS = {
    "title": "title",
    "artist": "artist",
    "album": "album",
    "albumartist": "albumartist",
    "track": "tracknumber",
    "tracktotal": "tracktotal",
    "disc": "discnumber",
    "disctotal": "disctotal",
    "date": "date",
    "genre": "genre",
    "mb_trackid": "musicbrainz_trackid",
    "mb_albumid": "musicbrainz_albumid",
    "mb_releasegroupid": "musicbrainz_releasegroupid",
}
_MP4 = {"title": "\xa9nam", "artist": "\xa9ART", "album": "\xa9alb", "albumartist": "aART", "date": "\xa9day",
        "genre": "\xa9gen"}
_MP4_FREE = {
    "mb_trackid": "----:com.apple.iTunes:MusicBrainz Track Id",
    "mb_albumid": "----:com.apple.iTunes:MusicBrainz Album Id",
    "mb_releasegroupid": "----:com.apple.iTunes:MusicBrainz Release Group Id",
}
_ASF = {
    "title": "Title",
    "artist": "Author",
    "album": "WM/AlbumTitle",
    "albumartist": "WM/AlbumArtist",
    "date": "WM/Year",
    "genre": "WM/Genre",
    "mb_trackid": "MusicBrainz/Track Id",
    "mb_albumid": "MusicBrainz/Album Id",
    "mb_releasegroupid": "MusicBrainz/Release Group Id",
}
_FRONT = {0, 3}
_STAMP = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
MB_UFID = "http://musicbrainz.org"

_ID3_EXTS = {".mp3", ".wav", ".aiff", ".aif"}
_VORBIS_EXTS = {".flac", ".ogg", ".opus"}
_MP4_EXTS = {".m4a", ".mp4", ".m4b"}
_ASF_EXTS = {".wma"}


def format_list() -> str:
    """Human-readable list of supported formats derived from SUPPORTED."""
    ordered = [ext.lstrip(".").upper() for ext in SUPPORTED_ORDER if ext in SUPPORTED]
    extras = sorted(ext.lstrip(".").upper() for ext in SUPPORTED if ext not in SUPPORTED_ORDER)
    return " · ".join(ordered + extras)


def file_dialog_filter() -> str:
    """Qt file dialog filter derived from SUPPORTED."""
    ordered = [f"*{ext}" for ext in SUPPORTED_ORDER if ext in SUPPORTED]
    extras = sorted(f"*{ext}" for ext in SUPPORTED if ext not in SUPPORTED_ORDER)
    return f"Audio ({' '.join(ordered + extras)})"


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


def _digits(raw: str | None) -> str:
    if not raw:
        return ""
    d = re.sub(r"\D", "", str(raw).partition("/")[0])
    return str(int(d)) if d else ""


def _first(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        v = v[0] if v else ""
    return str(v).strip()


def _save_with_retry(fn, *args, **kwargs):
    """Retry mutagen save on transient Windows file locks (WinError 5 / 32)."""
    for attempt in range(5):
        try:
            return fn(*args, **kwargs)
        except OSError as exc:
            winerr = getattr(exc, "winerror", None)
            if attempt < 4 and (isinstance(exc, PermissionError) or winerr in (5, 32)):
                time.sleep(0.06 * (2 ** attempt))
                continue
            raise


def _open_id3(path: Path):
    ext = path.suffix.lower()
    if ext == ".mp3":
        return MP3(path)
    if ext == ".wav":
        return WAVE(path)
    if ext in (".aiff", ".aif"):
        return AIFF(path)
    raise ValueError(f"Unsupported ID3 format: {ext}")


def _open_vorbis(path: Path):
    ext = path.suffix.lower()
    if ext == ".flac":
        return FLAC(path)
    if ext == ".ogg":
        return OggVorbis(path)
    if ext == ".opus":
        return OggOpus(path)
    raise ValueError(f"Unsupported Vorbis format: {ext}")


def _vorbis_pictures(audio) -> list[Picture]:
    if isinstance(audio, FLAC):
        return list(audio.pictures)
    pics = []
    for raw_b64 in audio.get("metadata_block_picture") or []:
        try:
            pics.append(Picture(base64.b64decode(raw_b64)))
        except Exception:
            continue
    return pics


def _unpack_asf_picture(raw: bytes) -> tuple[int, str, bytes] | None:
    """Parse ASF WM/Picture binary payload -> (pic_type, mime, image_bytes)."""
    try:
        if len(raw) < 5:
            return None
        pic_type, data_len = struct.unpack_from("<BI", raw, 0)
        pos = 5
        # UTF-16LE null-terminated mime string
        mime_end = raw.find(b"\x00\x00", pos)
        if mime_end < 0:
            return None
        if (mime_end - pos) % 2 == 1:
            mime_end += 1
        mime = raw[pos:mime_end].decode("utf-16-le", "ignore")
        pos = mime_end + 2
        # UTF-16LE null-terminated description string
        desc_end = raw.find(b"\x00\x00", pos)
        if desc_end < 0:
            return None
        if (desc_end - pos) % 2 == 1:
            desc_end += 1
        pos = desc_end + 2
        data = raw[pos:pos + data_len] if data_len else raw[pos:]
        return pic_type, mime, data
    except Exception:
        return None


def _pack_asf_picture(data: bytes, mime: str, pic_type: int = 3, desc: str = "Cover") -> bytes:
    mime_b = mime.encode("utf-16-le") + b"\x00\x00"
    desc_b = desc.encode("utf-16-le") + b"\x00\x00"
    return struct.pack("<BI", pic_type, len(data)) + mime_b + desc_b + data


def _read_txxx_ci(id3_tags, desc: str) -> str:
    """Case-insensitive MP3 TXXX lookup."""
    want = desc.lower()
    for frame in id3_tags.getall("TXXX"):
        if (frame.desc or "").lower() == want:
            return _first(frame.text)
    return ""


def _read_cover_bytes(audio, ext: str) -> tuple[bytes, str] | None:
    """Extract front cover (bytes, mime) from an opened mutagen audio object."""
    if ext in _ID3_EXTS:
        id3 = audio.tags
        if not id3:
            return None
        apics = [f for f in id3.getall("APIC") if f.data]
        front = next((f for f in apics if f.type == 3), None)
        if front is None:
            return None
        return bytes(front.data), (front.mime or "image/jpeg")
    if ext in _VORBIS_EXTS:
        pics = [p for p in _vorbis_pictures(audio) if p.data]
        front = next((p for p in pics if p.type == 3), None)
        if front is None:
            return None
        return bytes(front.data), (front.mime or "image/jpeg")
    if ext in _MP4_EXTS:
        covr = (audio.tags or {}).get("covr")
        if not covr:
            return None
        c = covr[0]
        mime = "image/png" if getattr(c, "imageformat", None) == MP4Cover.FORMAT_PNG else "image/jpeg"
        return bytes(c), mime
    if ext in _ASF_EXTS:
        for attr in (audio.tags or {}).get("WM/Picture") or []:
            parsed = _unpack_asf_picture(bytes(attr.value))
            if parsed and parsed[0] == 3 and parsed[2]:
                return parsed[2], parsed[1] or "image/jpeg"
        return None
    return None


def read_cover(path: Path) -> tuple[bytes, str] | None:
    """Read the embedded front cover (bytes, mime) from an audio file, or None."""
    path = Path(path)
    ext = path.suffix.lower()
    try:
        if ext in _ID3_EXTS:
            audio = _open_id3(path)
        elif ext in _VORBIS_EXTS:
            audio = _open_vorbis(path)
        elif ext in _MP4_EXTS:
            audio = MP4(path)
        elif ext in _ASF_EXTS:
            audio = ASF(path)
        else:
            return None
        return _read_cover_bytes(audio, ext)
    except Exception:
        return None


def read(path: Path) -> TrackFile:
    """Read one file's tags, cover flag, lyrics and sibling .lrc. Raises on unreadable files."""
    path = Path(path)
    ext = path.suffix.lower()
    t: dict[str, str] = {}
    out = TrackFile(path)
    if ext in _ID3_EXTS:
        audio = _open_id3(path)
        id3 = audio.tags
        if id3 is not None:
            for k, frame in (("title", "TIT2"), ("artist", "TPE1"), ("album", "TALB"), ("albumartist", "TPE2"),
                             ("date", "TDRC")):
                t[k] = _first(id3.get(frame))
            tcon = id3.get("TCON")
            t["genre"] = (tcon.genres[0] if tcon and tcon.genres else "")
            t["track"], t["tracktotal"] = _pair(_first(id3.get("TRCK")))
            t["disc"], t["disctotal"] = _pair(_first(id3.get("TPOS")))
            for k, desc in _TXXX.items():
                t[k] = _read_txxx_ci(id3, desc)
            uf = id3.get(f"UFID:{MB_UFID}")
            t["mb_trackid"] = uf.data.decode("ascii", "ignore") if uf else ""
            out.has_cover = any(f.data and f.type == 3 for f in id3.getall("APIC"))
            uslt = id3.getall("USLT")
            out.lyrics = (str(uslt[0].text).strip() or None) if uslt else None
    elif ext in _VORBIS_EXTS:
        audio = _open_vorbis(path)
        for k, key in _VORBIS.items():
            t[k] = _first(audio.get(key))
        t["track"], tt = _pair(t["track"])
        t["disc"], dt = _pair(t["disc"])
        t["tracktotal"] = _pair(t["tracktotal"] or _first(audio.get("totaltracks")))[0] or tt
        t["disctotal"] = _pair(t["disctotal"] or _first(audio.get("totaldiscs")))[0] or dt
        t["date"] = t["date"] or _first(audio.get("year"))
        out.has_cover = any(p.data and p.type == 3 for p in _vorbis_pictures(audio))
        out.lyrics = _first(audio.get("lyrics")) or _first(audio.get("unsyncedlyrics")) or None
    elif ext in _MP4_EXTS:
        audio = MP4(path)
        mp4 = audio.tags or {}
        for k, key in _MP4.items():
            t[k] = _first(mp4.get(key))
        for k, key, tot in (("track", "trkn", "tracktotal"), ("disc", "disk", "disctotal")):
            n, total = (mp4.get(key) or [(0, 0)])[0]
            t[k], t[tot] = (str(n) if n else ""), (str(total) if total else "")
        for k, key in _MP4_FREE.items():
            v = mp4.get(key)
            t[k] = bytes(v[0]).decode("utf-8", "ignore") if v else ""
        out.has_cover = bool(mp4.get("covr"))
        out.lyrics = _first(mp4.get("\xa9lyr")) or None
    elif ext in _ASF_EXTS:
        audio = ASF(path)
        asf = audio.tags or {}
        for k, key in _ASF.items():
            t[k] = _first(asf.get(key))
        t["track"], t["tracktotal"] = _pair(_first(asf.get("WM/TrackNumber")))
        t["disc"], t["disctotal"] = _pair(_first(asf.get("WM/PartOfSet")))
        out.has_cover = any(
            (parsed := _unpack_asf_picture(bytes(a.value))) is not None and parsed[0] == 3 and bool(parsed[2])
            for a in (asf.get("WM/Picture") or [])
        )
        out.lyrics = _first(asf.get("WM/Lyrics")) or None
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


def _unpack_cover_arg(cover) -> tuple[bytes, str, int, int] | None:
    if cover is None:
        return None
    if len(cover) == 2:
        return cover[0], cover[1], 0, 0
    return cover[0], cover[1], int(cover[2] or 0), int(cover[3] or 0)


def write(path: Path, final: dict[str, str], changed: set[str],
          cover: tuple[bytes, str] | tuple[bytes, str, int, int] | None = None,
          lyrics: str | None = None) -> None:
    """Write only the changed fields (an empty value deletes the field). Other frames, other
    pictures (back covers etc.) and the file's ID3 version are left as they were."""
    path = Path(path)
    ext = path.suffix.lower()
    cov = _unpack_cover_arg(cover)
    if ext in _ID3_EXTS:
        _write_id3(path, final, changed, cov, lyrics)
    elif ext in _VORBIS_EXTS:
        _write_vorbis(path, final, changed, cov, lyrics)
    elif ext in _MP4_EXTS:
        _write_mp4(path, final, changed, cov, lyrics)
    elif ext in _ASF_EXTS:
        _write_asf(path, final, changed, cov, lyrics)
    else:
        raise ValueError(f"Unsupported format: {ext}")


def _joined(final: dict[str, str], a: str, b: str) -> str:
    n, total = _digits(final.get(a, "")), _digits(final.get(b, ""))
    return f"{n}/{total}" if n and total else n


def _unique_apic_desc(id3_tags) -> str:
    """Choose an APIC desc that cannot collide with an existing non-front APIC HashKey."""
    used = {f.desc for f in id3_tags.getall("APIC") if f.type not in _FRONT}
    for cand in ("Cover", "Front Cover", "Cover (Front)", "Front"):
        if cand not in used:
            return cand
    i = 2
    while f"Cover {i}" in used:
        i += 1
    return f"Cover {i}"


def _write_id3(path: Path, final: dict[str, str], changed: set[str], cover, lyrics: str | None):
    audio = _open_id3(path)
    new = audio.tags is None
    if new:
        audio.add_tags()
    id3 = audio.tags
    version = 3 if new or id3.version < (2, 4, 0) else 4
    for k, cls in _MP3_TEXT.items():
        if k in changed:
            id3.delall(cls.__name__)
            if final.get(k):
                id3.add(cls(encoding=3, text=[final[k]]))
    for frame, cls, a, b in (("TRCK", TRCK, "track", "tracktotal"), ("TPOS", TPOS, "disc", "disctotal")):
        if changed & {a, b}:
            id3.delall(frame)
            value = _joined(final, a, b)
            if value:
                id3.add(cls(encoding=3, text=[value]))
    for k, desc in _TXXX.items():
        if k in changed:
            want = desc.lower()
            for key in [key for key, f in list(id3.items()) if key.startswith("TXXX") and (f.desc or "").lower() == want]:
                del id3[key]
            if final.get(k):
                id3.add(TXXX(encoding=3, desc=desc, text=[final[k]]))
    if "mb_trackid" in changed:
        id3.delall(f"UFID:{MB_UFID}")
        if final.get("mb_trackid"):
            id3.add(UFID(owner=MB_UFID, data=final["mb_trackid"].encode("ascii", "ignore")))
    if cover:
        data, mime, _, _ = cover
        for key in [k for k, f in list(id3.items()) if k.startswith("APIC") and f.type in _FRONT]:
            del id3[key]
        desc = _unique_apic_desc(id3)
        id3.add(APIC(encoding=3, mime=mime, type=3, desc=desc, data=data))
    if lyrics:
        id3.delall("USLT")
        id3.add(USLT(encoding=3, lang="eng", desc="", text=lyrics))
        entries = _sylt(lyrics)
        if entries:
            id3.delall("SYLT")
            id3.add(SYLT(encoding=3, lang="eng", format=2, type=1, desc="", text=entries))
    _save_with_retry(audio.save, v2_version=version)


def _write_vorbis(path: Path, final: dict[str, str], changed: set[str], cover, lyrics: str | None):
    audio = _open_vorbis(path)
    if audio.tags is None:
        audio.add_tags()
    changed = set(changed)
    for k, tot, alias in (("track", "tracktotal", "totaltracks"), ("disc", "disctotal", "totaldiscs")):
        if changed & {k, tot}:
            changed |= {k, tot}
            if alias in audio:
                del audio[alias]
    if "date" in changed and "year" in audio:
        del audio["year"]
    for k in changed & set(ALL_FIELDS):
        key = _VORBIS[k]
        val = _digits(final.get(k)) if k in NUMERIC_FIELDS else (final.get(k) or "")
        if val:
            audio[key] = [val]
        elif key in audio:
            del audio[key]
    if cover:
        data, mime, w, h = cover
        pic = Picture()
        pic.type = 3
        pic.mime = mime
        pic.desc = "Cover"
        pic.width = w
        pic.height = h
        pic.depth = 24
        pic.data = data
        if isinstance(audio, FLAC):
            keep = [p for p in audio.pictures if p.type not in _FRONT]
            audio.clear_pictures()
            for p in keep:
                audio.add_picture(p)
            audio.add_picture(pic)
        else:
            keep_b64 = []
            for raw_b64 in audio.get("metadata_block_picture") or []:
                try:
                    existing = Picture(base64.b64decode(raw_b64))
                    if existing.type not in _FRONT:
                        keep_b64.append(raw_b64)
                except Exception:
                    continue
            keep_b64.append(base64.b64encode(pic.write()).decode("ascii"))
            audio["metadata_block_picture"] = keep_b64
    if lyrics:
        audio["lyrics"] = [lyrics]
        if "unsyncedlyrics" in audio:
            del audio["unsyncedlyrics"]
    _save_with_retry(audio.save)


def _write_mp4(path: Path, final: dict[str, str], changed: set[str], cover, lyrics: str | None):
    audio = MP4(path)
    if audio.tags is None:
        audio.add_tags()
    mp4 = audio.tags
    for k, key in _MP4.items():
        if k in changed:
            if final.get(k):
                mp4[key] = [final[k]]
            else:
                mp4.pop(key, None)
    for k, key, tot in (("track", "trkn", "tracktotal"), ("disc", "disk", "disctotal")):
        if changed & {k, tot}:
            n_s, total_s = _digits(final.get(k, "")), _digits(final.get(tot, ""))
            if n_s or total_s:
                mp4[key] = [(int(n_s) if n_s else 0, int(total_s) if total_s else 0)]
            else:
                mp4.pop(key, None)
    for k, key in _MP4_FREE.items():
        if k in changed:
            if final.get(k):
                mp4[key] = [MP4FreeForm(final[k].encode("utf-8"))]
            else:
                mp4.pop(key, None)
    if cover:
        data, mime, _, _ = cover
        fmt = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
        mp4["covr"] = [MP4Cover(data, imageformat=fmt)]
    if lyrics:
        mp4["\xa9lyr"] = [lyrics]
    _save_with_retry(audio.save)


def _write_asf(path: Path, final: dict[str, str], changed: set[str], cover, lyrics: str | None):
    audio = ASF(path)
    if audio.tags is None:
        audio.add_tags()
    asf = audio.tags
    for k, key in _ASF.items():
        if k in changed:
            if final.get(k):
                asf[key] = [final[k]]
            else:
                asf.pop(key, None)
    if changed & {"track", "tracktotal"}:
        val = _joined(final, "track", "tracktotal")
        if val:
            asf["WM/TrackNumber"] = [val]
        else:
            asf.pop("WM/TrackNumber", None)
    if changed & {"disc", "disctotal"}:
        val = _joined(final, "disc", "disctotal")
        if val:
            asf["WM/PartOfSet"] = [val]
        else:
            asf.pop("WM/PartOfSet", None)
    if cover:
        data, mime, _, _ = cover
        keep = []
        for attr in asf.get("WM/Picture") or []:
            parsed = _unpack_asf_picture(bytes(attr.value))
            if parsed is None or parsed[0] not in _FRONT:
                keep.append(attr)
        keep.append(ASFByteArrayAttribute(_pack_asf_picture(data, mime, 3, "Cover")))
        asf["WM/Picture"] = keep
    if lyrics:
        asf["WM/Lyrics"] = [lyrics]
    _save_with_retry(audio.save)
