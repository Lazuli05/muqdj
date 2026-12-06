"""REVIEW: every proposed change, folder by folder, before anything is written."""

from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QGridLayout, QHBoxLayout, QHeaderView, QLineEdit,
                               QListWidget, QListWidgetItem, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from ...player_app import theme
from ...player_app.widgets import CoverArt, label
from .. import tags
from ..plan import CONFIDENT, FolderPlan, TrackPlan, rename_preview, summarise
from ..style import BAD, Blob, GOOD, NEW, WARN, glass

DIM = "#7c899a"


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
    state = {"ready": f"{work} to change" if work else "nothing to change", "applied": "applied", "applying": "writing…",
             "skipped": "skipped", "error": "error"}[fp.status]
    return f"{head}\n{len(fp.tracks)} songs · {state}"


class ReviewPage(QWidget):
    apply_requested = Signal(list)
    research_requested = Signal(object, int, str, str, str)

    def __init__(self, options_fn):
        super().__init__()
        self.options_fn = options_fn
        self.plans: list[FolderPlan] = []
        self.busy = False
        self._filling = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 12)
        lay.setSpacing(10)

        top = QHBoxLayout()
        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(label("Review", "Title"))
        self.summary = label("Nothing loaded yet. Drop a folder on the Load page.", "Sub")
        head.addWidget(self.summary)
        top.addLayout(head, 1)
        self.clear_btn = Blob("clear", 40, "CLEAR", tip="Forget these plans (nothing on disk changes)")
        self.apply_all = Blob("check", 40, "APPLY ALL", tip="Write every folder that is still waiting")
        top.addWidget(self.clear_btn)
        top.addWidget(self.apply_all)
        lay.addLayout(top)

        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(14)
        left = glass()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 16, 14, 14)
        ll.addWidget(label("FOLDERS", "Section"))
        self.folders = QListWidget()
        self.folders.setWordWrap(True)
        ll.addWidget(self.folders, 1)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(12)

        card = glass()
        cl = QHBoxLayout(card)
        cl.setContentsMargins(14, 12, 18, 12)
        cl.setSpacing(16)
        self.cover = CoverArt(reflection=0.0, tilt=False)
        self.cover.setMinimumSize(88, 88)
        self.cover.setFixedSize(88, 88)
        cl.addWidget(self.cover, 0, Qt.AlignVCenter)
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
        btns = QVBoxLayout()
        btns.setSpacing(8)
        self.apply_one = Blob("check", 36, "APPLY FOLDER")
        self.skip_one = Blob("skip", 36, "SKIP")
        btns.addWidget(self.apply_one, 0, Qt.AlignRight)
        btns.addWidget(self.skip_one, 0, Qt.AlignRight)
        cl.addLayout(btns)
        rl.addWidget(card)
        vsplit = QSplitter(Qt.Vertical)
        vsplit.setHandleWidth(10)
        vsplit.setChildrenCollapsible(False)

        tracks_box = glass()
        tl = QVBoxLayout(tracks_box)
        tl.setContentsMargins(14, 12, 14, 10)
        tl.addWidget(label("SONGS · untick a song to leave it alone", "Section"))
        self.tracks = QTableWidget(0, 6)
        self.tracks.setHorizontalHeaderLabels(["FILE", "NEW NAME", "MATCH", "TAGS", "COVER", "LYRICS"])
        self.tracks.verticalHeader().hide()
        self.tracks.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tracks.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tracks.setAlternatingRowColors(True)
        self.tracks.setShowGrid(False)
        self.tracks.verticalHeader().setDefaultSectionSize(30)
        h = self.tracks.horizontalHeader()
        for i, w in enumerate((0, 170, 80, 160, 120, 110)):
            h.setSectionResizeMode(i, QHeaderView.Stretch if not w else QHeaderView.Interactive)
            if w:
                self.tracks.setColumnWidth(i, w)
        self.tracks.setMinimumHeight(120)
        tl.addWidget(self.tracks, 1)
        vsplit.addWidget(tracks_box)

        detail = glass()
        dl = QHBoxLayout(detail)
        dl.setContentsMargins(14, 12, 14, 12)
        dl.setSpacing(16)
        fields_col = QVBoxLayout()
        fields_col.addWidget(label("TAGS · tick what to write, double-click a new value to edit it", "Section"))
        self.fields = QTableWidget(0, 3)
        self.fields.setHorizontalHeaderLabels(["FIELD", "NOW", "WILL BE"])
        self.fields.verticalHeader().hide()
        self.fields.setShowGrid(False)
        self.fields.verticalHeader().setDefaultSectionSize(26)
        self.fields.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.fields.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.fields.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.fields.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.fields.setMinimumHeight(150)
        fields_col.addWidget(self.fields, 1)
        dl.addLayout(fields_col, 1)

        side_w = QWidget()
        side_w.setFixedWidth(300)
        side = QVBoxLayout(side_w)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(6)
        side.addWidget(label("EXTRAS", "Section"))
        self.use_cover = QCheckBox("Embed new cover art")
        self.use_lyrics = QCheckBox("Write synced lyrics")
        side.addWidget(self.use_cover)
        side.addWidget(self.use_lyrics)
        self.lyrics_preview = label("", "Faint", wrap=True)
        self.lyrics_preview.setMaximumHeight(60)
        side.addWidget(self.lyrics_preview)
        side.addSpacing(6)
        side.addWidget(label("FIX MATCH", "Section"))
        form = QGridLayout()
        form.setSpacing(5)
        self.q_title, self.q_artist, self.q_album = QLineEdit(), QLineEdit(), QLineEdit()
        self.q_title.setPlaceholderText("Song title")
        self.q_artist.setPlaceholderText("Artist")
        self.q_album.setPlaceholderText("Album (optional)")
        for e in (self.q_title, self.q_artist, self.q_album):
            e.setMinimumHeight(30)
        form.addWidget(self.q_title, 0, 0)
        form.addWidget(self.q_artist, 1, 0)
        self.search = Blob("search", 32, "SEARCH", tip="Look this song up again. Only the preview changes.")
        album_row = QHBoxLayout()
        album_row.setSpacing(6)
        album_row.addWidget(self.q_album, 1)
        album_row.addWidget(self.search)
        form.addLayout(album_row, 2, 0)
        side.addLayout(form)
        side.addStretch(1)
        dl.addWidget(side_w)
        vsplit.addWidget(detail)
        vsplit.setStretchFactor(0, 3)
        vsplit.setStretchFactor(1, 2)
        vsplit.setSizes([620, 300])
        rl.addWidget(vsplit, 1)

        split.addWidget(right)
        split.setSizes([260, 1000])
        split.setStretchFactor(1, 1)
        lay.addWidget(split, 1)

        self.folders.currentRowChanged.connect(self._show_folder)
        self.tracks.itemSelectionChanged.connect(self._show_track)
        self.tracks.itemChanged.connect(self._track_toggled)
        self.fields.itemChanged.connect(self._field_changed)
        self.use_cover.toggled.connect(self._extras_changed)
        self.use_lyrics.toggled.connect(self._extras_changed)
        self.apply_one.clicked.connect(lambda: self._apply([self.current()] if self.current() else []))
        self.apply_all.clicked.connect(lambda: self._apply([p for p in self.plans if p.status == "ready"]))
        self.skip_one.clicked.connect(self._skip)
        self.clear_btn.clicked.connect(self.clear)
        self.search.clicked.connect(self._research)
        for e in (self.q_title, self.q_artist, self.q_album):
            e.returnPressed.connect(self._research)
        self.set_busy(False)

    def current(self) -> FolderPlan | None:
        i = self.folders.currentRow()
        return self.plans[i] if 0 <= i < len(self.plans) else None

    def current_track(self) -> int:
        rows = self.tracks.selectionModel().selectedRows()
        return rows[0].row() if rows else -1

    def add(self, fp: FolderPlan):
        self.plans.append(fp)
        self.folders.addItem(QListWidgetItem(folder_line(fp)))
        if self.folders.currentRow() < 0:
            self.folders.setCurrentRow(0)
        self._summary()

    def clear(self):
        if self.busy:
            return
        self.plans.clear()
        self.folders.clear()
        self.tracks.setRowCount(0)
        self.fields.setRowCount(0)
        self._show_folder(-1)
        self._summary()

    def set_busy(self, busy: bool):
        self.busy = busy
        ready = any(p.status == "ready" for p in self.plans)
        fp = self.current()
        for w in (self.apply_one, self.skip_one):
            w.setEnabled(not busy and fp is not None and fp.status == "ready")
        self.apply_all.setEnabled(not busy and ready)
        self.clear_btn.setEnabled(not busy and bool(self.plans))
        self.search.setEnabled(not busy and fp is not None and fp.status == "ready")
        self.fields.setEditTriggers(QAbstractItemView.NoEditTriggers if busy else
                                    QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)

    def refresh(self, fp: FolderPlan):
        if fp not in self.plans:
            return
        i = self.plans.index(fp)
        self.folders.item(i).setText(folder_line(fp))
        if self.current() is fp:
            row = self.current_track()
            self._show_folder(i)
            if row >= 0:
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

    def _show_folder(self, i: int):
        fp = self.plans[i] if 0 <= i < len(self.plans) else None
        self._filling = True
        self.tracks.setRowCount(0)
        if fp is None:
            self.album.setText("")
            self.artist.setText("")
            self.path.setText("")
            self.note.setText("")
            self.cover.set_image(None)
            self._filling = False
            self._show_track()
            return
        self.album.setText(fp.album if fp.single_album else fp.folder.name)
        bits = [fp.artist, fp.year] if fp.single_album else ["Loose songs: the folder name is kept"]
        status = {"applied": "APPLIED", "skipped": "SKIPPED", "error": "ERROR"}.get(fp.status)
        self.artist.setText("  ·  ".join(b for b in bits + ([status] if status else []) if b))
        new = f"   »   {fp.new_folder}" if fp.new_folder and fp.new_folder != fp.folder.name else ""
        self.path.setText(str(fp.folder) + new)
        self.note.setText(fp.note)
        c = fp.cover
        self.cover.set_image(QImage.fromData(c.data) if c else None)
        for t in fp.tracks:
            r = self.tracks.rowCount()
            self.tracks.insertRow(r)
            f = _item(t.file.path.name, None if not t.result else (BAD if t.result.startswith("Failed") else GOOD),
                      t.result or str(t.file.path))
            f.setFlags(f.flags() | Qt.ItemIsUserCheckable)
            f.setCheckState(Qt.Checked if t.include and not t.error else Qt.Unchecked)
            if t.error:
                f.setFlags(f.flags() & ~Qt.ItemIsEnabled)
            self.tracks.setItem(r, 0, f)
            renamed = t.new_name and t.new_name != t.file.path.name
            self.tracks.setItem(r, 1, _item(t.new_name if renamed else "—", NEW if renamed else DIM))
            mt, mc, tip = match_text(t)
            self.tracks.setItem(r, 2, _item(mt, mc, tip))
            ch = t.changes()
            overwrites = [k for k in ch if t.current.get(k)]
            text = ", ".join(tags.LABELS[k] for k in sorted(ch, key=tags.ALL_FIELDS.index)) or "—"
            self.tracks.setItem(r, 3, _item(text, WARN if overwrites else (NEW if ch else DIM),
                                            "Overwrites: " + ", ".join(tags.LABELS[k] for k in overwrites)
                                            if overwrites else text))
            self.tracks.setItem(r, 4, _item(t.cover_note if not t.cover or t.use_cover else "Off",
                                            NEW if t.use_cover else DIM))
            self.tracks.setItem(r, 5, _item(t.lyrics_note if not t.lyrics or t.use_lyrics else "Off",
                                            NEW if t.use_lyrics else DIM))
        self._filling = False
        if fp.tracks:
            self.tracks.selectRow(0)
        else:
            self._show_track()
        self.set_busy(self.busy)

    def _show_track(self):
        fp, i = self.current(), self.current_track()
        t = fp.tracks[i] if fp and 0 <= i < len(fp.tracks) else None
        was = self._filling
        self._filling = True
        self.fields.setRowCount(0)
        editable = t is not None and fp.status == "ready" and not t.error
        if t is not None:
            for k in tags.ALL_FIELDS:
                now, new = t.current.get(k, ""), t.proposed.get(k, "")
                if k in tags.IDS and not now and not new:
                    continue
                r = self.fields.rowCount()
                self.fields.insertRow(r)
                self.fields.setItem(r, 0, _item(tags.LABELS[k], theme.MUTED))
                self.fields.item(r, 0).setData(Qt.UserRole, k)
                self.fields.setItem(r, 1, _item(now or "—", theme.TEXT if now else DIM))
                it = QTableWidgetItem(new)
                flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable
                if editable:
                    flags |= Qt.ItemIsEditable
                it.setFlags(flags)
                differs = new != now
                it.setCheckState(Qt.Checked if k in t.accept and differs else Qt.Unchecked)
                it.setForeground(QColor((WARN if now else NEW) if k in t.accept and differs else DIM))
                it.setToolTip("Will overwrite the current value" if now and differs else "")
                self.fields.setItem(r, 2, it)
        self.use_cover.setEnabled(editable and t.cover is not None)
        self.use_cover.setChecked(bool(t and t.use_cover))
        self.use_cover.setText(f"Embed cover art ({t.cover.source}, {t.cover.width}×{t.cover.height})"
                               if t and t.cover else "Embed cover art (none found)")
        self.use_lyrics.setEnabled(editable and bool(t.lyrics))
        self.use_lyrics.setChecked(bool(t and t.use_lyrics))
        lines = [re.sub(r"\[[\d:.]+\]", "", ln).strip() for ln in (t.lyrics or "").splitlines()] if t else []
        lines = [ln for ln in lines if ln][:3]
        self.lyrics_preview.setText("\n".join(lines))
        if t is not None:
            self.q_title.setText(t.proposed.get("title") or t.current.get("title") or t.file.path.stem)
            self.q_artist.setText(t.proposed.get("artist") or t.current.get("artist") or "")
            self.q_album.setText(t.proposed.get("album") or t.current.get("album") or "")
        self._filling = was

    def _changed(self, fp: FolderPlan, keep_track: bool = True):
        summarise(fp)
        rename_preview(fp, self.options_fn())
        i = self.plans.index(fp)
        self.folders.item(i).setText(folder_line(fp))
        row = self.current_track()
        self._show_folder(i)
        if keep_track and row >= 0:
            self.tracks.selectRow(row)
        self._summary()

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
        k = self.fields.item(item.row(), 0).data(Qt.UserRole)
        t.proposed[k] = item.text().strip()
        if item.checkState() == Qt.Checked:
            t.accept.add(k)
        else:
            t.accept.discard(k)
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

    def _skip(self):
        fp = self.current()
        if fp and fp.status == "ready" and not self.busy:
            fp.status = "skipped"
            self.refresh(fp)

    def _apply(self, plans):
        plans = [p for p in plans if p.status == "ready"]
        if plans and not self.busy:
            self.apply_requested.emit(plans)

    def _research(self):
        fp, i = self.current(), self.current_track()
        if self.busy or fp is None or i < 0 or fp.status != "ready":
            return
        if not (self.q_title.text().strip() or self.q_artist.text().strip()):
            return
        self.research_requested.emit(fp, i, self.q_title.text(), self.q_artist.text(), self.q_album.text())
