from __future__ import annotations

from collections import defaultdict

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QLineEdit, QPushButton, QSplitter, QStackedWidget, QVBoxLayout,
                               QWidget)

from .. import theme
from ..grid import CoverGrid, Tile
from ..state import Album, PlayerState
from ..tracks import TrackList, fmt_time, track_menu
from ..widgets import BlobButton, CoverArt, label
from .dbbrowser import DbBrowser

HEADERS = ["All", "Artists", "Genres", "Database"]
SORTS = [("artist", "Artist"), ("album", "Album"), ("year", "Year"), ("tracks", "Tracks"), ("favorites", "Favorites")]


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
        lay.setSpacing(30)
        left = QVBoxLayout()
        self.cover = CoverArt(0.18)
        self.cover.setFixedSize(320, 386)
        left.addWidget(self.cover)
        left.addStretch(1)
        lay.addLayout(left)
        right = QVBoxLayout()
        right.setSpacing(6)
        right.addWidget(label("ALBUM", "Section"))
        self.title = label("", "Title", wrap=True)
        self.artist_btn = QPushButton("")
        self.artist_btn.setObjectName("LinkBtn")
        self.artist_btn.setCursor(Qt.PointingHandCursor)
        self.artist_btn.setStyleSheet(f"font-size: 15px; color: {theme.AQUA}; font-weight: 700;")
        self.artist_btn.clicked.connect(lambda: self.album and self.album.artist and state.navigate_artist.emit(self.album.artist))
        self.meta = label("", "Faint")
        right.addWidget(self.title)
        right.addWidget(self.artist_btn)
        right.addWidget(self.meta)
        right.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        play = BlobButton("play", 38, "Play")
        shuf = BlobButton("shuffle", 38, "Shuffle")
        play.clicked.connect(lambda: self.album and state.play_album(self.album))
        shuf.clicked.connect(lambda: self.album and state.play_album(self.album, shuffle=True))
        row.addWidget(play)
        row.addWidget(shuf)
        if state.dj_enabled:
            tag = BlobButton("tag", 38, tip="Edit album files in Tagger")
            tag.clicked.connect(self._edit_in_tagger)
            row.addWidget(tag)
        row.addStretch(1)
        right.addLayout(row)
        right.addSpacing(6)
        self.tracks = TrackList(state)
        right.addWidget(self.tracks, 1)
        lay.addLayout(right, 1)
        state.covers.ready.connect(self._cover_ready)

    def set_compact(self, compact: bool):
        if compact:
            self.cover.setFixedSize(200, 242)
        else:
            self.cover.setFixedSize(320, 386)

    def _edit_in_tagger(self):
        if not self.album:
            return
        paths = [self.state.tracks[tid].path for tid in self.album.track_ids if tid in self.state.tracks]
        if paths:
            self.state.navigate_tagger.emit(paths)

    def show_album(self, a: Album):
        self.album = a
        self.title.setText(a.title)
        self.artist_btn.setText(a.artist)
        bits = [str(a.year)] if a.year else []
        bits += [a.genre, f"{len(a.track_ids)} tracks", fmt_time(a.duration)]
        unenc = sum(1 for tid in a.track_ids if not self.state.is_encoded(tid))
        if unenc:
            bits.append(f"{unenc} unencoded")
        self.meta.setText("   ·   ".join(bits))
        self.tracks.set_ids(a.track_ids)
        self.cover.set_image(self.state.covers.get(a, 600))

    def _cover_ready(self, key, size):
        if self.album and key == self.album.key and size == 600:
            self.cover.set_image(self.state.covers.get(self.album, 600))


class SearchResultsView(QWidget):
    """Unified search view: matching albums above + matching individual songs below."""

    album_opened = None

    def __init__(self, state: PlayerState, on_open_album):
        super().__init__()
        self.state = state
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 8)
        lay.setSpacing(8)
        splitter = QSplitter(Qt.Vertical)

        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(4)
        self.alb_head = label("ALBUMS", "Section")
        tl.addWidget(self.alb_head)
        self.grid = CoverGrid(state, 178)
        self.grid.opened.connect(lambda t: on_open_album(t.payload))
        self.grid.context.connect(lambda t, pos: track_menu(state, t.payload.track_ids, self, pos))
        tl.addWidget(self.grid, 1)

        bot = QWidget()
        bl = QVBoxLayout(bot)
        bl.setContentsMargins(0, 6, 0, 0)
        bl.setSpacing(4)
        self.song_head = label("MATCHING SONGS", "Section")
        bl.addWidget(self.song_head)
        self.songs = TrackList(state, show_album=True)
        bl.addWidget(self.songs, 1)

        splitter.addWidget(top)
        splitter.addWidget(bot)
        splitter.setSizes([280, 340])
        lay.addWidget(splitter, 1)

    def set_results(self, albums: list[Album], song_ids: list[int]):
        self.alb_head.setText(f"MATCHING ALBUMS ({len(albums)})")
        self.song_head.setText(f"MATCHING SONGS ({len(song_ids)})")
        self.grid.set_tiles([album_tile(a) for a in albums])
        self.songs.set_ids(song_ids)


class AlbumsPage(QWidget):
    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        # Stack of (stack_index, crumb_label)
        self.history: list[tuple[int, str]] = []
        self._crumbs: list[str] = ["Albums"]
        self.sort_key = "artist"

        root = QVBoxLayout(self)
        root.setContentsMargins(30, 22, 30, 0)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.back_btn = BlobButton("back", 34, tip="Back")
        self.back_btn.clicked.connect(self.go_back)
        top.addWidget(self.back_btn)

        # Clickable breadcrumb container
        self.crumb_bar = QHBoxLayout()
        self.crumb_bar.setSpacing(4)
        top.addLayout(self.crumb_bar)
        top.addStretch(1)

        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.seg = QButtonGroup(self)
        visible_headers = HEADERS if state.dj_enabled else HEADERS[:3]
        for i, name in enumerate(visible_headers):
            b = QPushButton(name)
            b.setObjectName("Seg")
            b.setProperty("segPos", "first" if i == 0 else ("last" if i == len(visible_headers) - 1 else "mid"))
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            self.seg.addButton(b, i)
            seg.addWidget(b)
        self.seg.button(0).setChecked(True)
        self.seg.idClicked.connect(self.show_header)
        top.addLayout(seg)
        top.addSpacing(8)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search songs, albums, artists…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(240)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(160)
        self._search_timer.timeout.connect(self._apply_search)
        self.search.textChanged.connect(lambda _: self._search_timer.start())
        top.addWidget(self.search)

        shuf = BlobButton("shuffle", 34, tip="Shuffle the whole library")
        shuf.clicked.connect(state.shuffle_library)
        top.addWidget(shuf)
        root.addLayout(top)

        # Sort pills row (quiet glass pills, Apple 2006 hierarchy)
        self.sort_bar = QWidget()
        sbl = QHBoxLayout(self.sort_bar)
        sbl.setContentsMargins(0, 2, 0, 2)
        sbl.setSpacing(4)
        sbl.addWidget(label("SORT", "Section"))
        sbl.addSpacing(4)
        self.sort_group = QButtonGroup(self)
        for idx, (key, title) in enumerate(SORTS):
            b = QPushButton(title)
            b.setObjectName("GhostPill")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            if key == self.sort_key:
                b.setChecked(True)
            self.sort_group.addButton(b, idx)
            sbl.addWidget(b)
        self.sort_group.idClicked.connect(self._on_sort)
        sbl.addStretch(1)
        self.count_lbl = label("", "Faint")
        sbl.addWidget(self.count_lbl)
        root.addWidget(self.sort_bar)

        self.seg_buttons = [self.seg.button(i) for i in range(len(visible_headers))]
        self.stack = QStackedWidget()
        self.all_grid = CoverGrid(state)
        self.folder_grid = CoverGrid(state, 210)
        self.drill_grid = CoverGrid(state)
        self.detail = AlbumDetail(state)
        self.db = DbBrowser(state)
        self.search_view = SearchResultsView(state, self.open_album)
        for w in (self.all_grid, self.folder_grid, self.drill_grid, self.detail, self.db, self.search_view):
            self.stack.addWidget(w)
        root.addWidget(self.stack, 1)

        for g in (self.all_grid, self.drill_grid):
            g.opened.connect(lambda t: self.open_album(t.payload))
            g.context.connect(lambda t, pos: track_menu(state, t.payload.track_ids, self, pos))
        self.folder_grid.opened.connect(self.open_folder)
        self.folder_grid.context.connect(
            lambda t, pos: track_menu(state, [i for a in t.albums for i in a.track_ids], self, pos)
        )
        state.library_changed.connect(self._reload)
        state.stats_changed.connect(self._stats_changed)
        self.header = 0
        self._update_chrome()

    def refresh_theme(self):
        t = theme.active_theme()
        self.detail.artist_btn.setStyleSheet(f"font-size: 15px; color: {t.accent}; font-weight: 700;")
        self.all_grid.viewport().update()
        self.folder_grid.viewport().update()
        self.drill_grid.viewport().update()
        self.detail.cover._cache = None
        self.detail.cover.update()
        self.update()

    def _stats_changed(self):
        if self.header == 0 and self.sort_key == "favorites" and not self.history and not self.search.text().strip():
            self.show_header(0)

    def _on_sort(self, idx: int):
        self.sort_key = SORTS[idx][0]
        if self.header == 0 and not self.history and not self.search.text().strip():
            self.show_header(0)

    def _sorted_albums(self, albums: list[Album]) -> list[Album]:
        if self.sort_key == "album":
            return sorted(albums, key=lambda a: a.title.lower().removeprefix("the "))
        if self.sort_key == "year":
            return sorted(albums, key=lambda a: (-(a.year or 0), a.title.lower()))
        if self.sort_key == "tracks":
            return sorted(albums, key=lambda a: (-len(a.track_ids), a.title.lower()))
        if self.sort_key == "favorites":
            fav_albums = [a for a in albums if any(self.state.is_favorite(t) for t in a.track_ids)]
            return sorted(
                fav_albums,
                key=lambda a: (-sum(1 for t in a.track_ids if self.state.is_favorite(t)), a.title.lower()),
            )
        return sorted(albums, key=lambda a: (a.artist.lower().removeprefix("the "), a.year or 0, a.title.lower()))

    def _reload(self):
        self.history.clear()
        self.show_header(self.seg.checkedId())

    def _apply_search(self):
        q = self.search.text().strip().lower()
        if self.header == 3:
            return
        if not q:
            self.history.clear()
            self.show_header(self.header)
            return
        albums = [a for a in self.state.albums if q in a.title.lower() or q in a.artist.lower() or q in a.genre.lower()]
        song_ids = [
            t.id
            for t in self.state.tracks.values()
            if q in t.title.lower() or q in t.artist.lower() or q in t.album.lower() or q in t.genre.lower()
        ]
        song_ids.sort(key=lambda tid: (
            0 if self.state.tracks[tid].title.lower().startswith(q) else 1,
            self.state.tracks[tid].artist.lower(),
            self.state.tracks[tid].title.lower(),
        ))
        self.history.clear()
        self.search_view.set_results(albums, song_ids[:500])
        self.stack.setCurrentWidget(self.search_view)
        self._crumbs = [f"Search “{self.search.text().strip()}”"]
        self._update_chrome()

    def show_header(self, i: int):
        self.header = i
        self.history.clear()
        if i != 3 and self.search.text().strip():
            self._apply_search()
            return
        root_name = {0: "Albums", 1: "Artists", 2: "Genres", 3: "Database"}[i]
        self._crumbs = [root_name]
        albums = list(self.state.albums)
        if i == 0:
            ordered = self._sorted_albums(albums)
            self.all_grid.set_tiles([album_tile(a) for a in ordered])
            self.stack.setCurrentWidget(self.all_grid)
            self.count_lbl.setText(f"{len(ordered):,} albums · {len(self.state.tracks):,} tracks")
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

    def open_artist_by_name(self, artist: str):
        want = (artist or "").strip().lower()
        matches = [a for a in self.state.albums if a.artist.strip().lower() == want or want in a.artist.lower()]
        if not matches:
            self.state.toast.emit(f"No albums found for {artist}")
            return
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.seg.button(1).setChecked(True)
        self.show_header(1)
        if len(matches) == 1:
            self.open_album(matches[0])
        else:
            n = sum(len(a.track_ids) for a in matches)
            tile = Tile(artist, f"{len(matches)} albums · {n} tracks", matches, artist)
            self.open_folder(tile)

    def open_folder(self, tile: Tile):
        self.history.append((self.stack.currentIndex(), self._crumbs[-1] if self._crumbs else ""))
        self.drill_grid.set_tiles([album_tile(a) for a in tile.albums])
        self.stack.setCurrentWidget(self.drill_grid)
        self._crumbs.append(tile.title)
        self._update_chrome()

    def open_album(self, a: Album):
        self.history.append((self.stack.currentIndex(), self._crumbs[-1] if self._crumbs else ""))
        self.detail.show_album(a)
        self.stack.setCurrentWidget(self.detail)
        self._crumbs.append(a.title)
        self._update_chrome()

    def go_back(self):
        if not self.history:
            return
        idx, _ = self.history.pop()
        if len(self._crumbs) > 1:
            self._crumbs.pop()
        self.stack.setCurrentIndex(idx)
        self._update_chrome()

    def _jump_crumb(self, depth: int):
        while len(self.history) > depth:
            self.go_back()

    def _update_chrome(self):
        deep = bool(self.history)
        self.back_btn.setVisible(deep)
        show_sort = self.header == 0 and not deep and not self.search.text().strip()
        self.sort_bar.setVisible(show_sort)

        # Rebuild clickable breadcrumbs cleanly (detach immediately so no ghost label lingers)
        while self.crumb_bar.count():
            item = self.crumb_bar.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        for idx, text in enumerate(self._crumbs):
            if idx > 0:
                sep = label("›", "Crumb")
                self.crumb_bar.addWidget(sep)
            last = idx == len(self._crumbs) - 1
            if last:
                lbl = label(text, "Title")
                self.crumb_bar.addWidget(lbl)
            else:
                btn = QPushButton(text)
                btn.setObjectName("LinkBtn")
                btn.setCursor(Qt.PointingHandCursor)
                btn.setStyleSheet(f"color: {theme.MUTED}; font-family: 'Michroma'; font-size: 11px;")
                btn.clicked.connect(lambda _=False, d=idx: self._jump_crumb(d))
                self.crumb_bar.addWidget(btn)

    def set_compact(self, compact: bool):
        self.search.setFixedWidth(150 if compact else 240)
        self.search.setPlaceholderText("Search…" if compact else "Search songs, albums, artists…")
        for b, name in zip(self.seg_buttons, HEADERS):
            b.setText(("DB" if name == "Database" else name.upper()) if compact else name.upper())
        self.detail.set_compact(compact)
