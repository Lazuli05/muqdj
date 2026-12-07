"""Headless CLI for MuQ DJ: encoding, genre labels, diagnostics & maintenance.

    muqdj encode library.db "D:/Music" --device cuda --batch-size 32
    muqdj labels library.db --device cuda
    muqdj stats library.db
    muqdj verify library.db
    muqdj relink library.db "D:/OldMusic" "E:/Music"
    muqdj backup library.db library_backup.db
    muqdj vacuum library.db
"""

from __future__ import annotations

import argparse
import signal
import sys
import time
from pathlib import Path

from . import __version__
from .core.config import EncodeSettings, LockedSettings, RuntimeSettings
from .core.db import Database
from .core.logging_util import setup_logging
from .core.model import MulanModel
from .core.pipeline import EncodeJob, Progress


def main(argv=None):
    setup_logging("cli")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(prog="muqdj", description="MuQ DJ headless encoder and database utility")
    ap.add_argument("--version", action="version", version=f"muqdj {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    # encode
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

    # labels
    lab = sub.add_parser("labels", help="(re)compute the genre label vectors used for auto playlists")
    lab.add_argument("db")
    lab.add_argument("--device", default=r.device)

    # stats
    st = sub.add_parser("stats", help="show library statistics and metadata")
    st.add_argument("db")

    # verify
    ver = sub.add_parser("verify", help="check SQLite integrity and embedding health")
    ver.add_argument("db")

    # relink
    rel = sub.add_parser("relink", help="remap a moved library folder without re-encoding")
    rel.add_argument("db")
    rel.add_argument("old_root")
    rel.add_argument("new_root")

    # backup
    bak = sub.add_parser("backup", help="create a WAL-safe backup copy of the database")
    bak.add_argument("db")
    bak.add_argument("dest")

    # vacuum
    vac = sub.add_parser("vacuum", help="checkpoint WAL and reclaim unused database space")
    vac.add_argument("db")

    a = ap.parse_args(argv)

    if a.cmd == "stats":
        return _cmd_stats(a.db)
    if a.cmd == "verify":
        return _cmd_verify(a.db)
    if a.cmd == "relink":
        return _cmd_relink(a.db, a.old_root, a.new_root)
    if a.cmd == "backup":
        return _cmd_backup(a.db, a.dest)
    if a.cmd == "vacuum":
        return _cmd_vacuum(a.db)
    if a.cmd == "labels":
        return _cmd_labels(a.db, a.device)
    return _cmd_encode(a)


def _require_existing(db_path: str) -> bool:
    if not Path(db_path).is_file():
        print(f"Database not found: {db_path}", file=sys.stderr)
        return False
    return True


def _cmd_stats(db_path: str) -> int:
    if not _require_existing(db_path):
        return 1
    with Database(db_path, read_only=True) as db:
        s = db.stats()
        meta = db.all_meta()
        roots = db.library_roots()
        labels, _ = db.labels("genre")
        pls = db.playlists()
    size_mb = Path(db_path).stat().st_size / (1024 * 1024)
    print(f"Database:  {db_path} ({size_mb:.1f} MB)")
    print(f"Model:     {meta.get('model', 'not locked')} ({meta.get('embedding_dtype', '?')}, {meta.get('embedding_dim', '?')}d)")
    print(f"Tracks:    {int(s['tracks']):,}  ({s['hours']:.1f} h)")
    print(f"Segments:  {int(s['segments']):,}")
    print(f"Failures:  {int(s['failures']):,}")
    print(f"Labels:    {len(labels)} genres")
    print(f"Playlists: {len(pls)}")
    if roots:
        print("Roots:")
        for r in roots:
            status = "OK" if Path(r).exists() else "MISSING"
            print(f"  [{status}] {r}")
    return 0


def _cmd_verify(db_path: str) -> int:
    if not _require_existing(db_path):
        return 1
    with Database(db_path, read_only=True) as db:
        rep = db.health_check()
    print(f"Status:            {'OK' if rep.ok else 'ISSUES FOUND'}")
    print(f"SQLite integrity:  {rep.integrity}")
    print(f"Tracks checked:    {rep.tracks:,}")
    print(f"Corrupt BLOBs:     {rep.corrupt_embeddings}")
    print(f"NaN embeddings:    {rep.nan_embeddings}")
    print(f"Orphaned segments: {rep.orphaned_segments}")
    print(f"Missing roots:     {len(rep.missing_roots)}")
    print(f"Recorded failures: {rep.failures}")
    for note in rep.notes:
        print(f"  - {note}")
    return 0 if rep.ok else 2


def _cmd_relink(db_path: str, old_root: str, new_root: str) -> int:
    if not _require_existing(db_path):
        return 1
    with Database(db_path) as db:
        try:
            count = db.relink_library(old_root, new_root)
        except KeyError as e:
            print(str(e), file=sys.stderr)
            return 1
    print(f"Relinked {count:,} tracks to {new_root}")
    return 0


def _cmd_backup(db_path: str, dest: str) -> int:
    if not _require_existing(db_path):
        return 1
    with Database(db_path, read_only=True) as db:
        out = db.backup_to(dest)
    size_mb = out.stat().st_size / (1024 * 1024)
    print(f"Backed up database to {out} ({size_mb:.1f} MB)")
    return 0


def _cmd_vacuum(db_path: str) -> int:
    if not _require_existing(db_path):
        return 1
    before = Path(db_path).stat().st_size
    with Database(db_path) as db:
        db.vacuum()
    after = Path(db_path).stat().st_size
    saved = max(0, before - after) / (1024 * 1024)
    print(f"Vacuumed {db_path}: {before / (1024*1024):.1f} MB -> {after / (1024*1024):.1f} MB (saved {saved:.1f} MB)")
    return 0


def _cmd_labels(db_path: str, device: str) -> int:
    if not _require_existing(db_path):
        return 1
    from .core.labels import compute_label_vectors

    with Database(db_path) as db:
        model = MulanModel(db.meta("model") or LockedSettings().model_id, device)
        try:
            labels = compute_label_vectors(model)
            db.write_labels("genre", labels)
        finally:
            model.unload()
    print(f"Wrote {len(labels)} genre labels")
    return 0


def _cmd_encode(a) -> int:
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
            eta = f"{p.eta / 60:.1f} min" if p.eta is not None else "?"
            print(
                f"  {p.done + p.failed}/{p.total}  {p.clips_per_second:.1f} clips/s  "
                f"{p.realtime_factor:.0f}x realtime  eta {eta}",
                flush=True,
            )
        if p.stage == "error":
            print(p.message, file=sys.stderr)

    job = EncodeJob(
        a.db,
        a.folders,
        settings,
        lambda s: MulanModel(s.locked.model_id, s.runtime.device, s.runtime.precision),
        report,
    )

    interrupted = [False]
    prev_handler = signal.getsignal(signal.SIGINT)

    def _on_sigint(_sig, _frame):
        if not interrupted[0]:
            interrupted[0] = True
            print("\nStopping after current track… (press Ctrl+C again to force quit)", file=sys.stderr, flush=True)
            job.stop()
        else:
            raise KeyboardInterrupt

    try:
        signal.signal(signal.SIGINT, _on_sigint)
        job.run()
    except KeyboardInterrupt:
        job.stop()
        return 130
    finally:
        signal.signal(signal.SIGINT, prev_handler)

    if job.progress.stage == "error":
        return 1
    if interrupted[0] or job.progress.stage == "stopped":
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
