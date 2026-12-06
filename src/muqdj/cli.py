"""Headless encoder: the same job as the GUI, for servers and cloud GPUs.

    python -m muqdj.cli encode library.db "D:/Music" --device cuda --batch-size 32
"""

from __future__ import annotations

import argparse
import sys
import time

from .core.config import EncodeSettings, LockedSettings, RuntimeSettings
from .core.model import MulanModel
from .core.pipeline import EncodeJob, Progress


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="muqdj")
    sub = ap.add_subparsers(dest="cmd", required=True)
    enc = sub.add_parser("encode", help="encode music folders into a .db file")
    enc.add_argument("db")
    enc.add_argument("folders", nargs="+")
    d = LockedSettings()
    r = RuntimeSettings()
    enc.add_argument("--model", default=d.model_id)
    enc.add_argument("--clip-seconds", type=float, default=d.clip_seconds)
    enc.add_argument("--max-clips", type=int, default=d.max_clips, help="0 = cover the whole track")
    enc.add_argument("--max-minutes", type=float, default=d.max_minutes)
    enc.add_argument("--dtype", choices=["float16", "float32"], default=d.storage_dtype)
    enc.add_argument("--no-segments", action="store_true")
    enc.add_argument("--device", default=r.device)
    enc.add_argument("--precision", choices=["bf16", "fp32"], default=r.precision)
    enc.add_argument("--batch-size", type=int, default=r.batch_size)
    enc.add_argument("--workers", type=int, default=r.decode_workers)
    lab = sub.add_parser("labels", help="(re)compute the genre label vectors used for auto playlists")
    lab.add_argument("db")
    lab.add_argument("--device", default=r.device)
    a = ap.parse_args(argv)
    if a.cmd == "labels":
        from .core.db import Database
        from .core.labels import compute_label_vectors

        db = Database(a.db)
        model = MulanModel(db.meta("model") or LockedSettings().model_id, a.device)
        labels = compute_label_vectors(model)
        db.write_labels("genre", labels)
        print(f"Wrote {len(labels)} genre labels")
        return 0

    settings = EncodeSettings(
        LockedSettings(a.model, a.clip_seconds, a.max_clips, a.max_minutes, a.dtype, not a.no_segments),
        RuntimeSettings(a.device, a.precision, a.batch_size, a.workers),
    )
    last = [0.0]

    def report(p: Progress):
        for line in p.log:
            print(line, flush=True)
        now = time.monotonic()
        if p.stage == "encoding" and now - last[0] > 1:
            last[0] = now
            eta = f"{p.eta / 60:.0f} min" if p.eta else "?"
            print(f"  {p.done + p.failed}/{p.total}  {p.clips_per_second:.1f} clips/s  {p.realtime_factor:.0f}x realtime  eta {eta}", flush=True)
        if p.stage == "error":
            print(p.message, file=sys.stderr)

    job = EncodeJob(a.db, a.folders, settings, lambda s: MulanModel(s.locked.model_id, s.runtime.device, s.runtime.precision), report)
    try:
        job.run()
    except KeyboardInterrupt:
        job.stop()
    return 1 if job.progress.stage == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
