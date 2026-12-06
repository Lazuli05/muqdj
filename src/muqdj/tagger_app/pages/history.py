"""UNDO: every apply is a session of backups that can be rolled back."""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QMessageBox, QVBoxLayout, QWidget

from ...player_app.widgets import label
from .. import journal as jn
from ..style import Blob, glass


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


class HistoryPage(QWidget):
    undone = Signal(str)

    def __init__(self, root=None):
        super().__init__()
        self.root = root
        self.items: list[jn.Session] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 22, 26, 20)
        lay.setSpacing(14)
        top = QHBoxLayout()
        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(label("Undo", "Title"))
        self.sub = label("", "Sub", wrap=True)
        head.addWidget(self.sub)
        top.addLayout(head, 1)
        self.undo_btn = Blob("undo", 40, "UNDO", tip="Put every file in this session back as it was")
        self.del_btn = Blob("trash", 40, "FORGET", tip="Delete these backups (the music stays as it is now)")
        top.addWidget(self.del_btn)
        top.addWidget(self.undo_btn)
        lay.addLayout(top)
        box = glass()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(14, 16, 14, 14)
        bl.addWidget(label("APPLY SESSIONS · newest first", "Section"))
        self.list = QListWidget()
        bl.addWidget(self.list, 1)
        lay.addWidget(box, 1)
        self.undo_btn.clicked.connect(self._undo)
        self.del_btn.clicked.connect(self._forget)
        self.list.currentRowChanged.connect(lambda _: self._buttons())
        self.reload()

    def reload(self):
        self.items = jn.sessions(self.root)
        self.list.clear()
        for s in self.items:
            when = time.strftime("%d %b %Y  %H:%M", time.localtime(s.created))
            state = "UNDONE" if s.undone else "can be undone"
            it = QListWidgetItem(f"{when}   ·   {s.label}\n{s.files} files backed up · {s.renames} renames · "
                                 f"{_size(s.size)} · {state}")
            if s.undone:
                it.setForeground(Qt.gray)
            self.list.addItem(it)
        total = sum(s.size for s in self.items)
        self.sub.setText(f"Full copies of every file are kept before it is changed ({_size(total)} in "
                         f"{jn.default_root() if self.root is None else self.root}). Undo the newest session first.")
        if self.items:
            self.list.setCurrentRow(0)
        self._buttons()

    def _current(self) -> jn.Session | None:
        i = self.list.currentRow()
        return self.items[i] if 0 <= i < len(self.items) else None

    def _buttons(self):
        s = self._current()
        self.undo_btn.setEnabled(s is not None and not s.undone)
        self.del_btn.setEnabled(s is not None)

    def _undo(self):
        s = self._current()
        if s is None or s.undone:
            return
        newer = [x for x in self.items if x.created > s.created and not x.undone]
        msg = f"Put back the {s.files} files and {s.renames} renames from this session?"
        if newer:
            msg += f"\n\n{len(newer)} newer session(s) are not undone yet; undo those first if they touched the same files."
        if QMessageBox.question(self, "Undo", msg) != QMessageBox.Yes:
            return
        problems = jn.undo(s.dir)
        self.reload()
        self.undone.emit("Undone" if not problems else f"Undone with {len(problems)} problems: {problems[0]}")

    def _forget(self):
        s = self._current()
        if s is None:
            return
        if QMessageBox.question(self, "Forget backups",
                                f"Delete the {_size(s.size)} of backups for this session? It can't be undone after.") \
                != QMessageBox.Yes:
            return
        jn.delete(s.dir)
        self.reload()
