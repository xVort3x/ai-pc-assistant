"""`!trigger` rows: `!t` opens the terminal, `!s` opens Spotify.

A row appears while the bang-word is being typed, so the pattern is visible before Enter is
pressed; typing `!` alone lists the patterns that exist, which is how the set stays
discoverable. Resolution lives in :mod:`pcassistant.core.triggers` (pure).
"""
from __future__ import annotations

import os
from typing import Callable

from ..core import triggers
from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin

_KIND = {"feature": (Kind.FEATURE, ActionType.OPEN_FEATURE, "Feature"),
         "url": (Kind.WEB, ActionType.OPEN_URL, "Web"),
         "path": (Kind.FILE, ActionType.OPEN_PATH, "File"),
         "app": (Kind.APP, ActionType.LAUNCH, "App")}


class TriggersPlugin(Plugin):
    name = "triggers"

    def __init__(self, get_patterns: Callable[[], dict], index=None):
        self._get, self._index = get_patterns, index

    def _find_app(self):
        if self._index is None:
            return None
        try:
            return triggers.app_lookup((e.name, e.target) for e in self._index.entries())
        except Exception:                    # an index that is still scanning: fall back to the raw name
            return None

    def _row(self, target: triggers.Target, pattern: str, score: float = 30.0) -> Result:
        kind, action, badge = _KIND.get(target.kind, _KIND["app"])
        if target.kind == "path" and os.path.isdir(target.value):
            kind, badge = Kind.FOLDER, "Folder"
        return Result(title=target.name or target.value, subtitle=target.value, kind=kind,
                      action=action, target=target.value, badge=f"{pattern}  ·  {badge}",
                      score=score, details={"trigger": pattern})

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        text = query.strip()
        if not text.startswith("!"):
            return []
        table = triggers.patterns(self._get())
        if not table:
            return []
        find = self._find_app()
        target = triggers.resolve(text, table, find)
        if target is not None:
            return [self._row(target, triggers.split(text)[0], score=80.0)]
        # No such pattern (yet): show the ones that exist rather than nothing at all.
        rows = []
        for pattern, _spec in sorted(table.items()):
            found = triggers.resolve(pattern, table, find)
            if found is not None:
                rows.append(self._row(found, pattern))
        return rows
