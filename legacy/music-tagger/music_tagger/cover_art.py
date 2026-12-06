from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import requests
from PIL import Image

USER_AGENT = "MusicTagger/1.0 (https://github.com/local/music-tagger)"
LOCAL_COVER_NAMES = (
    "cover.jpg", "cover.jpeg", "cover.png",
    "folder.jpg", "folder.jpeg", "folder.png",
    "front.jpg", "front.jpeg", "front.png",
    "album.jpg", "album.jpeg", "album.png",
)


@dataclass
class CoverImage:
    data: bytes
    mime: str
    width: int
    height: int
    source: str


def normalize_image(raw_bytes: bytes, source: str, max_dim: int = 1200) -> Optional[CoverImage]:
    """Validate and normalize cover art bytes to JPEG/PNG with dimensions."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.load()
            fmt = (img.format or "JPEG").upper()
            if img.width > max_dim or img.height > max_dim:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            out = io.BytesIO()
            if fmt == "PNG" and img.mode in ("RGBA", "LA", "P"):
                img.save(out, format="PNG", optimize=True)
                return CoverImage(
                    data=out.getvalue(),
                    mime="image/png",
                    width=img.width,
                    height=img.height,
                    source=source,
                )

            rgb = img.convert("RGB")
            rgb.save(out, format="JPEG", quality=92, optimize=True)
            return CoverImage(
                data=out.getvalue(),
                mime="image/jpeg",
                width=rgb.width,
                height=rgb.height,
                source=source,
            )
    except Exception:
        return None


class CoverArtFetcher:
    def __init__(self, timeout: float = 15.0) -> None:
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.timeout = timeout
        self._cache: dict[str, Optional[CoverImage]] = {}

    def _download(self, url: str, source: str) -> Optional[CoverImage]:
        try:
            resp = self.session.get(url, timeout=self.timeout, allow_redirects=True)
            if resp.status_code == 200 and resp.content:
                return normalize_image(resp.content, source=source)
        except Exception:
            pass
        return None

    def find_local_cover(self, folder: Path) -> Optional[CoverImage]:
        try:
            files_by_lower = {p.name.lower(): p for p in folder.iterdir() if p.is_file()}
        except Exception:
            return None
        for name in LOCAL_COVER_NAMES:
            p = files_by_lower.get(name)
            if p:
                try:
                    img = normalize_image(p.read_bytes(), source=f"local:{p.name}")
                    if img:
                        return img
                except Exception:
                    continue
        return None

    def fetch_cover_art(
        self,
        folder: Path,
        release_mbid: Optional[str] = None,
        release_group_mbid: Optional[str] = None,
        direct_url: Optional[str] = None,
        artist: Optional[str] = None,
        album: Optional[str] = None,
    ) -> Optional[CoverImage]:
        cache_key = release_mbid or release_group_mbid or direct_url or f"{artist}|{album}|{folder}"
        if cache_key in self._cache:
            return self._cache[cache_key]

        cover: Optional[CoverImage] = None

        # 1. Cover Art Archive by Release MBID
        if release_mbid:
            cover = self._download(
                f"https://coverartarchive.org/release/{release_mbid}/front-1200",
                source="Cover Art Archive",
            )
            if not cover:
                cover = self._download(
                    f"https://coverartarchive.org/release/{release_mbid}/front",
                    source="Cover Art Archive",
                )

        # 2. Cover Art Archive by Release Group MBID
        if not cover and release_group_mbid:
            cover = self._download(
                f"https://coverartarchive.org/release-group/{release_group_mbid}/front-1200",
                source="Cover Art Archive",
            )
            if not cover:
                cover = self._download(
                    f"https://coverartarchive.org/release-group/{release_group_mbid}/front",
                    source="Cover Art Archive",
                )

        # 3. Direct URL (e.g. from iTunes match)
        if not cover and direct_url:
            cover = self._download(direct_url, source="iTunes")

        # 4. iTunes Search API fallback by artist + album
        if not cover and album:
            term = f"{artist} {album}".strip() if artist else album
            try:
                resp = self.session.get(
                    "https://itunes.apple.com/search",
                    params={"term": term, "entity": "album", "limit": 5},
                    timeout=self.timeout,
                )
                if resp.status_code == 200:
                    results = resp.json().get("results", [])
                    for item in results:
                        art_url = item.get("artworkUrl100")
                        if art_url:
                            hi_res = art_url.replace("100x100bb", "1000x1000bb")
                            cover = self._download(hi_res, source="iTunes")
                            if cover:
                                break
            except Exception:
                pass

        # 5. Local folder image fallback (cover.jpg / folder.jpg)
        if not cover:
            cover = self.find_local_cover(folder)

        self._cache[cache_key] = cover
        return cover
