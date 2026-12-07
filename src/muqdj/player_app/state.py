"""Player state: library, albums, playlists, the play queue and the DJ.

Pages never call each other; they call methods here and listen to signals.
Slow work (covers, spectrum, lyrics) runs on a thread pool and comes back
as signals, which Qt delivers on the GUI thread.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import random
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QSettings, QStandardPaths, Qt, QUrl, Signal
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

from ..core import media
from ..core.db import Database, Playlist, TrackRow
from ..core.dj import DJ, DJSettings
from ..core.labels import MIN_TRACKS, assign
from ..core.search import Index, project_2d
from .loose import LooseFiles, path_key


MIXED_FOLDER_ALBUMS = 3


@dataclass
class Album:
    key: str
    title: str
    artist: str
    year: int | None
    genre: str
    folder: str
    track_ids: list[int] = field(default_factory=list)
    duration: float = 0.0


SPLIT_ARTISTS = re.compile(r"\s*(?:,|;|/|&|\+|\bx\b|\band\b|\bwith\b|\bfeat\b\.?|\bft\b\.?|\bfeaturing\b|\bvs\b\.?)\s*", re.I)


def artist_names(artist: str) -> set[str]:
    return {a for a in (x.strip().lower() for x in SPLIT_ARTISTS.split(artist or "")) if a}


def first_genre(g: str) -> str:
    g = (g or "").replace("/", ";").replace(",", ";").split(";")[0].strip()
    return g.title() if g else "Unknown"


class CoverStore(QObject):
    """Loads album covers off the GUI thread and keeps a small disk cache of thumbnails."""

    ready = Signal(str, int)

    def __init__(self):
        super().__init__()
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.images: dict[tuple[str, int], QImage] = {}
        self.pending: set[tuple[str, int]] = set()
        self._paths: dict[int, str] = {}
        root = QStandardPaths.writableLocation(QStandardPaths.CacheLocation) or str(Path.home() / ".cache")
        self.dir = Path(root) / "muqdj-covers"
        self.dir.mkdir(parents=True, exist_ok=True)

    def get(self, album: Album, size: int) -> QImage | None:
        k = (album.key, size)
        img = self.images.get(k)
        if img is None and k not in self.pending:
            self.pending.add(k)
            first = album.track_ids[0] if album.track_ids else None
            self.pool.submit(self._load, album.key, album.folder, self._paths.get(first, ""), size)
        return img

    def set_paths(self, paths: dict[int, str]):
        self._paths = paths

    def _load(self, key: str, folder: str, track_path: str, size: int):
        cache = self.dir / f"{hashlib.sha1(key.encode()).hexdigest()}_{size}.jpg"
        img = QImage()
        if cache.exists():
            img.load(str(cache))
        if img.isNull():
            data = media.find_cover(folder, track_path)
            if data:
                img.loadFromData(data)
            if img.isNull():
                img = QImage()
            else:
                img = img.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                if img.width() != img.height():
                    s = min(img.width(), img.height())
                    img = img.copy((img.width() - s) // 2, (img.height() - s) // 2, s, s)
                img.save(str(cache), "JPG", 90)
        self.images[(key, size)] = img
        self.pending.discard((key, size))
        self.ready.emit(key, size)


class PlayerState(QObject):
    library_changed = Signal()
    playlists_changed = Signal()
    track_changed = Signal(int)
    mode_changed = Signal()
    spectrum_ready = Signal(int, object)
    lyrics_ready = Signal(int, object, object)
    toast = Signal(str)

    def __init__(self):
        super().__init__()
        self.settings = QSettings("muqdj", "player")
        try:
            saved = json.loads(str(self.settings.value("dj_settings", "{}")))
        except ValueError:
            saved = {}
        self.dj_settings = DJSettings.from_dict(saved if isinstance(saved, dict) else {})
        self.db: Database | None = None
        self.index: Index | None = None
        self.dj: DJ | None = None
        self.tracks: dict[int, TrackRow] = {}
        self.encoded: set[int] = set()
        self.loose = LooseFiles()
        self.by_path: dict[str, int] = {}
        self.albums: list[Album] = []
        self.album_of: dict[int, Album] = {}
        self.playlists: list[Playlist] = []
        self.genre_names: list[str] = []
        self.genres_of: dict[int, list[str]] = {}
        self.map_xy: np.ndarray = np.zeros((0, 2), np.float32)
        self.covers = CoverStore()
        self.work = ThreadPoolExecutor(max_workers=2)

        self.queue: list[int] = []
        self.pos = -1
        self.mode = "list"
        self.shuffle = False
        self.dj_on = False
        self.seed: int | None = None

        self.audio = QAudioOutput()
        self.audio.setVolume(float(self.settings.value("volume", 0.8)))
        self.media = QMediaPlayer()
        self.media.setAudioOutput(self.audio)
        self.media.mediaStatusChanged.connect(self._status)
        self.media.errorOccurred.connect(lambda *_: self.toast.emit(f"Can't play: {self.media.errorString()}"))

    def open_db(self, path: str):
        if self.db is not None:
            self.db.close()
        self.db = Database(path)
        self.settings.setValue("last_db", str(Path(path).resolve()))
        self.reload()

    def reload(self):
        db = self.db
        encoded = db.tracks()
        self.encoded = {t.id for t in encoded}
        extra = self.loose.find(db.library_roots(), (t.path for t in encoded))
        self.tracks = {t.id: t for t in encoded + extra}
        self.by_path = {path_key(t.path): t.id for t in self.tracks.values()}
        self.covers.set_paths({t.id: t.path for t in self.tracks.values()})
        self.index = Index(db)
        self.dj = DJ(self.index, {i: t.artist for i, t in self.tracks.items()}, settings=self.dj_settings)
        self._build_albums()
        self._build_genres()
        self.map_xy = project_2d(self.index.vectors) if len(self.index) >= 3 else np.zeros((len(self.index), 2), np.float32)
        self._set_playlists()
        self.library_changed.emit()
        self.playlists_changed.emit()

    def _build_albums(self):
        groups: dict[str, list[TrackRow]] = {}
        by_name: dict[str, list[list[TrackRow]]] = {}
        names_in: dict[str, set[str]] = {}
        for t in self.tracks.values():
            if t.album.strip():
                names_in.setdefault(os.path.dirname(t.path).lower(), set()).add(t.album.strip().lower())
        mixed = {f for f, names in names_in.items() if len(names) >= MIXED_FOLDER_ALBUMS}
        for t in self.tracks.values():
            if not t.album.strip() or os.path.dirname(t.path).lower() in mixed:
                groups.setdefault(os.path.dirname(t.path).lower() + "|", []).append(t)
                continue
            by_name.setdefault(t.album.strip().lower(), [])
            clusters = by_name[t.album.strip().lower()]
            names = artist_names(t.artist)
            folder = os.path.dirname(t.path).lower()
            home = None
            for c in clusters:
                if names & c[0] or not names or not c[0] or folder in c[2]:
                    home = c
                    break
            if home is None:
                clusters.append([set(), [], set()])
                home = clusters[-1]
            home[0] |= names
            home[1].append(t)
            home[2].add(folder)
        for name, clusters in by_name.items():
            for k, (_, ts, _) in enumerate(clusters):
                groups[f"{name}|{k}|{sorted(artist_names(ts[0].artist))}"] = ts
        albums = []
        for key, ts in groups.items():
            if key.endswith("|"):
                ts.sort(key=lambda t: os.path.basename(t.path).lower())
            else:
                ts.sort(key=lambda t: (t.track_no if t.track_no is not None else 999, t.title.lower()))
            artists = Counter(t.artist for t in ts if t.artist)
            top, n = artists.most_common(1)[0] if artists else ("Unknown artist", 0)
            artist = top if n >= len(ts) / 2 else "Various Artists"
            folder_album = key.endswith("|")
            years = [t.year for t in ts if t.year] if not folder_album else []
            genres = Counter(first_genre(t.genre) for t in ts)
            title = Path(ts[0].path).parent.name if folder_album else ts[0].album
            albums.append(Album(key, title, artist, min(years) if years else None,
                                genres.most_common(1)[0][0], os.path.dirname(ts[0].path), [t.id for t in ts],
                                sum(t.duration for t in ts)))
        albums.sort(key=lambda a: (a.artist.lower().removeprefix("the "), a.year or 0, a.title.lower()))
        self.albums = albums
        self.album_of = {tid: a for a in albums for tid in a.track_ids}

    def _build_genres(self):
        names, labels = self.db.labels("genre")
        self.genre_names = names
        self.genres_of = {}
        if not names or not len(self.index):
            return
        picks = assign(self.index.vectors, labels)
        members: dict[str, list[int]] = {n: [] for n in names}
        for tid, gs in zip(self.index.ids, picks):
            for g in gs:
                members[names[g]].append(int(tid))
        self.db.sync_genre_playlists(members, MIN_TRACKS)

    def genre_zones(self) -> dict[str, list[int]]:
        zones = {pl.label: [t for t in pl.track_ids if t in self.encoded]
                 for pl in self.playlists if pl.kind == "genre"}
        return {k: v for k, v in zones.items() if v}

    def _set_playlists(self):
        """Playlists hold track ids for encoded songs and paths for the rest;
        turn both into this session's ids. A path whose song has since been
        encoded resolves to the encoded track."""
        self.playlists = self.db.playlists() if self.db else []
        self.genres_of = {}
        for pl in self.playlists:
            ids, seen = [], set()
            for e in pl.entries:
                tid = self.by_path.get(path_key(e)) if isinstance(e, str) else e
                if tid is not None and tid in self.tracks and tid not in seen:
                    seen.add(tid)
                    ids.append(tid)
            pl.track_ids = ids
            if pl.kind == "genre":
                for t in ids:
                    self.genres_of.setdefault(t, []).append(pl.label)

    def refresh_playlists(self):
        self._set_playlists()
        self.playlists_changed.emit()

    def _refs(self, track_ids: list[int]) -> list[int | str]:
        return [t if t in self.encoded else self.tracks[t].path for t in track_ids if t in self.tracks]

    def new_playlist(self, name: str, track_ids: list[int] | None = None) -> int:
        pid = self.db.create_playlist(name)
        if track_ids:
            self.db.add_to_playlist(pid, self._refs(track_ids))
        self.refresh_playlists()
        return pid

    def add_to_playlist(self, pid: int, track_ids: list[int]):
        pl = next((p for p in self.playlists if p.id == pid), None)
        have = set(pl.track_ids) if pl else set()
        track_ids = list(dict.fromkeys(t for t in track_ids if t in self.tracks and t not in have))
        name = pl.name if pl else "playlist"
        if not track_ids:
            self.toast.emit(f"Already in {name}")
            return
        self.db.add_to_playlist(pid, self._refs(track_ids))
        self.refresh_playlists()
        self.toast.emit(f"Added {len(track_ids)} {'song' if len(track_ids) == 1 else 'songs'} to {name}")

    def add_to_genre(self, label: str, track_ids: list[int]):
        pl = next((p for p in self.playlists if p.kind == "genre" and p.label == label), None)
        if pl:
            self.add_to_playlist(pl.id, track_ids)

    def remove_from_playlist(self, pid: int, track_ids: list[int]):
        refs = [t for t in track_ids if t in self.encoded]
        refs += [self.tracks[t].path for t in track_ids if t in self.tracks]
        self.db.remove_from_playlist(pid, refs)
        self.refresh_playlists()

    def current(self) -> int | None:
        return self.queue[self.pos] if 0 <= self.pos < len(self.queue) else None

    def play_list(self, ids: list[int], start: int = 0, shuffle: bool = False, mode: str = "list"):
        ids = [i for i in ids if i in self.tracks]
        if not ids:
            return
        first = ids[start]
        if shuffle:
            if start:
                rest = [i for i in ids if i != first]
                random.shuffle(rest)
                ids = [first] + rest
            else:
                ids = random.sample(ids, len(ids))
            start = 0
        self.queue, self.pos = list(ids), start
        self.shuffle, self.mode, self.dj_on = shuffle, mode, False
        self._play_current()

    def play_album(self, album: Album, start: int = 0, shuffle: bool = False):
        self.play_list(album.track_ids, start, shuffle, "album")

    def shuffle_library(self):
        self.play_list(list(self.tracks), 0, True, "all")

    def dj_button(self):
        """Nothing playing: start DJ from a random song. Playing: DJ from this song.
        Pressing it again while DJ is on turns DJ off (the current song keeps playing)."""
        if not self.tracks:
            return
        if self.dj_on:
            self.dj_on = False
            self.mode_changed.emit()
            return
        cur = self.current()
        playing = cur is not None and self.media.playbackState() != QMediaPlayer.StoppedState
        self.dj.reset()
        if playing and cur not in self.encoded:
            seed = self.dj.random_track()
            self.seed = seed
            self.queue = self.queue[: self.pos + 1] + [seed]
            self.dj_on, self.shuffle, self.mode = True, False, "dj"
            self.mode_changed.emit()
            self.toast.emit("This song isn't encoded, so the DJ takes over after it")
        elif playing:
            self.seed = cur
            self.queue, self.pos = [cur], 0
            self.dj.note_played(cur)
            self.dj_on, self.shuffle, self.mode = True, False, "dj"
            self.mode_changed.emit()
        else:
            self.start_dj(self.dj.random_track())

    def is_encoded(self, tid: int | None) -> bool:
        return tid in self.encoded

    def start_dj_from(self, ids: list[int], pick_random: bool = False):
        ok = [i for i in ids if i in self.encoded]
        if not ok:
            self.toast.emit("None of these songs are encoded yet, so the DJ can't start from them")
            return
        self.start_dj(random.choice(ok) if pick_random else ok[0])

    def start_dj(self, seed: int):
        if seed not in self.encoded:
            self.toast.emit("That song isn't encoded yet, so the DJ started from a random song")
            seed = self.dj.random_track()
        self.dj.reset()
        self.seed = seed
        self.queue, self.pos = [seed], 0
        self.dj_on, self.shuffle, self.mode = True, False, "dj"
        self._play_current()

    def dj_reseed(self):
        """Make the song playing now the DJ's new baseline, without interrupting it."""
        cur = self.current()
        if cur is None or self.dj is None:
            self.toast.emit("Play something first, then reseed the DJ from it")
            return
        if cur not in self.encoded:
            self.toast.emit("This song isn't encoded yet, so the DJ can't use it as a seed")
            return
        self.seed = cur
        self.queue = self.queue[: self.pos + 1]
        self.dj.note_played(cur)
        self.dj_on, self.shuffle, self.mode = True, False, "dj"
        self.mode_changed.emit()
        self.toast.emit(f"DJ reseeded from “{self.tracks[cur].title}”")

    def dj_skip(self):
        """Jump to a brand new random seed and keep DJing from there."""
        if not self.tracks:
            return
        seed = self.dj.random_track()
        self.seed = seed
        self.queue = self.queue[: self.pos + 1] + [seed]
        self.pos += 1
        self.dj_on, self.mode = True, "dj"
        self._play_current()

    def next(self):
        if self.dj_on and self.current() is not None:
            if self.pos == len(self.queue) - 1:
                cur = self.current()
                if cur in self.encoded:
                    self.queue.append(self.dj.next(cur, self.seed))
                elif self.seed in self.encoded:
                    self.queue.append(self.dj.next(self.seed, self.seed))
                else:
                    self.queue.append(self.dj.random_track())
            self.pos += 1
            self._play_current()
        elif self.pos + 1 < len(self.queue):
            self.pos += 1
            self._play_current()
        else:
            self.media.stop()

    def back(self):
        if self.media.position() > 3000 or self.pos <= 0:
            self.media.setPosition(0)
            return
        self.pos -= 1
        self._play_current()

    def toggle(self):
        if self.media.playbackState() == QMediaPlayer.PlayingState:
            self.media.pause()
        elif self.current() is not None:
            self.media.play()
        else:
            self.dj_button()

    def set_dj_settings(self, settings: DJSettings):
        self.dj_settings = settings
        if self.dj:
            self.dj.settings = settings
        self.settings.setValue("dj_settings", json.dumps(settings.to_dict()))

    def set_volume(self, v: float):
        self.audio.setVolume(v)
        self.settings.setValue("volume", v)

    def _play_current(self):
        tid = self.current()
        if tid is None:
            return
        t = self.tracks[tid]
        if self.dj:
            self.dj.note_played(tid)
        self.media.setSource(QUrl.fromLocalFile(t.path))
        self.media.play()
        self.track_changed.emit(tid)
        self.mode_changed.emit()
        self.work.submit(self._load_extras, tid, t.path)

    def _load_extras(self, tid: int, path: str):
        try:
            timed, plain = media.load_lyrics(path)
        except Exception:
            timed, plain = [], []
        self.lyrics_ready.emit(tid, timed, plain)
        try:
            frames = media.spectrum(path)
        except Exception:
            frames = None
        self.spectrum_ready.emit(tid, frames)

    def _status(self, status):
        if status == QMediaPlayer.EndOfMedia:
            self.next()
