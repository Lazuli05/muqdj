"""Track lists, the right-click menu, and drag-and-drop of songs."""

from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QMimeData, QModelIndex, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QInputDialog, QMenu, QTableView, QWidget

from . import theme
from .state import PlayerState
from .widgets import SmoothScroll

MIME = "application/x-muqdj-tracks"


def track_mime(ids: list[int]) -> QMimeData:
    m = QMimeData()
    m.setData(MIME, ",".join(map(str, ids)).encode())
    m.setText("\n".join(map(str, ids)))
    return m


def mime_tracks(m: QMimeData) -> list[int]:
    if not m.hasFormat(MIME):
        return []
    return [int(x) for x in bytes(m.data(MIME)).decode().split(",") if x]


def fmt_time(s: float) -> str:
    s = int(s or 0)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def ask_new_playlist(state: PlayerState, parent: QWidget, ids: list[int] | None = None):
    name, ok = QInputDialog.getText(parent, "New playlist", "Name:")
    if ok and name.strip():
        state.new_playlist(name.strip(), ids)
        if ids:
            state.toast.emit(f"Created “{name.strip()}” with {len(ids)} {'song' if len(ids) == 1 else 'songs'}")


def track_menu(state: PlayerState, ids: list[int], parent: QWidget, global_pos, playlist_id: int | None = None,
               play_list: tuple[list[int], int] | None = None):
    if not ids:
        return
    m = QMenu(parent)
    if play_list:
        m.addAction(theme.icon("play"), "Play", lambda: state.play_list(play_list[0], play_list[1]))
    else:
        m.addAction(theme.icon("play"), "Play", lambda: state.play_list(ids, 0))
    encoded = state.is_encoded(ids[0])
    dj = m.addAction(theme.icon("dj", theme.AQUA), "Start DJ from this song" if encoded else "Not encoded yet: no DJ",
                     lambda: state.start_dj(ids[0]))
    dj.setEnabled(encoded)
    if ids[0] == state.current() and encoded:
        m.addAction(theme.icon("reseed", theme.AQUA), "Reseed the DJ from this song", state.dj_reseed)
    m.addSeparator()
    sub = m.addMenu(theme.icon("plus"), "Add to playlist")
    sub.addAction(theme.icon("plus"), "New playlist…", lambda: ask_new_playlist(state, parent, ids))
    users = [p for p in state.playlists if p.kind == "user"]
    genres = [p for p in state.playlists if p.kind == "genre"]
    if users:
        sub.addSeparator()
        for p in users:
            sub.addAction(theme.icon("playlists"), p.name.replace("&", "&&"), lambda pid=p.id: state.add_to_playlist(pid, ids))
    if genres:
        gm = sub.addMenu(theme.icon("sparkle", theme.AQUA), "Genre playlists")
        for p in genres:
            gm.addAction(p.name.replace("&", "&&"), lambda pid=p.id: state.add_to_playlist(pid, ids))
    if playlist_id is not None:
        m.addSeparator()
        m.addAction("Remove from this playlist", lambda: state.remove_from_playlist(playlist_id, ids))
    t = state.tracks.get(ids[0])
    if t and state.genres_of.get(ids[0]):
        m.addSeparator()
        info = m.addAction("Genres: " + " · ".join(state.genres_of[ids[0]]).replace("&", "&&"))
        info.setEnabled(False)
    m.exec(global_pos)


class TrackModel(QAbstractTableModel):
    def __init__(self, state: PlayerState, show_album: bool):
        super().__init__()
        self.state = state
        self.ids: list[int] = []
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
        return None

    def flags(self, index):
        return super().flags(index) | Qt.ItemIsDragEnabled

    def mimeTypes(self):
        return [MIME]

    def mimeData(self, indexes):
        rows = sorted({i.row() for i in indexes})
        return track_mime([self.ids[r] for r in rows])

    def data(self, index, role=Qt.DisplayRole):
        tid = self.ids[index.row()]
        t = self.state.tracks[tid]
        col = self.cols[index.column()]
        playing = tid == self.state.current()
        if role == Qt.DisplayRole:
            return {"#": "▶" if playing else (t.track_no or index.row() + 1), "Title": t.title, "Artist": t.artist,
                    "Album": t.album, "Time": fmt_time(t.duration)}[col]
        if role == Qt.ForegroundRole:
            if playing:
                return QColor(theme.AQUA)
            return QColor(theme.TEXT if col == "Title" else theme.MUTED)
        if role == Qt.FontRole and (col == "Title" or playing):
            f = QFont()
            f.setWeight(QFont.DemiBold)
            return f
        if role == Qt.TextAlignmentRole and col in ("#", "Time"):
            return int(Qt.AlignCenter if col == "#" else Qt.AlignRight | Qt.AlignVCenter)
        return None


class TrackList(QTableView):
    def __init__(self, state: PlayerState, show_album: bool = False):
        super().__init__()
        self.state = state
        self.playlist_id: int | None = None
        self.m = TrackModel(state, show_album)
        self.setModel(self.m)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(34)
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

    def set_ids(self, ids: list[int]):
        self.m.set_ids(ids)

    def selected_ids(self) -> list[int]:
        return [self.m.ids[r] for r in sorted({i.row() for i in self.selectionModel().selectedRows()})]

    def _menu(self, pos):
        idx = self.indexAt(pos)
        if not idx.isValid():
            return
        if idx.row() not in {i.row() for i in self.selectionModel().selectedRows()}:
            self.selectRow(idx.row())
        ids = self.selected_ids()
        track_menu(self.state, ids, self, self.viewport().mapToGlobal(pos), self.playlist_id,
                   (self.m.ids, idx.row()) if len(ids) == 1 else None)
