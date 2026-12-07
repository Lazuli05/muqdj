"""Small Qt helpers shared by all three desktop apps."""

from __future__ import annotations

import logging
import sys
import traceback
from pathlib import Path

log = logging.getLogger("muqdj.qtutil")


def dark_title_bar(hwnd: int, caption: int = 0x00120E0D, enabled: bool = True):
    """Ask Windows 10/11 for a dark or custom-tinted title bar (no-op elsewhere or on failure)."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.platformName() != "windows":
            return
        import ctypes
        from ctypes import wintypes

        dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
        dwm.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwm.restype = ctypes.c_long

        value = ctypes.c_int(1 if enabled else 0)
        hr = dwm(wintypes.HWND(hwnd), 20, ctypes.byref(value), ctypes.sizeof(value))
        if hr != 0:
            # Windows 10 < 20H1 fallback attribute id.
            dwm(wintypes.HWND(hwnd), 19, ctypes.byref(value), ctypes.sizeof(value))
        colour = ctypes.c_int(caption)
        dwm(wintypes.HWND(hwnd), 35, ctypes.byref(colour), ctypes.sizeof(colour))
    except Exception:
        pass


def app_icon(variant: str = "player"):
    """Build a crisp multi-resolution chrome-and-aqua QIcon with no image files."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import (
        QColor,
        QConicalGradient,
        QIcon,
        QLinearGradient,
        QPainter,
        QPainterPath,
        QPen,
        QPixmap,
        QRadialGradient,
    )

    accents = {
        "player": ("#72edff", "#1789c2", "#c8a4ff"),
        "encoder": ("#6cf2ff", "#1a84b8", "#5ef2b6"),
        "tagger": ("#80e8ff", "#2a7cc0", "#ffd178"),
    }
    hi_c, lo_c, rim_c = accents.get(variant, accents["player"])
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        s = float(size)
        pad = s * 0.06
        r = QRectF(pad, pad, s - 2 * pad, s - 2 * pad)
        rad = s * 0.24

        # Metallic chrome outer bevel
        bevel = QLinearGradient(r.topLeft(), r.bottomRight())
        bevel.setColorAt(0.0, QColor("#eef6fc"))
        bevel.setColorAt(0.32, QColor("#9cb0c2"))
        bevel.setColorAt(0.55, QColor("#384452"))
        bevel.setColorAt(0.82, QColor("#8ea5b8"))
        bevel.setColorAt(1.0, QColor("#c6dae8"))
        p.setPen(Qt.NoPen)
        p.setBrush(bevel)
        p.drawRoundedRect(r, rad, rad)

        # Deep smoked-glass face
        inner = r.adjusted(s * 0.06, s * 0.06, -s * 0.06, -s * 0.06)
        face = QLinearGradient(inner.topLeft(), inner.bottomLeft())
        face.setColorAt(0.0, QColor("#18212c"))
        face.setColorAt(0.5, QColor("#0d131a"))
        face.setColorAt(1.0, QColor("#080c12"))
        p.setBrush(face)
        p.drawRoundedRect(inner, rad * 0.78, rad * 0.78)

        # Iridescent aqua disc in center
        cx, cy = s / 2.0, s / 2.0
        disc_r = s * 0.30
        disc_rect = QRectF(cx - disc_r, cy - disc_r, disc_r * 2, disc_r * 2)
        cg = QConicalGradient(QPointF(cx, cy), 40)
        cg.setColorAt(0.0, QColor(hi_c))
        cg.setColorAt(0.35, QColor(lo_c))
        cg.setColorAt(0.68, QColor(rim_c))
        cg.setColorAt(1.0, QColor(hi_c))
        p.setBrush(cg)
        p.setPen(QPen(QColor(255, 255, 255, 165), max(1.0, s * 0.025)))
        p.drawEllipse(disc_rect)

        # Recessed spindle / waveform core
        core_r = s * 0.11
        rg = QRadialGradient(cx - core_r * 0.25, cy - core_r * 0.25, core_r * 1.4)
        rg.setColorAt(0.0, QColor("#1c2b38"))
        rg.setColorAt(1.0, QColor("#070b10"))
        p.setBrush(rg)
        p.setPen(QPen(QColor("#a8f2ff"), max(0.9, s * 0.022)))
        p.drawEllipse(QPointF(cx, cy), core_r, core_r)

        # Top glass specular sweep
        clip = QPainterPath()
        clip.addRoundedRect(inner, rad * 0.78, rad * 0.78)
        p.setClipPath(clip)
        gloss = QLinearGradient(inner.topLeft(), QPointF(inner.left(), inner.top() + inner.height() * 0.52))
        gloss.setColorAt(0.0, QColor(255, 255, 255, 88))
        gloss.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(gloss)
        p.drawEllipse(QRectF(inner.left() - inner.width() * 0.18, inner.top() - inner.height() * 0.25,
                             inner.width() * 1.36, inner.height() * 0.72))

        p.end()
        icon.addPixmap(pm)
    return icon


def show_crash_dialog(exc_type, exc_val, exc_tb, log_path: Path):
    """Display a clean non-blocking crash report dialog if a Qt app is alive."""
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        app = QApplication.instance()
        if app is None:
            return
        details = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
        box = QMessageBox()
        box.setIcon(QMessageBox.Critical)
        box.setWindowTitle("MuQ DJ — Unexpected Error")
        box.setText(f"{exc_type.__name__}: {exc_val}")
        box.setInformativeText(f"Diagnostic details were saved to:\n{log_path}")
        box.setDetailedText(details)
        box.exec()
    except Exception:
        log.exception("Failed to show crash dialog")


def install_app_runtime(app_name: str):
    """Initialize logging, stdio safety, and Qt crash handling for a GUI app."""
    from .core.logging_util import setup_logging

    return setup_logging(app_name, on_crash=show_crash_dialog)
