import os
import tempfile
import unittest
from pathlib import Path

import av
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mutagen.flac import FLAC, Picture  # noqa: E402
from mutagen.id3 import COMM, ID3  # noqa: E402

from muqdj.tagger_app import journal, match, names, plan, tags  # noqa: E402

CODECS = {".mp3": ("libmp3lame", "s16p"), ".flac": ("flac", "s16"), ".m4a": ("aac", "fltp")}


def make_audio(path: Path, seconds: float = 2.0):
    codec, fmt = CODECS[path.suffix]
    sr = 44100
    with av.open(str(path), "w") as out:
        st = out.add_stream(codec, rate=sr, layout="mono")
        n = int(sr * seconds)
        tone = (np.sin(np.arange(n) * 2 * np.pi * 440 / sr) * 8000)
        arr = tone.astype(np.float32 if fmt == "fltp" else np.int16).reshape(1, -1)
        if fmt == "fltp":
            arr = arr / 32768
        step = 1024
        for i in range(0, n, step):
            frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(arr[:, i:i + step]), format=fmt, layout="mono")
            frame.sample_rate = sr
            for pkt in st.encode(frame):
                out.mux(pkt)
        for pkt in st.encode(None):
            out.mux(pkt)


class TempDir(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()


class TagRoundTrip(TempDir):
    def test_writes_only_changed_fields_and_keeps_everything_else(self):
        for ext in (".mp3", ".flac", ".m4a"):
            with self.subTest(ext=ext):
                p = self.dir / f"song{ext}"
                make_audio(p)
                tags.write(p, {"title": "Old", "artist": "Someone", "album": "Keep Me", "date": "2004-05-06",
                               "track": "3", "tracktotal": "12"},
                           {"title", "artist", "album", "date", "track", "tracktotal"})
                if ext == ".mp3":
                    id3 = ID3(p)
                    id3.add(COMM(encoding=3, lang="eng", desc="", text=["my note"]))
                    id3.save(v2_version=4)
                if ext == ".flac":
                    f = FLAC(p)
                    back = Picture()
                    back.type, back.mime, back.data = 4, "image/jpeg", b"backcover"
                    f.add_picture(back)
                    f.save()
                before = tags.read(p).tags
                final = {**before, "title": "New Title", "genre": "Shoegaze", "album": ""}
                tags.write(p, final, {"title", "genre", "album"}, cover=(b"\xff\xd8front", "image/jpeg"))
                after = tags.read(p)
                self.assertEqual(after.tags["title"], "New Title")
                self.assertEqual(after.tags["genre"], "Shoegaze")
                self.assertEqual(after.tags["album"], "")
                self.assertEqual(after.tags["artist"], "Someone")
                self.assertEqual(after.tags["date"][:4], "2004")
                self.assertEqual((after.tags["track"], after.tags["tracktotal"]), ("3", "12"))
                self.assertTrue(after.has_cover)
                if ext == ".mp3":
                    id3 = ID3(p)
                    self.assertEqual(id3.version[:2], (2, 4))
                    self.assertEqual(str(id3.getall("COMM")[0]), "my note")
                if ext == ".flac":
                    self.assertEqual(sorted(pic.type for pic in FLAC(p).pictures), [3, 4])

    def test_lyrics_embed_is_readable_as_synced(self):
        p = self.dir / "song.mp3"
        make_audio(p)
        lrc = "[00:01.00]hello\n[00:02.50]world\n"
        tags.write(p, tags.read(p).tags, set(), lyrics=lrc)
        self.assertTrue(tags.is_synced(tags.read(p).lyrics))


class ApplyAndUndo(TempDir):
    def test_apply_writes_previewed_changes_and_undo_restores_everything(self):
        album = self.dir / "Some Folder"
        album.mkdir()
        a, b = album / "track one.flac", album / "02 x.mp3"
        make_audio(a)
        make_audio(b)
        tags.write(b, {"title": "Kept", "artist": "Band"}, {"title", "artist"})
        (album / "02 x.lrc").write_text("plain words\n", encoding="utf-8")
        original = {p.name: p.read_bytes() for p in album.iterdir()}

        opts = plan.Options(rename_files=True, rename_folder=True)
        fp = plan.FolderPlan(album)
        for f, found in ((a, {"title": "Opener", "artist": "Band", "album": "Record", "track": "1"}),
                         (b, {"title": "Second", "artist": "Band", "album": "Record", "track": "2"})):
            tf = tags.read(f)
            proposed, accept = plan.merge(tf.tags, found, fill_only=True)
            fp.tracks.append(plan.TrackPlan(tf, proposed, accept, 0.9, "test"))
        fp.tracks[1].lyrics, fp.tracks[1].use_lyrics = "[00:00.50]la\n[00:01.00]la\n", True
        plan.summarise(fp)
        plan.rename_preview(fp, opts)
        self.assertEqual(fp.tracks[0].changes()["title"], "Opener")
        self.assertNotIn("title", fp.tracks[1].changes())
        self.assertEqual([t.new_name for t in fp.tracks], ["01 - Opener.flac", "02 - Kept.mp3"])
        self.assertEqual(fp.new_folder, "Band - Record")

        j = journal.Journal(self.dir / "backups", "test")
        results = plan.apply(fp, opts, j, log=lambda m: None)
        self.assertTrue(all(r.startswith("Done") for i, r, _ in results if i >= 0), results)
        renamed = self.dir / "Band - Record"
        self.assertEqual(sorted(p.name for p in renamed.iterdir()), ["01 - Opener.flac", "02 - Kept.lrc", "02 - Kept.mp3"])
        self.assertEqual(tags.read(renamed / "01 - Opener.flac").tags["album"], "Record")
        self.assertEqual(tags.read(renamed / "02 - Kept.mp3").tags["title"], "Kept")
        self.assertIn("[00:00.50]", (renamed / "02 - Kept.lrc").read_text(encoding="utf-8"))

        self.assertEqual(journal.undo(j.dir), [])
        self.assertFalse(renamed.exists())
        self.assertEqual({p.name: p.read_bytes() for p in album.iterdir()}, original)
        self.assertTrue(journal.sessions(self.dir / "backups")[0].undone)

    def test_undo_reverts_case_only_rename(self):
        p = self.dir / "Song d'Argent.flac"
        make_audio(p)
        j = journal.Journal(self.dir / "b")
        q = p.with_name("Song d'argent.flac")
        journal.move(p, q)
        j.renamed(p, q)
        journal.undo(j.dir)
        self.assertEqual([f.name for f in self.dir.glob("*.flac")], [p.name])

    def test_untouched_when_nothing_is_accepted(self):
        p = self.dir / "a.flac"
        make_audio(p)
        before = p.read_bytes()
        tf = tags.read(p)
        t = plan.TrackPlan(tf, {**tf.tags, "title": "Guess"}, set(), 0.3)
        fp = plan.FolderPlan(self.dir, [t])
        plan.rename_preview(fp, plan.Options(rename_files=True))
        j = journal.Journal(self.dir / "b")
        self.assertEqual(plan.apply(fp, plan.Options(rename_files=True), j), [])
        self.assertEqual(p.read_bytes(), before)
        self.assertEqual(j.entries, [])


class Matching(unittest.TestCase):
    def test_song_scores(self):
        self.assertGreater(match.score_song("Midnight City", "M83", 244, "Midnight City", "M83", 243), 0.9)
        self.assertEqual(match.score_song("Midnight City", "M83", 244, "Wait", "M83", 244), 0.0)
        self.assertEqual(match.score_song("Teardrop", "Massive Attack", 330, "Teardrop", "Newton Faulkner", 330), 0.0)
        self.assertGreater(match.score_song("M83", "Midnight City", 244, "Midnight City", "M83", 244), 0.9)
        self.assertGreater(match.score_song("残酷な天使のテーゼ", "高橋洋子", 0, "残酷な天使のテーゼ", "高橋洋子", 0), 0.9)

    def test_fill_only_never_overwrites(self):
        cur = {k: "" for k in tags.ALL_FIELDS} | {"title": "Mine", "date": "2011-10-18"}
        proposed, accept = plan.merge(cur, {"title": "Theirs", "date": "2011", "album": "A"}, fill_only=True)
        self.assertEqual(accept, {"album"})
        self.assertEqual(proposed["title"], "Theirs")
        _, accept = plan.merge(cur, {"title": "Theirs", "date": "2011"}, fill_only=False)
        self.assertEqual(accept, {"title"})

    def test_hints_and_names(self):
        self.assertEqual(match.file_hints(Path("03 - Artist - Song.mp3")), (3, "Artist", "Song"))
        self.assertEqual(match.folder_hints(Path("Music/Air - Moon Safari (1998) [FLAC]")), ("Air", "Moon Safari", "1998"))
        self.assertEqual(names.render("## - Song", {"title": "Part 1: Dawn", "track": "4"}), "04 - Part 1 - Dawn")
        self.assertEqual(names.render("## - Song", {"title": "No Number"}), "No Number")
        self.assertEqual(names.render("Artist - Song", {"title": "a/b?", "artist": "CON"}), "CON - ab")
        self.assertEqual(match.lucene('He said "hi": ok'), 'He said \\"hi\\"\\: ok')


if __name__ == "__main__":
    unittest.main()
