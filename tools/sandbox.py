"""Import this first in any script that drives the GUI apps for testing.

It points every app's QSettings and caches at a fresh throwaway temp folder,
so a test can clear settings or open a copied database without touching the
real player, encoder and tagger settings stored on the machine.

    import sys; sys.path.insert(0, "tools"); import sandbox
"""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile

from PySide6.QtCore import QSettings

INI_DIR = tempfile.mkdtemp(prefix="muqdj_sandbox_")
os.environ["MUQDJ_NO_SPECTRUM_CACHE"] = "1"
atexit.register(lambda: shutil.rmtree(INI_DIR, ignore_errors=True))


def _fake(org="muqdj", app="app", *a, **k):
    return QSettings(os.path.join(INI_DIR, f"{app}.ini"), QSettings.IniFormat)


import muqdj.encoder_app.state as _es  # noqa: E402
import muqdj.player_app.state as _ps  # noqa: E402
import muqdj.tagger_app.library as _tl  # noqa: E402
import muqdj.tagger_app.window as _tw  # noqa: E402

for _m in (_ps, _es, _tw, _tl):
    _m.QSettings = _fake
