"""AI DJ: a small local language model chooses where the set goes next.

The model never sees audio. It is shown the library's genre and artist names, plus a mood
the listener typed or the song playing now and what came before it, and it answers with a
few genres and artists from those lists. The player turns that into a pool of tracks and
the regular DJ orders them by sound, so the model steers and the embeddings mix.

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


def build_messages(genres: list[str], artists: list[str], mood: str = "", now: str = "",
                   history: list[str] | None = None) -> list[dict]:
    lines = [f"Library genres: {', '.join(genres)}", "", f"Library artists: {', '.join(artists)}", ""]
    if mood:
        lines.append(f"The listener wants: {mood}")
    if now:
        lines.append(f"Playing now: {now}")
    if history:
        lines.append("Played before that: " + "; ".join(history))
    if mood and now:
        goal = "what should play next, keeping the listener's request in mind"
    elif mood:
        goal = "music for that request"
    else:
        goal = "what should play next so the set flows naturally from the current song"
    lines += [
        "",
        f"Choose {goal}. Pick 2 to 4 genres and 4 to 10 artists, using only names from the lists above, "
        "written exactly as they appear. Favour artists that share a scene or era with the current music, "
        "and include some that have not played yet.",
        'Reply with JSON only: {"genres": [...], "artists": [...], "note": "a short phrase describing the vibe"}',
    ]
    return [
        {"role": "system", "content": "You are a knowledgeable DJ choosing music from someone's personal library. "
                                      "You answer with JSON only."},
        {"role": "user", "content": "\n".join(lines)},
    ]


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
            out = self.model.generate(**ids, max_new_tokens=200, do_sample=True, temperature=0.7, top_p=0.9,
                                      pad_token_id=self.tok.eos_token_id)
        return self.tok.decode(out[0, ids["input_ids"].shape[1]:], skip_special_tokens=True)


def _say(obj: dict):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main():
    model = None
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
            genres, artists = req.get("genres", []), req.get("artists", [])
            text = model.reply(build_messages(genres, artists, req.get("mood", ""), req.get("now", ""),
                                              req.get("history", [])))
            _say({"id": rid, **parse_reply(text, genres, artists), "raw": text[:400]})
        except Exception as exc:
            _say({"id": rid, "error": f"{type(exc).__name__}: {exc}"})


if __name__ == "__main__":
    main()
