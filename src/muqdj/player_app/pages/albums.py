from __future__ import annotations

from collections import defaultdict

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QLineEdit, QPushButton, QStackedWidget, QVBoxLayout,
                               QWidget)

from .. import theme
from ..grid import CoverGrid, Tile
from ..state import Album, PlayerState
from ..tracks import TrackList, fmt_time, track_menu
from ..widgets import BlobButton, CoverArt, label
from .dbbrowser import DbBrowser

HEADERS = ["All", "Artists", "Genres", "Database"]


def album_tile(a: Album) -> Tile:
    sub = a.artist + (f" · {a.year}" if a.year else "")
    return Tile(a.title, sub, [a], a)


class AlbumDetail(QWidget):
    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.album: Album | None = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(36)
        left = QVBoxLayout()
        self.cover = CoverArt(0.18)
        self.cover.setFixedWidth(340)
        self.cover.setFixedHeight(410)
        left.addWidget(self.cover)
        left.addStretch(1)
        lay.addLayout(left)
        right = QVBoxLayout()
        right.setSpacing(6)
        right.addWidget(label("ALBUM", "Section"))
        self.title = label("", "Title", wrap=True)
        self.artist = label("", "Sub")
        self.artist.setStyleSheet(f"font-size: 15px; color: {theme.AQUA}; font-weight: 700;")
        self.meta = label("", "Faint")
        right.addWidget(self.title)
        right.addWidget(self.artist)
        right.addWidget(self.meta)
        right.addSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(10)
        play = BlobButton("play", 40, "PLAY")
        shuf = BlobButton("shuffle", 40, "SHUFFLE ALBUM")
        dj = BlobButton("dj", 40, "DJ FROM HERE")
        dj.setToolTip("Start DJ mode seeded from this album")
        play.clicked.connect(lambda: self.album and state.play_album(self.album))
        shuf.clicked.connect(lambda: self.album and state.play_album(self.album, shuffle=True))
        dj.clicked.connect(lambda: self.album and state.start_dj_from(self.album.track_ids))
        for b in (play, shuf, dj):
            row.addWidget(b)
        row.addStretch(1)
        right.addLayout(row)
        right.addSpacing(8)
        self.tracks = TrackList(state)
        right.addWidget(self.tracks, 1)
        lay.addLayout(right, 1)
        state.covers.ready.connect(self._cover_ready)

    def show_album(self, a: Album):
        self.album = a
        self.title.setText(a.title)
        self.artist.setText(a.artist)
        bits = [str(a.year)] if a.year else []
        bits += [a.genre, f"{len(a.track_ids)} tracks", fmt_time(a.duration)]
        self.meta.setText("   ·   ".join(bits))
        self.tracks.set_ids(a.track_ids)
        self.cover.set_image(self.state.covers.get(a, 600))

    def _cover_ready(self, key, size):
        if self.album and key == self.album.key and size == 600:
            self.cover.set_image(self.state.covers.get(self.album, 600))


class AlbumsPage(QWidget):
    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.history: list[tuple[int, object]] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 24, 30, 0)
        root.setSpacing(14)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.back_btn = BlobButton("back", 34, tip="Back")
        self.back_btn.clicked.connect(self.go_back)
        top.addWidget(self.back_btn)
        self.crumb = label("", "Title")
        top.addWidget(self.crumb)
        top.addStretch(1)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.seg = QButtonGroup(self)
        for i, name in enumerate(HEADERS):
            b = QPushButton(name.upper())
            b.setObjectName("Seg")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            if i == 0:
                b.setStyleSheet("border-top-left-radius: 15px; border-bottom-left-radius: 15px;")
            if i == len(HEADERS) - 1:
                b.setStyleSheet("border-top-right-radius: 15px; border-bottom-right-radius: 15px;")
            self.seg.addButton(b, i)
            seg.addWidget(b)
        self.seg.button(0).setChecked(True)
        self.seg.idClicked.connect(self.show_header)
        top.addLayout(seg)
        top.addSpacing(12)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search albums, artists…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(230)
        self.search.textChanged.connect(self._filter)
        top.addWidget(self.search)
        shuf = BlobButton("shuffle", 34, tip="Shuffle the whole library")
        shuf.clicked.connect(state.shuffle_library)
        dj = BlobButton("dj", 34, tip="DJ: random start, or more like what's playing")
        dj.clicked.connect(state.dj_button)
        top.addWidget(shuf)
        top.addWidget(dj)
        root.addLayout(top)

        self.seg_buttons = [self.seg.button(i) for i in range(len(HEADERS))]
        self.stack = QStackedWidget()
        self.all_grid = CoverGrid(state)
        self.folder_grid = CoverGrid(state, 210)
        self.drill_grid = CoverGrid(state)
        self.detail = AlbumDetail(state)
        self.db = DbBrowser(state)
        for w in (self.all_grid, self.folder_grid, self.drill_grid, self.detail, self.db):
            self.stack.addWidget(w)
        root.addWidget(self.stack, 1)

        for g in (self.all_grid, self.drill_grid):
            g.opened.connect(lambda t: self.open_album(t.payload))
            g.context.connect(lambda t, pos: track_menu(state, t.payload.track_ids, self, pos))
        self.folder_grid.opened.connect(self.open_folder)
        self.folder_grid.context.connect(lambda t, pos: track_menu(
            state, [i for a in t.albums for i in a.track_ids], self, pos))
        state.library_changed.connect(self._reload)
        self.header = 0
        self._update_chrome()

    def _reload(self):
        self.history.clear()
        self.show_header(self.seg.checkedId())

    def _filter(self):
        if self.header in (0, 1, 2):
            self.history.clear()
            self.show_header(self.header)

    def _match(self, a: Album) -> bool:
        q = self.search.text().strip().lower()
        return not q or q in a.title.lower() or q in a.artist.lower() or q in a.genre.lower()

    def show_header(self, i: int):
        self.header = i
        self.history.clear()
        albums = [a for a in self.state.albums if self._match(a)]
        if i == 0:
            self.all_grid.set_tiles([album_tile(a) for a in albums])
            self.stack.setCurrentWidget(self.all_grid)
        elif i in (1, 2):
            groups: dict[str, list[Album]] = defaultdict(list)
            for a in albums:
                groups[a.artist if i == 1 else a.genre].append(a)
            tiles = []
            for name in sorted(groups, key=lambda s: s.lower().removeprefix("the ")):
                al = groups[name]
                n = sum(len(a.track_ids) for a in al)
                tiles.append(Tile(name, f"{len(al)} album{'s' if len(al) != 1 else ''} · {n} tracks", al, name))
            self.folder_grid.set_tiles(tiles)
            self.stack.setCurrentWidget(self.folder_grid)
        else:
            self.stack.setCurrentWidget(self.db)
        self._update_chrome()

    def open_folder(self, tile: Tile):
        self.history.append((self.stack.currentIndex(), None))
        self.drill_grid.set_tiles([album_tile(a) for a in tile.albums])
        self.stack.setCurrentWidget(self.drill_grid)
        self._crumb_text = tile.title
        self._update_chrome()

    def open_album(self, a: Album):
        self.history.append((self.stack.currentIndex(), getattr(self, "_crumb_text", None)))
        self.detail.show_album(a)
        self.stack.setCurrentWidget(self.detail)
        self._crumb_text = a.title
        self._update_chrome()

    def go_back(self):
        if not self.history:
            return
        idx, crumb = self.history.pop()
        self.stack.setCurrentIndex(idx)
        self._crumb_text = crumb
        self._update_chrome()

    def _update_chrome(self):
        deep = bool(self.history)
        self.back_btn.setVisible(deep)
        if deep:
            self.crumb.setText(getattr(self, "_crumb_text", "") or "")
        else:
            n = len(self.state.albums)
            self.crumb.setText({0: "Albums", 1: "Artists", 2: "Genres", 3: "Database"}[self.header])
            self.crumb.setToolTip(f"{n} albums")

    def set_compact(self, compact: bool):
        self.search.setFixedWidth(150 if compact else 230)
        self.search.setPlaceholderText("Search…" if compact else "Search albums, artists…")
        for b, name in zip(self.seg_buttons, HEADERS):
            b.setText(("DB" if name == "Database" else name.upper()) if compact else name.upper())
