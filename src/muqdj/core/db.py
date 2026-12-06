"""The .db file: a plain SQLite database any language can read.

Embeddings are stored as raw little-endian float arrays (float16 or
float32, L2-normalised) in BLOB columns, so a reader only needs SQLite and
``numpy.frombuffer`` (or a C cast) to use them. See docs/DB_FORMAT.md.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .config import LockedSettings, SAMPLE_RATE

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
CREATE TABLE IF NOT EXISTS playlist_files (
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    path        TEXT NOT NULL,
    position    REAL NOT NULL,
    source      TEXT NOT NULL,
    PRIMARY KEY (playlist_id, path)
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


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        if self.meta("format") is None:
            self._set_meta({"format": FORMAT_NAME, "format_version": str(FORMAT_VERSION), "created_at": str(time.time())})
            self.conn.commit()

    def close(self):
        self.conn.close()

    def meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def all_meta(self) -> dict[str, str]:
        return dict(self.conn.execute("SELECT key, value FROM meta ORDER BY key"))

    def _set_meta(self, values: dict[str, str]):
        self.conn.executemany("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", values.items())

    def locked_settings(self) -> LockedSettings | None:
        if self.meta("model") is None:
            return None
        return LockedSettings(
            model_id=self.meta("model"),
            clip_seconds=float(self.meta("clip_seconds")),
            max_clips=int(self.meta("max_clips")),
            max_minutes=float(self.meta("max_minutes")),
            storage_dtype=self.meta("embedding_dtype"),
            store_segments=self.meta("store_segments") == "1",
        )

    def lock_settings(self, s: LockedSettings, embedding_dim: int):
        current = self.locked_settings()
        if current is not None:
            if current != s:
                raise SettingsMismatch(f"This database was encoded with:\n{current.describe()}\n\nYour settings are:\n{s.describe()}")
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
        return np.dtype(self.meta("embedding_dtype") or "float32").newbyteorder("<")

    def known_files(self) -> dict[str, tuple[int, float]]:
        return {p: (s, m) for p, s, m in self.conn.execute("SELECT path, file_size, file_mtime FROM tracks")}

    def library_id(self, root: str) -> int:
        row = self.conn.execute("SELECT id FROM libraries WHERE root=?", (root,)).fetchone()
        if row:
            return row[0]
        return self.conn.execute("INSERT INTO libraries(root, added_at) VALUES(?, ?)", (root, time.time())).lastrowid

    def write_track(self, info: TrackInfo, embedding: np.ndarray, segments: list[tuple[float, float, np.ndarray]], analysed: float):
        dt = self.dtype
        with self.conn:
            self.conn.execute("DELETE FROM tracks WHERE path=?", (info.path,))
            self.conn.execute("DELETE FROM failures WHERE path=?", (info.path,))
            track_id = self.conn.execute(
                """INSERT INTO tracks(library_id, path, rel_path, file_size, file_mtime, title, artist, album, genre,
                   year, track_no, duration, analysed_seconds, n_segments, embedding, encoded_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (self.library_id(info.library_root), info.path, info.rel_path, info.file_size, info.file_mtime,
                 info.title, info.artist, info.album, info.genre, info.year, info.track_no, info.duration,
                 analysed, len(segments), embedding.astype(dt).tobytes(), time.time()),
            ).lastrowid
            self.conn.executemany(
                "INSERT INTO segments(track_id, idx, start, end, embedding) VALUES(?,?,?,?,?)",
                [(track_id, i, s, e, v.astype(dt).tobytes()) for i, (s, e, v) in enumerate(segments)],
            )
        return track_id

    def library_roots(self) -> list[str]:
        return [r for (r,) in self.conn.execute("SELECT root FROM libraries ORDER BY id")]

    def write_failure(self, path: str, error: str):
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO failures(path, error, at) VALUES(?,?,?)", (path, error, time.time()))

    def tracks(self) -> list[TrackRow]:
        rows = self.conn.execute(
            "SELECT id, path, title, artist, album, genre, year, duration, n_segments, track_no FROM tracks "
            "ORDER BY artist, album, track_no, title"
        )
        return [TrackRow(r[0], r[1], r[2] or "", r[3] or "", r[4] or "", r[5] or "", r[6], r[7] or 0.0, r[8], r[9])
                for r in rows]

    def track_embeddings(self) -> tuple[np.ndarray, np.ndarray]:
        rows = self.conn.execute("SELECT id, embedding FROM tracks ORDER BY id").fetchall()
        dim = int(self.meta("embedding_dim") or 0)
        if not rows:
            return np.zeros(0, np.int64), np.zeros((0, dim), np.float32)
        ids = np.array([r[0] for r in rows], np.int64)
        mat = np.frombuffer(b"".join(r[1] for r in rows), self.dtype).reshape(len(rows), -1).astype(np.float32)
        return ids, mat

    def edge_segments(self, which: str) -> tuple[np.ndarray, np.ndarray]:
        order = "ASC" if which == "first" else "DESC"
        rows = self.conn.execute(
            f"""SELECT s.track_id, s.embedding FROM segments s
                JOIN (SELECT track_id, {'MIN' if which == 'first' else 'MAX'}(idx) AS i FROM segments GROUP BY track_id) e
                ON s.track_id = e.track_id AND s.idx = e.i ORDER BY s.track_id {order}"""
        ).fetchall()
        if not rows:
            return np.zeros(0, np.int64), np.zeros((0, 0), np.float32)
        ids = np.array([r[0] for r in rows], np.int64)
        mat = np.frombuffer(b"".join(r[1] for r in rows), self.dtype).reshape(len(rows), -1).astype(np.float32)
        return ids, mat

    def segments_of(self, track_id: int) -> list[tuple[float, float, np.ndarray]]:
        rows = self.conn.execute("SELECT start, end, embedding FROM segments WHERE track_id=? ORDER BY idx", (track_id,))
        return [(s, e, np.frombuffer(b, self.dtype).astype(np.float32)) for s, e, b in rows]

    def failures(self) -> list[tuple[str, str]]:
        return list(self.conn.execute("SELECT path, error FROM failures ORDER BY at DESC"))

    def stats(self) -> dict[str, float]:
        one = lambda q: self.conn.execute(q).fetchone()[0]
        return {
            "tracks": one("SELECT COUNT(*) FROM tracks"),
            "segments": one("SELECT COUNT(*) FROM segments"),
            "failures": one("SELECT COUNT(*) FROM failures"),
            "libraries": one("SELECT COUNT(*) FROM libraries"),
            "hours": (one("SELECT COALESCE(SUM(duration), 0) FROM tracks") or 0) / 3600,
        }

    def remove_missing(self) -> int:
        gone = [(p,) for (p,) in self.conn.execute("SELECT path FROM tracks") if not Path(p).exists()]
        with self.conn:
            self.conn.executemany("DELETE FROM tracks WHERE path=?", gone)
        return len(gone)

    def write_labels(self, kind: str, labels: list[tuple[str, str, np.ndarray]]):
        dt = self.dtype
        with self.conn:
            self.conn.execute("DELETE FROM labels WHERE kind=?", (kind,))
            self.conn.executemany("INSERT INTO labels(name, kind, prompt, embedding) VALUES(?,?,?,?)",
                                  [(n, kind, p, v.astype(dt).tobytes()) for n, p, v in labels])

    def labels(self, kind: str = "genre") -> tuple[list[str], np.ndarray]:
        rows = self.conn.execute("SELECT name, embedding FROM labels WHERE kind=? ORDER BY rowid", (kind,)).fetchall()
        if not rows:
            return [], np.zeros((0, 0), np.float32)
        return [r[0] for r in rows], np.stack([np.frombuffer(r[1], self.dtype) for r in rows]).astype(np.float32)

    def playlists(self) -> list[Playlist]:
        out = []
        for pid, name, kind, label in self.conn.execute(
                "SELECT id, name, kind, label FROM playlists ORDER BY kind DESC, name COLLATE NOCASE"):
            rows = self.conn.execute(
                "SELECT position, track_id FROM playlist_tracks WHERE playlist_id=? AND source!='removed' "
                "UNION ALL SELECT position, path FROM playlist_files WHERE playlist_id=? AND source!='removed' "
                "ORDER BY 1", (pid, pid)).fetchall()
            entries = [r for _, r in rows]
            out.append(Playlist(pid, name, kind, label, [e for e in entries if isinstance(e, int)], entries))
        return out

    def create_playlist(self, name: str, kind: str = "user", label: str | None = None) -> int:
        with self.conn:
            return self.conn.execute("INSERT INTO playlists(name, kind, label, created_at) VALUES(?,?,?,?)",
                                     (name, kind, label, time.time())).lastrowid

    def rename_playlist(self, pid: int, name: str):
        with self.conn:
            self.conn.execute("UPDATE playlists SET name=? WHERE id=?", (name, pid))

    def delete_playlist(self, pid: int):
        with self.conn:
            self.conn.execute("DELETE FROM playlists WHERE id=?", (pid,))

    def add_to_playlist(self, pid: int, items: list[int | str], source: str = "manual"):
        """Items are track ids, or file paths for songs that aren't encoded."""
        with self.conn:
            end = self.conn.execute(
                "SELECT COALESCE(MAX(p), 0) FROM (SELECT MAX(position) AS p FROM playlist_tracks WHERE playlist_id=? "
                "UNION ALL SELECT MAX(position) FROM playlist_files WHERE playlist_id=?)", (pid, pid)).fetchone()[0]
            for i, item in enumerate(items):
                table, col = ("playlist_files", "path") if isinstance(item, str) else ("playlist_tracks", "track_id")
                self.conn.execute(
                    f"INSERT INTO {table}(playlist_id, {col}, position, source) VALUES(?,?,?,?) "
                    f"ON CONFLICT(playlist_id, {col}) DO UPDATE SET source=excluded.source",
                    (pid, item, end + i + 1, source))

    def remove_from_playlist(self, pid: int, items: list[int | str]):
        kind = self.conn.execute("SELECT kind FROM playlists WHERE id=?", (pid,)).fetchone()
        with self.conn:
            for item in items:
                table, col = ("playlist_files", "path") if isinstance(item, str) else ("playlist_tracks", "track_id")
                if kind and kind[0] == "genre":
                    self.conn.execute(f"UPDATE {table} SET source='removed' WHERE playlist_id=? AND {col}=?", (pid, item))
                else:
                    self.conn.execute(f"DELETE FROM {table} WHERE playlist_id=? AND {col}=?", (pid, item))

    def sync_genre_playlists(self, memberships: dict[str, list[int]], min_tracks: int):
        """Make one 'genre' playlist per recognised genre. Automatic members are
        refreshed every time; songs added or removed by hand stay that way."""
        existing = {label: pid for pid, label in
                    self.conn.execute("SELECT id, label FROM playlists WHERE kind='genre'")}
        with self.conn:
            for label, ids in memberships.items():
                pid = existing.get(label)
                if pid is None:
                    if len(ids) < min_tracks:
                        continue
                    pid = self.conn.execute("INSERT INTO playlists(name, kind, label, created_at) VALUES(?,?,?,?)",
                                            (label, "genre", label, time.time())).lastrowid
                self.conn.execute("DELETE FROM playlist_tracks WHERE playlist_id=? AND source='auto'", (pid,))
                self.conn.executemany(
                    "INSERT OR IGNORE INTO playlist_tracks(playlist_id, track_id, position, source) VALUES(?,?,?,'auto')",
                    [(pid, t, i) for i, t in enumerate(ids)])
            for label, pid in existing.items():
                if label in memberships:
                    continue
                self.conn.execute("DELETE FROM playlist_tracks WHERE playlist_id=? AND source!='manual'", (pid,))
                self.conn.execute("DELETE FROM playlist_files WHERE playlist_id=? AND source!='manual'", (pid,))
                if not self.conn.execute("SELECT 1 FROM playlist_tracks WHERE playlist_id=? UNION ALL "
                                         "SELECT 1 FROM playlist_files WHERE playlist_id=? LIMIT 1", (pid, pid)).fetchone():
                    self.conn.execute("DELETE FROM playlists WHERE id=?", (pid,))

    def vacuum(self):
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.conn.execute("VACUUM")
