"""Runs the AI DJ worker (core/llm_dj.py) as a child process and relays its answers."""

from __future__ import annotations

import json
import os
import sys

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Signal

from ..core import llm_dj


class AiDjWorker(QObject):
    reply = Signal(dict)
    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc: QProcess | None = None
        self._buf = b""
        self._next_id = 0
        self.latest = -1
        self.ready = False

    def _python(self) -> str:
        exe = sys.executable
        quiet = os.path.join(os.path.dirname(exe), "pythonw.exe")
        return quiet if os.path.isfile(quiet) else exe

    def _ensure(self):
        if self.proc is not None and self.proc.state() != QProcess.NotRunning:
            return
        self.ready = False
        self._buf = b""
        self.proc = QProcess(self)
        self.proc.setProgram(self._python())
        self.proc.setArguments(["-m", "muqdj.core.llm_dj"])
        env = QProcessEnvironment.systemEnvironment()
        src = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        env.insert("PYTHONPATH", src + os.pathsep + env.value("PYTHONPATH", ""))
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("HF_HUB_DISABLE_PROGRESS_BARS", "1")
        env.insert("TRANSFORMERS_VERBOSITY", "error")
        self.proc.setProcessEnvironment(env)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._finished)
        self.proc.start()

    def ask(self, payload: dict) -> int:
        self._ensure()
        self._next_id += 1
        self.latest = self._next_id
        payload = dict(payload, id=self._next_id)
        self.proc.write((json.dumps(payload) + "\n").encode("utf-8"))
        if not self.ready:
            self.status.emit(f"Loading the AI model… the first run downloads {llm_dj.MODEL_SIZE}")
        return self._next_id

    def _read(self):
        self._buf += bytes(self.proc.readAllStandardOutput())
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            try:
                msg = json.loads(line.decode("utf-8", "replace"))
            except json.JSONDecodeError:
                continue
            if msg.get("status") == "ready":
                self.ready = True
                self.status.emit(f"AI model ready on {msg.get('device', 'cpu').upper()}")
            elif msg.get("status") == "loading":
                self.status.emit(f"Loading the AI model… the first run downloads {llm_dj.MODEL_SIZE}")
            elif msg.get("id") == self.latest:
                self.reply.emit(msg)

    def _finished(self, code, _status):
        if not self.ready:
            err = bytes(self.proc.readAllStandardError()).decode("utf-8", "replace").strip().splitlines()
            self.status.emit("AI DJ worker stopped" + (f": {err[-1][:120]}" if err else ""))
        self.ready = False

    def stop(self):
        if self.proc is not None and self.proc.state() != QProcess.NotRunning:
            self.proc.closeWriteChannel()
            if not self.proc.waitForFinished(1500):
                self.proc.kill()
        self.proc = None
        self.ready = False
