"""Clients for voidtools Everything.

Everything is the preferred file-search backend.  It is talked to directly through its
WM_COPYDATA IPC interface, so it works with a normal Everything install (no `es.exe`
download).  The old command-line client is kept as a fallback for unusual installs, and
callers still fall back to the built-in index/scanner when Everything isn't running.
"""
from __future__ import annotations

import csv
import ctypes
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Callable

from .nl_query import FileQuery

log = logging.getLogger(__name__)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_ABS = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")


class EverythingError(RuntimeError):
    pass


class EverythingNotRunning(EverythingError):
    pass


@dataclass(frozen=True)
class Hit:
    path: str
    is_dir: bool = False
    size: int = 0
    mtime: float = 0.0


def find_es(configured: str = "") -> str | None:
    """Locate es.exe: configured path, PATH, Everything's install folders, or <project>/tools."""
    cands: list[str] = [configured] if configured else []
    which = shutil.which("es.exe") or shutil.which("es")
    if which:
        cands.append(which)
    for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            cands += [os.path.join(base, "Everything", "es.exe"), os.path.join(base, "Everything 1.5a", "es.exe"),
                      os.path.join(base, "Programs", "Everything", "es.exe")]
    cands.append(str(Path(__file__).resolve().parents[2] / "tools" / "es.exe"))
    return next((c for c in cands if c and os.path.isfile(c)), None)


def _rng_tokens(fq: FileQuery) -> list[str]:
    """Half-open day range using comparisons (unambiguous about whether the last day is included)."""
    a, b = fq.date_from, fq.date_to + timedelta(days=1)          # type: ignore[operator]
    def both(f: str) -> str:
        return f"{f}:>={a:%Y-%m-%d} {f}:<{b:%Y-%m-%d}"
    if fq.date_field == "dm":
        return both("dm").split()
    if fq.date_field == "dc":
        return both("dc").split()
    return [f"<{both('dm')}|{both('dc')}>"]                      # either created or modified in range


def everything_args(fq: FileQuery, root: str | None, limit: int, export_path: str, *, sort: bool = True,
                    instance: str = "") -> list[str]:
    a = ["-n", str(limit), "-name", "-path-column", "-utf8-bom", "-export-csv", export_path]
    if instance:
        a += ["-instance", instance]
    if sort and (fq.has_date or fq.recent_first):
        a += ["-sort", "date-modified-descending"]
    if root:
        a.append(root.rstrip("\\/") + "\\")
    if fq.folders_only:
        a.append("folder:")
    if fq.files_only:
        a.append("file:")
    if fq.exts:
        a.append("ext:" + ";".join(fq.exts))
    if fq.has_date:
        a += _rng_tokens(fq)
    if fq.min_size is not None:
        a.append(f"size:>={fq.min_size}")
    if fq.max_size is not None:
        a.append(f"size:<={fq.max_size}")
    for t in fq.terms:
        t = t.replace('"', "").lstrip("-").strip()
        if t:
            a.append(f'"{t}"' if " " in t else t)
    return a


def parse_csv(text: str) -> list[str]:
    paths: list[str] = []
    for i, row in enumerate(csv.reader(text.splitlines())):
        if not row:
            continue
        if i == 0 and row[0].strip().lower() in ("name", "filename", "file name") and (len(row) < 2 or row[1].strip().lower() == "path"):
            continue                                              # header row
        if _ABS.match(row[0]) or len(row) == 1:
            paths.append(row[0])
        else:
            paths.append(os.path.join(row[1], row[0]) if row[1] else row[0])
    return paths


class EverythingClient:
    label = "Everything (es.exe)"

    def __init__(self, es_path: str, instance: str = "", run: Callable = subprocess.run, timeout: float = 8.0):
        self.es_path, self.instance, self._run, self.timeout = es_path, instance, run, timeout

    def _exec(self, args: list[str]) -> list[str]:
        fd, tmp = tempfile.mkstemp(suffix=".csv", prefix="pca_es_")
        os.close(fd)
        try:
            argv = [self.es_path] + [tmp if x == "@OUT" else x for x in args]
            cp = self._run(argv, capture_output=True, timeout=self.timeout, creationflags=NO_WINDOW)
            if cp.returncode == 8:
                raise EverythingNotRunning("Everything isn't running. Start Everything and try again.")
            if cp.returncode != 0:
                raise EverythingError(f"es.exe exited with code {cp.returncode}")
            raw = Path(tmp).read_bytes()
            return parse_csv(raw.decode("utf-8-sig", errors="replace"))
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def search(self, fq: FileQuery, root: str | None, limit: int = 150) -> list[Hit]:
        args = everything_args(fq, root, limit, "@OUT", instance=self.instance)
        try:
            paths = self._exec(args)
        except EverythingNotRunning:
            raise
        except EverythingError:
            if "-sort" not in args:
                raise
            paths = self._exec(everything_args(fq, root, limit, "@OUT", sort=False, instance=self.instance))
        hits = []
        for p in paths:
            try:
                st = os.stat(p)
            except OSError:
                continue
            hits.append(Hit(p, os.path.isdir(p), st.st_size, st.st_mtime))
        return hits

    def ping(self) -> str:
        """'' when healthy, otherwise a user-readable reason."""
        fq = FileQuery(terms=["a"])
        try:
            self._exec(everything_args(fq, None, 1, "@OUT", instance=self.instance))
            return ""
        except EverythingNotRunning as e:
            return str(e)
        except Exception as e:
            return f"Everything check failed: {e}"


# =================================================================== IPC
# Everything's native IPC (IPC2 / WM_COPYDATA).  This is the backend that makes
# Everything useful out of the box: no es.exe, no console windows, and one round
# trip instead of two processes per keystroke.
_IPC_QUERY2W = 18
_WM_COPYDATA = 0x004A
_WNDCLASS = "EVERYTHING_TASKBAR_NOTIFICATION"
_REPLY_CLASS = "PCAssistant_EverythingReply"
_IPC_FOLDER = 0x01
_REQ_NAME, _REQ_PATH, _REQ_SIZE, _REQ_MTIME = 0x1, 0x2, 0x10, 0x40
_SORT_NAME_ASC, _SORT_MTIME_DESC = 1, 14
_FILETIME_EPOCH = 11_644_473_600.0
_IPC_LOCK = threading.Lock()
_IPC_API_LOCK = threading.Lock()     # the window class may only be registered once, ever
_IPC_API = None
_IPC_CALLBACK = None                 # keeps the WndProc alive for as long as the class exists
_IPC_REPLY: dict[str, object] = {"data": None, "seen": False}


def _init_ipc_api():
    """Set up (once) the ctypes signatures needed for IPC.

    Kept lazy so importing this module stays cheap, and so non-Windows machines can
    still use the built-in index/scanner without touching Win32 at all.  The setup is
    guarded by a lock: the launcher searches from several threads at once, and two
    threads registering the same window class at the same time crashes Windows.
    """
    global _IPC_API, _IPC_CALLBACK
    if _IPC_API is not None:
        return _IPC_API
    with _IPC_API_LOCK:
        if _IPC_API is not None:
            return _IPC_API
        if sys.platform != "win32":
            raise EverythingNotRunning("Everything IPC is only available on Windows")
        from ctypes import wintypes as wt

        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        wndproc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT,
                                          ctypes.c_size_t, ctypes.c_ssize_t)

        class COPYDATASTRUCT(ctypes.Structure):
            _fields_ = [("dwData", ctypes.c_size_t), ("cbData", wt.DWORD),
                        ("lpData", ctypes.c_void_p)]

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", wndproc_type),
                        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                        ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
                        ("hbrBackground", wt.HANDLE), ("lpszMenuName", wt.LPCWSTR),
                        ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON)]

        class MSG(ctypes.Structure):
            _fields_ = [("hwnd", wt.HWND), ("message", wt.UINT), ("wParam", wt.WPARAM),
                        ("lParam", wt.LPARAM), ("time", wt.DWORD), ("pt", wt.POINT)]

        def wnd_proc(hwnd, msg, wparam, lparam):
            if msg == _WM_COPYDATA:
                cds = ctypes.cast(lparam, ctypes.POINTER(COPYDATASTRUCT)).contents
                if cds.cbData and cds.lpData:
                    _IPC_REPLY["data"] = ctypes.string_at(cds.lpData, cds.cbData)
                else:
                    _IPC_REPLY["data"] = b""
                _IPC_REPLY["seen"] = True
                return 1
            return int(def_proc(hwnd, msg, wparam, lparam))

        def_proc = user32.DefWindowProcW
        def_proc.argtypes = [ctypes.c_void_p, wt.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        def_proc.restype = ctypes.c_ssize_t

        callback = wndproc_type(wnd_proc)
        hinstance = kernel32.GetModuleHandleW(None)
        wcex = WNDCLASSEXW()
        wcex.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wcex.lpfnWndProc = callback
        wcex.hInstance = hinstance
        wcex.lpszClassName = _REPLY_CLASS
        if not user32.RegisterClassExW(ctypes.byref(wcex)):
            err = ctypes.get_last_error() or kernel32.GetLastError()
            if err not in (0, 1410):                       # 1410 = class already exists
                raise EverythingError(f"couldn't register the Everything reply window ({err})")

        user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
        user32.FindWindowW.restype = wt.HWND
        user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, ctypes.c_size_t, ctypes.c_size_t]
        user32.SendMessageW.restype = ctypes.c_ssize_t
        user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                           wt.HWND, wt.HANDLE, wt.HINSTANCE, wt.LPVOID]
        user32.CreateWindowExW.restype = wt.HWND
        user32.DestroyWindow.argtypes = [wt.HWND]
        user32.DestroyWindow.restype = wt.BOOL
        user32.PeekMessageW.argtypes = [ctypes.POINTER(MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
        user32.PeekMessageW.restype = wt.BOOL
        user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
        user32.TranslateMessage.restype = wt.BOOL
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
        user32.DispatchMessageW.restype = ctypes.c_ssize_t
        _IPC_CALLBACK = callback                     # never let the WndProc be collected
        _IPC_API = {"user32": user32, "kernel32": kernel32, "cds": COPYDATASTRUCT,
                    "msg": MSG, "callback": callback, "hinstance": hinstance}
        return _IPC_API


def _find_window(instance: str = ""):
    api = _init_ipc_api()
    user32 = api["user32"]
    classes = ([f"{_WNDCLASS}_({instance})"] if instance else []) + [_WNDCLASS]
    for name in classes:
        hwnd = user32.FindWindowW(name, None)
        if hwnd:
            return hwnd
    raise EverythingNotRunning("Everything isn't running. Start Everything and try again.")


def _read_wstring(data: bytes, pos: int) -> tuple[str, int]:
    if pos + 4 > len(data):
        return "", len(data)
    length = struct.unpack_from("<I", data, pos)[0]
    pos += 4
    if length > (len(data) - pos) // 2:
        return "", len(data)
    text = data[pos:pos + length * 2].decode("utf-16-le", errors="replace")
    return text, pos + (length + 1) * 2          # length excludes the null terminator


def _filetime_to_epoch(value: int) -> float:
    if not value or value == 0xFFFFFFFFFFFFFFFF:
        return 0.0
    return max(0.0, value / 10_000_000.0 - _FILETIME_EPOCH)


def parse_ipc_reply(data: bytes) -> list[Hit]:
    """Turn an EVERYTHING_IPC_LIST2 packet into hits.

    The packet starts with five DWORDs, followed by one 8-byte ITEM2 per result.
    Each item's data block contains the requested fields in request-flag order.
    """
    if len(data) < 20:
        return []
    _total, count, _offset, flags, _sort = struct.unpack_from("<IIIII", data, 0)
    pos, hits = 20, []
    for _ in range(min(count, 100_000)):
        if pos + 8 > len(data):
            break
        item_flags, data_offset = struct.unpack_from("<II", data, pos)
        pos += 8
        if not data_offset or data_offset >= len(data):
            continue
        p = data_offset
        name = path = ""
        size, mtime = 0, 0.0
        if flags & _REQ_NAME:
            name, p = _read_wstring(data, p)
        if flags & _REQ_PATH:
            path, p = _read_wstring(data, p)
        if flags & _REQ_SIZE:
            if p + 8 > len(data):
                continue
            size = struct.unpack_from("<Q", data, p)[0]
            p += 8
        if flags & _REQ_MTIME:
            if p + 8 > len(data):
                continue
            mtime = _filetime_to_epoch(struct.unpack_from("<Q", data, p)[0])
            p += 8
        full = os.path.join(path, name) if path else name
        if full:
            hits.append(Hit(full, bool(item_flags & _IPC_FOLDER), int(size), mtime))
    return hits


def everything_query_text(fq: FileQuery, root: str | None) -> str:
    """Build the search string Everything understands (the IPC twin of `everything_args`)."""
    parts: list[str] = []
    if root:
        token = root.rstrip("\\/") + "\\"
        parts.append(f'"{token}"' if any(c.isspace() for c in token) else token)
    if fq.folders_only:
        parts.append("folder:")
    elif fq.files_only:
        parts.append("file:")
    if fq.exts:
        parts.append("ext:" + ";".join(fq.exts))
    if fq.has_date:
        parts.extend(_rng_tokens(fq))
    if fq.min_size is not None:
        parts.append(f"size:>={fq.min_size}")
    if fq.max_size is not None:
        parts.append(f"size:<={fq.max_size}")
    for term in fq.terms:
        term = term.replace('"', "").lstrip("-").strip()
        if term:
            parts.append(f'"{term}"' if any(c.isspace() for c in term) else term)
    return " ".join(parts)


def _ipc_query(search: str, limit: int, instance: str = "", timeout: float = 2.5,
               *, sort: int = _SORT_NAME_ASC) -> list[Hit]:
    """Send one IPC2 query and parse its reply.  Serialized: Everything allows one query per window."""
    with _IPC_LOCK:
        api = _init_ipc_api()
        user32, kernel32 = api["user32"], api["kernel32"]
        everything = _find_window(instance)
        reply_hwnd = user32.CreateWindowExW(
            0, _REPLY_CLASS, None, 0, 0, 0, 0, 0, ctypes.c_void_p(-3), None,
            api["hinstance"], None)
        if not reply_hwnd:
            raise EverythingError("couldn't create the Everything reply window")
        _IPC_REPLY["data"], _IPC_REPLY["seen"] = None, False
        try:
            request = _REQ_NAME | _REQ_PATH | _REQ_SIZE | _REQ_MTIME
            header = struct.pack("<IIIIIII", int(reply_hwnd) & 0xFFFFFFFF, 0x504341,
                                 0, 0, max(1, min(limit, 100_000)), request, sort)
            buf = ctypes.create_string_buffer(header + search.encode("utf-16-le") + b"\x00\x00")
            cds = api["cds"]()
            cds.dwData = _IPC_QUERY2W
            cds.cbData = len(header) + len(search.encode("utf-16-le")) + 2
            cds.lpData = ctypes.cast(buf, ctypes.c_void_p)
            if not user32.SendMessageW(everything, _WM_COPYDATA, int(reply_hwnd),
                                        ctypes.addressof(cds)):
                raise EverythingNotRunning("Everything rejected the query (is it running?)")
            deadline = time.monotonic() + timeout
            msg = api["msg"]()
            while not _IPC_REPLY["seen"]:
                if time.monotonic() >= deadline:
                    raise EverythingError("Everything didn't answer in time")
                if user32.PeekMessageW(ctypes.byref(msg), reply_hwnd, 0, 0, 1):
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
                else:
                    time.sleep(0.001)
        finally:
            user32.DestroyWindow(reply_hwnd)
        data = _IPC_REPLY["data"] or b""
        return parse_ipc_reply(data)


class EverythingIPCClient:
    """Everything through its native WM_COPYDATA interface (no es.exe)."""

    label = "Everything"

    def __init__(self, instance: str = "", timeout: float = 2.5):
        self.instance, self.timeout = instance, timeout

    def available(self) -> bool:
        try:
            _find_window(self.instance)
            return True
        except Exception:
            return False

    def search(self, fq: FileQuery, root: str | None, limit: int = 150) -> list[Hit]:
        sort = _SORT_MTIME_DESC if (fq.recent_first or fq.has_date) else _SORT_NAME_ASC
        return _ipc_query(everything_query_text(fq, root), limit, self.instance,
                          self.timeout, sort=sort)

    def ping(self) -> str:
        try:
            _ipc_query("a", 1, self.instance, min(self.timeout, 1.5))
            return ""
        except EverythingNotRunning as e:
            return str(e)
        except Exception as e:
            return f"Everything check failed: {e}"
