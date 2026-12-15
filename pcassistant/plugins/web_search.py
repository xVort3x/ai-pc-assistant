from __future__ import annotations

from urllib.parse import quote_plus

from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin
from .calculator import looks_like_math


class WebSearchPlugin(Plugin):
    """Always-last fallback row: 'Search the web for ...'."""
    name = "web_search"

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = query.strip()
        if not q or looks_like_math(q):
            return []
        return [Result(title=f"Search the web for “{q}”", kind=Kind.WEB, action=ActionType.OPEN_URL,
                       target=f"https://www.google.com/search?q={quote_plus(q)}",
                       badge="Google", score=-1.0, details={"query": q})]
