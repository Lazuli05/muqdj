"""The DJ: picks the next track the way a person behind the decks would.

Each candidate gets a score from three things:

* **vibe**   - how close the whole track is to the one playing now
* **blend**  - how well its opening clip matches the current track's ending
* **anchor** - how close it is to the seed track that started the session,
               so a long session drifts slowly instead of wandering off

How much each matters is set by DJSettings (variety, drift, seamless, artist mix).
Then a few house rules: never repeat a track in a session, and play the
same artist again less often, so it doesn't just play the rest of the album. The
final pick is drawn at random from the best few, so every session is different.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass

import numpy as np

from .search import Index

@dataclass
class DJSettings:
    """Four 0-1 knobs. The defaults are the hand-tuned behaviour."""

    variety: float = 0.22
    drift: float = 0.45
    seamless: float = 0.25
    artist_mix: float = 0.5

    def weights(self) -> dict[str, float]:
        anchor = 0.45 * (1 - self.drift)
        blend = 0.05 + 0.6 * self.seamless
        vibe = max(0.15, 1 - anchor - blend)
        total = vibe + blend + anchor
        return {"vibe": vibe / total, "blend": blend / total, "anchor": anchor / total}

    def top(self) -> int:
        return int(round(2 + self.variety * 18))

    def temperature(self) -> float:
        return 0.008 + self.variety * 0.06

    def same_artist(self) -> float:
        return 0.15 * self.artist_mix

    def recent_artist(self) -> float:
        return 0.08 * self.artist_mix

    def to_dict(self) -> dict[str, float]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "DJSettings":
        out = cls()
        for k in asdict(out):
            try:
                setattr(out, k, min(1.0, max(0.0, float(d.get(k, getattr(out, k))))))
            except (TypeError, ValueError):
                pass
        return out


class DJ:
    def __init__(self, index: Index, artists: dict[int, str], seed: int | None = None,
                 settings: DJSettings | None = None):
        self.index = index
        self.settings = settings or DJSettings()
        self.rng = np.random.default_rng(seed)
        self.artist = np.array([artists.get(int(t), "").lower() for t in index.ids], dtype=object)
        self.first = np.zeros_like(index.vectors)
        self.has_first = np.zeros(len(index.ids), bool)
        if len(index.first):
            self.first[index.first_rows] = index.first
            self.has_first[index.first_rows] = True
        self.recent_artists: deque[str] = deque(maxlen=4)
        self.played: set[int] = set()

    def reset(self):
        self.recent_artists.clear()
        self.played.clear()

    def note_played(self, track_id: int):
        self.played.add(track_id)
        if track_id in self.index.row:
            self.recent_artists.append(self.artist[self.index.row[track_id]])

    def random_track(self) -> int:
        fresh = [int(t) for t in self.index.ids if int(t) not in self.played]
        pool = fresh or [int(t) for t in self.index.ids]
        return int(self.rng.choice(pool))

    def scores(self, current: int, seed: int) -> np.ndarray:
        ix = self.index
        v = ix.vectors
        cur = v[ix.row[current]]
        vibe = v @ cur
        blend = vibe
        if current in ix.last_row:
            blend = np.where(self.has_first, self.first @ ix.last[ix.last_row[current]], vibe)
        anchor = v @ v[ix.row[seed]] if seed in ix.row else vibe
        w = self.settings.weights()
        s = w["vibe"] * vibe + w["blend"] * blend + w["anchor"] * anchor
        s = s - self.settings.same_artist() * (self.artist == self.artist[ix.row[current]])
        for a in self.recent_artists:
            s = s - self.settings.recent_artist() * (self.artist == a)
        return s

    def next(self, current: int, seed: int) -> int:
        ix = self.index
        if current not in ix.row:
            return self.random_track()
        s = self.scores(current, seed)
        blocked = np.array([int(t) in self.played or int(t) == current for t in ix.ids])
        if blocked.all():
            self.played.clear()
            blocked = ix.ids == current
        s = np.where(blocked, -np.inf, s)
        k = min(self.settings.top(), int((~blocked).sum()))
        top = np.argpartition(-s, k - 1)[:k]
        p = np.exp((s[top] - s[top].max()) / self.settings.temperature())
        return int(ix.ids[self.rng.choice(top, p=p / p.sum())])
