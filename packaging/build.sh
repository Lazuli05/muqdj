#!/usr/bin/env sh
# Builds dist/MuQ-DJ-Encoder/, dist/MuQ-DJ-Player/ and dist/MuQ-DJ-Tagger/ on Linux. Pass "encoder", "player" or "tagger" to build one.
set -e
cd "$(dirname "$0")/.."
for app in ${1:-encoder player tagger}; do
  .venv/bin/python -m PyInstaller "packaging/$app.spec" --noconfirm --distpath dist --workpath build
done
