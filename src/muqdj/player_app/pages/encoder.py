"""The Encoder tab: what's in the open .db, and a button that opens the separate
encoder app on it. The player stays small because the model (PyTorch) only
lives in the encoder."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from PySide6.QtCore import QProcess, Qt
from PySide6.QtWidgets import QFileDialog, QGridLayout, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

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
    return tuple((p.name, p.stat().st_mtime_ns, p.stat().st_size)
                 for p in sorted(path.parent.glob(path.name + "*")) if p.is_file())


class Tile(QWidget):
    def __init__(self, caption: str):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.value = label("–")
        self.value.setFont(theme.display_font(20, 0.5))
        lay.addWidget(self.value)
        lay.addWidget(label(caption, "Section"))


class EncoderPage(QWidget):
    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.launched = False
        self.seen: tuple | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 24, 30, 24)
        root.setSpacing(18)
        top = QHBoxLayout()
        top.addWidget(label("Encoder", "Title"))
        top.addStretch(1)
        root.addLayout(top)
        root.addWidget(label("Encoding new music and refreshing the genre list run in the encoder app, which has "
                             "the model. Open it from here, and the player picks up the changes when you come back.",
                             "Sub", wrap=True))

        stats = QWidget()
        stats.setObjectName("Glass")
        grid = QGridLayout(stats)
        grid.setContentsMargins(26, 22, 26, 22)
        grid.setHorizontalSpacing(30)
        grid.setVerticalSpacing(18)
        self.tiles = {k: Tile(c) for k, c in (("tracks", "TRACKS"), ("hours", "HOURS"), ("segments", "CLIP VECTORS"),
                                              ("failures", "FAILED FILES"), ("genres", "GENRES IN USE"),
                                              ("size", "FILE SIZE"))}
        for i, t in enumerate(self.tiles.values()):
            grid.addWidget(t, i // 3, i % 3)
        root.addWidget(stats)

        info = QWidget()
        info.setObjectName("Glass")
        il = QVBoxLayout(info)
        il.setContentsMargins(26, 20, 26, 22)
        il.setSpacing(8)
        il.addWidget(label("DATABASE", "Section"))
        self.db_path = label("", "Sub", wrap=True)
        self.db_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        il.addWidget(self.db_path)
        il.addSpacing(8)
        il.addWidget(label("GENRES", "Section"))
        self.genres = label("", "Sub", wrap=True)
        il.addWidget(self.genres)
        root.addWidget(info)

        row = QHBoxLayout()
        row.setSpacing(12)
        self.open_btn = QPushButton("OPEN ENCODER")
        self.open_btn.setObjectName("PillAqua")
        self.open_btn.setIcon(theme.icon("encode", "#03202c", size=16))
        self.open_btn.setCursor(Qt.PointingHandCursor)
        self.open_btn.clicked.connect(self.open_encoder)
        reload_btn = QPushButton("RELOAD LIBRARY")
        reload_btn.setObjectName("Pill")
        reload_btn.setCursor(Qt.PointingHandCursor)
        reload_btn.clicked.connect(self.reload)
        locate = QPushButton("LOCATE ENCODER…")
        locate.setObjectName("Pill")
        locate.setCursor(Qt.PointingHandCursor)
        locate.clicked.connect(self._locate)
        for b in (self.open_btn, reload_btn, locate):
            row.addWidget(b)
        row.addStretch(1)
        root.addLayout(row)
        self.where = label("", "Faint", wrap=True)
        root.addWidget(self.where)
        root.addStretch(1)

        state.library_changed.connect(self._refresh)
        self._refresh()

    def _command(self) -> list[str] | None:
        return find_encoder(str(self.state.settings.value("encoder_path", "") or ""))

    def _refresh(self):
        db = self.state.db
        cmd = self._command()
        self.where.setText(f"Encoder: {cmd[0] if len(cmd) == 1 else 'from source (python -m muqdj.encoder_app)'}" if cmd else
                           "Encoder not found. Put the MuQ-DJ-Encoder folder next to MuQ-DJ-Player, or press Locate.")
        self.open_btn.setEnabled(cmd is not None)
        if db is None:
            self.db_path.setText("No database open")
            return
        st = db.stats()
        self.tiles["tracks"].value.setText(f"{st['tracks']:,}")
        self.tiles["hours"].value.setText(f"{st['hours']:.1f}")
        self.tiles["segments"].value.setText(f"{st['segments']:,}")
        self.tiles["failures"].value.setText(f"{st['failures']:,}")
        zones = self.state.genre_zones()
        names = db.labels("genre")[0]
        self.tiles["genres"].value.setText(f"{len(zones)} / {len(names)}")
        size = sum(p.stat().st_size for p in db.path.parent.glob(db.path.name + "*") if p.is_file())
        self.tiles["size"].value.setText(f"{size / 1e6:.1f} MB")
        self.db_path.setText(str(db.path))
        self.genres.setText(", ".join(sorted(zones)) if zones else
                            "No genres yet. Open the encoder and press Update genres on its Database page.")
        self.seen = db_signature(db.path)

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
        """Called when the player window comes back to the front: reload if the encoder changed the file."""
        db = self.state.db
        if self.launched and db is not None and self.seen is not None and db_signature(db.path) != self.seen:
            self.reload()

    def reload(self):
        if self.state.db is not None:
            self.state.reload()
            self.state.toast.emit(f"Library reloaded · {len(self.state.tracks):,} tracks")

    def _locate(self):
        path, _ = QFileDialog.getOpenFileName(self, "Find the encoder", str(Path.home()),
                                              "Encoder (MuQ-DJ-Encoder*);;All files (*)")
        if path:
            self.state.settings.setValue("encoder_path", path)
            self._refresh()
