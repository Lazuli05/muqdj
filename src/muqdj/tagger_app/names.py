"""File and folder name templates such as '## - Song' or 'Artist - Album (Year)'."""

from __future__ import annotations

import re

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_TOKEN = re.compile(r"\{track:0(\d)d\}|\{(track|title|song|artist|albumartist|album|year|disc)\}"
                    r"|##|#|\b(Song|Title|AlbumArtist|Artist|Album|Year|Disc)\b")

FILE_PRESETS = ("## - Song", "# - Song", "## - Artist - Song", "Artist - Song", "Disc-## - Song", "Song")
FOLDER_PRESETS = ("Artist - Album", "Artist - Album (Year)", "Year - Album", "Album")
SAMPLE = {"title": "Midnight City", "artist": "M83", "albumartist": "M83", "album": "Hurry Up, We're Dreaming",
          "track": "2", "disc": "1", "date": "2011"}


def sanitize(name: str) -> str:
    s = name.replace(": ", " - ").replace(":", "-")
    s = re.sub(r"\s+", " ", _ILLEGAL.sub("", s)).strip(" .")
    if not s:
        s = "Untitled"
    if s.split(".")[0].upper() in _RESERVED:
        s = "_" + s
    return s[:180].rstrip(" .")


def render(template: str, tags: dict[str, str]) -> str:
    """Fill a template from tags. Missing numbers drop out with their separator."""
    tpl = (template or "## - Song").strip() or "## - Song"
    n = tags.get("track", "")
    num = int(n) if n.isdigit() else None
    title = tags.get("title") or "Untitled"
    artist = tags.get("artist") or "Unknown Artist"
    values = {"title": title, "song": title, "artist": artist, "albumartist": tags.get("albumartist") or artist,
              "album": tags.get("album") or "Unknown Album", "year": (tags.get("date") or "")[:4],
              "disc": tags.get("disc", ""), "track": "" if num is None else str(num)}

    def sub(m: re.Match) -> str:
        if m.group(1):
            return "" if num is None else f"{num:0{int(m.group(1))}d}"
        tok = m.group(2) or (m.group(3) or "").lower()
        if tok:
            return values["title" if tok == "song" else tok]
        if m.group(0) == "##":
            return "" if num is None else f"{num:02d}"
        return values["track"]

    out = _TOKEN.sub(sub, tpl)
    out = re.sub(r"\(\s*\)|\[\s*\]", "", out)
    out = re.sub(r"^[\s\-_.]+|[\s\-_.]+$", "", out)
    out = re.sub(r"\s+-\s+-\s+", " - ", out)
    return sanitize(out)


def folder_name(template: str, artist: str, album: str, year: str) -> str:
    if not artist and not album:
        return ""
    return render(template or "Artist - Album", {"title": album, "artist": artist or "Unknown Artist",
                                                  "albumartist": artist, "album": album or "Unknown Album",
                                                  "date": year})
