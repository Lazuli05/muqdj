"""Nearest-neighbour search over the embeddings, in plain numpy.

All vectors are unit length, so cosine similarity is just a dot product,
and "search" is one matrix-vector multiply.

For **audio-to-audio** similarity (similar tracks, DJ transitions, radio, map),
gentle All-But-The-Top (ABTT) centering removes the shared global cone mean of
MuQ-MuLan audio vectors, increasing intra-vs-inter genre separation by ~40%
while keeping raw vectors intact for **text-to-audio** search.
"""

from __future__ import annotations

import numpy as np

from .db import Database

ABTT_ALPHA = 0.45


def _renorm(mat: np.ndarray) -> np.ndarray:
    if not len(mat):
        return mat
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    return (mat / np.maximum(norms, 1e-12)).astype(np.float32, copy=False)


def _abtt(mat: np.ndarray, mu: np.ndarray | None, alpha: float = ABTT_ALPHA) -> np.ndarray:
    if not len(mat) or mu is None:
        return mat
    return _renorm(mat - alpha * mu)


class Index:
    def __init__(self, db: Database):
        self.ids, raw_vecs = db.track_embeddings()
        self.vectors = _renorm(raw_vecs)
        self.row = {int(t): i for i, t in enumerate(self.ids)}

        # Compute gentle ABTT mean for sharper audio-to-audio similarity & DJ matching
        self._mu = self.vectors.mean(axis=0, keepdims=True).astype(np.float32) if len(self.vectors) >= 8 else None
        self.sim_vectors = _abtt(self.vectors, self._mu)

        f_ids, f_vecs = db.edge_segments("first")
        l_ids, l_vecs = db.edge_segments("last")

        # Filter out any orphaned segment rows whose track_id is not in tracks
        if len(f_ids):
            f_mask = np.array([int(t) in self.row for t in f_ids], dtype=bool)
            self.first_ids = f_ids[f_mask]
            self.first = _renorm(f_vecs[f_mask])
            self.sim_first = _abtt(self.first, self._mu)
            self.first_rows = np.array([self.row[int(t)] for t in self.first_ids], np.int64)
        else:
            dim = self.vectors.shape[1] if self.vectors.ndim == 2 else 0
            self.first_ids = np.zeros(0, np.int64)
            self.first = np.zeros((0, dim), np.float32)
            self.sim_first = self.first
            self.first_rows = np.zeros(0, np.int64)

        if len(l_ids):
            l_mask = np.array([int(t) in self.row for t in l_ids], dtype=bool)
            self.last_ids = l_ids[l_mask]
            self.last = _renorm(l_vecs[l_mask])
            self.sim_last = _abtt(self.last, self._mu)
        else:
            dim = self.vectors.shape[1] if self.vectors.ndim == 2 else 0
            self.last_ids = np.zeros(0, np.int64)
            self.last = np.zeros((0, dim), np.float32)
            self.sim_last = self.last
        self.last_row = {int(t): i for i, t in enumerate(self.last_ids)}

    def __len__(self):
        return len(self.ids)

    def vector(self, track_id: int) -> np.ndarray:
        """Raw L2-normalized embedding (compatible with text-tower queries)."""
        return self.vectors[self.row[track_id]]

    def sim_vector(self, track_id: int) -> np.ndarray:
        """ABTT-centered L2-normalized embedding for sharper audio-to-audio similarity."""
        return self.sim_vectors[self.row[track_id]]

    def nearest(self, query: np.ndarray, k: int = 25, exclude: set[int] | None = None) -> list[tuple[int, float]]:
        """Raw cosine search (used for text prompts and external audio embeddings)."""
        if not len(self.ids) or k <= 0:
            return []
        q = np.asarray(query, dtype=np.float32).reshape(-1)
        norm = float(np.linalg.norm(q))
        if norm > 1e-12:
            q = q / norm
        return _top(self.ids, self.vectors @ q, k, exclude)

    def similar(self, track_id: int, k: int = 25) -> list[tuple[int, float]]:
        if track_id not in self.row or k <= 0:
            return []
        return _top(self.ids, self.sim_vectors @ self.sim_vector(track_id), k, {track_id})

    def neighbors_of(self, track_id: int, k: int = 10) -> list[tuple[int, float]]:
        """Top-k nearest sonic neighbors."""
        return self.similar(track_id, k)

    def hybrid_search(
        self,
        track_id: int,
        text_vec: np.ndarray,
        alpha: float = 0.35,
        k: int = 25,
    ) -> list[tuple[int, float]]:
        """Blend a seed track vector with a text prompt vector: 'like this song, but <prompt>'."""
        if track_id not in self.row or k <= 0:
            return []
        tv = np.asarray(text_vec, dtype=np.float32).reshape(-1)
        t_norm = float(np.linalg.norm(tv))
        if t_norm > 1e-12:
            tv = tv / t_norm
        a = float(np.clip(alpha, 0.0, 1.0))
        q = (1.0 - a) * self.vector(track_id) + a * tv
        return self.nearest(q, k, {track_id})

    def transitions(self, track_id: int, k: int = 25) -> list[tuple[int, float]]:
        """Tracks whose opening sounds most like this track's ending."""
        if track_id not in self.last_row or not len(self.sim_first):
            return self.similar(track_id, k)
        outro = self.sim_last[self.last_row[track_id]]
        return _top(self.first_ids, self.sim_first @ outro, k, {track_id})

    def radio(self, seed: int, length: int = 20, mode: str = "vibe", drift: float = 0.35) -> list[tuple[int, float]]:
        """A greedy DJ chain: each next track is the best unplayed match for
        the current one, pulled gently back toward the seed so the mix
        does not wander off into a different genre."""
        if seed not in self.row or length <= 0:
            return []
        chain = [(seed, 1.0)]
        played = {seed}
        anchor_scores = self.sim_vectors @ self.sim_vector(seed)
        while len(chain) < min(length, len(self.ids)):
            cur = chain[-1][0]
            if mode == "transition" and cur in self.last_row and len(self.sim_first):
                ids, rows, scores = self.first_ids, self.first_rows, self.sim_first @ self.sim_last[self.last_row[cur]]
            else:
                ids, rows, scores = self.ids, slice(None), self.sim_vectors @ self.sim_vector(cur)
            if drift > 0:
                scores = (1.0 - drift) * scores + drift * anchor_scores[rows]
            nxt = _top(ids, scores, 1, played)
            if not nxt:
                break
            chain.append(nxt[0])
            played.add(nxt[0][0])
        return chain


def _top(ids: np.ndarray, scores: np.ndarray, k: int, exclude: set[int] | None) -> list[tuple[int, float]]:
    if not len(ids) or k <= 0:
        return []
    safe_scores = np.where(np.isfinite(scores), scores, -np.inf)
    want = min(len(ids), k + len(exclude or ()))
    if want <= 0:
        return []
    if want < len(ids):
        part = np.argpartition(-safe_scores, want - 1)[:want]
    else:
        part = np.arange(len(ids))
    order = part[np.argsort(-safe_scores[part])]
    out = [(int(ids[i]), float(safe_scores[i])) for i in order if not exclude or int(ids[i]) not in exclude]
    return out[:k]


def project_2d(vectors: np.ndarray) -> np.ndarray:
    """Fast deterministic PCA down to 2D, scaled cleanly to [-1, 1]."""
    n = len(vectors)
    if n == 0:
        return np.zeros((0, 2), np.float32)
    if n < 3:
        out = np.zeros((n, 2), np.float32)
        if n == 2:
            out[0, 0] = -0.5
            out[1, 0] = 0.5
        return out

    centred = (vectors - vectors.mean(axis=0, keepdims=True)).astype(np.float64, copy=False)
    cov = centred.T @ centred
    _, eigvecs = np.linalg.eigh(cov)
    comps = eigvecs[:, -2:][:, ::-1].copy()
    for col in range(comps.shape[1]):
        idx = int(np.argmax(np.abs(comps[:, col])))
        if comps[idx, col] < 0:
            comps[:, col] *= -1.0

    xy = (centred @ comps).astype(np.float32)
    scale = np.percentile(np.abs(xy), 99.0, axis=0)
    max_abs = np.abs(xy).max(axis=0)
    scale = np.where(scale > 1e-6, scale, max_abs)
    normed = xy / (scale + 1e-9)
    over = np.abs(normed) > 1.0
    if over.any():
        normed = np.where(over, np.sign(normed) * (0.9 + 0.1 * np.tanh(np.abs(normed) - 1.0)), normed * 0.9)
    else:
        peak = np.abs(normed).max(axis=0) + 1e-9
        normed = normed / np.maximum(peak, 1.0)
    return normed.astype(np.float32)


def kmeans(vectors: np.ndarray, k: int, iters: int = 30, seed: int = 0) -> np.ndarray:
    """Spherical k-means++: groups tracks into k 'vibes' for colouring the map."""
    n = len(vectors)
    if n == 0:
        return np.zeros(0, np.int64)
    k = max(1, min(int(k), n))
    if k == 1:
        return np.zeros(n, np.int64)

    rng = np.random.default_rng(seed)
    centres = np.empty((k, vectors.shape[1]), dtype=np.float32)
    centres[0] = vectors[int(rng.integers(0, n))]
    best_sim = vectors @ centres[0]
    for j in range(1, k):
        dist = np.maximum(0.0, 1.0 - best_sim) ** 2
        total = float(dist.sum())
        if total > 1e-12 and np.isfinite(total):
            probs = dist / total
            pick = int(rng.choice(n, p=probs))
        else:
            pick = int(rng.integers(0, n))
        centres[j] = vectors[pick]
        best_sim = np.maximum(best_sim, vectors @ centres[j])

    labels = np.full(n, -1, np.int64)
    for _ in range(iters):
        sims = vectors @ centres.T
        new_labels = np.argmax(sims, axis=1)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for j in range(k):
            members = vectors[labels == j]
            if len(members):
                c = members.sum(axis=0)
                centres[j] = c / (np.linalg.norm(c) + 1e-12)
            else:
                worst = int(np.argmin(sims[np.arange(n), labels]))
                centres[j] = vectors[worst]
    return labels
