"""Preview files with the real QuickLook app (Windows).

QuickLook (the "Bring macOS Quick Look to Windows" app) runs in the tray and listens on a
named pipe named ``QuickLook.App.Pipe.<user SID>``.  Any app can ask it to show a file by
writing a single line to that pipe::

    QuickLook.App.PipeMessages.Toggle|C:\\path\\to\\file.txt|

``Toggle`` opens the preview window (and closes it when the same path is sent twice),
``Switch`` moves an open preview to another file and ``Close`` hides it.

The pipe only exists while QuickLook is running, so this module can also start the app on
demand (the Store build is activated through ``shell:AppsFolder``) and wait for the pipe to
appear.  Everything here is Qt-free and fails quietly: if QuickLook is missing, the caller
simply falls back to the built-in preview.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from typing import Callable, IO

log = logging.getLogger(__name__)

PIPE_DIR = "\\\\.\\pipe\\"
PIPE_PREFIX = "QuickLook.App.Pipe."

TOGGLE = "QuickLook.App.PipeMessages.Toggle"
SWITCH = "QuickLook.App.PipeMessages.Switch"
CLOSE = "QuickLook.App.PipeMessages.Close"
FULLSCREEN = "QuickLook.App.PipeMessages.Fullscreen"

# Package application ids: the Store build first, then the original MSI/Store build.
APP_IDS: tuple[str, ...] = (
    "21090PaddyXu.QuickLook_egxr34yet59cg!Main",
    "QL-Win.QuickLook_wgqddy12gm212!App",
    "Plozone.QuickLook_2ru8p7dry0cpk!App",
)

LAUNCH_WAIT = 8.0          # seconds to wait for the pipe after starting the app
POLL = 0.15


def _pipe_dir() -> str:
    return PIPE_DIR


def pipe_names() -> list[str]:
    """Every QuickLook pipe name currently on this machine."""
    try:
        names = os.listdir(_pipe_dir())
    except OSError:
        return []
    return [n for n in names if n.startswith(PIPE_PREFIX)]


def pipe_name() -> str | None:
    """The pipe of the running QuickLook instance, if there is one."""
    names = [n for n in pipe_names() if n.startswith(PIPE_PREFIX)]
    return names[0] if names else None


def running() -> bool:
    """True when the QuickLook app is up and its pipe is waiting."""
    return pipe_name() is not None


def build_message(command: str, path: str = "", options=None) -> str:
    """The exact line QuickLook expects: ``command|path|options``."""
    extra = ",".join(options) if options else ""
    return f"{command}|{path or ''}|{extra}"


def _open_pipe(name: str) -> IO[bytes]:
    """Open the named pipe for writing (kept separate so tests can replace it)."""
    return open(_pipe_dir() + name, "wb")


def send(command: str, path: str = "", options=None, timeout: float = 1.0) -> bool:
    """Write one message to the QuickLook pipe. False if it isn't there."""
    name = pipe_name()
    if not name:
        return False
    payload = (build_message(command, path, options) + "\r\n").encode("utf-8")
    try:
        with _open_pipe(name) as pipe:
            pipe.write(payload)
            pipe.flush()
        return True
    except OSError as exc:
        log.debug("quicklook pipe write failed: %s", exc)
        return False


def local_executable() -> str | None:
    """The QuickLook.exe of an MSI/portable install, if there is one."""
    bases = []
    local = os.environ.get("LOCALAPPDATA")
    program_files = os.environ.get("ProgramFiles")
    program_files_x86 = os.environ.get("ProgramFiles(x86)")
    if local:
        bases.append(os.path.join(local, "Programs", "QuickLook"))
    if program_files:
        bases.append(os.path.join(program_files, "QuickLook"))
    if program_files_x86:
        bases.append(os.path.join(program_files_x86, "QuickLook"))
    for base in bases:
        candidate = os.path.join(base, "QuickLook.exe")
        if os.path.isfile(candidate):
            return candidate
    return None


def store_installed() -> bool:
    """True when the Microsoft Store build of QuickLook is installed for this user."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        path = (r"Software\Classes\Local Settings\Software\Microsoft\Windows"
                r"\CurrentVersion\AppModel\Repository\Packages")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            index = 0
            while True:
                try:
                    name = winreg.EnumKey(key, index)
                except OSError:
                    break
                index += 1
                if "quicklook" in name.casefold():
                    return True
    except OSError:
        log.debug("could not read the appx package list", exc_info=True)
    return False


_cache: tuple[float, bool] = (0.0, False)


def installed(max_age: float = 5.0) -> bool:
    """True when QuickLook looks installed (running, or a Store/MSI build).

    The answer is cached for a few seconds because the launcher asks on every selection.
    """
    global _cache
    now = time.monotonic()
    stamp, value = _cache
    if now - stamp < max_age:
        return value
    value = running() or local_executable() is not None or store_installed()
    _cache = (now, value)
    return value


def _start_local(exe: str) -> bool:
    try:
        subprocess.Popen([exe], close_fds=True)      # noqa: S603 - a known user-installed app
        return True
    except OSError as exc:
        log.debug("could not start %s: %s", exe, exc)
        return False


def _start_store(app_id: str) -> bool:
    if sys.platform != "win32":
        return False
    try:
        os.startfile("shell:AppsFolder\\" + app_id)   # type: ignore[attr-defined]
        return True
    except OSError as exc:
        log.debug("could not activate %s: %s", app_id, exc)
        return False


def launch() -> bool:
    """Start the QuickLook app without waiting for it to be ready."""
    if running():
        return True
    exe = local_executable()
    if exe:
        return _start_local(exe)
    for app_id in APP_IDS:
        if _start_store(app_id):
            return True
    return False


def start(timeout: float = LAUNCH_WAIT) -> bool:
    """Start QuickLook if it isn't running and wait for its pipe. True when ready."""
    if running():
        return True
    launch()
    deadline = time.monotonic() + max(0.0, timeout)
    while time.monotonic() < deadline:
        if running():
            return True
        time.sleep(POLL)
    return running()


def open_preview(path: str, timeout: float = LAUNCH_WAIT) -> bool:
    """Show ``path`` in QuickLook, starting the app first if needed."""
    if not path:
        return False
    if not running() and not start(timeout):
        return False
    return send(TOGGLE, path)


def switch_preview(path: str) -> bool:
    """Move an open QuickLook preview to another file."""
    if not path:
        return False
    return send(SWITCH, path)


def close_preview() -> bool:
    """Hide the QuickLook preview window."""
    return send(CLOSE)


def toggle_fullscreen() -> bool:
    return send(FULLSCREEN)


# ---------------------------------------------------------------- the preview window
def viewer_window() -> int:
    """The HWND of the visible QuickLook preview window (0 when it is closed)."""
    if sys.platform != "win32":
        return 0
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        found: list[int] = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def callback(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, 256)
            if "QuickLook" in cls.value:
                found.append(int(hwnd))
            return True

        user32.EnumWindows(callback, 0)
        return found[0] if found else 0
    except Exception:
        log.debug("could not look for the QuickLook window", exc_info=True)
        return 0


def viewer_open() -> bool:
    """True while the QuickLook preview window is on screen."""
    return viewer_window() != 0


def move_viewer(x: int, y: int, width: int = 0, height: int = 0) -> bool:
    """Move (and optionally resize) the preview window."""
    hwnd = viewer_window()
    if not hwnd:
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010
        flags = SWP_NOZORDER | SWP_NOACTIVATE
        if width <= 0 or height <= 0:
            user32.SetWindowPos(hwnd, 0, int(x), int(y), 0, 0, flags)
        else:
            user32.SetWindowPos(hwnd, 0, int(x), int(y), int(width), int(height), flags)
        return True
    except Exception:
        log.debug("could not move the QuickLook window", exc_info=True)
        return False


def show_in_front(cx: int, cy: int) -> bool:
    """Centre the preview window on (cx, cy) and float it above everything else.

    The launcher is an always-on-top window, so the preview needs the same treatment to be
    seen in front of it. The window is kept inside the monitor it lands on.
    """
    hwnd = viewer_window()
    if not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.SetWindowPos.restype = wintypes.BOOL
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        HWND_TOPMOST = -1
        SWP_NOSIZE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0001, 0x0010, 0x0040
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        x, y = int(cx) - width // 2, int(cy) - height // 2
        x, y = _clamp_to_monitor(user32, hwnd, x, y, width, height)
        return bool(user32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, 0, 0,
                                        SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW))
    except Exception:
        log.debug("could not raise the QuickLook window", exc_info=True)
        return False


def _clamp_to_monitor(user32, hwnd: int, x: int, y: int, width: int, height: int) -> tuple[int, int]:
    """Keep a window inside the work area of the monitor it is on."""
    try:
        from ctypes import wintypes

        class _MonitorInfo(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        monitor = user32.MonitorFromWindow(hwnd, 2)          # MONITOR_DEFAULTTONEAREST
        info = _MonitorInfo()
        info.cbSize = ctypes.sizeof(_MonitorInfo)
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return x, y
        work = info.rcWork
        x = max(work.left, min(x, work.right - width))
        y = max(work.top, min(y, work.bottom - height))
        return int(x), int(y)
    except Exception:
        return x, y


def restore_zorder() -> bool:
    """Take the preview window off the "always on top" list again."""
    hwnd = viewer_window()
    if not hwnd:
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        HWND_NOTOPMOST = -2
        SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE = 0x0002, 0x0001, 0x0010
        user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        return True
    except Exception:
        log.debug("could not restore the QuickLook window", exc_info=True)
        return False
