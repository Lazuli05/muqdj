from __future__ import annotations

import sys
from pathlib import Path


def selftest(db: str, report: str) -> int:
    """Check a packaged build headlessly: open a database, build the library, pick a DJ track, decode audio."""
    state = None
    try:
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from ..core.media import spectrum
        from .state import PlayerState

        app = QApplication.instance() or QApplication([])
        state = PlayerState()
        state.open_db(db)
        pick = state.dj.random_track() if state.dj else None
        frames = spectrum(state.tracks[pick].path) if pick is not None and pick in state.tracks else None
        shape = frames.shape if frames is not None else (0, 0)
        Path(report).write_text(
            f"ok tracks={len(state.tracks)} albums={len(state.albums)} "
            f"playlists={len(state.playlists)} dj={pick} spectrum={shape}\n"
        )
        state.shutdown()
        app.quit()
        return 0
    except Exception:
        import traceback

        if state is not None:
            try:
                state.shutdown()
            except Exception:
                pass
        Path(report).write_text(traceback.format_exc())
        return 1


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--selftest":
        return selftest(sys.argv[2], sys.argv[3])
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication

    from ..qtutil import app_icon, install_app_runtime
    from . import theme
    from .state import PlayerState
    from .window import MainWindow

    install_app_runtime("player")
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("MuQ DJ Player")
    saved_settings = QSettings("muqdj", "player")
    saved_theme = str(saved_settings.value("theme", "tuner"))
    saved_font = str(saved_settings.value("font_preset", "hybrid"))
    theme.set_theme(saved_theme)
    theme.set_font_preset(saved_font)
    app.setStyle(theme.Y2KStyle())
    app.setFont(theme.ui_font())
    app.setStyleSheet(theme.build_stylesheet())
    app.setWindowIcon(app_icon("player"))

    state = PlayerState()
    win = MainWindow(state)
    path = next((a for a in sys.argv[1:] if a.lower().endswith(".db")), None) or state.settings.value("last_db")
    win.show()
    if path and Path(str(path)).exists():
        try:
            state.open_db(str(path))
        except Exception as exc:
            state.toast.emit(f"Couldn't open {Path(str(path)).name}: {exc}")
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
