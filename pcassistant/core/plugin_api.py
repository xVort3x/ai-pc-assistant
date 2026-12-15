from __future__ import annotations

from .models import Mode, Result, SearchContext


class Plugin:
    """Base class. Plugins return Results; they never launch anything and never set trust."""
    name: str = "plugin"
    modes: frozenset[Mode] = frozenset({Mode.APPS})

    def home(self, ctx: SearchContext) -> list[Result]:
        return []

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        return []

    def on_reindex(self) -> None:
        pass
