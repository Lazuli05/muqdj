"""Back / play-pause / skip buttons in the Windows taskbar thumbnail, like Spotify's.
Talks to ITaskbarList3 directly with ctypes; does nothing on other systems."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtGui import QImage, QPainter
from PySide6.QtMultimedia import QMediaPlayer

from . import theme

if sys.platform == "win32":
    _ole32 = ctypes.windll.ole32
    _user32 = ctypes.windll.user32
    _user32.RegisterWindowMessageW.restype = wintypes.UINT
    _user32.DestroyIcon.argtypes = [wintypes.HICON]
    _user32.DestroyIcon.restype = wintypes.BOOL

THB_ICON, THB_TOOLTIP, THB_FLAGS = 0x2, 0x4, 0x8
THBF_ENABLED = 0x0
THBN_CLICKED = 0x1800
WM_COMMAND = 0x0111
CLSCTX_INPROC_SERVER = 0x1
BACK, PLAY, NEXT = 1, 2, 3


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]

    def __init__(self, text: str):
        super().__init__()
        _ole32.CLSIDFromString(text, ctypes.byref(self))


class THUMBBUTTON(ctypes.Structure):
    _fields_ = [("dwMask", wintypes.DWORD), ("iId", wintypes.UINT), ("iBitmap", wintypes.UINT),
                ("hIcon", wintypes.HICON), ("szTip", wintypes.WCHAR * 260), ("dwFlags", wintypes.DWORD)]


def _icon(name: str) -> int:
    img = QImage(32, 32, QImage.Format_ARGB32_Premultiplied)
    img.fill(0)
    p = QPainter(img)
    p.drawPixmap(4, 4, theme.icon_pixmap(name, "#ffffff", 24, 1.0))
    p.end()
    return int(img.toHICON())


class ThumbBar:
    """Adds the buttons once Windows says the taskbar button exists, and keeps the play icon in sync."""

    def __init__(self, window, state):
        self.window, self.state = window, state
        self.ptr = None
        self.added = False
        self._closed = False
        self.created_msg = _user32.RegisterWindowMessageW("TaskbarButtonCreated")
        self.icons = {n: _icon(n) for n in ("prev", "play", "pause", "next")}
        if hasattr(state, "playback_state_changed"):
            state.playback_state_changed.connect(lambda *_: self._update())
        else:
            state.media.playbackStateChanged.connect(lambda *_: self._update())

    def _taskbar(self):
        if self._closed:
            return None
        if self.ptr is None:
            try:
                ptr = ctypes.c_void_p()
                hr = _ole32.CoCreateInstance(
                    ctypes.byref(GUID("{56FDF344-FD6D-11d0-958A-006097C9A090}")), None,
                    CLSCTX_INPROC_SERVER, ctypes.byref(GUID("{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}")),
                    ctypes.byref(ptr),
                )
                if hr != 0 or not ptr:
                    return None
                self.ptr = ptr
                self._call(3, ctypes.HRESULT)
            except OSError:
                if self.ptr is not None:
                    try:
                        self._call(2, wintypes.ULONG)
                    except Exception:
                        pass
                    self.ptr = None
                return None
        return self.ptr

    def _call(self, index: int, restype, *args):
        vtable = ctypes.cast(ctypes.cast(self.ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        argtypes = [ctypes.c_void_p] + [type(a) if not isinstance(a, int) else ctypes.c_void_p for a in args]
        fn = ctypes.WINFUNCTYPE(restype, *argtypes)(vtable[index])
        return fn(self.ptr, *args)

    def _buttons(self):
        playing = (self.state.is_playing() if hasattr(self.state, "is_playing")
                   else self.state.media.playbackState() == QMediaPlayer.PlayingState)
        spec = ((BACK, "prev", "Back"), (PLAY, "pause" if playing else "play", "Pause" if playing else "Play"),
                (NEXT, "next", "Skip"))
        arr = (THUMBBUTTON * 3)()
        for b, (i, ic, tip) in zip(arr, spec):
            b.dwMask = THB_ICON | THB_TOOLTIP | THB_FLAGS
            b.iId = i
            b.hIcon = self.icons.get(ic, 0)
            b.szTip = tip
            b.dwFlags = THBF_ENABLED
        return arr

    def _add(self):
        if self._closed or self._taskbar() is None:
            return
        try:
            arr = self._buttons()
            hwnd = wintypes.HWND(int(self.window.winId()))
            self.added = self._call(15, ctypes.HRESULT, hwnd, wintypes.UINT(3), ctypes.cast(arr, ctypes.POINTER(THUMBBUTTON))) == 0
        except OSError:
            self.added = False

    def _update(self):
        if self._closed or not self.added or self.ptr is None:
            return
        try:
            arr = self._buttons()
            hwnd = wintypes.HWND(int(self.window.winId()))
            self._call(16, ctypes.HRESULT, hwnd, wintypes.UINT(3), ctypes.cast(arr, ctypes.POINTER(THUMBBUTTON)))
        except OSError:
            self.added = False

    def ensure(self):
        from PySide6.QtGui import QGuiApplication

        if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
            return
        if not self._closed and not self.added:
            self._add()

    def handle(self, message) -> bool:
        """Feed every native window message here; returns True when it was one of our buttons."""
        if self._closed:
            return False
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == self.created_msg:
            self.added = False
            self._add()
            return False
        if msg.message == WM_COMMAND and (msg.wParam >> 16) & 0xFFFF == THBN_CLICKED:
            action = {BACK: self.state.back, PLAY: self.state.toggle, NEXT: self.state.next}.get(msg.wParam & 0xFFFF)
            if action:
                action()
                return True
        return False

    def close(self):
        """Release COM ITaskbarList3 interface and destroy Win32 HICON handles."""
        if self._closed:
            return
        self._closed = True
        self.added = False
        if self.ptr is not None:
            try:
                # IUnknown::Release is vtable slot 2
                self._call(2, wintypes.ULONG)
            except Exception:
                pass
            self.ptr = None
        if sys.platform == "win32":
            for hicon in self.icons.values():
                if hicon:
                    try:
                        _user32.DestroyIcon(wintypes.HICON(hicon))
                    except Exception:
                        pass
        self.icons.clear()
