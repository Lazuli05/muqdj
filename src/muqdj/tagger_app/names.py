"""File and folder name templates such as '## - Song' or 'Artist - Album (Year)'."""

from __future__ import annotations

import re
from pathlib import Path

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_TOKEN = re.compile(r"\{track:0(\d)d\}|\{(track|title|song|artist|albumartist|album|year|disc)\}"
                    r"|##|#|\b(Song|Title|AlbumArtist|Artist|Album|Year|Disc)\b")

FILE_PRESETS = ("## - Song", "# - Song", "## - Artist - Song", "Artist - Song", "Disc-## - Song", "Song")
FOLDER_PRESETS = ("Artist - Album", "Artist - Album (Year)", "Year - Album", "Album")
SAMPLE = {"title": "Midnight City", "artist": "M83", "albumartist": "M83", "album": "Hurry Up, We're Dreaming",
          "track": "2", "disc": "1", "date": "2011"}

# Safe Windows MAX_PATH budgets (Windows MAX_PATH is 260; leave room for "(2)" and ".lrc" / child names)
MAX_FILE_PATH = 248
MAX_DIR_PATH = 220


def sanitize(name: str, max_len: int = 180) -> str:
    """Clean a file or folder component while preserving valid leading dots like '...Baby One More Time'."""
    s = name.replace(": ", " - ").replace(":", "-")
    s = re.sub(r"\s+", " ", _ILLEGAL.sub("", s)).lstrip(" ").rstrip(" .")
    if not s or not s.strip("."):
        s = "Untitled"
    if s.split(".")[0].upper() in _RESERVED:
        s = "_" + s
    if max_len > 0 and len(s) > max_len:
        s = s[:max_len].rstrip(" .")
        if not s or not s.strip("."):
            s = "Untitled"
    return s


def cap_name(parent: Path, name: str, is_dir: bool = False, max_path: int | None = None) -> str:
    """Shorten a file or folder name if parent / name would exceed safe Windows MAX_PATH."""
    limit = max_path if max_path is not None else (MAX_DIR_PATH if is_dir else MAX_FILE_PATH)
    parent_len = len(str(parent))
    budget = limit - parent_len - 1  # -1 for path separator
    if budget <= 0:
        return name
    if len(name) <= budget:
        return name
    if is_dir:
        cut = name[:max(budget, 8)].rstrip(" .")
        return sanitize(cut, max_len=max(budget, 8))
    ext = Path(name).suffix
    stem = name[:-len(ext)] if ext else name
    stem_budget = max(budget - len(ext), 8)
    cut = stem[:stem_budget].rstrip(" .")
    return sanitize(cut, max_len=stem_budget) + ext


def render(template: str, tags: dict[str, str]) -> str:
    """Fill a template from tags. Missing numbers drop out cleanly with their adjacent separators."""
    tpl = (template or "## - Song").strip() or "## - Song"
    n = (tags.get("track") or "").strip()
    num = int(n) if n.isdigit() else None
    d = (tags.get("disc") or "").strip()
    disc_val = str(int(d)) if d.isdigit() else d
    title = (tags.get("title") or "").strip() or "Untitled"
    artist = (tags.get("artist") or "").strip() or "Unknown Artist"
    values = {
        "title": title,
        "song": title,
        "artist": artist,
        "albumartist": (tags.get("albumartist") or "").strip() or artist,
        "album": (tags.get("album") or "").strip() or "Unknown Album",
        "year": (tags.get("date") or "").strip()[:4],
        "disc": disc_val,
        "track": "" if num is None else str(num),
    }
    sent = "\x00"

    def sub(m: re.Match) -> str:
        if m.group(1):
            return sent if num is None else f"{num:0{int(m.group(1))}d}"
        tok = m.group(2) or (m.group(3) or "").lower()
        if tok:
            val = values["title" if tok == "song" else tok]
            return val if val else sent
        if m.group(0) == "##":
            return sent if num is None else f"{num:02d}"
        return values["track"] or sent

    out = _TOKEN.sub(sub, tpl)
    # Remove empty bracketed/parenthesized groups (including ones containing only empty tokens)
    out = re.sub(r"\(\s*\x00*\s*\)|\[\s*\x00*\s*\]", "", out)
    # Collapse adjacent empty tokens separated only by delimiters (e.g. Disc-## -> \x00-\x00 -> \x00)
    out = re.sub(r"\x00(?:[\s\-_.]+\x00)+", sent, out)
    # Strip leading empty token and its immediately following separator (preserving leading '...' on titles)
    out = re.sub(r"^\s*\x00(?:\s*[-_]\s*|\s*\.(?!\.)\s*|\s+)?", "", out)
    # Strip trailing separator and empty token
    out = re.sub(r"(?:\s*[-_.]\s*|\s+)?\x00\s*$", "", out)
    # Clean remaining inline empty tokens and one adjacent separator
    out = re.sub(r"\s*-\s*\x00\s*-\s*", " - ", out)
    out = re.sub(r"[-_]\x00", "", out)
    out = re.sub(r"\x00[-_]", "", out)
    out = re.sub(r"\s*\x00\s*", " ", out)
    # Strip stray leading dashes/underscores/spaces (NOT leading dots!) and trailing punctuation
    out = re.sub(r"^[\s\-_]+|[\s\-_.]+$", "", out)
    out = re.sub(r"\s+-\s+-\s+", " - ", out)
    return sanitize(out)


def folder_name(template: str, artist: str, album: str, year: str) -> str:
    if not artist and not album:
        return ""
    return render(
        template or "Artist - Album",
        {
            "title": album,
            "artist": artist or "Unknown Artist",
            "albumartist": artist,
            "album": album or "Unknown Album",
            "date": year,
        },
    )
