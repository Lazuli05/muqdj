"""REVIEW: every proposed change, folder by folder, before anything is written.
Features in-place updates, auto-check on edit, side-by-side current vs proposed cover art,
local cover picker, search & quick filters, multi-select bulk editing, full lyrics viewer,
apply confirmation summary, and keyboard shortcuts."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QFileDialog,
                               QGridLayout, QHBoxLayout, QHeaderView, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ...player_app import theme
from ...player_app.widgets import CoverArt, label
from .. import lookup, tags
from ..plan import CONFIDENT, FolderPlan, TrackPlan, rename_preview, summarise
from ..style import BAD, Blob, GOOD, NEW, WARN, glass

DIM = "#7c899a"
_ROLE_FIELD = Qt.UserRole
_ROLE_PREV_TEXT = Qt.UserRole + 1


def _fmt_kb(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def _item(text: str, colour: str | None = None, tip: str = "") -> QTableWidgetItem:
    it = QTableWidgetItem(text)
    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
    if colour:
        it.setForeground(QColor(colour))
    it.setToolTip(tip or text)
    return it


def match_text(t: TrackPlan) -> tuple[str, str, str]:
    if t.error:
        return "ERROR", BAD, t.error
    if t.source == "tags":
        return "TAGGED", GOOD, "Already fully tagged, so it wasn't looked up"
    if t.source == "typed":
        return "TYPED", NEW, "Your own values"
    if t.confidence < CONFIDENT:
        return "NO MATCH", BAD, "No confident match: tags are left alone. Use Fix match to search by hand."
    pct = f"{t.confidence:.0%}"
    if t.confidence < 0.85:
        return pct, WARN, f"{t.source}: medium confidence, check before applying"
    return pct, GOOD, f"{t.source}: confident match"


def folder_line(fp: FolderPlan) -> str:
    head = f"{fp.artist} – {fp.album}" if fp.single_album and fp.album else f"{fp.folder.name}  (loose songs)"
    work = sum(t.has_work() for t in fp.tracks)
    state = {
        "ready": f"{work} to change" if work else "nothing to change",
        "applied": "applied",
        "applying": "writing…",
        "skipped": "skipped",
        "error": "error",
    }[fp.status]
    return f"{head}\n{len(fp.tracks)} songs · {state}"


def _norm_folder(p: Path) -> str:
    try:
        return os.path.normcase(str(p.resolve()))
    except OSError:
        return os.path.normcase(str(p))


class BulkEditDialog(QDialog):
    """Batch-set common album/tag fields across all selected tracks."""

    FIELDS = (
        ("album", "Album"),
        ("albumartist", "Album artist"),
        ("artist", "Artist"),
        ("date", "Year"),
        ("genre", "Genre"),
        ("disc", "Disc"),
        ("disctotal", "Discs"),
    )

    def __init__(self, count: int, seed: dict[str, str], parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Bulk Edit — {count} selected tracks")
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addWidget(label(f"Tick and edit fields to apply to all {count} selected tracks:", "Sub", wrap=True))

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.checks: dict[str, QCheckBox] = {}
        self.edits: dict[str, QLineEdit] = {}
        for row, (key, title) in enumerate(self.FIELDS):
            cb = QCheckBox(title)
            ed = QLineEdit(seed.get(key, ""))
            ed.textEdited.connect(lambda _txt, c=cb: c.setChecked(True))
            grid.addWidget(cb, row, 0)
            grid.addWidget(ed, row, 1)
            self.checks[key] = cb
            self.edits[key] = ed
        lay.addLayout(grid)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def values(self) -> dict[str, str]:
        return {k: self.edits[k].text().strip() for k, cb in self.checks.items() if cb.isChecked()}


class ReviewPage(QWidget):
    apply_requested = Signal(list)
    research_requested = Signal(object, int, str, str, str)
    rescan_requested = Signal(object)

    def __init__(self, options_fn):
        super().__init__()
        self.options_fn = options_fn
        self.plans: list[FolderPlan] = []
        self.busy = False
        self._filling = False
        self._filter_mode = "all"
        self._cur_cover_cache: dict[str, tuple[QImage | None, str]] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 14, 22, 10)
        lay.setSpacing(10)

        top = QHBoxLayout()
        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(label("Review", "Title"))
        self.summary = label("Nothing loaded yet. Drop a folder on the Load page.", "Sub")
        head.addWidget(self.summary)
        top.addLayout(head, 1)
        self.clear_btn = Blob("clear", 38, "CLEAR", tip="Forget these plans (nothing on disk changes)")
        self.apply_all = Blob("check", 38, "APPLY ALL", tip="Write every folder that is still waiting")
        top.addWidget(self.clear_btn)
        top.addWidget(self.apply_all)
        lay.addLayout(top)

        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(12)

        left = glass()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(12, 14, 12, 12)
        ll.addWidget(label("FOLDERS", "Section"))
        self.folders = QListWidget()
        self.folders.setWordWrap(True)
        ll.addWidget(self.folders, 1)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(10)

        # Folder & Cover Art comparison card
        card = glass()
        cl = QHBoxLayout(card)
        cl.setContentsMargins(14, 10, 16, 10)
        cl.setSpacing(12)

        art_row = QHBoxLayout()
        art_row.setSpacing(10)
        cur_col = QVBoxLayout()
        cur_col.setSpacing(2)
        self.cur_cover = CoverArt(reflection=0.0, tilt=False)
        self.cur_cover.setFixedSize(72, 72)
        self.cur_cover_cap = label("Current · —", "CoverCap")
        self.cur_cover_cap.setAlignment(Qt.AlignCenter)
        self.cur_cover_cap.setFixedWidth(104)
        cur_col.addWidget(self.cur_cover, 0, Qt.AlignHCenter)
        cur_col.addWidget(self.cur_cover_cap)

        prop_col = QVBoxLayout()
        prop_col.setSpacing(2)
        self.prop_cover = CoverArt(reflection=0.0, tilt=False)
        self.prop_cover.setFixedSize(72, 72)
        self.cover = self.prop_cover  # backward-compatible attribute alias
        self.prop_cover_cap = label("Proposed · —", "CoverCap")
        self.prop_cover_cap.setAlignment(Qt.AlignCenter)
        self.prop_cover_cap.setFixedWidth(104)
        prop_col.addWidget(self.prop_cover, 0, Qt.AlignHCenter)
        prop_col.addWidget(self.prop_cover_cap)

        art_row.addLayout(cur_col)
        art_row.addLayout(prop_col)
        cl.addLayout(art_row)

        info = QVBoxLayout()
        info.setSpacing(2)
        self.album = label("", "Big")
        self.artist = label("", "Sub")
        self.path = label("", "Faint")
        self.path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.note = label("", "Warn", wrap=True)
        for w in (self.album, self.artist, self.path, self.note):
            info.addWidget(w)
        info.addStretch(1)
        cl.addLayout(info, 1)

        btns = QGridLayout()
        btns.setSpacing(6)
        self.apply_one = Blob("check", 34, "APPLY FOLDER")
        self.skip_one = Blob("skip", 34, "SKIP")
        self.rescan_one = Blob("refresh", 32, "RESCAN", tip="Re-read & re-identify this folder")
        self.remove_one = Blob("clear", 32, "REMOVE", tip="Remove this folder from the review list")
        btns.addWidget(self.apply_one, 0, 0)
        btns.addWidget(self.skip_one, 0, 1)
        btns.addWidget(self.rescan_one, 1, 0)
        btns.addWidget(self.remove_one, 1, 1)
        cl.addLayout(btns)
        rl.addWidget(card)

        vsplit = QSplitter(Qt.Vertical)
        vsplit.setHandleWidth(10)
        vsplit.setChildrenCollapsible(False)

        # Tracks table + Filter bar + Bulk Edit bar
        tracks_box = glass()
        tl = QVBoxLayout(tracks_box)
        tl.setContentsMargins(14, 10, 14, 10)
        tl.setSpacing(8)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Filter tracks… (Ctrl+F)")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setMaximumWidth(230)
        self.filter_edit.setFixedHeight(28)
        filter_row.addWidget(self.filter_edit)

        self.filter_group = QButtonGroup(self)
        self.filter_group.setExclusive(True)
        self.filter_pills: dict[str, QPushButton] = {}
        for key, text in (
            ("all", "ALL"),
            ("review", "NEEDS REVIEW"),
            ("nomatch", "NO MATCH"),
            ("overwrites", "OVERWRITES"),
            ("errors", "ERRORS"),
            ("changed", "CHANGED"),
        ):
            btn = QPushButton(text)
            btn.setObjectName("FilterPill")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            if key == "all":
                btn.setChecked(True)
            btn.clicked.connect(lambda _chk, k=key: self._set_filter_mode(k))
            self.filter_group.addButton(btn)
            self.filter_pills[key] = btn
            filter_row.addWidget(btn)
        filter_row.addStretch(1)
        tl.addLayout(filter_row)

        bulk_row = QHBoxLayout()
        bulk_row.setSpacing(6)
        self.sel_label = label("SONGS · untick a song to leave it alone", "Section")
        bulk_row.addWidget(self.sel_label, 1)
        self.bulk_edit_btn = QPushButton("BULK EDIT…")
        self.bulk_autonum_btn = QPushButton("AUTO #")
        self.bulk_swap_btn = QPushButton("SWAP A/T")
        self.bulk_tick_btn = QPushButton("TICK")
        self.bulk_untick_btn = QPushButton("UNTICK")
        for b, tip in (
            (self.bulk_edit_btn, "Batch-set Album, Artist, Year, Genre, or Disc on selected tracks"),
            (self.bulk_autonum_btn, "Auto-number selected tracks 1..N"),
            (self.bulk_swap_btn, "Swap Artist and Title on selected tracks"),
            (self.bulk_tick_btn, "Include all selected tracks"),
            (self.bulk_untick_btn, "Exclude all selected tracks"),
        ):
            b.setObjectName("MiniAct")
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(tip)
            bulk_row.addWidget(b)
        tl.addLayout(bulk_row)

        self.tracks = QTableWidget(0, 6)
        self.tracks.setHorizontalHeaderLabels(["FILE", "NEW NAME", "MATCH", "TAGS", "COVER", "LYRICS"])
        self.tracks.verticalHeader().hide()
        self.tracks.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tracks.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tracks.setAlternatingRowColors(True)
        self.tracks.setShowGrid(False)
        self.tracks.verticalHeader().setDefaultSectionSize(28)
        h = self.tracks.horizontalHeader()
        for i, w in enumerate((0, 170, 82, 160, 120, 110)):
            h.setSectionResizeMode(i, QHeaderView.Stretch if not w else QHeaderView.Interactive)
            if w:
                self.tracks.setColumnWidth(i, w)
        self.tracks.setMinimumHeight(110)
        tl.addWidget(self.tracks, 1)
        vsplit.addWidget(tracks_box)

        # Track detail editor
        detail = glass()
        dl = QHBoxLayout(detail)
        dl.setContentsMargins(14, 10, 14, 10)
        dl.setSpacing(14)

        fields_col = QVBoxLayout()
        fields_col.addWidget(label("TAGS · double-click a new value to edit (auto-ticks)", "Section"))
        self.fields = QTableWidget(0, 3)
        self.fields.setHorizontalHeaderLabels(["FIELD", "NOW", "WILL BE"])
        self.fields.verticalHeader().hide()
        self.fields.setShowGrid(False)
        self.fields.verticalHeader().setDefaultSectionSize(25)
        self.fields.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.fields.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.fields.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.fields.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.fields.setMinimumHeight(140)
        fields_col.addWidget(self.fields, 1)
        dl.addLayout(fields_col, 1)

        side_w = QWidget()
        side_w.setFixedWidth(330)
        side = QVBoxLayout(side_w)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(6)
        side.addWidget(label("EXTRAS", "Section"))
        cov_row = QHBoxLayout()
        cov_row.setSpacing(6)
        self.use_cover = QCheckBox("Embed cover art")
        self.pick_cover = QPushButton("CHOOSE IMAGE…")
        self.pick_cover.setObjectName("MiniAct")
        self.pick_cover.setCursor(Qt.PointingHandCursor)
        self.pick_cover.setToolTip("Pick a local cover image for the selected track(s)")
        cov_row.addWidget(self.use_cover, 1)
        cov_row.addWidget(self.pick_cover)
        side.addLayout(cov_row)

        self.use_lyrics = QCheckBox("Write lyrics")
        side.addWidget(self.use_lyrics)
        self.lyrics_preview = QPlainTextEdit()
        self.lyrics_preview.setObjectName("LyricsView")
        self.lyrics_preview.setReadOnly(True)
        self.lyrics_preview.setPlaceholderText("No lyrics preview")
        self.lyrics_preview.setMinimumHeight(76)
        self.lyrics_preview.setMaximumHeight(130)
        side.addWidget(self.lyrics_preview)

        side.addSpacing(4)
        side.addWidget(label("FIX MATCH", "Section"))
        form = QGridLayout()
        form.setSpacing(5)
        self.q_title, self.q_artist, self.q_album = QLineEdit(), QLineEdit(), QLineEdit()
        self.q_title.setPlaceholderText("Song title")
        self.q_artist.setPlaceholderText("Artist")
        self.q_album.setPlaceholderText("Album (optional)")
        for e in (self.q_title, self.q_artist, self.q_album):
            e.setMinimumHeight(28)
        form.addWidget(self.q_title, 0, 0)
        form.addWidget(self.q_artist, 1, 0)
        self.search = Blob("search", 30, "SEARCH", tip="Look this song up again. Only the preview changes.")
        album_row = QHBoxLayout()
        album_row.setSpacing(6)
        album_row.addWidget(self.q_album, 1)
        album_row.addWidget(self.search)
        form.addLayout(album_row, 2, 0)
        side.addLayout(form)
        dl.addWidget(side_w)

        vsplit.addWidget(detail)
        vsplit.setStretchFactor(0, 3)
        vsplit.setStretchFactor(1, 2)
        vsplit.setSizes([520, 320])
        rl.addWidget(vsplit, 1)

        split.addWidget(right)
        split.setSizes([250, 1020])
        split.setStretchFactor(1, 1)
        lay.addWidget(split, 1)

        # Signal connections
        self.folders.currentRowChanged.connect(self._show_folder)
        self.tracks.itemSelectionChanged.connect(self._show_track)
        self.tracks.itemChanged.connect(self._track_toggled)
        self.fields.itemChanged.connect(self._field_changed)
        self.use_cover.toggled.connect(self._extras_changed)
        self.use_lyrics.toggled.connect(self._extras_changed)
        self.pick_cover.clicked.connect(self._choose_cover)
        self.filter_edit.textChanged.connect(self._apply_filter)

        self.apply_one.clicked.connect(lambda: self._apply([self.current()] if self.current() else [], confirm=False))
        self.apply_all.clicked.connect(self._apply_all_clicked)
        self.skip_one.clicked.connect(self._toggle_skip)
        self.rescan_one.clicked.connect(self._rescan_current)
        self.remove_one.clicked.connect(self._remove_current)
        self.clear_btn.clicked.connect(self.clear)
        self.search.clicked.connect(self._research)
        for e in (self.q_title, self.q_artist, self.q_album):
            e.returnPressed.connect(self._research)

        self.bulk_edit_btn.clicked.connect(self._bulk_edit)
        self.bulk_autonum_btn.clicked.connect(self._bulk_autonumber)
        self.bulk_swap_btn.clicked.connect(self._bulk_swap_artist_title)
        self.bulk_tick_btn.clicked.connect(lambda: self._bulk_set_include(True))
        self.bulk_untick_btn.clicked.connect(lambda: self._bulk_set_include(False))

        # Keyboard shortcuts scoped to ReviewPage
        sc_find = QShortcut(QKeySequence("Ctrl+F"), self)
        sc_find.setContext(Qt.WidgetWithChildrenShortcut)
        sc_find.activated.connect(self._focus_filter)

        sc_next = QShortcut(QKeySequence("Alt+Down"), self)
        sc_next.setContext(Qt.WidgetWithChildrenShortcut)
        sc_next.activated.connect(lambda: self._jump_unmatched(1))

        sc_prev = QShortcut(QKeySequence("Alt+Up"), self)
        sc_prev.setContext(Qt.WidgetWithChildrenShortcut)
        sc_prev.activated.connect(lambda: self._jump_unmatched(-1))

        for seq in ("Ctrl+Return", "Ctrl+Enter"):
            sc_app = QShortcut(QKeySequence(seq), self)
            sc_app.setContext(Qt.WidgetWithChildrenShortcut)
            sc_app.activated.connect(self._shortcut_apply)

        self.set_busy(False)

    def current(self) -> FolderPlan | None:
        i = self.folders.currentRow()
        return self.plans[i] if 0 <= i < len(self.plans) else None

    def selected_tracks(self) -> list[int]:
        sm = self.tracks.selectionModel()
        if sm is None:
            return []
        return sorted({idx.row() for idx in sm.selectedRows() if not self.tracks.isRowHidden(idx.row())})

    def current_track(self) -> int:
        rows = self.selected_tracks()
        if rows:
            return rows[0]
        cur = self.tracks.currentRow()
        return cur if cur >= 0 and not self.tracks.isRowHidden(cur) else -1

    def invalidate_cover_cache(self, paths: list[str] | None = None):
        if paths is None:
            self._cur_cover_cache.clear()
        else:
            for p in paths:
                self._cur_cover_cache.pop(os.path.normcase(str(p)), None)

    def add(self, fp: FolderPlan):
        key = _norm_folder(fp.folder)
        for idx, existing in enumerate(self.plans):
            if _norm_folder(existing.folder) == key:
                self.plans[idx] = fp
                self.folders.item(idx).setText(folder_line(fp))
                if self.folders.currentRow() == idx:
                    self._show_folder(idx)
                self._summary()
                self.set_busy(self.busy)
                return
        self.plans.append(fp)
        self.folders.addItem(QListWidgetItem(folder_line(fp)))
        if self.folders.currentRow() < 0:
            self.folders.setCurrentRow(0)
        self._summary()
        self.set_busy(self.busy)

    def clear(self):
        if self.busy:
            return
        self.plans.clear()
        self._cur_cover_cache.clear()
        self.folders.clear()
        self.tracks.setRowCount(0)
        self.fields.setRowCount(0)
        self._show_folder(-1)
        self._summary()

    def set_busy(self, busy: bool):
        self.busy = busy
        ready = any(p.status == "ready" for p in self.plans)
        fp = self.current()
        is_ready = fp is not None and fp.status == "ready"
        is_skipped = fp is not None and fp.status == "skipped"
        self.apply_one.setEnabled(not busy and is_ready)
        self.skip_one.setEnabled(not busy and (is_ready or is_skipped))
        self.skip_one.setText("UNSKIP" if is_skipped else "SKIP")
        self.rescan_one.setEnabled(not busy and fp is not None)
        self.remove_one.setEnabled(not busy and fp is not None)
        self.apply_all.setEnabled(not busy and ready)
        self.clear_btn.setEnabled(not busy and bool(self.plans))
        self.fields.setEditTriggers(
            QAbstractItemView.NoEditTriggers
            if busy
            else (QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        )
        self._update_track_action_buttons()

    def _update_track_action_buttons(self):
        fp = self.current()
        sel = self.selected_tracks()
        editable_folder = not self.busy and fp is not None and fp.status == "ready"
        has_sel = bool(sel) and editable_folder
        for b in (self.bulk_edit_btn, self.bulk_autonum_btn, self.bulk_swap_btn, self.bulk_tick_btn, self.bulk_untick_btn):
            b.setEnabled(has_sel)
        idx = self.current_track()
        t = fp.tracks[idx] if fp and 0 <= idx < len(fp.tracks) else None
        can_track = editable_folder and t is not None and not t.error
        self.search.setEnabled(can_track)
        for e in (self.q_title, self.q_artist, self.q_album):
            e.setEnabled(can_track)
        self.pick_cover.setEnabled(has_sel)
        if len(sel) > 1:
            self.sel_label.setText(f"SONGS · {len(sel)} selected")
        else:
            self.sel_label.setText("SONGS · untick a song to leave it alone")

    def refresh(self, fp: FolderPlan):
        if fp not in self.plans:
            return
        i = self.plans.index(fp)
        self.folders.item(i).setText(folder_line(fp))
        if self.current() is fp:
            if self.tracks.rowCount() == len(fp.tracks):
                self._update_folder_card(fp)
                self._filling = True
                for r in range(len(fp.tracks)):
                    self._update_track_row(fp, r)
                self._filling = False
                self._apply_filter()
                self._show_track()
            else:
                row = self.current_track()
                self._show_folder(i)
                if 0 <= row < len(fp.tracks):
                    self.tracks.selectRow(row)
        self._summary()
        self.set_busy(self.busy)

    def _summary(self):
        if not self.plans:
            self.summary.setText("Nothing loaded yet. Drop a folder on the Load page.")
            return
        songs = sum(len(p.tracks) for p in self.plans)
        ready = sum(p.status == "ready" for p in self.plans)
        work = sum(t.has_work() for p in self.plans if p.status == "ready" for t in p.tracks)
        self.summary.setText(f"{len(self.plans)} folders · {songs} songs · {ready} waiting · {work} songs to change")

    def _load_current_cover(self, t: TrackPlan | None) -> tuple[QImage | None, str]:
        if t is None or t.error:
            return None, "Current · —"
        if not t.file.has_cover:
            return None, "Current · None"
        key = os.path.normcase(str(t.file.path))
        if key in self._cur_cover_cache:
            return self._cur_cover_cache[key]
        raw = tags.read_cover(t.file.path)
        if not raw:
            res = (None, "Current · None")
        else:
            data, _mime = raw
            img = QImage.fromData(data)
            if img.isNull():
                res = (None, "Current · Invalid")
            else:
                res = (img, f"Current · {img.width()}×{img.height()} · {_fmt_kb(len(data))}")
        if len(self._cur_cover_cache) > 256:
            self._cur_cover_cache.clear()
        self._cur_cover_cache[key] = res
        return res

    def _update_cover_previews(self, fp: FolderPlan | None, t: TrackPlan | None):
        if fp is None:
            self.cur_cover.set_image(None)
            self.cur_cover_cap.setText("Current · —")
            self.prop_cover.set_image(None)
            self.prop_cover_cap.setText("Proposed · —")
            return
        cur_img, cur_cap = self._load_current_cover(t)
        self.cur_cover.set_image(cur_img)
        self.cur_cover_cap.setText(cur_cap)

        prop = t.cover if t is not None else fp.cover
        if prop is not None:
            pimg = QImage.fromData(prop.data)
            self.prop_cover.set_image(pimg if not pimg.isNull() else None)
            self.prop_cover_cap.setText(f"Proposed · {prop.width}×{prop.height} · {_fmt_kb(len(prop.data))}")
        else:
            self.prop_cover.set_image(None)
            self.prop_cover_cap.setText("Proposed · None")

    def _update_folder_card(self, fp: FolderPlan | None):
        if fp is None:
            self.album.setText("")
            self.artist.setText("")
            self.path.setText("")
            self.note.setText("")
            self._update_cover_previews(None, None)
            return
        self.album.setText(fp.album if fp.single_album else fp.folder.name)
        bits = [fp.artist, fp.year] if fp.single_album else ["Loose songs: the folder name is kept"]
        status = {"applied": "APPLIED", "skipped": "SKIPPED", "error": "ERROR"}.get(fp.status)
        self.artist.setText("  ·  ".join(b for b in bits + ([status] if status else []) if b))
        new = f"   »   {fp.new_folder}" if fp.new_folder and fp.new_folder != fp.folder.name else ""
        self.path.setText(str(fp.folder) + new)
        self.note.setText(fp.note)

    def _update_track_row(self, fp: FolderPlan, r: int):
        """Update one track table row in-place without destroying rows or scroll position."""
        t = fp.tracks[r]
        f = self.tracks.item(r, 0)
        if f is None:
            f = _item("")
            self.tracks.setItem(r, 0, f)
        f.setText(t.file.path.name)
        f.setToolTip(t.result or str(t.file.path))
        if t.result:
            f.setForeground(QColor(BAD if t.result.startswith("Failed") else GOOD))
        else:
            f.setForeground(QColor(theme.TEXT))
        flags = (f.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsEditable
        if t.error:
            flags &= ~Qt.ItemIsEnabled
        else:
            flags |= Qt.ItemIsEnabled
        f.setFlags(flags)
        f.setCheckState(Qt.Checked if t.include and not t.error else Qt.Unchecked)

        renamed = bool(t.new_name and t.new_name != t.file.path.name)
        self.tracks.setItem(r, 1, _item(t.new_name if renamed else "—", NEW if renamed else DIM))
        mt, mc, tip = match_text(t)
        self.tracks.setItem(r, 2, _item(mt, mc, tip))
        ch = t.changes()
        overwrites = [k for k in ch if t.current.get(k)]
        text = ", ".join(tags.LABELS[k] for k in sorted(ch, key=tags.ALL_FIELDS.index)) or "—"
        self.tracks.setItem(
            r, 3,
            _item(
                text,
                WARN if overwrites else (NEW if ch else DIM),
                "Overwrites: " + ", ".join(tags.LABELS[k] for k in overwrites) if overwrites else text,
            ),
        )
        self.tracks.setItem(
            r, 4,
            _item(t.cover_note if not t.cover or t.use_cover else "Off", NEW if t.use_cover else DIM),
        )
        self.tracks.setItem(
            r, 5,
            _item(t.lyrics_note if not t.lyrics or t.use_lyrics else "Off", NEW if t.use_lyrics else DIM),
        )

    def _show_folder(self, i: int):
        fp = self.plans[i] if 0 <= i < len(self.plans) else None
        self._filling = True
        self.tracks.setRowCount(0)
        self._update_folder_card(fp)
        if fp is None:
            self._filling = False
            self._show_track()
            self.set_busy(self.busy)
            return
        self.tracks.setRowCount(len(fp.tracks))
        for r in range(len(fp.tracks)):
            self._update_track_row(fp, r)
        self._filling = False
        self._apply_filter()
        first_vis = next((r for r in range(len(fp.tracks)) if not self.tracks.isRowHidden(r)), -1)
        if first_vis >= 0:
            self.tracks.selectRow(first_vis)
        else:
            self._show_track()
        self.set_busy(self.busy)

    def _track_matches_filter(self, t: TrackPlan, query: str) -> bool:
        mode = self._filter_mode
        if mode == "review":
            overwrites = any(t.current.get(k) for k in t.changes())
            if t.error or (t.confidence >= 0.85 and not overwrites):
                return False
        elif mode == "nomatch":
            if t.error or t.confidence >= CONFIDENT or t.source in ("tags", "typed"):
                return False
        elif mode == "overwrites":
            if not any(t.current.get(k) for k in t.changes()):
                return False
        elif mode == "errors":
            if not t.error and not t.result.startswith("Failed"):
                return False
        elif mode == "changed":
            if not t.has_work():
                return False
        if query:
            hay = " ".join(
                (
                    t.file.path.name,
                    t.new_name,
                    t.current.get("title", ""),
                    t.current.get("artist", ""),
                    t.current.get("album", ""),
                    t.proposed.get("title", ""),
                    t.proposed.get("artist", ""),
                    t.proposed.get("album", ""),
                    t.error,
                )
            ).lower()
            if query not in hay:
                return False
        return True

    def _set_filter_mode(self, mode: str):
        self._filter_mode = mode
        self._apply_filter()

    def _apply_filter(self):
        fp = self.current()
        if fp is None:
            return
        q = self.filter_edit.text().strip().lower()
        for r, t in enumerate(fp.tracks):
            self.tracks.setRowHidden(r, not self._track_matches_filter(t, q))

    def _show_track(self):
        fp, i = self.current(), self.current_track()
        t = fp.tracks[i] if fp and 0 <= i < len(fp.tracks) else None
        was = self._filling
        self._filling = True
        self._update_cover_previews(fp, t)
        self.fields.setRowCount(0)
        editable = not self.busy and t is not None and fp is not None and fp.status == "ready" and not t.error
        if t is not None:
            for k in tags.ALL_FIELDS:
                now, new = t.current.get(k, ""), t.proposed.get(k, "")
                if k in tags.IDS and not now and not new:
                    continue
                r = self.fields.rowCount()
                self.fields.insertRow(r)
                k_item = _item(tags.LABELS[k], theme.MUTED)
                k_item.setData(_ROLE_FIELD, k)
                self.fields.setItem(r, 0, k_item)
                self.fields.setItem(r, 1, _item(now or "—", theme.TEXT if now else DIM))
                it = QTableWidgetItem(new)
                it.setData(_ROLE_PREV_TEXT, new)
                flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable
                if editable:
                    flags |= Qt.ItemIsEditable
                it.setFlags(flags)
                differs = new != now
                it.setCheckState(Qt.Checked if k in t.accept and differs else Qt.Unchecked)
                it.setForeground(QColor((WARN if now else NEW) if k in t.accept and differs else DIM))
                it.setToolTip("Will overwrite the current value" if now and differs else "")
                self.fields.setItem(r, 2, it)
        self.use_cover.setEnabled(editable and t is not None and t.cover is not None)
        self.use_cover.setChecked(bool(t and t.use_cover))
        self.use_cover.setText(
            f"Embed cover ({t.cover.source}, {t.cover.width}×{t.cover.height})"
            if t and t.cover
            else "Embed cover (none)"
        )
        self.use_lyrics.setEnabled(editable and t is not None and bool(t.lyrics))
        self.use_lyrics.setChecked(bool(t and t.use_lyrics))
        if t is None:
            self.lyrics_preview.setPlainText("")
        elif t.lyrics:
            self.lyrics_preview.setPlainText(t.lyrics.strip())
        elif t.lyrics_note == "Instrumental":
            self.lyrics_preview.setPlainText("(Instrumental track)")
        elif t.file.lrc and t.file.lrc.exists():
            existing = tags.read_text(t.file.lrc)
            self.lyrics_preview.setPlainText(existing.strip() if existing else "")
        elif t.file.lyrics:
            self.lyrics_preview.setPlainText(t.file.lyrics.strip())
        else:
            self.lyrics_preview.setPlainText("")

        if t is not None and not t.error:
            self.q_title.setText(t.proposed.get("title") or t.current.get("title") or t.file.path.stem)
            self.q_artist.setText(t.proposed.get("artist") or t.current.get("artist") or "")
            self.q_album.setText(t.proposed.get("album") or t.current.get("album") or "")
        else:
            # Clear stale Fix Match inputs when selecting empty or error folders/tracks
            self.q_title.clear()
            self.q_artist.clear()
            self.q_album.clear()

        self._filling = was
        self._update_track_action_buttons()

    def _changed(self, fp: FolderPlan):
        """Re-summarise, re-preview renames, and update UI rows in-place without wiping scroll/selection."""
        summarise(fp)
        rename_preview(fp, self.options_fn())
        if fp not in self.plans:
            return
        i = self.plans.index(fp)
        self.folders.item(i).setText(folder_line(fp))
        if self.current() is fp:
            self._update_folder_card(fp)
            self._filling = True
            for r in range(len(fp.tracks)):
                self._update_track_row(fp, r)
            self._filling = False
            self._apply_filter()
            idx = self.current_track()
            t = fp.tracks[idx] if 0 <= idx < len(fp.tracks) else None
            self._update_cover_previews(fp, t)
        self._summary()
        self.set_busy(self.busy)

    def _track_toggled(self, item: QTableWidgetItem):
        fp = self.current()
        if self._filling or fp is None or item.column() != 0 or not 0 <= item.row() < len(fp.tracks):
            return
        if self.busy:
            self._filling = True
            item.setCheckState(Qt.Checked if fp.tracks[item.row()].include else Qt.Unchecked)
            self._filling = False
            return
        fp.tracks[item.row()].include = item.checkState() == Qt.Checked
        self._changed(fp)

    def _field_changed(self, item: QTableWidgetItem):
        fp, i = self.current(), self.current_track()
        if self._filling or fp is None or i < 0 or item.column() != 2:
            return
        if self.busy:
            self._show_track()
            return
        t = fp.tracks[i]
        k = self.fields.item(item.row(), 0).data(_ROLE_FIELD)
        new_val = item.text().strip()
        prev_val = item.data(_ROLE_PREV_TEXT)
        now = t.current.get(k, "")

        self._filling = True
        if new_val != prev_val:
            # User edited the cell text: auto-check the checkbox!
            t.proposed[k] = new_val
            item.setData(_ROLE_PREV_TEXT, new_val)
            if new_val != now:
                t.accept.add(k)
                item.setCheckState(Qt.Checked)
            else:
                t.accept.discard(k)
                item.setCheckState(Qt.Unchecked)
        else:
            if item.checkState() == Qt.Checked:
                t.accept.add(k)
            else:
                t.accept.discard(k)
        differs = new_val != now
        checked = k in t.accept and differs
        item.setForeground(QColor((WARN if now else NEW) if checked else DIM))
        item.setToolTip("Will overwrite the current value" if now and differs else "")
        self._filling = False
        self._changed(fp)

    def _extras_changed(self):
        fp, i = self.current(), self.current_track()
        if self._filling or fp is None or i < 0:
            return
        if self.busy:
            self._show_track()
            return
        t = fp.tracks[i]
        t.use_cover = self.use_cover.isChecked() and t.cover is not None
        t.use_lyrics = self.use_lyrics.isChecked() and bool(t.lyrics)
        self._changed(fp)

    def _choose_cover(self):
        fp = self.current()
        sel = self.selected_tracks()
        if self.busy or fp is None or fp.status != "ready" or not sel:
            return
        img_path, _ = QFileDialog.getOpenFileName(
            self, "Choose cover image", str(fp.folder), "Images (*.jpg *.jpeg *.png *.webp *.bmp)"
        )
        if not img_path:
            return
        try:
            raw = Path(img_path).read_bytes()
        except OSError as exc:
            QMessageBox.warning(self, "Choose Image", f"Could not read image:\n{exc}")
            return
        cov = lookup.normalise_image(raw, f"file: {Path(img_path).name}", allow_small=True)
        if cov is None:
            QMessageBox.warning(self, "Choose Image", "That file is not a valid image (minimum 50×50 pixels).")
            return
        for r in sel:
            t = fp.tracks[r]
            if t.error:
                continue
            t.cover = cov
            t.use_cover = True
            t.cover_note = f"New: {cov.source}"
        self._changed(fp)
        self._show_track()

    # --- Bulk Edit actions ---
    def _bulk_edit(self):
        fp = self.current()
        sel = [r for r in self.selected_tracks() if not fp.tracks[r].error] if fp else []
        if self.busy or fp is None or fp.status != "ready" or not sel:
            return
        first = fp.tracks[sel[0]]
        seed = {k: first.proposed.get(k) or first.current.get(k, "") for k, _ in BulkEditDialog.FIELDS}
        dlg = BulkEditDialog(len(sel), seed, self)
        if dlg.exec() != QDialog.Accepted:
            return
        vals = dlg.values()
        if not vals:
            return
        for r in sel:
            t = fp.tracks[r]
            for k, v in vals.items():
                t.proposed[k] = v
                if v != t.current.get(k, ""):
                    t.accept.add(k)
                else:
                    t.accept.discard(k)
        self._changed(fp)
        self._show_track()

    def _bulk_autonumber(self):
        fp = self.current()
        sel = [r for r in self.selected_tracks() if not fp.tracks[r].error] if fp else []
        if self.busy or fp is None or fp.status != "ready" or not sel:
            return
        total = str(len(sel))
        for num, r in enumerate(sel, 1):
            t = fp.tracks[r]
            t.proposed["track"] = str(num)
            t.proposed["tracktotal"] = total
            for k in ("track", "tracktotal"):
                if t.proposed[k] != t.current.get(k, ""):
                    t.accept.add(k)
                else:
                    t.accept.discard(k)
        self._changed(fp)
        self._show_track()

    def _bulk_swap_artist_title(self):
        fp = self.current()
        sel = [r for r in self.selected_tracks() if not fp.tracks[r].error] if fp else []
        if self.busy or fp is None or fp.status != "ready" or not sel:
            return
        for r in sel:
            t = fp.tracks[r]
            cur_a = t.proposed.get("artist") or t.current.get("artist", "")
            cur_t = t.proposed.get("title") or t.current.get("title", "")
            t.proposed["artist"] = cur_t
            t.proposed["title"] = cur_a
            for k in ("artist", "title"):
                if t.proposed[k] != t.current.get(k, ""):
                    t.accept.add(k)
                else:
                    t.accept.discard(k)
        self._changed(fp)
        self._show_track()

    def _bulk_set_include(self, include: bool):
        fp = self.current()
        sel = [r for r in self.selected_tracks() if not fp.tracks[r].error] if fp else []
        if self.busy or fp is None or fp.status != "ready" or not sel:
            return
        for r in sel:
            fp.tracks[r].include = include
        self._changed(fp)

    # --- Folder actions ---
    def _toggle_skip(self):
        fp = self.current()
        if self.busy or fp is None:
            return
        if fp.status == "ready":
            fp.status = "skipped"
            self.refresh(fp)
        elif fp.status == "skipped":
            fp.status = "ready"
            self.refresh(fp)

    def _rescan_current(self):
        fp = self.current()
        if not self.busy and fp is not None:
            self.rescan_requested.emit(fp)

    def _remove_current(self):
        fp = self.current()
        if self.busy or fp is None:
            return
        idx = self.plans.index(fp)
        self.plans.pop(idx)
        self.folders.takeItem(idx)
        if self.plans:
            self.folders.setCurrentRow(min(idx, len(self.plans) - 1))
        else:
            self._show_folder(-1)
        self._summary()
        self.set_busy(self.busy)

    def _apply_all_clicked(self):
        ready = [p for p in self.plans if p.status == "ready"]
        self._apply(ready, confirm=True)

    def _apply(self, plans: list[FolderPlan], confirm: bool = False):
        plans = [p for p in plans if p.status == "ready"]
        if not plans or self.busy:
            return
        if confirm:
            opts = self.options_fn()
            changed_tracks = 0
            overwrites = 0
            file_renames = 0
            folder_renames = 0
            backup_bytes = 0
            for fp in plans:
                if opts.rename_folder and fp.single_album and fp.new_folder and fp.new_folder != fp.folder.name:
                    folder_renames += 1
                for t in fp.tracks:
                    if not t.has_work():
                        continue
                    changed_tracks += 1
                    ch = t.changes()
                    overwrites += sum(1 for k in ch if t.current.get(k))
                    if t.new_name and t.new_name != t.file.path.name:
                        file_renames += 1
                    if ch or (t.use_cover and t.cover) or (t.use_lyrics and opts.embed_lyrics):
                        try:
                            backup_bytes += t.file.path.stat().st_size
                        except OSError:
                            pass
            if changed_tracks == 0 and folder_renames == 0:
                QMessageBox.information(self, "Apply All", "There are no pending changes in the waiting folders.")
                return
            summary_lines = [
                f"Folders to process: {len(plans)}",
                f"Tracks to modify: {changed_tracks}",
                f"Existing tag fields overwritten: {overwrites}",
                f"File renames: {file_renames}",
                f"Folder renames: {folder_renames}",
                f"Estimated backup size: {_fmt_kb(backup_bytes)}",
                "",
                "Full backups will be saved before any file is modified so you can undo anytime.",
            ]
            if QMessageBox.question(self, "Confirm Apply All", "\n".join(summary_lines)) != QMessageBox.Yes:
                return
        self.apply_requested.emit(plans)

    def _research(self):
        fp, i = self.current(), self.current_track()
        if self.busy or fp is None or i < 0 or fp.status != "ready" or fp.tracks[i].error:
            return
        if not (self.q_title.text().strip() or self.q_artist.text().strip()):
            return
        self.research_requested.emit(fp, i, self.q_title.text(), self.q_artist.text(), self.q_album.text())

    # --- Keyboard shortcuts ---
    def _focus_filter(self):
        self.filter_edit.setFocus()
        self.filter_edit.selectAll()

    def _shortcut_apply(self):
        fp = self.current()
        if not self.busy and fp is not None and fp.status == "ready":
            self._apply([fp], confirm=False)

    def _jump_unmatched(self, step: int):
        """Jump to the next (step=+1) or previous (step=-1) unmatched / needs-review track."""
        if not self.plans:
            return
        cur_fi = max(0, self.folders.currentRow())
        cur_ti = self.current_track()
        # Flatten all (folder_idx, track_idx) needing attention
        targets: list[tuple[int, int]] = []
        for fi, fp in enumerate(self.plans):
            for ti, t in enumerate(fp.tracks):
                if not t.error and t.confidence < 0.85 and t.source not in ("tags", "typed"):
                    targets.append((fi, ti))
        if not targets:
            return
        pos = (cur_fi, cur_ti)
        if step > 0:
            nxt = next((x for x in targets if x > pos), targets[0])
        else:
            nxt = next((x for x in reversed(targets) if x < pos), targets[-1])
        fi, ti = nxt
        if self.folders.currentRow() != fi:
            self.folders.setCurrentRow(fi)
        if self.tracks.isRowHidden(ti):
            self.filter_pills["all"].setChecked(True)
            self._set_filter_mode("all")
            self.filter_edit.clear()
        self.tracks.selectRow(ti)
        self.tracks.scrollToItem(self.tracks.item(ti, 0))
