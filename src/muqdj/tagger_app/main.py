from __future__ import annotations

import argparse
import sys
from pathlib import Path


def preview(paths: list[str], apply: bool, opts=None, no_cover: bool = False) -> int:
    """Headless: print the plan for each folder, and write it (with backups) only with --apply."""
    from PySide6.QtCore import QCoreApplication

    from . import journal as jn
    from . import lookup, plan, tags
    from .plan import echo

    app = QCoreApplication.instance() or QCoreApplication([])
    opts = opts or plan.Options()
    net = lookup.Net()
    groups = plan.collect([Path(p) for p in paths])
    if not groups:
        echo(f"No supported audio files ({tags.format_list()}) found.")
        return 1

    journal = jn.Journal(label="command line") if apply else None
    shared_covers = lookup.Covers(net)
    had_errors = False

    for folder, files in groups.items():
        fp = plan.plan_folder(net, folder, files, opts, echo, covers=shared_covers)
        if no_cover:
            for t in fp.tracks:
                t.use_cover = False
        header = f"\n== {folder}  ({fp.artist} – {fp.album})" if fp.single_album else f"\n== {folder}  (loose songs)"
        if opts.rename_folder and fp.new_folder and fp.new_folder != fp.folder.name:
            header += f"  →  {fp.new_folder}"
        echo(header)
        if fp.note:
            echo(f"  ! {fp.note}")
        for t in fp.tracks:
            ch = t.changes()
            extra = [x for x, on in (("cover", t.use_cover and t.cover), ("lyrics", t.use_lyrics and t.lyrics)) if on]
            rename_str = f"  →  {t.new_name}" if (t.new_name and t.new_name != t.file.path.name) else ""
            status_str = t.error or (f"{t.confidence:.0%} " + (t.source or "no match"))
            echo(f"  {t.file.path.name}{rename_str}: {status_str}")
            for k, v in ch.items():
                echo(f"      {tags.LABELS[k]}: {t.current.get(k) or '—'}  →  {v or '(remove)'}")
            if extra:
                echo("      + " + ", ".join(extra))
        if journal is not None:
            results = plan.apply(fp, opts, journal, log=echo)
            for i, result, new_path in results:
                if i < 0:
                    echo(f"  [folder] {fp.folder.name}  →  {new_path.name if new_path else ''}")
                else:
                    if result.startswith("Failed"):
                        had_errors = True
                    orig_name = fp.tracks[i].file.path.name
                    dest_note = f" → {new_path.name}" if (new_path and new_path.name != orig_name) else ""
                    echo(f"  {orig_name}{dest_note}: {result}")
    if journal is not None and journal.entries:
        echo(f"\nBackups: {journal.dir}")
    del app
    return 1 if had_errors else 0


def main():
    ap = argparse.ArgumentParser(prog="muqdj-tagger", description="MuQ DJ music tagger")
    ap.add_argument("paths", nargs="*", help="folders or songs to open")
    ap.add_argument("--cli", action="store_true", help="print the plan instead of opening the window")
    ap.add_argument("--apply", action="store_true", help="with --cli: write the plan (backups are kept)")
    ap.add_argument("--overwrite", action="store_true", help="with --cli: allow overwriting existing tags")
    ap.add_argument("--no-cover", action="store_true", help="with --cli: do not embed cover art")
    ap.add_argument("--no-lyrics", action="store_true", help="with --cli: do not fetch or write lyrics")
    ap.add_argument("--plain-lyrics", action="store_true", help="with --cli: fall back to plain lyrics")
    ap.add_argument("--rename", action="store_true", help="with --cli: rename audio files and .lrc sidecars")
    ap.add_argument("--rename-folder", action="store_true", help="with --cli: rename single-album folders")
    ap.add_argument("--file-format", default="## - Song", help="with --cli --rename: file name template")
    ap.add_argument("--folder-format", default="Artist - Album", help="with --cli --rename-folder: folder name template")
    args = ap.parse_args()
    if args.cli:
        from . import plan

        opts = plan.Options(
            fill_only=not args.overwrite,
            replace_cover=args.overwrite and not args.no_cover,
            lyrics=not args.no_lyrics,
            embed_lyrics=not args.no_lyrics,
            rename_files=args.rename,
            file_format=args.file_format,
            rename_folder=args.rename_folder,
            folder_format=args.folder_format,
            plain_lyrics=args.plain_lyrics,
        )
        return preview(args.paths, args.apply, opts=opts, no_cover=args.no_cover)

    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtWidgets import QApplication

    from .. import qtutil
    from ..player_app import theme
    from . import style
    from .window import MainWindow

    qtutil.install_app_runtime("tagger")
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("MuQ DJ Tagger")
    app.setStyle(theme.Y2KStyle())
    app.setFont(theme.ui_font())
    app.setStyleSheet(style.STYLESHEET)
    app.setWindowIcon(qtutil.app_icon("tagger"))
    win = MainWindow()
    win.show()
    if args.paths:
        QTimer.singleShot(200, lambda: win.scan([Path(p) for p in args.paths]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
