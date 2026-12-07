"""LOAD: drop folders and configure clear, logically grouped tagger rules."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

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
        self.setMinimumHeight(272)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setAlignment(Qt.AlignCenter)
        lay.setSpacing(8)
        self.folder_ic = label()
        self.folder_ic.setPixmap(theme.icon_pixmap("folder", theme.AQUA, 46))
        self.folder_ic.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.folder_ic)
        big = label("DROP MUSIC FOLDERS HERE", "Big")
        big.setAlignment(Qt.AlignCenter)
        lay.addWidget(big)
        sub = label(
            f"Supports {tags.format_list()}. Scanning is read-only — nothing changes on disk until you review and press Apply.",
            "Sub",
            wrap=True,
        )
        sub.setAlignment(Qt.AlignCenter)
        sub.setMinimumHeight(60)
        sub.setMaximumWidth(720)
        lay.addWidget(sub, 0, Qt.AlignHCenter)
        row = QHBoxLayout()
        row.setAlignment(Qt.AlignCenter)
        row.setSpacing(12)
        self.add_folder = Blob("folder", 38, "ADD FOLDER")
        self.add_files = Blob("files", 38, "ADD FILES")
        self.add_library = Blob("albums", 38, "SCAN MY LIBRARY")
        for b in (self.add_folder, self.add_files, self.add_library):
            row.addWidget(b)
        lay.addSpacing(4)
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
            "Library folders: " + "  ·  ".join(str(r) for r in self.roots)
            if self.roots
            else "No encoded library found yet — add a folder or individual songs above."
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
        self.presets = Blob("tune", 32, "PRESETS")
        self.menu = QMenu(self.presets)
        for p in presets:
            self.menu.addAction(p, lambda p=p: self.edit.setText(p))
        self.presets.clicked.connect(lambda: self.menu.exec(self.presets.mapToGlobal(self.presets.rect().bottomLeft())))
        self.preview = QLabel("")
        self.preview.setStyleSheet(f"color: {theme.AQUA}; font-size: 12px; padding: 0 6px;")
        self.preview.setMinimumWidth(240)
        self.sample = sample
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.presets)
        lay.addWidget(self.preview, 1)
        self.edit.textChanged.connect(self._update)

    def _update(self):
        self.preview.setText("Preview: " + self.sample(self.edit.text()))
        self.changed.emit()


def _option_block(widget: QWidget, explanation: str, indent: int = 0) -> QWidget:
    wrap = QWidget()
    vl = QVBoxLayout(wrap)
    vl.setContentsMargins(indent, 0, 0, 0)
    vl.setSpacing(2)
    vl.addWidget(widget)
    desc = QLabel(explanation)
    desc.setWordWrap(True)
    desc.setStyleSheet(f"color: {theme.MUTED}; font-size: 12px; padding-left: 24px;")
    vl.addWidget(desc)
    return wrap


def _section_divider() -> QFrame:
    sep = QFrame()
    sep.setFixedHeight(1)
    sep.setStyleSheet("background: rgba(128, 128, 128, 65);")
    return sep


class LoadPage(QWidget):
    paths = Signal(list)
    options_changed = Signal()

    def __init__(self, settings):
        super().__init__()
        self.settings = settings

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

        inner = QWidget()
        scroll.setWidget(inner)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(30, 22, 30, 24)
        lay.setSpacing(14)

        lay.addWidget(label("Tag your music", "Title"))
        lay.addWidget(
            label(
                "Step 1: Choose what the tagger is allowed to change below.  "
                "Step 2: Drop folders or click Scan.  "
                "Step 3: Review every edit — full backups are saved automatically before Apply so you can always Undo.",
                "Sub",
                wrap=True,
            )
        )

        self.drop = DropZone()
        self.drop.dropped.connect(self.paths.emit)
        lay.addWidget(self.drop)

        # Logically grouped rules card
        box = glass()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(22, 18, 22, 20)
        bl.setSpacing(14)

        head = QHBoxLayout()
        head.addWidget(label("TAGGING RULES", "Section"))
        head.addSpacing(10)
        self.safety_badge = QLabel("SAFE · NON-DESTRUCTIVE")
        self.safety_badge.setStyleSheet(
            "color: #5ef2b6; background: rgba(94,242,182,22); border: 1px solid rgba(94,242,182,90);"
            "border-radius: 9px; padding: 2px 10px; font-size: 10px; font-weight: 600;"
        )
        head.addWidget(self.safety_badge)
        head.addStretch(1)
        reset_btn = QPushButton("RESET TO SAFE DEFAULTS")
        reset_btn.setObjectName("MiniChip")
        reset_btn.setCursor(Qt.PointingHandCursor)
        reset_btn.clicked.connect(self._reset_defaults)
        head.addWidget(reset_btn)
        bl.addLayout(head)

        # --- 1. METADATA TAGS ---
        bl.addWidget(label("1 · METADATA TAGS (TITLE, ARTIST, ALBUM, YEAR, TRACK #, GENRE)", "Section"))
        self.tag_group = QButtonGroup(self)
        self.fill_only = QRadioButton("Fill empty tags only  —  Default · Non-destructive")
        self.overwrite_tags = QRadioButton("Overwrite existing tags with matched values")
        self.tag_group.addButton(self.fill_only, 0)
        self.tag_group.addButton(self.overwrite_tags, 1)
        bl.addWidget(
            _option_block(
                self.fill_only,
                "Leaves all tags you already have completely untouched. Only fills in blank fields from MusicBrainz / iTunes.",
            )
        )
        bl.addWidget(
            _option_block(
                self.overwrite_tags,
                "Replaces existing tags whenever MusicBrainz / iTunes disagrees. Overwrites are highlighted in amber on Review so you can uncheck any field.",
            )
        )

        bl.addWidget(_section_divider())

        # --- 2. COVER ART ---
        bl.addWidget(label("2 · COVER ART", "Section"))
        self.cover_group = QButtonGroup(self)
        self.cover_missing_only = QRadioButton("Add cover art only when missing  —  Default · Non-destructive")
        self.replace_cover = QRadioButton("Replace already-embedded cover art")
        self.cover_group.addButton(self.cover_missing_only, 0)
        self.cover_group.addButton(self.replace_cover, 1)
        bl.addWidget(
            _option_block(
                self.cover_missing_only,
                "Downloads front cover art only for tracks that do not already have embedded front artwork.",
            )
        )
        bl.addWidget(
            _option_block(
                self.replace_cover,
                "Replaces existing embedded front cover art with the matched release's Cover Art Archive / iTunes artwork.",
            )
        )

        bl.addWidget(_section_divider())

        # --- 3. LYRICS ---
        bl.addWidget(label("3 · LYRICS", "Section"))
        self.lyrics = QCheckBox("Fetch synced lyrics (.lrc) from LRCLIB  —  Default")
        self.embed_lyrics = QCheckBox("Also embed fetched lyrics into the audio file's tags  —  Default")
        self.plain_lyrics = QCheckBox("Fall back to plain unsynced lyrics when synced lyrics aren't available  —  Off by default")
        bl.addWidget(
            _option_block(
                self.lyrics,
                "Saves a timestamped .lrc file next to songs that don't already have synced lyrics. Existing .lrc files are never overwritten.",
            )
        )
        bl.addWidget(
            _option_block(
                self.embed_lyrics,
                "Copies the fetched lyrics inside the audio file itself so other music players can show them without the .lrc sidecar.",
                indent=24,
            )
        )
        bl.addWidget(
            _option_block(
                self.plain_lyrics,
                "If LRCLIB has no timed lyrics for a song, save plain unsynced text lyrics instead of skipping.",
                indent=24,
            )
        )

        bl.addWidget(_section_divider())

        # --- 4. RENAMING ---
        bl.addWidget(label("4 · FILE & FOLDER RENAMING  (OPTIONAL · OFF BY DEFAULT)", "Section"))
        self.rename_files = QCheckBox("Rename audio files (and matching .lrc sidecars)")
        bl.addWidget(
            _option_block(
                self.rename_files,
                "Off by default. Renames files on disk to match the pattern below. Fully reversible via the Undo tab.",
            )
        )
        self.file_fmt = FormatRow(names.FILE_PRESETS, lambda t: names.render(t, names.SAMPLE) + ".flac")
        file_fmt_wrap = QWidget()
        fwl = QVBoxLayout(file_fmt_wrap)
        fwl.setContentsMargins(24, 2, 0, 4)
        fwl.addWidget(self.file_fmt)
        bl.addWidget(file_fmt_wrap)

        self.rename_folder = QCheckBox("Rename single-album folders")
        bl.addWidget(
            _option_block(
                self.rename_folder,
                "Off by default. Only renames folders where all songs belong to one album; loose or mixed folders are never renamed.",
            )
        )
        self.folder_fmt = FormatRow(
            names.FOLDER_PRESETS,
            lambda t: names.folder_name(t, "M83", "Hurry Up, We're Dreaming", "2011") + "\\",
        )
        folder_fmt_wrap = QWidget()
        fol = QVBoxLayout(folder_fmt_wrap)
        fol.setContentsMargins(24, 2, 0, 0)
        fol.addWidget(self.folder_fmt)
        bl.addWidget(folder_fmt_wrap)

        for w in (
            self.fill_only,
            self.overwrite_tags,
            self.cover_missing_only,
            self.replace_cover,
            self.lyrics,
            self.embed_lyrics,
            self.plain_lyrics,
            self.rename_files,
            self.rename_folder,
        ):
            w.toggled.connect(self._changed)
        self.file_fmt.changed.connect(self._changed)
        self.folder_fmt.changed.connect(self._changed)

        lay.addWidget(box)
        lay.addStretch(1)
        self.load()

    def _reset_defaults(self):
        o = Options()
        self._loading = True
        self.fill_only.setChecked(o.fill_only)
        self.overwrite_tags.setChecked(not o.fill_only)
        self.cover_missing_only.setChecked(not o.replace_cover)
        self.replace_cover.setChecked(o.replace_cover)
        self.lyrics.setChecked(o.lyrics)
        self.embed_lyrics.setChecked(o.embed_lyrics)
        self.plain_lyrics.setChecked(o.plain_lyrics)
        self.rename_files.setChecked(o.rename_files)
        self.rename_folder.setChecked(o.rename_folder)
        self.file_fmt.edit.setText(o.file_format)
        self.folder_fmt.edit.setText(o.folder_format)
        self._loading = False
        self._changed()

    def load(self):
        self._loading = True
        o = Options()
        s = self.settings
        b = lambda k, d: str(s.value(k, d)).lower() in ("true", "1")
        fill = b("fill_only", o.fill_only)
        rep_cov = b("replace_cover", o.replace_cover)
        self.fill_only.setChecked(fill)
        self.overwrite_tags.setChecked(not fill)
        self.cover_missing_only.setChecked(not rep_cov)
        self.replace_cover.setChecked(rep_cov)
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
        t = theme.active_theme()
        destructive = (not o.fill_only) or o.replace_cover or o.rename_files or o.rename_folder
        if destructive:
            reasons = []
            if not o.fill_only:
                reasons.append("overwrites tags")
            if o.replace_cover:
                reasons.append("replaces covers")
            if o.rename_files or o.rename_folder:
                reasons.append("renames paths")
            self.safety_badge.setText("Modifies existing: " + ", ".join(reasons))
            fg = "#9a5600" if t.is_light else "#f5b754"
            bg = "rgba(210,125,0,28)" if t.is_light else "rgba(245,183,84,24)"
            bd = "rgba(210,125,0,120)" if t.is_light else "rgba(245,183,84,110)"
            self.safety_badge.setStyleSheet(
                f"color: {fg}; background: {bg}; border: 1px solid {bd};"
                "border-radius: 9px; padding: 2px 10px; font-size: 10px; font-weight: 600;"
            )
        else:
            self.safety_badge.setText("Safe · Non-destructive (only adds missing data)")
            fg = "#0a7a42" if t.is_light else "#5ef2b6"
            bg = "rgba(16,160,85,24)" if t.is_light else "rgba(94,242,182,22)"
            bd = "rgba(16,160,85,110)" if t.is_light else "rgba(94,242,182,90)"
            self.safety_badge.setStyleSheet(
                f"color: {fg}; background: {bg}; border: 1px solid {bd};"
                "border-radius: 9px; padding: 2px 10px; font-size: 10px; font-weight: 600;"
            )

        for k, v in vars(o).items():
            self.settings.setValue(k, v)
        self.options_changed.emit()
