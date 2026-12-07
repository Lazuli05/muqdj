"""LOAD: drop folders, pick what the tagger may change."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QMenu,
                               QVBoxLayout, QWidget)

from ...player_app import theme
from ...player_app.widgets import label
from .. import names, tags
from ..library import library_roots
from ..plan import Options
from ..style import Blob, glass


class DropZone(QFrame):
    dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setObjectName("Drop")
        self.setAcceptDrops(True)
        self.setMinimumHeight(210)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        lay.setSpacing(10)
        ic = label()
        ic.setPixmap(theme.icon_pixmap("folder", theme.AQUA, 54))
        ic.setAlignment(Qt.AlignCenter)
        lay.addWidget(ic)
        big = label("DROP MUSIC FOLDERS HERE", "Big")
        big.setAlignment(Qt.AlignCenter)
        lay.addWidget(big)
        sub = label(f"{tags.format_list()} — nothing is written until you review and press Apply", "Sub", wrap=True)
        sub.setAlignment(Qt.AlignCenter)
        lay.addWidget(sub)
        row = QHBoxLayout()
        row.setAlignment(Qt.AlignCenter)
        row.setSpacing(12)
        self.add_folder = Blob("folder", 40, "ADD FOLDER")
        self.add_files = Blob("files", 40, "ADD FILES")
        row.addWidget(self.add_folder)
        row.addWidget(self.add_files)
        self.add_library = Blob("albums", 40, "SCAN MY LIBRARY")
        row.addWidget(self.add_library)
        lay.addSpacing(6)
        lay.addLayout(row)
        self.library_note = label("", "Sub", wrap=True)
        self.library_note.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.library_note)
        self.add_library.clicked.connect(self._library)
        self.refresh_library()
        self.add_folder.clicked.connect(self._pick_folder)
        self.add_files.clicked.connect(self._pick_files)

    def refresh_library(self):
        self.roots = library_roots()
        self.add_library.setEnabled(bool(self.roots))
        self.library_note.setText(
            "Your library: " + "  ·  ".join(str(r) for r in self.roots)
            if self.roots
            else "No library found yet. Encode one in the encoder, or add a folder."
        )

    def _library(self):
        if self.roots:
            self.dropped.emit(list(self.roots))

    def _set_active(self, on: bool):
        self.setProperty("active", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            self._set_active(True)
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self._set_active(False)

    def dropEvent(self, e):
        self._set_active(False)
        paths = [Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.dropped.emit(paths)

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Choose a music folder")
        if d:
            self.dropped.emit([Path(d)])

    def _pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Choose songs", "", tags.file_dialog_filter())
        if files:
            self.dropped.emit([Path(f) for f in files])


class FormatRow(QWidget):
    changed = Signal()

    def __init__(self, presets, sample):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.edit = QLineEdit()
        self.edit.setToolTip(
            "Tokens: ## (01)  # (1)  Song  Artist  AlbumArtist  Album  Year  Disc, "
            "or {track:02d} {title} {artist} {album} {year}"
        )
        self.presets = Blob("tune", 34, "PRESETS")
        self.menu = QMenu(self.presets)
        for p in presets:
            self.menu.addAction(p, lambda p=p: self.edit.setText(p))
        self.presets.clicked.connect(lambda: self.menu.exec(self.presets.mapToGlobal(self.presets.rect().bottomLeft())))
        self.preview = label("", "Lcd")
        self.preview.setMinimumWidth(260)
        self.sample = sample
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.presets)
        lay.addWidget(self.preview, 1)
        self.edit.textChanged.connect(self._update)

    def _update(self):
        self.preview.setText(self.sample(self.edit.text()))
        self.changed.emit()


class LoadPage(QWidget):
    paths = Signal(list)
    options_changed = Signal()

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 22, 30, 20)
        lay.setSpacing(14)
        lay.addWidget(label("Tag your music", "Title"))
        lay.addWidget(
            label(
                "Finds albums on MusicBrainz and iTunes, adds cover art and synced lyrics, "
                "and tidies file names. Every change is previewed first, and every apply can be undone.",
                "Sub",
                wrap=True,
            )
        )
        self.drop = DropZone()
        self.drop.dropped.connect(self.paths.emit)
        lay.addWidget(self.drop, 1)

        box = glass()
        g = QGridLayout(box)
        g.setContentsMargins(22, 16, 22, 18)
        g.setHorizontalSpacing(26)
        g.setVerticalSpacing(10)
        g.addWidget(label("WHAT MAY CHANGE", "Section"), 0, 0, 1, 2)
        self.fill_only = QCheckBox("Only fill empty tags (leave existing tags alone)")
        self.replace_cover = QCheckBox("Replace cover art that is already embedded")
        self.lyrics = QCheckBox("Fetch synced lyrics (.lrc) from LRCLIB")
        self.embed_lyrics = QCheckBox("Also embed the lyrics in the file's tags")
        self.plain_lyrics = QCheckBox("Fall back to plain lyrics when synced lyrics aren't available")
        self.rename_files = QCheckBox("Rename files (and their .lrc)")
        self.rename_folder = QCheckBox("Rename album folders")
        for r, c, w in (
            (1, 0, self.fill_only),
            (1, 1, self.replace_cover),
            (2, 0, self.lyrics),
            (2, 1, self.embed_lyrics),
            (3, 0, self.plain_lyrics),
            (4, 0, self.rename_files),
            (4, 1, self.rename_folder),
        ):
            g.addWidget(w, r, c)
            w.toggled.connect(self._changed)
        self.file_fmt = FormatRow(names.FILE_PRESETS, lambda t: names.render(t, names.SAMPLE) + ".flac")
        self.folder_fmt = FormatRow(
            names.FOLDER_PRESETS,
            lambda t: names.folder_name(t, "M83", "Hurry Up, We're Dreaming", "2011") + "\\",
        )
        g.addWidget(label("FILE NAME", "Section"), 5, 0, 1, 2)
        g.addWidget(self.file_fmt, 6, 0, 1, 2)
        g.addWidget(label("FOLDER NAME", "Section"), 7, 0, 1, 2)
        g.addWidget(self.folder_fmt, 8, 0, 1, 2)
        self.file_fmt.changed.connect(self._changed)
        self.folder_fmt.changed.connect(self._changed)
        lay.addWidget(box)
        self.load()

    def load(self):
        self._loading = True
        o = Options()
        s = self.settings
        b = lambda k, d: str(s.value(k, d)).lower() in ("true", "1")
        self.fill_only.setChecked(b("fill_only", o.fill_only))
        self.replace_cover.setChecked(b("replace_cover", o.replace_cover))
        self.lyrics.setChecked(b("lyrics", o.lyrics))
        self.embed_lyrics.setChecked(b("embed_lyrics", o.embed_lyrics))
        self.plain_lyrics.setChecked(b("plain_lyrics", o.plain_lyrics))
        self.rename_files.setChecked(b("rename_files", o.rename_files))
        self.rename_folder.setChecked(b("rename_folder", o.rename_folder))
        self.file_fmt.edit.setText(str(s.value("file_format", o.file_format)))
        self.folder_fmt.edit.setText(str(s.value("folder_format", o.folder_format)))
        self._loading = False
        self._changed()

    def options(self) -> Options:
        return Options(
            fill_only=self.fill_only.isChecked(),
            replace_cover=self.replace_cover.isChecked(),
            lyrics=self.lyrics.isChecked(),
            embed_lyrics=self.embed_lyrics.isChecked(),
            rename_files=self.rename_files.isChecked(),
            file_format=self.file_fmt.edit.text().strip() or "## - Song",
            rename_folder=self.rename_folder.isChecked(),
            folder_format=self.folder_fmt.edit.text().strip() or "Artist - Album",
            plain_lyrics=self.plain_lyrics.isChecked(),
        )

    def _changed(self):
        if getattr(self, "_loading", False):
            return
        self.embed_lyrics.setEnabled(self.lyrics.isChecked())
        self.plain_lyrics.setEnabled(self.lyrics.isChecked())
        self.file_fmt.setEnabled(self.rename_files.isChecked())
        self.folder_fmt.setEnabled(self.rename_folder.isChecked())
        o = self.options()
        for k, v in vars(o).items():
            self.settings.setValue(k, v)
        self.options_changed.emit()
