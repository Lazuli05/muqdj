from __future__ import annotations

import os
import sys
from pathlib import Path


def selftest(report: str) -> int:
    """Check a packaged build: load the model, embed a sentence, write the result to a file."""
    try:
        from ..core.model import MulanModel

        m = MulanModel("OpenMuQ/MuQ-MuLan-large")
        v = m.embed_text(["test"])
        Path(report).write_text(f"ok device={m.device} precision={m.precision} dim={v.shape[1]}\n")
        return 0
    except Exception:
        import traceback

        Path(report).write_text(traceback.format_exc())
        return 1


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--selftest":
        return selftest(sys.argv[2])
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from . import theme
    from .state import AppState
    from .window import MainWindow

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("MuQ DJ Encoder")
    app.setStyle(theme.Y2KStyle())
    app.setFont(theme.app_font())
    check = theme.register_check_resource().replace("\\", "/")
    app.setStyleSheet(theme.STYLESHEET.replace(":/check", check))
    app.setWindowIcon(theme.icon("encode", theme.AQUA, 64))

    state = AppState()
    win = MainWindow(state)
    last = state.settings_store.value("last_db")
    if len(sys.argv) > 1 and sys.argv[1].endswith(".db"):
        last = sys.argv[1]
    if last and Path(last).exists():
        try:
            state.open_db(last)
        except Exception:
            pass
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
