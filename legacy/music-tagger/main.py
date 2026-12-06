from __future__ import annotations

import argparse
import sys
from pathlib import Path

from music_tagger.config import load_options
from music_tagger.processor import MusicProcessor


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Music Tagger: identify albums/songs, fill missing tags, embed cover art, rename files, and fetch synced lyrics."
    )
    parser.add_argument("paths", nargs="*", help="Folders or audio files to process (supports drag-onto-exe).")
    parser.add_argument("--cli", action="store_true", help="Run headless in terminal without launching GUI.")
    parser.add_argument("--format", dest="rename_format", default=None, help="Rename format (e.g. '## - Song').")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files.")
    parser.add_argument("--overwrite-meta", action="store_true", help="Overwrite existing metadata fields.")
    parser.add_argument("--overwrite-art", action="store_true", help="Overwrite existing embedded cover art.")

    args = parser.parse_args(argv)
    input_paths = [Path(p) for p in args.paths if p]

    if args.cli:
        if not input_paths:
            print("Error: --cli requires at least one folder or file path.")
            return 2
        options = load_options()
        if args.rename_format:
            options.rename_format = args.rename_format
        if args.dry_run:
            options.dry_run = True
        if args.overwrite_meta:
            options.overwrite_metadata = True
        if args.overwrite_art:
            options.overwrite_cover_art = True

        processor = MusicProcessor()
        processor.process(input_paths, options, on_log=print)
        return 0

    from music_tagger.gui import launch_gui

    return launch_gui(initial_paths=input_paths or None)


if __name__ == "__main__":
    sys.exit(main())
