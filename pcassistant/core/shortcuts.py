"""Shortcuts: a global hotkey that opens one thing without opening the launcher.

A shortcut can point at an installed app or file (`app`), one of the launcher's own features
(`feature` — the id from :mod:`pcassistant.core.features`), a web address (`url`), or a folder
or document (`file`). Records written before kinds existed have no `kind` field and are read as
`app`, so an old settings file keeps working.

The records live in settings; :mod:`pcassistant.ui.shortcuts` owns the Windows registration.
Pure stdlib so the settings sanitiser can validate them without Qt.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from .features import get as feature_by_id
from .hotkeys import HotkeyError, normalize, parse_hotkey

MAX_SHORTCUTS = 24
KINDS = ("app", "feature", "url", "file")
KIND_LABELS = {"app": "App", "feature": "Feature", "url": "Web link", "file": "File or folder"}


@dataclass(frozen=True)
class AppShortcut:
    name: str
    target: str
    hotkey: str
    kind: str = "app"

    def to_dict(self) -> dict:
        # Older files have no `kind`; writing it only when it is not the default keeps them stable.
        out = {"name": self.name, "target": self.target, "hotkey": self.hotkey}
        if self.kind != "app":
            out["kind"] = self.kind
        return out

    @staticmethod
    def from_dict(raw) -> "AppShortcut | None":
        if not isinstance(raw, dict):
            return None
        target = str(raw.get("target", "")).strip()
        spec = str(raw.get("hotkey", "")).strip()
        if not target or not spec:
            return None
        try:
            spec = normalize(spec)
            parse_hotkey(spec)
        except HotkeyError:
            return None
        kind = str(raw.get("kind", "app")).strip().casefold()
        if kind not in KINDS:
            kind = "app"
        if kind == "feature" and feature_by_id(target) is None:
            return None                       # a feature that no longer exists: drop the row
        name = str(raw.get("name", "")).strip()
        if not name:
            if kind == "feature":
                name = feature_by_id(target).title
            else:
                name = os.path.splitext(os.path.basename(target.replace("\\", "/")))[0] or target
        return AppShortcut(name[:80], target, spec, kind)


def shortcuts_from(raw) -> list[AppShortcut]:
    """Sanitise the settings list, dropping duplicates (by hotkey) and invalid rows."""
    out: list[AppShortcut] = []
    seen: set[str] = set()
    for item in raw or []:
        shortcut = AppShortcut.from_dict(item)
        if shortcut is None:
            continue
        key = shortcut.hotkey.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(shortcut)
        if len(out) >= MAX_SHORTCUTS:
            break
    return out


def duplicate_hotkeys(raw) -> list[str]:
    """Hotkeys used more than once, for the settings dialog's validation message."""
    seen: dict[str, int] = {}
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        try:
            key = normalize(str(item.get("hotkey", ""))).casefold()
        except HotkeyError:
            continue
        seen[key] = seen.get(key, 0) + 1
    return [k for k, count in seen.items() if count > 1]
