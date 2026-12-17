"""The three Level 1 plugins: app_launcher, recent_apps, pinned_apps."""
from __future__ import annotations

import re
from dataclasses import replace

from ..core.app_classify import visible
from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin
from ..core.state import StateStore
from ..core.text import fuzzy_score
from .app_index import AppIndex


class AppLauncherPlugin(Plugin):
    name = "app_launcher"

    def __init__(self, index: AppIndex, state: StateStore):
        self.index, self.state = index, state

    def _result(self, e, score: float = 0.0, section: str = "") -> Result:
        return Result(title=e.name, kind=Kind.APP, action=ActionType.LAUNCH, target=e.target,
                      badge=e.badge, details=dict(e.details), score=score, section=section)

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        out = []
        m = re.match(r"^(?:open|launch|start|run)\s+(.+)$", query.strip(), re.I)   # "open chrome" finds Chrome
        query = m.group(1) if m else query
        for e in self.index.entries():
            if not visible((e.details or {}).get("class"), query, e.name):
                continue
            s = fuzzy_score(query, e.name)
            if s is None:
                continue
            r = self._result(e, s)
            uses, _ = self.state.uses(r.id)
            score = s + min(uses, 20) * 0.5 + (5 if self.state.is_pinned(r.id) else 0)
            out.append(replace(r, score=score) if score != s else r)
        out.sort(key=lambda r: (-r.score, r.title.casefold()))
        return out[:10]

    def home(self, ctx: SearchContext) -> list[Result]:
        scored = []
        for e in self.index.entries():
            r = self._result(e, section="Suggestions")
            scored.append((-self.state.uses(r.id)[0], e.name.casefold(), r))
        scored.sort(key=lambda t: t[:2])
        return [r for *_k, r in scored[:12]]

    def on_reindex(self) -> None:
        self.index.refresh_async()


class RecentAppsPlugin(Plugin):
    name = "recent_apps"

    def __init__(self, state: StateStore):
        self.state = state

    def home(self, ctx: SearchContext) -> list[Result]:
        return [replace(r, section="Recent") for r in self.state.recents()]


class PinnedAppsPlugin(Plugin):
    name = "pinned_apps"

    def __init__(self, state: StateStore):
        self.state = state

    def home(self, ctx: SearchContext) -> list[Result]:
        return [replace(r, section="Pinned") for r in self.state.pins()]
