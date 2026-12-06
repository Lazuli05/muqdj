"""Import this first in any script that drives the GUI apps for testing.

It points every app's QSettings at throwaway ini files in the temp folder, so a
test can clear settings or open a copied database without touching the real
player, encoder and tagger settings stored in the registry.

    import sys; sys.path.insert(0, "tools"); import sandbox
"""

import os
import tempfile

from PySide6.QtCore import QSettings

INI_DIR = os.path.join(tempfile.gettempdir(), "muqdj_test_settings")


def _fake(org="muqdj", app="app", *a, **k):
    return QSettings(os.path.join(INI_DIR, f"{app}.ini"), QSettings.IniFormat)


import muqdj.encoder_app.state as _es  # noqa: E402
import muqdj.player_app.state as _ps  # noqa: E402
import muqdj.tagger_app.library as _tl  # noqa: E402
import muqdj.tagger_app.window as _tw  # noqa: E402

for _m in (_ps, _es, _tw, _tl):
    _m.QSettings = _fake
