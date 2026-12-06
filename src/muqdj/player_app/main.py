from __future__ import annotations

import sys
from pathlib import Path


def selftest(db: str, report: str) -> int:
    """Check a packaged build headlessly: open a database, build the library, pick a DJ track, decode audio."""
    try:
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from ..core.media import spectrum
        from .state import PlayerState

        app = QApplication([])
        state = PlayerState()
        state.open_db(db)
        pick = state.dj.random_track()
        frames = spectrum(state.tracks[pick].path)
        Path(report).write_text(f"ok tracks={len(state.tracks)} albums={len(state.albums)} "
                                f"playlists={len(state.playlists)} dj={pick} spectrum={frames.shape}\n")
        app.quit()
        return 0
    except Exception:
        import traceback

        Path(report).write_text(traceback.format_exc())
        return 1


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--selftest":
        return selftest(sys.argv[2], sys.argv[3])
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QFileDialog

    from . import theme
    from .state import PlayerState
    from .window import MainWindow

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("MuQ DJ Player")
    app.setStyle(theme.Y2KStyle())
    app.setFont(theme.ui_font())
    app.setStyleSheet(theme.STYLESHEET)
    app.setWindowIcon(theme.icon("dj", theme.AQUA, size=64))

    state = PlayerState()
    win = MainWindow(state)
    path = next((a for a in sys.argv[1:] if a.endswith(".db")), None) or state.settings.value("last_db")
    win.show()
    if not path or not Path(path).exists():
        path, _ = QFileDialog.getOpenFileName(win, "Open a MuQ DJ database", str(Path.home()),
                                              "Embedding database (*.db)")
    if path:
        state.open_db(path)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
