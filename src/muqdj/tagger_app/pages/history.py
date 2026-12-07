"""UNDO: every apply is a session of backups that can be rolled back asynchronously,
with session details, partial-undo retry, prune undone, and open backups folder."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QHBoxLayout, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QSplitter,
                               QVBoxLayout, QWidget)

from ...player_app.widgets import label
from .. import journal as jn
from ..style import BAD, Blob, WARN, glass


def _size(n: int) -> str:
    val = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024:
            return f"{val:.0f} {unit}"
        val /= 1024
    return f"{val:.1f} TB"


class HistoryPage(QWidget):
    undone = Signal(str)
    undo_requested = Signal(object)
    delete_requested = Signal(object)
    prune_requested = Signal()

    def __init__(self, root=None):
        super().__init__()
        self.root = root
        self.items: list[jn.Session] = []
        self.busy = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 20, 26, 18)
        lay.setSpacing(12)

        top = QHBoxLayout()
        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(label("Undo", "Title"))
        self.sub = label("", "Sub", wrap=True)
        head.addWidget(self.sub)
        top.addLayout(head, 1)

        self.open_btn = Blob("open", 36, "BACKUPS", tip="Open the backups folder in File Explorer")
        self.prune_btn = Blob("clear", 36, "PRUNE UNDONE", tip="Delete all sessions that have already been undone")
        self.del_btn = Blob("trash", 36, "FORGET", tip="Delete these backups (the music stays as it is now)")
        self.undo_btn = Blob("undo", 38, "UNDO", tip="Put every file in this session back as it was")
        for b in (self.open_btn, self.prune_btn, self.del_btn, self.undo_btn):
            top.addWidget(b)
        lay.addLayout(top)

        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(12)

        left = glass()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 14, 14, 14)
        ll.addWidget(label("APPLY SESSIONS · newest first", "Section"))
        self.list = QListWidget()
        self.list.setWordWrap(True)
        ll.addWidget(self.list, 1)
        split.addWidget(left)

        right = glass()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(14, 14, 14, 14)
        rl.setSpacing(8)
        rl.addWidget(label("SESSION DETAILS", "Section"))
        self.detail_head = label("Select a session to inspect backed-up files, renames, and any errors.", "Sub", wrap=True)
        rl.addWidget(self.detail_head)
        self.details = QPlainTextEdit()
        self.details.setObjectName("DetailsView")
        self.details.setReadOnly(True)
        rl.addWidget(self.details, 1)
        split.addWidget(right)

        split.setSizes([460, 560])
        split.setStretchFactor(1, 1)
        lay.addWidget(split, 1)

        self.undo_btn.clicked.connect(self._undo)
        self.del_btn.clicked.connect(self._forget)
        self.prune_btn.clicked.connect(self._prune)
        self.open_btn.clicked.connect(self._open_folder)
        self.list.currentRowChanged.connect(self._selection_changed)
        self.reload()

    def backup_dir(self) -> Path:
        return Path(self.root) if self.root is not None else jn.default_root()

    def set_busy(self, busy: bool):
        self.busy = busy
        self._buttons()

    def reload(self):
        cur_dir = self._current().dir if self._current() else None
        self.items = jn.sessions(self.root)
        self.list.clear()
        select_idx = 0
        for idx, s in enumerate(self.items):
            if cur_dir is not None and s.dir == cur_dir:
                select_idx = idx
            when = time.strftime("%d %b %Y  %H:%M", time.localtime(s.created))
            if s.undone:
                state = "UNDONE"
            elif s.last_problems:
                state = f"PARTIAL · {len(s.last_problems)} problem(s) — Retry Undo"
            else:
                state = "can be undone"
            it = QListWidgetItem(
                f"{when}   ·   {s.label or s.dir.name}\n"
                f"{s.files} files backed up · {s.renames} renames · {_size(s.size)} · {state}"
            )
            if s.undone:
                it.setForeground(Qt.gray)
            elif s.last_problems:
                it.setForeground(QColor(WARN))
            self.list.addItem(it)
        total = sum(s.size for s in self.items)
        self.sub.setText(
            f"Full copies of every file are kept before it is changed ({_size(total)} in {self.backup_dir()}). "
            f"Undo the newest session first."
        )
        if self.items:
            self.list.setCurrentRow(select_idx)
        else:
            self._show_details(None)
        self._buttons()

    def _current(self) -> jn.Session | None:
        i = self.list.currentRow()
        return self.items[i] if 0 <= i < len(self.items) else None

    def _selection_changed(self, _row: int):
        self._show_details(self._current())
        self._buttons()

    def _show_details(self, s: jn.Session | None):
        if s is None:
            self.detail_head.setText("No backup sessions yet.")
            self.details.setPlainText("")
            return
        when = time.strftime("%d %b %Y  %H:%M:%S", time.localtime(s.created))
        if s.undone:
            status = "Undone"
        elif s.last_problems:
            status = f"Partial undo ({len(s.last_problems)} problem(s) remaining)"
        else:
            status = "Active (can be undone)"
        self.detail_head.setText(f"{s.label or s.dir.name}  ·  {when}  ·  {_size(s.size)}  ·  {status}")

        data = jn.session_details(s.dir)
        entries = data.get("entries") or []
        problems = data.get("last_problems") or []
        lines: list[str] = []
        if problems:
            lines.append("LAST UNDO ERRORS (fix file locks then click Retry Undo):")
            for p in problems:
                lines.append(f"  ✗ {p}")
            lines.append("")

        renames = [e for e in entries if e.get("kind") == "rename"]
        files = [e for e in entries if e.get("kind") == "file"]
        created = [e for e in entries if e.get("kind") == "created"]

        if files:
            lines.append(f"BACKED-UP FILES ({len(files)}):")
            for e in files:
                mark = " [reverted]" if e.get("undone") else ""
                lines.append(f"  • {e.get('path', '')}{mark}")
            lines.append("")
        if renames:
            lines.append(f"RENAMES ({len(renames)}):")
            for e in renames:
                tag = "[folder] " if e.get("is_dir") else ""
                mark = " [reverted]" if e.get("undone") else ""
                lines.append(f"  • {tag}{e.get('src', '')}\n      → {e.get('dst', '')}{mark}")
            lines.append("")
        if created:
            lines.append(f"CREATED FILES ({len(created)}):")
            for e in created:
                mark = " [removed]" if e.get("undone") else ""
                lines.append(f"  • {e.get('path', '')}{mark}")
            lines.append("")
        if not lines:
            lines.append("No entries recorded in this session.")
        self.details.setPlainText("\n".join(lines).rstrip())

    def _buttons(self):
        s = self._current()
        has_undone = any(x.undone for x in self.items)
        can_undo = not self.busy and s is not None and not s.undone
        self.undo_btn.setEnabled(can_undo)
        if s is not None and not s.undone and s.last_problems:
            self.undo_btn.setText("RETRY UNDO")
            self.undo_btn.setToolTip("Retry reverting the remaining items from this session")
        else:
            self.undo_btn.setText("UNDO")
            self.undo_btn.setToolTip("Put every file in this session back as it was")
        self.del_btn.setEnabled(not self.busy and s is not None)
        self.prune_btn.setEnabled(not self.busy and has_undone)
        self.open_btn.setEnabled(True)

    def _undo(self):
        s = self._current()
        if self.busy or s is None or s.undone:
            return
        newer = [x for x in self.items if x.created > s.created and not x.undone]
        action = "Retry undoing the remaining changes" if s.last_problems else f"Put back the {s.files} files and {s.renames} renames"
        msg = f"{action} from this session?"
        if newer:
            msg += f"\n\n{len(newer)} newer session(s) are not undone yet; undo those first if they touched the same files."
        if QMessageBox.question(self, "Undo", msg) != QMessageBox.Yes:
            return
        self.undo_requested.emit(s)

    def _forget(self):
        s = self._current()
        if self.busy or s is None:
            return
        if QMessageBox.question(
            self,
            "Forget backups",
            f"Delete the {_size(s.size)} of backups for this session? It can't be undone after.",
        ) != QMessageBox.Yes:
            return
        self.delete_requested.emit(s)

    def _prune(self):
        undone = [s for s in self.items if s.undone]
        if self.busy or not undone:
            return
        total_sz = sum(s.size for s in undone)
        if QMessageBox.question(
            self,
            "Prune undone sessions",
            f"Delete {len(undone)} already-undone session(s) ({_size(total_sz)})?",
        ) != QMessageBox.Yes:
            return
        self.prune_requested.emit()

    def _open_folder(self):
        d = self.backup_dir()
        d.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))
