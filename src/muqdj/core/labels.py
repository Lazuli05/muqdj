"""Genre recognition without training: zero-shot with MuQ-MuLan's text tower.

The encoder embeds a short description of each genre with the *text* side of
the model and stores those vectors in the ``labels`` table. Because text and
music share one embedding space, "how metal is this track" is then just a dot
product, which the player can do without PyTorch.

A track joins the genre it matches most strongly, and up to two more when
those are nearly as strong. Genres with too few songs are left out.
"""

from __future__ import annotations

import numpy as np

GENRES: list[tuple[str, str]] = [
    ("Heavy Metal", "classic heavy metal with distorted guitar riffs, guitar solos and powerful vocals"),
    ("Thrash Metal", "fast aggressive thrash metal with palm-muted riffs and pounding double kick drums"),
    ("Nu Metal", "nu metal with down-tuned chugging guitars, rap and screamed vocals"),
    ("Metalcore", "metalcore with breakdowns, screamed verses and melodic sung choruses"),
    ("Doom & Sludge", "slow heavy doom and sludge metal with thick down-tuned fuzzy riffs"),
    ("Black Metal", "black metal with tremolo-picked guitars, blast beats and shrieked vocals"),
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
    ("Jazz", "jazz with saxophone, piano and swinging drums"),
    ("Classical", "classical music, solo piano or orchestra"),
    ("Folk & Acoustic", "acoustic folk music with acoustic guitar and soft singing"),
    ("Country", "country music with twangy guitars and a southern singing voice"),
]

SECOND_MARGIN = 0.02
SECOND_MIN_Z = 1.0
MIN_TRACKS = 4


def compute_label_vectors(model) -> list[tuple[str, str, np.ndarray]]:
    vecs = model.embed_text([prompt for _, prompt in GENRES])
    return [(name, prompt, v) for (name, prompt), v in zip(GENRES, vecs)]


def assign(vectors: np.ndarray, labels: np.ndarray, max_genres: int = 3) -> list[list[int]]:
    """For each track, the indices of the genres it belongs to: its best one, plus up to two more that are nearly as strong.

    Raw text-audio scores are biased: some prompts score high for everything.
    Centring each genre's scores over the library removes that bias, and the
    z-score says how unusually strong a match is.
    """
    if not len(vectors) or not len(labels):
        return [[] for _ in range(len(vectors))]
    s = vectors @ labels.T
    centred = s - s.mean(axis=0)
    z = centred / (s.std(axis=0) + 1e-9)
    order = np.argsort(-centred, axis=1)
    out = []
    for i in range(len(vectors)):
        best = order[i, 0]
        picks = [int(best)]
        for g in order[i, 1:max_genres]:
            if centred[i, g] < centred[i, best] - SECOND_MARGIN or z[i, g] < SECOND_MIN_Z:
                break
            picks.append(int(g))
        out.append(picks)
    return out
