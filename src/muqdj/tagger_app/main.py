from __future__ import annotations

import argparse
import sys
from pathlib import Path


def preview(paths: list[str], apply: bool) -> int:
    """Headless: print the plan for each folder, and write it (with backups) only with --apply."""
    from PySide6.QtCore import QCoreApplication

    from . import journal as jn
    from . import lookup, plan, tags
    from .plan import echo

    app = QCoreApplication.instance() or QCoreApplication([])
    opts = plan.Options()
    net = lookup.Net()
    groups = plan.collect([Path(p) for p in paths])
    if not groups:
        echo("No MP3, FLAC or M4A files found.")
        return 1
    journal = jn.Journal(label="command line") if apply else None
    for folder, files in groups.items():
        fp = plan.plan_folder(net, folder, files, opts, echo)
        echo(f"\n== {folder}  ({fp.artist} – {fp.album})" if fp.single_album else f"\n== {folder}  (loose songs)")
        for t in fp.tracks:
            ch = t.changes()
            extra = [x for x, on in (("cover", t.use_cover), ("lyrics", t.use_lyrics)) if on]
            echo(f"  {t.file.path.name}: {t.error or (f'{t.confidence:.0%} ' + (t.source or 'no match'))}")
            for k, v in ch.items():
                echo(f"      {tags.LABELS[k]}: {t.current.get(k) or '—'}  →  {v or '(remove)'}")
            if extra:
                echo("      + " + ", ".join(extra))
        if journal is not None:
            for i, result, _ in plan.apply(fp, opts, journal):
                if i >= 0:
                    echo(f"  {fp.tracks[i].file.path.name}: {result}")
    if journal is not None and journal.entries:
        echo(f"\nBackups: {journal.dir}")
    del app
    return 0


def main():
    ap = argparse.ArgumentParser(prog="muqdj-tagger", description="MuQ DJ music tagger")
    ap.add_argument("paths", nargs="*", help="folders or songs to open")
    ap.add_argument("--cli", action="store_true", help="print the plan instead of opening the window")
    ap.add_argument("--apply", action="store_true", help="with --cli: write the plan (backups are kept)")
    args = ap.parse_args()
    if args.cli:
        return preview(args.paths, args.apply)

    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtWidgets import QApplication

    from ..player_app import theme
    from . import style
    from .window import MainWindow

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("MuQ DJ Tagger")
    app.setStyle(theme.Y2KStyle())
    app.setFont(theme.ui_font())
    app.setStyleSheet(style.STYLESHEET)
    app.setWindowIcon(theme.icon("tag", theme.AQUA, size=64))
    win = MainWindow()
    win.show()
    if args.paths:
        QTimer.singleShot(200, lambda: win.scan([Path(p) for p in args.paths]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
