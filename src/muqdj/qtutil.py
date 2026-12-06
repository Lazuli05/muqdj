"""Small helpers shared by both desktop apps."""

from __future__ import annotations


def dark_title_bar(hwnd: int, caption: int = 0x00120E0D):
    """Ask Windows 10/11 for a dark title bar (no-op elsewhere or on failure)."""
    try:
        import ctypes

        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
        colour = ctypes.c_int(caption)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(colour), ctypes.sizeof(colour))
    except Exception:
        pass
