from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable, Optional

from .audio_io import (
    SUPPORTED_EXTENSIONS,
    embed_cover_art,
    embed_lyrics,
    merge_metadata,
    read_local_track,
    write_metadata,
)
from .cover_art import CoverArtFetcher
from .identifier import MusicIdentifier
from .lyrics import LyricsFetcher, is_synced_lyrics
from .models import AlbumPlan, LocalTrack, ProcessingOptions, TrackMetadata, TrackPlan, TrackResult
from .renamer import (
    format_folder_name,
    format_track_stem,
    safe_rename_folder,
    safe_rename_pair,
)


def _norm_key(s: Optional[str]) -> str:
    if not s:
        return ""
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def collect_audio_folders(inputs: list[Path]) -> dict[Path, list[Path]]:
    """Scan dropped folders/files and group supported audio files by parent directory."""
    grouped: dict[Path, list[Path]] = defaultdict(list)
    seen: set[Path] = set()

    for raw in inputs:
        p = Path(raw)
        if not p.exists():
            continue
        if p.is_file():
            if p.suffix.lower() in SUPPORTED_EXTENSIONS:
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    grouped[p.parent].append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix.lower() in SUPPORTED_EXTENSIONS:
                    rp = child.resolve()
                    if rp not in seen:
                        seen.add(rp)
                        grouped[child.parent].append(child)

    for folder in grouped:
        grouped[folder].sort(key=lambda f: f.name.lower())
    return dict(sorted(grouped.items(), key=lambda kv: str(kv[0]).lower()))


def _majority_nonempty(values: list[Optional[str]]) -> str:
    cleaned = [v.strip() for v in values if v and v.strip()]
    if not cleaned:
        return ""
    return Counter(cleaned).most_common(1)[0][0]


def _classify_folder_albums(track_plans: list[TrackPlan]) -> tuple[bool, int]:
    """Return (is_single_album, distinct_album_count).

    A folder is only considered a single album if at least one track has an album name
    and ALL tracks with an album name belong to that same single album (and if multiple
    tracks exist without album tags, they don't have conflicting artists).
    """
    valid = [tp for tp in track_plans if not tp.error]
    if not valid:
        return False, 0

    album_keys = {_norm_key(tp.merged.album) for tp in valid if _norm_key(tp.merged.album)}
    if len(album_keys) == 0:
        return False, 0
    if len(album_keys) > 1:
        return False, len(album_keys)

    # All tracks that have an album tag share 1 album.
    # If some tracks are missing an album tag and have a different artist, treat as mixed.
    missing_album_tracks = [tp for tp in valid if not _norm_key(tp.merged.album)]
    if missing_album_tracks:
        known_artists = {_norm_key(tp.merged.album_artist or tp.merged.artist) for tp in valid if _norm_key(tp.merged.album)}
        for tp in missing_album_tracks:
            art = _norm_key(tp.merged.artist)
            if art and known_artists and art not in known_artists:
                return False, 2

    return True, 1


MIN_MATCH_CONFIDENCE = 0.65


def recompute_plan_names(plan: AlbumPlan, options: ProcessingOptions) -> None:
    """Recompute proposed track and folder filenames when user edits format/options."""
    for tp in plan.tracks:
        if tp.error:
            continue
        # Never rename a low-confidence unmatched file unless it already had its own title tag
        unmatched_untagged = tp.confidence < MIN_MATCH_CONFIDENCE and not tp.local.existing.title
        if options.rename_files and not unmatched_untagged:
            tp.proposed_stem = format_track_stem(
                options.rename_format,
                tp.merged,
                fallback_stem=tp.local.path.stem,
            )
            tp.proposed_filename = f"{tp.proposed_stem}{tp.local.path.suffix}"
        else:
            tp.proposed_stem = tp.local.path.stem
            tp.proposed_filename = tp.local.path.name

    # Only rename folder when ALL songs in the folder belong to ONE single album
    if options.rename_folder and plan.is_single_album and (plan.artist or plan.album):
        plan.proposed_folder_name = format_folder_name(
            artist=plan.artist,
            album=plan.album,
            year=plan.year,
            template=options.folder_format,
            fallback=plan.folder.name,
        )
    else:
        plan.proposed_folder_name = plan.folder.name


class MusicProcessor:
    def __init__(
        self,
        identifier: Optional[MusicIdentifier] = None,
        cover_fetcher: Optional[CoverArtFetcher] = None,
        lyrics_fetcher: Optional[LyricsFetcher] = None,
    ) -> None:
        self.identifier = identifier or MusicIdentifier()
        self.cover_fetcher = cover_fetcher or CoverArtFetcher()
        self.lyrics_fetcher = lyrics_fetcher or LyricsFetcher()

    def plan_folder(
        self,
        folder: Path,
        audio_paths: list[Path],
        options: ProcessingOptions,
        on_log: Optional[Callable[[str], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        on_track_scanned: Optional[Callable[[int], None]] = None,
        is_cancelled: Optional[Callable[[], bool]] = None,
        track_offset: int = 0,
        grand_total: Optional[int] = None,
    ) -> AlbumPlan:
        """Read-only Phase 1: identify album/tracks, fetch cover art & synced lyrics, build an AlbumPlan."""
        total_for_label = grand_total if grand_total is not None else len(audio_paths)

        def log(msg: str) -> None:
            if on_log:
                on_log(msg)

        def status(msg: str) -> None:
            if on_status:
                on_status(msg)

        plan = AlbumPlan(folder=folder, proposed_folder_name=folder.name, status="pending")
        local_tracks: list[LocalTrack] = []
        errored_plans: list[TrackPlan] = []

        for idx, p in enumerate(audio_paths, start=1):
            if is_cancelled and is_cancelled():
                break
            status(f"[{track_offset + idx}/{total_for_label}] Reading '{p.name}'...")
            try:
                local_tracks.append(read_local_track(p))
            except Exception as exc:
                dummy = LocalTrack(path=p, extension=p.suffix.lower())
                errored_plans.append(
                    TrackPlan(
                        local=dummy,
                        proposed_stem=p.stem,
                        proposed_filename=p.name,
                        error=f"Read error: {exc}",
                    )
                )
                if on_track_scanned:
                    on_track_scanned(1)

        if not local_tracks:
            plan.tracks = errored_plans
            plan.status = "error"
            plan.error = "No readable audio files"
            return plan

        def _id_status(local_idx: int, _local_tot: int, msg: str) -> None:
            status(f"[{track_offset + local_idx}/{total_for_label}] {msg}")

        # Support both updated identifier (with on_track_status) and simple test doubles
        try:
            identified_map = self.identifier.identify_folder(
                folder, local_tracks, log=log, on_track_status=_id_status
            )
        except TypeError:
            identified_map = self.identifier.identify_folder(folder, local_tracks, log=log)

        track_plans: list[TrackPlan] = []
        for idx, local in enumerate(local_tracks, start=1):
            if is_cancelled and is_cancelled():
                break

            song_num = track_offset + idx
            identified, confidence = identified_map[local.path]
            is_confident = confidence >= MIN_MATCH_CONFIDENCE

            if is_confident:
                merged, updated_fields = merge_metadata(
                    local.existing,
                    identified,
                    overwrite=options.overwrite_metadata,
                )
            else:
                # Low-confidence / unmatched: never invent wrong tags!
                merged = local.existing
                updated_fields = []

            display_name = merged.title or local.path.stem

            if not is_confident:
                meta_status = "Unmatched (kept)"
            elif updated_fields:
                preview_fields = ", ".join(updated_fields[:4])
                suffix = "..." if len(updated_fields) > 4 else ""
                meta_status = f"Fill: {preview_fields}{suffix}"
            else:
                meta_status = "Complete"

            # Cover art lookup (only if confident OR file already had album+artist tags)
            can_lookup_art = is_confident or bool(local.existing.album and (local.existing.artist or local.existing.album_artist))
            needs_cover = (options.overwrite_cover_art or not local.has_cover_art) and can_lookup_art
            cover_img = None
            if needs_cover:
                status(f"[{song_num}/{total_for_label}] Fetching cover art for '{display_name}'...")
                cover_img = self.cover_fetcher.fetch_cover_art(
                    folder=folder,
                    release_mbid=merged.mb_release_id,
                    release_group_mbid=merged.mb_release_group_id,
                    direct_url=merged.cover_url,
                    artist=merged.album_artist or merged.artist,
                    album=merged.album,
                )
                cover_status = f"Embed ({cover_img.source})" if cover_img else "Not found"
            elif not can_lookup_art:
                cover_status = "Skipped (unmatched)"
            else:
                cover_status = "Already embedded"

            # Synced lyrics lookup (only if confident OR file already had title+artist tags)
            can_lookup_lyrics = is_confident or bool(local.existing.title and local.existing.artist)
            synced_lrc: Optional[str] = None
            if options.fetch_synced_lyrics:
                embedded_is_synced = is_synced_lyrics(local.embedded_lyrics)
                if local.has_synced_lrc:
                    lyrics_status = "Already synced (.lrc)"
                elif not can_lookup_lyrics:
                    lyrics_status = "Skipped (unmatched)"
                else:
                    status(f"[{song_num}/{total_for_label}] Fetching synced lyrics for '{display_name}'...")
                    synced_lrc = self.lyrics_fetcher.fetch_synced_lyrics(
                        title=merged.title,
                        artist=merged.artist,
                        album=merged.album,
                        duration_sec=local.duration_sec,
                    )
                    if synced_lrc:
                        lyrics_status = (
                            "Replace unsynced .lrc"
                            if local.has_unsynced_lrc
                            else "Create synced .lrc"
                        )
                    elif local.has_unsynced_lrc:
                        lyrics_status = "Unsynced kept (none found)"
                    elif embedded_is_synced:
                        lyrics_status = "Synced in tag"
                    else:
                        lyrics_status = "Not found"
            else:
                lyrics_status = "Skipped"

            tp = TrackPlan(
                local=local,
                identified=identified,
                merged=merged,
                updated_fields=updated_fields,
                confidence=confidence,
                needs_cover=needs_cover and cover_img is not None,
                cover_image=cover_img,
                cover_status=cover_status,
                synced_lyrics=synced_lrc,
                lyrics_status=lyrics_status,
                metadata_status=meta_status,
            )
            track_plans.append(tp)
            if on_track_scanned:
                on_track_scanned(1)

        plan.tracks = track_plans + errored_plans
        is_single, distinct_count = _classify_folder_albums(track_plans)
        plan.is_single_album = is_single
        plan.distinct_album_count = distinct_count

        if is_single:
            plan.artist = _majority_nonempty(
                [tp.merged.album_artist or tp.merged.artist for tp in track_plans]
            )
            plan.album = _majority_nonempty([tp.merged.album for tp in track_plans])
            plan.year = _majority_nonempty([tp.merged.year for tp in track_plans]) or None
        else:
            distinct_artists = {_norm_key(tp.merged.artist) for tp in track_plans if _norm_key(tp.merged.artist)}
            plan.artist = (
                _majority_nonempty([tp.merged.artist for tp in track_plans])
                if len(distinct_artists) == 1
                else "Assorted Artists"
            )
            plan.album = (
                f"Assorted Songs ({distinct_count} albums)"
                if distinct_count >= 2
                else "Assorted Songs"
            )
            plan.year = None

        recompute_plan_names(plan, options)

        if is_single:
            log(
                f"Identified '{folder.name}' -> {plan.artist or '?'} - {plan.album or '?'} "
                f"({len(track_plans)} tracks) — awaiting confirmation."
            )
        else:
            log(
                f"Identified '{folder.name}' as {plan.album} "
                f"({len(track_plans)} tracks, folder name preserved) — awaiting confirmation."
            )
        return plan

    def plan_inputs(
        self,
        inputs: list[Path],
        options: ProcessingOptions,
        on_log: Optional[Callable[[str], None]] = None,
        on_progress: Optional[Callable[[int, int], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        on_album_planned: Optional[Callable[[AlbumPlan], None]] = None,
        is_cancelled: Optional[Callable[[], bool]] = None,
    ) -> list[AlbumPlan]:
        folders = collect_audio_folders(inputs)
        total_files = sum(len(files) for files in folders.values())
        if total_files == 0:
            if on_log:
                on_log("No supported .mp3 or .flac files found.")
            return []

        if on_log:
            on_log(f"Scanning {total_files} audio file(s) across {len(folders)} folder(s)...")

        plans: list[AlbumPlan] = []
        scanned = 0

        def _bump(n: int) -> None:
            nonlocal scanned
            scanned += n
            if on_progress:
                on_progress(scanned, total_files)

        offset = 0
        for folder, audio_paths in folders.items():
            if is_cancelled and is_cancelled():
                if on_log:
                    on_log("Identification cancelled.")
                break
            plan = self.plan_folder(
                folder=folder,
                audio_paths=audio_paths,
                options=options,
                on_log=on_log,
                on_status=on_status,
                on_track_scanned=_bump,
                is_cancelled=is_cancelled,
                track_offset=offset,
                grand_total=total_files,
            )
            offset += len(audio_paths)
            plans.append(plan)
            if on_album_planned:
                on_album_planned(plan)

        return plans

    def apply_album_plan(
        self,
        plan: AlbumPlan,
        options: ProcessingOptions,
        on_log: Optional[Callable[[str], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        on_track_applied: Optional[Callable[[int], None]] = None,
        track_offset: int = 0,
        grand_total: Optional[int] = None,
    ) -> list[TrackResult]:
        """Phase 2: apply a confirmed AlbumPlan to disk (tags, art, lyrics, file rename, optional folder rename)."""
        total_for_label = grand_total if grand_total is not None else len(plan.tracks)

        def log(msg: str) -> None:
            if on_log:
                on_log(msg)

        def status(msg: str) -> None:
            if on_status:
                on_status(msg)

        recompute_plan_names(plan, options)
        plan.status = "applying"
        results: list[TrackResult] = []

        for idx, tp in enumerate(plan.tracks, start=1):
            song_num = track_offset + idx
            song_name = tp.merged.title or tp.local.path.stem
            res = TrackResult(
                original_path=tp.local.path,
                new_path=tp.local.path,
                identified_album=tp.merged.album or "",
                identified_title=song_name,
                identified_artist=tp.merged.artist or "",
                confidence=tp.confidence,
            )
            if tp.error:
                res.error = tp.error
                results.append(res)
                if on_track_applied:
                    on_track_applied(1)
                continue

            try:
                # 1. Metadata
                if tp.updated_fields:
                    status(f"[{song_num}/{total_for_label}] Writing metadata for '{song_name}'...")
                    if not options.dry_run:
                        write_metadata(tp.local.path, tp.merged)
                    res.metadata_status = (
                        f"Would update ({len(tp.updated_fields)} fields)"
                        if options.dry_run
                        else f"Updated ({len(tp.updated_fields)} fields)"
                    )
                else:
                    res.metadata_status = "Complete"

                # 2. Cover art
                if tp.needs_cover and tp.cover_image is not None:
                    status(f"[{song_num}/{total_for_label}] Embedding cover art for '{song_name}'...")
                    if not options.dry_run:
                        embed_cover_art(
                            tp.local.path,
                            tp.cover_image.data,
                            tp.cover_image.mime,
                            tp.cover_image.width,
                            tp.cover_image.height,
                        )
                    res.cover_art_status = (
                        f"Would embed ({tp.cover_image.source})"
                        if options.dry_run
                        else f"Embedded ({tp.cover_image.source})"
                    )
                else:
                    res.cover_art_status = tp.cover_status

                # 3. Synced lyrics
                active_lrc = tp.local.lrc_path
                if options.fetch_synced_lyrics and tp.synced_lyrics:
                    status(f"[{song_num}/{total_for_label}] Writing synced .lrc for '{song_name}'...")
                    target_lrc = tp.local.path.with_suffix(".lrc")
                    if not options.dry_run:
                        target_lrc.write_text(tp.synced_lyrics, encoding="utf-8")
                        active_lrc = target_lrc
                        if options.embed_synced_lyrics:
                            embed_lyrics(tp.local.path, tp.synced_lyrics)
                    res.lyrics_status = (
                        f"Would {tp.lyrics_status.lower()}"
                        if options.dry_run
                        else tp.lyrics_status
                    )
                else:
                    res.lyrics_status = tp.lyrics_status

                # 4. Track + .lrc rename
                if options.rename_files:
                    if tp.proposed_filename != tp.local.path.name:
                        status(f"[{song_num}/{total_for_label}] Renaming '{tp.local.path.name}' → '{tp.proposed_filename}'...")
                    new_audio, _, rename_msg = safe_rename_pair(
                        tp.local.path,
                        tp.proposed_stem,
                        lrc_path=active_lrc,
                        dry_run=options.dry_run,
                    )
                    res.new_path = new_audio
                    res.rename_status = rename_msg
                else:
                    res.rename_status = "Skipped"

            except Exception as exc:
                res.error = str(exc)
                log(f"✗ {tp.local.path.name}: {exc}")

            results.append(res)
            if on_track_applied:
                on_track_applied(1)

        # 5. Rename album folder ONLY when all songs are from one single album
        final_folder = plan.folder
        if options.rename_folder and plan.is_single_album and plan.proposed_folder_name:
            try:
                if plan.proposed_folder_name != plan.folder.name:
                    status(f"Renaming folder '{plan.folder.name}' → '{plan.proposed_folder_name}'...")
                new_folder, folder_msg = safe_rename_folder(
                    plan.folder,
                    plan.proposed_folder_name,
                    dry_run=options.dry_run,
                )
                final_folder = new_folder
                if folder_msg != "Unchanged":
                    log(f"📁 {plan.folder.name} -> {new_folder.name}")
                if not options.dry_run and new_folder != plan.folder:
                    for res in results:
                        if res.new_path.parent == plan.folder:
                            res.new_path = new_folder / res.new_path.name
            except Exception as exc:
                log(f"✗ Folder rename failed for {plan.folder.name}: {exc}")
                plan.error = f"Folder rename failed: {exc}"

        plan.applied_folder = final_folder
        plan.status = "applied" if not options.dry_run else "pending"
        log(f"✓ Applied '{plan.artist} - {plan.album}' ({len(results)} tracks).")
        return results

    def reidentify_track(
        self,
        plan: AlbumPlan,
        track_idx: int,
        title_query: str,
        artist_query: str,
        album_query: str,
        options: ProcessingOptions,
        apply_now: bool = True,
        on_log: Optional[Callable[[str], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
    ) -> TrackPlan:
        """Manually re-identify a single track using user-provided hints, overriding wrong tags/art/lyrics.

        When apply_now=True (default), immediately writes the corrected tags, cover art,
        synced lyrics, and renamed filename to disk.
        """
        tp = plan.tracks[track_idx]
        local = tp.local

        clean_title = title_query.strip()
        clean_artist = artist_query.strip()
        clean_album = album_query.strip()

        if on_status:
            on_status(f"Re-identifying '{clean_title or local.path.name}'...")

        # Build a clean LocalTrack with ONLY the user's explicit hints (ignoring bad embedded tags)
        hint_meta = TrackMetadata(
            title=clean_title or None,
            artist=clean_artist or None,
            album=clean_album or None,
        )
        hint_local = LocalTrack(
            path=local.path,
            extension=local.extension,
            duration_sec=local.duration_sec,
            existing=hint_meta,
            has_cover_art=False,
            lrc_path=local.lrc_path,
            has_synced_lrc=False,
            has_unsynced_lrc=local.has_unsynced_lrc or local.has_synced_lrc,
            embedded_lyrics=None,
        )
        fn_hint = (None, clean_artist or None, clean_title or local.path.stem)

        identified, confidence = self.identifier._identify_single_track_itunes(
            hint_local, fn_hint, clean_artist or None, clean_album or None
        )
        if confidence < 0.72:
            mb_meta, mb_sc = self.identifier._identify_single_track_mb(
                hint_local, fn_hint, clean_artist or None, clean_album or None
            )
            if mb_meta and mb_sc > confidence:
                identified, confidence = mb_meta, mb_sc

        # If online lookup didn't find a confident match, still honor the user's manual title/artist/album!
        if confidence < MIN_MATCH_CONFIDENCE:
            identified = TrackMetadata(
                title=clean_title or local.path.stem,
                artist=clean_artist or None,
                album=clean_album or None,
                album_artist=clean_artist or None,
            )
            confidence = 1.0  # User explicitly confirmed this identity

        # Force overwrite=True so wrong existing tags (e.g. Skrillex / Noche without you) are replaced
        merged, updated_fields = merge_metadata(local.existing, identified, overwrite=True)
        if not identified.album:
            merged.album = None
        if not identified.track_number:
            merged.track_number = None
        if not identified.year:
            merged.year = None
        if not updated_fields:
            updated_fields = ["title", "artist"]

        if on_status:
            on_status(f"Fetching cover art for '{merged.title or clean_title}'...")
        cover_img = self.cover_fetcher.fetch_cover_art(
            folder=plan.folder,
            release_mbid=merged.mb_release_id,
            release_group_mbid=merged.mb_release_group_id,
            direct_url=merged.cover_url,
            artist=merged.album_artist or merged.artist,
            album=merged.album,
        )
        cover_status = f"Replace ({cover_img.source})" if cover_img else "Not found"

        synced_lrc: Optional[str] = None
        if options.fetch_synced_lyrics:
            if on_status:
                on_status(f"Fetching synced lyrics for '{merged.title or clean_title}'...")
            synced_lrc = self.lyrics_fetcher.fetch_synced_lyrics(
                title=merged.title,
                artist=merged.artist,
                album=merged.album,
                duration_sec=local.duration_sec,
            )
            lyrics_status = "Replace synced .lrc" if synced_lrc else "Not found"
        else:
            lyrics_status = "Skipped"

        preview_fields = ", ".join(updated_fields[:4])
        suffix = "..." if len(updated_fields) > 4 else ""
        new_tp = TrackPlan(
            local=local,
            identified=identified,
            merged=merged,
            updated_fields=updated_fields,
            confidence=confidence,
            needs_cover=cover_img is not None,
            cover_image=cover_img,
            cover_status=cover_status,
            synced_lyrics=synced_lrc,
            lyrics_status=lyrics_status,
            metadata_status=f"Override: {preview_fields}{suffix}",
        )
        plan.tracks[track_idx] = new_tp
        recompute_plan_names(plan, options)

        if apply_now and not options.dry_run:
            song_name = merged.title or local.path.stem
            if on_status:
                on_status(f"Writing tags for '{song_name}'...")
            write_metadata(local.path, merged)
            new_tp.metadata_status = f"Updated ({len(updated_fields)} fields)"

            if cover_img is not None:
                if on_status:
                    on_status(f"Embedding cover art for '{song_name}'...")
                embed_cover_art(
                    local.path,
                    cover_img.data,
                    cover_img.mime,
                    cover_img.width,
                    cover_img.height,
                )
                new_tp.cover_status = f"Embedded ({cover_img.source})"
                new_tp.needs_cover = False
                local.has_cover_art = True

            active_lrc = local.lrc_path
            if options.fetch_synced_lyrics and synced_lrc:
                if on_status:
                    on_status(f"Writing synced .lrc for '{song_name}'...")
                target_lrc = local.path.with_suffix(".lrc")
                target_lrc.write_text(synced_lrc, encoding="utf-8")
                active_lrc = target_lrc
                if options.embed_synced_lyrics:
                    embed_lyrics(local.path, synced_lrc)
                new_tp.lyrics_status = "Synced .lrc updated"
                local.has_synced_lrc = True

            if options.rename_files:
                if on_status:
                    on_status(f"Renaming '{local.path.name}' → '{new_tp.proposed_filename}'...")
                new_audio, new_lrc, _ = safe_rename_pair(
                    local.path,
                    new_tp.proposed_stem,
                    lrc_path=active_lrc,
                    dry_run=False,
                )
                local.path = new_audio
                local.lrc_path = new_lrc
                local.existing = merged
                new_tp.proposed_filename = new_audio.name
                new_tp.proposed_stem = new_audio.stem
            else:
                local.existing = merged

            new_tp.updated_fields = []
            if on_log:
                on_log(f"✓ Fixed & applied '{local.path.name}' ({merged.artist or ''} - {merged.title or ''}).")
        else:
            plan.status = "pending"
            if on_log:
                on_log(f"Re-identified '{local.path.name}' -> '{merged.artist or ''} - {merged.title or ''}'.")

        # Re-classify folder & recompute names
        is_single, distinct_count = _classify_folder_albums(plan.tracks)
        plan.is_single_album = is_single
        plan.distinct_album_count = distinct_count
        if is_single:
            plan.artist = _majority_nonempty([t.merged.album_artist or t.merged.artist for t in plan.tracks])
            plan.album = _majority_nonempty([t.merged.album for t in plan.tracks])
            plan.year = _majority_nonempty([t.merged.year for t in plan.tracks]) or None
        else:
            plan.album = f"Assorted Songs ({distinct_count} albums)" if distinct_count >= 2 else "Assorted Songs"
            plan.year = None
        recompute_plan_names(plan, options)
        return new_tp

    def process(
        self,
        inputs: list[Path],
        options: ProcessingOptions,
        on_log: Optional[Callable[[str], None]] = None,
        on_progress: Optional[Callable[[int, int], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        on_track_done: Optional[Callable[[TrackResult], None]] = None,
        is_cancelled: Optional[Callable[[], bool]] = None,
    ) -> list[TrackResult]:
        """Single-step helper used by headless CLI mode."""
        plans = self.plan_inputs(
            inputs=inputs,
            options=options,
            on_log=on_log,
            on_progress=on_progress,
            on_status=on_status,
            is_cancelled=is_cancelled,
        )
        all_results: list[TrackResult] = []
        for plan in plans:
            if is_cancelled and is_cancelled():
                break
            res_list = self.apply_album_plan(plan, options, on_log=on_log, on_status=on_status)
            for r in res_list:
                all_results.append(r)
                if on_track_done:
                    on_track_done(r)
        return all_results
