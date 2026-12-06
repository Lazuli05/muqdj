from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Optional

from .models import TrackMetadata

_ILLEGAL_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MULTI_SPACE_RE = re.compile(r"\s+")
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

# Single-pass tokenizer supporting both {field} placeholders and friendly shorthand (##, #, Song, Artist, Album, Year, Disc)
_TOKEN_RE = re.compile(
    r"\{track:0(\d+)d\}|\{track\}|\{title\}|\{song\}|\{artist\}|\{albumartist\}|\{album\}|\{year\}|\{disc\}"
    r"|##|#|\bSong\b|\bTitle\b|\bArtist\b|\bAlbumArtist\b|\bAlbum\b|\bYear\b|\bDisc\b"
)


def sanitize_filename(name: str) -> str:
    # Replace colon with " -" for cleaner titles like "Part 1: Dawn" -> "Part 1 - Dawn"
    cleaned = name.replace(": ", " - ").replace(":", "-")
    cleaned = _ILLEGAL_CHARS_RE.sub("", cleaned)
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip(" .")
    if not cleaned:
        cleaned = "Untitled"
    if cleaned.upper() in _WINDOWS_RESERVED:
        cleaned = f"_{cleaned}"
    # Keep filenames within safe Windows length
    if len(cleaned) > 180:
        cleaned = cleaned[:180].rstrip(" .")
    return cleaned


def format_track_stem(template: str, meta: TrackMetadata, fallback_stem: str = "Untitled") -> str:
    """Render a filename stem (without extension) from a template and metadata."""
    tpl = (template or "## - Song").strip()
    if not tpl:
        tpl = "## - Song"

    track_num = meta.track_number
    disc_num = meta.disc_number
    title = (meta.title or fallback_stem).strip()
    artist = (meta.artist or "Unknown Artist").strip()
    album_artist = (meta.album_artist or artist).strip()
    album = (meta.album or "Unknown Album").strip()
    year = (meta.year or "").strip()

    def _replace(match: re.Match[str]) -> str:
        tok = match.group(0)
        if tok.startswith("{track:0"):
            width = int(match.group(1))
            return f"{track_num:0{width}d}" if track_num is not None else ""
        if tok == "##":
            return f"{track_num:02d}" if track_num is not None else ""
        if tok in ("#", "{track}"):
            return str(track_num) if track_num is not None else ""
        if tok in ("Song", "Title", "{title}", "{song}"):
            return title
        if tok in ("Artist", "{artist}"):
            return artist
        if tok in ("AlbumArtist", "{albumartist}"):
            return album_artist
        if tok in ("Album", "{album}"):
            return album
        if tok in ("Year", "{year}"):
            return year
        if tok in ("Disc", "{disc}"):
            return str(disc_num) if disc_num is not None else ""
        return tok

    rendered = _TOKEN_RE.sub(_replace, tpl)
    # Clean up dangling leading/trailing separators if track number or year was missing
    rendered = re.sub(r"^\s*[-_.]+\s*", "", rendered)
    rendered = re.sub(r"\s*[-_.]+\s*$", "", rendered)
    rendered = re.sub(r"\(\s*\)|\[\s*\]", "", rendered)
    return sanitize_filename(rendered)


def preview_format(template: str) -> str:
    sample = TrackMetadata(
        title="Midnight City",
        artist="M83",
        album_artist="M83",
        album="Hurry Up, We're Dreaming",
        track_number=2,
        total_tracks=22,
        disc_number=1,
        year="2011",
    )
    return format_track_stem(template, sample) + ".flac"


def format_folder_name(
    artist: Optional[str],
    album: Optional[str],
    year: Optional[str] = None,
    template: str = "Artist - Album",
    fallback: str = "Unknown Album",
) -> str:
    """Format an album folder name (defaults to 'Artist - Album')."""
    art = (artist or "").strip()
    alb = (album or "").strip()
    yr = (year or "").strip()

    if not art and not alb:
        return sanitize_filename(fallback)
    if not art:
        return sanitize_filename(alb)
    if not alb:
        return sanitize_filename(art)

    meta = TrackMetadata(
        title=alb,
        artist=art,
        album_artist=art,
        album=alb,
        year=yr or None,
    )
    return format_track_stem(template or "Artist - Album", meta, fallback_stem=fallback)


def safe_rename_folder(
    folder: Path,
    new_name: str,
    dry_run: bool = False,
) -> tuple[Path, str]:
    """Safely rename an album folder to new_name inside the same parent directory."""
    clean_name = sanitize_filename(new_name)
    target = folder.parent / clean_name

    if folder.name == target.name:
        return folder, "Unchanged"

    same_case_only = folder.resolve() == target.resolve() if target.exists() else False
    if target.exists() and not same_case_only:
        idx = 2
        while True:
            candidate = folder.parent / f"{clean_name} ({idx})"
            if not candidate.exists():
                target = candidate
                break
            idx += 1

    if dry_run:
        return target, f"Would rename folder -> {target.name}"

    if same_case_only:
        tmp = folder.parent / f".__tmp_dir_{uuid.uuid4().hex}"
        folder.rename(tmp)
        tmp.rename(target)
    else:
        folder.rename(target)

    return target, f"Renamed folder -> {target.name}"


def safe_rename_pair(
    audio_path: Path,
    new_stem: str,
    lrc_path: Optional[Path] = None,
    dry_run: bool = False,
) -> tuple[Path, Optional[Path], str]:
    """Rename audio file and its matching .lrc file safely.

    Returns (new_audio_path, new_lrc_path, status_message).
    """
    target_audio = audio_path.with_name(f"{new_stem}{audio_path.suffix}")
    target_lrc = target_audio.with_suffix(".lrc") if lrc_path and lrc_path.exists() else None

    if audio_path.name == target_audio.name:
        return audio_path, lrc_path, "Unchanged"

    # Avoid clobbering a different existing file (case-only rename on Windows is OK)
    same_file_case_only = audio_path.resolve() == target_audio.resolve() if target_audio.exists() else False
    if target_audio.exists() and not same_file_case_only:
        idx = 2
        while True:
            candidate = audio_path.with_name(f"{new_stem} ({idx}){audio_path.suffix}")
            if not candidate.exists():
                target_audio = candidate
                if target_lrc is not None:
                    target_lrc = target_audio.with_suffix(".lrc")
                break
            idx += 1

    if dry_run:
        return target_audio, target_lrc, f"Would rename -> {target_audio.name}"

    if same_file_case_only:
        tmp = audio_path.with_name(f".__tmp_{uuid.uuid4().hex}{audio_path.suffix}")
        audio_path.rename(tmp)
        tmp.rename(target_audio)
    else:
        audio_path.rename(target_audio)

    new_lrc: Optional[Path] = lrc_path
    if lrc_path and lrc_path.exists() and target_lrc is not None and lrc_path.name != target_lrc.name:
        same_lrc = lrc_path.resolve() == target_lrc.resolve() if target_lrc.exists() else False
        if not target_lrc.exists() or same_lrc:
            if same_lrc:
                tmp_lrc = lrc_path.with_name(f".__tmp_{uuid.uuid4().hex}.lrc")
                lrc_path.rename(tmp_lrc)
                tmp_lrc.rename(target_lrc)
            else:
                lrc_path.rename(target_lrc)
            new_lrc = target_lrc

    return target_audio, new_lrc, f"Renamed -> {target_audio.name}"
