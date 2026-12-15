"""List the open windows and focus one of them.

Pure Win32 through ctypes: no extra dependency, and the same code path on every
Windows 10/11 build.  On other platforms the functions report "nothing to do"
instead of raising, so the launcher still starts.
"""
from __future__ import annotations

import logging
import sys
from dataclasses import dataclass

log = logging.getLogger(__name__)

# A window worth showing: it has a visible title bar, is not minimised and is
# not the shell itself (Program Manager / WorkerW are the desktop).
_SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Windows.UI.Core.CoreWindow"}
_SKIP_TITLES = {"", "Program Manager", "Windows Input Experience", "Setup", "Default IME"}


@dataclass(frozen=True)
class WindowInfo:
    """One open window."""

    hwnd: int
    title: str
    app: str                 # the program that owns the window ("chrome", "Code", ...)
    pid: int = 0

    @property
    def key(self) -> str:
        return f"window:{self.hwnd}"


def _user32():
    if sys.platform != "win32":
        return None
    import ctypes
    return ctypes.windll.user32  # type: ignore[attr-defined]


def _process_name(pid: int) -> str:
    """The image name of a process, without the .exe."""
    if not pid or sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(260)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            import os
            return os.path.splitext(os.path.basename(buf.value))[0]
    except Exception:
        log.debug("couldn't read the process name", exc_info=True)
    finally:
        kernel32.CloseHandle(handle)
    return ""


def list_windows() -> list[WindowInfo]:
    """Every visible, titled top-level window, newest focus first."""
    user32 = _user32()
    if user32 is None:
        return []
    import ctypes
    from ctypes import wintypes

    found: list[WindowInfo] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title or title in _SKIP_TITLES:
                return True
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, 256)
            if cls.value in _SKIP_CLASSES:
                return True
            # A minimised window can still be focused, but it is noise in the list.
            if user32.IsIconic(hwnd):
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found.append(WindowInfo(int(hwnd), title, _process_name(pid.value), int(pid.value)))
        except Exception:
            log.debug("window enumeration failed for a handle", exc_info=True)
        return True

    try:
        user32.EnumWindows(EnumWindowsProc(callback), 0)
    except Exception:
        log.exception("couldn't enumerate the open windows")
        return []
    return found


def focus_window(hwnd: int) -> bool:
    """Bring a window to the front and give it the keyboard focus."""
    user32 = _user32()
    if user32 is None or not hwnd:
        return False
    import ctypes
    from ctypes import wintypes

    try:
        SW_RESTORE = 9
        SW_SHOW = 5
        user32.ShowWindow(wintypes.HWND(hwnd), SW_RESTORE)
        # SetForegroundWindow only works when the caller owns the foreground, so the
        # window is attached to our thread first (this is the documented trick).
        fg = user32.GetForegroundWindow()
        cur = kernel_thread_id()
        target = user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), None)
        user32.AttachThreadInput(cur, target, True)
        user32.AttachThreadInput(cur, user32.GetWindowThreadProcessId(wintypes.HWND(fg), None) if fg else cur, True)
        user32.BringWindowToTop(wintypes.HWND(hwnd))
        user32.SetForegroundWindow(wintypes.HWND(hwnd))
        user32.SetActiveWindow(wintypes.HWND(hwnd))
        user32.SetFocus(wintypes.HWND(hwnd))
        user32.ShowWindow(wintypes.HWND(hwnd), SW_SHOW)
        if fg:
            user32.AttachThreadInput(cur, user32.GetWindowThreadProcessId(wintypes.HWND(fg), None), False)
        user32.AttachThreadInput(cur, target, False)
        return True
    except Exception:
        log.exception("couldn't focus the window %s", hwnd)
        return False


def kernel_thread_id() -> int:
    """The thread id of the calling thread."""
    import ctypes
    if sys.platform != "win32":
        return 0
    return int(ctypes.windll.kernel32.GetCurrentThreadId())  # type: ignore[attr-defined]
