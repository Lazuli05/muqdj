"""Windows taskbar progress indicator via ITaskbarList3 (clean no-op elsewhere)."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

TBPF_NOPROGRESS = 0x0
TBPF_INDETERMINATE = 0x1
TBPF_NORMAL = 0x2
TBPF_ERROR = 0x4
TBPF_PAUSED = 0x8

CLSCTX_INPROC_SERVER = 0x1


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    def __init__(self, text: str):
        super().__init__()
        ctypes.windll.ole32.CLSIDFromString(text, ctypes.byref(self))


class TaskbarProgress:
    """Drives ITaskbarList3::SetProgressValue and SetProgressState safely."""

    def __init__(self, window):
        self.window = window
        self._ptr: ctypes.c_void_p | None = None
        from PySide6.QtGui import QGuiApplication

        self._failed = sys.platform != "win32" or QGuiApplication.platformName() != "windows"

    def _ensure(self) -> bool:
        if self._failed:
            return False
        if self._ptr is not None:
            return True
        try:
            ole32 = ctypes.windll.ole32
            ptr = ctypes.c_void_p()
            clsid = _GUID("{56FDF344-FD6D-11d0-958A-006097C9A090}")
            iid = _GUID("{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}")
            hr = ole32.CoCreateInstance(
                ctypes.byref(clsid), None, CLSCTX_INPROC_SERVER, ctypes.byref(iid), ctypes.byref(ptr)
            )
            if hr != 0 or not ptr:
                self._failed = True
                return False
            self._ptr = ptr
            # ITaskbarList::HrInit is vtable index 3
            self._call(3, ctypes.HRESULT)
            return True
        except Exception:
            self._failed = True
            return False

    def _call(self, index: int, restype, *args):
        vtable = ctypes.cast(
            ctypes.cast(self._ptr, ctypes.POINTER(ctypes.c_void_p))[0],
            ctypes.POINTER(ctypes.c_void_p),
        )
        argtypes = [ctypes.c_void_p] + [type(a) for a in args]
        fn = ctypes.WINFUNCTYPE(restype, *argtypes)(vtable[index])
        return fn(self._ptr, *args)

    def _hwnd(self) -> wintypes.HWND | None:
        try:
            wid = int(self.window.winId())
            return wintypes.HWND(wid) if wid else None
        except Exception:
            return None

    def set_state(self, state: int):
        if not self._ensure():
            return
        hwnd = self._hwnd()
        if not hwnd:
            return
        try:
            # ITaskbarList3::SetProgressState is vtable index 10
            self._call(10, ctypes.HRESULT, hwnd, ctypes.c_int(state))
        except Exception:
            pass

    def set_value(self, completed: int, total: int):
        if not self._ensure():
            return
        hwnd = self._hwnd()
        if not hwnd:
            return
        try:
            # ITaskbarList3::SetProgressValue is vtable index 9
            self._call(
                9,
                ctypes.HRESULT,
                hwnd,
                ctypes.c_ulonglong(max(0, int(completed))),
                ctypes.c_ulonglong(max(1, int(total))),
            )
        except Exception:
            pass

    def clear(self):
        self.set_state(TBPF_NOPROGRESS)

    def release(self):
        if self._ptr is not None:
            try:
                self.clear()
                # IUnknown::Release is vtable index 2
                self._call(2, ctypes.c_ulong)
            except Exception:
                pass
            self._ptr = None
