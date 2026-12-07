"""Comprehensive v1.0 production test suite for MuQ DJ core, CLI, and tagger safety."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

import numpy as np

from muqdj.core import audio, db as dbmod, dj as djmod, labels as labelsmod, media, search
from muqdj.core.config import LockedSettings, RuntimeSettings, artist_names
from muqdj.core.db import Database, DatabaseFormatError, TrackInfo
from muqdj.core.pipeline import EncodeJob, Progress


def _unit(seed: int, dim: int = 16) -> np.ndarray:
    v = np.random.default_rng(seed).standard_normal(dim).astype(np.float32)
    return v / np.linalg.norm(v)


class TestDatabaseProduction(unittest.TestCase):
    def test_write_track_preserves_id_playlists_and_stats(self):
        with tempfile.TemporaryDirectory() as td:
            d = Database(Path(td) / "lib.db")
            try:
                d.lock_settings(LockedSettings(storage_dtype="float32"), 16)
                p = str(Path(td) / "song.flac")
                info = TrackInfo(p, "song.flac", td, 100, 1.0, "Old Title", "Artist", "Album", "Rock", 2001, 1, 180.0)
                tid1 = d.write_track(info, _unit(1), [(0.0, 10.0, _unit(2))], 180.0)
                pid = d.create_playlist("Favorites")
                d.add_to_playlist(pid, [tid1])
                d.set_favorite(tid1, True)
                d.record_play(tid1, completed=True)

                # Re-encode the same file with updated tags/mtime
                info2 = TrackInfo(p, "song.flac", td, 120, 2.0, "New Title", "Artist", "Album", "Rock", 2001, 1, 180.0)
                tid2 = d.write_track(info2, _unit(3), [(0.0, 10.0, _unit(4))], 180.0)

                self.assertEqual(tid1, tid2, "Re-encoding must preserve stable tracks.id")
                pls = d.playlists()
                self.assertEqual(pls[0].track_ids, [tid1], "Playlist membership must survive re-encode")
                st = d.track_stats()[tid1]
                self.assertTrue(st.favorite)
                self.assertEqual(st.play_count, 1)
                self.assertEqual(d.tracks()[0].title, "New Title")
            finally:
                d.close()

    def test_refuses_non_muqdj_and_future_version_databases(self):
        with tempfile.TemporaryDirectory() as td:
            foreign = Path(td) / "other.db"
            c = sqlite3.connect(foreign)
            c.execute("CREATE TABLE notes(id INTEGER PRIMARY KEY, body TEXT)")
            c.commit()
            c.close()
            with self.assertRaises(DatabaseFormatError):
                Database(foreign)

            future = Path(td) / "future.db"
            c = sqlite3.connect(future)
            c.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            c.execute("INSERT INTO meta VALUES('format', 'muqdj.embeddings')")
            c.execute("INSERT INTO meta VALUES('format_version', '99')")
            c.commit()
            c.close()
            with self.assertRaises(DatabaseFormatError):
                Database(future)

    def test_remove_missing_protects_unmounted_roots(self):
        with tempfile.TemporaryDirectory() as td:
            mounted_root = Path(td) / "mounted"
            mounted_root.mkdir()
            gone_file = mounted_root / "deleted.mp3"
            unmounted_root = Path(td) / "unplugged_drive"

            d = Database(Path(td) / "lib.db")
            try:
                d.lock_settings(LockedSettings(storage_dtype="float32"), 16)
                d.write_track(
                    TrackInfo(str(gone_file), "deleted.mp3", str(mounted_root), 10, 1.0, "Gone", "A", "B", "", 2000, 1, 60.0),
                    _unit(1),
                    [],
                    60.0,
                )
                d.write_track(
                    TrackInfo(
                        str(unmounted_root / "safe.mp3"),
                        "safe.mp3",
                        str(unmounted_root),
                        10,
                        1.0,
                        "Safe",
                        "A",
                        "B",
                        "",
                        2000,
                        2,
                        60.0,
                    ),
                    _unit(2),
                    [],
                    60.0,
                )
                self.assertEqual(d.remove_missing(dry_run=True, skip_unmounted=True), 1)
                removed = d.remove_missing(dry_run=False, skip_unmounted=True)
                self.assertEqual(removed, 1)
                remaining = [t.title for t in d.tracks()]
                self.assertEqual(remaining, ["Safe"])
            finally:
                d.close()

    def test_relink_backup_health_and_playlist_reorder(self):
        with tempfile.TemporaryDirectory() as td:
            old_root = Path(td) / "old"
            new_root = Path(td) / "new"
            new_root.mkdir()
            d = Database(Path(td) / "lib.db")
            try:
                d.lock_settings(LockedSettings(storage_dtype="float32"), 16)
                t1 = d.write_track(
                    TrackInfo(str(old_root / "a.mp3"), "a.mp3", str(old_root), 10, 1.0, "A", "Art", "Alb", "", 2020, 1, 100.0),
                    _unit(1),
                    [],
                    100.0,
                )
                t2 = d.write_track(
                    TrackInfo(str(old_root / "b.mp3"), "b.mp3", str(old_root), 10, 1.0, "B", "Art", "Alb", "", 2020, 2, 100.0),
                    _unit(2),
                    [],
                    100.0,
                )
                self.assertEqual(d.relink_library(str(old_root), str(new_root)), 2)
                self.assertTrue(all(t.path.startswith(str(new_root)) for t in d.tracks()))

                pid = d.create_playlist("Mix")
                d.add_to_playlist(pid, [t1, t2])
                d.reorder_playlist(pid, [t2, t1])
                self.assertEqual(d.playlists()[0].track_ids, [t2, t1])

                dup = d.duplicate_playlist(pid, "Mix Copy")
                self.assertEqual(len(d.playlists()), 2)
                self.assertEqual([p for p in d.playlists() if p.id == dup][0].track_ids, [t2, t1])

                rep = d.health_check()
                self.assertTrue(rep.ok)
                self.assertEqual(rep.tracks, 2)

                bak = d.backup_to(Path(td) / "snapshot.db")
                self.assertTrue(bak.is_file())
            finally:
                d.close()

    def test_sync_genre_playlists_cleans_orphans(self):
        with tempfile.TemporaryDirectory() as td:
            d = Database(Path(td) / "lib.db")
            try:
                d.lock_settings(LockedSettings(storage_dtype="float32"), 16)
                ids = [
                    d.write_track(
                        TrackInfo(str(Path(td) / f"{i}.mp3"), f"{i}.mp3", td, 10, 1.0, f"T{i}", "A", "B", "", 2020, i, 60.0),
                        _unit(i + 1),
                        [],
                        60.0,
                    )
                    for i in range(5)
                ]
                d.sync_genre_playlists({"Metal": ids, "Jazz": []}, min_tracks=4)
                self.assertEqual([p.name for p in d.playlists()], ["Metal"])
                # Drop Metal below threshold -> must be cleaned up when no manual entries exist
                d.sync_genre_playlists({"Metal": ids[:2], "Jazz": []}, min_tracks=4)
                self.assertEqual(d.playlists(), [])
            finally:
                d.close()


class TestDJSearchLabelsMedia(unittest.TestCase):
    def test_dj_handles_empty_and_single_track_libraries_and_empty_artists(self):
        with tempfile.TemporaryDirectory() as td:
            d = Database(Path(td) / "empty.db")
            try:
                ix = search.Index(d)
                dj = djmod.DJ(ix, {})
                self.assertIsNone(dj.random_track())
                self.assertIsNone(dj.next(1, 1))
                self.assertEqual(dj.peek_next(1, 1, 3), [])

                d.lock_settings(LockedSettings(storage_dtype="float32"), 16)
                t1 = d.write_track(
                    TrackInfo(str(Path(td) / "solo.mp3"), "solo.mp3", td, 10, 1.0, "Solo", "", "Alb", "", 2020, 1, 60.0),
                    _unit(1),
                    [],
                    60.0,
                )
                ix1 = search.Index(d)
                dj1 = djmod.DJ(ix1, {t1: ""})
                self.assertEqual(dj1.random_track(), t1)
                self.assertEqual(dj1.next(t1, t1), t1)

                # Multi-track with untagged artists must not penalize ""
                t2 = d.write_track(
                    TrackInfo(str(Path(td) / "two.mp3"), "two.mp3", td, 10, 1.0, "Two", "", "Alb2", "", 2020, 2, 60.0),
                    _unit(2),
                    [],
                    60.0,
                )
                t3 = d.write_track(
                    TrackInfo(str(Path(td) / "three.mp3"), "three.mp3", td, 10, 1.0, "Three", "Daft Punk feat. Pharrell", "RAM", "", 2013, 3, 60.0),
                    _unit(3),
                    [],
                    60.0,
                )
                ix3 = search.Index(d)
                dj3 = djmod.DJ(ix3, {t1: "", t2: "", t3: "Daft Punk feat. Pharrell"}, seed=42)
                dj3.note_played(t1)
                nxt, reason = dj3.next_with_reason(t1, t1)
                self.assertIn(nxt, (t2, t3))
                self.assertIsNotNone(reason)
                self.assertEqual(reason.artist_penalty, 0.0)
                look = dj3.peek_next(t1, t1, count=2)
                self.assertEqual(len(look), 2)
                self.assertEqual(len({tid for tid, _ in look}), 2)
            finally:
                d.close()

    def test_artist_names_and_deduplicate_roots(self):
        self.assertEqual(artist_names("Daft Punk feat. Pharrell Williams & Nile Rodgers"), ["Daft Punk", "Pharrell Williams", "Nile Rodgers"])
        with tempfile.TemporaryDirectory() as td:
            parent = Path(td) / "Music"
            child = parent / "Rock"
            child.mkdir(parents=True)
            dedup = audio.deduplicate_roots([str(child), str(parent), str(parent)])
            self.assertEqual(len(dedup), 1)
            self.assertEqual(os.path.normcase(dedup[0]), os.path.normcase(str(parent)))

    def test_labels_single_track_does_not_collapse_to_index_zero(self):
        # Construct 4 orthonormal genre vectors; track matches genre #3 strongly
        lbls = np.eye(4, dtype=np.float32)
        track = np.array([[0.0, 0.0, 0.0, 1.0]], dtype=np.float32)
        assigned = labelsmod.assign(track, lbls)
        self.assertEqual(assigned[0][0], 3)

    def test_lrc_offset_bom_and_enhanced_tags(self):
        raw = "\ufeff[offset:+500]\n[00:10.00]Hello <00:10.50>world\n"
        timed, plain = media.parse_lrc(raw)
        self.assertEqual(len(timed), 1)
        self.assertAlmostEqual(timed[0][0], 10.5, places=2)
        self.assertEqual(timed[0][1], "Hello world")
        self.assertEqual(plain, [])

    def test_project_2d_deterministic_and_kmeans_empty_safe(self):
        vecs = np.stack([_unit(i, 64) for i in range(25)])
        xy1 = search.project_2d(vecs)
        xy2 = search.project_2d(vecs)
        np.testing.assert_allclose(xy1, xy2, atol=1e-5)
        self.assertEqual(xy1.shape, (25, 2))
        self.assertTrue(np.all(np.abs(xy1) <= 1.0001))
        self.assertEqual(len(search.kmeans(np.zeros((0, 16), np.float32), 4)), 0)

    def test_tagger_track_prefix_numeric_title_and_dotted_folder_free(self):
        from muqdj.tagger_app import match, names, plan

        disc1, num1, _art1, title1 = match.file_hints_full(Path("03 - 100 Years.mp3"))
        self.assertIsNone(disc1)
        self.assertEqual(num1, 3)
        self.assertEqual(title1, "100 Years")

        disc2, num2, _art2, title2 = match.file_hints_full(Path("2-05 - Digital Love.flac"))
        self.assertEqual(disc2, 2)
        self.assertEqual(num2, 5)
        self.assertEqual(title2, "Digital Love")

        with tempfile.TemporaryDirectory() as td:
            existing = Path(td) / "J. Cole - 2014 Forest Hills Drive"
            existing.mkdir()
            alt = plan._free(existing, existing.parent / "other", is_dir=True)
            self.assertEqual(alt.name, "J. Cole - 2014 Forest Hills Drive (2)")

        # Leading ellipsis title preserved
        self.assertEqual(names.render("Song", {"title": "...Baby One More Time"}), "...Baby One More Time")


if __name__ == "__main__":
    unittest.main()
