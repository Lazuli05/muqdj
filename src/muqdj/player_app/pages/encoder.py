"""The Encoder tab: live DB coverage, unencoded count, library roots, failed files preview,
QFileSystemWatcher live auto-reload, and launcher for the separate encoder app."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QProcess, Qt, QTimer
from PySide6.QtWidgets import (QFileDialog, QGridLayout, QHBoxLayout, QProgressBar, QPushButton, QVBoxLayout, QWidget)

from .. import theme
from ..state import PlayerState
from ..widgets import label

EXE = "MuQ-DJ-Encoder.exe" if sys.platform == "win32" else "MuQ-DJ-Encoder"


def find_encoder(saved: str = "") -> list[str] | None:
    """The command that starts the encoder: a remembered path, the encoder build
    next to this player build, or (running from source) the encoder module."""
    if saved and Path(saved).is_file():
        return [saved]
    if getattr(sys, "frozen", False):
        here = Path(sys.executable).resolve().parent
        for cand in (here / EXE, here.parent / "MuQ-DJ-Encoder" / EXE):
            if cand.is_file():
                return [str(cand)]
        return None
    if importlib.util.find_spec("torch") is not None:
        return [sys.executable, "-m", "muqdj.encoder_app"]
    return None


def db_signature(path: Path) -> tuple:
    return tuple(
        (p.name, p.stat().st_mtime_ns, p.stat().st_size)
        for p in sorted(path.parent.glob(path.name + "*"))
        if p.is_file()
    )


class Tile(QWidget):
    def __init__(self, caption: str):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.value = label("–")
        self.value.setFont(theme.display_font(19, 0.5))
        lay.addWidget(self.value)
        lay.addWidget(label(caption, "Section"))


class EncoderPage(QWidget):
    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.launched = False
        self.seen: tuple | None = None
        self._watcher = QFileSystemWatcher(self)
        self._watch_debounce = QTimer(self)
        self._watch_debounce.setSingleShot(True)
        self._watch_debounce.setInterval(1200)
        self._watch_debounce.timeout.connect(self._on_watched_change)
        self._watcher.fileChanged.connect(lambda _: self._watch_debounce.start())
        self._watcher.directoryChanged.connect(lambda _: self._watch_debounce.start())

        root = QVBoxLayout(self)
        root.setContentsMargins(30, 22, 30, 20)
        root.setSpacing(14)
        top = QHBoxLayout()
        top.addWidget(label("Encoder", "Title"))
        top.addStretch(1)
        root.addLayout(top)
        root.addWidget(
            label(
                "Encoding new music and refreshing the genre list run in the encoder app, which carries the neural model. "
                "The player watches the database live and reloads automatically when new tracks finish encoding.",
                "Sub",
                wrap=True,
            )
        )

        stats = QWidget()
        stats.setObjectName("Glass")
        sl = QVBoxLayout(stats)
        sl.setContentsMargins(24, 18, 24, 18)
        sl.setSpacing(14)
        grid = QGridLayout()
        grid.setHorizontalSpacing(28)
        grid.setVerticalSpacing(14)
        self.tiles = {
            k: Tile(c)
            for k, c in (
                ("tracks", "ENCODED TRACKS"),
                ("unencoded", "UNENCODED SONGS"),
                ("hours", "HOURS"),
                ("segments", "CLIP VECTORS"),
                ("failures", "FAILED FILES"),
                ("genres", "GENRES IN USE"),
                ("size", "FILE SIZE"),
            )
        }
        for i, t in enumerate(self.tiles.values()):
            grid.addWidget(t, i // 4, i % 4)
        sl.addLayout(grid)

        cov_row = QHBoxLayout()
        cov_row.addWidget(label("ENCODING COVERAGE", "Section"))
        cov_row.addStretch(1)
        self.cov_lbl = label("—", "Faint")
        cov_row.addWidget(self.cov_lbl)
        sl.addLayout(cov_row)
        self.cov_bar = QProgressBar()
        self.cov_bar.setObjectName("AquaBar")
        self.cov_bar.setTextVisible(False)
        self.cov_bar.setRange(0, 100)
        self.cov_bar.setValue(0)
        sl.addWidget(self.cov_bar)
        root.addWidget(stats)

        info = QWidget()
        info.setObjectName("Glass")
        il = QVBoxLayout(info)
        il.setContentsMargins(24, 16, 24, 18)
        il.setSpacing(6)
        il.addWidget(label("DATABASE & LIBRARY ROOTS", "Section"))
        self.db_path = label("", "Sub", wrap=True)
        self.db_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        il.addWidget(self.db_path)
        self.roots_lbl = label("", "Faint", wrap=True)
        il.addWidget(self.roots_lbl)
        il.addSpacing(6)
        il.addWidget(label("GENRES", "Section"))
        self.genres = label("", "Sub", wrap=True)
        il.addWidget(self.genres)
        self.fail_head = label("RECENT FAILURES", "Section")
        self.fail_lbl = label("", "Faint", wrap=True)
        il.addSpacing(4)
        il.addWidget(self.fail_head)
        il.addWidget(self.fail_lbl)
        root.addWidget(info)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.open_btn = QPushButton("Open Encoder")
        self.open_btn.setObjectName("PillAqua")
        self.open_btn.setIcon(theme.icon("encode", theme.active_theme().accent_fg, size=16))
        self.open_btn.setCursor(Qt.PointingHandCursor)
        self.open_btn.clicked.connect(self.open_encoder)

        self.open_db_btn = QPushButton("Open .db…")
        self.open_db_btn.setObjectName("Pill")
        self.open_db_btn.setCursor(Qt.PointingHandCursor)
        self.open_db_btn.clicked.connect(self._open_db)

        self.reload_btn = QPushButton("Reload Library")
        self.reload_btn.setObjectName("Pill")
        self.reload_btn.setCursor(Qt.PointingHandCursor)
        self.reload_btn.clicked.connect(self.reload)

        locate = QPushButton("Locate Encoder…")
        locate.setObjectName("Pill")
        locate.setCursor(Qt.PointingHandCursor)
        locate.clicked.connect(self._locate)
        for b in (self.open_btn, self.open_db_btn, self.reload_btn, locate):
            row.addWidget(b)
        row.addStretch(1)
        root.addLayout(row)

        self.where = label("", "Faint", wrap=True)
        root.addWidget(self.where)
        root.addStretch(1)

        state.before_db_close.connect(self._clear_watcher)
        state.library_changed.connect(self._refresh)
        self._refresh()

    def _command(self) -> list[str] | None:
        return find_encoder(str(self.state.settings.value("encoder_path", "") or ""))

    def _clear_watcher(self):
        if self._watcher.files():
            self._watcher.removePaths(self._watcher.files())
        if self._watcher.directories():
            self._watcher.removePaths(self._watcher.directories())

    def _watch_db(self, db_path: Path):
        self._clear_watcher()
        targets = [str(db_path)]
        wal = Path(str(db_path) + "-wal")
        if wal.exists():
            targets.append(str(wal))
        for t in targets:
            if Path(t).exists():
                self._watcher.addPath(t)
        if db_path.parent.is_dir():
            self._watcher.addPath(str(db_path.parent))

    def _on_watched_change(self):
        db = self.state.db
        if db is None or self.seen is None:
            return
        sig = db_signature(db.path)
        if sig != self.seen:
            self.seen = sig
            self.state.reload()
            self.state.toast.emit(f"Database updated · {len(self.state.tracks):,} tracks")

    def _refresh(self):
        db = self.state.db
        cmd = self._command()
        self.where.setText(
            f"Encoder: {cmd[0] if len(cmd) == 1 else 'from source (python -m muqdj.encoder_app)'}"
            if cmd
            else "Encoder not found. Put the MuQ-DJ-Encoder folder next to MuQ-DJ-Player, or press Locate."
        )
        self.open_btn.setEnabled(cmd is not None)
        self.reload_btn.setEnabled(db is not None)

        if db is None:
            self._clear_watcher()
            for t in self.tiles.values():
                t.value.setText("–")
            self.cov_bar.setValue(0)
            self.cov_lbl.setText("Open or create a database to begin")
            self.db_path.setText("No database open — click Open .db… or launch the Encoder to create one.")
            self.roots_lbl.setText("")
            self.genres.setText("—")
            self.fail_head.hide()
            self.fail_lbl.hide()
            return

        st = db.stats()
        total_songs = len(self.state.tracks)
        enc_songs = len(self.state.encoded)
        unenc = max(0, total_songs - enc_songs)
        self.tiles["tracks"].value.setText(f"{st['tracks']:,}")
        self.tiles["unencoded"].value.setText(f"{unenc:,}")
        self.tiles["hours"].value.setText(f"{st['hours']:.1f}")
        self.tiles["segments"].value.setText(f"{st['segments']:,}")
        self.tiles["failures"].value.setText(f"{st['failures']:,}")
        zones = self.state.genre_zones()
        names = db.labels("genre")[0]
        self.tiles["genres"].value.setText(f"{len(zones)} / {len(names)}")
        size = sum(p.stat().st_size for p in db.path.parent.glob(db.path.name + "*") if p.is_file())
        self.tiles["size"].value.setText(f"{size / 1e6:.1f} MB")

        pct = int(round(100 * enc_songs / total_songs)) if total_songs else 0
        self.cov_bar.setValue(pct)
        self.cov_lbl.setText(f"{enc_songs:,} / {total_songs:,} encoded ({pct}%)")

        self.db_path.setText(str(db.path))
        roots = db.library_roots()
        self.roots_lbl.setText("Roots: " + "  ·  ".join(roots) if roots else "No library folders indexed yet.")
        self.genres.setText(
            ", ".join(sorted(zones))
            if zones
            else "No genres yet. Open the encoder and press Update genres on its Database page."
        )

        fails = db.failures()
        if fails:
            self.fail_head.show()
            self.fail_lbl.show()
            preview = [f"• {Path(fp).name}: {err[:90]}" for fp, err in fails[:4]]
            if len(fails) > 4:
                preview.append(f"… and {len(fails) - 4} more (see Database → failures)")
            self.fail_lbl.setText("\n".join(preview))
        else:
            self.fail_head.hide()
            self.fail_lbl.hide()

        self.seen = db_signature(db.path)
        self._watch_db(db.path)

    def _open_db(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open embedding database", str(Path.home()), "Embedding database (*.db);;All files (*)"
        )
        if path:
            self.state.open_db(path)

    def open_encoder(self):
        cmd = self._command()
        if cmd is None:
            self.state.toast.emit("Encoder not found")
            return
        args = cmd[1:] + ([str(self.state.db.path)] if self.state.db else [])
        if QProcess.startDetached(cmd[0], args):
            self.launched = True
            self.state.toast.emit("Opening the encoder…")
        else:
            self.state.toast.emit("Couldn't start the encoder")

    def check_for_changes(self):
        db = self.state.db
        if self.launched and db is not None and self.seen is not None and db_signature(db.path) != self.seen:
            self.reload()

    def reload(self):
        if self.state.db is not None:
            self.state.reload()
            self.state.toast.emit(f"Library reloaded · {len(self.state.tracks):,} tracks")

    def _locate(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Find the encoder", str(Path.home()), "Encoder (MuQ-DJ-Encoder*);;All files (*)"
        )
        if path:
            self.state.settings.setValue("encoder_path", path)
            self._refresh()
