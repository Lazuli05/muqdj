# The `.db` format (version 1)

A MuQ DJ database is an ordinary **SQLite 3** file. Nothing in it is specific
to Python: the player app, a C program on a Cardputer, or `sqlite3` on the
command line can all read it.

## Tables

### `meta` — key/value facts about the whole file

| key               | example                     | meaning |
|-------------------|-----------------------------|---------|
| `format`          | `muqdj.embeddings`          | Always this string. Check it before reading. |
| `format_version`  | `1`                         | Bump on breaking schema changes. |
| `model`           | `OpenMuQ/MuQ-MuLan-large`   | HuggingFace id of the model that made the vectors. |
| `embedding_dim`   | `512`                       | Floats per vector. |
| `embedding_dtype` | `float16` or `float32`      | How each float is stored. |
| `byte_order`      | `little`                    | Always little-endian. |
| `normalized`      | `l2`                        | Every vector has length 1. |
| `similarity`      | `cosine`                    | Use a dot product; with unit vectors it *is* cosine similarity. |
| `sample_rate`     | `24000`                     | Rate audio was resampled to before encoding. |
| `clip_seconds`    | `10.0`                      | Length of each analysed clip. |
| `max_clips`       | `0`                         | Clips per track (0 = enough to cover the whole track). |
| `max_minutes`     | `30.0`                      | Only the first N minutes of long files are analysed. |
| `store_segments`  | `1`                         | Whether the `segments` table is filled. |
| `created_at`      | `1764892800.0`              | Unix time. |

The model/clip settings are fixed when the first track is written; the
encoder refuses to add tracks made with different settings.

### `libraries` — music folders that were scanned

| column | type | |
|---|---|---|
| `id` | INTEGER PK | |
| `root` | TEXT | Absolute folder path on the machine that encoded it. |

### `tracks` — one row per audio file

| column | type | |
|---|---|---|
| `id` | INTEGER PK | Stable id; use it to link everything. |
| `library_id` | INTEGER | → `libraries.id` |
| `path` | TEXT UNIQUE | Absolute path at encode time. |
| `rel_path` | TEXT | Path relative to the library root, with `/` separators. Use this to re-home a library on another device: `new_root + "/" + rel_path`. |
| `file_size`, `file_mtime` | INTEGER, REAL | Used to skip unchanged files on re-runs. |
| `title`, `artist`, `album`, `genre` | TEXT | From tags; title falls back to the file name. |
| `year`, `track_no` | INTEGER | Nullable. |
| `duration` | REAL | Seconds. |
| `analysed_seconds` | REAL | How much audio was actually encoded. |
| `n_segments` | INTEGER | Clips used for this track. |
| `embedding` | BLOB | The **track vector**: `embedding_dim` floats of `embedding_dtype`, little-endian, unit length. It is the normalised mean of the clip vectors. |
| `encoded_at` | REAL | Unix time. |

### `segments` — one row per analysed clip (if `store_segments = 1`)

| column | type | |
|---|---|---|
| `track_id` | INTEGER | → `tracks.id` (cascade delete) |
| `idx` | INTEGER | 0 = first clip, highest = last clip. |
| `start`, `end` | REAL | Seconds into the track. |
| `embedding` | BLOB | Same encoding as `tracks.embedding`. |

Clips are spread evenly: the first starts at 0, the last ends at the end of
the analysed audio. Matching the **last** clip of one track against the
**first** clip of others finds smooth DJ transitions.

### `failures`

Files that could not be decoded (`path`, `error`, `at`). They are retried on
the next run and removed once they succeed.

### `labels` — text vectors for zero-shot tags (optional)

| Column | Type | Meaning |
|---|---|---|
| `name` | TEXT | e.g. `Shoegaze`. |
| `kind` | TEXT | `genre` for now. |
| `prompt` | TEXT | The sentence given to MuQ-MuLan's text tower. |
| `embedding` | BLOB | Same encoding as `tracks.embedding`. |

Written by `muqdj encode` at the end of a run, or by `muqdj labels file.db`.
Because text and audio share one space, `tracks.embedding · labels.embedding`
scores how well a track fits a genre. Readers without the model can use them.

### `playlists`, `playlist_tracks` and `playlist_files` (optional, written by the player)

`playlists(id, name, kind, label, created_at)`: `kind` is `user` or `genre`;
genre playlists carry the label name in `label`.

`playlist_tracks(playlist_id, track_id, position, source)`: `source` is
`manual` (you added it), `auto` (genre recognition, refreshed on every
open) or `removed` (you took it out of a genre playlist, so it stays out).

`playlist_files(playlist_id, path, position, source)`: the same, for songs
that aren't in `tracks` (the encoder failed on them or hasn't reached them),
stored by absolute path. `position` is shared with `playlist_tracks`, so
order a playlist by merging both tables on it. Once such a song is encoded,
readers should match the path to `tracks.path`.

## Reading it

Python:

```python
import sqlite3, numpy as np
db = sqlite3.connect("music.db")
meta = dict(db.execute("SELECT key, value FROM meta"))
dtype = np.dtype(meta["embedding_dtype"]).newbyteorder("<")
rows = db.execute("SELECT id, title, embedding FROM tracks").fetchall()
ids = [r[0] for r in rows]
vecs = np.stack([np.frombuffer(r[2], dtype) for r in rows]).astype(np.float32)

query = vecs[0]
scores = vecs @ query                 # cosine similarity
best = np.argsort(-scores)[1:11]      # 10 nearest neighbours
```

C (float32 databases cast directly; float16 needs a half→float conversion):

```c
const void *blob = sqlite3_column_blob(stmt, 0);
const float *v = (const float *)blob;   /* embedding_dim floats */
```

## Compatibility rules

* Readers must check `format == "muqdj.embeddings"` and refuse
  `format_version` values they do not know.
* New optional tables or columns may be added without a version bump.
* Vectors from different `model` values are not comparable.
