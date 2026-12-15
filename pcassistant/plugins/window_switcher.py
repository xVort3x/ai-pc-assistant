"""Switch to one of the open windows.

Typing `window` (or `windows`) lists the open windows; Enter brings the chosen
one to the front.  Nothing is launched, so this is safe to do by accident.
"""
from __future__ import annotations

import re

from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin
from ..core.text import fuzzy_score
from ..core.windows import WindowInfo, list_windows

_TRIGGER = re.compile(r"^(?:window|windows|switch|activate|focus)\b\s*(?P<q>.*)$", re.I)
_BARE = {"window", "windows", "switch", "activate", "focus"}


class WindowSwitcherPlugin(Plugin):
    """Lists the open windows so one can be focused."""

    name = "window_switcher"

    def __init__(self, lister= list_windows):
        self.lister = lister

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = (query or "").strip()
        m = _TRIGGER.match(q)
        if not m:
            return []
        needle = m.group("q").strip()
        if not needle and q.casefold() not in _BARE:
            return []

        windows = self.lister()
        if not windows:
            return [Result(title="No windows are open", subtitle="Nothing to switch to right now",
                           kind=Kind.INFO, action=ActionType.NOTHING, target="windows:none",
                           score=700.0, details={"glyph": "apps"})]

        scored: list[tuple[float, WindowInfo]] = []
        for w in windows:
            if not needle:
                score = 60.0
            else:
                s = max((x for x in (fuzzy_score(needle, w.title), fuzzy_score(needle, w.app))
                         if x is not None), default=None)
                if s is None:
                    continue
                score = s
            scored.append((score, w))
        if needle:
            scored.sort(key=lambda t: -t[0])
            scored = scored[:12]
        else:
            scored = scored[:12]

        out: list[Result] = []
        for i, (score, w) in enumerate(scored):
            subtitle = f"{w.app} · press Enter to switch to it" if w.app else "Press Enter to switch to it"
            out.append(Result(title=w.title, subtitle=subtitle, kind=Kind.APP,
                              action=ActionType.ACTIVATE_WINDOW, target=str(w.hwnd),
                              badge="Window", score=900.0 - i * 0.1,
                              details={"hwnd": w.hwnd, "app": w.app, "window_title": w.title}))
        return out
