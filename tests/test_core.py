import os
import sqlite3
import tempfile
import unittest

import numpy as np

from muqdj.core.audio import clip_starts
from muqdj.core.config import LockedSettings
from muqdj.core.db import Database, SettingsMismatch, TrackInfo
from muqdj.core.search import Index, kmeans, project_2d


def unit(v):
    return v / np.linalg.norm(v)


def info(i: int) -> TrackInfo:
    return TrackInfo(f"/music/{i}.flac", f"{i}.flac", "/music", 100 + i, 1.0, f"Track {i}", "Artist", "Album",
                     "Genre", 2001, i, 200.0)


class ClipStarts(unittest.TestCase):
    def test_covers_whole_track_without_gaps(self):
        n, clip = 24000 * 95, 24000 * 10
        starts = clip_starts(n, clip, 0)
        self.assertEqual(starts[0], 0)
        self.assertEqual(starts[-1] + clip, n)
        self.assertTrue(all(b - a <= clip for a, b in zip(starts, starts[1:])))

    def test_max_clips_thins_evenly(self):
        starts = clip_starts(24000 * 300, 24000 * 10, 5)
        self.assertEqual(len(starts), 5)
        self.assertEqual(starts[0], 0)


class DatabaseAndSearch(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "t.db")
        self.db = Database(self.path)
        self.db.lock_settings(LockedSettings(), 4)
        rng = np.random.default_rng(1)
        self.vecs = [unit(rng.normal(size=4)).astype(np.float32) for _ in range(6)]
        for i, v in enumerate(self.vecs):
            segs = [(0.0, 10.0, v), (10.0, 20.0, unit(v + 0.1))]
            self.db.write_track(info(i), v, segs, 20.0)

    def tearDown(self):
        self.db.close()
        self.dir.cleanup()

    def test_vectors_round_trip_through_plain_sqlite(self):
        conn = sqlite3.connect(self.path)
        raw = conn.execute("SELECT embedding FROM tracks ORDER BY id").fetchall()
        conn.close()
        back = np.stack([np.frombuffer(r[0], "<f2") for r in raw]).astype(np.float32)
        self.assertTrue(np.allclose(back, np.stack(self.vecs), atol=1e-3))

    def test_nearest_neighbour_of_a_track_vector_is_itself(self):
        idx = Index(self.db)
        for tid in idx.ids:
            self.assertEqual(idx.nearest(idx.vector(int(tid)), 1)[0][0], int(tid))
        self.assertNotIn(int(idx.ids[0]), [t for t, _ in idx.similar(int(idx.ids[0]))])

    def test_radio_never_repeats(self):
        idx = Index(self.db)
        chain = [t for t, _ in idx.radio(int(idx.ids[0]), 6, "transition")]
        self.assertEqual(len(chain), len(set(chain)))
        self.assertEqual(len(chain), 6)

    def test_rewrite_replaces_track_and_segments(self):
        self.db.write_track(info(0), self.vecs[1], [(0.0, 10.0, self.vecs[1])], 10.0)
        self.assertEqual(self.db.stats()["tracks"], 6)
        self.assertEqual(self.db.stats()["segments"], 11)

    def test_other_settings_are_refused(self):
        with self.assertRaises(SettingsMismatch):
            self.db.lock_settings(LockedSettings(clip_seconds=5.0), 4)

    def test_map_helpers_shapes(self):
        idx = Index(self.db)
        self.assertEqual(project_2d(idx.vectors).shape, (6, 2))
        self.assertEqual(len(kmeans(idx.vectors, 3)), 6)


if __name__ == "__main__":
    unittest.main()
