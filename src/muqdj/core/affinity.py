"""Who belongs with whom, beyond raw sound.

The audio embedding alone scatters an album across the map, and the DJ only knows what
tracks sound like, not that Sade and Frank Ocean share a scene. This module adds the
context a listener hears without thinking about it:

* **context vectors** pull each track toward its album and artist centroids, so an album
  sits together on the map. A track that sounds far from the rest of its album (an
  interlude, a remix, a one-off acoustic cut) is pulled less, so it keeps its own place.
* **scene vectors** describe each track by its genre labels and file tags, blended with
  the profile of everyone credited on it, so related artists share a scene even when
  their recordings sound different.
* **era** keeps a set in its decade: Sade and Frank Ocean share "soul" and "R&B" labels
  but thirty years apart, so the jump between them costs. A track without a year
  borrows its album's or artist's.
"""

from __future__ import annotations

import re

import numpy as np

ALBUM_PULL = 0.8
ARTIST_PULL = 0.35
SCENE_SHARE = 0.15
ERA_SHARE = 0.4
ERA_SPREAD = 9.0


def _norm(x: np.ndarray) -> np.ndarray:
    return (x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-9)).astype(np.float32)


def _groups(keys) -> dict:
    out: dict = {}
    for i, k in enumerate(keys):
        if k:
            out.setdefault(k, []).append(i)
    return out


def tag_tokens(tag: str) -> list[str]:
    return [t.strip().lower() for t in re.split(r"[;/,|]", tag or "") if t.strip()]


class Affinity:
    def __init__(self, vectors: np.ndarray, albums: list[str], artists: list[frozenset[str]],
                 genres: list[list[str]], tags: list[str], years: list[int | None] | None = None):
        n = len(vectors)
        self.n = n
        if n == 0:
            self.context = np.zeros_like(vectors, dtype=np.float32)
            self.scene = np.zeros((0, 1), np.float32)
            self.year = np.zeros(0, np.float32)
            return
        v = _norm(np.asarray(vectors, np.float32))
        self.context = self._context(v, albums, artists)
        self.scene = self._scene(genres, tags, artists)
        self.year = self._years(years or [None] * n, albums, artists)

    def _years(self, years, albums, artists) -> np.ndarray:
        y = np.array([float(v) if v and 1900 < int(v) < 2100 else np.nan for v in years], np.float32)
        for groups in (_groups(albums), _groups([min(a) if a else "" for a in artists])):
            for rows in groups.values():
                known = y[rows][~np.isnan(y[rows])]
                if len(known):
                    fill = float(np.median(known))
                    for r in rows:
                        if np.isnan(y[r]):
                            y[r] = fill
        return y

    def era(self, row: int) -> np.ndarray:
        y0 = self.year[row]
        if np.isnan(y0):
            return np.full(self.n, 0.6, np.float32)
        d = (self.year - y0) / ERA_SPREAD
        return np.where(np.isnan(d), 0.6, np.exp(-0.5 * d * d)).astype(np.float32)

    def _context(self, v: np.ndarray, albums, artists) -> np.ndarray:
        n = len(v)
        album_c = np.zeros_like(v)
        pull = np.zeros(n, np.float32)
        for rows in _groups(albums).values():
            if len(rows) < 2:
                continue
            c = _norm(v[rows].mean(0))
            sims = v[rows] @ c
            med = float(np.median(sims))
            album_c[rows] = c
            pull[rows] = np.clip(1.0 - (med - sims - 0.06) / 0.14, 0.0, 1.0)
        by_artist: dict[str, list[int]] = {}
        for i, names in enumerate(artists):
            for a in names:
                by_artist.setdefault(a, []).append(i)
        centre = {a: _norm(v[rows].mean(0)) for a, rows in by_artist.items()}
        artist_c = np.zeros_like(v)
        for i, names in enumerate(artists):
            if names:
                artist_c[i] = _norm(np.mean([centre[a] for a in names], 0))
        return _norm(v + ALBUM_PULL * pull[:, None] * album_c + ARTIST_PULL * artist_c)

    def _scene(self, genres, tags, artists) -> np.ndarray:
        n = self.n
        vocab: dict[str, int] = {}
        rows_tokens = []
        for i in range(n):
            toks = [f"g:{g.lower()}" for g in (genres[i] if i < len(genres) else [])]
            toks += [f"t:{t}" for t in tag_tokens(tags[i] if i < len(tags) else "")]
            rows_tokens.append(toks)
            for t in toks:
                vocab.setdefault(t, len(vocab))
        if not vocab:
            return np.zeros((n, 1), np.float32)
        p = np.zeros((n, len(vocab)), np.float32)
        for i, toks in enumerate(rows_tokens):
            for t in toks:
                p[i, vocab[t]] = 1.0
        p *= np.log((n + 1) / (p.sum(0) + 1)).astype(np.float32)
        by_artist: dict[str, list[int]] = {}
        for i, names in enumerate(artists):
            for a in names:
                by_artist.setdefault(a, []).append(i)
        profile = {a: p[rows].mean(0) for a, rows in by_artist.items()}
        pa = np.array(p)
        for i, names in enumerate(artists):
            if names:
                pa[i] = np.mean([profile[a] for a in names], 0)
        return _norm(0.4 * _norm(p) + 0.6 * _norm(pa))

    def kinship(self, row: int) -> np.ndarray:
        """0-1-ish closeness of every track to ``row`` by album, artist, scene and era."""
        if self.n == 0:
            return np.zeros(0, np.float32)
        ctx = self.context @ self.context[row]
        scene = self.scene @ self.scene[row]
        return ((1 - SCENE_SHARE - ERA_SHARE) * ctx + SCENE_SHARE * scene + ERA_SHARE * self.era(row)).astype(np.float32)
