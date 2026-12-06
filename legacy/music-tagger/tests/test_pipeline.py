from __future__ import annotations

import io
import struct
from pathlib import Path

from PIL import Image
from mutagen.flac import FLAC
from mutagen.id3 import ID3
from mutagen.mp3 import MP3

from music_tagger.audio_io import (
    embed_cover_art,
    merge_metadata,
    parse_hints_from_filename,
    parse_hints_from_folder,
    read_local_track,
    write_metadata,
)
from music_tagger.cover_art import CoverImage, normalize_image
from music_tagger.identifier import _score_track_candidate
from music_tagger.lyrics import is_synced_lyrics
from music_tagger.models import ProcessingOptions, TrackMetadata
from music_tagger.processor import MusicProcessor, recompute_plan_names
from music_tagger.renamer import format_folder_name, format_track_stem, sanitize_filename


def _make_minimal_mp3(path: Path) -> None:
    """Create a minimal valid MP3 file (1 MPEG1 Layer3 128kbps 44.1kHz frame)."""
    # Sync 0xFFE, MPEG1 (11), Layer3 (01), no CRC (1) -> 0xFF 0xFB
    # Bitrate 128kbps (1001), 44100Hz (00), no padding (0), private (0) -> 0x90
    # Stereo (00), mode ext (00), copyright (0), original (0), emphasis (00) -> 0x00
    frame_header = b"\xff\xfb\x90\x00"
    frame = frame_header + (b"\x00" * (417 - 4))
    path.write_bytes(frame * 4)


def _make_minimal_flac(path: Path) -> None:
    """Create a minimal valid FLAC file with STREAMINFO metadata block."""
    # 'fLaC' magic + last-metadata-block flag (0x80) | STREAMINFO type (0) + length 34 bytes
    magic = b"fLaC"
    block_header = struct.pack(">B", 0x80) + struct.pack(">I", 34)[1:]
    # STREAMINFO: min_block=4096, max_block=4096, min_frame=0, max_frame=0
    # sample_rate=44100 (20 bits), channels-1=1 (3 bits), bps-1=15 (5 bits), total_samples=44100 (36 bits)
    min_max_block = struct.pack(">HH", 4096, 4096)
    min_max_frame = b"\x00\x00\x00\x00\x00\x00"
    # Pack 64-bit field: 44100 << 44 | 1 << 41 | 15 << 36 | 44100
    packed = (44100 << 44) | (1 << 41) | (15 << 36) | 44100
    sr_ch_bps_samples = struct.pack(">Q", packed)
    md5 = b"\x00" * 16
    streaminfo = min_max_block + min_max_frame + sr_ch_bps_samples + md5
    assert len(streaminfo) == 34
    path.write_bytes(magic + block_header + streaminfo)


def _make_sample_jpeg() -> bytes:
    img = Image.new("RGB", (64, 64), color=(40, 120, 220))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def test_is_synced_lyrics():
    synced = "[00:12.34] Hello world\n[00:16.00] Second line\n"
    unsynced = "Hello world\nSecond line\nThird line\n"
    assert is_synced_lyrics(synced) is True
    assert is_synced_lyrics(unsynced) is False
    assert is_synced_lyrics("") is False
    assert is_synced_lyrics(None) is False


def test_rename_formatting_and_sanitization():
    meta = TrackMetadata(
        title="Part 1: My Song?",
        artist="Daft/Punk",
        album="Discovery",
        track_number=3,
        disc_number=1,
        year="2001",
    )
    assert format_track_stem("## - Song", meta) == "03 - Part 1 - My Song"
    assert format_track_stem("# - Song", meta) == "3 - Part 1 - My Song"
    assert format_track_stem("## - Artist - Song", meta) == "03 - DaftPunk - Part 1 - My Song"
    assert sanitize_filename("CON") == "_CON"


def test_filename_and_folder_hints(tmp_path: Path):
    album_dir = tmp_path / "Daft Punk - Discovery (2001) [FLAC]"
    album_dir.mkdir()
    artist, album, year = parse_hints_from_folder(album_dir)
    assert artist == "Daft Punk"
    assert album == "Discovery"
    assert year == "2001"

    track_num, fn_artist, fn_title = parse_hints_from_filename(album_dir / "04 - Harder Better Faster Stronger.flac")
    assert track_num == 4
    assert fn_artist is None
    assert fn_title == "Harder Better Faster Stronger"


def test_merge_metadata_respects_overwrite_flag():
    existing = TrackMetadata(title="Custom Title", artist=None, album="Discovery")
    identified = TrackMetadata(title="Official Title", artist="Daft Punk", album="Discovery", track_number=1)

    merged_keep, updated_keep = merge_metadata(existing, identified, overwrite=False)
    assert merged_keep.title == "Custom Title"
    assert merged_keep.artist == "Daft Punk"
    assert merged_keep.track_number == 1
    assert set(updated_keep) == {"artist", "track_number"}

    merged_over, updated_over = merge_metadata(existing, identified, overwrite=True)
    assert merged_over.title == "Official Title"
    assert "title" in updated_over


def test_end_to_end_pipeline_mp3_and_flac(tmp_path: Path):
    album_dir = tmp_path / "Test Album"
    album_dir.mkdir()

    mp3_path = album_dir / "track_one.mp3"
    flac_path = album_dir / "track_two.flac"
    _make_minimal_mp3(mp3_path)
    _make_minimal_flac(flac_path)

    # Give MP3 an unsynced .lrc and existing partial metadata
    (album_dir / "track_one.lrc").write_text("Plain unsynced lyrics\nNo timestamps here\n", encoding="utf-8")
    write_metadata(mp3_path, TrackMetadata(artist="Existing Artist"))

    # Give FLAC an already-synced .lrc and already-embedded cover art
    existing_synced = "[00:01.00] Already synced line 1\n[00:05.00] Already synced line 2\n"
    (album_dir / "track_two.lrc").write_text(existing_synced, encoding="utf-8")
    img = normalize_image(_make_sample_jpeg(), source="test")
    assert img is not None
    embed_cover_art(flac_path, img.data, img.mime, img.width, img.height)

    class FakeIdentifier:
        def identify_folder(self, folder, tracks, log=None):
            return {
                mp3_path: (
                    TrackMetadata(
                        title="One More Time",
                        artist="Daft Punk",
                        album="Discovery",
                        album_artist="Daft Punk",
                        track_number=1,
                        total_tracks=2,
                        year="2001",
                    ),
                    0.95,
                ),
                flac_path: (
                    TrackMetadata(
                        title="Aerodynamic",
                        artist="Daft Punk",
                        album="Discovery",
                        album_artist="Daft Punk",
                        track_number=2,
                        total_tracks=2,
                        year="2001",
                    ),
                    0.95,
                ),
            }

    class FakeCoverFetcher:
        def fetch_cover_art(self, **kwargs):
            return img

    class FakeLyricsFetcher:
        def fetch_synced_lyrics(self, title, artist, album=None, duration_sec=0.0):
            return "[00:00.50] One more time\n[00:04.20] We're gonna celebrate\n"

    processor = MusicProcessor(
        identifier=FakeIdentifier(),
        cover_fetcher=FakeCoverFetcher(),
        lyrics_fetcher=FakeLyricsFetcher(),
    )

    # First run Phase 1 (plan_inputs): nothing on disk should change!
    opts = ProcessingOptions(
        rename_format="## - Song",
        rename_folder=True,
        overwrite_metadata=False,
        overwrite_cover_art=False,
        fetch_synced_lyrics=True,
        embed_synced_lyrics=True,
        dry_run=False,
    )
    plans = processor.plan_inputs([album_dir], opts)
    assert len(plans) == 1
    plan = plans[0]
    assert plan.status == "pending"
    assert plan.proposed_folder_name == "Daft Punk - Discovery"
    # Verify read-only planning didn't modify files or folder yet
    assert album_dir.exists()
    assert mp3_path.exists()
    assert flac_path.exists()

    # Verify live format recomputation updates preview before apply
    opts.rename_format = "# - Song"
    recompute_plan_names(plan, opts)
    assert plan.tracks[0].proposed_filename == "1 - One More Time.mp3"
    opts.rename_format = "## - Song"
    recompute_plan_names(plan, opts)

    # Now confirm & apply the album plan
    results = processor.apply_album_plan(plan, opts)
    assert len(results) == 2
    assert plan.status == "applied"

    renamed_dir = tmp_path / "Daft Punk - Discovery"
    assert renamed_dir.exists()
    assert not album_dir.exists()
    assert plan.applied_folder == renamed_dir

    new_mp3 = renamed_dir / "01 - One More Time.mp3"
    new_mp3_lrc = renamed_dir / "01 - One More Time.lrc"
    new_flac = renamed_dir / "02 - Aerodynamic.flac"
    new_flac_lrc = renamed_dir / "02 - Aerodynamic.lrc"

    assert new_mp3.exists()
    assert new_mp3_lrc.exists()
    assert new_flac.exists()
    assert new_flac_lrc.exists()

    # Check MP3 preserved existing artist, filled missing title/album/track, embedded cover art, and replaced unsynced .lrc
    mp3_local = read_local_track(new_mp3)
    assert mp3_local.existing.artist == "Existing Artist"
    assert mp3_local.existing.title == "One More Time"
    assert mp3_local.existing.album == "Discovery"
    assert mp3_local.existing.track_number == 1
    assert mp3_local.has_cover_art is True
    assert mp3_local.has_synced_lrc is True
    assert "One more time" in new_mp3_lrc.read_text(encoding="utf-8")
    assert ID3(new_mp3).getall("SYLT")

    # Check FLAC kept its already-synced .lrc and already-embedded cover art
    flac_local = read_local_track(new_flac)
    assert flac_local.existing.title == "Aerodynamic"
    assert flac_local.existing.track_number == 2
    assert flac_local.has_cover_art is True
    assert new_flac_lrc.read_text(encoding="utf-8") == existing_synced
    assert FLAC(new_flac).pictures


def test_format_folder_name():
    assert format_folder_name("Daft Punk", "Discovery") == "Daft Punk - Discovery"
    assert format_folder_name("AC/DC", "Back in Black?") == "ACDC - Back in Black"
    assert format_folder_name(None, "Unknown Album") == "Unknown Album"


def test_assorted_folder_not_renamed_and_emits_per_song_status(tmp_path: Path):
    mixed_dir = tmp_path / "Random Favorites"
    mixed_dir.mkdir()

    song1 = mixed_dir / "Daft Punk - One More Time.mp3"
    song2 = mixed_dir / "M83 - Midnight City.flac"
    _make_minimal_mp3(song1)
    _make_minimal_flac(song2)

    img = normalize_image(_make_sample_jpeg(), source="iTunes")
    assert img is not None

    class FakeMixedIdentifier:
        def identify_folder(self, folder, tracks, log=None, on_track_status=None):
            if on_track_status:
                for i, t in enumerate(tracks, start=1):
                    on_track_status(i, len(tracks), f"Identifying '{t.path.name}'...")
            return {
                song1: (
                    TrackMetadata(
                        title="One More Time",
                        artist="Daft Punk",
                        album="Discovery",
                        album_artist="Daft Punk",
                        track_number=1,
                        year="2001",
                    ),
                    0.95,
                ),
                song2: (
                    TrackMetadata(
                        title="Midnight City",
                        artist="M83",
                        album="Hurry Up, We're Dreaming",
                        album_artist="M83",
                        track_number=2,
                        year="2011",
                    ),
                    0.95,
                ),
            }

    class FakeCoverFetcher:
        def fetch_cover_art(self, **kwargs):
            return img

    class FakeLyricsFetcher:
        def fetch_synced_lyrics(self, title, artist, album=None, duration_sec=0.0):
            return "[00:01.00] Line 1\n[00:05.00] Line 2\n"

    processor = MusicProcessor(
        identifier=FakeMixedIdentifier(),
        cover_fetcher=FakeCoverFetcher(),
        lyrics_fetcher=FakeLyricsFetcher(),
    )

    opts = ProcessingOptions(rename_format="## - Song", rename_folder=True)
    plan_statuses: list[str] = []
    plans = processor.plan_inputs([mixed_dir], opts, on_status=plan_statuses.append)

    assert len(plans) == 1
    plan = plans[0]
    assert plan.is_single_album is False
    assert plan.distinct_album_count == 2
    assert plan.proposed_folder_name == "Random Favorites"
    assert any("One More Time" in s for s in plan_statuses)
    assert any("Midnight City" in s for s in plan_statuses)

    apply_statuses: list[str] = []
    results = processor.apply_album_plan(plan, opts, on_status=apply_statuses.append)
    assert len(results) == 2
    # Assorted folder MUST NOT be renamed!
    assert mixed_dir.exists()
    assert plan.applied_folder == mixed_dir
    assert (mixed_dir / "01 - One More Time.mp3").exists()
    assert (mixed_dir / "02 - Midnight City.flac").exists()
    assert any("One More Time" in s for s in apply_statuses)
    assert any("Midnight City" in s for s in apply_statuses)


def test_false_positive_rejection_and_swapped_title_artist():
    # Regression: "Aarena - knock2" parsed as artist="Aarena", title="knock2"
    # MUST NEVER match "Noche without you" by "Skrillex", even with identical duration!
    wrong_score = _score_track_candidate(
        local_title="knock2",
        local_artist="Aarena",
        cand_title="Noche without you",
        cand_artist="Skrillex",
        local_dur=195.0,
        cand_dur=195.0,
        allow_swap=True,
    )
    assert wrong_score == 0.0

    # And with swapped Title - Artist, it SHOULD match the real Knock2 / Aarena track!
    right_score = _score_track_candidate(
        local_title="knock2",
        local_artist="Aarena",
        cand_title="Aarena (Knock2 Remix)",
        cand_artist="ISOxo",
        local_dur=195.0,
        cand_dur=196.0,
        allow_swap=True,
    )
    assert right_score >= 0.80


def test_unmatched_low_confidence_track_is_left_untouched(tmp_path: Path):
    folder = tmp_path / "Unsorted"
    folder.mkdir()
    song = folder / "Aarena - knock2.mp3"
    _make_minimal_mp3(song)

    class UnmatchedIdentifier:
        def identify_folder(self, folder, tracks, log=None, on_track_status=None):
            return {
                song: (
                    TrackMetadata(title="Noche without you", artist="Skrillex", album="Wrong Album"),
                    0.0,
                )
            }

    class ShouldNotBeCalledCover:
        def fetch_cover_art(self, **kwargs):
            raise AssertionError("Cover art should not be fetched for an unmatched track")

    class ShouldNotBeCalledLyrics:
        def fetch_synced_lyrics(self, **kwargs):
            raise AssertionError("Lyrics should not be fetched for an unmatched untagged track")

    processor = MusicProcessor(
        identifier=UnmatchedIdentifier(),
        cover_fetcher=ShouldNotBeCalledCover(),
        lyrics_fetcher=ShouldNotBeCalledLyrics(),
    )
    opts = ProcessingOptions(rename_format="## - Song", rename_folder=True)
    plans = processor.plan_inputs([folder], opts)
    assert len(plans) == 1
    tp = plans[0].tracks[0]
    assert tp.confidence == 0.0
    assert tp.metadata_status == "Unmatched (kept)"
    assert tp.cover_status == "Skipped (unmatched)"
    assert tp.lyrics_status == "Skipped (unmatched)"
    assert tp.proposed_filename == "Aarena - knock2.mp3"

    processor.apply_album_plan(plans[0], opts)
    assert song.exists()
    assert read_local_track(song).existing.title is None


def test_manual_reidentify_overrides_wrong_embedded_tags(tmp_path: Path):
    folder = tmp_path / "Music"
    folder.mkdir()
    wrong_file = folder / "01 - Noche without you.mp3"
    _make_minimal_mp3(wrong_file)
    write_metadata(
        wrong_file,
        TrackMetadata(title="Noche without you", artist="Skrillex", album="Wrong Album", track_number=1),
    )

    img = normalize_image(_make_sample_jpeg(), source="iTunes")
    assert img is not None

    class FakeReidIdentifier:
        def identify_folder(self, folder, tracks, log=None, on_track_status=None):
            return {
                wrong_file: (
                    TrackMetadata(title="Noche without you", artist="Skrillex", album="Wrong Album", track_number=1),
                    0.95,
                )
            }

        def _identify_single_track_itunes(self, local, fn_hint, folder_artist, folder_album):
            return (
                TrackMetadata(
                    title="Aarena (Knock2 Remix)",
                    artist="ISOxo",
                    album="Aarena (Knock2 Remix) - Single",
                    album_artist="ISOxo",
                    track_number=1,
                    year="2022",
                ),
                0.92,
            )

        def _identify_single_track_mb(self, local, fn_hint, folder_artist, folder_album):
            return None, 0.0

    class FakeCover:
        def fetch_cover_art(self, **kwargs):
            return img

    class FakeLyrics:
        def fetch_synced_lyrics(self, title, artist, album=None, duration_sec=0.0):
            return None

    processor = MusicProcessor(
        identifier=FakeReidIdentifier(),
        cover_fetcher=FakeCover(),
        lyrics_fetcher=FakeLyrics(),
    )
    opts = ProcessingOptions(rename_format="## - Song", rename_folder=False, overwrite_metadata=False)
    plans = processor.plan_inputs([folder], opts)
    plan = plans[0]

    # User manually fixes the song to Aarena / Knock2 — applies IMMEDIATELY to disk!
    processor.reidentify_track(
        plan, 0, title_query="Aarena", artist_query="Knock2", album_query="", options=opts, apply_now=True
    )
    fixed_file = folder / "01 - Aarena (Knock2 Remix).mp3"
    assert fixed_file.exists()
    assert not wrong_file.exists()
    assert plan.tracks[0].local.path == fixed_file
    reloaded = read_local_track(fixed_file)
    assert reloaded.existing.title == "Aarena (Knock2 Remix)"
    assert reloaded.existing.artist == "ISOxo"
