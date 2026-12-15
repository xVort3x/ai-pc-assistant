"""Optional native Windows 11 acrylic backdrop (DWM). The launcher now uses a flat dark panel;
this helper is kept for compatibility and tests."""
from __future__ import annotations

import logging
import sys

log = logging.getLogger(__name__)


def enable_acrylic(hwnd: int, tint_abgr: int = 0x66201c18) -> bool:
    if sys.platform != "win32" or not hwnd:
        return False
    import ctypes
    from ctypes import wintypes
    ok = False
    try:
        dwm = ctypes.windll.dwmapi
        def attr(a: int, v: int) -> int:
            val = ctypes.c_int(v)
            return dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), a, ctypes.byref(val), ctypes.sizeof(val))
        attr(33, 2)                                   # DWMWA_WINDOW_CORNER_PREFERENCE = round
        class MARGINS(ctypes.Structure):
            _fields_ = [(n, ctypes.c_int) for n in ("l", "r", "t", "b")]
        dwm.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(MARGINS(-1, -1, -1, -1)))
        ok = attr(38, 3) == 0                         # DWMWA_SYSTEMBACKDROP_TYPE = transient (acrylic)
    except Exception:
        log.exception("DWM backdrop failed")
    if ok:
        return True
    try:                                              # Windows 10 / older 11 builds
        class ACCENT(ctypes.Structure):
            _fields_ = [("state", ctypes.c_int), ("flags", ctypes.c_int), ("color", ctypes.c_uint), ("anim", ctypes.c_int)]
        class DATA(ctypes.Structure):
            _fields_ = [("attr", ctypes.c_int), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t)]
        acc = ACCENT(4, 2, tint_abgr, 0)              # ACCENT_ENABLE_ACRYLICBLURBEHIND
        d = DATA(19, ctypes.cast(ctypes.pointer(acc), ctypes.c_void_p), ctypes.sizeof(acc))
        return bool(ctypes.windll.user32.SetWindowCompositionAttribute(wintypes.HWND(hwnd), ctypes.byref(d)))
    except Exception:
        log.exception("acrylic fallback failed")
        return False
