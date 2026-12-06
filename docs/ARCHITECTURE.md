# Architecture, and how to rebuild it yourself

This is the order I'd build it in if starting from scratch. Each step gives
you something that runs.

## 1. Get one vector out of the model

```python
import torch, librosa
from muq import MuQMuLan
m = MuQMuLan.from_pretrained("OpenMuQ/MuQ-MuLan-large").to("cuda").eval()
wav, _ = librosa.load("song.flac", sr=24000, mono=True)
with torch.inference_mode():
    v = m(wavs=torch.tensor(wav)[None].cuda())        # shape [1, 512]
    t = m(texts=["sad piano"])                          # shape [1, 512]
print((v @ t.T).item())                                 # similarity
```

Things learned here, all now in `core/model.py`:

* The model wants **24 kHz mono float32**.
* Outputs are already L2-normalised, so dot product = cosine similarity.
* `m(wavs=...)` cuts long audio into 10 s clips but runs them **one at a
  time**. Calling `m.mulan_module.get_audio_latents(batch)` with a
  `[batch, 240000]` tensor of clips is much faster on a GPU.
* `torch.autocast(float16)` on CUDA roughly doubles speed with no visible
  change in results.

## 2. Decode anything

`core/audio.py` uses PyAV (FFmpeg) instead of librosa/soundfile because it
reads every format, including M4A/AAC, and resamples in the same pass.
`clip_starts()` decides where clips go: evenly spaced, first at 0, last
ending at the end, so the intro and outro are always captured. That matters
for DJ transitions.

## 3. Store it

`core/db.py` is the only place that knows SQL. Two ideas matter:

* **Vectors as BLOBs of raw floats.** `np.frombuffer` reads them back with no
  parsing; C can cast the pointer. No pickle, no JSON.
* **Locked settings in `meta`.** If you change the clip length or model, old
  and new vectors are not comparable, so the database refuses to mix them.

## 4. The pipeline

`core/pipeline.py` keeps two kinds of work running at once:

```
ThreadPoolExecutor (decode_workers threads)      main job thread
 ├─ decode file 5                                  embed file 1 on GPU
 ├─ decode file 6                                  write file 1 to SQLite
 └─ decode file 7                                  embed file 2 ...
```

FFmpeg releases Python's GIL while decoding, so threads really do run in
parallel. The job never holds more than `2 × workers` decoded files in
memory.

Progress is reported through a plain callback with a `Progress` dataclass.
The job knows nothing about Qt, so the CLI (`cli.py`) and a future cloud
worker reuse it unchanged.

## 5. Search

`core/search.py` loads every track vector into one `[N, 512]` float32 matrix.
Search is `matrix @ query` plus `argpartition` for the top k. At 100k tracks
that is ~200 MB and a few milliseconds, so no vector database is needed yet.

* **Similar vibe**: whole-track vector vs whole-track vectors.
* **Smooth transition**: the *last clip* of this track vs the *first clip* of
  every other track.
* **Radio**: repeatedly pick the best unplayed next track, blended 35% toward
  the seed track so the mix drifts slowly instead of wandering off.
* **Map**: PCA (one SVD) to 2D, spherical k-means for colours.

## 6. The GUI

`encoder_app/` follows one rule: **pages never call each other**. They all
hold the same `AppState` (`state.py`) and react to its Qt signals
(`db_changed`, `data_changed`, `track_selected`, `progress`). Selecting a dot
on the map emits `track_selected`; the library page hears it and updates.

Slow work (model loading, encoding, text search) runs on Python threads.
Emitting a Qt signal from a thread is safe: Qt queues it onto the GUI thread.

The look comes from one stylesheet in `theme.py` (colour tokens at the top)
plus a few custom-painted widgets: `ResultDelegate` draws the ranked rows
with score bars, `MapCanvas` draws the scatter plot with `QPainter`. Icons
are tiny inline SVGs, so there are no image files to package.

## 7. Packaging

PyInstaller follows imports from `encoder_app/__main__.py` and copies
everything into `dist/`. Two packages need help, which is what the
`collect_all`/`copy_metadata` calls in `packaging/encoder.spec` do:

* `x_clip` ships a tokenizer vocabulary file (data, not code).
* `transformers` checks the installed versions of its dependencies at import
  time, so their package metadata must be copied.

Model weights are not bundled: they download to the HuggingFace cache
(`~/.cache/huggingface`) on first use.

## 8. The player

`player_app/` follows the same rule as the encoder: one `PlayerState`
(`state.py`) owns the library, the queue and the `QMediaPlayer`, and pages
listen to its signals (`library_changed`, `track_changed`, `mode_changed`,
`playlists_changed`...). It never imports torch, so the `.exe` stays small.

* **Unencoded songs** (`loose.py`): on every load the player walks the
  library roots stored in the `.db` and adds any audio file the `tracks`
  table doesn't have (failed or new), reading its tags with mutagen. These
  get negative ids, fixed per path for the session, and live in
  `state.tracks` but not in `state.encoded`. Albums, shuffle, playlists and
  plain playback use everything; the DJ, map and genre zones use encoded
  songs only. Playlists save unencoded songs by path in `playlist_files`,
  and `_set_playlists` maps each path back to a song on load (the encoded
  one, once it has been encoded).

* **DJ** (`core/dj.py`): score every track as 0.55 × similarity to the
  current song + 0.20 × smooth transition (last clip → first clip) +
  0.25 × similarity to the seed, so the set drifts but stays anchored.
  Penalise the same artist and recently heard artists, then sample from the
  top few with a softmax so it never plays the same set twice. The DJ
  settings panel moves all of these numbers.
* **Genres** (`core/labels.py`): text vectors for 50 genre descriptions.
  Raw text-audio scores are biased (some prompts score high for everything),
  so each genre's scores are centred over the library and z-scored. Each
  track gets its best genre, plus up to two more if they are almost as
  strong. Genres with fewer than 4 songs get no playlist or zone.
* **Zones** (`pages/map.py`): a gaussian density field per genre on a 300²
  grid (two matrix products), kept only where that genre holds a big share
  of the total density. Marching squares traces the outline into a vector
  path, so edges stay crisp at any zoom; the soft fill is the field itself.
* **DJ knobs**: `DJSettings` maps four 0-1 sliders onto the score weights,
  how many top candidates to sample from, and the artist penalties.
* **Beat meter**: compares the low (kick) and low-mid (snare) bands with the
  last half second; the jump, not the loudness, drives each bar.
* **Cover wall** (`grid.py`): a `QListView` in icon mode with a custom
  delegate. The tilt is a `QTransform` rotated around the Y and X axes with a
  perspective distance, eased towards the mouse on a 16 ms timer.
* **Visualizer**: decode once with PyAV, numpy STFT into 24 log-spaced bands
  at 30 fps, then the LED widget reads the frame at the player's position.

## Where steps 3-4 plug in