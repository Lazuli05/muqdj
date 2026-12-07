"""Player state: library, albums, playlists, the play queue, dual-deck crossfade, and the DJ.

Pages never call each other; they call methods here and listen to signals.
Slow work (covers, audio specs, lyrics, spectrum) runs on a thread pool and
comes back as signals, which Qt delivers on the GUI thread.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import threading
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QSettings, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QAudio, QAudioOutput, QMediaDevices, QMediaPlayer

from ..core import audio as core_audio
from ..core import media
from ..core.audio import AudioSpecs, read_audio_specs
from ..core.config import artist_names as core_artist_names
from ..core.db import Database, Playlist, TrackRow, TrackStats
from ..core.dj import DJ, DJPickReason, DJSettings
from ..core.labels import MIN_TRACKS, assign, discover_microgenres
from ..core import llm_dj
from ..core.affinity import Affinity
from ..core.search import Index, project_2d
from .loose import LooseFiles, path_key

MIXED_FOLDER_ALBUMS = 3
MAX_RECENT_DBS = 8
MAX_COVER_CACHE = 400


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


SPLIT_ARTISTS = re.compile(
    r"\s*(?:,|;|/|&|\+|\bx\b|\band\b|\bwith\b|\bfeat\b\.?|\bft\b\.?|\bfeaturing\b|\bvs\b\.?)\s*", re.I
)


def artist_names(artist: str) -> set[str]:
    names = {a.lower() for a in core_artist_names(artist or "")}
    if not names and artist:
        names = {a for a in (x.strip().lower() for x in SPLIT_ARTISTS.split(artist)) if a}
    return names


def first_genre(g: str) -> str:
    g = (g or "").replace("/", ";").replace(",", ";").split(";")[0].strip()
    return g.title() if g else "Unknown"


class CoverStore(QObject):
    """Thread-safe LRU album cover loader with disk thumbnail cache."""

    ready = Signal(str, int)

    def __init__(self, max_items: int = MAX_COVER_CACHE):
        super().__init__()
        self._lock = threading.RLock()
        self._max_items = max_items
        self._closed = False
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.images: OrderedDict[tuple[str, int], QImage] = OrderedDict()
        self.pending: set[tuple[str, int]] = set()
        self._paths: dict[int, str] = {}
        self._key_folders: dict[str, str] = {}
        self._key_tracks: dict[str, str] = {}
        root = QStandardPaths.writableLocation(QStandardPaths.CacheLocation) or str(Path.home() / ".cache")
        self.dir = Path(root) / "muqdj-covers"
        self.dir.mkdir(parents=True, exist_ok=True)

    def get(self, album: Album, size: int) -> QImage | None:
        k = (album.key, size)
        with self._lock:
            if self._closed:
                return None
            img = self.images.get(k)
            if img is not None:
                self.images.move_to_end(k)
                return img
            if k in self.pending:
                return None
            self.pending.add(k)
            first = album.track_ids[0] if album.track_ids else None
            track_path = self._paths.get(first, "") if first is not None else ""
            self._key_folders[album.key] = path_key(album.folder) if album.folder else ""
            if track_path:
                self._key_tracks[album.key] = path_key(track_path)
        try:
            self.pool.submit(self._load, album.key, album.folder, track_path, size)
        except RuntimeError:
            with self._lock:
                self.pending.discard(k)
        return None

    def set_paths(self, paths: dict[int, str]):
        with self._lock:
            self._paths = dict(paths)

    def clear(self):
        with self._lock:
            self.images.clear()
            self.pending.clear()
            self._key_folders.clear()
            self._key_tracks.clear()

    def invalidate(self, paths: list[str] | None = None):
        """Drop cached covers (and disk thumbnails) for all or specified file/folder paths."""
        if paths is None:
            with self._lock:
                keys = {k for k, _ in self.images}
                self.images.clear()
                self.pending.clear()
            for key in keys:
                self._purge_disk(key)
            return

        norm_files = {path_key(p) for p in paths if p}
        norm_dirs = {path_key(os.path.dirname(p)) for p in paths if p} | norm_files
        drop_keys: set[str] = set()
        with self._lock:
            for key, folder in list(self._key_folders.items()):
                tp = self._key_tracks.get(key, "")
                if folder in norm_dirs or tp in norm_files:
                    drop_keys.add(key)
            if not drop_keys:
                # Fallback: clear in-memory cache so updated covers always reload
                drop_keys = {k for k, _ in self.images}
            for k in list(self.images.keys()):
                if k[0] in drop_keys:
                    self.images.pop(k, None)
            for k in list(self.pending):
                if k[0] in drop_keys:
                    self.pending.discard(k)
        for key in drop_keys:
            self._purge_disk(key)

    def _purge_disk(self, key: str):
        prefix = hashlib.sha1(key.encode()).hexdigest() + "_"
        try:
            for p in self.dir.glob(prefix + "*.jpg"):
                p.unlink(missing_ok=True)
        except OSError:
            pass

    def shutdown(self):
        with self._lock:
            self._closed = True
            self.images.clear()
            self.pending.clear()
        try:
            self.pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass

    def _load(self, key: str, folder: str, track_path: str, size: int):
        with self._lock:
            if self._closed:
                return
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
                try:
                    img.save(str(cache), "JPG", 90)
                except Exception:
                    pass
        emit = False
        with self._lock:
            if not self._closed:
                self.images[(key, size)] = img
                self.images.move_to_end((key, size))
                while len(self.images) > self._max_items:
                    self.images.popitem(last=False)
                self.pending.discard((key, size))
                emit = True
        if emit:
            self.ready.emit(key, size)


class PlayerState(QObject):
    library_changed = Signal()
    playlists_changed = Signal()
    track_changed = Signal(int)
    mode_changed = Signal()
    spectrum_ready = Signal(int, object)
    lyrics_ready = Signal(int, object, object)
    audio_specs_ready = Signal(int, object)
    toast = Signal(str)
    toast_action = Signal(str, str, object)

    before_db_close = Signal()
    position_changed = Signal(int)
    duration_changed = Signal(int)
    playback_state_changed = Signal(object)
    volume_changed = Signal(float, bool)
    queue_changed = Signal()
    stats_changed = Signal()
    dj_reason_changed = Signal(object)
    dj_lookahead_changed = Signal()
    ai_dj_changed = Signal()

    navigate_album = Signal(object)
    navigate_artist = Signal(str)
    navigate_map = Signal(int)
    navigate_tagger = Signal(list)

    def __init__(self, dj_enabled: bool = True):
        super().__init__()
        self.dj_enabled = bool(dj_enabled)
        self.settings = QSettings("muqdj", "player" if dj_enabled else "player-lite")
        try:
            saved = json.loads(str(self.settings.value("dj_settings", "{}")))
        except ValueError:
            saved = {}
        self.dj_settings = DJSettings.from_dict(saved if isinstance(saved, dict) else {})
        self.db: Database | None = None
        self.folder_roots: list[str] = []
        self.index: Index | None = None
        self.dj: DJ | None = None
        self.affinity: Affinity | None = None
        self.ai_on = False
        self.ai_mood = ""
        self.ai_pool: set[int] | None = None
        self.ai_choice: dict | None = None
        self.ai_status = ""
        self._ai_worker = None
        self._ai_since = 0
        self._ai_waiting_start = False
        self.ai_mood_vec: np.ndarray | None = None
        self.tracks: dict[int, TrackRow] = {}
        self.encoded: set[int] = set()
        self.loose = LooseFiles()
        self.by_path: dict[str, int] = {}
        self.albums: list[Album] = []
        self.album_of: dict[int, Album] = {}
        self.playlists: list[Playlist] = []
        self.genre_names: list[str] = []
        self.genres_of: dict[int, list[str]] = {}
        self.track_stats: dict[int, TrackStats] = {}
        self.specs_cache: dict[int, AudioSpecs] = {}
        self.map_xy: np.ndarray = np.zeros((0, 2), np.float32)
        self.covers = CoverStore()
        self.work = ThreadPoolExecutor(max_workers=2)
        self._shutdown_flag = False

        self.queue: list[int] = []
        self._unshuffled_queue: list[int] | None = None
        self.pos = -1
        self.mode = "list"
        self.shuffle = False
        self.repeat_mode: str = str(self.settings.value("repeat_mode", "off") or "off")
        if self.repeat_mode not in ("off", "all", "one"):
            self.repeat_mode = "off"
        self.dj_on = False
        self.seed: int | None = None
        self.dj_reason: DJPickReason | None = None
        self.dj_history: list[int] = []
        self.dj_lookahead: list[tuple[int, DJPickReason]] = []
        self._dj_rejected: set[int] = set()

        self.volume: float = min(1.0, max(0.0, float(self.settings.value("volume", 0.8))))
        self.muted: bool = str(self.settings.value("muted", "false")).lower() == "true"
        self.replaygain_on: bool = str(self.settings.value("replaygain", "true")).lower() == "true"
        try:
            self.crossfade_sec: float = min(8.0, max(0.0, float(self.settings.value("crossfade_sec", 3.0))))
        except (TypeError, ValueError):
            self.crossfade_sec = 3.0

        # Dual-deck crossfade engine
        self._audios = [QAudioOutput(), QAudioOutput()]
        self._decks = [QMediaPlayer(), QMediaPlayer()]
        self._deck_rg_gain = [1.0, 1.0]
        self._deck_tid: list[int | None] = [None, None]
        self._active = 0
        self._fading = False
        self._fade_out_idx = 1
        self._fade_elapsed_ms = 0
        self._fade_total_ms = 0
        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(40)
        self._fade_timer.timeout.connect(self._fade_step)

        for idx, (deck, audio_out) in enumerate(zip(self._decks, self._audios)):
            deck.setAudioOutput(audio_out)
            deck.positionChanged.connect(lambda ms, i=idx: self._on_position(i, ms))
            deck.durationChanged.connect(lambda d, i=idx: self._on_duration(i, d))
            deck.playbackStateChanged.connect(lambda st, i=idx: self._on_playback_state(i, st))
            deck.mediaStatusChanged.connect(lambda st, i=idx: self._on_status(i, st))
            deck.errorOccurred.connect(lambda err, msg, i=idx: self._on_error(i, msg))

        self._apply_volumes()

        self._media_devices = QMediaDevices(self)
        self._out_id = b""
        self._follow_default_output(pause=False)
        self._media_devices.audioOutputsChanged.connect(self._follow_default_output)
        self._device_timer = QTimer(self)
        self._device_timer.setInterval(1500)
        self._device_timer.timeout.connect(self._follow_default_output)
        self._device_timer.start()

        # Extras generation counter & playback telemetry
        self._extras_gen = 0
        self._play_recorded_tid: int | None = None
        self._max_pos_ms = 0
        self._missing_streak = 0
        self._released_playback: tuple[int, str, int, bool] | None = None
        self._pending_seek_ms: int | None = None

    @property
    def media(self) -> QMediaPlayer:
        return self._decks[self._active]

    @property
    def audio(self) -> QAudioOutput:
        return self._audios[self._active]

    def is_playing(self) -> bool:
        return self.media.playbackState() == QMediaPlayer.PlayingState

    def position(self) -> int:
        return int(self.media.position())

    def duration(self) -> int:
        return int(self.media.duration())

    # ---- Recent DB persistence ----

    def recent_dbs(self) -> list[str]:
        raw = self.settings.value("recent_dbs", "[]")
        try:
            items = json.loads(str(raw))
        except (TypeError, ValueError):
            items = []
        if not isinstance(items, list):
            return []
        return [str(p) for p in items if isinstance(p, str) and Path(p).exists()]

    def _remember_db(self, path: str):
        resolved = str(Path(path).resolve())
        self.settings.setValue("last_db", resolved)
        rec = [p for p in self.recent_dbs() if path_key(p) != path_key(resolved)]
        rec.insert(0, resolved)
        self.settings.setValue("recent_dbs", json.dumps(rec[:MAX_RECENT_DBS]))

    def recent_folders(self) -> list[str]:
        raw = self.settings.value("recent_folders", "[]")
        try:
            items = json.loads(str(raw))
        except (TypeError, ValueError):
            items = []
        if not isinstance(items, list):
            return []
        return [str(p) for p in items if isinstance(p, str) and Path(p).is_dir()]

    def _remember_folder(self, folder: str):
        resolved = str(Path(folder).resolve())
        self.settings.setValue("last_folder", resolved)
        rec = [p for p in self.recent_folders() if path_key(p) != path_key(resolved)]
        rec.insert(0, resolved)
        self.settings.setValue("recent_folders", json.dumps(rec[:MAX_RECENT_DBS]))

    def has_library(self) -> bool:
        return self.db is not None or bool(self.folder_roots)

    def _reset_session(self):
        self._cancel_fade()
        for deck in self._decks:
            deck.stop()
            deck.setSource(QUrl())
        self._deck_tid = [None, None]
        self._extras_gen += 1
        self.before_db_close.emit()
        if self.db is not None:
            self.db.close()
            self.db = None
        self.covers.clear()
        self.specs_cache.clear()
        self.queue.clear()
        self._unshuffled_queue = None
        self.pos = -1
        self.seed = None
        self.dj_on = False
        self.dj_reason = None
        self.dj_history.clear()
        self.dj_lookahead.clear()
        self._dj_rejected.clear()
        self._play_recorded_tid = None
        self._max_pos_ms = 0
        self._missing_streak = 0

    def open_folder(self, folder: str):
        """Open a plain music folder directly (no embeddings DB required — ideal for No-DJ Player)."""
        resolved = str(Path(folder).resolve())
        if not Path(resolved).is_dir():
            raise FileNotFoundError(f"Folder not found: {folder}")
        self._reset_session()
        self.folder_roots = [resolved]
        self._remember_folder(resolved)
        self.reload()
        self.mode_changed.emit()
        self.queue_changed.emit()
        self.dj_reason_changed.emit(None)
        self.dj_lookahead_changed.emit()

    # ---- DB lifecycle ----

    def open_db(self, path: str):
        self._reset_session()
        self.folder_roots = []
        self.db = Database(path)
        self._remember_db(path)
        self.reload()
        self.mode_changed.emit()
        self.queue_changed.emit()
        self.dj_reason_changed.emit(None)
        self.dj_lookahead_changed.emit()

    def reload(self):
        db = self.db
        if db is None:
            if self.folder_roots:
                found = self.loose.find(self.folder_roots, ())
                self.tracks = {t.id: t for t in found}
                self.encoded = set()
                self.by_path = {path_key(t.path): t.id for t in self.tracks.values()}
                self.covers.set_paths({t.id: t.path for t in self.tracks.values()})
                saved_favs = set(json.loads(str(self.settings.value("local_favorites", "[]") or "[]")))
                self.track_stats = {
                    t.id: TrackStats(favorite=(path_key(t.path) in saved_favs))
                    for t in self.tracks.values()
                }
                self.index = None
                self.dj = None
                self.genre_names = []
                self.genres_of = {}
                self.map_xy = np.zeros((0, 2), np.float32)
                self._build_albums()
                # Build basic folder-mode playlists (Favorites if any)
                fav_ids = [tid for tid, st in self.track_stats.items() if st.favorite]
                self.playlists = [Playlist(-1, "Favorites", "user", fav_ids)] if fav_ids else []
                self.library_changed.emit()
                self.playlists_changed.emit()
                self.queue_changed.emit()
                self.stats_changed.emit()
                return
            self.tracks = {}
            self.encoded = set()
            self.by_path = {}
            self.albums = []
            self.album_of = {}
            self.playlists = []
            self.genre_names = []
            self.genres_of = {}
            self.track_stats = {}
            self.index = None
            self.dj = None
            self.map_xy = np.zeros((0, 2), np.float32)
            self.queue = []
            self.pos = -1
            self.seed = None
            self.dj_on = False
            self.dj_reason = None
            self.dj_history = []
            self.dj_lookahead = []
            self.library_changed.emit()
            self.playlists_changed.emit()
            self.queue_changed.emit()
            self.stats_changed.emit()
            return

        old_cur = self.current()
        old_cur_path = path_key(self.tracks[old_cur].path) if old_cur in self.tracks else None
        old_seed_path = path_key(self.tracks[self.seed].path) if self.seed in self.tracks else None

        encoded = db.tracks()
        self.encoded = {t.id for t in encoded}
        extra = self.loose.find(db.library_roots(), (t.path for t in encoded))
        self.tracks = {t.id: t for t in encoded + extra}
        self.by_path = {path_key(t.path): t.id for t in self.tracks.values()}
        self.covers.set_paths({t.id: t.path for t in self.tracks.values()})
        self.track_stats = db.track_stats()

        self.index = Index(db)
        self._build_albums()
        self._build_genres()
        self._set_playlists()
        self.affinity = self._build_affinity()
        self.dj = DJ(
            self.index,
            {i: t.artist for i, t in self.tracks.items()},
            settings=self.dj_settings,
            albums={i: t.album for i, t in self.tracks.items()},
            affinity=self.affinity,
        )
        self.map_xy = project_2d(self.affinity.context) if len(self.index) >= 3 else np.zeros((len(self.index), 2), np.float32)

        # Sanitize queue, pos, seed, history against updated tracks
        if self.queue:
            new_q: list[int] = []
            new_pos = -1
            for idx_q, tid in enumerate(self.queue):
                resolved = tid if tid in self.tracks else None
                if resolved is None and idx_q == self.pos and old_cur_path:
                    resolved = self.by_path.get(old_cur_path)
                if resolved is not None:
                    if idx_q == self.pos:
                        new_pos = len(new_q)
                    new_q.append(resolved)
            self.queue = new_q
            if not self.queue:
                self.pos = -1
            elif new_pos >= 0:
                self.pos = new_pos
            else:
                self.pos = min(max(0, self.pos), len(self.queue) - 1)
        else:
            self.pos = -1

        if self._unshuffled_queue is not None:
            self._unshuffled_queue = [t for t in self._unshuffled_queue if t in self.tracks]
            if not self._unshuffled_queue:
                self._unshuffled_queue = None

        if self.seed is not None and self.seed not in self.encoded:
            mapped = self.by_path.get(old_seed_path) if old_seed_path else None
            self.seed = mapped if mapped in self.encoded else None

        self.dj_history = [t for t in self.dj_history if t in self.tracks]
        if self.dj_on:
            for t in self.dj_history:
                if t in self.encoded:
                    self.dj.note_played(t)
            if not self.encoded:
                self.dj_on = False
                self.dj_reason = None
                self.dj_lookahead = []
            else:
                self.refresh_dj_lookahead()

        self.library_changed.emit()
        self.playlists_changed.emit()
        self.queue_changed.emit()
        self.stats_changed.emit()

    def _build_albums(self):
        groups: dict[str, list[TrackRow]] = {}
        by_name: dict[str, list[list]] = {}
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
            albums.append(
                Album(
                    key,
                    title,
                    artist,
                    min(years) if years else None,
                    genres.most_common(1)[0][0],
                    os.path.dirname(ts[0].path),
                    [t.id for t in ts],
                    sum(t.duration for t in ts),
                )
            )
        albums.sort(key=lambda a: (a.artist.lower().removeprefix("the "), a.year or 0, a.title.lower()))
        self.albums = albums
        self.album_of = {tid: a for a in albums for tid in a.track_ids}

    def _build_affinity(self) -> Affinity:
        ids = [int(t) for t in self.index.ids]
        album_key = {tid: a.key for a in self.albums for tid in a.track_ids}
        return Affinity(
            self.index.sim_vectors,
            [album_key.get(t, "") for t in ids],
            [frozenset(artist_names(self.tracks[t].artist)) if t in self.tracks else frozenset() for t in ids],
            [self.genres_of.get(t, []) for t in ids],
            [self.tracks[t].genre if t in self.tracks else "" for t in ids],
            [self.tracks[t].year if t in self.tracks else None for t in ids],
        )

    def _build_genres(self):
        if self.db is None:
            self.genre_names = []
            self.genres_of = {}
            return
        names, labels = self.db.labels("genre")
        self.genre_names = names
        self.genres_of = {}
        if not names or self.index is None or not len(self.index):
            return
        tag_genres = [self.tracks[int(tid)].genre if int(tid) in self.tracks else "" for tid in self.index.ids]
        picks = assign(self.index.vectors, labels, label_names=names, tag_genres=tag_genres)
        members: dict[str, list[int]] = {n: [] for n in names}
        for tid, gs in zip(self.index.ids, picks):
            for g in gs:
                members[names[g]].append(int(tid))
        # Discover novel microgenre scenes (e.g. EDM Trap, Hybrid Bass, Wave, Color Bass)
        # that are cohesive in MuQ-MuLan space and not already covered by standard DB labels
        artists_list = [self.tracks[int(tid)].artist if int(tid) in self.tracks else "" for tid in self.index.ids]
        micro = discover_microgenres(
            [int(t) for t in self.index.ids],
            self.index.vectors,
            tag_genres,
            names,
            min_tracks=MIN_TRACKS,
            artists=artists_list,
            existing_sets=[set(ids) for ids in members.values() if len(ids) >= MIN_TRACKS],
        )
        for mname, mids in micro.items():
            if mname not in members:
                members[mname] = mids
                if mname not in self.genre_names:
                    self.genre_names.append(mname)
        self.db.sync_genre_playlists(members, MIN_TRACKS)

    def genre_zones(self) -> dict[str, list[int]]:
        zones = {
            pl.label: [t for t in pl.track_ids if t in self.encoded]
            for pl in self.playlists
            if pl.kind == "genre" and pl.label
        }
        return {k: v for k, v in zones.items() if v}

    # ---- Playlists ----

    def _set_playlists(self):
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
            if pl.kind == "genre" and pl.label:
                for t in ids:
                    self.genres_of.setdefault(t, []).append(pl.label)

    def refresh_playlists(self):
        self._set_playlists()
        self.playlists_changed.emit()

    def _refs(self, track_ids: list[int]) -> list[int | str]:
        return [t if t in self.encoded else self.tracks[t].path for t in track_ids if t in self.tracks]

    def new_playlist(self, name: str, track_ids: list[int] | None = None) -> int | None:
        if self.db is None:
            self.toast.emit("Open a database first to create playlists")
            return None
        pid = self.db.create_playlist(name)
        if track_ids:
            self.db.add_to_playlist(pid, self._refs(track_ids))
        self.refresh_playlists()
        return pid

    def rename_playlist(self, pid: int, name: str):
        if self.db is None:
            return
        self.db.rename_playlist(pid, name)
        self.refresh_playlists()

    def duplicate_playlist(self, pid: int, new_name: str) -> int | None:
        if self.db is None:
            return None
        new_pid = self.db.duplicate_playlist(pid, new_name)
        self.refresh_playlists()
        return new_pid

    def delete_playlist(self, pid: int):
        if self.db is None:
            return
        self.db.delete_playlist(pid)
        self.refresh_playlists()

    def reorder_playlist(self, pid: int, track_ids: list[int]):
        if self.db is None:
            return
        self.db.reorder_playlist(pid, self._refs(track_ids))
        self.refresh_playlists()

    def restore_removed_from_genre_playlist(self, pid: int) -> int:
        if self.db is None:
            return 0
        count = self.db.restore_removed_from_genre_playlist(pid)
        self._build_genres()
        self.refresh_playlists()
        return count

    def add_to_playlist(self, pid: int, track_ids: list[int]):
        if self.db is None:
            self.toast.emit("Open a database first")
            return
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

    def add_to_genre(self, label_name: str, track_ids: list[int]):
        pl = next((p for p in self.playlists if p.kind == "genre" and p.label == label_name), None)
        if pl:
            self.add_to_playlist(pl.id, track_ids)

    def remove_from_playlist(self, pid: int, track_ids: list[int]):
        if self.db is None:
            return
        refs: list[int | str] = [t for t in track_ids if t in self.encoded]
        refs += [self.tracks[t].path for t in track_ids if t in self.tracks]
        self.db.remove_from_playlist(pid, refs)
        self.refresh_playlists()

    # ---- Favorites & Stats ----

    def is_favorite(self, tid: int | None) -> bool:
        if tid is None:
            return False
        st = self.track_stats.get(tid)
        return bool(st.favorite) if st else False

    def play_count(self, tid: int | None) -> int:
        if tid is None:
            return 0
        st = self.track_stats.get(tid)
        return st.play_count if st else 0

    def toggle_favorite(self, tid: int | None = None) -> bool:
        target = self.current() if tid is None else tid
        if target is None or target not in self.tracks:
            return False
        cur = self.track_stats.setdefault(target, TrackStats())
        new_val = not cur.favorite
        cur.favorite = new_val
        if self.db is not None and target in self.encoded:
            self.db.set_favorite(target, new_val)
        else:
            saved_favs = {path_key(self.tracks[k].path) for k, st in self.track_stats.items() if st.favorite and k in self.tracks}
            self.settings.setValue("local_favorites", json.dumps(sorted(saved_favs)))
            if self.db is None and self.folder_roots:
                fav_ids = [k for k, st in self.track_stats.items() if st.favorite and k in self.tracks]
                self.playlists = [Playlist(-1, "Favorites", "user", fav_ids)] if fav_ids else []
                self.playlists_changed.emit()
        self.stats_changed.emit()
        self.toast.emit(f"{'Favorited' if new_val else 'Removed favorite'}: {self.tracks[target].title}")
        return new_val

    def _record_play_completed(self, tid: int):
        if tid == self._play_recorded_tid or self.db is None or tid not in self.encoded:
            return
        self._play_recorded_tid = tid
        self.db.record_play(tid, completed=True, skipped=False)
        st = self.track_stats.setdefault(tid, TrackStats())
        st.play_count += 1
        self.stats_changed.emit()

    def _note_manual_skip(self):
        cur = self.current()
        if cur is None:
            return
        played_ms = max(self._max_pos_ms, self.position())
        if 500 < played_ms < 15_000 and cur != self._play_recorded_tid:
            if self.db is not None and cur in self.encoded:
                self.db.record_play(cur, completed=False, skipped=True)
                st = self.track_stats.setdefault(cur, TrackStats())
                st.skip_count += 1
                self.stats_changed.emit()
            if self.dj_on and self.dj is not None and cur in self.encoded:
                self.dj.note_skipped(cur)

    # ---- Queue & Playback ----

    def current(self) -> int | None:
        return self.queue[self.pos] if 0 <= self.pos < len(self.queue) else None

    def play_list(self, ids: list[int], start: int = 0, shuffle: bool = False, mode: str = "list"):
        ids = [i for i in ids if i in self.tracks]
        if not ids:
            return
        start = max(0, min(start, len(ids) - 1))
        first = ids[start]
        if shuffle:
            self._unshuffled_queue = list(ids)
            if start:
                rest = [i for i in ids if i != first]
                random.shuffle(rest)
                ids = [first] + rest
            else:
                ids = random.sample(ids, len(ids))
            start = 0
        else:
            self._unshuffled_queue = None
        self.queue, self.pos = list(ids), start
        self.shuffle, self.mode, self.dj_on = shuffle, mode, False
        self.dj_reason = None
        self.dj_lookahead = []
        self.dj_reason_changed.emit(None)
        self.dj_lookahead_changed.emit()
        self._play_current()
        self.queue_changed.emit()

    def play_album(self, album: Album, start: int = 0, shuffle: bool = False):
        self.play_list(album.track_ids, start, shuffle, "album")

    def shuffle_library(self):
        if not self.tracks:
            self.toast.emit("No tracks loaded yet")
            return
        self.play_list(list(self.tracks), 0, True, "all")

    def play_next(self, ids: list[int]):
        valid = [i for i in ids if i in self.tracks]
        if not valid:
            return
        if not self.queue or self.pos < 0:
            self.play_list(valid, 0)
            return
        insert_at = self.pos + 1
        self.queue[insert_at:insert_at] = valid
        if self._unshuffled_queue is not None:
            self._unshuffled_queue.extend(valid)
        self.queue_changed.emit()
        self.mode_changed.emit()
        self.toast.emit(f"Playing next: {self.tracks[valid[0]].title}" if len(valid) == 1 else f"Queued {len(valid)} songs next")

    def enqueue(self, ids: list[int]):
        valid = [i for i in ids if i in self.tracks]
        if not valid:
            return
        if not self.queue or self.pos < 0:
            self.play_list(valid, 0)
            return
        self.queue.extend(valid)
        if self._unshuffled_queue is not None:
            self._unshuffled_queue.extend(valid)
        self.queue_changed.emit()
        self.mode_changed.emit()
        self.toast.emit(f"Added {len(valid)} {'song' if len(valid) == 1 else 'songs'} to queue")

    def remove_from_queue(self, indices: list[int]):
        to_remove = {i for i in indices if 0 <= i < len(self.queue) and i != self.pos}
        if not to_remove:
            return
        new_q = []
        new_pos = self.pos
        for i, tid in enumerate(self.queue):
            if i in to_remove:
                if i < self.pos:
                    new_pos -= 1
            else:
                new_q.append(tid)
        self.queue = new_q
        self.pos = new_pos
        self.queue_changed.emit()
        self.mode_changed.emit()

    def move_queue_item(self, src: int, dst: int):
        if not (0 <= src < len(self.queue)) or not (0 <= dst < len(self.queue)) or src == dst:
            return
        cur_tid = self.current()
        item = self.queue.pop(src)
        self.queue.insert(dst, item)
        if src == self.pos:
            self.pos = dst
        elif src < self.pos <= dst:
            self.pos -= 1
        elif dst <= self.pos < src:
            self.pos += 1
        if cur_tid is not None and 0 <= self.pos < len(self.queue) and self.queue[self.pos] != cur_tid:
            if cur_tid in self.queue:
                self.pos = self.queue.index(cur_tid)
        self.queue_changed.emit()
        self.mode_changed.emit()

    def clear_upcoming(self):
        if self.pos < 0 or self.pos >= len(self.queue) - 1:
            return
        self.queue = self.queue[: self.pos + 1]
        self._unshuffled_queue = None
        self.queue_changed.emit()
        self.mode_changed.emit()
        self.toast.emit("Cleared upcoming queue")

    def jump_to_queue(self, index: int):
        if 0 <= index < len(self.queue):
            self.pos = index
            self._play_current()
            self.queue_changed.emit()

    def toggle_shuffle(self):
        if not self.queue or self.pos < 0:
            self.shuffle = not self.shuffle
            self.mode_changed.emit()
            return
        cur = self.current()
        if not self.shuffle:
            self._unshuffled_queue = list(self.queue)
            before = self.queue[: self.pos]
            after = self.queue[self.pos + 1 :]
            random.shuffle(after)
            self.queue = before + ([cur] if cur is not None else []) + after
            self.shuffle = True
            self.toast.emit("Shuffle on")
        else:
            if self._unshuffled_queue:
                orig = [t for t in self._unshuffled_queue if t in self.tracks]
                if cur in orig:
                    self.queue = orig
                    self.pos = orig.index(cur)
                self._unshuffled_queue = None
            self.shuffle = False
            self.toast.emit("Shuffle off")
        self.queue_changed.emit()
        self.mode_changed.emit()

    def cycle_repeat(self) -> str:
        order = ("off", "all", "one")
        self.repeat_mode = order[(order.index(self.repeat_mode) + 1) % len(order)]
        self.settings.setValue("repeat_mode", self.repeat_mode)
        self.mode_changed.emit()
        labels = {"off": "Repeat off", "all": "Repeat all", "one": "Repeat one"}
        self.toast.emit(labels[self.repeat_mode])
        return self.repeat_mode

    # ---- DJ Controls ----

    def is_encoded(self, tid: int | None) -> bool:
        return tid in self.encoded

    def _require_dj(self) -> bool:
        if not self.dj_enabled:
            return False
        if not self.encoded or self.dj is None:
            self.toast.emit("No encoded tracks yet — run the Encoder to enable the AI DJ")
            return False
        return True

    def _record_listened(self, tid: int | None):
        """Add a track to listening history ONLY once it was genuinely listened to (never skipped)."""
        if tid is None or tid not in self.encoded:
            return
        if not self.dj_history or self.dj_history[-1] != tid:
            self.dj_history.append(tid)
            if len(self.dj_history) > 48:
                self.dj_history = self.dj_history[-48:]

    def dj_button(self):
        """Nothing playing: start DJ from a random song. Playing: DJ from this song.
        Pressing it again while DJ is on turns DJ off (the current song keeps playing)."""
        if self.dj_on:
            self.dj_on = False
            self._ai_clear()
            self.dj_reason = None
            self.dj_lookahead = []
            self.mode_changed.emit()
            self.dj_reason_changed.emit(None)
            self.dj_lookahead_changed.emit()
            self.queue_changed.emit()
            return
        if not self._require_dj():
            return
        cur = self.current()
        playing = cur is not None and self.media.playbackState() != QMediaPlayer.StoppedState
        self.dj.reset()
        self.dj_history.clear()
        self._dj_rejected.clear()
        self.dj_reason = None
        if playing and cur not in self.encoded:
            seed = self.dj.random_track()
            if seed is None:
                return
            self.seed = seed
            self.queue = self.queue[: self.pos + 1] + [seed]
            self.dj_on, self.shuffle, self.mode = True, False, "dj"
            self.refresh_dj_lookahead()
            self.mode_changed.emit()
            self.queue_changed.emit()
            self.toast.emit("This song isn't encoded, so the DJ takes over after it")
        elif playing and cur is not None:
            self.seed = cur
            self.queue, self.pos = [cur], 0
            self.dj.note_played(cur)
            if self.position() >= 15_000:
                self._record_listened(cur)
            self.dj_on, self.shuffle, self.mode = True, False, "dj"
            self.refresh_dj_lookahead()
            self.mode_changed.emit()
            self.queue_changed.emit()
            self.dj_reason_changed.emit(None)
        else:
            seed = self.dj.random_track()
            if seed is not None:
                self.start_dj(seed)

    def start_dj_from(self, ids: list[int], pick_random: bool = False):
        if not self._require_dj():
            return
        ok = [i for i in ids if i in self.encoded]
        if not ok:
            self.toast.emit("None of these songs are encoded yet, so the DJ can't start from them")
            return
        self.start_dj(random.choice(ok) if pick_random else ok[0])

    def start_dj(self, seed: int | None):
        if not self._require_dj():
            return
        if seed is None or seed not in self.encoded:
            seed = self.dj.random_track()
            if seed is None:
                return
            self.toast.emit("That song isn't encoded yet, so the DJ started from a random song")
        self.dj.reset()
        self.seed = seed
        self.dj_history = []
        self.dj_reason = None
        self.queue, self.pos = [seed], 0
        self._unshuffled_queue = None
        self.dj_on, self.shuffle, self.mode = True, False, "dj"
        self._play_current()
        self.refresh_dj_lookahead()
        self.queue_changed.emit()

    def dj_reseed(self):
        cur = self.current()
        if cur is None or self.dj is None:
            self.toast.emit("Play something first, then reseed the DJ from it")
            return
        if cur not in self.encoded:
            self.toast.emit("This song isn't encoded yet, so the DJ can't use it as a seed")
            return
        self.seed = cur
        self.queue, self.pos = [cur], 0
        self.dj.note_played(cur)
        self.dj_on, self.shuffle, self.mode = True, False, "dj"
        self.refresh_dj_lookahead()
        self.mode_changed.emit()
        self.queue_changed.emit()
        self.toast.emit(f"DJ reseeded from “{self.tracks[cur].title}”")

    def dj_skip(self):
        """Jump to a brand new random seed without keeping the skipped seed in queue or history."""
        if not self._require_dj():
            return
        cur = self.current()
        if cur is not None and self.position() >= 15_000:
            self._record_listened(cur)
        self._note_manual_skip()
        seed = self.dj.random_track()
        if seed is None:
            return
        self.seed = seed
        self.dj_reason = None
        # Do NOT keep skipped DJ seeds in queue or listening history
        upcoming = self.queue[self.pos + 1 :] if self.pos >= 0 else []
        self.queue = [seed] + upcoming
        self.pos = 0
        self.dj_on, self.mode = True, "dj"
        self._play_current()
        self.refresh_dj_lookahead()
        self.queue_changed.emit()

    # ---- AI DJ (local language model steers, embeddings mix) ----

    def ai_available(self) -> bool:
        return llm_dj.available()

    def start_ai_dj(self, mood: str = ""):
        if not self._require_dj():
            return
        if not llm_dj.available():
            self.toast.emit("The AI DJ needs torch and transformers in this Python environment")
            return
        self.ai_on = True
        if mood.strip() != self.ai_mood:
            self.ai_mood_vec = None
        self.ai_mood = mood.strip()
        self.ai_pool = None
        self.ai_choice = None
        cur = self.current()
        playing = cur in self.encoded and self.media.playbackState() != QMediaPlayer.StoppedState
        if playing and not self.dj_on:
            self.dj_reseed()
        self._ai_waiting_start = not self.dj_on
        self._ai_ask()
        self.ai_dj_changed.emit()

    def stop_ai_dj(self):
        self._ai_clear()
        if self.dj_on:
            self.refresh_dj_lookahead()

    def _ai_clear(self):
        was = self.ai_on
        self.ai_on = False
        self.ai_pool = None
        self.ai_choice = None
        self._ai_waiting_start = False
        if self.dj is not None:
            self.dj.set_focus(None)
        if was:
            self.ai_status = ""
            self.ai_dj_changed.emit()

    def _ai_primary(self, tid: int) -> str:
        names = core_artist_names(self.tracks[tid].artist or "")
        return names[0] if names else ""

    def _ai_mood_scores(self) -> np.ndarray | None:
        if self.ai_mood_vec is None or not self.ai_mood or len(self.index.vectors) == 0:
            return None
        sims = self.index.vectors @ self.ai_mood_vec
        return (sims - float(np.median(sims))).astype(np.float32)

    def _ai_genres(self) -> dict[str, list[str]]:
        per: dict[str, Counter] = {}
        for t in self.encoded:
            a = self._ai_primary(t)
            for g in self.genres_of.get(t, []):
                per.setdefault(g, Counter())[a] += 1
        out: dict[str, list[str]] = {}
        for g in sorted(per, key=lambda g: -sum(per[g].values())):
            out[g] = [a for a, c in per[g].most_common(3) if a and c >= 2]
        return out

    def _ai_nearby(self, tid: int, count: int = 14) -> list[str]:
        if self.affinity is None or tid not in self.index.row:
            return []
        kin = self.affinity.kinship(self.index.row[tid])
        mood = self._ai_mood_scores()
        if mood is not None:
            kin = kin + 2.0 * mood
        best: dict[str, float] = {}
        genres: dict[str, Counter] = {}
        years: dict[str, list[int]] = {}
        for t in self.encoded:
            r = self.index.row.get(t)
            a = self._ai_primary(t)
            if r is None or not a:
                continue
            best[a] = max(best.get(a, -1.0), float(kin[r]))
            genres.setdefault(a, Counter()).update(self.genres_of.get(t, []))
            if self.tracks[t].year:
                years.setdefault(a, []).append(int(self.tracks[t].year))
        out = []
        for a in sorted(best, key=lambda a: -best[a])[:count]:
            bits = [f"{int(np.median(years[a])) // 10 * 10}s"] if a in years else []
            bits += [g for g, _ in genres[a].most_common(2)]
            out.append(f"{a} ({'; '.join(bits)})" if bits else a)
        return out

    def _ai_describe(self, tid: int) -> str:
        t = self.tracks[tid]
        bits = [f"\u201c{t.title}\u201d by {t.artist or 'unknown artist'}"]
        extra = [x for x in (t.album, str(t.year) if t.year else "") if x]
        if extra:
            bits.append(f"({', '.join(extra)})")
        gs = self.genres_of.get(tid, [])
        if gs:
            bits.append(f"[{', '.join(gs[:3])}]")
        return " ".join(bits)

    def _ai_ask(self):
        if self._ai_worker is None:
            from .ai_dj import AiDjWorker
            self._ai_worker = AiDjWorker(self)
            self._ai_worker.reply.connect(self._ai_reply)
            self._ai_worker.status.connect(self._ai_set_status)
        cur = self.current()
        live = self.dj_on and cur in self.tracks
        now = self._ai_describe(cur) if live else ""
        hist = [self._ai_describe(t) for t in self.dj_history[-6:-1] if t in self.tracks] if now else []
        nearby = self._ai_nearby(cur) if live else []
        self._ai_since = 0
        self._ai_worker.ask({"genres": self._ai_genres(), "nearby": nearby, "mood": self.ai_mood, "now": now,
                             "history": hist, "mood_vec": bool(self.ai_mood) and self.ai_mood_vec is None})
        if self._ai_worker.ready:
            self._ai_set_status("AI DJ is choosing…")

    def _ai_set_status(self, text: str):
        self.ai_status = text
        self.ai_dj_changed.emit()

    def _ai_reply(self, msg: dict):
        if not self.ai_on:
            return
        if msg.get("error"):
            self._ai_set_status(f"AI DJ error: {msg['error'][:120]}")
            return
        if "mood_vec" in msg:
            v = np.asarray(msg["mood_vec"], np.float32)
            if self.index is not None and v.shape[0] == self.index.vectors.shape[1]:
                self.ai_mood_vec = v
            return
        opening = self._ai_waiting_start
        order = [g.lower() for g in msg.get("genres", [])]
        genres = set(order)
        artists = set() if opening else {a.lower() for a in msg.get("artists", [])}
        named = {t for t in self.encoded if artists & artist_names(self.tracks[t].artist)}
        by_genre = [t for t in self.encoded - named if genres & {g.lower() for g in self.genres_of.get(t, [])}]
        lead = [t for t in by_genre if order and order[0] in {g.lower() for g in self.genres_of.get(t, [])}]
        core = named or set(lead) or set(by_genre)
        ranked = by_genre
        if core and by_genre and self.affinity is not None:
            ctx = self.affinity.context
            centre = ctx[[self.index.row[t] for t in core if t in self.index.row]].mean(0)
            sims = ctx[[self.index.row[t] for t in by_genre]] @ centre
            ranked = [by_genre[i] for i in np.argsort(-sims)]
            by_genre = ranked[:max(30, len(by_genre) // 4)]
        pool = named | set(by_genre)
        mood = self._ai_mood_scores()
        if opening and mood is not None:
            ranked = [int(self.index.ids[i]) for i in np.argsort(-mood) if int(self.index.ids[i]) in self.encoded]
            lead = ranked[:8]
            pool = set(ranked[:80])
        if len(pool) < 4:
            self._ai_set_status("AI DJ couldn't match its picks to the library, keeping the current direction")
            return
        self.ai_pool = pool
        self.ai_choice = msg
        focus = {t: 0.05 for t in named}
        if mood is not None:
            for t, r in self.index.row.items():
                focus[t] = focus.get(t, 0.0) + float(np.clip(0.6 * mood[r], -0.06, 0.06))
        self.dj.set_focus(focus)
        shown = msg.get("genres", [])[:3] + ([] if opening else msg.get("artists", [])[:3])
        note = msg.get("note") or "new direction"
        self._ai_set_status(f"{note} · {', '.join(shown)}")
        if opening:
            self._ai_waiting_start = False
            first = [t for t in ranked if t in set(lead)] or ranked
            self._ai_since = 4
            self.start_dj(random.choice(first[:10]))
        else:
            self.refresh_dj_lookahead()
        self.toast.emit(f"AI DJ: {note}")

    def _ai_tick(self):
        if not (self.ai_on and self.dj_on):
            return
        self._ai_since += 1
        left = len(self.ai_pool - self.dj.played) if self.ai_pool is not None else 99
        if self._ai_since >= 5 or left < 3:
            self._ai_ask()

    def _dj_peek_base(self) -> tuple[int | None, int | None]:
        if not self.dj_on or self.dj is None or len(self.encoded) < 2:
            return None, None
        cur = self.current()
        base = cur if cur in self.encoded else (self.seed if self.seed in self.encoded else None)
        if base is None:
            return None, None
        return base, (self.seed if self.seed in self.encoded else base)

    def _dj_avoid(self, extra: set[int]) -> set[int]:
        upcoming = set(self.queue[self.pos + 1 :]) if self.pos >= 0 else set()
        excl = upcoming | extra
        rejected = {t for t in self._dj_rejected if t in self.encoded}
        if len(self.encoded) > len(excl | rejected) + 3:
            excl |= rejected
        return excl

    def refresh_dj_lookahead(self, extra_exclude: set[int] | None = None):
        base, seed = self._dj_peek_base()
        if base is None:
            self.dj_lookahead = []
            self.dj_lookahead_changed.emit()
            return
        self.dj_lookahead = self.dj.peek_next(base, seed, count=3, exclude=self._dj_avoid(set(extra_exclude or ())),
                                              pool=self.ai_pool)
        self.dj_lookahead_changed.emit()

    def remove_dj_pick(self, tid: int):
        if not any(t == tid for t, _ in self.dj_lookahead):
            return
        self._dj_rejected.add(tid)
        keep = [(t, r) for t, r in self.dj_lookahead if t != tid]
        base, seed = self._dj_peek_base()
        if base is not None:
            start = keep[-1][0] if keep and keep[-1][0] in self.encoded else base
            more = self.dj.peek_next(start, seed, count=3 - len(keep), pool=self.ai_pool,
                                     exclude=self._dj_avoid({t for t, _ in keep} | {tid}))
            keep += more[: 3 - len(keep)]
        self.dj_lookahead = keep
        self.dj_lookahead_changed.emit()
        title = self.tracks[tid].title if tid in self.tracks else "song"
        self.toast.emit(f"DJ will skip {title}")

    def reroll_dj_lookahead(self):
        if not self.dj_on:
            return
        avoid = {tid for tid, _ in self.dj_lookahead}
        self.refresh_dj_lookahead(extra_exclude=avoid if len(self.encoded) > len(avoid) + 2 else None)
        self.toast.emit("Re-rolled upcoming DJ picks")

    def _pick_next_dj_track(self) -> tuple[int | None, DJPickReason | None]:
        if self.dj is None or not self.encoded:
            return None, None
        if len(self.encoded) == 1:
            only = next(iter(self.encoded))
            return only, None
        # Consume lookahead pick if still valid
        if self.dj_lookahead:
            tid, reason = self.dj_lookahead.pop(0)
            if tid in self.tracks and tid in self.encoded and tid != self.current():
                return tid, reason
        cur = self.current()
        seed = self.seed if self.seed in self.encoded else cur
        if cur in self.encoded:
            avoid = self._dj_avoid(set())
            return self.dj.next_with_reason(cur, seed if seed in self.encoded else cur, pool=self.ai_pool,
                                            exclude=avoid or None)
        if self.seed in self.encoded:
            return self.dj.next_with_reason(self.seed, self.seed, pool=self.ai_pool)
        return self.dj.random_track(), None

    def _can_auto_advance(self) -> bool:
        if self.current() is None:
            return False
        if self.repeat_mode == "one":
            return True
        if self.pos + 1 < len(self.queue):
            return True
        if self.dj_on and len(self.encoded) >= 2:
            return True
        if self.repeat_mode == "all" and len(self.queue) > 0:
            return True
        return False

    def _advance_queue(self, auto: bool = False) -> bool:
        """Move `self.pos` / `self.queue` to the next track. Returns True if a next track is ready."""
        cur = self.current()
        if auto and self.repeat_mode == "one" and cur is not None:
            return True
        if self.pos + 1 < len(self.queue):
            self.pos += 1
            self.dj_reason = None
            return True
        if self.dj_on and cur is not None:
            if not self.encoded or self.dj is None:
                return False
            nxt, reason = self._pick_next_dj_track()
            if nxt is None:
                return False
            # Keep only the active track + upcoming queue in DJ mode (no stale/skipped history piling up)
            self.queue = [nxt]
            self.pos = 0
            self.dj_reason = reason
            return True
        if self.repeat_mode == "all" and self.queue:
            self.pos = 0
            self.dj_reason = None
            return True
        return False

    def next(self, auto: bool = False):
        cur = self.current()
        if not auto:
            # Record in listening history ONLY if actually listened (>=15s); never record skipped songs
            if cur is not None and self.position() >= 15_000:
                self._record_listened(cur)
            self._note_manual_skip()
        elif cur is not None:
            self._record_listened(cur)
            self._record_play_completed(cur)
        if self._advance_queue(auto=auto):
            self._play_current()
            if self.dj_on:
                self.refresh_dj_lookahead()
            self.queue_changed.emit()
            self.queue_changed.emit()
        else:
            self._cancel_fade()
            self.media.stop()

    def back(self):
        if self.position() > 3000 or self.pos <= 0:
            self.seek(0)
            return
        self.pos -= 1
        self.dj_reason = None
        self._play_current()
        if self.dj_on:
            self.refresh_dj_lookahead()
        self.queue_changed.emit()

    def _follow_default_output(self, pause: bool = True):
        dev = QMediaDevices.defaultAudioOutput()
        dev_id = bytes(dev.id()) if not dev.isNull() else b""
        if dev_id == self._out_id:
            return
        first = not self._out_id
        self._out_id = dev_id
        if pause and not first and self.is_playing():
            self.pause()
            name = dev.description() if not dev.isNull() else "no output"
            self.toast.emit(f"Paused · audio switched to {name}")
        for a in self._audios:
            a.setDevice(dev)

    def pause(self):
        if self.media.playbackState() == QMediaPlayer.PlayingState:
            self.toggle()

    def toggle(self):
        if self.media.playbackState() == QMediaPlayer.PlayingState:
            if self._fading:
                self._fade_timer.stop()
                for d in self._decks:
                    if d.playbackState() == QMediaPlayer.PlayingState:
                        d.pause()
            else:
                self.media.pause()
        elif self.current() is not None:
            if self._fading:
                for d in self._decks:
                    if d.playbackState() == QMediaPlayer.PausedState:
                        d.play()
                self._fade_timer.start()
            else:
                self.media.play()
        else:
            self.dj_button()

    def stop(self):
        self._cancel_fade()
        for d in self._decks:
            d.stop()

    def seek(self, ms: int):
        ms = max(0, int(ms))
        dur = self.duration()
        if dur > 0:
            ms = min(ms, dur)
        if self._fading:
            self._finish_fade_immediately()
        self.media.setPosition(ms)

    def seek_relative(self, delta_ms: int):
        if self.current() is None:
            return
        self.seek(self.position() + delta_ms)

    # ---- Audio Settings: Perceptual Volume, Mute, ReplayGain, Crossfade ----

    def set_dj_settings(self, settings: DJSettings):
        self.dj_settings = settings
        if self.dj:
            self.dj.settings = settings
        self.settings.setValue("dj_settings", json.dumps(settings.to_dict()))
        if self.dj_on:
            self.refresh_dj_lookahead()

    def set_volume(self, v: float):
        v = min(1.0, max(0.0, float(v)))
        self.volume = v
        if v > 0 and self.muted:
            self.muted = False
            self.settings.setValue("muted", "false")
        self.settings.setValue("volume", v)
        self._apply_volumes()
        self.volume_changed.emit(self.volume, self.muted)

    def set_muted(self, muted: bool):
        self.muted = bool(muted)
        self.settings.setValue("muted", "true" if self.muted else "false")
        self._apply_volumes()
        self.volume_changed.emit(self.volume, self.muted)

    def toggle_mute(self):
        self.set_muted(not self.muted)

    def set_replaygain(self, enabled: bool):
        self.replaygain_on = bool(enabled)
        self.settings.setValue("replaygain", "true" if self.replaygain_on else "false")
        for idx, tid in enumerate(self._deck_tid):
            specs = self.specs_cache.get(tid) if tid is not None else None
            self._deck_rg_gain[idx] = self._compute_rg_gain(specs)
        self._apply_volumes()
        self.mode_changed.emit()

    def set_crossfade(self, seconds: float):
        self.crossfade_sec = min(8.0, max(0.0, round(float(seconds), 1)))
        self.settings.setValue("crossfade_sec", self.crossfade_sec)
        self.mode_changed.emit()

    def _linear_master_volume(self) -> float:
        if self.muted or self.volume <= 0.0:
            return 0.0
        return float(QAudio.convertVolume(self.volume, QAudio.LogarithmicVolumeScale, QAudio.LinearVolumeScale))

    def _compute_rg_gain(self, specs: AudioSpecs | None) -> float:
        if not self.replaygain_on or specs is None or specs.replaygain_db is None:
            return 1.0
        db = max(-15.0, min(9.0, float(specs.replaygain_db)))
        gain = 10.0 ** (db / 20.0)
        if specs.replaygain_peak and specs.replaygain_peak > 0:
            gain = min(gain, 1.0 / float(specs.replaygain_peak))
        return max(0.1, min(1.5, gain))

    def _apply_volumes(self):
        master = self._linear_master_volume()
        if self._fading and self._fade_total_ms > 0:
            t = min(1.0, max(0.0, self._fade_elapsed_ms / self._fade_total_ms))
            in_gain = math.sin(t * math.pi * 0.5)
            out_gain = math.cos(t * math.pi * 0.5)
            self._audios[self._active].setVolume(min(1.0, master * self._deck_rg_gain[self._active] * in_gain))
            self._audios[self._fade_out_idx].setVolume(
                min(1.0, master * self._deck_rg_gain[self._fade_out_idx] * out_gain)
            )
        else:
            other = 1 - self._active
            self._audios[self._active].setVolume(min(1.0, master * self._deck_rg_gain[self._active]))
            self._audios[other].setVolume(0.0)

    # ---- Crossfade & Playback Engine ----

    def _cancel_fade(self):
        if self._fading:
            self._fade_timer.stop()
            self._fading = False
            out_deck = self._decks[self._fade_out_idx]
            out_deck.stop()
            out_deck.setSource(QUrl())
            self._deck_tid[self._fade_out_idx] = None
            self._apply_volumes()

    def _finish_fade_immediately(self):
        self._cancel_fade()

    def _start_crossfade_next(self):
        cur = self.current()
        if cur is not None:
            self._record_play_completed(cur)
        if not self._advance_queue(auto=True):
            return
        tid = self.current()
        if tid is None or tid not in self.tracks:
            return
        t = self.tracks[tid]
        if not os.path.isfile(t.path):
            self._handle_missing_file(t)
            return

        self._missing_streak = 0
        self._play_recorded_tid = None
        self._max_pos_ms = 0
        if self.dj and tid in self.encoded:
            self.dj.note_played(tid)
            self._ai_tick()

        out_idx = self._active
        in_idx = 1 - self._active
        self._active = in_idx
        self._fade_out_idx = out_idx
        self._fading = True
        self._fade_elapsed_ms = 0
        self._fade_total_ms = max(200, int(self.crossfade_sec * 1000))

        self._deck_tid[in_idx] = tid
        self._deck_rg_gain[in_idx] = self._compute_rg_gain(self.specs_cache.get(tid))
        self._audios[in_idx].setVolume(0.0)
        in_deck = self._decks[in_idx]
        in_deck.stop()
        in_deck.setSource(QUrl.fromLocalFile(t.path))
        in_deck.play()
        self._fade_timer.start()

        self.track_changed.emit(tid)
        self.dj_reason_changed.emit(self.dj_reason)
        self.mode_changed.emit()
        self.queue_changed.emit()
        self.playback_state_changed.emit(in_deck.playbackState())
        if self.dj_on:
            self.refresh_dj_lookahead()
        self._submit_extras(tid, t.path)

    def _fade_step(self):
        if not self._fading:
            self._fade_timer.stop()
            return
        self._fade_elapsed_ms += self._fade_timer.interval()
        if self._fade_elapsed_ms >= self._fade_total_ms:
            self._finish_fade_immediately()
            return
        self._apply_volumes()

    def _handle_missing_file(self, t: TrackRow):
        self._missing_streak += 1
        self.toast.emit(f"Skipped missing file: {t.title}")
        limit = min(max(len(self.queue), 3), 15)
        if self._missing_streak >= limit:
            self._missing_streak = 0
            self._cancel_fade()
            self.media.stop()
            self.toast.emit("Stopped playback: multiple audio files were missing on disk")
            return
        QTimer.singleShot(0, lambda: self.next(auto=True))

    def _play_current(self, seek_ms: int | None = None, auto_play: bool = True):
        tid = self.current()
        if tid is None or tid not in self.tracks:
            return
        t = self.tracks[tid]
        if not os.path.isfile(t.path):
            self._handle_missing_file(t)
            return

        self._missing_streak = 0
        self._cancel_fade()
        self._play_recorded_tid = None
        self._max_pos_ms = 0
        if self.dj and tid in self.encoded:
            self.dj.note_played(tid)
            self._ai_tick()

        self._deck_tid[self._active] = tid
        self._deck_rg_gain[self._active] = self._compute_rg_gain(self.specs_cache.get(tid))
        self._apply_volumes()
        self._pending_seek_ms = seek_ms

        deck = self._decks[self._active]
        deck.stop()
        deck.setSource(QUrl.fromLocalFile(t.path))
        if auto_play:
            deck.play()
        else:
            deck.pause()
        self.track_changed.emit(tid)
        self.dj_reason_changed.emit(self.dj_reason)
        self.mode_changed.emit()
        self._submit_extras(tid, t.path)

    def _submit_extras(self, tid: int, path: str):
        if self._shutdown_flag:
            return
        self._extras_gen += 1
        gen = self._extras_gen
        try:
            self.work.submit(self._load_extras, gen, tid, path)
        except RuntimeError:
            pass

    def _load_extras(self, gen: int, tid: int, path: str):
        if self._shutdown_flag or gen != self._extras_gen:
            return
        # 1. Fast audio specs (ReplayGain + LCD telemetry)
        try:
            specs = read_audio_specs(path)
        except Exception:
            specs = AudioSpecs()
        if self._shutdown_flag or gen != self._extras_gen:
            return
        self.specs_cache[tid] = specs
        if self._deck_tid[self._active] == tid:
            self._deck_rg_gain[self._active] = self._compute_rg_gain(specs)
            QTimer.singleShot(0, self._apply_volumes)
        self.audio_specs_ready.emit(tid, specs)

        # 2. Fast lyrics read (delivered immediately before spectrum decode!)
        try:
            timed, plain = media.load_lyrics(path)
        except Exception:
            timed, plain = [], []
        if self._shutdown_flag or gen != self._extras_gen:
            return
        self.lyrics_ready.emit(tid, timed, plain)

        # 3. Spectrum decode (streamed + disk-cached)
        try:
            frames = media.spectrum(path)
        except Exception:
            frames = None
        if self._shutdown_flag or gen != self._extras_gen:
            return
        self.spectrum_ready.emit(tid, frames)

    # ---- Deck signal routing ----

    def _on_position(self, idx: int, ms: int):
        if idx != self._active:
            return
        if ms > self._max_pos_ms:
            self._max_pos_ms = ms
        self.position_changed.emit(ms)

        dur = int(self._decks[idx].duration())
        cur = self.current()
        if cur is not None and cur != self._play_recorded_tid:
            if ms >= 20_000 or (dur > 4_000 and ms >= dur * 0.5):
                self._record_play_completed(cur)

        # Trigger dual-deck crossfade near end of track
        if (
            not self._fading
            and self.crossfade_sec >= 0.3
            and dur > 0
            and self._decks[idx].playbackState() == QMediaPlayer.PlayingState
            and self._can_auto_advance()
        ):
            fade_ms = int(self.crossfade_sec * 1000)
            if dur > fade_ms * 2 + 2000 and 0 < (dur - ms) <= fade_ms:
                self._start_crossfade_next()

    def _on_duration(self, idx: int, dur: int):
        if idx != self._active:
            return
        self.duration_changed.emit(dur)
        if self._pending_seek_ms is not None and dur > 0:
            target = min(self._pending_seek_ms, dur)
            self._pending_seek_ms = None
            self._decks[idx].setPosition(target)

    def _on_playback_state(self, idx: int, st):
        if idx != self._active:
            return
        self.playback_state_changed.emit(st)

    def _on_status(self, idx: int, status):
        if idx == self._fade_out_idx and self._fading and status == QMediaPlayer.EndOfMedia:
            self._finish_fade_immediately()
            return
        if idx != self._active:
            return
        if status == QMediaPlayer.LoadedMedia and self._pending_seek_ms is not None:
            target = self._pending_seek_ms
            self._pending_seek_ms = None
            self._decks[idx].setPosition(target)
        elif status == QMediaPlayer.EndOfMedia:
            self.next(auto=True)

    def _on_error(self, idx: int, msg: str):
        if idx != self._active or not msg:
            return
        self.toast.emit(f"Can't play: {msg}")

    # ---- Tagger integration ----

    def release_file_if_playing(self, paths: list[str]):
        """Release QMediaPlayer file handles before Tagger writes/renames files (prevents WinError 32)."""
        norm_targets = {path_key(p) for p in paths if p}
        if not norm_targets:
            return
        cur = self.current()
        released_any = False
        for idx, deck in enumerate(self._decks):
            tid = self._deck_tid[idx]
            t = self.tracks.get(tid) if tid is not None else None
            src_local = deck.source().toLocalFile()
            match = (t is not None and path_key(t.path) in norm_targets) or (
                src_local and path_key(src_local) in norm_targets
            )
            if match:
                if idx == self._active and cur is not None and t is not None:
                    self._released_playback = (
                        cur,
                        path_key(t.path),
                        int(deck.position()),
                        deck.playbackState() == QMediaPlayer.PlayingState,
                    )
                deck.stop()
                deck.setSource(QUrl())
                released_any = True
        if released_any:
            self._cancel_fade()

    def on_tagger_applied(self, changes: list[tuple[str, str]]):
        """Sync CoverStore, DB paths/metadata, and playback after Tagger writes or undoes edits."""
        touched: list[str] = []
        remap: dict[str, str] = {}
        for item in changes or ():
            if isinstance(item, (tuple, list)) and len(item) >= 2:
                old_p, new_p = str(item[0] or ""), str(item[1] or "")
            else:
                old_p, new_p = str(item or ""), str(item or "")
            if old_p:
                touched.append(old_p)
            if new_p:
                touched.append(new_p)
            if old_p and new_p:
                remap[path_key(old_p)] = new_p

        self.covers.invalidate(touched if touched else None)
        for p in touched:
            self.loose.rows.pop(path_key(p), None)

        if self.db is not None:
            for item in changes or ():
                if isinstance(item, (tuple, list)) and len(item) >= 2:
                    old_p, new_p = str(item[0] or ""), str(item[1] or "")
                else:
                    old_p, new_p = str(item or ""), str(item or "")
                final_p = new_p or old_p
                if old_p and new_p and path_key(old_p) != path_key(new_p):
                    try:
                        self.db.rename_track_path(old_p, new_p)
                    except Exception:
                        pass
                if final_p and os.path.isfile(final_p):
                    try:
                        info = core_audio.read_info(os.path.dirname(final_p), final_p)
                        self.db.update_track_metadata(
                            final_p,
                            title=info.title,
                            artist=info.artist,
                            album=info.album,
                            genre=info.genre,
                            year=info.year,
                            track_no=info.track_no,
                            file_size=info.file_size,
                            file_mtime=info.file_mtime,
                        )
                    except Exception:
                        pass

        self.specs_cache.clear()
        self.reload()

        if self._released_playback is not None:
            _, old_key, pos_ms, was_playing = self._released_playback
            self._released_playback = None
            new_path = remap.get(old_key)
            tid = self.by_path.get(path_key(new_path)) if new_path else self.by_path.get(old_key)
            if tid is not None and tid in self.tracks:
                if tid in self.queue:
                    self.pos = self.queue.index(tid)
                else:
                    self.queue = [tid]
                    self.pos = 0
                self._play_current(seek_ms=pos_ms, auto_play=was_playing)

    def save_session(self):
        cur = self.current()
        if cur is None or cur not in self.tracks:
            return
        lo = max(0, self.pos - 200)
        window = self.queue[lo : self.pos + 300]
        data = {
            "paths": [self.tracks[i].path for i in window if i in self.tracks],
            "current": self.tracks[cur].path,
            "ms": int(self.position()),
            "mode": self.mode,
        }
        self.settings.setValue("resume", json.dumps(data))

    def restore_session(self) -> bool:
        raw = self.settings.value("resume")
        if not raw or not self.tracks:
            return False
        try:
            data = json.loads(str(raw))
        except ValueError:
            return False
        by_path = {t.path: i for i, t in self.tracks.items()}
        ids = [by_path[p] for p in data.get("paths", []) if p in by_path]
        cur = by_path.get(data.get("current"))
        if cur is None:
            return False
        if cur not in ids:
            ids = [cur]
        self.queue, self.pos = ids, ids.index(cur)
        self.mode = data.get("mode") or "list"
        if self.mode == "dj":
            self.mode = "list"
        self.shuffle, self.dj_on = False, False
        self._unshuffled_queue = None
        target = max(0, int(data.get("ms", 0)))
        self._play_current(seek_ms=target, auto_play=False)
        deck = self.media

        def settle(st):
            if st == QMediaPlayer.BufferedMedia:
                deck.mediaStatusChanged.disconnect(settle)
                if deck is self.media and abs(deck.position() - target) > 500:
                    deck.setPosition(min(target, max(0, deck.duration() - 1000)))

        if target > 0:
            deck.mediaStatusChanged.connect(settle)
        self.queue_changed.emit()
        return True

    def shutdown(self):
        """Cleanly stop audio, cancel background pools, and close the SQLite database."""
        if self._shutdown_flag:
            return
        try:
            self.save_session()
        except Exception:
            pass
        self._shutdown_flag = True
        self._extras_gen += 1
        self._cancel_fade()
        for deck in self._decks:
            try:
                deck.stop()
                deck.setSource(QUrl())
            except Exception:
                pass
        self.covers.shutdown()
        try:
            self.work.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
        self.before_db_close.emit()
        if self.db is not None:
            try:
                self.db.close()
            except Exception:
                pass
            self.db = None
