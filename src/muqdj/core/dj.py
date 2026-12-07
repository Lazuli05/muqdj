"""The DJ: picks the next track the way a person behind the decks would.

Each candidate gets a score from four things:

* **vibe**   - how close the whole track is to the one playing now (blended with rolling session momentum)
* **blend**  - how well its opening clip matches the current track's ending
* **anchor** - how close it is to the seed track that started the session,
               so a long session drifts slowly instead of wandering off
* **scene**  - artist, album and genre kinship (see affinity.py), so Sade leads to
               Frank Ocean rather than to whatever merely shares her tempo and timbre

House rules prevent repeat tracks, gently space out repeat artists (including
multi-artist credits) and albums with exponential recency decay, and steer away
from vibes the listener quickly skipped.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass

import numpy as np

from .affinity import Affinity
from .config import artist_names
from .search import Index


@dataclass
class DJSettings:
    """Five 0-1 knobs. The defaults are the hand-tuned behaviour."""

    variety: float = 0.22
    drift: float = 0.45
    seamless: float = 0.25
    artist_mix: float = 0.5
    kinship: float = 0.5

    def weights(self) -> dict[str, float]:
        anchor = 0.45 * (1 - self.drift)
        blend = 0.05 + 0.6 * self.seamless
        scene = 0.7 * self.kinship
        vibe = max(0.15, 1 - anchor - blend - scene * 0.5)
        total = vibe + blend + anchor + scene
        return {"vibe": vibe / total, "blend": blend / total, "anchor": anchor / total, "scene": scene / total}

    def top(self) -> int:
        return int(round(2 + self.variety * 18))

    def temperature(self) -> float:
        return 0.008 + self.variety * 0.06

    def same_artist(self) -> float:
        return 0.15 * self.artist_mix

    def recent_artist(self) -> float:
        return 0.14 * self.artist_mix

    def same_album(self) -> float:
        return 0.06 * self.artist_mix

    def to_dict(self) -> dict[str, float]:
        return asdict(self)

    def matches(self, other: "DJSettings") -> bool:
        return all(abs(getattr(self, k) - getattr(other, k)) < 0.02 for k in asdict(self))

    @classmethod
    def from_dict(cls, d: dict) -> "DJSettings":
        out = cls()
        for k in asdict(out):
            try:
                setattr(out, k, min(1.0, max(0.0, float(d.get(k, getattr(out, k))))))
            except (TypeError, ValueError):
                pass
        return out


DJ_PRESETS: dict[str, DJSettings] = {
    "Balanced": DJSettings(variety=0.22, drift=0.45, seamless=0.25, artist_mix=0.50, kinship=0.50),
    "Seamless Mix": DJSettings(variety=0.16, drift=0.35, seamless=0.85, artist_mix=0.60, kinship=0.35),
    "Chill Flow": DJSettings(variety=0.14, drift=0.22, seamless=0.50, artist_mix=0.55, kinship=0.55),
    "Deep Cuts": DJSettings(variety=0.68, drift=0.62, seamless=0.30, artist_mix=0.80, kinship=0.40),
    "Radio Wander": DJSettings(variety=0.45, drift=0.90, seamless=0.35, artist_mix=0.70, kinship=0.25),
}


@dataclass
class DJPickReason:
    """Explainable telemetry for why the DJ selected a track."""

    track_id: int
    vibe_pct: int
    blend_pct: int
    anchor_pct: int
    scene_pct: int
    total_score: float
    artist_penalty: float
    from_id: int | None
    seed_id: int | None
    used_blend: bool = False

    def lcd_summary(self) -> str:
        parts = [f"VIBE {self.vibe_pct}%"]
        if self.used_blend:
            parts.append(f"BLEND {self.blend_pct}%")
        if self.seed_id is not None and self.seed_id != self.from_id:
            parts.append(f"ANCHOR {self.anchor_pct}%")
        parts.append(f"SCENE {self.scene_pct}%")
        return " · ".join(parts)


class DJ:
    def __init__(
        self,
        index: Index,
        artists: dict[int, str],
        seed: int | None = None,
        settings: DJSettings | None = None,
        albums: dict[int, str] | None = None,
        affinity: Affinity | None = None,
    ):
        self.index = index
        self.affinity = affinity if affinity is not None and affinity.n == len(index.ids) else None
        self.settings = settings or DJSettings()
        self.rng = np.random.default_rng(seed)

        n = len(index.ids)
        # Keep backward-compatible lowercased primary artist array plus multi-artist sets
        self.artist = np.array([(artists.get(int(t), "") or "").strip().lower() for t in index.ids], dtype=object)
        self.artist_sets: list[frozenset[str]] = [
            frozenset(a.lower() for a in artist_names(artists.get(int(t), "") or ""))
            for t in index.ids
        ]
        # Map each artist name -> integer index array for fast vectorized penalties
        artist_to_rows: dict[str, list[int]] = {}
        for row_idx, aset in enumerate(self.artist_sets):
            for name in aset:
                artist_to_rows.setdefault(name, []).append(row_idx)
        self._artist_rows: dict[str, np.ndarray] = {
            name: np.array(rows, dtype=np.int64) for name, rows in artist_to_rows.items()
        }

        albums_map = albums or {}
        self.album = np.array([(albums_map.get(int(t), "") or "").strip().lower() for t in index.ids], dtype=object)

        self.first = np.zeros_like(index.sim_vectors)
        self.has_first = np.zeros(n, bool)
        if len(index.sim_first):
            self.first[index.first_rows] = index.sim_first
            self.has_first[index.first_rows] = True

        self.recent_artists: deque[frozenset[str]] = deque(maxlen=6)
        self.recent_albums: deque[str] = deque(maxlen=4)
        self.played: set[int] = set()
        self.play_order: deque[int] = deque(maxlen=64)
        self._momentum: np.ndarray | None = None
        self._skipped_vecs: deque[np.ndarray] = deque(maxlen=4)
        self.last_reason: DJPickReason | None = None
        self.focus = np.zeros(n, np.float32)

    def set_focus(self, bonus: dict[int, float] | None):
        """Extra score for particular tracks, e.g. artists the AI DJ named."""
        self.focus = np.zeros(len(self.index.ids), np.float32)
        for tid, b in (bonus or {}).items():
            r = self.index.row.get(int(tid))
            if r is not None:
                self.focus[r] = b

    def reset(self):
        self.recent_artists.clear()
        self.recent_albums.clear()
        self.played.clear()
        self.play_order.clear()
        self._momentum = None
        self._skipped_vecs.clear()
        self.last_reason = None

    def note_played(self, track_id: int):
        self.played.add(track_id)
        self.play_order.append(track_id)
        if track_id in self.index.row:
            r = self.index.row[track_id]
            aset = self.artist_sets[r]
            if aset:
                self.recent_artists.append(aset)
            alb = self.album[r]
            if alb:
                self.recent_albums.append(alb)
            vec = self.index.sim_vectors[r]
            if self._momentum is None:
                self._momentum = vec.copy()
            else:
                m = 0.72 * vec + 0.28 * self._momentum
                norm = float(np.linalg.norm(m))
                self._momentum = m / max(norm, 1e-12)

    def note_skipped(self, track_id: int):
        """Record an early skip so subsequent picks steer slightly away from that vibe."""
        if track_id in self.index.row:
            self._skipped_vecs.append(self.index.sim_vectors[self.index.row[track_id]].copy())

    def random_track(self, pool: set[int] | None = None) -> int | None:
        if not len(self.index.ids):
            return None
        ids = [int(t) for t in self.index.ids if pool is None or int(t) in pool]
        if not ids:
            ids = [int(t) for t in self.index.ids]
        fresh = [t for t in ids if t not in self.played]
        candidates = fresh or ids
        return int(self.rng.choice(candidates))

    def _score_components(self, current: int, seed: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, bool]:
        ix = self.index
        v = ix.sim_vectors
        cur_row = ix.row[current]
        cur_vec = v[cur_row]

        # Blend current track vector slightly with rolling session momentum (when available)
        if self._momentum is not None and len(self.play_order) >= 2:
            eff_cur = 0.80 * cur_vec + 0.20 * self._momentum
            eff_cur = eff_cur / max(float(np.linalg.norm(eff_cur)), 1e-12)
            vibe = v @ eff_cur
        else:
            vibe = v @ cur_vec

        used_blend = current in ix.last_row and bool(self.has_first.any())
        if used_blend:
            blend = np.where(self.has_first, self.first @ ix.sim_last[ix.last_row[current]], vibe)
        else:
            blend = vibe

        anchor = v @ v[ix.row[seed]] if seed in ix.row else vibe
        if self.affinity is not None:
            scene = self.affinity.kinship(cur_row)
            if seed in ix.row and seed != current:
                scene = 0.6 * scene + 0.4 * self.affinity.kinship(ix.row[seed])
            own = np.zeros(len(ix.ids), dtype=bool)
            for name in self.artist_sets[cur_row]:
                rows = self._artist_rows.get(name)
                if rows is not None:
                    own[rows] = True
            if own.any() and not own.all():
                scene = np.where(own, float(np.percentile(scene[~own], 50)), scene)
        else:
            scene = vibe
        w = self.settings.weights()
        base = w["vibe"] * vibe + w["blend"] * blend + w["anchor"] * anchor + w["scene"] * scene

        penalty = np.zeros(len(ix.ids), dtype=np.float32)

        # Same-artist penalty (multi-artist aware, never penalizes untagged "" tracks)
        cur_artists = self.artist_sets[cur_row]
        same_pen = self.settings.same_artist()
        if cur_artists and same_pen > 0:
            hit = np.zeros(len(ix.ids), dtype=bool)
            for name in cur_artists:
                rows = self._artist_rows.get(name)
                if rows is not None:
                    hit[rows] = True
            penalty += same_pen * hit

        # Exponentially decaying recent-artist penalty (skipping duplicates already covered by current)
        rec_pen = self.settings.recent_artist()
        if rec_pen > 0 and self.recent_artists:
            recent_list = list(self.recent_artists)
            # If current was just appended via note_played(current), don't double-penalize it
            if recent_list and recent_list[-1] == cur_artists:
                recent_list = recent_list[:-1]
            for age, aset in enumerate(reversed(recent_list)):
                decay = 0.72 ** age
                hit = np.zeros(len(ix.ids), dtype=bool)
                for name in aset:
                    if name in cur_artists:
                        continue
                    rows = self._artist_rows.get(name)
                    if rows is not None:
                        hit[rows] = True
                penalty += (rec_pen * decay) * hit

        # Gentle album anti-repetition
        alb_pen = self.settings.same_album()
        cur_album = self.album[cur_row]
        if alb_pen > 0 and cur_album:
            penalty += alb_pen * (self.album == cur_album)

        # Skip repulsion: gently push away from tracks too similar to recently skipped picks
        if self._skipped_vecs:
            for age, svec in enumerate(reversed(self._skipped_vecs)):
                sim = np.maximum(0.0, v @ svec - 0.55)
                penalty += (0.28 * (0.65 ** age)) * sim

        total = base + self.focus - penalty
        return total, vibe, blend, anchor, scene, penalty, used_blend

    def scores(self, current: int, seed: int) -> np.ndarray:
        if not len(self.index.ids) or current not in self.index.row:
            return np.zeros(len(self.index.ids), dtype=np.float32)
        total, *_ = self._score_components(current, seed)
        return total

    def _blocked_mask(self, current: int, pool: set[int] | None, extra_exclude: set[int] | None = None) -> np.ndarray:
        ix = self.index
        excl = set(self.played)
        excl.add(current)
        if extra_exclude:
            excl.update(extra_exclude)
        blocked = np.array([int(t) in excl for t in ix.ids], dtype=bool)
        if pool is not None:
            in_pool = np.array([int(t) in pool for t in ix.ids], dtype=bool)
            if in_pool.any():
                blocked = blocked | (~in_pool)
        return blocked

    def _make_reason(
        self,
        row_idx: int,
        vibe: np.ndarray,
        blend: np.ndarray,
        anchor: np.ndarray,
        scene: np.ndarray,
        total: np.ndarray,
        penalty: np.ndarray,
        current: int,
        seed: int,
        used_blend: bool,
    ) -> DJPickReason:
        def _pct(val: float) -> int:
            # Cosine similarity for music typically spans [0.15, 0.95]
            return int(round(np.clip(float(val), 0.0, 1.0) * 100))

        return DJPickReason(
            track_id=int(self.index.ids[row_idx]),
            vibe_pct=_pct(vibe[row_idx]),
            blend_pct=_pct(blend[row_idx]),
            anchor_pct=_pct(anchor[row_idx]),
            scene_pct=_pct(scene[row_idx]),
            total_score=float(total[row_idx]),
            artist_penalty=float(penalty[row_idx]),
            from_id=current,
            seed_id=seed,
            used_blend=used_blend and bool(self.has_first[row_idx]),
        )

    def next_with_reason(
        self,
        current: int,
        seed: int,
        pool: set[int] | None = None,
        exclude: set[int] | None = None,
    ) -> tuple[int | None, DJPickReason | None]:
        ix = self.index
        n = len(ix.ids)
        if n == 0:
            self.last_reason = None
            return None, None
        if current not in ix.row:
            pick = self.random_track(pool=pool)
            self.last_reason = None
            return pick, None
        if n == 1:
            self.last_reason = None
            return int(ix.ids[0]), None

        total, vibe, blend, anchor, scene, penalty, used_blend = self._score_components(current, seed)
        blocked = self._blocked_mask(current, pool, exclude)
        if blocked.all():
            # Wrap-around: keep the most recently played few tracks blocked so we don't bounce back immediately
            keep_recent = min(max(1, n // 4), 12)
            recent_keep = set(list(self.play_order)[-keep_recent:])
            self.played = set(recent_keep)
            blocked = self._blocked_mask(current, pool, exclude)
            if blocked.all():
                self.played.clear()
                blocked = ix.ids == current
                if pool is not None:
                    in_pool = np.array([int(t) in pool for t in ix.ids], dtype=bool)
                    if in_pool.sum() > 1:
                        blocked = blocked | (~in_pool)
                if blocked.all():
                    return int(ix.ids[ix.row[current]]), None

        s = np.where(blocked | (~np.isfinite(total)), -np.inf, total)
        avail = int(np.isfinite(s).sum())
        if avail <= 0:
            pick = self.random_track(pool=pool)
            self.last_reason = None
            return pick, None

        k = max(1, min(self.settings.top(), avail))
        if k < len(s):
            top = np.argpartition(-s, k - 1)[:k]
        else:
            top = np.where(np.isfinite(s))[0]
        top_scores = s[top]
        temp = max(1e-4, self.settings.temperature())
        logits = (top_scores - float(top_scores.max())) / temp
        p = np.exp(np.clip(logits, -60.0, 0.0))
        p_sum = float(p.sum())
        if not np.isfinite(p_sum) or p_sum <= 0:
            chosen_row = int(top[int(np.argmax(top_scores))])
        else:
            chosen_row = int(self.rng.choice(top, p=p / p_sum))

        reason = self._make_reason(chosen_row, vibe, blend, anchor, scene, total, penalty, current, seed, used_blend)
        self.last_reason = reason
        return int(ix.ids[chosen_row]), reason

    def next(self, current: int, seed: int, pool: set[int] | None = None) -> int | None:
        tid, _ = self.next_with_reason(current, seed, pool=pool)
        return tid

    def peek_next(
        self,
        current: int,
        seed: int,
        count: int = 3,
        pool: set[int] | None = None,
        exclude: set[int] | None = None,
    ) -> list[tuple[int, DJPickReason]]:
        """Non-mutating lookahead of the next ``count`` DJ picks with reasons."""
        ix = self.index
        if len(ix.ids) < 2 or current not in ix.row or count <= 0:
            return []
        out: list[tuple[int, DJPickReason]] = []
        temp_excl = set(exclude or ())
        cur = current
        # Save state that next_with_reason might touch
        saved_played = set(self.played)
        saved_reason = self.last_reason
        try:
            for _ in range(count):
                tid, reason = self.next_with_reason(cur, seed, pool=pool, exclude=temp_excl)
                if tid is None or reason is None or tid in temp_excl:
                    break
                out.append((tid, reason))
                temp_excl.add(tid)
                cur = tid
        finally:
            self.played = saved_played
            self.last_reason = saved_reason
        return out
