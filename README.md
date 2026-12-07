# MuQ DJ

**A local, AI-powered DJ for your own music library.**

MuQ DJ listens to every song you own with the
[MuQ-MuLan](https://github.com/tencent-ailab/MuQ) music model, stores what it
hears in a single SQLite file, and uses that to play your music like a radio
DJ would: each next song is picked because it *sounds* like a good follow-up,
not because of tags or play counts. Everything runs on your machine. No
streaming service, no account, no upload.

It comes as three desktop apps (Windows and Linux, PySide6) that share one look,
a 2000s car-stereo / Winamp style of chrome and aqua:

| App | What it's for | Needs a GPU? |
|---|---|---|
| **Player** | Play your library, with DJ mode, a genre map, playlists, lyrics and a visualizer | No (about 240 MB, no PyTorch) |
| **Encoder** | Turn your music folders into a `.db` of embeddings | Yes, ideally (CUDA) |
| **Tagger** | Fix tags, covers, lyrics and file names before you encode | No |

The player also has the tagger built in as a tab, and an Encoder tab that opens the
encoder on the same file.

---

## Contents

- [Quick start](#quick-start)
- [The player](#the-player)
- [The encoder](#the-encoder)
- [The tagger](#the-tagger)
- [How it works](#how-it-works)
- [Running from source](#running-from-source)
- [Building the .exe files](#building-the-exe-files)
- [Project layout](#project-layout)
- [Roadmap](#roadmap)

## Quick start

1. **Tidy your tags (optional).** Open the tagger, press **Scan my library**,
   review what it found, and apply.
2. **Encode.** Open the encoder, choose a new `music.db` and your music folders,
   and press start. You can stop at any time; re-running only picks up new or
   changed files. Genre labels are added automatically after the first run.
3. **Play.** Open the player, pick the `.db`, and press **DJ**.

## The player

It plays every song in your library folders, including ones the encoder
couldn't read or hasn't reached yet. The encoding is only needed for the DJ,
the map and genre zones, so those use encoded songs only.

**DJ mode**
* **DJ** with nothing playing starts somewhere random. Pressing DJ while a song
  plays keeps playing music like it.
* **DJ skip** jumps to a fresh random seed and keeps going.
* **DJ reseed** (the crosshair button, or Ctrl+R) makes the song playing now the
  new baseline, for when you hear one you love.
* **DJ settings**: *variety* (safe picks ↔ adventurous), *drift* (stay near
  the seed ↔ wander off), *seamless* (any order ↔ smooth blends from one song's
  ending into the next one's opening) and *artist mix*. Saved between sessions.

**Pages**
* **Player**: the page takes its colour from the album art. Big cover, a
  spectrum visualizer (bars, or a glowing line that leaves a fading trail),
  a beat meter (kick on the left, snare on the right), synced lyrics (from
  `.lrc` files or embedded tags) and one chrome console with every control.
* **Albums**: a smooth-scrolling cover wall where covers tilt towards the mouse,
  with All, Artists, Genres and a **Database** browser. A folder that mixes
  songs from several albums (an EDM folder, mixtapes) shows as one album named
  after the folder.
* **Playlists**: your own playlists plus automatic genre playlists. Right-click
  any song → *Add to playlist*, or drag songs onto a playlist.
* **Map**: every song as a dot, placed by how it sounds and coloured by genre.
  Turn on **Zones** to outline each genre's territory. Click a genre or a zone to
  highlight it; double-click to play that genre shuffled. Press and hold a dot
  to pick it up and drop it on a genre.
* **Tagger** and **Encoder** tabs (see below).

**Genres** come from MuQ-MuLan's text side: every song is scored against 50
genre descriptions, with no training. Each song goes in its best genre, plus up
to two more if they are nearly as strong. Genres with fewer than 4 songs are
hidden.

**Also**
* A half-screen layout: below about 1100 px wide the player rearranges itself.
* Windows taskbar preview buttons for back, play/pause and skip.
* Shortcuts: Space play/pause, Ctrl+←/→ back/skip, Ctrl+D DJ,
  Ctrl+Shift+→ DJ skip, Ctrl+R DJ reseed.

## The encoder

* **Encode**: pick the database and music folders, tune the settings, watch
  progress.
* **Library**: every encoded track, with its tag genre next to the MuQ genres
  the player will file it under.
* **Search**: type "dreamy shoegaze with washed-out vocals" and the model finds
  matching tracks, or pick an audio file to find tracks that sound like it.
  It's a quick way to check that the model hears your library well.
* **Database**: format metadata, stats, failed files, cleanup tools, and
  **Update genres**, which re-stores the genre list without re-encoding.

What one encode does:

1. Walks your music folders (FLAC, MP3, M4A, OGG, Opus, WAV…).
2. Decodes each file to 24 kHz mono with FFmpeg (via PyAV).
3. Cuts it into evenly spaced 10-second clips covering the whole track.
4. Runs the clips through MuQ-MuLan in GPU batches → one 512-d vector per clip.
5. Averages the clip vectors into one track vector and stores both in SQLite.

Settings worth knowing:

* **Clips per track**: `All` covers the whole track (best quality, and needed
  for smooth transitions). A number like 6 samples evenly and is about 4× faster
  on long tracks.
* **Clip length**: 10 s is what MuQ-MuLan was trained on. Leave it.
* **Storage**: float16 halves the file size; similarity scores change by less
  than 0.001.
* **Clips per batch**: raise it until GPU memory runs out. 8 suits a 6 GB laptop
  GPU; 32-64 suits a 24 GB cloud GPU.

There's also a headless version for servers and cloud GPUs. It runs the same
job and writes the same file:

```powershell
muqdj encode music.db "D:\Music" --device cuda --batch-size 32
```

## The tagger

Drop folders on it, or press **Scan my library** (it finds the library the
player and encoder use).

* **Load**: choose what it may change: fill empty tags only (the default) or
  overwrite, replace cover art, fetch synced lyrics from LRCLIB, rename files
  with a template like `## - Song`, rename album folders like
  `Artist - Album (Year)`.
* **Review**: each folder is matched to an album on MusicBrainz (iTunes as a
  fallback), or song by song for loose tracks. Nothing is written yet. Every
  song shows its match confidence, new name, tag changes, cover and lyrics.
  Untick fields or songs, edit values, or **Fix match** by typing the title and
  artist. Overwrites are shown in amber.
* **Undo**: before a file changes, a full copy is saved in
  `%LOCALAPPDATA%\muqdj\tagger\backups`. Each apply can be rolled back (tags,
  `.lrc` files and renames), or forgotten to free the space.

It handles MP3 (keeping the ID3 version), FLAC and M4A, and only touches the
fields that change. Scans run several folders at once, skip lookups for songs
that are already fully tagged, and remember songs with no lyrics for two weeks.

Headless preview:
`python -m muqdj.tagger_app --cli "D:\Music\Album"` (add `--apply` to write it,
with the same backups). The first prototype is kept in `legacy/music-tagger/`.

## How it works

* **One vector per song.** MuQ-MuLan maps audio (and text) into the same
  512-dimensional space, so "sounds alike" becomes "points close together".
  Vectors are normalised, so similarity is a dot product, and plain numpy
  searches 100k+ tracks in milliseconds.
* **The DJ** scores every track as 0.55 × similarity to the current song +
  0.20 × how well the current song's ending flows into its opening + 0.25 ×
  similarity to the seed. That way the set drifts but stays anchored. It
  penalises repeat artists, then samples from the top few so no two sets are
  the same.
* **The map** is a 2-D projection of the vectors. Genre zones are density
  fields traced into smooth outlines.
* **The `.db`** is plain SQLite with embeddings as raw float arrays, so any
  language can read it, even C on a microcontroller. See
  [docs/DB_FORMAT.md](docs/DB_FORMAT.md).

More detail, including how to rebuild each piece yourself, is in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

### Tech stack

| Piece | Choice | Why |
|---|---|---|
| Language | Python 3.12 | MuQ-MuLan is a PyTorch model; staying in Python avoids exporting it. |
| Model | [`muq`](https://github.com/tencent-ailab/MuQ) + PyTorch (CUDA) | The official package. Weights download from Hugging Face on first use (about 2.5 GB). |
| GUI | PySide6 (Qt 6) | Cross-platform, includes an audio player (QtMultimedia), LGPL. |
| Audio decoding | PyAV | Bundles FFmpeg, so every format works with no system installs. |
| Tags | mutagen | Pure Python, reads every tag format. |
| Storage | SQLite | One file, readable from anywhere. |
| Search | numpy | Unit vectors + dot product = cosine similarity. |
| Packaging | PyInstaller | Turns the venv into a folder with an `.exe`. |

## Running from source

Windows (PowerShell):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\pip install -e .[gui,build]
.\.venv\Scripts\pip install --force-reinstall --no-deps torch torchaudio torchvision --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\muqdj-encoder
.\.venv\Scripts\muqdj-player
.\.venv\Scripts\muqdj-tagger
```

Linux: the same with `python3.12 -m venv .venv` and `.venv/bin/...`.

The reinstall line is needed because `muq` depends on `torch`, and pip
otherwise swaps in CPU-only builds from PyPI. Check with
`python -c "import torch; print(torch.cuda.is_available())"`.

Two gotchas, both handled in the code:

* `muq` breaks on `transformers` 5.x, so `pyproject.toml` pins `<4.50`.
* float16 inference produces NaN vectors on most real tracks, so the encoder
  uses **bfloat16** (same speed, no overflow) and re-runs any batch in float32
  if a NaN ever appears.

Older databases without genre labels can get them once with
`muqdj labels music.db`.

Tests (no model or GPU needed):

```powershell
.\.venv\Scripts\python -m unittest discover -s tests
```

## Building the .exe files

```powershell
.\packaging\build.ps1            # all three apps
.\packaging\build.ps1 player     # just one: encoder, player or tagger
```

Each app is built as a folder in `dist\` with the `.exe` inside. The encoder is
about 4.6 GB because it includes PyTorch with CUDA. The player is about 240 MB.

Self-tests:
* `MuQ-DJ-Player.exe --selftest music.db report.txt`
* `MuQ-DJ-Encoder.exe --selftest report.txt` (loads the model and reports
  `ok device=cuda ...` or the error).

On Linux, run `packaging/build.sh` on a Linux machine (PyInstaller can't
cross-compile).

## Project layout

```
src/muqdj/
  core/            # no GUI code: shared by the CLI and all three apps
    config.py      # settings (locked vs runtime)
    audio.py       # scan, decode, tags, clip positions
    model.py       # MuQ-MuLan wrapper: clips/text -> unit vectors
    pipeline.py    # the encode job: decode pool -> GPU batches -> SQLite
    db.py          # the .db schema, reads and writes
    search.py      # nearest neighbours, transitions, PCA, k-means
    dj.py          # the DJ: picks the next track from a seed + the current one
    labels.py      # zero-shot genre prompts and assignment
    media.py       # covers, lyrics (.lrc), spectrum for the visualizer
  cli.py           # `muqdj encode` / `muqdj labels` for servers and cloud GPUs
  encoder_app/     # encoder: encode, library, search, database pages
  player_app/      # player (no torch): cover wall, track lists, map, DJ, taskbar buttons
  tagger_app/      # tagger (no torch): plan, lookup, tags, undo journal
docs/
  DB_FORMAT.md     # the file format spec
  ARCHITECTURE.md  # how the pieces fit together
packaging/         # PyInstaller specs and build scripts
tests/             # unit tests
tools/sandbox.py   # keeps GUI test scripts away from your real app settings
legacy/            # the original tagger prototype
```

## Roadmap

| Step | Status |
|---|---|
| Encoder desktop app | done |
| Player with DJ mode | done |
| Tagger | done |
| Cloud GPU encoding | the headless `muqdj encode` CLI is ready for it |
| Cardputer (handheld) client | planned: the `.db` format is C-friendly on purpose |

## Credits

* [MuQ / MuQ-MuLan](https://github.com/tencent-ailab/MuQ) by Tencent AI Lab.
  The model weights are downloaded from Hugging Face on first use and are
  covered by their own license; check the MuQ repository before any commercial use.
* Fonts: [Michroma](https://fonts.google.com/specimen/Michroma) and
  [Exo 2](https://fonts.google.com/specimen/Exo+2), SIL Open Font License
  (bundled in `src/muqdj/player_app/fonts/`).
* Lookups: [MusicBrainz](https://musicbrainz.org/),
  [Cover Art Archive](https://coverartarchive.org/),
  [LRCLIB](https://lrclib.net/) and the iTunes Search API.
