from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import (QHBoxLayout, QInputDialog, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import theme
from ..state import PlayerState
from ..tracks import MIME, TrackList, ask_new_playlist, fmt_time, mime_tracks
from ..widgets import BlobButton, CoverArt, label, placeholder_cover


class PlaylistList(QListWidget):
    """Sidebar of playlists that accepts songs dropped onto it."""

    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        item = self.itemAt(e.position().toPoint())
        if item and item.data(Qt.UserRole):
            self.setCurrentItem(item)
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):
        item = self.itemAt(e.position().toPoint())
        pid = item.data(Qt.UserRole) if item else None
        if pid:
            self.state.add_to_playlist(pid, mime_tracks(e.mimeData()))
            e.acceptProposedAction()


def mosaic(state: PlayerState, ids: list[int], size: int = 600) -> QImage:
    albums = []
    for t in ids:
        a = state.album_of.get(t)
        if a and a not in albums:
            albums.append(a)
        if len(albums) == 4:
            break
    img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    img.fill(QColor("#1a2028"))
    p = QPainter(img)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    if len(albums) < 4:
        cov = state.covers.get(albums[0], 600) if albums else None
        p.drawImage(QRectF(0, 0, size, size), cov if cov is not None and not cov.isNull()
                    else placeholder_cover(albums[0].key if albums else "pl", size, albums[0].title if albums else "♪"))
    else:
        h = size / 2
        for k, a in enumerate(albums):
            cov = state.covers.get(a, 300)
            if cov is None or cov.isNull():
                cov = placeholder_cover(a.key, 300, a.title)
            p.drawImage(QRectF((k % 2) * h, (k // 2) * h, h, h), cov)
    p.end()
    return img


class PlaylistsPage(QWidget):
    def __init__(self, state: PlayerState):
        super().__init__()
        self.state = state
        self.pid: int | None = None
        root = QHBoxLayout(self)
        root.setContentsMargins(30, 24, 30, 12)
        root.setSpacing(28)

        side = QVBoxLayout()
        side.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label("Playlists", "Title"))
        head.addStretch(1)
        new = BlobButton("plus", 34, tip="New playlist")
        new.clicked.connect(lambda: ask_new_playlist(state, self))
        head.addWidget(new)
        side.addLayout(head)
        side.addWidget(label("Drop songs here from any list or the map.", "Faint"))
        self.list = PlaylistList(state)
        self.list.setFixedWidth(270)
        self.list.currentItemChanged.connect(self._picked)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._list_menu)
        side.addWidget(self.list, 1)
        root.addLayout(side)

        self.stack = QStackedWidget()
        empty = QWidget()
        el = QVBoxLayout(empty)
        el.addStretch(1)
        e1 = label("No playlist selected", "Title")
        e1.setAlignment(Qt.AlignCenter)
        e2 = label("Right-click any song → Add to playlist, or make one with +.\n"
                   "Genre playlists appear automatically once the encoder has stored genre labels.", "Sub", wrap=True)
        e2.setAlignment(Qt.AlignCenter)
        el.addWidget(e1)
        el.addWidget(e2)
        el.addStretch(2)
        self.stack.addWidget(empty)

        detail = QWidget()
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(14)
        top = QHBoxLayout()
        top.setSpacing(28)
        self.cover = CoverArt(0.0)
        self.cover.setFixedSize(210, 210)
        top.addWidget(self.cover)
        info = QVBoxLayout()
        info.setSpacing(4)
        info.addStretch(1)
        self.kind = label("", "Section")
        self.name = label("", "Title", wrap=True)
        self.name.setStyleSheet("font-size: 34px;")
        self.meta = label("", "Sub")
        info.addWidget(self.kind)
        info.addWidget(self.name)
        info.addWidget(self.meta)
        info.addSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(10)
        play = BlobButton("play", 40, "PLAY")
        shuf = BlobButton("shuffle", 40, "SHUFFLE")
        dj = BlobButton("dj", 40, "DJ FROM HERE")
        play.clicked.connect(lambda: self.pl and state.play_list(self.pl.track_ids, mode="playlist"))
        shuf.clicked.connect(lambda: self.pl and state.play_list(self.pl.track_ids, shuffle=True, mode="playlist"))
        dj.clicked.connect(lambda: self.pl and self.pl.track_ids and state.start_dj_from(self.pl.track_ids, True))
        for b in (play, shuf, dj):
            row.addWidget(b)
        row.addStretch(1)
        info.addLayout(row)
        top.addLayout(info, 1)
        dl.addLayout(top)
        self.tracks = TrackList(state, show_album=True)
        dl.addWidget(self.tracks, 1)
        self.stack.addWidget(detail)
        root.addWidget(self.stack, 1)

        self.pl = None
        state.playlists_changed.connect(self._reload)
        state.covers.ready.connect(lambda *_: self.pl and self.cover.set_image(mosaic(state, self.pl.track_ids)))

    def _reload(self):
        keep = self.pid
        self.list.blockSignals(True)
        self.list.clear()
        users = [p for p in self.state.playlists if p.kind == "user"]
        genres = [p for p in self.state.playlists if p.kind == "genre"]
        for title, group, icon in (("MY PLAYLISTS", users, "playlists"), ("AUTO GENRES", genres, "sparkle")):
            head = QListWidgetItem(title)
            head.setFlags(Qt.NoItemFlags)
            head.setForeground(QColor(theme.AQUA))
            f = head.font()
            f.setBold(True)
            f.setPointSizeF(7.5)
            f.setLetterSpacing(QFont.AbsoluteSpacing, 2)
            head.setFont(f)
            self.list.addItem(head)
            if not group:
                hint = QListWidgetItem("  none yet")
                hint.setFlags(Qt.NoItemFlags)
                hint.setForeground(QColor(theme.FAINT))
                self.list.addItem(hint)
            for p in group:
                it = QListWidgetItem(theme.icon(icon, theme.MUTED, "#03202c"), f"{p.name}   ·  {len(p.track_ids)}")
                it.setData(Qt.UserRole, p.id)
                self.list.addItem(it)
                if p.id == keep:
                    self.list.setCurrentItem(it)
        self.list.blockSignals(False)
        self._show(keep)

    def _picked(self, item, _):
        self._show(item.data(Qt.UserRole) if item else None)

    def _show(self, pid):
        self.pid = pid
        self.pl = next((p for p in self.state.playlists if p.id == pid), None)
        if not self.pl:
            self.stack.setCurrentIndex(0)
            return
        self.stack.setCurrentIndex(1)
        p = self.pl
        self.kind.setText("AUTO GENRE PLAYLIST" if p.kind == "genre" else "PLAYLIST")
        self.name.setText(p.name)
        dur = sum(self.state.tracks[t].duration for t in p.track_ids if t in self.state.tracks)
        self.meta.setText(f"{len(p.track_ids)} songs  ·  {fmt_time(dur)}")
        self.tracks.playlist_id = p.id
        self.tracks.set_ids(p.track_ids)
        self.cover.set_image(mosaic(self.state, p.track_ids))

    def _list_menu(self, pos):
        item = self.list.itemAt(pos)
        pid = item.data(Qt.UserRole) if item else None
        pl = next((p for p in self.state.playlists if p.id == pid), None)
        if not pl:
            return
        m = QMenu(self)
        m.addAction("Play", lambda: self.state.play_list(pl.track_ids))
        m.addAction("Shuffle", lambda: self.state.play_list(pl.track_ids, shuffle=True))
        if pl.kind == "user":
            m.addSeparator()
            m.addAction("Rename…", lambda: self._rename(pl))
            m.addAction("Delete", lambda: self._delete(pl))
        m.exec(self.list.viewport().mapToGlobal(pos))

    def _rename(self, pl):
        name, ok = QInputDialog.getText(self, "Rename playlist", "Name:", text=pl.name)
        if ok and name.strip():
            self.state.db.rename_playlist(pl.id, name.strip())
            self.state.refresh_playlists()

    def _delete(self, pl):
        if QMessageBox.question(self, "Delete playlist", f"Delete “{pl.name}”? The songs stay in your library.") \
                == QMessageBox.Yes:
            self.state.db.delete_playlist(pl.id)
            self.state.refresh_playlists()
