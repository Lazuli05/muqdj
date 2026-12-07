"""Genre recognition without training: zero-shot with MuQ-MuLan's text tower.

The encoder embeds genre descriptions with the *text* side of the model and
stores those vectors in the ``labels`` table. Because text and music share one
embedding space, "how metal is this track" is then just a dot product, which
the player can do without PyTorch.

Prompt ensembling averages multiple complementary descriptions per genre for
sharper zero-shot separation with zero schema changes. Assignment uses damped
centering so tiny or single-genre libraries stay accurate instead of collapsing.
"""

from __future__ import annotations

import numpy as np

GENRES: list[tuple[str, str]] = [
    ("Heavy Metal", "classic heavy metal with distorted guitar riffs, guitar solos and powerful vocals"),
    ("Thrash Metal", "fast aggressive thrash metal with palm-muted riffs and pounding double kick drums"),
    ("Death Metal", "brutal death metal with guttural growled vocals, blast beats and fast technical riffs"),
    ("Nu Metal", "nu metal with down-tuned chugging guitars, rap and screamed vocals"),
    ("Metalcore", "metalcore with breakdowns, screamed verses and melodic sung choruses"),
    ("Doom & Sludge", "slow heavy doom and sludge metal with thick down-tuned fuzzy riffs"),
    ("Black Metal", "black metal with tremolo-picked guitars, blast beats and shrieked vocals"),
    ("Progressive Rock", "progressive rock with complex time signatures, long instrumentals and dynamic shifts"),
    ("Hard Rock", "hard rock with loud electric guitars and a powerful rock band"),
    ("Classic Rock", "70s classic rock with blues-based guitar and a live band sound"),
    ("Grunge", "90s grunge with sludgy distorted guitars and moody vocals"),
    ("Alternative Rock", "alternative rock with big guitars and an emotional chorus"),
    ("Punk", "fast energetic punk rock with simple loud guitars"),
    ("Post-Punk", "post-punk with dark driving bass lines, cold guitars and detached vocals"),
    ("Emo", "emo and pop punk with emotional shouted vocals and twinkly guitars"),
    ("Shoegaze", "shoegaze, a wall of washed out distorted guitars and buried dreamy vocals"),
    ("Dream Pop", "dream pop with hazy reverb-drenched guitars and soft ethereal vocals"),
    ("Post-Rock", "instrumental post-rock, slow building epic guitars and crescendos"),
    ("Indie Rock", "indie rock with jangly guitars and a lo-fi band sound"),
    ("Psychedelic", "psychedelic rock and pop with phaser effects, swirling synths and trippy production"),
    ("Pop", "catchy mainstream pop song with polished vocals"),
    ("Dance Pop", "upbeat dance pop with a club beat and a big catchy hook"),
    ("Synth-Pop", "80s synth-pop and new wave with analog synthesizers"),
    ("Hyperpop", "hyperpop, glitchy pitched-up vocals and maximal electronic production"),
    ("Indie Pop", "indie pop with bedroom production and gentle vocals"),
    ("Hip Hop", "hip hop and rap with beats and rapping vocals"),
    ("Boom Bap", "90s boom bap hip hop with sampled drum breaks and lyrical rapping"),
    ("Trap", "trap music with booming 808 bass, rolling hi-hats and rap vocals"),
    ("Cloud Rap", "cloud rap with hazy ethereal beats and autotuned mumbled vocals"),
    ("Drill", "drill rap with sliding 808 bass and dark menacing beats"),
    ("Phonk", "phonk with cowbell melodies, distorted 808s and memphis rap samples"),
    ("R&B", "smooth contemporary r&b with sensual vocals"),
    ("Soul", "classic soul music with emotional vocals, horns and a live band"),
    ("Funk & Disco", "funk and disco with slap bass, groovy guitars and a dance beat"),
    ("House", "house music with a four on the floor beat"),
    ("Techno", "driving techno with repetitive electronic beats"),
    ("Trance", "uplifting trance with euphoric synth leads and arpeggios"),
    ("Hardstyle", "hardstyle and hard dance with distorted kick drums"),
    ("Drum & Bass", "drum and bass with fast breakbeats and heavy bass"),
    ("Dubstep", "dubstep with wobbling bass drops and half-time drums"),
    ("UK Garage", "uk garage with shuffling two-step beats and chopped vocals"),
    ("Ambient", "ambient electronic music, atmospheric drones and pads, no drums"),
    ("IDM", "experimental electronic idm with glitchy intricate beats"),
    ("Trip Hop", "trip hop and downtempo with slow dark breakbeats"),
    ("Lo-fi & Chillwave", "lo-fi chill beats and chillwave with warm hazy synths"),
    ("Synthwave", "synthwave and retrowave with 80s style neon synths and gated drums"),
    ("Industrial", "industrial music with harsh mechanical sounds"),
    ("Witch House", "witch house with slowed dark synths, occult atmosphere and distorted vocals"),
    ("Chiptune", "chiptune and 8-bit video game music with retro square-wave synthesizers"),
    ("Jazz", "jazz with saxophone, piano and swinging drums"),
    ("Blues", "blues music with expressive electric guitar bends, shuffle groove and soulful singing"),
    ("Classical", "classical music, solo piano or orchestra"),
    ("Soundtrack", "cinematic film score and orchestral soundtrack with dramatic themes"),
    ("Folk & Acoustic", "acoustic folk music with acoustic guitar and soft singing"),
    ("Country", "country music with twangy guitars and a southern singing voice"),
    ("Reggae & Dub", "reggae and dub music with offbeat skank guitar, deep bassline and echo"),
    ("Latin", "latin music with salsa percussion, reggaeton rhythm or acoustic latin guitar"),
    ("Afrobeats", "afrobeats with syncopated percussion, groovy basslines and melodic vocals"),
]

SECOND_MARGIN = 0.02
SECOND_MIN_Z = 1.0
MIN_TRACKS = 4


def _ensemble_prompts(name: str, desc: str) -> list[str]:
    return [
        desc,
        f"{name} music: {desc}",
    ]


def compute_label_vectors(model) -> list[tuple[str, str, np.ndarray]]:
    """Compute prompt-ensembled L2-normalized text vectors for all genres."""
    flat_prompts: list[str] = []
    counts: list[int] = []
    for name, desc in GENRES:
        ps = _ensemble_prompts(name, desc)
        flat_prompts.extend(ps)
        counts.append(len(ps))

    vecs = model.embed_text(flat_prompts)
    out: list[tuple[str, str, np.ndarray]] = []
    offset = 0
    for (name, desc), c in zip(GENRES, counts):
        avg = vecs[offset:offset + c].mean(axis=0).astype(np.float32, copy=False)
        norm = float(np.linalg.norm(avg))
        if norm > 1e-12:
            avg /= norm
        out.append((name, desc, avg))
        offset += c
    return out


def assign(vectors: np.ndarray, labels: np.ndarray, max_genres: int = 3) -> list[list[int]]:
    """For each track, return the indices of the genres it belongs to.

    Raw text-audio scores have per-prompt bias (some prompts score high on
    everything). For large diverse libraries we centre each genre across the
    library; for small or homogeneous libraries we damp the centering with
    shrinkage ``N / (N + 12)`` so single-track or single-genre libraries do
    not collapse to arbitrary noise.
    """
    n = len(vectors)
    m = len(labels)
    if not n or not m:
        return [[] for _ in range(n)]

    s = (vectors @ labels.T).astype(np.float32, copy=False)

    # Damped centering: shrinks smoothly toward raw cosine scores when N is small
    # or when the library has very low variance across tracks (homogeneous library).
    if n <= 2:
        score = s
        std = np.maximum(s.std(axis=1, keepdims=True), 1e-4)
        z = (s - s.mean(axis=1, keepdims=True)) / std
    else:
        col_mean = s.mean(axis=0, keepdims=True)
        col_std = s.std(axis=0, keepdims=True)
        # Global diversity check: if every track is nearly identical, damp centering strongly
        diversity = float(np.clip(col_std.mean() / 0.04, 0.0, 1.0))
        shrink = (n / (n + 12.0)) * diversity
        score = s - shrink * col_mean
        denom = np.maximum(col_std, 0.025)
        z = (s - col_mean) / denom

    order = np.argsort(-score, axis=1)
    out: list[list[int]] = []
    for i in range(n):
        best = int(order[i, 0])
        picks = [best]
        for g_raw in order[i, 1:max_genres]:
            g = int(g_raw)
            if score[i, g] < score[i, best] - SECOND_MARGIN or z[i, g] < SECOND_MIN_Z:
                break
            picks.append(g)
        out.append(picks)
    return out
