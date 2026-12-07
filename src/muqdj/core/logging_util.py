"""Structured rotating file logging and crash diagnostics for MuQ DJ apps.

Frozen GUI executables on Windows run with ``console=False``, where
``sys.stdout`` and ``sys.stderr`` are ``None``. Calling :func:`setup_logging`
early prevents third-party libraries from crashing on ``None.write()`` and
captures unhandled exceptions to rotating log files under the user's app-data
directory.
"""

from __future__ import annotations

import faulthandler
import io
import logging
import os
import sys
import threading
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

_INSTALLED = False
_FAULT_FILE = None


class _NullStream(io.TextIOBase):
    """Sink stream for frozen console=False apps where stdout/stderr is None."""

    def write(self, s: str) -> int:
        return len(s) if s else 0

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


def ensure_stdio() -> None:
    """Guarantee ``sys.stdout`` and ``sys.stderr`` are writable streams."""
    if sys.stdout is None:
        sys.stdout = _NullStream()
    if sys.stderr is None:
        sys.stderr = _NullStream()


def app_data_dir() -> Path:
    """Per-user writable data directory for logs, caches, and backups."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        root = Path(base) / "muqdj"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support" / "muqdj"
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        root = Path(base) / "muqdj"
    root.mkdir(parents=True, exist_ok=True)
    return root


def log_dir() -> Path:
    d = app_data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def setup_logging(
    app_name: str,
    level: int = logging.INFO,
    on_crash: Callable[[type[BaseException], BaseException, object, Path], None] | None = None,
) -> Path:
    """Configure rotating file logs and global exception hooks.

    Returns the active log file path.
    """
    global _INSTALLED, _FAULT_FILE
    ensure_stdio()
    log_path = log_dir() / f"{app_name}.log"

    root_logger = logging.getLogger("muqdj")
    root_logger.setLevel(level)
    if not any(isinstance(h, RotatingFileHandler) and Path(getattr(h, "baseFilename", "")) == log_path
               for h in root_logger.handlers):
        try:
            handler = RotatingFileHandler(
                log_path,
                maxBytes=5 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
            handler.setFormatter(logging.Formatter(
                "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            ))
            root_logger.addHandler(handler)
        except OSError:
            pass

    if not _INSTALLED:
        _INSTALLED = True
        try:
            fault_path = log_dir() / f"{app_name}-fault.log"
            _FAULT_FILE = open(fault_path, "a", encoding="utf-8", errors="replace")
            faulthandler.enable(file=_FAULT_FILE, all_threads=True)
        except Exception:
            pass

    orig_excepthook = sys.excepthook

    def _handle_exception(exc_type, exc_val, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            orig_excepthook(exc_type, exc_val, exc_tb)
            return
        text = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
        logging.getLogger(f"muqdj.{app_name}").critical("Unhandled exception:\n%s", text)
        if on_crash is not None:
            try:
                on_crash(exc_type, exc_val, exc_tb, log_path)
            except Exception:
                pass
        orig_excepthook(exc_type, exc_val, exc_tb)

    sys.excepthook = _handle_exception

    def _handle_thread_exception(args: threading.ExceptHookArgs):
        if args.exc_type is SystemExit:
            return
        text = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
        tname = getattr(args.thread, "name", "worker")
        logging.getLogger(f"muqdj.{app_name}").error("Unhandled exception in thread %s:\n%s", tname, text)

    threading.excepthook = _handle_thread_exception
    return log_path
