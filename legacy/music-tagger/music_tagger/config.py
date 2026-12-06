from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path

from .models import ProcessingOptions


def get_config_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        base = Path(appdata) / "MusicTagger"
    else:
        base = Path.home() / ".config" / "MusicTagger"
    try:
        base.mkdir(parents=True, exist_ok=True)
        return base / "settings.json"
    except OSError:
        fallback = Path.cwd() / "settings.json"
        return fallback


def load_options() -> ProcessingOptions:
    try:
        path = get_config_path()
        if not path.exists():
            return ProcessingOptions()
        data = json.loads(path.read_text(encoding="utf-8"))
        valid_fields = set(ProcessingOptions.__dataclass_fields__.keys())
        filtered = {k: v for k, v in data.items() if k in valid_fields}
        return ProcessingOptions(**filtered)
    except Exception:
        return ProcessingOptions()


def save_options(options: ProcessingOptions) -> None:
    try:
        path = get_config_path()
        path.write_text(json.dumps(asdict(options), indent=2), encoding="utf-8")
    except Exception:
        pass
