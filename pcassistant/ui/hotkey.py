"""Global hotkey (Windows RegisterHotKey) with rebinding. No-op elsewhere."""
from __future__ import annotations

import logging
import sys
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter

from ..core.hotkeys import HotkeyError, parse_hotkey

log = logging.getLogger(__name__)
WM_HOTKEY, MOD_NOREPEAT = 0x0312, 0x4000


class GlobalHotkey(QAbstractNativeEventFilter):
    def __init__(self, callback: Callable[[], None], spec: str = "F9", hotkey_id: int = 0xA11):
        super().__init__()
        self.callback, self.spec, self.id = callback, spec, hotkey_id
        self.registered = False

    def register(self) -> bool:
        if sys.platform != "win32":
            return False
        import ctypes
        try:
            mods, vk = parse_hotkey(self.spec)
        except HotkeyError:
            log.warning("bad hotkey %r", self.spec); return False
        self.registered = bool(ctypes.windll.user32.RegisterHotKey(None, self.id, mods | MOD_NOREPEAT, vk))
        if not self.registered:
            log.warning("could not register %s (already in use?)", self.spec)
        return self.registered

    def unregister(self) -> None:
        if self.registered and sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.UnregisterHotKey(None, self.id)
            self.registered = False

    def rebind(self, spec: str) -> bool:
        """Switch to a new combination; if it can't be taken, restore the old one."""
        old = self.spec
        self.unregister(); self.spec = spec
        if self.register() or sys.platform != "win32":
            return True
        self.spec = old; self.register()
        return False

    def nativeEventFilter(self, event_type, message):
        if sys.platform == "win32" and bytes(event_type) == b"windows_generic_MSG":
            import ctypes
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self.id:
                self.callback()
                return True, 0
        return False, 0
