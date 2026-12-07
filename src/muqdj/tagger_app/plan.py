"""Scan → identify → plan (read-only), then apply a reviewed plan with backups."""

from __future__ import annotations

import os
import shutil
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import journal as jn
from . import lookup, names, tags
from .match import (MIXED_NAMES, assign, file_hints_full, folder_hints, is_generic, looks_mixed, majority, norm,
                    score_album_track)

CONFIDENT = 0.65
LOCAL_COVERS = ("cover", "folder", "front", "album", "albumart")


def echo(msg: str):
    try:
        print(msg)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode())


@dataclass
class Options:
    fill_only: bool = True
    replace_cover: bool = False
    lyrics: bool = True
    embed_lyrics: bool = True
    rename_files: bool = False
    file_format: str = "## - Song"
    rename_folder: bool = False
    folder_format: str = "Artist - Album"
    plain_lyrics: bool = False


@dataclass
class TrackPlan:
    file: tags.TrackFile
    proposed: dict[str, str]
    accept: set[str] = field(default_factory=set)
    confidence: float = 0.0
    source: str = ""
    cover: lookup.Cover | None = None
    use_cover: bool = False
    cover_note: str = ""
    lyrics: str | None = None
    use_lyrics: bool = False
    lyrics_note: str = ""
    new_name: str = ""
    include: bool = True
    error: str = ""
    result: str = ""

    @property
    def current(self) -> dict[str, str]:
        return self.file.tags

    def changes(self) -> dict[str, str]:
        return {k: self.proposed.get(k, "") for k in self.accept if self.proposed.get(k, "") != self.current.get(k, "")}

    def has_work(self) -> bool:
        return bool(
            self.include
            and not self.error
            and (
                self.changes()
                or (self.use_cover and self.cover)
                or (self.use_lyrics and self.lyrics)
                or (self.new_name and self.new_name != self.file.path.name)
            )
        )


@dataclass
class FolderPlan:
    folder: Path
    tracks: list[TrackPlan] = field(default_factory=list)
    single_album: bool = False
    artist: str = ""
    album: str = ""
    year: str = ""
    new_folder: str = ""
    mixed: bool = False
    status: str = "ready"
    note: str = ""

    @property
    def cover(self) -> lookup.Cover | None:
        return next((t.cover for t in self.tracks if t.cover), None)


def collect(paths: list[Path]) -> dict[Path, list[Path]]:
    """Supported audio files grouped by folder. Tolerates unreadable dirs and permission errors."""
    groups: dict[Path, list[Path]] = defaultdict(list)
    seen: set[str] = set()

    def consider(f: Path):
        if f.suffix.lower() not in tags.SUPPORTED or f.name.startswith(".~"):
            return
        try:
            if not f.is_file():
                return
            key = os.path.normcase(str(f.resolve()))
        except OSError:
            return
        if key not in seen:
            seen.add(key)
            groups[f.parent].append(f)

    for raw in paths:
        p = Path(raw)
        try:
            is_file = p.is_file()
            is_dir = False if is_file else p.is_dir()
        except OSError:
            continue
        if is_file:
            consider(p)
        elif is_dir:
            for dirpath, dirnames, filenames in os.walk(p, onerror=lambda _exc: None):
                dirnames.sort(key=str.lower)
                base = Path(dirpath)
                for fn in sorted(filenames, key=str.lower):
                    consider(base / fn)

    return {
        k: sorted(v, key=lambda f: f.name.lower())
        for k, v in sorted(groups.items(), key=lambda kv: str(kv[0]).lower())
    }


def local_cover(folder: Path) -> lookup.Cover | None:
    try:
        imgs = [f for f in folder.iterdir() if f.suffix.lower() in (".jpg", ".jpeg", ".png") and f.stem.lower() in LOCAL_COVERS]
    except OSError:
        return None
    small_fallback: lookup.Cover | None = None
    for f in sorted(imgs, key=lambda f: LOCAL_COVERS.index(f.stem.lower())):
        try:
            raw = f.read_bytes()
        except OSError:
            continue
        c = lookup.normalise_image(raw, f"folder: {f.name}", allow_small=False)
        if c:
            return c
        if small_fallback is None:
            small_fallback = lookup.normalise_image(raw, f"folder: {f.name}", allow_small=True)
    return small_fallback


def merge(current: dict[str, str], found: dict[str, str], fill_only: bool) -> tuple[dict[str, str], set[str]]:
    """Proposed tags plus the fields that would change. With fill_only, only empty fields are filled."""
    out = dict(current)
    accept = set()
    for k in tags.ALL_FIELDS:
        new, old = (found.get(k) or "").strip(), current.get(k, "")
        if not new or new == old:
            continue
        if k == "date" and old[:4] == new[:4]:
            continue
        if k in tags.NUMERIC_FIELDS and old.lstrip("0") == new.lstrip("0"):
            continue
        out[k] = new
        if not old or not fill_only:
            accept.add(k)
    return out, accept


def _release_tags(rel: lookup.Release, rt: lookup.RTrack) -> dict[str, str]:
    return {
        "title": rt.title,
        "artist": rt.artist or rel.artist,
        "album": rel.title,
        "albumartist": rel.artist,
        "track": str(rt.number),
        "tracktotal": str(rt.total),
        "disc": str(rt.disc),
        "disctotal": str(rt.discs),
        "date": rel.year,
        "genre": rel.genre,
        "mb_trackid": rt.recording_id,
        "mb_albumid": rel.release_id,
        "mb_releasegroupid": rel.group_id,
    }


def _match_release(files: list[tags.TrackFile], hints: list[tuple[int | None, int | None, str, str]],
                   rel: lookup.Release) -> tuple[float, dict[int, tuple[dict, float]]]:
    scores = []
    for f, (h_disc, h_num, h_artist, h_title) in zip(files, hints):
        title = f.tags["title"] or h_title
        tn = f.tags["track"]
        number = int(tn) if tn.isdigit() else h_num
        dn = f.tags["disc"]
        disc = int(dn) if dn.isdigit() else h_disc
        scores.append([
            score_album_track(
                title, f.tags["artist"] or h_artist, number, f.duration, is_generic(title),
                rt.title, rt.artist, rt.number, rt.duration, disc=disc, r_disc=rt.disc,
            )
            for rt in rel.tracks
        ])
    pairs = assign(scores, CONFIDENT)
    if not pairs:
        return 0.0, {}
    avg = sum(s for _, s in pairs.values()) / len(files)
    if len(pairs) == len(files) == len(rel.tracks):
        avg = min(1.0, avg + 0.04)
    return avg, {i: (_release_tags(rel, rel.tracks[j]), s) for i, (j, s) in pairs.items()}


def identify(net: lookup.Net, folder: Path, files: list[tags.TrackFile], log=echo, status=lambda i, m: None
             ) -> tuple[list[tuple[dict, float, str, str]], bool]:
    """For each file: (found tags, confidence, source, cover url); and whether the folder is loose songs."""
    hints = [file_hints_full(f.path) for f in files]
    f_artist, f_album, f_year = folder_hints(folder)
    out: list[tuple[dict, float, str, str] | None] = [None] * len(files)
    mixed = len(files) > 1 and looks_mixed(
        folder,
        [f.tags["album"] for f in files],
        [f.tags["artist"] for f in files],
        [f.tags["albumartist"] for f in files],
        [h[2] for h in hints],
    )
    if mixed:
        log(f"'{folder.name}' looks like loose songs, so each is looked up on its own.")
    elif len(files) > 1:
        artist = (
            majority(f.tags["albumartist"] for f in files)
            or majority(f.tags["artist"] for f in files)
            or majority(h[2] for h in hints)
            or f_artist
        )
        album = majority(f.tags["album"] for f in files) or f_album
        status(0, f"Searching for the album {album or folder.name}…")
        best, mapping, url, source = 0.0, {}, "", ""
        known = majority(f.tags["mb_albumid"] for f in files)
        if known:
            rel = lookup.mb_release(net, known)
            if rel:
                best, mapping = _match_release(files, hints, rel)
                if mapping:
                    source = "MusicBrainz"
        if best < 0.85:
            song_hints = [(h[2], f.tags["title"] or h[3]) for f, h in zip(files, hints)]
            ids = [
                rid for rid in lookup.mb_release_ids(net, artist, album, song_hints, track_count=len(files))
                if rid != known
            ]
            for rid in ids[:4]:
                rel = lookup.mb_release(net, rid)
                if rel:
                    sc, m = _match_release(files, hints, rel)
                    if sc > best:
                        best, mapping, url, source = sc, m, "", "MusicBrainz"
                    if best >= 0.85:
                        break
        if best < CONFIDENT:
            rel = lookup.itunes_release(net, artist, album, track_count=len(files))
            if rel:
                sc, m = _match_release(files, hints, rel)
                if sc > best:
                    best, mapping, url, source = sc, m, rel.cover_url, "iTunes"
        for i, (found, sc) in mapping.items():
            if not found.get("date") and f_year:
                found["date"] = f_year
            out[i] = (found, sc, source, url)
        if mapping:
            matched_album = majority(m[0]["album"] for m in mapping.values())
            log(f"'{folder.name}': matched {len(mapping)}/{len(files)} tracks to {matched_album} ({source}, {best:.0%}).")

    # Single-file folders, loose folders, and any track below CONFIDENT fall through cleanly to find_song
    for i, f in enumerate(files):
        if out[i] is not None and out[i][1] >= CONFIDENT:
            continue
        status(i, f"Looking up {f.path.name}…")
        _, _, h_artist, h_title = hints[i]
        title = f.tags["title"] or h_title
        artist = f.tags["artist"] or h_artist or ("" if mixed else f_artist)
        album_hint = f.tags["album"] or ("" if mixed else f_album)
        song = lookup.find_song(
            net, title, artist, f.duration,
            allow_swap=not (f.tags["title"] and f.tags["artist"]),
            album=album_hint,
        )
        out[i] = (song.tags, song.score, song.source, song.cover_url) if song else ({}, 0.0, "", "")
    return out, mixed  # type: ignore[return-value]


def _free(target: Path, current: Path, is_dir: bool = False) -> Path:
    """target, or 'target (2)' etc. when another file or folder already has that name.
    Never splits directory names on dots (e.g. 'J. Cole - Album' -> 'J. Cole - Album (2)')."""
    if not target.exists() or os.path.normcase(str(target)) == os.path.normcase(str(current)):
        return target
    n = 2
    while True:
        if is_dir:
            cand = target.with_name(f"{target.name} ({n})")
        else:
            cand = target.with_name(f"{target.stem} ({n}){target.suffix}")
        if not cand.exists() or os.path.normcase(str(cand)) == os.path.normcase(str(current)):
            return cand
        n += 1


def rename_preview(fp: FolderPlan, opts: Options):
    """Recompute new file and folder names accurately, accounting for unchecked tracks,
    unrelated disk files/sibling folders, Windows MAX_PATH caps, and swap/chain renames."""
    # Determine which tracks will actually attempt a rename
    moving: list[tuple[TrackPlan, str]] = []
    moving_keys: set[str] = set()
    moving_lrc_keys: set[str] = set()
    stationary: set[str] = set()

    for t in fp.tracks:
        t.new_name = t.file.path.name
        if t.error or not opts.rename_files or not t.include:
            stationary.add(os.path.normcase(t.file.path.name))
            continue
        final = {**t.current, **t.changes()}
        if not final.get("title"):
            stationary.add(os.path.normcase(t.file.path.name))
            continue
        raw_name = names.render(opts.file_format, final) + t.file.path.suffix.lower()
        capped = names.cap_name(fp.folder, raw_name, is_dir=False)
        moving.append((t, capped))
        moving_keys.add(os.path.normcase(t.file.path.name))
        if t.file.lrc:
            moving_lrc_keys.add(os.path.normcase(t.file.lrc.name))

    # Include existing files on disk in fp.folder that are NOT among the moving tracks (or their .lrc sidecars)
    if opts.rename_files and fp.folder.exists():
        try:
            for entry in fp.folder.iterdir():
                k = os.path.normcase(entry.name)
                if k not in moving_keys and k not in moving_lrc_keys:
                    stationary.add(k)
        except OSError:
            pass

    taken = set(stationary)
    for t, desired in moving:
        name = desired
        ext = Path(name).suffix
        stem = name[:-len(ext)] if ext else name
        n = 2
        while os.path.normcase(name) in taken:
            cand = f"{stem} ({n}){ext}"
            name = names.cap_name(fp.folder, cand, is_dir=False)
            n += 1
        taken.add(os.path.normcase(name))
        t.new_name = name

    fp.new_folder = fp.folder.name
    if opts.rename_folder and fp.single_album and fp.folder.name.strip().lower() not in MIXED_NAMES:
        cand = names.folder_name(opts.folder_format, fp.artist, fp.album, fp.year)
        if cand:
            cand = names.cap_name(fp.folder.parent, cand, is_dir=True)
            # Check existing sibling folders on disk (is_dir=True avoids splitting on dots!)
            target = _free(fp.folder.with_name(cand), fp.folder, is_dir=True)
            fp.new_folder = target.name


def summarise(fp: FolderPlan):
    good = [t for t in fp.tracks if not t.error]
    final = [{**t.current, **t.changes()} for t in good]
    albums = {norm(f["album"]) for f in final if norm(f["album"])}
    known = {norm(f["albumartist"] or f["artist"]) for f in final if norm(f["album"])}
    strays = [f for f in final if not norm(f["album"])]
    fp.single_album = (
        not fp.mixed
        and len(albums) == 1
        and not any(norm(f["artist"]) and norm(f["artist"]) not in known for f in strays)
    )
    fp.album = majority(f["album"] for f in final) if fp.single_album else ""
    fp.artist = majority(f["albumartist"] or f["artist"] for f in final) if fp.single_album else ""
    fp.year = majority(f["date"][:4] for f in final) if fp.single_album else ""


COMPLETE = ("title", "artist", "album", "track", "date")


def needs_lookup(f: tags.TrackFile, opts: Options) -> bool:
    """With fill-only on, a song whose main tags are all there has nothing to gain from a tag lookup."""
    return not opts.fill_only or not all(f.tags.get(k) for k in COMPLETE)


def _lyrics_note_for(res: lookup.LyricsResult, had_lrc: bool) -> str:
    if res.instrumental:
        return "Instrumental"
    if res.text:
        if res.synced:
            return "Replace unsynced .lrc" if had_lrc else "New .lrc"
        return "Plain lyrics"
    return "Not found"


def plan_folder(net: lookup.Net, folder: Path, paths: list[Path], opts: Options, log=echo,
                status=lambda m: None, misses: lookup.LyricsMisses | None = None,
                covers: lookup.Covers | None = None) -> FolderPlan:
    fp = FolderPlan(folder)
    files: list[tags.TrackFile] = []
    for p in paths:
        try:
            files.append(tags.read(p))
        except Exception as exc:
            fp.tracks.append(
                TrackPlan(
                    tags.TrackFile(p, tags={k: "" for k in tags.ALL_FIELDS}),
                    {},
                    include=False,
                    error=f"Could not read: {exc}",
                )
            )
    if not files:
        fp.status, fp.note = "error", "No readable audio files"
        return fp
    if any(needs_lookup(f, opts) for f in files):
        found, fp.mixed = identify(net, folder, files, log, lambda i, m: status(m))
    else:
        found = [({}, 1.0, "tags", "") for _ in files]
        fp.mixed = len({norm(f.tags["album"]) for f in files}) > 1
    cover_cache = covers or lookup.Covers(net)
    folder_cover = local_cover(folder)
    wanted: list[tuple[TrackPlan, dict]] = []
    for f, (tagsfound, score, source, url) in zip(files, found):
        sure = score >= CONFIDENT
        proposed, accept = merge(f.tags, tagsfound, opts.fill_only) if sure else (dict(f.tags), set())
        t = TrackPlan(f, proposed, accept, score, source if sure else "")
        final = {**f.tags, **t.changes()}
        if sure or (final["album"] and final["artist"]):
            if opts.replace_cover or not f.has_cover:
                status(f"Cover art for {final['title'] or f.path.name}…")
                t.cover = cover_cache.fetch(
                    folder_cover, final["mb_albumid"], final["mb_releasegroupid"], url,
                    final["albumartist"] or final["artist"], final["album"], net=net,
                )
                t.use_cover = t.cover is not None
                t.cover_note = f"New: {t.cover.source}" if t.cover else "Not found"
            else:
                t.cover_note = "Has cover"
        else:
            t.cover_note = "Skipped (no match)"
        if not opts.lyrics:
            t.lyrics_note = "Off"
        elif f.lrc_synced:
            t.lyrics_note = "Synced .lrc"
        elif not (sure or (final["title"] and final["artist"])):
            t.lyrics_note = "Skipped (no match)"
        elif tags.is_synced(f.lyrics) and not f.lrc:
            t.lyrics_note = "Synced in tag"
        else:
            wanted.append((t, final))
        fp.tracks.append(t)
    if wanted:
        status(f"Lyrics for {len(wanted)} songs in {folder.name}…")

        def one(item):
            t, final = item
            return lookup.fetch_lyrics_ex(
                net, final["title"], final["artist"], final["album"],
                t.file.duration, misses=misses, allow_plain=opts.plain_lyrics,
            )

        with ThreadPoolExecutor(4) as pool:
            for (t, _), res in zip(wanted, pool.map(one, wanted)):
                t.lyrics = res.text
                t.use_lyrics = res.text is not None
                t.lyrics_note = _lyrics_note_for(res, bool(t.file.lrc))
    fp.tracks.sort(key=lambda t: t.file.path.name.lower())
    summarise(fp)
    rename_preview(fp, opts)
    if net.errors:
        fp.note = "Some lookups failed: " + "; ".join(net.errors[:3])
    return fp


def compute_research(net: lookup.Net, tf: tags.TrackFile, folder: Path, title: str, artist: str, album: str,
                     opts: Options, replace_lyrics: bool = False) -> tuple[dict, str]:
    """Pure off-thread computation for Fix Match. Does NOT mutate any UI-bound plan objects."""
    song = lookup.find_song(net, title.strip(), artist.strip(), tf.duration, allow_swap=False, album=album.strip())
    if song and album.strip() and song.tags.get("album") and norm(song.tags["album"]) != norm(album):
        song.tags["album"] = album.strip()
    typed = {k: v.strip() for k, v in (("title", title), ("artist", artist), ("album", album)) if v.strip()}
    found = song.tags if song else typed
    proposed, accept = merge(tf.tags, {**found, **typed}, fill_only=False)
    confidence, source = (song.score, song.source) if song else (1.0, "typed")
    changes = {k: proposed.get(k, "") for k in accept if proposed.get(k, "") != tf.tags.get(k, "")}
    final = {**tf.tags, **changes}

    covers = lookup.Covers(net)
    cover = covers.fetch(
        local_cover(folder), final["mb_albumid"], final["mb_releasegroupid"],
        song.cover_url if song else "", final["albumartist"] or final["artist"], final["album"],
    )
    use_cover = cover is not None and (opts.replace_cover or not tf.has_cover or bool(song))
    cover_note = f"New: {cover.source}" if cover else "Not found"

    lyrics_text: str | None = None
    use_lyrics = False
    lyrics_note = "Off"
    if opts.lyrics:
        if tf.lrc_synced and not replace_lyrics:
            lyrics_note = "Synced .lrc"
        else:
            res = lookup.fetch_lyrics_ex(
                net, final["title"], final["artist"], final["album"],
                tf.duration, allow_plain=opts.plain_lyrics,
            )
            lyrics_text = res.text
            use_lyrics = res.text is not None
            lyrics_note = _lyrics_note_for(res, bool(tf.lrc))

    data = {
        "proposed": proposed,
        "accept": accept,
        "confidence": confidence,
        "source": source,
        "cover": cover,
        "use_cover": use_cover,
        "cover_note": cover_note,
        "lyrics": lyrics_text,
        "use_lyrics": use_lyrics,
        "lyrics_note": lyrics_note,
    }
    summary = f"{final['artist']} – {final['title']} ({source}{f', {confidence:.0%}' if song else ''})"
    return data, summary


def apply_research_result(fp: FolderPlan, idx: int, data: dict, opts: Options) -> None:
    """Apply computed research data onto the TrackPlan (safe to call on the GUI thread)."""
    t = fp.tracks[idx]
    t.proposed = data["proposed"]
    t.accept = data["accept"]
    t.confidence = data["confidence"]
    t.source = data["source"]
    t.cover = data["cover"]
    t.use_cover = data["use_cover"]
    t.cover_note = data["cover_note"]
    t.lyrics = data["lyrics"]
    t.use_lyrics = data["use_lyrics"]
    t.lyrics_note = data["lyrics_note"]
    summarise(fp)
    rename_preview(fp, opts)


def research(net: lookup.Net, fp: FolderPlan, idx: int, title: str, artist: str, album: str,
             opts: Options, replace_lyrics: bool = False) -> str:
    """Look one track up again from what the user typed. Only changes the plan, never the file."""
    t = fp.tracks[idx]
    data, summary = compute_research(net, t.file, fp.folder, title, artist, album, opts, replace_lyrics=replace_lyrics)
    apply_research_result(fp, idx, data, opts)
    return summary


def _verify(path: Path, final: dict[str, str], changed: set[str]):
    now = tags.read(path).tags
    bad = []
    for k in changed:
        got = now.get(k, "")
        want = final.get(k, "")
        if k == "date":
            if got[:4] != want[:4]:
                bad.append(k)
        elif k in tags.NUMERIC_FIELDS:
            # Normalize manual non-digit edits like "3/12" to leading digits for comparison
            want_d = tags._digits(want)
            if got.lstrip("0") != want_d.lstrip("0"):
                bad.append(k)
        else:
            if got != want:
                bad.append(k)
    if bad:
        raise IOError("tags did not read back correctly: " + ", ".join(bad))


def _rollback_track(audio_path: Path, audio_backup: Path | None, lrc_path: Path | None,
                    lrc_backup: Path | None, lrc_created: bool, journal: jn.Journal, mark: int):
    """Best-effort atomic rollback of a single track's writes and journal entries."""
    if lrc_path is not None:
        try:
            if lrc_backup is not None and lrc_backup.exists():
                jn._retry_win(shutil.copy2, lrc_backup, lrc_path)
            elif lrc_created and lrc_path.exists():
                jn._retry_win(lrc_path.unlink)
        except OSError:
            pass
    if audio_backup is not None and audio_backup.exists():
        try:
            jn._retry_win(shutil.copy2, audio_backup, audio_path)
        except OSError:
            pass
    journal.rollback_to(mark)


def apply(fp: FolderPlan, opts: Options, journal: jn.Journal, log=echo, status=lambda m: None, cancel=None
          ) -> list[tuple[int, str, Path | None]]:
    """Write one reviewed folder with atomic per-track rollback, two-phase swap/chain rename staging,
    batched manifest writes, and safe folder rename. Returns (track index, result, new path)."""
    results_map: dict[int, tuple[str, Path | None]] = {}
    any_failed = False

    # Per-track metadata & rollback state for tracks that succeed Phase 1 and want renaming in Phase 2
    # Each item: dict with idx, orig_path, target_name, parts, audio_backup, lrc, lrc_backup, lrc_created, mark
    pending_renames: list[dict] = []

    # Phase 1: Write tags + cover + lyrics per track (atomic per track)
    for i, t in enumerate(fp.tracks):
        if cancel is not None and cancel.is_set():
            break
        if not t.has_work():
            continue
        path = t.file.path
        status(f"Writing {path.name}…")
        changes = t.changes()
        final = {**t.current, **changes}
        cover = (t.cover.data, t.cover.mime, t.cover.width, t.cover.height) if t.use_cover and t.cover else None
        lyrics = t.lyrics if t.use_lyrics and opts.embed_lyrics else None
        mark = journal.mark()
        audio_backup: Path | None = None
        lrc_backup: Path | None = None
        lrc_created = False
        lrc_target: Path | None = t.file.lrc
        try:
            with journal.batch():
                if changes or cover or lyrics:
                    audio_backup = journal.backup(path)
                    tags.write(path, final, set(changes), cover, lyrics)
                    _verify(path, final, set(changes))
                if t.use_lyrics and t.lyrics:
                    target_lrc = path.with_suffix(".lrc")
                    if target_lrc.exists():
                        lrc_backup = journal.backup(target_lrc)
                    else:
                        journal.created_file(target_lrc)
                        lrc_created = True
                    target_lrc.write_text(t.lyrics, encoding="utf-8")
                    lrc_target = target_lrc
            parts = [f"{len(changes)} tags"] if changes else []
            parts += ["cover"] if cover else []
            parts += ["lyrics"] if t.use_lyrics and t.lyrics else []
            wants_rename = bool(t.new_name and t.new_name != path.name)
            if wants_rename:
                pending_renames.append({
                    "idx": i,
                    "orig_path": path,
                    "target_name": names.cap_name(path.parent, t.new_name, is_dir=False),
                    "parts": parts,
                    "audio_backup": audio_backup,
                    "lrc": lrc_target,
                    "lrc_backup": lrc_backup,
                    "lrc_created": lrc_created,
                    "mark": mark,
                })
            else:
                results_map[i] = ("Done: " + ", ".join(parts), path)
        except Exception as exc:
            _rollback_track(path, audio_backup, lrc_target if (lrc_backup or lrc_created) else None,
                            lrc_backup, lrc_created, journal, mark)
            any_failed = True
            log(f"✗ {path.name}: {exc}")
            results_map[i] = (f"Failed: {exc}", None)

    # Phase 2: Two-phase swap/chain-safe file renaming
    if pending_renames:
        src_keys = {os.path.normcase(str(item["orig_path"])) for item in pending_renames}
        lrc_src_keys = {
            os.path.normcase(str(item["lrc"]))
            for item in pending_renames
            if item["lrc"] is not None and item["lrc"].exists()
        }
        # Identify items whose target collides with another moving track's source (swap or chain)
        needs_staging = any(
            os.path.normcase(str(item["orig_path"].with_name(item["target_name"]))) in src_keys
            and os.path.normcase(str(item["orig_path"].with_name(item["target_name"]))) != os.path.normcase(str(item["orig_path"]))
            for item in pending_renames
        )

        staged: list[dict] = []
        if needs_staging:
            # Stage all moving files (and their .lrc sidecars) to unique temp names first
            token = uuid.uuid4().hex[:6]
            for item in pending_renames:
                orig = item["orig_path"]
                tmp = orig.with_name(f".~stage_{os.getpid()}_{token}_{item['idx']}{orig.suffix}")
                lrc = item["lrc"]
                tmp_lrc = None
                try:
                    jn.move(orig, tmp)
                    if lrc is not None and lrc.exists():
                        tmp_lrc = lrc.with_name(f".~stage_{os.getpid()}_{token}_{item['idx']}.lrc")
                        jn.move(lrc, tmp_lrc)
                    item["cur_path"] = tmp
                    item["cur_lrc"] = tmp_lrc
                    staged.append(item)
                except Exception as exc:
                    # Revert temp file if moved, then roll back this track's tags/lrc
                    if tmp.exists() and not orig.exists():
                        try:
                            jn.move(tmp, orig)
                        except OSError:
                            pass
                    if tmp_lrc and tmp_lrc.exists() and lrc and not lrc.exists():
                        try:
                            jn.move(tmp_lrc, lrc)
                        except OSError:
                            pass
                    _rollback_track(
                        orig, item["audio_backup"],
                        item["lrc"] if (item["lrc_backup"] or item["lrc_created"]) else None,
                        item["lrc_backup"], item["lrc_created"], journal, item["mark"],
                    )
                    any_failed = True
                    log(f"✗ {orig.name}: {exc}")
                    results_map[item["idx"]] = (f"Failed: {exc}", None)
        else:
            for item in pending_renames:
                item["cur_path"] = item["orig_path"]
                item["cur_lrc"] = item["lrc"] if (item["lrc"] is not None and item["lrc"].exists()) else None
                staged.append(item)

        # Move each staged file to its final destination
        for item in staged:
            orig: Path = item["orig_path"]
            cur: Path = item["cur_path"]
            cur_lrc: Path | None = item["cur_lrc"]
            orig_lrc: Path | None = item["lrc"]
            desired = orig.with_name(item["target_name"])
            new_path = _free(desired, cur, is_dir=False)
            moved_audio = False
            moved_lrc = False
            new_lrc: Path | None = None
            try:
                with journal.batch():
                    jn.move(cur, new_path)
                    moved_audio = True
                    journal.renamed(orig, new_path)
                    if cur_lrc is not None and cur_lrc.exists():
                        cand_lrc = new_path.with_suffix(".lrc")
                        if (
                            not cand_lrc.exists()
                            or os.path.normcase(str(cand_lrc)) == os.path.normcase(str(cur_lrc))
                            or os.path.normcase(str(cand_lrc)) in lrc_src_keys
                        ):
                            jn.move(cur_lrc, cand_lrc)
                            moved_lrc = True
                            new_lrc = cand_lrc
                            if orig_lrc is not None:
                                journal.renamed(orig_lrc, cand_lrc)
                        else:
                            # If staged, put lrc back to orig_lrc so it isn't left with a .~stage name
                            if cur_lrc != orig_lrc and orig_lrc is not None and not orig_lrc.exists():
                                jn.move(cur_lrc, orig_lrc)
                            log(f"Kept {orig_lrc.name if orig_lrc else cur_lrc.name}: {cand_lrc.name} already exists.")
                parts = list(item["parts"]) + ["renamed"]
                results_map[item["idx"]] = ("Done: " + ", ".join(parts), new_path)
            except Exception as exc:
                # Roll back rename + tags + lrc for this failed track
                try:
                    if moved_lrc and new_lrc and new_lrc.exists() and orig_lrc and not orig_lrc.exists():
                        jn.move(new_lrc, orig_lrc)
                    elif cur_lrc and cur_lrc != orig_lrc and cur_lrc.exists() and orig_lrc and not orig_lrc.exists():
                        jn.move(cur_lrc, orig_lrc)
                except OSError:
                    pass
                try:
                    if moved_audio and new_path.exists() and not orig.exists():
                        jn.move(new_path, orig)
                    elif cur != orig and cur.exists() and not orig.exists():
                        jn.move(cur, orig)
                except OSError:
                    pass
                _rollback_track(
                    orig, item["audio_backup"],
                    orig_lrc if (item["lrc_backup"] or item["lrc_created"]) else None,
                    item["lrc_backup"], item["lrc_created"], journal, item["mark"],
                )
                any_failed = True
                log(f"✗ {orig.name}: {exc}")
                results_map[item["idx"]] = (f"Failed: {exc}", None)

    results: list[tuple[int, str, Path | None]] = [
        (i, results_map[i][0], results_map[i][1])
        for i in sorted(results_map)
    ]

    # Phase 3: Rename folder ONLY if no track failed and job was not cancelled
    if (
        not any_failed
        and opts.rename_folder
        and fp.single_album
        and fp.new_folder
        and fp.new_folder != fp.folder.name
        and not (cancel is not None and cancel.is_set())
    ):
        capped_folder = names.cap_name(fp.folder.parent, fp.new_folder, is_dir=True)
        target = _free(fp.folder.with_name(capped_folder), fp.folder, is_dir=True)
        try:
            jn.move(fp.folder, target)
            journal.renamed(fp.folder, target, is_dir=True)
            log(f"Folder renamed: {fp.folder.name} → {target.name}")
            old_folder = fp.folder
            results = [
                (i, r, (target / p.name) if p and p.parent == old_folder else p)
                for i, r, p in results
            ]
            results.append((-1, "folder", target))
        except OSError as exc:
            log(f"✗ Folder rename failed for {fp.folder.name}: {exc} (files are tagged; is a file open elsewhere?)")
    elif any_failed and opts.rename_folder and fp.single_album and fp.new_folder and fp.new_folder != fp.folder.name:
        log(f"Skipped folder rename for '{fp.folder.name}' because one or more tracks failed.")

    return results
