"""Extract Windows icons straight from files, DLLs and .ico resources.

A Start Menu shortcut often points at an icon that lives somewhere else: ``%windir%\\explorer.exe,0``
for File Explorer or ``%windir%\\system32\\imageres.dll,-27`` for Control Panel.  When the
shortcut's *target* is missing (an app that was uninstalled, a shell link) the icon is usually
still there, so the launcher reads it with the same API the shell uses.

``ExtractIconEx`` lives in shell32.dll (not user32) and understands the negative indexes that
mean "resource id inside this DLL".
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
from ctypes import wintypes

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage

log = logging.getLogger(__name__)

_ICON_SIZE = 32
#: One high-enough resolution is extracted per file; every smaller request is scaled from it.
#: Windows normally hands out 32 px icons, so going much beyond this only invents pixels.
WARM_SIZE = 64


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [("bmiHeader", _BitmapInfoHeader), ("bmiColors", wintypes.DWORD * 3)]


class _IconInfo(ctypes.Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP)]


def parse_icon_location(location: str) -> tuple[str, int]:
    """``"C:\\path\\file.ico,-3"`` -> ("C:\\path\\file.ico", -3).

    A trailing comma only counts as an index when what follows it is a number, so paths that
    contain a comma (``C:\\Apps\\Foo, Inc\\bar.exe``) stay intact.
    """
    raw = (location or "").strip().strip('"')
    path, sep, index = raw.rpartition(",")
    if not sep or not index.strip().lstrip("-").isdigit():
        return os.path.expandvars(raw.strip().strip('"')), 0
    path = os.path.expandvars(path.strip().strip('"'))
    try:
        number = int(index.strip())
    except (TypeError, ValueError):
        number = 0
    return path, number


def _hicon_to_image(hicon) -> QImage | None:
    """Turn a Win32 HICON into a QImage (the 1-bit mask becomes real transparency)."""
    if not hicon:
        return None
    try:
        user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
        user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(_IconInfo)]
        user32.GetIconInfo.restype = wintypes.BOOL
        user32.GetDC.argtypes = [wintypes.HWND]
        user32.GetDC.restype = wintypes.HDC
        user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                    ctypes.c_void_p, ctypes.POINTER(_BitmapInfo), wintypes.UINT]
        gdi32.GetDIBits.restype = ctypes.c_int
        info = _IconInfo()
        if not user32.GetIconInfo(hicon, ctypes.byref(info)):
            return None
        width = user32.GetSystemMetrics(11)     # SM_CXICON
        height = user32.GetSystemMetrics(12)    # SM_CYICON
        if width <= 0 or height <= 0:
            return None
        hdc = user32.GetDC(None)
        bmi = _BitmapInfo()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BitmapInfoHeader)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height        # negative: top-down rows
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0        # BI_RGB
        buffer = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(hdc, info.hbmColor, 0, height, buffer, ctypes.byref(bmi), 0)
        user32.ReleaseDC(None, hdc)
        raw = bytes(buffer)
        image = QImage(raw, width, height, width * 4, QImage.Format.Format_ARGB32).copy()

        # Old icons carry their transparency in a 1-bit mask instead of an alpha channel.
        if min(raw[3::4]) == 255:
            mask_bmi = _BitmapInfo()
            mask_bmi.bmiHeader.biSize = ctypes.sizeof(_BitmapInfoHeader)
            mask_bmi.bmiHeader.biWidth = width
            mask_bmi.bmiHeader.biHeight = height
            mask_bmi.bmiHeader.biPlanes = 1
            mask_bmi.bmiHeader.biBitCount = 1
            mask_bmi.bmiHeader.biCompression = 0
            stride = ((width + 31) // 32) * 4
            mask = ctypes.create_string_buffer(stride * height)
            hdc = user32.GetDC(None)
            gdi32.GetDIBits(hdc, info.hbmMask, 0, height, mask, ctypes.byref(mask_bmi), 0)
            user32.ReleaseDC(None, hdc)
            alpha = QImage(mask, width, height, stride, QImage.Format.Format_MonoLSB).copy()
            alpha = alpha.convertToFormat(QImage.Format.Format_Grayscale8)
            alpha.invert()                      # a set bit means "transparent"
            image.setAlphaChannel(alpha)
        return image
    except Exception:
        log.debug("could not convert the icon bitmap", exc_info=True)
        return None


def extract_shell(path: str, size: int = _ICON_SIZE) -> QImage | None:
    """The shell's icon for a path that is not a real file (e.g. ``shell:AppsFolder\\App!Id``).

    Store apps keep their logo in the shell rather than on disk, and this is the only way in.
    """
    if sys.platform != "win32" or not path:
        return None
    if path.lower().startswith("shell:"):
        return _extract_shell_item(path, size)
    try:
        shell32, user32 = ctypes.windll.shell32, ctypes.windll.user32

        class _ShellFileInfo(ctypes.Structure):
            _fields_ = [("hIcon", wintypes.HICON), ("iIcon", ctypes.c_int), ("dwAttributes", wintypes.DWORD),
                        ("szDisplayName", wintypes.WCHAR * 260), ("szTypeName", wintypes.WCHAR * 80)]

        shell32.SHGetFileInfoW.argtypes = [ctypes.c_wchar_p, wintypes.DWORD, ctypes.POINTER(_ShellFileInfo),
                                           wintypes.UINT, wintypes.UINT]
        shell32.SHGetFileInfoW.restype = ctypes.c_void_p
        SHGFI_ICON, SHGFI_LARGEICON, SHGFI_USEFILEATTRIBUTES = 0x100, 0x0, 0x10
        info = _ShellFileInfo()
        shell32.SHGetFileInfoW(path, 0, ctypes.byref(info), ctypes.sizeof(info),
                               SHGFI_ICON | SHGFI_LARGEICON | SHGFI_USEFILEATTRIBUTES)
        if not info.hIcon:
            return None
        try:
            image = _hicon_to_image(info.hIcon)
        finally:
            user32.DestroyIcon(info.hIcon)
        if image is None or image.isNull():
            return None
        if image.size().width() != size:
            image = image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        return image
    except Exception:
        log.debug("could not get the shell icon for %r", path, exc_info=True)
        return None


# (normalised path, resource index, pixel size) -> image
_cache: dict[tuple[str, int, int], QImage] = {}
_lock = threading.Lock()

# ``shell:AppsFolder\...`` item (lower-cased) -> its icon; None remembers a read that failed
_shell_cache: dict[str, QImage | None] = {}
_shell_api: tuple | None = None
_SHGFI_PIDL, _SHGFI_ICON, _SHGFI_LARGEICON = 0x8, 0x100, 0x0


class _ShellInfo(ctypes.Structure):
    _fields_ = [("hIcon", wintypes.HICON), ("iIcon", ctypes.c_int), ("dwAttributes", wintypes.DWORD),
                ("szDisplayName", wintypes.WCHAR * 260), ("szTypeName", wintypes.WCHAR * 80)]


def _shell_functions() -> tuple:
    """shell32 and ole32 with their own argument types, so other callers of those DLLs are unaffected."""
    global _shell_api
    if _shell_api is None:
        shell32, ole32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
        shell32.SHParseDisplayName.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                               wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
        shell32.SHParseDisplayName.restype = ctypes.c_long
        shell32.SHGetFileInfoW.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_ShellInfo),
                                           wintypes.UINT, wintypes.UINT]
        shell32.SHGetFileInfoW.restype = ctypes.c_void_p
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ole32.CoTaskMemFree.restype = None
        _shell_api = (shell32, ole32)
    return _shell_api


def _extract_shell_item(path: str, size: int) -> QImage | None:
    """The icon of a shell item such as ``shell:AppsFolder\\<AppUserModelID>``.

    SHGetFileInfo only reaches into the shell namespace when it is given a parsed item id
    list: handing it the text with USEFILEATTRIBUTES just returns the generic page icon.
    COM has to be initialised on the calling thread (see :func:`com_initialize`).
    """
    try:
        shell32, ole32 = _shell_functions()
        pidl = ctypes.c_void_p()
        attributes = wintypes.ULONG(0)
        if shell32.SHParseDisplayName(path, None, ctypes.byref(pidl), 0, ctypes.byref(attributes)) != 0 \
                or not pidl.value:
            return None
        info = _ShellInfo()
        try:
            shell32.SHGetFileInfoW(pidl.value, 0, ctypes.byref(info), ctypes.sizeof(info),
                                   _SHGFI_PIDL | _SHGFI_ICON | _SHGFI_LARGEICON)
        finally:
            ole32.CoTaskMemFree(pidl.value)
        if not info.hIcon:
            return None
        try:
            image = _hicon_to_image(info.hIcon)
        finally:
            ctypes.windll.user32.DestroyIcon(wintypes.HICON(info.hIcon))
        if image is None or image.isNull():
            return None
        if image.size().width() != size:
            image = image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        return image
    except Exception:
        log.debug("could not read the shell icon of %r", path, exc_info=True)
        return None


def com_initialize() -> bool:
    """Set COM up on the calling worker thread (the shell's icon calls need it).

    True means :func:`com_uninitialize` must be called when the thread is finished.
    """
    if sys.platform != "win32":
        return False
    try:
        return ctypes.windll.ole32.CoInitializeEx(None, 0x2) >= 0       # COINIT_APARTMENTTHREADED
    except Exception:
        return False


def com_uninitialize() -> None:
    try:
        ctypes.windll.ole32.CoUninitialize()
    except Exception:
        pass


def shell_cached(path: str, size: int = _ICON_SIZE) -> QImage | None:
    """The already-read icon of a shell item, scaled to ``size`` (None if it is not read yet).

    Like :func:`cached` this never touches the shell, so painting can call it freely.
    """
    with _lock:
        image = _shell_cache.get((path or "").casefold())
    if image is None or image.isNull():
        return None
    if image.width() != size or image.height() != size:
        image = image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    return image


def extract_shell_cached(path: str) -> QImage | None:
    """Read a shell item's icon once (call it from a worker thread) and remember it, failure included."""
    key = (path or "").casefold()
    with _lock:
        if key in _shell_cache:
            return _shell_cache[key]
    image = extract_shell(path, _ICON_SIZE)
    with _lock:
        _shell_cache[key] = image
    return image


def _cache_key(location: str) -> tuple[str, int] | None:
    """A stable key for an icon location, or None when it does not name a file at all.

    Shortcut metadata sometimes contains ``",0"`` (meaning "use the target's icon") or an
    empty string.  Treating those as real paths used to stop the worker from ever reaching
    the icon that was actually available.
    """
    path, index = parse_icon_location(location)
    if not path:
        return None
    try:
        path = os.path.normcase(os.path.abspath(path))
    except (OSError, ValueError):
        return None
    return path, index


def is_usable(location: str) -> bool:
    """True when ``location`` names an icon file that exists on disk."""
    key = _cache_key(location)
    return bool(key and os.path.exists(key[0]))


def clear_cache() -> None:
    """Forget every extracted icon (used by tests and by a full reindex)."""
    with _lock:
        _cache.clear()
        _shell_cache.clear()


def cached(location: str, size: int = _ICON_SIZE) -> QImage | None:
    """The already-extracted icon for ``location``, scaled to ``size`` (None if unread).

    Icons are warmed once at :data:`WARM_SIZE`; the result list, details pane and Quick Look
    all ask for different sizes.  Reusing a cached resolution instead of requiring an exact
    ``(location, size)`` match is what lets those rows show the real artwork.

    This never touches the disk, so it is safe to call while painting: a missing icon simply
    means the row shows its letter tile until the background worker catches up.
    """
    key = _cache_key(location)
    if key is None:
        return None
    path, index = key
    size = int(size)
    with _lock:
        exact = _cache.get((path, index, size))
        if exact is not None:
            return exact
        available = [(s, image) for (p, i, s), image in _cache.items()
                     if p == path and i == index and not image.isNull()]
    if not available:
        return None
    larger = [(s, image) for s, image in available if s >= size]
    _, image = min(larger, key=lambda pair: pair[0]) if larger else max(available, key=lambda pair: pair[0])
    if image.width() != size or image.height() != size:
        image = image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    with _lock:
        _cache[(path, index, size)] = image
    return image


def extract(location: str, size: int = _ICON_SIZE) -> QImage | None:
    """The icon at ``location`` ("path,index") as a QImage, or None.

    The result is cached, so the (fairly slow) Windows extraction happens once per file.  It is
    safe to call from a worker thread: only QImages are touched, never QPixmaps.
    """
    if sys.platform != "win32" or not location:
        return None
    key = _cache_key(location)
    if key is None:
        return None
    path, index = key
    if not os.path.exists(path):
        return None
    with _lock:
        hit = _cache.get((path, index, int(size)))
    if hit is not None:
        return hit
    reuse = cached(location, size)
    if reuse is not None:
        return reuse
    image = _extract_now(path, index, size)
    if image is not None:
        with _lock:
            _cache[(path, index, int(size))] = image
    return image


def _extract_now(path: str, index: int, size: int) -> QImage | None:
    try:
        shell32, user32 = ctypes.windll.shell32, ctypes.windll.user32
        shell32.ExtractIconExW.argtypes = [ctypes.c_wchar_p, ctypes.c_int,
                                           ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.HICON),
                                           wintypes.UINT]
        shell32.ExtractIconExW.restype = ctypes.c_int
        large = wintypes.HICON()
        count = shell32.ExtractIconExW(path, index, ctypes.byref(large), None, 1)
        if not count or not large:
            # A resource id ExtractIconEx does not know: ask for the first icon instead.
            count = shell32.ExtractIconExW(path, 0, ctypes.byref(large), None, 1)
        if not count or not large:
            return None
        try:
            image = _hicon_to_image(large)
        finally:
            user32.DestroyIcon(large)
        if image is None or image.isNull():
            return None
        if image.size().width() != size:
            image = image.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        return image
    except Exception:
        log.debug("could not extract the icon at %r", path, exc_info=True)
        return None
