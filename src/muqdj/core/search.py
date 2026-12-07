"""Nearest-neighbour search over the embeddings, in plain numpy.

All vectors are unit length, so cosine similarity is just a dot product,
and "search" is one matrix-vector multiply. Brute force is fast enough for
libraries well past 100k tracks; swap in FAISS or sqlite-vec only if you
outgrow it.
"""

from __future__ import annotations

import numpy as np

from .db import Database


def _renorm(mat: np.ndarray) -> np.ndarray:
    if not len(mat):
        return mat
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    return (mat / np.maximum(norms, 1e-12)).astype(np.float32, copy=False)


class Index:
    def __init__(self, db: Database):
        self.ids, raw_vecs = db.track_embeddings()
        self.vectors = _renorm(raw_vecs)
        self.row = {int(t): i for i, t in enumerate(self.ids)}

        f_ids, f_vecs = db.edge_segments("first")
        l_ids, l_vecs = db.edge_segments("last")

        # Filter out any orphaned segment rows whose track_id is not in tracks
        if len(f_ids):
            f_mask = np.array([int(t) in self.row for t in f_ids], dtype=bool)
            self.first_ids = f_ids[f_mask]
            self.first = _renorm(f_vecs[f_mask])
            self.first_rows = np.array([self.row[int(t)] for t in self.first_ids], np.int64)
        else:
            self.first_ids = np.zeros(0, np.int64)
            self.first = np.zeros((0, self.vectors.shape[1] if self.vectors.ndim == 2 else 0), np.float32)
            self.first_rows = np.zeros(0, np.int64)

        if len(l_ids):
            l_mask = np.array([int(t) in self.row for t in l_ids], dtype=bool)
            self.last_ids = l_ids[l_mask]
            self.last = _renorm(l_vecs[l_mask])
        else:
            self.last_ids = np.zeros(0, np.int64)
            self.last = np.zeros((0, self.vectors.shape[1] if self.vectors.ndim == 2 else 0), np.float32)
        self.last_row = {int(t): i for i, t in enumerate(self.last_ids)}

    def __len__(self):
        return len(self.ids)

    def vector(self, track_id: int) -> np.ndarray:
        return self.vectors[self.row[track_id]]

    def nearest(self, query: np.ndarray, k: int = 25, exclude: set[int] | None = None) -> list[tuple[int, float]]:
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
        return self.nearest(self.vector(track_id), k, {track_id})

    def neighbors_of(self, track_id: int, k: int = 10) -> list[tuple[int, float]]:
        """Alias for top-k nearest sonic neighbors (used by Map filaments & Similar panel)."""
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
        if track_id not in self.last_row or not len(self.first):
            return self.similar(track_id, k)
        outro = self.last[self.last_row[track_id]]
        return _top(self.first_ids, self.first @ outro, k, {track_id})

    def radio(self, seed: int, length: int = 20, mode: str = "vibe", drift: float = 0.35) -> list[tuple[int, float]]:
        """A greedy DJ chain: each next track is the best unplayed match for
        the current one, pulled gently back toward the seed so the mix
        does not wander off into a different genre."""
        if seed not in self.row or length <= 0:
            return []
        chain = [(seed, 1.0)]
        played = {seed}
        anchor_scores = self.vectors @ self.vector(seed)
        while len(chain) < min(length, len(self.ids)):
            cur = chain[-1][0]
            if mode == "transition" and cur in self.last_row and len(self.first):
                ids, rows, scores = self.first_ids, self.first_rows, self.first @ self.last[self.last_row[cur]]
            else:
                ids, rows, scores = self.ids, slice(None), self.vectors @ self.vector(cur)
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
    """Fast deterministic PCA down to 2D, scaled cleanly to [-1, 1].

    Uses eigendecomposition of the [D, D] covariance matrix (512×512) rather
    than full [N, D] SVD, running ~100× faster on large libraries, with
    canonical eigenvector signs and 99th-percentile soft outlier scaling.
    """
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
    eigvals, eigvecs = np.linalg.eigh(cov)
    # Top 2 principal components (largest eigenvalues are at the end of eigh output)
    comps = eigvecs[:, -2:][:, ::-1].copy()
    # Deterministic sign canonicalization so map never flips arbitrarily across reloads
    for col in range(comps.shape[1]):
        idx = int(np.argmax(np.abs(comps[:, col])))
        if comps[idx, col] < 0:
            comps[:, col] *= -1.0

    xy = (centred @ comps).astype(np.float32)
    # Use 99th-percentile scale with gentle tanh compression beyond 1.0 so one outlier doesn't squash the map
    scale = np.percentile(np.abs(xy), 99.0, axis=0)
    max_abs = np.abs(xy).max(axis=0)
    scale = np.where(scale > 1e-6, scale, max_abs)
    normed = xy / (scale + 1e-9)
    # Keep values inside [-1, 1] smoothly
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
    # k-means++ initialization using cosine distance (1 - dot)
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
                # Re-seed empty cluster to the track worst represented by current centres
                worst = int(np.argmin(sims[np.arange(n), labels]))
                centres[j] = vectors[worst]
    return labels
