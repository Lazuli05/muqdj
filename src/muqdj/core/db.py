"""The .db file: a plain SQLite database any language can read.

Embeddings are stored as raw little-endian float arrays (float16 or
float32, L2-normalised) in BLOB columns, so a reader only needs SQLite and
``numpy.frombuffer`` (or a C cast) to use them. See docs/DB_FORMAT.md.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .config import LockedSettings, SAMPLE_RATE, norm_path

log = logging.getLogger("muqdj.core.db")

FORMAT_NAME = "muqdj.embeddings"
FORMAT_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS libraries (
    id       INTEGER PRIMARY KEY,
    root     TEXT NOT NULL UNIQUE,
    added_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tracks (
    id               INTEGER PRIMARY KEY,
    library_id       INTEGER REFERENCES libraries(id),
    path             TEXT NOT NULL UNIQUE,
    rel_path         TEXT NOT NULL,
    file_size        INTEGER NOT NULL,
    file_mtime       REAL NOT NULL,
    title            TEXT,
    artist           TEXT,
    album            TEXT,
    genre            TEXT,
    year             INTEGER,
    track_no         INTEGER,
    duration         REAL,
    analysed_seconds REAL,
    n_segments       INTEGER NOT NULL,
    embedding        BLOB NOT NULL,
    encoded_at       REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS segments (
    track_id  INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    idx       INTEGER NOT NULL,
    start     REAL NOT NULL,
    end       REAL NOT NULL,
    embedding BLOB NOT NULL,
    PRIMARY KEY (track_id, idx)
);
CREATE TABLE IF NOT EXISTS failures (
    path  TEXT PRIMARY KEY,
    error TEXT NOT NULL,
    at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS tracks_artist ON tracks(artist);
CREATE INDEX IF NOT EXISTS tracks_library_id ON tracks(library_id);
CREATE INDEX IF NOT EXISTS tracks_sort ON tracks(artist, album, track_no, title);
CREATE INDEX IF NOT EXISTS segments_idx_track ON segments(idx, track_id);
CREATE TABLE IF NOT EXISTS labels (
    name      TEXT PRIMARY KEY,
    kind      TEXT NOT NULL,
    prompt    TEXT NOT NULL,
    embedding BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS playlists (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    kind       TEXT NOT NULL,
    label      TEXT,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS playlist_tracks (
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    track_id    INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    position    REAL NOT NULL,
    source      TEXT NOT NULL,
    PRIMARY KEY (playlist_id, track_id)
);
CREATE INDEX IF NOT EXISTS playlist_tracks_track_id ON playlist_tracks(track_id);
CREATE TABLE IF NOT EXISTS playlist_files (
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    path        TEXT NOT NULL,
    position    REAL NOT NULL,
    source      TEXT NOT NULL,
    PRIMARY KEY (playlist_id, path)
);
CREATE TABLE IF NOT EXISTS track_stats (
    track_id    INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    play_count  INTEGER NOT NULL DEFAULT 0,
    last_played REAL NOT NULL DEFAULT 0,
    favorite    INTEGER NOT NULL DEFAULT 0,
    skip_count  INTEGER NOT NULL DEFAULT 0
);
"""


@dataclass
class Playlist:
    id: int
    name: str
    kind: str
    label: str | None
    track_ids: list[int]
    entries: list[int | str] = field(default_factory=list)


class SettingsMismatch(Exception):
    pass


class DatabaseFormatError(ValueError):
    """Raised when a SQLite file is not a supported MuQ DJ database."""


@dataclass
class TrackRow:
    id: int
    path: str
    title: str
    artist: str
    album: str
    genre: str
    year: int | None
    duration: float
    n_segments: int
    track_no: int | None = None


@dataclass
class TrackInfo:
    path: str
    rel_path: str
    library_root: str
    file_size: int
    file_mtime: float
    title: str
    artist: str
    album: str
    genre: str
    year: int | None
    track_no: int | None
    duration: float


@dataclass
class TrackStats:
    play_count: int = 0
    last_played: float = 0.0
    favorite: bool = False
    skip_count: int = 0


@dataclass
class HealthReport:
    ok: bool
    integrity: str
    tracks: int
    corrupt_embeddings: int
    nan_embeddings: int
    orphaned_segments: int
    missing_roots: list[str]
    failures: int
    notes: list[str] = field(default_factory=list)


class Database:
    def __init__(self, path: str | Path, read_only: bool = False):
        self.path = Path(path)
        self.read_only = read_only
        self._lock = threading.RLock()
        self._dtype_cache: np.dtype | None = None
        self._closed = False

        if read_only:
            uri = f"file:{self.path.as_posix()}?mode=ro"
            self.conn = sqlite3.connect(uri, uri=True, timeout=30.0, check_same_thread=False)
        else:
            self.conn = sqlite3.connect(self.path, timeout=30.0, check_same_thread=False)

        self.conn.execute("PRAGMA busy_timeout=15000")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA temp_store=MEMORY")
        self.conn.execute("PRAGMA cache_size=-32000")

        existing_tables = {
            r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if existing_tables:
            if "meta" not in existing_tables:
                self.conn.close()
                raise DatabaseFormatError(
                    f"'{self.path.name}' is a SQLite database, but not a MuQ DJ embeddings database."
                )
            fmt = self._raw_meta("format")
            ver = self._raw_meta("format_version")
            if fmt is not None and fmt != FORMAT_NAME:
                self.conn.close()
                raise DatabaseFormatError(
                    f"Unsupported database format '{fmt}' (expected '{FORMAT_NAME}')."
                )
            if ver is not None:
                try:
                    ver_num = int(ver)
                except ValueError:
                    self.conn.close()
                    raise DatabaseFormatError(f"Invalid format_version '{ver}'.")
                if ver_num > FORMAT_VERSION:
                    self.conn.close()
                    raise DatabaseFormatError(
                        f"Database format version {ver_num} is newer than this app supports (v{FORMAT_VERSION})."
                    )

        if not read_only:
            try:
                mode = self.conn.execute("PRAGMA journal_mode").fetchone()
                if not mode or str(mode[0]).lower() != "wal":
                    self.conn.execute("PRAGMA journal_mode=WAL")
            except sqlite3.OperationalError:
                pass
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.executescript(SCHEMA)
            if self._raw_meta("format") is None:
                self._set_meta({
                    "format": FORMAT_NAME,
                    "format_version": str(FORMAT_VERSION),
                    "created_at": str(time.time()),
                })
                self.conn.commit()

    def _has_table(self, name: str) -> bool:
        return self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone() is not None

    def _raw_meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                if not self.read_only:
                    self.conn.execute("PRAGMA optimize")
                    self.conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
            except sqlite3.Error:
                pass
            try:
                self.conn.close()
            except sqlite3.Error:
                pass

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *_):
        self.close()

    def meta(self, key: str) -> str | None:
        with self._lock:
            return self._raw_meta(key)

    def all_meta(self) -> dict[str, str]:
        with self._lock:
            return dict(self.conn.execute("SELECT key, value FROM meta ORDER BY key"))

    def _set_meta(self, values: dict[str, str]):
        self.conn.executemany("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", values.items())
        if "embedding_dtype" in values:
            self._dtype_cache = None

    def locked_settings(self) -> LockedSettings | None:
        with self._lock:
            m = self.all_meta()
        if "model" not in m:
            return None
        try:
            return LockedSettings(
                model_id=m["model"],
                clip_seconds=float(m.get("clip_seconds", 10.0)),
                max_clips=int(m.get("max_clips", 0)),
                max_minutes=float(m.get("max_minutes", 30.0)),
                storage_dtype=m.get("embedding_dtype", "float16"),
                store_segments=m.get("store_segments", "1") == "1",
            )
        except (TypeError, ValueError, KeyError) as e:
            raise DatabaseFormatError(f"Corrupt locked settings in meta table: {e}") from e

    def lock_settings(self, s: LockedSettings, embedding_dim: int):
        with self._lock:
            current = self.locked_settings()
            if current is not None:
                if current != s:
                    raise SettingsMismatch(
                        f"This database was encoded with:\n{current.describe()}\n\nYour settings are:\n{s.describe()}"
                    )
                return
            self._set_meta({
                "model": s.model_id,
                "clip_seconds": repr(s.clip_seconds),
                "max_clips": str(s.max_clips),
                "max_minutes": repr(s.max_minutes),
                "embedding_dtype": s.storage_dtype,
                "embedding_dim": str(embedding_dim),
                "byte_order": "little",
                "normalized": "l2",
                "similarity": "cosine",
                "sample_rate": str(SAMPLE_RATE),
                "store_segments": "1" if s.store_segments else "0",
            })
            self.conn.commit()

    @property
    def dtype(self) -> np.dtype:
        with self._lock:
            if self._dtype_cache is None:
                name = self._raw_meta("embedding_dtype") or "float32"
                self._dtype_cache = np.dtype(name).newbyteorder("<")
            return self._dtype_cache

    def known_files(self) -> dict[str, tuple[int, float]]:
        with self._lock:
            return {p: (s, m) for p, s, m in self.conn.execute("SELECT path, file_size, file_mtime FROM tracks")}

    def known_files_normalized(self) -> dict[str, tuple[int, float]]:
        """Normalized-path lookup map (case-insensitive on Windows)."""
        with self._lock:
            return {
                norm_path(p): (s, m)
                for p, s, m in self.conn.execute("SELECT path, file_size, file_mtime FROM tracks")
            }

    def library_id(self, root: str) -> int:
        with self._lock:
            abs_root = os.path.abspath(root)
            want = norm_path(abs_root)
            for rid, existing_root in self.conn.execute("SELECT id, root FROM libraries"):
                if norm_path(existing_root) == want:
                    return rid
            return self.conn.execute(
                "INSERT INTO libraries(root, added_at) VALUES(?, ?)", (abs_root, time.time())
            ).lastrowid

    def _find_track_id_by_path(self, path: str) -> int | None:
        row = self.conn.execute("SELECT id FROM tracks WHERE path=?", (path,)).fetchone()
        if row:
            return int(row[0])
        want = norm_path(path)
        for tid, existing in self.conn.execute("SELECT id, path FROM tracks"):
            if norm_path(existing) == want:
                return int(tid)
        return None

    def write_track(
        self,
        info: TrackInfo,
        embedding: np.ndarray,
        segments: list[tuple[float, float, np.ndarray]],
        analysed: float,
    ) -> int:
        """Insert or update a track in place.

        Updating an existing row preserves ``tracks.id``, user playlists,
        genre playlist suppressions, and ``track_stats``.
        """
        if not np.isfinite(embedding).all():
            raise ValueError("Cannot store non-finite track embedding")
        for _, _, v in segments:
            if not np.isfinite(v).all():
                raise ValueError("Cannot store non-finite segment embedding")

        dt = self.dtype
        abs_path = os.path.abspath(info.path)
        now = time.time()
        emb_bytes = np.asarray(embedding, dtype=np.float32).astype(dt).tobytes()

        with self._lock, self.conn:
            lib_id = self.library_id(info.library_root)
            # Clear matching failure rows (exact or case-folded on Windows)
            self.conn.execute("DELETE FROM failures WHERE path=?", (abs_path,))
            norm_p = norm_path(abs_path)
            stale_failures = [
                (fp,) for (fp,) in self.conn.execute("SELECT path FROM failures")
                if norm_path(fp) == norm_p
            ]
            if stale_failures:
                self.conn.executemany("DELETE FROM failures WHERE path=?", stale_failures)

            existing_id = self._find_track_id_by_path(abs_path)
            if existing_id is not None:
                track_id = existing_id
                self.conn.execute(
                    """UPDATE tracks SET library_id=?, path=?, rel_path=?, file_size=?, file_mtime=?,
                       title=?, artist=?, album=?, genre=?, year=?, track_no=?, duration=?,
                       analysed_seconds=?, n_segments=?, embedding=?, encoded_at=?
                       WHERE id=?""",
                    (
                        lib_id, abs_path, info.rel_path, info.file_size, info.file_mtime,
                        info.title, info.artist, info.album, info.genre, info.year, info.track_no,
                        info.duration, analysed, len(segments), emb_bytes, now, track_id,
                    ),
                )
                self.conn.execute("DELETE FROM segments WHERE track_id=?", (track_id,))
            else:
                track_id = int(self.conn.execute(
                    """INSERT INTO tracks(library_id, path, rel_path, file_size, file_mtime, title, artist, album, genre,
                       year, track_no, duration, analysed_seconds, n_segments, embedding, encoded_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        lib_id, abs_path, info.rel_path, info.file_size, info.file_mtime,
                        info.title, info.artist, info.album, info.genre, info.year, info.track_no,
                        info.duration, analysed, len(segments), emb_bytes, now,
                    ),
                ).lastrowid)
                # Promote any playlist_files entries for this newly encoded path into playlist_tracks
                self._promote_playlist_files(abs_path, track_id)

            if segments:
                self.conn.executemany(
                    "INSERT INTO segments(track_id, idx, start, end, embedding) VALUES(?,?,?,?,?)",
                    [(track_id, i, s, e, np.asarray(v, dtype=np.float32).astype(dt).tobytes())
                     for i, (s, e, v) in enumerate(segments)],
                )
        return track_id

    def _promote_playlist_files(self, abs_path: str, track_id: int):
        want = norm_path(abs_path)
        rows = self.conn.execute("SELECT playlist_id, path, position, source FROM playlist_files").fetchall()
        for pid, fpath, pos, src in rows:
            if norm_path(fpath) == want:
                self.conn.execute(
                    "INSERT OR IGNORE INTO playlist_tracks(playlist_id, track_id, position, source) VALUES(?,?,?,?)",
                    (pid, track_id, pos, src),
                )
                self.conn.execute("DELETE FROM playlist_files WHERE playlist_id=? AND path=?", (pid, fpath))

    def update_track_metadata(
        self,
        path: str,
        *,
        title: str | None = None,
        artist: str | None = None,
        album: str | None = None,
        genre: str | None = None,
        year: int | None = None,
        track_no: int | None = None,
        file_size: int | None = None,
        file_mtime: float | None = None,
    ) -> bool:
        """Update cached tag metadata in-place (e.g. after Tagger writes tags)."""
        with self._lock, self.conn:
            tid = self._find_track_id_by_path(path)
            if tid is None:
                return False
            updates = []
            vals = []
            for col, val in (
                ("title", title),
                ("artist", artist),
                ("album", album),
                ("genre", genre),
                ("year", year),
                ("track_no", track_no),
                ("file_size", file_size),
                ("file_mtime", file_mtime),
            ):
                if val is not None:
                    updates.append(f"{col}=?")
                    vals.append(val)
            if not updates:
                return True
            vals.append(tid)
            self.conn.execute(f"UPDATE tracks SET {', '.join(updates)} WHERE id=?", vals)
            return True

    def rename_track_path(self, old_path: str, new_path: str) -> bool:
        """Update a track's stored path (and playlist_files/failures) after file rename."""
        abs_new = os.path.abspath(new_path)
        with self._lock, self.conn:
            tid = self._find_track_id_by_path(old_path)
            changed = False
            if tid is not None:
                row = self.conn.execute(
                    "SELECT l.root FROM tracks t LEFT JOIN libraries l ON t.library_id = l.id WHERE t.id=?",
                    (tid,),
                ).fetchone()
                rel = None
                if row and row[0]:
                    try:
                        rel = os.path.relpath(abs_new, row[0]).replace("\\", "/")
                    except ValueError:
                        rel = None
                st = None
                try:
                    st = os.stat(abs_new)
                except OSError:
                    pass
                if rel is not None and st is not None:
                    self.conn.execute(
                        "UPDATE tracks SET path=?, rel_path=?, file_size=?, file_mtime=? WHERE id=?",
                        (abs_new, rel, st.st_size, st.st_mtime, tid),
                    )
                elif rel is not None:
                    self.conn.execute("UPDATE tracks SET path=?, rel_path=? WHERE id=?", (abs_new, rel, tid))
                else:
                    self.conn.execute("UPDATE tracks SET path=? WHERE id=?", (abs_new, tid))
                changed = True
            want_old = norm_path(old_path)
            for pid, fpath in self.conn.execute("SELECT playlist_id, path FROM playlist_files").fetchall():
                if norm_path(fpath) == want_old:
                    self.conn.execute(
                        "UPDATE OR REPLACE playlist_files SET path=? WHERE playlist_id=? AND path=?",
                        (abs_new, pid, fpath),
                    )
                    changed = True
            return changed

    def library_roots(self) -> list[str]:
        with self._lock:
            return [r for (r,) in self.conn.execute("SELECT root FROM libraries ORDER BY id")]

    def write_failure(self, path: str, error: str):
        abs_path = os.path.abspath(path)
        with self._lock, self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO failures(path, error, at) VALUES(?,?,?)",
                (abs_path, error, time.time()),
            )

    def clear_failures(self, paths: list[str] | None = None) -> int:
        with self._lock, self.conn:
            if paths is None:
                n = self.conn.execute("SELECT COUNT(*) FROM failures").fetchone()[0]
                self.conn.execute("DELETE FROM failures")
                return int(n)
            norms = {norm_path(p) for p in paths}
            to_del = [(fp,) for (fp,) in self.conn.execute("SELECT path FROM failures") if norm_path(fp) in norms]
            self.conn.executemany("DELETE FROM failures WHERE path=?", to_del)
            return len(to_del)

    def tracks(self) -> list[TrackRow]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT id, path, title, artist, album, genre, year, duration, n_segments, track_no FROM tracks "
                "ORDER BY artist, album, track_no, title"
            ).fetchall()
        return [
            TrackRow(r[0], r[1], r[2] or "", r[3] or "", r[4] or "", r[5] or "", r[6], r[7] or 0.0, r[8], r[9])
            for r in rows
        ]

    def _expected_blob_bytes(self) -> tuple[int, np.dtype]:
        dt = self.dtype
        dim = int(self._raw_meta("embedding_dim") or 0)
        return dim * dt.itemsize, dt

    def track_embeddings(self) -> tuple[np.ndarray, np.ndarray]:
        with self._lock:
            rows = self.conn.execute("SELECT id, embedding FROM tracks ORDER BY id").fetchall()
            expected_bytes, dt = self._expected_blob_bytes()
            dim = int(self._raw_meta("embedding_dim") or 0)
        if not rows:
            return np.zeros(0, np.int64), np.zeros((0, dim), np.float32)

        if expected_bytes <= 0:
            expected_bytes = len(rows[0][1])
            dim = expected_bytes // dt.itemsize

        valid_ids: list[int] = []
        valid_blobs: list[bytes] = []
        for tid, blob in rows:
            if not blob or len(blob) != expected_bytes:
                log.warning("Skipping track %s with invalid embedding size (%s != %s)", tid, len(blob or b""), expected_bytes)
                continue
            valid_ids.append(int(tid))
            valid_blobs.append(blob)

        if not valid_ids:
            return np.zeros(0, np.int64), np.zeros((0, dim), np.float32)

        mat = np.empty((len(valid_ids), dim), dtype=np.float32)
        for i, blob in enumerate(valid_blobs):
            v = np.frombuffer(blob, dtype=dt).astype(np.float32, copy=False)
            if not np.isfinite(v).all():
                log.warning("Sanitizing non-finite embedding on track %s", valid_ids[i])
                v = np.nan_to_num(v, nan=0.0, posinf=0.0, neginf=0.0)
            mat[i] = v
        return np.array(valid_ids, np.int64), mat

    def edge_segments(self, which: str) -> tuple[np.ndarray, np.ndarray]:
        if which not in ("first", "last"):
            raise ValueError(f"which must be 'first' or 'last', got {which!r}")
        agg = "MIN" if which == "first" else "MAX"
        with self._lock:
            rows = self.conn.execute(
                f"""SELECT s.track_id, s.embedding FROM segments s
                    JOIN (SELECT track_id, {agg}(idx) AS i FROM segments GROUP BY track_id) e
                    ON s.track_id = e.track_id AND s.idx = e.i ORDER BY s.track_id ASC"""
            ).fetchall()
            expected_bytes, dt = self._expected_blob_bytes()
        if not rows:
            return np.zeros(0, np.int64), np.zeros((0, 0), np.float32)
        if expected_bytes <= 0:
            expected_bytes = len(rows[0][1])
        dim = expected_bytes // dt.itemsize

        valid_ids: list[int] = []
        valid_blobs: list[bytes] = []
        for tid, blob in rows:
            if not blob or len(blob) != expected_bytes:
                continue
            valid_ids.append(int(tid))
            valid_blobs.append(blob)
        if not valid_ids:
            return np.zeros(0, np.int64), np.zeros((0, dim), np.float32)

        mat = np.empty((len(valid_ids), dim), dtype=np.float32)
        for i, blob in enumerate(valid_blobs):
            v = np.frombuffer(blob, dtype=dt).astype(np.float32, copy=False)
            if not np.isfinite(v).all():
                v = np.nan_to_num(v, nan=0.0, posinf=0.0, neginf=0.0)
            mat[i] = v
        return np.array(valid_ids, np.int64), mat

    def segments_of(self, track_id: int) -> list[tuple[float, float, np.ndarray]]:
        with self._lock:
            dt = self.dtype
            expected_bytes, _ = self._expected_blob_bytes()
            rows = self.conn.execute(
                "SELECT start, end, embedding FROM segments WHERE track_id=? ORDER BY idx", (track_id,)
            ).fetchall()
        out = []
        for s, e, b in rows:
            if expected_bytes and len(b) != expected_bytes:
                continue
            out.append((s, e, np.frombuffer(b, dt).astype(np.float32)))
        return out

    def failures(self) -> list[tuple[str, str]]:
        with self._lock:
            if not self._has_table("failures"):
                return []
            return list(self.conn.execute("SELECT path, error FROM failures ORDER BY at DESC"))

    def stats(self) -> dict[str, float]:
        with self._lock:
            one = lambda q: self.conn.execute(q).fetchone()[0]
            return {
                "tracks": one("SELECT COUNT(*) FROM tracks") if self._has_table("tracks") else 0,
                "segments": one("SELECT COUNT(*) FROM segments") if self._has_table("segments") else 0,
                "failures": one("SELECT COUNT(*) FROM failures") if self._has_table("failures") else 0,
                "libraries": one("SELECT COUNT(*) FROM libraries") if self._has_table("libraries") else 0,
                "hours": ((one("SELECT COALESCE(SUM(duration), 0) FROM tracks") or 0) / 3600) if self._has_table("tracks") else 0.0,
            }

    def remove_missing(self, dry_run: bool = False, skip_unmounted: bool = True) -> int:
        """Delete tracks (and failures) whose files no longer exist on disk.

        When ``skip_unmounted`` is True, tracks belonging to a library root
        that does not currently exist (e.g. an unplugged external drive or
        offline NAS) are preserved so temporary disconnects never wipe the DB.
        """
        with self._lock:
            roots = dict(self.conn.execute("SELECT id, root FROM libraries").fetchall())
            mounted = {lid: Path(r).exists() for lid, r in roots.items()}
            rows = self.conn.execute("SELECT path, library_id FROM tracks").fetchall()
            gone_tracks: list[tuple[str]] = []
            for path, lid in rows:
                if skip_unmounted and lid in mounted and not mounted[lid]:
                    continue
                if not Path(path).exists():
                    gone_tracks.append((path,))
            gone_failures = [
                (fp,) for (fp,) in self.conn.execute("SELECT path FROM failures").fetchall()
                if not Path(fp).exists()
            ]
            if dry_run:
                return len(gone_tracks)
            with self.conn:
                if gone_tracks:
                    self.conn.executemany("DELETE FROM tracks WHERE path=?", gone_tracks)
                if gone_failures:
                    self.conn.executemany("DELETE FROM failures WHERE path=?", gone_failures)
            return len(gone_tracks)

    def relink_library(self, old_root: str, new_root: str) -> int:
        """Remap a moved library folder using stored ``rel_path`` values."""
        abs_new = os.path.abspath(new_root)
        want_old = norm_path(old_root)
        with self._lock, self.conn:
            lib_row = None
            for lid, root in self.conn.execute("SELECT id, root FROM libraries").fetchall():
                if norm_path(root) == want_old:
                    lib_row = (lid, root)
                    break
            if lib_row is None:
                raise KeyError(f"Library root not found in database: {old_root}")
            lid, _ = lib_row

            # Check if new_root already exists as another library id
            existing_new = None
            for other_id, root in self.conn.execute("SELECT id, root FROM libraries").fetchall():
                if other_id != lid and norm_path(root) == norm_path(abs_new):
                    existing_new = other_id
                    break

            tracks = self.conn.execute(
                "SELECT id, path, rel_path FROM tracks WHERE library_id=?", (lid,)
            ).fetchall()
            updated = 0
            target_lid = existing_new if existing_new is not None else lid
            for tid, old_path, rel_path in tracks:
                rel_os = rel_path.replace("/", os.sep)
                new_path = os.path.abspath(os.path.join(abs_new, rel_os))
                self.conn.execute(
                    "UPDATE tracks SET library_id=?, path=? WHERE id=?",
                    (target_lid, new_path, tid),
                )
                updated += 1
            if existing_new is not None:
                self.conn.execute("DELETE FROM libraries WHERE id=?", (lid,))
            else:
                self.conn.execute("UPDATE libraries SET root=? WHERE id=?", (abs_new, lid))
            return updated

    def backup_to(self, dest: str | Path) -> Path:
        """Create a WAL-safe online snapshot of the database."""
        dest_path = Path(dest)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            dst_conn = sqlite3.connect(dest_path)
            try:
                self.conn.backup(dst_conn)
            finally:
                dst_conn.close()
        return dest_path

    def health_check(self) -> HealthReport:
        """Run SQLite integrity + embedding/segment/root sanity diagnostics."""
        with self._lock:
            integrity_rows = self.conn.execute("PRAGMA quick_check").fetchall()
            integrity = "; ".join(r[0] for r in integrity_rows)
            expected_bytes, dt = self._expected_blob_bytes()
            rows = self.conn.execute("SELECT id, embedding FROM tracks").fetchall()
            corrupt = 0
            nans = 0
            for _, blob in rows:
                if not blob or (expected_bytes and len(blob) != expected_bytes):
                    corrupt += 1
                    continue
                v = np.frombuffer(blob, dtype=dt)
                if not np.isfinite(v).all():
                    nans += 1
            orphaned = int(self.conn.execute(
                "SELECT COUNT(*) FROM segments s LEFT JOIN tracks t ON s.track_id = t.id WHERE t.id IS NULL"
            ).fetchone()[0])
            missing_roots = [
                r for (r,) in self.conn.execute("SELECT root FROM libraries").fetchall()
                if not Path(r).exists()
            ]
            failures = int(self.conn.execute("SELECT COUNT(*) FROM failures").fetchone()[0])

        notes: list[str] = []
        if integrity.lower() != "ok":
            notes.append(f"SQLite integrity check failed: {integrity}")
        if corrupt:
            notes.append(f"{corrupt} track(s) have invalid embedding byte length.")
        if nans:
            notes.append(f"{nans} track(s) contain NaN/Inf embedding values.")
        if orphaned:
            notes.append(f"{orphaned} orphaned segment row(s) without a parent track.")
        if missing_roots:
            notes.append(f"{len(missing_roots)} library root(s) are currently unreachable.")
        if failures:
            notes.append(f"{failures} failed file(s) recorded from prior encode runs.")

        ok = integrity.lower() == "ok" and corrupt == 0 and nans == 0 and orphaned == 0
        return HealthReport(
            ok=ok,
            integrity=integrity,
            tracks=len(rows),
            corrupt_embeddings=corrupt,
            nan_embeddings=nans,
            orphaned_segments=orphaned,
            missing_roots=missing_roots,
            failures=failures,
            notes=notes,
        )

    def write_labels(self, kind: str, labels: list[tuple[str, str, np.ndarray]]):
        dt = self.dtype
        with self._lock, self.conn:
            self.conn.execute("DELETE FROM labels WHERE kind=?", (kind,))
            self.conn.executemany(
                "INSERT INTO labels(name, kind, prompt, embedding) VALUES(?,?,?,?)",
                [(n, kind, p, np.asarray(v, dtype=np.float32).astype(dt).tobytes()) for n, p, v in labels],
            )

    def labels(self, kind: str = "genre") -> tuple[list[str], np.ndarray]:
        with self._lock:
            if not self._has_table("labels"):
                return [], np.zeros((0, 0), np.float32)
            dt = self.dtype
            expected_bytes, _ = self._expected_blob_bytes()
            rows = self.conn.execute(
                "SELECT name, embedding FROM labels WHERE kind=? ORDER BY rowid", (kind,)
            ).fetchall()
        if not rows:
            return [], np.zeros((0, 0), np.float32)
        names: list[str] = []
        vecs: list[np.ndarray] = []
        for name, blob in rows:
            if not blob or (expected_bytes and len(blob) != expected_bytes):
                continue
            v = np.frombuffer(blob, dt).astype(np.float32)
            if np.isfinite(v).all():
                names.append(name)
                vecs.append(v)
        if not vecs:
            return [], np.zeros((0, 0), np.float32)
        return names, np.stack(vecs)

    def playlists(self) -> list[Playlist]:
        with self._lock:
            if not self._has_table("playlists"):
                return []
            has_files = self._has_table("playlist_files")
            out = []
            for pid, name, kind, label in self.conn.execute(
                "SELECT id, name, kind, label FROM playlists ORDER BY kind DESC, name COLLATE NOCASE"
            ).fetchall():
                if has_files:
                    rows = self.conn.execute(
                        "SELECT position, track_id FROM playlist_tracks WHERE playlist_id=? AND source!='removed' "
                        "UNION ALL SELECT position, path FROM playlist_files WHERE playlist_id=? AND source!='removed' "
                        "ORDER BY 1",
                        (pid, pid),
                    ).fetchall()
                else:
                    rows = self.conn.execute(
                        "SELECT position, track_id FROM playlist_tracks WHERE playlist_id=? AND source!='removed' "
                        "ORDER BY 1",
                        (pid,),
                    ).fetchall()
                entries = [r for _, r in rows]
                out.append(Playlist(pid, name, kind, label, [e for e in entries if isinstance(e, int)], entries))
            return out

    def create_playlist(self, name: str, kind: str = "user", label: str | None = None) -> int:
        with self._lock, self.conn:
            return int(self.conn.execute(
                "INSERT INTO playlists(name, kind, label, created_at) VALUES(?,?,?,?)",
                (name, kind, label, time.time()),
            ).lastrowid)

    def rename_playlist(self, pid: int, name: str):
        with self._lock, self.conn:
            self.conn.execute("UPDATE playlists SET name=? WHERE id=?", (name, pid))

    def delete_playlist(self, pid: int):
        with self._lock, self.conn:
            self.conn.execute("DELETE FROM playlists WHERE id=?", (pid,))

    def duplicate_playlist(self, pid: int, new_name: str) -> int:
        with self._lock, self.conn:
            new_pid = int(self.conn.execute(
                "INSERT INTO playlists(name, kind, label, created_at) VALUES(?,?,?,?)",
                (new_name, "user", None, time.time()),
            ).lastrowid)
            self.conn.execute(
                "INSERT INTO playlist_tracks(playlist_id, track_id, position, source) "
                "SELECT ?, track_id, position, 'manual' FROM playlist_tracks WHERE playlist_id=? AND source!='removed'",
                (new_pid, pid),
            )
            self.conn.execute(
                "INSERT INTO playlist_files(playlist_id, path, position, source) "
                "SELECT ?, path, position, 'manual' FROM playlist_files WHERE playlist_id=? AND source!='removed'",
                (new_pid, pid),
            )
            return new_pid

    def add_to_playlist(self, pid: int, items: list[int | str], source: str = "manual"):
        """Items are track ids, or file paths for songs that aren't encoded."""
        with self._lock, self.conn:
            end = self.conn.execute(
                "SELECT COALESCE(MAX(p), 0) FROM (SELECT MAX(position) AS p FROM playlist_tracks WHERE playlist_id=? "
                "UNION ALL SELECT MAX(position) FROM playlist_files WHERE playlist_id=?)",
                (pid, pid),
            ).fetchone()[0]
            for i, item in enumerate(items):
                table, col = ("playlist_files", "path") if isinstance(item, str) else ("playlist_tracks", "track_id")
                self.conn.execute(
                    f"INSERT INTO {table}(playlist_id, {col}, position, source) VALUES(?,?,?,?) "
                    f"ON CONFLICT(playlist_id, {col}) DO UPDATE SET source=excluded.source",
                    (pid, item, end + i + 1, source),
                )

    def remove_from_playlist(self, pid: int, items: list[int | str]):
        with self._lock, self.conn:
            kind = self.conn.execute("SELECT kind FROM playlists WHERE id=?", (pid,)).fetchone()
            for item in items:
                table, col = ("playlist_files", "path") if isinstance(item, str) else ("playlist_tracks", "track_id")
                if kind and kind[0] == "genre":
                    self.conn.execute(
                        f"UPDATE {table} SET source='removed' WHERE playlist_id=? AND {col}=?", (pid, item)
                    )
                else:
                    self.conn.execute(f"DELETE FROM {table} WHERE playlist_id=? AND {col}=?", (pid, item))

    def reorder_playlist(self, pid: int, entries: list[int | str]):
        """Persist a new track/file ordering for a playlist."""
        with self._lock, self.conn:
            for pos, item in enumerate(entries, start=1):
                table, col = ("playlist_files", "path") if isinstance(item, str) else ("playlist_tracks", "track_id")
                self.conn.execute(
                    f"UPDATE {table} SET position=? WHERE playlist_id=? AND {col}=?",
                    (float(pos), pid, item),
                )

    def restore_removed_from_genre_playlist(self, pid: int) -> int:
        with self._lock, self.conn:
            n1 = self.conn.execute(
                "DELETE FROM playlist_tracks WHERE playlist_id=? AND source='removed'", (pid,)
            ).rowcount
            n2 = self.conn.execute(
                "DELETE FROM playlist_files WHERE playlist_id=? AND source='removed'", (pid,)
            ).rowcount
            return max(0, n1) + max(0, n2)

    def sync_genre_playlists(self, memberships: dict[str, list[int]], min_tracks: int):
        """Make one 'genre' playlist per recognised genre. Automatic members are
        refreshed every time; songs added or removed by hand stay that way."""
        active = {label: ids for label, ids in memberships.items() if len(ids) >= min_tracks}
        with self._lock, self.conn:
            existing = {
                label: pid
                for pid, label in self.conn.execute("SELECT id, label FROM playlists WHERE kind='genre'").fetchall()
            }
            for label, ids in active.items():
                pid = existing.get(label)
                if pid is None:
                    pid = int(self.conn.execute(
                        "INSERT INTO playlists(name, kind, label, created_at) VALUES(?,?,?,?)",
                        (label, "genre", label, time.time()),
                    ).lastrowid)
                self.conn.execute("DELETE FROM playlist_tracks WHERE playlist_id=? AND source='auto'", (pid,))
                # Start auto positions after manual entries so positions never collide
                base = self.conn.execute(
                    "SELECT COALESCE(MAX(p), 0) FROM ("
                    "SELECT MAX(position) AS p FROM playlist_tracks WHERE playlist_id=? AND source='manual' "
                    "UNION ALL SELECT MAX(position) FROM playlist_files WHERE playlist_id=? AND source='manual')",
                    (pid, pid),
                ).fetchone()[0]
                self.conn.executemany(
                    "INSERT OR IGNORE INTO playlist_tracks(playlist_id, track_id, position, source) VALUES(?,?,?,'auto')",
                    [(pid, t, float(base) + i + 1.0) for i, t in enumerate(ids)],
                )
            for label, pid in existing.items():
                if label in active:
                    continue
                self.conn.execute("DELETE FROM playlist_tracks WHERE playlist_id=? AND source!='manual'", (pid,))
                self.conn.execute("DELETE FROM playlist_files WHERE playlist_id=? AND source!='manual'", (pid,))
                if not self.conn.execute(
                    "SELECT 1 FROM playlist_tracks WHERE playlist_id=? UNION ALL "
                    "SELECT 1 FROM playlist_files WHERE playlist_id=? LIMIT 1",
                    (pid, pid),
                ).fetchone():
                    self.conn.execute("DELETE FROM playlists WHERE id=?", (pid,))

    def record_play(self, track_id: int, completed: bool = True, skipped: bool = False):
        if track_id <= 0:
            return
        now = time.time()
        with self._lock, self.conn:
            if not self.conn.execute("SELECT 1 FROM tracks WHERE id=?", (track_id,)).fetchone():
                return
            self.conn.execute(
                """INSERT INTO track_stats(track_id, play_count, last_played, favorite, skip_count)
                   VALUES(?, ?, ?, 0, ?)
                   ON CONFLICT(track_id) DO UPDATE SET
                       play_count = play_count + excluded.play_count,
                       last_played = excluded.last_played,
                       skip_count = skip_count + excluded.skip_count""",
                (track_id, 1 if completed else 0, now, 1 if skipped else 0),
            )

    def set_favorite(self, track_id: int, favorite: bool):
        if track_id <= 0:
            return
        with self._lock, self.conn:
            if not self.conn.execute("SELECT 1 FROM tracks WHERE id=?", (track_id,)).fetchone():
                return
            self.conn.execute(
                """INSERT INTO track_stats(track_id, play_count, last_played, favorite, skip_count)
                   VALUES(?, 0, 0, ?, 0)
                   ON CONFLICT(track_id) DO UPDATE SET favorite = excluded.favorite""",
                (track_id, 1 if favorite else 0),
            )

    def track_stats(self) -> dict[int, TrackStats]:
        with self._lock:
            if not self._has_table("track_stats"):
                return {}
            rows = self.conn.execute(
                "SELECT track_id, play_count, last_played, favorite, skip_count FROM track_stats"
            ).fetchall()
        return {
            int(tid): TrackStats(int(pc), float(lp), bool(fav), int(sc))
            for tid, pc, lp, fav, sc in rows
        }

    def vacuum(self):
        with self._lock:
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self.conn.execute("VACUUM")
