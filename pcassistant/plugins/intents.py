"""Intent rows: natural language -> Windows settings, system command, or live info."""
from __future__ import annotations

from ..core.intents import intents_for
from ..core.models import Result, SearchContext
from ..core.plugin_api import Plugin


class IntentsPlugin(Plugin):
    name = "intents"

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = query.strip()
        if len(q) < 3:
            return []
        return intents_for(q)
