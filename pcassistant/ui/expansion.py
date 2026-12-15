"""System-wide text expansion for snippets (Windows low-level keyboard hook).

Type ``;eml`` in any application and the trigger is replaced with the snippet value. The hook only
watches a tiny rolling buffer, ignores its own injected keystrokes, and skips our own windows, so
it never fights the launcher's in-place expansion.

Everything is best-effort: if Windows refuses the hook the app keeps working and the feature simply
stays off. The module is import-safe on other platforms.
"""
from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes

from PySide6.QtCore import QObject, QTimer

from ..core.snippets import Snippet, expand_tokens, match_suffix

log = logging.getLogger(__name__)

WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
LLKHF_INJECTED = 0x10
VK_BACK = 0x08
VK_RETURN = 0x0D
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
INPUT_KEYBOARD = 1
BUFFER_MAX = 64
ULONG_PTR = ctypes.c_size_t


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


def _key_input(vk: int = 0, scan: int = 0, flags: int = 0) -> _INPUT:
    return _INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=_KEYBDINPUT(vk, scan, flags, 0, 0)))


class ExpansionService(QObject):
    """Owns the keyboard hook and the rolling trigger buffer."""

    def __init__(self, snippets: list[Snippet] | None = None, enabled: bool = True, parent=None):
        super().__init__(parent)
        self._snippets: list[Snippet] = [s for s in (snippets or []) if s.value.strip()]
        self._enabled = bool(enabled)
        self._buffer = ""
        self._expanding = False
        self._pending: tuple[int, str] | None = None
        self._hook = None
        self._proc = None
        self._user32 = None
        self._kernel32 = None
        self._timer = QTimer(self, singleShot=True, interval=0)
        self._timer.timeout.connect(self._run_pending)
        self._install()

    # ------------------------------------------------------------------ lifecycle
    @property
    def installed(self) -> bool:
        return bool(self._hook)

    def update(self, snippets: list[Snippet], enabled: bool | None = None) -> None:
        self._snippets = [s for s in snippets if s.value.strip()]
        if enabled is not None:
            self._enabled = bool(enabled)
        if self._enabled and not self._hook:
            self._install()
        elif not self._enabled and self._hook:
            self.stop()
        if not self._snippets:
            self._buffer = ""

    def stop(self) -> None:
        if self._hook and self._user32 is not None:
            try:
                self._user32.UnhookWindowsHookEx(self._hook)
            except Exception:
                log.debug("could not unhook keyboard", exc_info=True)
        self._hook = None
        self._proc = None
        self._buffer = ""

    # ------------------------------------------------------------------ hook
    def _install(self) -> None:
        if sys.platform != "win32" or not self._enabled or not self._snippets:
            return
        try:
            self._user32 = ctypes.windll.user32
            self._kernel32 = ctypes.windll.kernel32
            u = self._user32
            u.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
            u.SetWindowsHookExW.restype = ctypes.c_void_p
            u.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
            u.CallNextHookEx.restype = ctypes.c_ssize_t
            u.ToUnicode.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_ubyte),
                                    ctypes.c_wchar_p, ctypes.c_int, wintypes.UINT]
            u.ToUnicode.restype = ctypes.c_int
            u.GetKeyboardState.argtypes = [ctypes.POINTER(ctypes.c_ubyte)]
            u.GetKeyboardState.restype = wintypes.BOOL
            u.GetForegroundWindow.restype = wintypes.HWND
            u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            u.GetWindowThreadProcessId.restype = wintypes.DWORD
            u.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
            u.SendInput.restype = wintypes.UINT
            self._kernel32.GetCurrentProcessId.restype = wintypes.DWORD
            self._kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            self._kernel32.GetModuleHandleW.restype = wintypes.HMODULE
            proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
            self._proc = proc_type(self._callback)
            self._hook = u.SetWindowsHookExW(WH_KEYBOARD_LL, ctypes.cast(self._proc, ctypes.c_void_p),
                                             self._kernel32.GetModuleHandleW(None), 0)
            if not self._hook:
                log.info("global snippet expansion unavailable (hook refused)")
        except Exception:
            log.exception("could not install the snippet keyboard hook")
            self._hook = None
            self._proc = None

    def _callback(self, n_code, w_param, l_param):
        try:
            if n_code == 0 and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN) and self._enabled:
                info = _KBDLLHOOKSTRUCT.from_address(int(l_param))
                if not (info.flags & LLKHF_INJECTED) and self._handle_key(info):
                    return 1
        except Exception:
            log.debug("snippet hook error", exc_info=True)
        try:
            return self._user32.CallNextHookEx(None, n_code, w_param, l_param)
        except Exception:
            return 0

    def _own_window_active(self) -> bool:
        try:
            hwnd = self._user32.GetForegroundWindow()
            pid = wintypes.DWORD()
            self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            return pid.value == self._kernel32.GetCurrentProcessId()
        except Exception:
            return False

    def _handle_key(self, info: _KBDLLHOOKSTRUCT) -> bool:
        if info.vkCode == VK_BACK:
            self._buffer = self._buffer[:-1]
            return False
        char = self._translate(info.vkCode, info.scanCode)
        if not char:
            if info.vkCode in (VK_RETURN, 0x1B):        # Enter/Esc ends a trigger attempt
                self._buffer = ""
            return False
        self._buffer = (self._buffer + char)[-BUFFER_MAX:]
        snippet = match_suffix(self._buffer, self._snippets)
        if snippet is None or self._own_window_active() or self._expanding:
            return False
        value = expand_tokens(snippet.value)
        if not value:
            return False
        self._buffer = ""
        self._expanding = True
        # The key that completed the trigger has not reached the app yet, so delete only the
        # characters that were already typed, then type the value.
        self._pending = (max(0, len(snippet.trigger) - 1), value)
        self._timer.start()
        return True

    def _translate(self, vk: int, scan: int) -> str:
        try:
            state = (ctypes.c_ubyte * 256)()
            self._user32.GetKeyboardState(state)
            buf = ctypes.create_unicode_buffer(8)
            count = self._user32.ToUnicode(vk, scan, state, buf, 8, 0)
            if count <= 0:
                return ""
            char = buf[0]
        except Exception:
            return ""
        if not char or ord(char) < 32:
            return ""
        return char

    # ------------------------------------------------------------------ injection
    def _run_pending(self) -> None:
        pending, self._pending = self._pending, None
        if pending is None:
            self._expanding = False
            return
        try:
            self._send_backspaces(pending[0])
            self._send_text(pending[1])
        except Exception:
            log.debug("snippet expansion failed", exc_info=True)
        finally:
            self._expanding = False

    def _send_backspaces(self, count: int) -> None:
        if count <= 0:
            return
        events = (_INPUT * (count * 2))()
        for i in range(count):
            events[i * 2] = _key_input(vk=VK_BACK)
            events[i * 2 + 1] = _key_input(vk=VK_BACK, flags=KEYEVENTF_KEYUP)
        self._user32.SendInput(len(events), events, ctypes.sizeof(_INPUT))

    def _send_text(self, text: str) -> None:
        if not text:
            return
        events: list[_INPUT] = []
        for char in text:
            if char == "\n":
                events.append(_key_input(vk=VK_RETURN))
                events.append(_key_input(vk=VK_RETURN, flags=KEYEVENTF_KEYUP))
            elif char == "\t":
                events.append(_key_input(vk=0x09))
                events.append(_key_input(vk=0x09, flags=KEYEVENTF_KEYUP))
            else:
                events.append(_key_input(scan=ord(char), flags=KEYEVENTF_UNICODE))
                events.append(_key_input(scan=ord(char), flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
        if not events:
            return
        array = (_INPUT * len(events))(*events)
        self._user32.SendInput(len(events), array, ctypes.sizeof(_INPUT))
