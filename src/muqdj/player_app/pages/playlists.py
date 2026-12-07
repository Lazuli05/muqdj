from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QInputDialog, QLineEdit, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from .. import theme
from ..loose import path_key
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


def _mosaic_albums(state: PlayerState, ids: list[int]):
    albums = []
    for t in ids:
        a = state.album_of.get(t)
        if a and a not in albums:
            albums.append(a)
        if len(albums) == 4:
            break
    return albums


def mosaic(state: PlayerState, ids: list[int], size: int = 600) -> QImage:
    albums = _mosaic_albums(state, ids)
    img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    img.fill(QColor("#1a2028"))
    p = QPainter(img)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    if len(albums) < 4:
        cov = state.covers.get(albums[0], 600) if albums else None
        p.drawImage(
            QRectF(0, 0, size, size),
            cov if cov is not None and not cov.isNull()
            else placeholder_cover(albums[0].key if albums else "pl", size, albums[0].title if albums else "♪"),
        )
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
        self.pl = None
        self._mosaic_keys: set[str] = set()
        self._mosaic_dirty = False

        root = QHBoxLayout(self)
        root.setContentsMargins(30, 22, 30, 12)
        root.setSpacing(26)

        side = QVBoxLayout()
        side.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(label("Playlists", "Title"))
        head.addStretch(1)
        new_btn = BlobButton("plus", 32, "New", tip="Create a new playlist")
        new_btn.clicked.connect(lambda: ask_new_playlist(state, self))
        self.more_btn = BlobButton("more", 32, tip="More playlist actions: Vibe Playlist, Import M3U")
        self.more_btn.clicked.connect(self._more_menu)
        head.addWidget(new_btn)
        head.addWidget(self.more_btn)
        side.addLayout(head)
        side.addWidget(label("Drop songs here from any list or the map.", "Faint"))
        self.list = PlaylistList(state)
        self.list.setFixedWidth(272)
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
        e2 = label(
            "Right-click any song > Add to playlist, import an M3U, or press DJ above to generate a Vibe Playlist.\n"
            "Genre playlists appear automatically once the encoder has stored genre labels.",
            "Sub",
            wrap=True,
        )
        e2.setAlignment(Qt.AlignCenter)
        el.addWidget(e1)
        el.addWidget(e2)
        el.addStretch(2)
        self.stack.addWidget(empty)

        detail = QWidget()
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(24)
        self.cover = CoverArt(0.0)
        self.cover.setFixedSize(198, 198)
        top.addWidget(self.cover)

        info = QVBoxLayout()
        info.setSpacing(4)
        info.addStretch(1)
        self.kind = label("", "Section")
        self.name = label("", "Title", wrap=True)
        self.name.setStyleSheet("font-size: 30px;")
        self.meta = label("", "Sub")
        info.addWidget(self.kind)
        info.addWidget(self.name)
        info.addWidget(self.meta)
        info.addSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(8)
        play = BlobButton("play", 38, "Play")
        shuf = BlobButton("shuffle", 38, "Shuffle")
        play.clicked.connect(lambda: self.pl and state.play_list(self.pl.track_ids, mode="playlist"))
        shuf.clicked.connect(lambda: self.pl and state.play_list(self.pl.track_ids, shuffle=True, mode="playlist"))
        row.addWidget(play)
        row.addWidget(shuf)
        if state.dj_enabled:
            dj = BlobButton("dj", 38, "DJ")
            dj.clicked.connect(lambda: self.pl and self.pl.track_ids and state.start_dj_from(self.pl.track_ids, True))
            row.addWidget(dj)
        row.addStretch(1)
        info.addLayout(row)

        # Inline management actions row (unified machined-glass pills)
        act = QHBoxLayout()
        act.setSpacing(6)
        self.rename_btn = QPushButton("Rename")
        self.dup_btn = QPushButton("Duplicate")
        self.exp_btn = QPushButton("Export M3U")
        self.restore_btn = QPushButton("Restore Hidden")
        self.del_btn = QPushButton("Delete")
        for b in (self.rename_btn, self.dup_btn, self.exp_btn, self.restore_btn, self.del_btn):
            b.setObjectName("MiniChip")
            b.setCursor(Qt.PointingHandCursor)
            act.addWidget(b)
        self.rename_btn.clicked.connect(lambda: self.pl and self._rename(self.pl))
        self.dup_btn.clicked.connect(lambda: self.pl and self._duplicate(self.pl))
        self.exp_btn.clicked.connect(lambda: self.pl and self._export_m3u(self.pl))
        self.restore_btn.clicked.connect(lambda: self.pl and self._restore_removed(self.pl))
        self.del_btn.clicked.connect(lambda: self.pl and self._delete(self.pl))
        act.addStretch(1)
        info.addLayout(act)

        top.addLayout(info, 1)
        dl.addLayout(top)

        # Filter bar + reorder hint
        fbar = QHBoxLayout()
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Filter tracks in this playlist…")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setFixedWidth(260)
        self.filter_edit.textChanged.connect(self._apply_filter)
        fbar.addWidget(self.filter_edit)
        self.reorder_hint = label("Drag rows to reorder · Press Delete to remove", "Faint")
        fbar.addSpacing(8)
        fbar.addWidget(self.reorder_hint)
        fbar.addStretch(1)
        dl.addLayout(fbar)

        self.tracks = TrackList(state, show_album=True)
        self.tracks.reordered.connect(self._on_reordered)
        self.tracks.delete_requested.connect(self._remove_with_undo)
        dl.addWidget(self.tracks, 1)
        self.stack.addWidget(detail)
        root.addWidget(self.stack, 1)

        state.playlists_changed.connect(self._reload)
        state.covers.ready.connect(self._on_cover_ready)

    def _more_menu(self):
        m = QMenu(self)
        if self.state.dj_enabled:
            m.addAction(theme.icon("dj", theme.AQUA), "Create Vibe Playlist from Current Track…", self._save_vibe_playlist)
        m.addAction(theme.icon("import_m3u"), "Import M3U / M3U8 Playlist…", self._import_m3u)
        m.exec(self.more_btn.mapToGlobal(self.more_btn.rect().bottomLeft()))

    def showEvent(self, e):
        super().showEvent(e)
        if self._mosaic_dirty and self.pl is not None:
            self._mosaic_dirty = False
            self.cover.set_image(mosaic(self.state, self.pl.track_ids))

    def _on_cover_ready(self, key: str, _size: int):
        if self.pl is None or key not in self._mosaic_keys:
            return
        if not self.isVisible():
            self._mosaic_dirty = True
            return
        self.cover.set_image(mosaic(self.state, self.pl.track_ids))

    def _reload(self):
        keep = self.pid
        self.list.blockSignals(True)
        self.list.clear()
        users = [p for p in self.state.playlists if p.kind == "user"]
        genres = [p for p in self.state.playlists if p.kind == "genre"] if self.state.dj_enabled else []
        groups = (("MY PLAYLISTS", users, "playlists"), ("AUTO GENRES", genres, "sparkle")) if self.state.dj_enabled else (("MY PLAYLISTS", users, "playlists"),)
        for title, group, icon in groups:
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
            t = theme.active_theme()
            for p in group:
                it = QListWidgetItem(theme.icon(icon, t.muted, t.accent_fg), f"{p.name}   ·  {len(p.track_ids)}")
                it.setData(Qt.UserRole, p.id)
                self.list.addItem(it)
                if p.id == keep:
                    self.list.setCurrentItem(it)
        self.list.blockSignals(False)
        if keep is None and self.state.playlists:
            first_pl = self.state.playlists[0]
            keep = first_pl.id
            for row in range(self.list.count()):
                it = self.list.item(row)
                if it is not None and it.data(Qt.UserRole) == keep:
                    self.list.blockSignals(True)
                    self.list.setCurrentItem(it)
                    self.list.blockSignals(False)
                    break
        self._show(keep)

    def _picked(self, item, _):
        self._show(item.data(Qt.UserRole) if item else None)

    def _show(self, pid):
        self.pid = pid
        self.pl = next((p for p in self.state.playlists if p.id == pid), None)
        if not self.pl:
            self._mosaic_keys = set()
            self.stack.setCurrentIndex(0)
            return
        self.stack.setCurrentIndex(1)
        p = self.pl
        is_user = p.kind == "user"
        self.kind.setText("AUTO GENRE PLAYLIST" if not is_user else "PLAYLIST")
        self.name.setText(p.name)
        dur = sum(self.state.tracks[t].duration for t in p.track_ids if t in self.state.tracks)
        mins = int(dur) // 60
        length = f"{mins // 60} hr {mins % 60} min" if mins >= 60 else f"{mins} min"
        self.meta.setText(f"{len(p.track_ids)} songs  ·  {length}")
        self.rename_btn.setVisible(is_user)
        self.del_btn.setVisible(is_user)
        has_hidden = False
        if not is_user and self.state.db is not None:
            try:
                has_hidden = bool(self.state.db.genre_playlist_removed(p.id))
            except Exception:
                has_hidden = False
        self.restore_btn.setVisible(has_hidden)
        self.reorder_hint.setText(
            "Drag rows to reorder · Press Delete to remove" if is_user else "Press Delete to hide tracks from this genre"
        )
        self.tracks.playlist_id = p.id
        self._apply_filter()
        self._mosaic_keys = {a.key for a in _mosaic_albums(self.state, p.track_ids)}
        if self.isVisible():
            self._mosaic_dirty = False
            self.cover.set_image(mosaic(self.state, p.track_ids))
        else:
            self._mosaic_dirty = True

    def _apply_filter(self):
        if self.pl is None:
            return
        q = self.filter_edit.text().strip().lower()
        if not q:
            ids = list(self.pl.track_ids)
        else:
            ids = [
                tid
                for tid in self.pl.track_ids
                if tid in self.state.tracks
                and (
                    q in self.state.tracks[tid].title.lower()
                    or q in self.state.tracks[tid].artist.lower()
                    or q in self.state.tracks[tid].album.lower()
                )
            ]
        self.tracks.set_reorderable(self.pl.kind == "user" and not q)
        self.tracks.set_ids(ids)

    def _on_reordered(self, new_ids: list[int]):
        if self.pl is None or self.pl.kind != "user" or self.filter_edit.text().strip():
            return
        self.state.reorder_playlist(self.pl.id, new_ids)

    def _remove_with_undo(self, ids: list[int]):
        if self.pl is None or not ids:
            return
        pid = self.pl.id
        pl_name = self.pl.name
        prev_order = list(self.pl.track_ids)
        removed = list(ids)
        self.state.remove_from_playlist(pid, removed)

        def _undo():
            self.state.add_to_playlist(pid, removed)
            if self.pl and self.pl.id == pid and self.pl.kind == "user":
                self.state.reorder_playlist(pid, prev_order)

        self.state.toast_action.emit(
            f"Removed {len(removed)} {'song' if len(removed) == 1 else 'songs'} from {pl_name}",
            "UNDO",
            _undo,
        )

    def _list_menu(self, pos):
        item = self.list.itemAt(pos)
        pid = item.data(Qt.UserRole) if item else None
        pl = next((p for p in self.state.playlists if p.id == pid), None)
        if not pl:
            return
        m = QMenu(self)
        m.addAction(theme.icon("play"), "Play", lambda: self.state.play_list(pl.track_ids))
        m.addAction(theme.icon("shuffle"), "Shuffle", lambda: self.state.play_list(pl.track_ids, shuffle=True))
        m.addSeparator()
        m.addAction(theme.icon("duplicate"), "Duplicate…", lambda: self._duplicate(pl))
        m.addAction(theme.icon("export"), "Export M3U…", lambda: self._export_m3u(pl))
        if pl.kind == "user":
            m.addAction(theme.icon("edit"), "Rename…", lambda: self._rename(pl))
            m.addAction(theme.icon("trash", "#ff7a8a"), "Delete", lambda: self._delete(pl))
        else:
            m.addAction(theme.icon("reset"), "Restore removed tracks", lambda: self._restore_removed(pl))
        m.exec(self.list.viewport().mapToGlobal(pos))

    def _rename(self, pl):
        name, ok = QInputDialog.getText(self, "Rename playlist", "Name:", text=pl.name)
        if ok and name.strip():
            self.state.rename_playlist(pl.id, name.strip())

    def _duplicate(self, pl):
        name, ok = QInputDialog.getText(self, "Duplicate playlist", "New playlist name:", text=f"{pl.name} (Copy)")
        if ok and name.strip():
            new_pid = self.state.duplicate_playlist(pl.id, name.strip())
            if new_pid is not None:
                self.pid = new_pid
                self._reload()
                self.state.toast.emit(f"Duplicated to “{name.strip()}”")

    def _delete(self, pl):
        if QMessageBox.question(
            self, "Delete playlist", f"Delete “{pl.name}”? The songs stay in your library."
        ) == QMessageBox.Yes:
            self.state.delete_playlist(pl.id)

    def _restore_removed(self, pl):
        n = self.state.restore_removed_from_genre_playlist(pl.id)
        self.state.toast.emit(
            f"Restored {n} removed {'track' if n == 1 else 'tracks'} to {pl.name}"
            if n else f"No removed tracks in {pl.name}"
        )

    def _save_vibe_playlist(self):
        s = self.state
        if s.db is None:
            s.toast.emit("Open a database first")
            return
        if s.dj_on and len(s.queue) >= 2:
            default_name = f"DJ Session · {s.tracks[s.seed].title}" if s.seed in s.tracks else "DJ Session"
            ids = list(s.queue)
        else:
            cur = s.current()
            if cur is None or cur not in s.encoded or s.index is None:
                s.toast.emit("Play an encoded song (or run DJ mode) to generate a Vibe Playlist")
                return
            chain = s.index.radio(cur, length=20, mode="vibe", drift=0.35)
            ids = [tid for tid, _ in chain]
            default_name = f"Vibe · {s.tracks[cur].title}"
        name, ok = QInputDialog.getText(self, "Save Vibe Playlist", "Playlist name:", text=default_name)
        if ok and name.strip():
            pid = s.new_playlist(name.strip(), ids)
            if pid is not None:
                self.pid = pid
                self._reload()
                s.toast.emit(f"Saved “{name.strip()}” ({len(ids)} songs)")

    def _export_m3u(self, pl):
        default_path = str(Path.home() / f"{pl.name}.m3u8")
        path, _ = QFileDialog.getSaveFileName(self, "Export M3U8 playlist", default_path, "M3U8 Playlist (*.m3u8 *.m3u)")
        if not path:
            return
        lines = ["#EXTM3U"]
        for tid in pl.track_ids:
            t = self.state.tracks.get(tid)
            if not t:
                continue
            artist_title = f"{t.artist} - {t.title}" if t.artist else t.title
            lines.append(f"#EXTINF:{int(round(t.duration))},{artist_title}")
            lines.append(t.path)
        try:
            Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.state.toast.emit(f"Exported {len(pl.track_ids)} songs to {Path(path).name}")
        except OSError as exc:
            self.state.toast.emit(f"Export failed: {exc}")

    def _import_m3u(self):
        if self.state.db is None:
            self.state.toast.emit("Open a database first")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Import M3U playlist", str(Path.home()), "M3U Playlists (*.m3u *.m3u8);;All files (*)"
        )
        if not path:
            return
        m3u = Path(path)
        try:
            raw = m3u.read_bytes()
            text = raw.decode("utf-8-sig", errors="replace")
        except OSError as exc:
            self.state.toast.emit(f"Couldn't read {m3u.name}: {exc}")
            return
        by_name: dict[str, int] = {os.path.basename(t.path).lower(): tid for tid, t in self.state.tracks.items()}
        matched: list[int] = []
        seen: set[int] = set()
        for line in text.splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            cand = Path(s) if os.path.isabs(s) else (m3u.parent / s)
            tid = self.state.by_path.get(path_key(str(cand)))
            if tid is None:
                tid = by_name.get(os.path.basename(s).lower())
            if tid is not None and tid not in seen:
                seen.add(tid)
                matched.append(tid)
        if not matched:
            self.state.toast.emit("No tracks from that M3U matched your open library")
            return
        pid = self.state.new_playlist(m3u.stem, matched)
        if pid is not None:
            self.pid = pid
            self._reload()
            self.state.toast.emit(f"Imported “{m3u.stem}” ({len(matched)} matched songs)")
