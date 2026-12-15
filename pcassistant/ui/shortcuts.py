"""Register a handful of global hotkeys, one per user shortcut.

Each shortcut is a normal :class:`GlobalHotkey`; they are installed on the Qt application so the
native event filter sees every ``WM_HOTKEY``. The launcher hotkey itself lives in :mod:`app`.

The manager does not know what a shortcut points at: it hands the whole record to the dispatcher
the application gives it, which opens an app, a launcher feature or a web address.
"""
from __future__ import annotations

import logging
from typing import Callable

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from ..core.shortcuts import AppShortcut
from .hotkey import GlobalHotkey

log = logging.getLogger(__name__)
BASE_ID = 0xB00


class ShortcutManager(QObject):
    failed = Signal(str, str)          # shortcut name, hotkey

    def __init__(self, dispatch: Callable[[AppShortcut], object], parent=None):
        super().__init__(parent)
        self._dispatch = dispatch
        self._hotkeys: list[GlobalHotkey] = []

    def sync(self, shortcuts: list[AppShortcut]) -> None:
        self.stop()
        app = QApplication.instance()
        if app is None:
            return
        for index, shortcut in enumerate(shortcuts):
            hk = GlobalHotkey(lambda sc=shortcut: self._fire(sc),
                              shortcut.hotkey, hotkey_id=BASE_ID + index)
            app.installNativeEventFilter(hk)
            if hk.register():
                self._hotkeys.append(hk)
            else:
                app.removeNativeEventFilter(hk)
                self.failed.emit(shortcut.name, shortcut.hotkey)

    def _fire(self, shortcut: AppShortcut) -> None:
        try:
            self._dispatch(shortcut)
        except Exception:
            log.exception("shortcut dispatch failed: %s -> %s", shortcut.name, shortcut.target)

    def stop(self) -> None:
        app = QApplication.instance()
        for hk in self._hotkeys:
            hk.unregister()
            if app is not None:
                try:
                    app.removeNativeEventFilter(hk)
                except Exception:
                    pass
        self._hotkeys.clear()

    @property
    def active(self) -> int:
        return len(self._hotkeys)
