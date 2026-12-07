"""Hybrid zero-shot genre recognition, tag-prior fusion, kNN smoothing, and microgenre discovery.

Combines four complementary layers (all numpy-only in the Player, zero PyTorch needed):

1. **Background-floor calibrated MuQ-MuLan zero-shot scoring**: uses the 35th-percentile
   background floor (instead of column mean) so large genres in a library never suppress
   themselves, with an absolute raw cosine floor so weak prompts cannot win by default.
2. **Soft, disambiguated metadata tag prior**: gently incorporates each track's existing
   genre tags via a rich synonym map without letting wrong tags override clear audio.
   Ambiguous homonym tags like bare "Trap" split a mild nudge across both *Hip-Hop Trap*
   and *EDM Trap & Hybrid Bass* so the audio embedding decides (e.g. ISOxo vs rap trap).
3. **Sonic kNN neighborhood consensus**: smooths per-track genre scores across the track's
   tightest 512-d audio neighbors, fixing isolated interludes and edge tracks.
4. **Novel microgenre / scene discovery**: detects tight sonic pockets (especially around
   unmapped microgenre tags like EDM Trap, Hybrid Bass, Wave, Color Bass, Digicore) and
   expands them to untagged sonic neighbors.
"""

from __future__ import annotations

import re

import numpy as np

# 68 sharp, contrastively worded acoustic genre prompts.
# Crucial disambiguations: Hip-Hop Trap (rap vocals) vs EDM Trap & Hybrid Bass (festival drops),
# French/Electro House vs Hyperpop, Bass House vs Deep/Classic House, Riddim vs Melodic Dubstep, etc.
GENRES: list[tuple[str, str]] = [
    ("Heavy Metal", "classic heavy metal with distorted guitar riffs, guitar solos and powerful sung vocals"),
    ("Thrash Metal", "fast aggressive thrash and groove metal with palm-muted riffs and pounding double kick drums"),
    ("Death Metal", "brutal death metal with guttural growled vocals, blast beats and fast technical riffs"),
    ("Nu Metal", "nu metal with down-tuned chugging guitars, hip-hop groove and screamed vocals"),
    ("Metalcore", "metalcore with heavy breakdowns, screamed verses and melodic sung choruses"),
    ("Doom & Sludge", "slow heavy doom and sludge metal with thick down-tuned fuzzy riffs"),
    ("Black Metal", "black metal with tremolo-picked guitars, blast beats and shrieked vocals"),
    ("Progressive Rock", "progressive rock with complex time signatures, long instrumentals and dynamic shifts"),
    ("Math Rock", "math rock with intricate tapping clean guitars, odd meters and energetic drums"),
    ("Hard Rock", "hard rock with loud electric guitar riffs and a powerful live rock band"),
    ("Classic Rock", "70s classic rock with blues-based electric guitar and a warm live band sound"),
    ("Grunge", "90s grunge rock with sludgy distorted guitars, angst and moody vocals"),
    ("Alternative Rock", "alternative rock with big electric guitars and an anthemic chorus"),
    ("Punk", "fast energetic punk rock with raw power chords and shouted vocals"),
    ("Post-Punk", "post-punk with dark driving bass lines, cold angular guitars and detached vocals"),
    ("Emo", "emo and pop punk with emotional strained vocals and twinkly guitars"),
    ("Shoegaze", "shoegaze, a dense wall of washed out fuzzy distorted guitars and buried dreamy vocals"),
    ("Dream Pop", "dream pop with shimmering reverb-drenched guitars and soft ethereal vocals"),
    ("Post-Rock", "instrumental post-rock, slow building atmospheric guitars and soaring crescendos"),
    ("Indie Rock", "indie rock with jangly guitars, raw indie production and conversational vocals"),
    ("Psychedelic", "psychedelic rock and pop with swirling phasers, vintage organs and trippy production"),
    ("Pop", "catchy mainstream pop song with polished studio vocals and radio hook"),
    ("Dance Pop", "upbeat dance pop with a bright club beat and big vocal hook"),
    ("Synth-Pop", "80s synth-pop and new wave with analog synthesizers and drum machines"),
    ("Hyperpop", "hyperpop and digicore with extreme pitch-shifted autotuned vocals, chaotic glitchy synths and blown-out percussion"),
    ("Indie Pop", "indie pop with intimate bedroom production and gentle melodic vocals"),
    ("Indie Electronic", "indie electronic and french downtempo with warm analog synths, soft vocals and subtle beats"),
    ("K-Pop & J-Pop", "korean or japanese pop with bright high-energy production, tight choreography grooves and polished vocals"),
    ("Hip Hop", "hip hop and rap song with rhythmic spoken rapping verses over drums"),
    ("Boom Bap", "90s boom bap hip hop with dusty sampled jazz drum breaks and lyrical rapping"),
    ("Hip-Hop Trap", "hip-hop trap rap song with rapping verses, booming 808 sub-bass and crisp rolling hi-hat triplets"),
    ("Cloud Rap", "cloud rap with hazy ethereal ambient beats and autotuned melodic rap vocals"),
    ("Drill", "drill rap with sliding dark 808 bass, syncopated snares and aggressive rapping"),
    ("Phonk", "memphis drift phonk with distorted 808 cowbell melodies and chopped underground rap samples"),
    ("R&B", "smooth contemporary r&b with soulful sensual vocals and slow pocket grooves"),
    ("Soul", "classic soul music with warm emotional vocals, brass horns and a live rhythm section"),
    ("Funk & Disco", "funk and disco with slap bass, rhythmic wah guitars and an infectious dance groove"),
    ("House", "house music with a steady four-on-the-floor kick drum, groovy bassline and dancefloor rhythm"),
    ("French & Electro House", "french house and electro house with filtered disco samples, funky basslines, vocoders and club punch"),
    ("Bass & Tech House", "bass house and tech house with wobbly club basslines, crisp percussion and festival house drops"),
    ("Techno", "driving hypnotic techno with repetitive pounding four-on-the-floor kicks and dark industrial synths"),
    ("Hard Techno & Rave", "fast hard techno and rave music at high bpm with distorted industrial kicks and acid synths"),
    ("Trance", "uplifting trance with euphoric supersaw synth leads, emotional breakdowns and arpeggios"),
    ("Hardstyle", "hardstyle and hard dance with reverse bass, pitched distorted kick drums and euphoric melodies"),
    ("EDM Trap & Hybrid Bass", "electronic festival trap and hybrid bass EDM banger with aggressive distorted 808 drops, brass horn stabs, rave sirens and intense synth leads"),
    ("Future Bass & Melodic Bass", "future bass and melodic bass EDM with lush detuned supersaw chords, vocal chops and emotional heavy drops"),
    ("Drum & Bass", "drum and bass with fast 170 bpm breakbeats, snappy snares and deep rolling sub-bass"),
    ("Dubstep", "heavy dubstep and riddim with half-time drums, metallic growling bass wobbles and aggressive drops"),
    ("UK Garage & Breakbeat", "uk garage and breakbeat with shuffling two-step syncopated drums, chopped vocal samples and warm sub-bass"),
    ("Wave & Hardwave", "wave and hardwave electronic music with cinematic atmospheric reese bass, trap hi-hats and emotional soaring synths"),
    ("Ambient", "ambient electronic music with slow atmospheric drones, textured pads and no heavy drums"),
    ("IDM", "experimental electronic idm with intricate glitchy breakbeats and unusual synthesizer textures"),
    ("Trip Hop", "trip hop and downtempo with slow smoky breakbeats, deep bass and moody cinematic atmosphere"),
    ("Lo-fi & Chillwave", "lo-fi chill beats and chillwave with dusty vinyl crackle, warm hazy keys and relaxed tempo"),
    ("Synthwave", "synthwave and retrowave with 80s neon analog arpeggios and gated reverb drums"),
    ("Industrial", "industrial music with harsh metallic percussion, distorted electronics and dark aggressive mood"),
    ("Witch House", "witch house with slowed dark occult synthesizers, heavy reverb and ghostly distorted vocals"),
    ("Chiptune", "chiptune and 8-bit video game music with retro square-wave and triangle-wave synthesizers"),
    ("Jazz", "jazz music with saxophone, acoustic piano, upright bass and swinging ride cymbal drums"),
    ("Blues", "blues music with expressive electric guitar bends, shuffle rhythm and soulful vocals"),
    ("Classical", "classical music performed on solo piano, string quartet or full symphony orchestra"),
    ("Soundtrack", "cinematic film score and orchestral soundtrack with dramatic sweeping instrumental themes"),
    ("Folk & Acoustic", "acoustic folk music with fingerpicked acoustic guitar and intimate natural singing"),
    ("Country", "country music with twangy acoustic or pedal steel guitars and southern storytelling vocals"),
    ("Reggae & Dub", "reggae and dub music with offbeat skank guitar, deep hypnotic bassline and tape echo"),
    ("Latin", "latin music with salsa percussion, reggaeton dembow rhythm or nylon acoustic guitar"),
    ("Bossa Nova & Lounge", "bossa nova and smooth lounge music with gentle nylon guitar, soft brush drums and breezy chords"),
    ("Afrobeats", "afrobeats with syncopated log-drum percussion, groovy basslines and melodic vocals"),
]

SECOND_MARGIN = 0.032
SECOND_MIN_Z = 0.85
MIN_TRACKS = 4

_TAG_SPLIT = re.compile(r"\s*[;,/|]\s*")

# Canonical tag keyword -> list of candidate target genre substrings (matched case-insensitively
# against the DB's stored label names, so it works with both 24-label legacy DBs and 68-label DBs!).
# Single-element targets are unambiguous; multi-element targets split a gentle disambiguation prior
# so the MuQ-MuLan audio embedding breaks the tie (e.g. bare "trap" -> EDM Trap vs Hip-Hop Trap).
_TAG_ALIASES: dict[str, tuple[str, ...]] = {
    # Electronic / Bass / EDM
    "edm trap": ("edm trap", "trap"),
    "festival trap": ("edm trap", "trap"),
    "hybrid trap": ("edm trap", "dubstep", "trap"),
    "hard trap": ("edm trap", "dubstep"),
    "sable valley": ("edm trap", "future bass", "wave"),
    "bass music": ("edm trap", "dubstep", "future bass", "drum & bass"),
    "future bass": ("future bass", "edm trap"),
    "melodic bass": ("future bass", "dubstep"),
    "melodic dubstep": ("future bass", "dubstep"),
    "color bass": ("dubstep", "future bass"),
    "riddim": ("dubstep",),
    "brostep": ("dubstep",),
    "dubstep": ("dubstep",),
    "wave": ("wave", "ambient"),
    "hardwave": ("wave", "edm trap"),
    "french house": ("french & electro house", "house"),
    "electro house": ("french & electro house", "house"),
    "bass house": ("bass & tech house", "house"),
    "tech house": ("bass & tech house", "house", "techno"),
    "deep house": ("house",),
    "progressive house": ("house", "trance"),
    "house": ("house", "french & electro house", "bass & tech house"),
    "techno": ("techno", "hard techno"),
    "hard techno": ("hard techno", "techno"),
    "acid techno": ("techno", "hard techno"),
    "trance": ("trance",),
    "psytrance": ("trance",),
    "hardstyle": ("hardstyle",),
    "dnb": ("drum & bass",),
    "drum and bass": ("drum & bass",),
    "drum & bass": ("drum & bass",),
    "jungle": ("drum & bass", "uk garage"),
    "neurofunk": ("drum & bass",),
    "liquid dnb": ("drum & bass",),
    "uk garage": ("uk garage",),
    "ukg": ("uk garage",),
    "2-step": ("uk garage",),
    "breakbeat": ("uk garage", "trip hop"),
    "ambient": ("ambient",),
    "idm": ("idm", "ambient"),
    "glitch": ("idm", "hyperpop"),
    "trip hop": ("trip hop",),
    "trip-hop": ("trip hop",),
    "downtempo": ("trip hop", "indie electronic", "lo-fi"),
    "chillwave": ("lo-fi", "synthwave", "dream pop"),
    "lo-fi": ("lo-fi",),
    "lofi": ("lo-fi",),
    "synthwave": ("synthwave", "synth-pop"),
    "retrowave": ("synthwave",),
    "vaporwave": ("lo-fi", "synthwave"),
    "french pop": ("indie electronic", "synth-pop", "pop"),
    "electronica": ("indie electronic", "trip hop", "idm", "house"),
    "electronic": ("house", "techno", "edm trap", "dubstep", "drum & bass", "ambient", "idm", "trip hop", "indie electronic"),
    "edm": ("house", "edm trap", "future bass", "dubstep", "trance", "bass & tech house"),
    "hyperpop": ("hyperpop",),
    "digicore": ("hyperpop",),
    "glitchcore": ("hyperpop",),
    "chiptune": ("chiptune",),
    "8-bit": ("chiptune",),
    "industrial": ("industrial",),
    "witch house": ("witch house",),
    # Hip-Hop / Rap / R&B
    "trap": ("hip-hop trap", "edm trap", "trap & cloud"),
    "rap": ("hip hop", "hip-hop trap", "boom bap", "drill"),
    "hip hop": ("hip hop", "boom bap", "hip-hop trap"),
    "hip-hop": ("hip hop", "boom bap", "hip-hop trap"),
    "boom bap": ("boom bap", "hip hop"),
    "cloud rap": ("cloud rap", "trap & cloud"),
    "drill": ("drill", "hip-hop trap"),
    "phonk": ("phonk",),
    "r&b": ("r&b",),
    "rnb": ("r&b",),
    "soul": ("soul", "r&b"),
    "neo-soul": ("soul", "r&b"),
    "funk": ("funk & disco",),
    "disco": ("funk & disco", "french & electro house"),
    # Rock / Metal / Shoegaze / Indie
    "shoegaze": ("shoegaze",),
    "dream pop": ("dream pop", "shoegaze"),
    "noise pop": ("shoegaze", "indie rock", "grunge & alt"),
    "noise rock": ("shoegaze", "grunge & alt", "punk"),
    "post-rock": ("post-rock",),
    "post rock": ("post-rock",),
    "math rock": ("math rock", "post-rock", "indie rock"),
    "midwest emo": ("emo", "math rock", "indie rock"),
    "emo": ("emo",),
    "pop punk": ("emo", "punk"),
    "punk": ("punk",),
    "post-punk": ("post-punk",),
    "post punk": ("post-punk",),
    "grunge": ("grunge",),
    "alternative rock": ("alternative rock", "grunge & alt"),
    "alternative": ("alternative rock", "grunge & alt", "indie rock"),
    "indie rock": ("indie rock", "indie"),
    "indie pop": ("indie pop", "indie"),
    "indie": ("indie rock", "indie pop", "indie"),
    "psychedelic": ("psychedelic",),
    "psychedelic rock": ("psychedelic",),
    "classic rock": ("classic rock",),
    "hard rock": ("hard rock",),
    "progressive rock": ("progressive rock",),
    "prog rock": ("progressive rock",),
    "metal": ("heavy metal", "thrash metal", "metal"),
    "heavy metal": ("heavy metal", "metal"),
    "groove metal": ("thrash metal", "heavy metal", "metal"),
    "thrash metal": ("thrash metal", "metal"),
    "death metal": ("death metal", "metal"),
    "black metal": ("black metal", "metal"),
    "doom metal": ("doom & sludge", "metal"),
    "sludge metal": ("doom & sludge", "metal"),
    "metalcore": ("metalcore", "metal"),
    "nu metal": ("nu metal", "metal"),
    # Pop / Jazz / Classical / World
    "synth-pop": ("synth-pop",),
    "synthpop": ("synth-pop",),
    "new wave": ("synth-pop", "post-punk"),
    "dance pop": ("dance pop", "pop"),
    "pop": ("pop", "dance pop", "indie pop"),
    "k-pop": ("k-pop", "pop"),
    "j-pop": ("k-pop", "pop"),
    "jazz": ("jazz",),
    "blues": ("blues",),
    "classical": ("classical",),
    "piano": ("classical", "jazz"),
    "soundtrack": ("soundtrack", "classical"),
    "ost": ("soundtrack",),
    "folk": ("folk & acoustic", "acoustic & folk"),
    "acoustic": ("folk & acoustic", "acoustic & folk"),
    "country": ("country",),
    "reggae": ("reggae & dub",),
    "dub": ("reggae & dub",),
    "latin": ("latin",),
    "reggaeton": ("latin",),
    "bossa nova": ("bossa nova", "jazz"),
    "lounge": ("bossa nova", "trip hop", "indie electronic"),
    "afrobeats": ("afrobeats",),
}

# Tags too generic or noisy to become standalone microgenre playlists
_GENERIC_TAGS = {
    "", "music", "other", "unknown", "misc", "various", "rock", "pop", "electronic",
    "edm", "rap", "hip hop", "hip-hop", "metal", "alternative", "indie", "dance",
    "audio", "mp3", "flac", "eighty", "80s", "90s", "2000s", "2010s", "2020s",
}


def _ensemble_prompts(name: str, desc: str) -> list[str]:
    return [
        desc,
        f"{name} music: {desc}",
        f"a {name.lower()} track featuring {desc}",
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


def _match_tag_to_labels(raw_tag: str, label_names_lower: list[str]) -> list[tuple[int, float]]:
    """Map a track's semicolon/comma-separated genre tag string to ``(label_idx, boost)`` pairs."""
    if not raw_tag or not raw_tag.strip() or not label_names_lower:
        return []
    tokens = [t.strip().lower() for t in _TAG_SPLIT.split(raw_tag) if t.strip()]
    if not tokens:
        return []

    boosts: dict[int, float] = {}
    for tok in tokens:
        # 1. Exact or strong substring match directly against stored DB label names
        direct = [j for j, ln in enumerate(label_names_lower) if tok == ln or (len(tok) >= 4 and tok in ln)]
        if direct:
            weight = 0.115 if len(direct) == 1 else 0.055
            for j in direct:
                boosts[j] = max(boosts.get(j, 0.0), weight)
            continue

        # 2. Alias lookup (handles microgenre synonyms and homonyms like "trap")
        targets = _TAG_ALIASES.get(tok)
        if not targets:
            # Try substring match against alias keys (e.g. "melodic dubstep" inside "future/melodic dubstep")
            for k, v in _TAG_ALIASES.items():
                if len(k) >= 5 and k in tok:
                    targets = v
                    break
        if not targets:
            continue
        matched: list[int] = []
        for tgt in targets:
            for j, ln in enumerate(label_names_lower):
                if tgt in ln and j not in matched:
                    matched.append(j)
        if matched:
            # Specific unambiguous tag gets a stronger prior; broad/homonym tag gets a gentle disambiguation nudge
            weight = 0.095 if len(targets) == 1 else (0.055 if len(targets) == 2 else 0.032)
            for j in matched:
                boosts[j] = max(boosts.get(j, 0.0), weight)

    return list(boosts.items())


def _abtt_normalize(vectors: np.ndarray, alpha: float = 0.45) -> np.ndarray:
    """Gentle All-But-The-Top centering to sharpen audio-to-audio cosine neighborhoods."""
    if len(vectors) < 8:
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        return (vectors / np.maximum(norms, 1e-12)).astype(np.float32, copy=False)
    mu = vectors.mean(axis=0, keepdims=True)
    v = vectors - alpha * mu
    norms = np.linalg.norm(v, axis=1, keepdims=True)
    return (v / np.maximum(norms, 1e-12)).astype(np.float32, copy=False)


def _knn_smooth(scores: np.ndarray, vectors: np.ndarray, k: int = 6, blend: float = 0.24) -> np.ndarray:
    """Smooth track genre scores across tight sonic neighbors in 512-d embedding space."""
    n = len(vectors)
    if n < 5 or blend <= 0:
        return scores
    v = _abtt_normalize(vectors, alpha=0.45)
    # Chunked for memory efficiency on large libraries
    out = scores.copy()
    eff_k = min(k, n - 1)
    chunk = 1024
    for start in range(0, n, chunk):
        end = min(n, start + chunk)
        sim = v[start:end] @ v.T  # [B, N]
        for local_i in range(end - start):
            sim[local_i, start + local_i] = -2.0
        if eff_k < n:
            top_idx = np.argpartition(-sim, eff_k - 1, axis=1)[:, :eff_k]
        else:
            top_idx = np.broadcast_to(np.arange(n), (end - start, n))
        rows = np.arange(end - start)[:, None]
        top_sim = sim[rows, top_idx]
        # Only pull from genuinely close sonic neighbors (ABTT cosine > 0.35)
        valid = top_sim > 0.35
        weights = np.where(valid, np.exp(np.clip((top_sim - 0.5) * 6.0, -20.0, 10.0)), 0.0)
        w_sum = weights.sum(axis=1, keepdims=True)
        has_nb = (w_sum[:, 0] > 1e-6)
        if has_nb.any():
            norm_w = np.divide(weights, np.maximum(w_sum, 1e-9))
            nb_scores = np.einsum("bk,bkm->bm", norm_w, scores[top_idx])
            # Scale blend by how cohesive the neighborhood actually is
            coh = np.clip((np.where(valid, top_sim, 0.0).max(axis=1, keepdims=True) - 0.35) / 0.45, 0.0, 1.0)
            eff_b = blend * coh
            out[start:end] = np.where(has_nb[:, None], (1.0 - eff_b) * scores[start:end] + eff_b * nb_scores, scores[start:end])
    return out


def assign(
    vectors: np.ndarray,
    labels: np.ndarray,
    max_genres: int = 3,
    *,
    label_names: list[str] | None = None,
    tag_genres: list[str] | None = None,
) -> list[list[int]]:
    """Assign 1..``max_genres`` genre indices per track using calibrated audio + soft tag prior + kNN smoothing.

    Fully backward-compatible with ``assign(vectors, labels)``. Passing ``label_names`` and
    ``tag_genres`` enables the soft disambiguated metadata prior for dramatically higher accuracy.
    """
    n = len(vectors)
    m = len(labels)
    if not n or not m:
        return [[] for _ in range(n)]

    raw = (vectors @ labels.T).astype(np.float32, copy=False)

    # Layer 1: Background-floor calibrated scoring (35th percentile avoids self-suppression
    # when a library has large clusters of one genre like Classical or Metal).
    if n <= 3:
        cal = raw.copy()
        std = np.maximum(raw.std(axis=1, keepdims=True), 0.025)
        z = (raw - raw.mean(axis=1, keepdims=True)) / std
    else:
        bg_floor = np.percentile(raw, 35.0, axis=0, keepdims=True).astype(np.float32)
        col_std = raw.std(axis=0, keepdims=True).astype(np.float32)
        diversity = float(np.clip(col_std.mean() / 0.045, 0.0, 1.0))
        # Damped subtraction (max 0.72 so absolute acoustic similarity always anchors the score)
        shrink = 0.72 * (n / (n + 10.0)) * diversity
        cal = raw - shrink * bg_floor
        denom = np.maximum(col_std, 0.03)
        z = (raw - bg_floor) / denom

    # Layer 2: Soft metadata tag prior (only applied where audio does not strongly contradict the tag)
    if label_names and tag_genres and len(label_names) == m and len(tag_genres) == n:
        ln_lower = [x.lower() for x in label_names]
        prior = np.zeros_like(cal)
        for i, tg in enumerate(tag_genres):
            if not tg:
                continue
            for j, boost in _match_tag_to_labels(tg, ln_lower):
                # Gate: never let a tag force a genre whose raw audio similarity is strongly negative
                if raw[i, j] >= -0.04:
                    prior[i, j] = max(prior[i, j], boost)
        cal = cal + prior

    # Layer 3: Sonic kNN neighborhood consensus (fixes isolated interludes / noisy clips)
    smoothed = _knn_smooth(cal, vectors, k=6, blend=0.30)

    order = np.argsort(-smoothed, axis=1)
    out: list[list[int]] = []
    for i in range(n):
        # Prefer candidates whose raw audio similarity is at least weakly positive (> 0.04)
        best = int(order[i, 0])
        if raw[i, best] < 0.04:
            for cand in order[i, 1:min(5, m)]:
                if raw[i, int(cand)] >= 0.06 and smoothed[i, int(cand)] >= smoothed[i, best] - 0.06:
                    best = int(cand)
                    break
        picks = [best]
        for g_raw in order[i, 1:max_genres]:
            g = int(g_raw)
            if raw[i, g] < 0.08:
                continue
            if smoothed[i, g] < smoothed[i, best] - SECOND_MARGIN or z[i, g] < SECOND_MIN_Z:
                break
            picks.append(g)
        out.append(picks)
    return out


def discover_microgenres(
    track_ids: list[int],
    vectors: np.ndarray,
    tag_genres: list[str],
    existing_labels: list[str],
    min_tracks: int = MIN_TRACKS,
    *,
    artists: list[str] | None = None,
    existing_sets: list[set[int]] | None = None,
) -> dict[str, list[int]]:
    """Discover cohesive microgenre playlists not already represented by standard DB labels.

    Handles novel scenes (e.g. ISOxo / EDM Trap / Hybrid Trap / Color Bass / Wave / Midwest Emo):
    1. Finds specific metadata microgenre tags not already covered by an existing DB label.
    2. Requires >= 2 distinct artists (when ``artists`` is supplied) so a single heavily tagged
       album cannot spam duplicate playlists.
    3. Verifies acoustic cohesion in ABTT-centered 512-d MuQ-MuLan space so bogus/unrelated tags
       (like "Eighty" or mixed compilations) are rejected.
    4. Expands each validated microgenre to untagged or broadly-tagged tracks whose cosine
       similarity to the microgenre centroid is >= 0.68, and skips duplicates with >= 75% overlap
       with existing playlists!
    """
    n = len(track_ids)
    if n < min_tracks or not len(vectors):
        return {}

    existing_lower = [x.lower() for x in existing_labels]
    tag_buckets: dict[str, tuple[str, list[int]]] = {}
    for row_i, raw_tag in enumerate(tag_genres):
        if not raw_tag:
            continue
        for tok in _TAG_SPLIT.split(raw_tag):
            clean = tok.strip()
            low = clean.lower()
            if not clean or len(clean) < 3 or low in _GENERIC_TAGS:
                continue
            # Skip tags that already directly map to an existing DB label
            if any(low == el or (len(low) >= 5 and low in el) or (len(el) >= 5 and el in low) for el in existing_lower):
                continue
            alias_targets = _TAG_ALIASES.get(low)
            if alias_targets and any(any(tgt in el for el in existing_lower) for tgt in alias_targets):
                continue
            if low not in tag_buckets:
                tag_buckets[low] = (clean, [])
            if row_i not in tag_buckets[low][1]:
                tag_buckets[low][1].append(row_i)

    if not tag_buckets:
        return {}

    v = _abtt_normalize(vectors, alpha=0.45)
    seen_sets: list[set[int]] = [set(s) for s in (existing_sets or []) if s]
    discovered: dict[str, list[int]] = {}
    for low, (display_name, rows) in sorted(tag_buckets.items(), key=lambda kv: -len(kv[1][1])):
        if len(rows) < max(3, min_tracks - 1):
            continue
        if artists is not None:
            distinct_artists = {artists[r].strip().lower() for r in rows if r < len(artists) and artists[r].strip()}
            if len(distinct_artists) < 2:
                continue
        sub = v[rows]
        centroid = sub.mean(axis=0)
        c_norm = float(np.linalg.norm(centroid))
        if c_norm < 1e-6:
            continue
        centroid /= c_norm
        cohesion = float((sub @ centroid).mean())
        if cohesion < 0.55:
            continue
        sims = v @ centroid
        member_rows = set(rows)
        for r_idx in np.where(sims >= 0.68)[0]:
            member_rows.add(int(r_idx))
        if len(member_rows) < min_tracks:
            continue
        id_set = {int(track_ids[r]) for r in member_rows}
        # Skip if virtually identical to an existing genre playlist or already-discovered microgenre
        if any(len(id_set & prev) / max(1, len(id_set | prev)) >= 0.75 for prev in seen_sets):
            continue
        seen_sets.append(id_set)
        ordered_rows = sorted(member_rows, key=lambda r: -float(sims[r]))
        title = display_name if any(c.isupper() for c in display_name) else display_name.title()
        discovered[title] = [int(track_ids[r]) for r in ordered_rows]
    return discovered
