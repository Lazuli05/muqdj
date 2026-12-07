from __future__ import annotations

import os
import sys
from pathlib import Path


def selftest(source: str, report: str, *, dj_enabled: bool = True) -> int:
    """Check a packaged build headlessly: open a DB or folder, build library, verify audio decode."""
    state = None
    try:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from ..core.media import spectrum
        from .state import PlayerState

        app = QApplication.instance() or QApplication([])
        state = PlayerState(dj_enabled=dj_enabled)
        if dj_enabled and Path(source).is_file():
            state.open_db(source)
            pick = state.dj.random_track() if state.dj else None
        else:
            state.open_folder(source)
            pick = next(iter(state.tracks), None)
        frames = spectrum(state.tracks[pick].path) if pick is not None and pick in state.tracks else None
        shape = frames.shape if frames is not None else (0, 0)
        Path(report).write_text(
            f"ok dj_enabled={dj_enabled} tracks={len(state.tracks)} albums={len(state.albums)} "
            f"playlists={len(state.playlists)} pick={pick} spectrum={shape}\n"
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


def main(dj_enabled: bool | None = None):
    if dj_enabled is None:
        dj_enabled = not ("--no-dj" in sys.argv or os.environ.get("MUQDJ_NO_DJ", "").strip() in ("1", "true", "yes"))

    if len(sys.argv) == 4 and sys.argv[1] in ("--selftest", "--selftest-folder"):
        is_folder = sys.argv[1] == "--selftest-folder"
        return selftest(sys.argv[2], sys.argv[3], dj_enabled=(dj_enabled and not is_folder))

    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtWidgets import QApplication

    from ..qtutil import app_icon, install_app_runtime
    from . import theme
    from .state import PlayerState
    from .window import MainWindow

    install_app_runtime("player" if dj_enabled else "player_nodj")
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("MuQ DJ Player" if dj_enabled else "MuQ Player")

    saved_settings = QSettings("muqdj", "player")
    saved_theme = str(saved_settings.value("theme", "tuner"))
    for tid in ("liquid_metal", "apple"):
        m = saved_settings.value(f"theme_mode_{tid}")
        if isinstance(m, str) and m in ("light", "dark"):
            theme._ACTIVE_MODES[tid] = m
    theme.set_theme(saved_theme)
    app.setStyle(theme.Y2KStyle())
    app.setFont(theme.ui_font())
    app.setStyleSheet(theme.build_stylesheet())
    app.setWindowIcon(app_icon("player"))

    state = PlayerState(dj_enabled=dj_enabled)
    win = MainWindow(state)
    win.show()

    cli_args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if dj_enabled:
        db_arg = next((a for a in cli_args if a.lower().endswith(".db")), None)
        dir_arg = next((a for a in cli_args if Path(a).is_dir()), None)
        path = db_arg or state.settings.value("last_db")
        if db_arg and Path(db_arg).exists():
            try:
                state.open_db(db_arg)
            except Exception as exc:
                state.toast.emit(f"Couldn't open {Path(db_arg).name}: {exc}")
        elif dir_arg:
            try:
                state.open_folder(dir_arg)
            except Exception as exc:
                state.toast.emit(f"Couldn't open folder: {exc}")
        elif path and Path(str(path)).exists():
            try:
                state.open_db(str(path))
            except Exception as exc:
                state.toast.emit(f"Couldn't open {Path(str(path)).name}: {exc}")
        else:
            last_dir = state.settings.value("last_folder")
            if last_dir and Path(str(last_dir)).is_dir():
                try:
                    state.open_folder(str(last_dir))
                except Exception:
                    pass
    else:
        dir_arg = next((a for a in cli_args if Path(a).is_dir()), None) or state.settings.value("last_folder")
        if dir_arg and Path(str(dir_arg)).is_dir():
            try:
                state.open_folder(str(dir_arg))
            except Exception as exc:
                state.toast.emit(f"Couldn't open folder: {exc}")

    try:
        state.restore_session()
    except Exception as exc:
        state.toast.emit(f"Couldn't restore last song: {exc}")
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
