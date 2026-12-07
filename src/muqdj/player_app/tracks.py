"""Track lists, the rich right-click menu, and drag-and-drop (including playlist reordering)."""

from __future__ import annotations

import os
import subprocess
import sys

from PySide6.QtCore import QAbstractTableModel, QMimeData, QModelIndex, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QHeaderView, QInputDialog, QMenu, QTableView, QWidget)

from . import theme
from .state import PlayerState
from .widgets import SmoothScroll

MIME = "application/x-muqdj-tracks"
MIME_ROWS = "application/x-muqdj-rows"


def track_mime(ids: list[int], rows: list[int] | None = None) -> QMimeData:
    m = QMimeData()
    m.setData(MIME, ",".join(map(str, ids)).encode())
    if rows is not None:
        m.setData(MIME_ROWS, ",".join(map(str, rows)).encode())
    m.setText("\n".join(map(str, ids)))
    return m


def mime_tracks(m: QMimeData) -> list[int]:
    if not m.hasFormat(MIME):
        return []
    return [int(x) for x in bytes(m.data(MIME)).decode().split(",") if x]


def mime_rows(m: QMimeData) -> list[int]:
    if not m.hasFormat(MIME_ROWS):
        return []
    return [int(x) for x in bytes(m.data(MIME_ROWS)).decode().split(",") if x]


def fmt_time(s: float) -> str:
    s = max(0, int(s or 0))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def reveal_in_explorer(path: str):
    if not path:
        return
    if sys.platform == "win32":
        norm = os.path.normpath(path)
        if os.path.exists(norm):
            subprocess.Popen(["explorer", f"/select,{norm}"])
            return
    folder = os.path.dirname(path)
    if os.path.isdir(folder):
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))


def ask_new_playlist(state: PlayerState, parent: QWidget, ids: list[int] | None = None):
    if state.db is None:
        state.toast.emit("Open a database first to create playlists")
        return
    name, ok = QInputDialog.getText(parent, "New playlist", "Name:")
    if ok and name.strip():
        state.new_playlist(name.strip(), ids)
        if ids:
            state.toast.emit(f"Created “{name.strip()}” with {len(ids)} {'song' if len(ids) == 1 else 'songs'}")


def track_menu(
    state: PlayerState,
    ids: list[int],
    parent: QWidget,
    global_pos,
    playlist_id: int | None = None,
    play_list: tuple[list[int], int] | None = None,
):
    if not ids:
        return
    m = QMenu(parent)
    if play_list:
        m.addAction(theme.icon("play"), "Play", lambda: state.play_list(play_list[0], play_list[1]))
    else:
        m.addAction(theme.icon("play"), "Play", lambda: state.play_list(ids, 0))
    m.addAction(theme.icon("queue"), "Play Next", lambda: state.play_next(ids))
    m.addAction(theme.icon("plus"), "Add to Queue", lambda: state.enqueue(ids))

    if state.dj_enabled:
        m.addSeparator()
        encoded = state.is_encoded(ids[0])
        dj = m.addAction(
            theme.icon("dj", theme.AQUA),
            "Start DJ from this song" if encoded else "Not encoded yet: no DJ",
            lambda: state.start_dj(ids[0]),
        )
        dj.setEnabled(encoded)
        if ids[0] == state.current() and encoded:
            m.addAction(theme.icon("reseed", theme.AQUA), "Reseed the DJ from this song", state.dj_reseed)
    else:
        encoded = False

    fav = state.is_favorite(ids[0])
    m.addAction(
        theme.icon("heart_filled" if fav else "heart", "#ff5e9c" if fav else theme.TEXT),
        "Unfavorite" if fav else "Favorite",
        lambda: state.toggle_favorite(ids[0]),
    )

    m.addSeparator()
    sub = m.addMenu(theme.icon("playlists"), "Add to playlist")
    sub.addAction(theme.icon("plus"), "New playlist…", lambda: ask_new_playlist(state, parent, ids))
    users = [p for p in state.playlists if p.kind == "user"]
    genres = [p for p in state.playlists if p.kind == "genre"]
    if users:
        sub.addSeparator()
        for p in users:
            sub.addAction(
                theme.icon("playlists"),
                p.name.replace("&", "&&"),
                lambda pid=p.id: state.add_to_playlist(pid, ids),
            )
    if genres:
        gm = sub.addMenu(theme.icon("sparkle", theme.AQUA), "Genre playlists")
        for p in genres:
            gm.addAction(p.name.replace("&", "&&"), lambda pid=p.id: state.add_to_playlist(pid, ids))

    t = state.tracks.get(ids[0])
    if t is not None:
        m.addSeparator()
        alb = state.album_of.get(ids[0])
        if alb is not None:
            m.addAction(theme.icon("albums"), "Go to Album", lambda a=alb: state.navigate_album.emit(a))
        if t.artist:
            m.addAction(theme.icon("note"), "Go to Artist", lambda ar=t.artist: state.navigate_artist.emit(ar))
        if state.dj_enabled:
            map_act = m.addAction(theme.icon("map", theme.AQUA), "Show on Map", lambda tid=ids[0]: state.navigate_map.emit(tid))
            map_act.setEnabled(encoded)
            paths = [state.tracks[i].path for i in ids if i in state.tracks]
            if paths:
                m.addAction(theme.icon("tag"), "Edit in Tagger…", lambda ps=paths: state.navigate_tagger.emit(ps))
        m.addSeparator()
        m.addAction(theme.icon("folder"), "Reveal in File Explorer", lambda p=t.path: reveal_in_explorer(p))
        m.addAction("Copy Path", lambda p=t.path: (QApplication.clipboard().setText(p), state.toast.emit("Copied path")))

    if playlist_id is not None:
        m.addSeparator()
        m.addAction(theme.icon("trash", "#ff7a8a"), "Remove from this playlist",
                    lambda: state.remove_from_playlist(playlist_id, ids))

    if t and state.genres_of.get(ids[0]):
        m.addSeparator()
        info = m.addAction("Genres: " + " · ".join(state.genres_of[ids[0]]).replace("&", "&&"))
        info.setEnabled(False)
    m.exec(global_pos)


class TrackModel(QAbstractTableModel):
    reordered = Signal(list)

    def __init__(self, state: PlayerState, show_album: bool):
        super().__init__()
        self.state = state
        self.show_album = show_album
        self.ids: list[int] = []
        self.reorderable = False
        self.cols = ["#", "Title", "Artist", "Album", "Time"] if show_album else ["#", "Title", "Artist", "Time"]

    def set_ids(self, ids: list[int]):
        self.beginResetModel()
        self.ids = [i for i in ids if i in self.state.tracks]
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return len(self.ids)

    def columnCount(self, parent=QModelIndex()):
        return len(self.cols)

    def headerData(self, s, o, role=Qt.DisplayRole):
        if o == Qt.Horizontal and role == Qt.DisplayRole:
            return self.cols[s]
        if o == Qt.Horizontal and role == Qt.TextAlignmentRole:
            c = self.cols[s]
            if c == "#":
                return int(Qt.AlignCenter)
            if c == "Time":
                return int(Qt.AlignRight | Qt.AlignVCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        return None

    def flags(self, index):
        f = super().flags(index)
        if index.isValid():
            f |= Qt.ItemIsDragEnabled
            if self.reorderable:
                f |= Qt.ItemIsDropEnabled
        elif self.reorderable:
            f |= Qt.ItemIsDropEnabled
        return f

    def supportedDropActions(self):
        return Qt.MoveAction | Qt.CopyAction if self.reorderable else Qt.CopyAction

    def mimeTypes(self):
        return [MIME, MIME_ROWS]

    def mimeData(self, indexes):
        rows = sorted({i.row() for i in indexes if i.isValid()})
        return track_mime([self.ids[r] for r in rows], rows)

    def dropMimeData(self, data, action, row, column, parent):
        if not self.reorderable or not data.hasFormat(MIME_ROWS):
            return False
        src_rows = mime_rows(data)
        if not src_rows:
            return False
        if row < 0:
            row = parent.row() if parent.isValid() else len(self.ids)
        moving = [self.ids[r] for r in src_rows if 0 <= r < len(self.ids)]
        if not moving:
            return False
        src_set = set(src_rows)
        shift = sum(1 for r in src_rows if r < row)
        remaining = [tid for idx, tid in enumerate(self.ids) if idx not in src_set]
        insert_at = max(0, min(len(remaining), row - shift))
        new_ids = remaining[:insert_at] + moving + remaining[insert_at:]
        if new_ids == self.ids:
            return False
        self.beginResetModel()
        self.ids = new_ids
        self.endResetModel()
        self.reordered.emit(list(new_ids))
        return True

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.ids):
            return None
        tid = self.ids[index.row()]
        t = self.state.tracks.get(tid)
        if t is None:
            return None
        col = self.cols[index.column()]
        playing = tid == self.state.current()
        encoded = self.state.is_encoded(tid)
        fav = self.state.is_favorite(tid)

        if role == Qt.DisplayRole:
            if col == "#":
                return ">" if playing else (index.row() + 1 if self.show_album else (t.track_no or index.row() + 1))
            if col == "Title":
                prefix = "★ " if fav else ""
                suffix = "  ◦" if (self.state.dj_enabled and not encoded) else ""
                return f"{prefix}{t.title}{suffix}"
            if col == "Artist":
                return t.artist
            if col == "Album":
                return t.album
            if col == "Time":
                return fmt_time(t.duration)
        if role == Qt.ForegroundRole:
            if playing:
                return QColor(theme.AQUA)
            if self.state.dj_enabled and not encoded and col == "Title":
                return QColor(theme.MUTED)
            return QColor(theme.TEXT if col == "Title" else theme.MUTED)
        if role == Qt.FontRole and (col == "Title" or playing):
            f = QFont()
            f.setWeight(QFont.DemiBold)
            return f
        if role == Qt.TextAlignmentRole and col in ("#", "Time"):
            return int(Qt.AlignCenter if col == "#" else Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ToolTipRole:
            if not encoded:
                return f"{t.title} — not encoded yet (run Encoder to enable AI DJ & Sonic Map)"
            pc = self.state.play_count(tid)
            if pc:
                return f"{t.title} · {pc} play{'s' if pc != 1 else ''}"
        return None


class TrackList(QTableView):
    reordered = Signal(list)
    delete_requested = Signal(list)

    def __init__(self, state: PlayerState, show_album: bool = False):
        super().__init__()
        self.state = state
        self.playlist_id: int | None = None
        self.m = TrackModel(state, show_album)
        self.m.reordered.connect(self.reordered)
        self.setModel(self.m)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(38)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.smooth = SmoothScroll(self, step=102)
        h = self.horizontalHeader()
        h.setHighlightSections(False)
        h.setSectionResizeMode(QHeaderView.Interactive)
        for i, c in enumerate(self.m.cols):
            if c == "#":
                self.setColumnWidth(i, 44)
            elif c == "Time":
                self.setColumnWidth(i, 64)
            elif c in ("Artist", "Album"):
                self.setColumnWidth(i, 190)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        self.doubleClicked.connect(lambda i: state.play_list(self.m.ids, i.row()))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        state.track_changed.connect(lambda _: self.viewport().update())
        state.stats_changed.connect(lambda: self.viewport().update())

    def set_reorderable(self, enabled: bool):
        self.m.reorderable = enabled
        self.setAcceptDrops(enabled)
        self.setDropIndicatorShown(enabled)
        self.setDragDropMode(QAbstractItemView.DragDrop if enabled else QAbstractItemView.DragOnly)
        self.setDefaultDropAction(Qt.MoveAction if enabled else Qt.CopyAction)

    def set_ids(self, ids: list[int]):
        self.m.set_ids(ids)

    def selected_ids(self) -> list[int]:
        return [self.m.ids[r] for r in sorted({i.row() for i in self.selectionModel().selectedRows()}) if r < len(self.m.ids)]

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.playlist_id is not None:
            ids = self.selected_ids()
            if ids:
                self.delete_requested.emit(ids)
                e.accept()
                return
        super().keyPressEvent(e)

    def _menu(self, pos):
        idx = self.indexAt(pos)
        if not idx.isValid():
            return
        if idx.row() not in {i.row() for i in self.selectionModel().selectedRows()}:
            self.selectRow(idx.row())
        ids = self.selected_ids()
        track_menu(
            self.state,
            ids,
            self,
            self.viewport().mapToGlobal(pos),
            self.playlist_id,
            (self.m.ids, idx.row()) if len(ids) == 1 else None,
        )
