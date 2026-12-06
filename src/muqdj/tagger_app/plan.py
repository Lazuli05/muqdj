"""Scan → identify → plan (read-only), then apply a reviewed plan with backups."""

from __future__ import annotations

import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import journal as jn
from . import lookup, names, tags
from .match import (MIXED_NAMES, assign, file_hints, folder_hints, is_generic, looks_mixed, majority, norm,
                    score_album_track)

CONFIDENT = 0.65


def echo(msg: str):
    try:
        print(msg)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode())
LOCAL_COVERS = ("cover", "folder", "front", "album", "albumart")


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
        return bool(self.include and not self.error and (self.changes() or (self.use_cover and self.cover)
                    or (self.use_lyrics and self.lyrics) or (self.new_name and self.new_name != self.file.path.name)))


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
    """Supported audio files grouped by folder."""
    groups: dict[Path, list[Path]] = defaultdict(list)
    seen = set()
    for p in map(Path, paths):
        files = [p] if p.is_file() else sorted(p.rglob("*")) if p.is_dir() else []
        for f in files:
            if f.is_file() and f.suffix.lower() in tags.SUPPORTED and not f.name.startswith(".~"):
                key = os.path.normcase(str(f.resolve()))
                if key not in seen:
                    seen.add(key)
                    groups[f.parent].append(f)
    return {k: sorted(v, key=lambda f: f.name.lower()) for k, v in sorted(groups.items(), key=lambda kv: str(kv[0]).lower())}


def local_cover(folder: Path) -> lookup.Cover | None:
    try:
        imgs = [f for f in folder.iterdir() if f.suffix.lower() in (".jpg", ".jpeg", ".png") and f.stem.lower() in LOCAL_COVERS]
    except OSError:
        return None
    for f in sorted(imgs, key=lambda f: LOCAL_COVERS.index(f.stem.lower())):
        try:
            c = lookup.normalise_image(f.read_bytes(), f"folder: {f.name}")
        except OSError:
            continue
        if c:
            return c
    return None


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
        if k in ("track", "disc", "tracktotal", "disctotal") and old.lstrip("0") == new.lstrip("0"):
            continue
        out[k] = new
        if not old or not fill_only:
            accept.add(k)
    return out, accept


def _release_tags(rel: lookup.Release, rt: lookup.RTrack) -> dict[str, str]:
    return {"title": rt.title, "artist": rt.artist or rel.artist, "album": rel.title, "albumartist": rel.artist,
            "track": str(rt.number), "tracktotal": str(rt.total), "disc": str(rt.disc), "disctotal": str(rt.discs),
            "date": rel.year, "genre": rel.genre, "mb_trackid": rt.recording_id, "mb_albumid": rel.release_id,
            "mb_releasegroupid": rel.group_id}


def _match_release(files: list[tags.TrackFile], hints, rel: lookup.Release) -> tuple[float, dict[int, tuple[dict, float]]]:
    scores = []
    for f, (num, h_artist, h_title) in zip(files, hints):
        title = f.tags["title"] or h_title
        tn = f.tags["track"]
        number = int(tn) if tn.isdigit() else num
        scores.append([score_album_track(title, f.tags["artist"] or h_artist, number, f.duration, is_generic(title),
                                         rt.title, rt.artist, rt.number, rt.duration) for rt in rel.tracks])
    pairs = assign(scores, 0.55)
    if not pairs:
        return 0.0, {}
    avg = sum(s for _, s in pairs.values()) / len(files)
    if len(pairs) == len(files) == len(rel.tracks):
        avg = min(1.0, avg + 0.04)
    return avg, {i: (_release_tags(rel, rel.tracks[j]), s) for i, (j, s) in pairs.items()}


def identify(net: lookup.Net, folder: Path, files: list[tags.TrackFile], log=echo, status=lambda i, m: None
             ) -> tuple[list[tuple[dict, float, str, str]], bool]:
    """For each file: (found tags, confidence, source, cover url); and whether the folder is loose songs."""
    hints = [file_hints(f.path) for f in files]
    f_artist, f_album, f_year = folder_hints(folder)
    out: list[tuple[dict, float, str, str] | None] = [None] * len(files)
    mixed = len(files) > 1 and looks_mixed(folder, [f.tags["album"] for f in files], [f.tags["artist"] for f in files],
                                           [f.tags["albumartist"] for f in files], [h[1] for h in hints])
    if mixed:
        log(f"'{folder.name}' looks like loose songs, so each is looked up on its own.")
    else:
        artist = majority(f.tags["albumartist"] for f in files) or majority(f.tags["artist"] for f in files) \
            or majority(h[1] for h in hints) or f_artist
        album = majority(f.tags["album"] for f in files) or f_album
        status(0, f"Searching for the album {album or folder.name}…")
        best, mapping, url = 0.0, {}, ""
        known = majority(f.tags["mb_albumid"] for f in files)
        if known:
            rel = lookup.mb_release(net, known)
            if rel:
                best, mapping = _match_release(files, hints, rel)
        if best < 0.85:
            ids = [i for i in lookup.mb_release_ids(net, artist, album, [(h[1], f.tags["title"] or h[2])
                                                                         for f, h in zip(files, hints)]) if i != known]
            for rid in ids[:3]:
                rel = lookup.mb_release(net, rid)
                if rel:
                    sc, m = _match_release(files, hints, rel)
                    if sc > best:
                        best, mapping = sc, m
                    if best >= 0.85:
                        break
        if best < CONFIDENT:
            rel = lookup.itunes_release(net, artist, album)
            if rel:
                sc, m = _match_release(files, hints, rel)
                if sc > best:
                    best, mapping, url = sc, m, rel.cover_url
        source = "iTunes" if url else "MusicBrainz"
        for i, (found, sc) in mapping.items():
            if not found.get("date") and f_year:
                found["date"] = f_year
            out[i] = (found, sc, source, url)
        if mapping:
            log(f"'{folder.name}': matched {len(mapping)}/{len(files)} tracks to {majority(m[0]['album'] for m in mapping.values())} "
                f"({source}, {best:.0%}).")
    for i, f in enumerate(files):
        if out[i] is not None and out[i][1] >= 0.55:
            continue
        status(i, f"Looking up {f.path.name}…")
        num, h_artist, h_title = hints[i]
        title = f.tags["title"] or h_title
        artist = f.tags["artist"] or h_artist or ("" if mixed else f_artist)
        song = lookup.find_song(net, title, artist, f.duration, allow_swap=not (f.tags["title"] and f.tags["artist"]))
        out[i] = (song.tags, song.score, song.source, song.cover_url) if song else ({}, 0.0, "", "")
    return out, mixed  # type: ignore[return-value]


def rename_preview(fp: FolderPlan, opts: Options):
    """Recompute new file and folder names from the proposed tags."""
    taken: set[str] = set()
    for t in fp.tracks:
        t.new_name = t.file.path.name
        if t.error or not opts.rename_files or not t.include:
            continue
        final = {**t.current, **t.changes()}
        if not final.get("title"):
            continue
        name = names.render(opts.file_format, final) + t.file.path.suffix.lower()
        stem, ext, n = Path(name).stem, Path(name).suffix, 2
        while name.lower() in taken:
            name, n = f"{stem} ({n}){ext}", n + 1
        taken.add(name.lower())
        t.new_name = name
    fp.new_folder = fp.folder.name
    if opts.rename_folder and fp.single_album and fp.folder.name.strip().lower() not in MIXED_NAMES:
        fp.new_folder = names.folder_name(opts.folder_format, fp.artist, fp.album, fp.year) or fp.folder.name


def summarise(fp: FolderPlan):
    good = [t for t in fp.tracks if not t.error]
    final = [{**t.current, **t.changes()} for t in good]
    albums = {norm(f["album"]) for f in final if norm(f["album"])}
    known = {norm(f["albumartist"] or f["artist"]) for f in final if norm(f["album"])}
    strays = [f for f in final if not norm(f["album"])]
    fp.single_album = not fp.mixed and len(albums) == 1 and not any(norm(f["artist"]) and norm(f["artist"]) not in known for f in strays)
    fp.album = majority(f["album"] for f in final) if fp.single_album else ""
    fp.artist = majority(f["albumartist"] or f["artist"] for f in final) if fp.single_album else ""
    fp.year = majority(f["date"][:4] for f in final) if fp.single_album else ""


COMPLETE = ("title", "artist", "album", "track", "date")


def needs_lookup(f: tags.TrackFile, opts: Options) -> bool:
    """With fill-only on, a song whose main tags are all there has nothing to gain from a tag lookup."""
    return not opts.fill_only or not all(f.tags.get(k) for k in COMPLETE)


def plan_folder(net: lookup.Net, folder: Path, paths: list[Path], opts: Options, log=echo,
                status=lambda m: None, misses: lookup.LyricsMisses | None = None) -> FolderPlan:
    fp = FolderPlan(folder)
    files: list[tags.TrackFile] = []
    for p in paths:
        try:
            files.append(tags.read(p))
        except Exception as exc:
            fp.tracks.append(TrackPlan(tags.TrackFile(p, tags={k: "" for k in tags.ALL_FIELDS}), {}, include=False,
                                       error=f"Could not read: {exc}"))
    if not files:
        fp.status, fp.note = "error", "No readable audio files"
        return fp
    if any(needs_lookup(f, opts) for f in files):
        found, fp.mixed = identify(net, folder, files, log, lambda i, m: status(m))
    else:
        found = [({}, 1.0, "tags", "") for _ in files]
        fp.mixed = len({norm(f.tags["album"]) for f in files}) > 1
    covers = lookup.Covers(net)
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
                t.cover = covers.fetch(folder_cover, final["mb_albumid"], final["mb_releasegroupid"], url,
                                       final["albumartist"] or final["artist"], final["album"])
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
            return lookup.fetch_lyrics(net, final["title"], final["artist"], final["album"], t.file.duration, misses)

        with ThreadPoolExecutor(4) as pool:
            for (t, _), lyr in zip(wanted, pool.map(one, wanted)):
                t.lyrics = lyr
                t.use_lyrics = lyr is not None
                t.lyrics_note = ("Replace unsynced .lrc" if t.file.lrc else "New .lrc") if lyr else "Not found"
    fp.tracks.sort(key=lambda t: t.file.path.name.lower())
    summarise(fp)
    rename_preview(fp, opts)
    if net.errors:
        fp.note = "Some lookups failed: " + "; ".join(net.errors[:3])
    return fp


def research(net: lookup.Net, fp: FolderPlan, idx: int, title: str, artist: str, album: str, opts: Options) -> str:
    """Look one track up again from what the user typed. Only changes the plan, never the file."""
    t = fp.tracks[idx]
    song = lookup.find_song(net, title.strip(), artist.strip(), t.file.duration, allow_swap=False)
    if song and album.strip() and song.tags.get("album") and norm(song.tags["album"]) != norm(album):
        song.tags["album"] = album.strip()
    typed = {k: v.strip() for k, v in (("title", title), ("artist", artist), ("album", album)) if v.strip()}
    found = song.tags if song else typed
    proposed, accept = merge(t.current, {**found, **typed}, fill_only=False)
    t.proposed, t.accept = proposed, accept
    t.confidence, t.source = (song.score, song.source) if song else (1.0, "typed")
    final = {**t.current, **t.changes()}
    covers = lookup.Covers(net)
    t.cover = covers.fetch(local_cover(fp.folder), final["mb_albumid"], final["mb_releasegroupid"],
                           song.cover_url if song else "", final["albumartist"] or final["artist"], final["album"])
    t.use_cover = t.cover is not None and (opts.replace_cover or not t.file.has_cover or bool(song))
    t.cover_note = f"New: {t.cover.source}" if t.cover else "Not found"
    if opts.lyrics:
        t.lyrics = lookup.fetch_lyrics(net, final["title"], final["artist"], final["album"], t.file.duration)
        t.use_lyrics = t.lyrics is not None
        t.lyrics_note = ("Replace .lrc" if t.file.lrc else "New .lrc") if t.lyrics else "Not found"
    summarise(fp)
    rename_preview(fp, opts)
    return f"{final['artist']} – {final['title']} ({t.source}{f', {t.confidence:.0%}' if song else ''})"


def _verify(path: Path, final: dict[str, str], changed: set[str]):
    now = tags.read(path).tags
    bad = [k for k in changed if now.get(k, "").lstrip("0") != final.get(k, "").lstrip("0")
           and not (k == "date" and now.get(k, "")[:4] == final.get(k, "")[:4])]
    if bad:
        raise IOError("tags did not read back correctly: " + ", ".join(bad))


def apply(fp: FolderPlan, opts: Options, journal: jn.Journal, log=echo, status=lambda m: None, cancel=None
          ) -> list[tuple[int, str, Path | None]]:
    """Write one reviewed folder. Each file is copied to the journal first; a failed write is
    rolled back from that copy straight away. Returns (track index, result, new path)."""
    results = []
    for i, t in enumerate(fp.tracks):
        if cancel is not None and cancel.is_set():
            break
        if not t.has_work():
            continue
        path = t.file.path
        status(f"Writing {path.name}…")
        changes = t.changes()
        final = {**t.current, **changes}
        cover = (t.cover.data, t.cover.mime) if t.use_cover and t.cover else None
        lyrics = t.lyrics if t.use_lyrics and opts.embed_lyrics else None
        try:
            if changes or cover or lyrics:
                backup = journal.backup(path)
                try:
                    tags.write(path, final, set(changes), cover, lyrics)
                    _verify(path, final, set(changes))
                except Exception:
                    import shutil

                    shutil.copy2(backup, path)
                    raise
            lrc = t.file.lrc
            if t.use_lyrics and t.lyrics:
                target = path.with_suffix(".lrc")
                if target.exists():
                    journal.backup(target)
                else:
                    journal.created_file(target)
                target.write_text(t.lyrics, encoding="utf-8")
                lrc = target
            new_path = path
            if t.new_name and t.new_name != path.name:
                new_path = _free(path.with_name(t.new_name), path)
                jn.move(path, new_path)
                journal.renamed(path, new_path)
                if lrc and lrc.exists():
                    new_lrc = new_path.with_suffix(".lrc")
                    if not new_lrc.exists() or os.path.normcase(str(new_lrc)) == os.path.normcase(str(lrc)):
                        jn.move(lrc, new_lrc)
                        journal.renamed(lrc, new_lrc)
                    else:
                        log(f"Kept {lrc.name}: {new_lrc.name} already exists.")
            parts = [f"{len(changes)} tags"] if changes else []
            parts += ["cover"] if cover else []
            parts += ["lyrics"] if t.use_lyrics and t.lyrics else []
            parts += ["renamed"] if new_path != path else []
            results.append((i, "Done: " + ", ".join(parts), new_path))
        except Exception as exc:
            log(f"✗ {path.name}: {exc}")
            results.append((i, f"Failed: {exc}", None))
    if opts.rename_folder and fp.single_album and fp.new_folder and fp.new_folder != fp.folder.name \
            and not (cancel is not None and cancel.is_set()):
        target = _free(fp.folder.with_name(fp.new_folder), fp.folder)
        try:
            jn.move(fp.folder, target)
            journal.renamed(fp.folder, target)
            log(f"Folder renamed: {fp.folder.name} → {target.name}")
            results = [(i, r, (target / p.name) if p and p.parent == fp.folder else p) for i, r, p in results]
            results.append((-1, "folder", target))
        except OSError as exc:
            log(f"✗ Folder rename failed for {fp.folder.name}: {exc} (files are tagged; is a file open elsewhere?)")
    return results


def _free(target: Path, current: Path) -> Path:
    """target, or 'target (2)' etc. when another file already has that name."""
    if not target.exists() or os.path.normcase(str(target)) == os.path.normcase(str(current)):
        return target
    n = 2
    while True:
        cand = target.with_name(f"{target.stem} ({n}){target.suffix}")
        if not cand.exists():
            return cand
        n += 1
