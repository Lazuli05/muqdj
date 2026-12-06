"""Nearest-neighbour search over the embeddings, in plain numpy.

All vectors are unit length, so cosine similarity is just a dot product,
and "search" is one matrix-vector multiply. Brute force is fast enough for
libraries well past 100k tracks; swap in FAISS or sqlite-vec only if you
outgrow it.
"""

from __future__ import annotations

import numpy as np

from .db import Database


class Index:
    def __init__(self, db: Database):
        self.ids, self.vectors = db.track_embeddings()
        self.row = {int(t): i for i, t in enumerate(self.ids)}
        self.first_ids, self.first = db.edge_segments("first")
        self.last_ids, self.last = db.edge_segments("last")
        self.last_row = {int(t): i for i, t in enumerate(self.last_ids)}
        self.first_rows = np.array([self.row[int(t)] for t in self.first_ids], np.int64)

    def __len__(self):
        return len(self.ids)

    def vector(self, track_id: int) -> np.ndarray:
        return self.vectors[self.row[track_id]]

    def nearest(self, query: np.ndarray, k: int = 25, exclude: set[int] | None = None) -> list[tuple[int, float]]:
        return _top(self.ids, self.vectors @ query, k, exclude)

    def similar(self, track_id: int, k: int = 25) -> list[tuple[int, float]]:
        return self.nearest(self.vector(track_id), k, {track_id})

    def transitions(self, track_id: int, k: int = 25) -> list[tuple[int, float]]:
        """Tracks whose opening sounds most like this track's ending."""
        if track_id not in self.last_row or not len(self.first):
            return self.similar(track_id, k)
        outro = self.last[self.last_row[track_id]]
        return _top(self.first_ids, self.first @ outro, k, {track_id})

    def radio(self, seed: int, length: int = 20, mode: str = "vibe", drift: float = 0.35) -> list[tuple[int, float]]:
        """A greedy DJ chain: each next track is the best unplayed match for
        the current one, pulled gently back toward the seed so the mix
        does not wander off into a different genre."""
        chain = [(seed, 1.0)]
        played = {seed}
        anchor = self.vector(seed)
        while len(chain) < min(length, len(self.ids)):
            cur = chain[-1][0]
            if mode == "transition" and cur in self.last_row and len(self.first):
                ids, rows, scores = self.first_ids, self.first_rows, self.first @ self.last[self.last_row[cur]]
            else:
                ids, rows, scores = self.ids, slice(None), self.vectors @ self.vector(cur)
            if drift > 0:
                scores = (1 - drift) * scores + drift * (self.vectors @ anchor)[rows]
            nxt = _top(ids, scores, 1, played)
            if not nxt:
                break
            chain.append(nxt[0])
            played.add(nxt[0][0])
        return chain


def _top(ids: np.ndarray, scores: np.ndarray, k: int, exclude: set[int] | None) -> list[tuple[int, float]]:
    if not len(ids):
        return []
    want = min(len(ids), k + len(exclude or ()))
    part = np.argpartition(-scores, want - 1)[:want]
    order = part[np.argsort(-scores[part])]
    out = [(int(ids[i]), float(scores[i])) for i in order if not exclude or int(ids[i]) not in exclude]
    return out[:k]


def project_2d(vectors: np.ndarray) -> np.ndarray:
    """PCA down to two dimensions, scaled to roughly [-1, 1]."""
    if len(vectors) < 3:
        return np.zeros((len(vectors), 2), np.float32)
    centred = vectors - vectors.mean(axis=0)
    _, _, vt = np.linalg.svd(centred, full_matrices=False)
    xy = centred @ vt[:2].T
    return (xy / (np.abs(xy).max(axis=0) + 1e-9)).astype(np.float32)


def kmeans(vectors: np.ndarray, k: int, iters: int = 30, seed: int = 0) -> np.ndarray:
    """Spherical k-means: groups tracks into k "vibes" for colouring the map."""
    n = len(vectors)
    k = max(1, min(k, n))
    rng = np.random.default_rng(seed)
    centres = vectors[rng.choice(n, k, replace=False)].copy()
    labels = np.zeros(n, np.int64)
    for _ in range(iters):
        labels = np.argmax(vectors @ centres.T, axis=1)
        for j in range(k):
            members = vectors[labels == j]
            if len(members):
                c = members.sum(axis=0)
                centres[j] = c / (np.linalg.norm(c) + 1e-12)
    return labels
