"""AI DJ: a small local language model chooses where the set goes next.

The model never sees audio, and a 1.5B model is a poor judge of who belongs with whom, so
it is only asked what it is good at: choosing among a short list. With a song playing, the
embeddings first shortlist the artists nearest to it (by sound, album, scene and era) and
the model picks which of those fit next, weighing any mood the listener typed. With only a
mood, the MuQ-MuLan text tower (the same model that embedded the library) turns the words
into a point in the audio space, which finds the opening songs, and the model only names
the genres for display. The player turns each answer into a pool of tracks and the
regular DJ orders them by sound.

It runs as a separate worker process (``python -m muqdj.core.llm_dj``) speaking one JSON
object per line, so torch and the model stay out of the player process.
"""

from __future__ import annotations

import difflib
import importlib.util
import json
import re
import sys

MODEL_ID = "Qwen/Qwen2.5-1.5B-Instruct"
MODEL_SIZE = "about 3 GB"


def available() -> bool:
    if getattr(sys, "frozen", False):
        return False
    return all(importlib.util.find_spec(m) is not None for m in ("torch", "transformers"))


def build_messages(genres: dict[str, list[str]], nearby: list[str], mood: str = "", now: str = "",
                   history: list[str] | None = None) -> list[dict]:
    """``genres`` maps each library genre to a few example artists. ``nearby`` is a shortlist of
    artists the embeddings already found close to the current song, each as "Name (1980s; Soul)"."""
    lines = []
    if now:
        lines.append(f"Playing now: {now}")
    if history:
        lines.append("Played before that: " + "; ".join(history))
    if mood:
        lines.append(f"The listener asked for: {mood}")
    lines.append("")
    if nearby:
        lines.append("Artists in the library that sit close to what is playing:")
        lines += [f"- {a}" for a in nearby]
        lines += ["", "Genres in the library: " + ", ".join(genres), ""]
        task = ("Choose 3 to 6 of those artists to play next" +
                (", leaning toward what the listener asked for" if mood else
                 ", the ones that fit best with the song playing now") +
                ", and the 1 or 2 genres from the genre list that best describe them.")
    else:
        lines.append("Genres in the library, each with a few of its artists:")
        lines += [f"- {g}: {', '.join(ex)}" for g, ex in genres.items()]
        lines.append("")
        task = ("Choose the 1 to 3 genres that best fit what the listener asked for, and 2 to 5 artists "
                "listed next to them.")
    lines += [
        task + " Use names exactly as written, without the brackets.",
        'Reply with JSON only: {"genres": [...], "artists": [...], "note": "a short phrase describing the vibe"}',
    ]
    return [
        {"role": "system", "content": "You are a knowledgeable DJ choosing music from someone's personal library. "
                                      "You only choose from the names you are given. You answer with JSON only."},
        {"role": "user", "content": "\n".join(lines)},
    ]


def _bare(name: str) -> str:
    return re.sub(r"\s*\([^)]*\)$", "", name).strip()


def allowed_artists(genres: dict[str, list[str]], nearby: list[str]) -> list[str]:
    out: list[str] = []
    for n in [*nearby, *(a for ex in genres.values() for a in ex)]:
        b = _bare(n)
        if b and b not in out:
            out.append(b)
    return out


def _match(names, allowed: list[str]) -> list[str]:
    lower = {a.lower(): a for a in allowed}
    out: list[str] = []
    for n in names if isinstance(names, list) else []:
        key = str(n).strip().lower()
        hit = lower.get(key)
        if hit is None:
            close = difflib.get_close_matches(key, list(lower), n=1, cutoff=0.82)
            hit = lower[close[0]] if close else None
        if hit is not None and hit not in out:
            out.append(hit)
    return out


def parse_reply(text: str, genres: list[str], artists: list[str]) -> dict:
    found = re.search(r"\{.*\}", text or "", re.S)
    data: dict = {}
    if found:
        try:
            data = json.loads(found.group(0))
        except json.JSONDecodeError:
            data = {}
    return {
        "genres": _match(data.get("genres", []), genres),
        "artists": _match(data.get("artists", []), artists),
        "note": str(data.get("note", "")).strip()[:80],
    }


class _Model:
    def __init__(self):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        cuda = torch.cuda.is_available()
        self.torch = torch
        self.tok = AutoTokenizer.from_pretrained(MODEL_ID)
        self.model = AutoModelForCausalLM.from_pretrained(
            MODEL_ID, torch_dtype=torch.bfloat16 if cuda else torch.float32)
        self.model.to("cuda" if cuda else "cpu").eval()
        self.device = "cuda" if cuda else "cpu"

    def reply(self, messages: list[dict]) -> str:
        prompt = self.tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        ids = self.tok(prompt, return_tensors="pt").to(self.device)
        with self.torch.no_grad():
            out = self.model.generate(**ids, max_new_tokens=200, do_sample=True, temperature=0.5, top_p=0.9,
                                      pad_token_id=self.tok.eos_token_id)
        return self.tok.decode(out[0, ids["input_ids"].shape[1]:], skip_special_tokens=True)


def _say(obj: dict):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main():
    model = None
    mulan = None
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        rid = req.get("id")
        try:
            if model is None:
                _say({"status": "loading"})
                model = _Model()
                _say({"status": "ready", "device": model.device})
            genres, nearby = req.get("genres", {}), req.get("nearby", [])
            mood = req.get("mood", "")
            if mood and req.get("mood_vec"):
                if mulan is None:
                    from .config import DEFAULT_MODEL
                    from .model import MulanModel
                    mulan = MulanModel(req.get("mulan_id") or DEFAULT_MODEL, device="cpu", precision="fp32")
                v = mulan.embed_text([mood, f"{mood} music", f"a song that feels like {mood}"]).mean(0)
                _say({"id": rid, "mood_vec": (v / max(float((v * v).sum()) ** 0.5, 1e-9)).tolist()})
            text = model.reply(build_messages(genres, nearby, req.get("mood", ""), req.get("now", ""),
                                              req.get("history", [])))
            _say({"id": rid, **parse_reply(text, list(genres), allowed_artists(genres, nearby)), "raw": text[:400]})
        except Exception as exc:
            _say({"id": rid, "error": f"{type(exc).__name__}: {exc}"})


if __name__ == "__main__":
    main()
