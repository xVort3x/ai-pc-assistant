"""Search the browser history and the bookmarks.

`history <words>` finds pages you visited; `bookmarks <words>` finds the ones
you saved.  Without a keyword the most recent pages are listed.
"""
from __future__ import annotations

import re

from ..core.browser_history import BrowserEntry, bookmarks as read_bookmarks, history as read_history
from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin

_HISTORY = re.compile(r"^\s*(?:history|browser|visited|recently visited)\b\s*(?P<q>.*)$", re.I)
_BOOKMARKS = re.compile(r"^\s*(?:bookmarks?|bookmarked|favourites|favorites)\b\s*(?P<q>.*)$", re.I)


class BrowserHistoryPlugin(Plugin):
    """Rows for pages you visited or bookmarked."""

    name = "browser_history"

    def __init__(self, history_reader=read_history, bookmarks_reader=read_bookmarks):
        self.history_reader = history_reader
        self.bookmarks_reader = bookmarks_reader

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = (query or "").strip()
        m = _BOOKMARKS.match(q)
        if m:
            return self._rows(self.bookmarks_reader(200), m.group("q").strip(), True)
        m = _HISTORY.match(q)
        if m:
            return self._rows(self.history_reader(200), m.group("q").strip(), False)
        return []

    def _rows(self, entries: list[BrowserEntry], needle: str, bookmarked: bool) -> list[Result]:
        if needle:
            terms = needle.casefold().split()
            entries = [e for e in entries
                       if all(t in f"{e.title} {e.url}".casefold() for t in terms)]
        if not entries:
            return [Result(title="Nothing matched" if needle else "No history yet",
                           subtitle="Try fewer words" if needle else "Browse a little and come back",
                           kind=Kind.INFO, action=ActionType.NOTHING, target="browser:none",
                           score=700.0, details={"glyph": "apps"})]
        out: list[Result] = []
        for i, e in enumerate(entries[:15]):
            subtitle = e.url
            if bookmarked:
                subtitle = f"Bookmark · {e.source} · {e.url}"
            elif e.source:
                subtitle = f"{e.source} · {e.url}"
            out.append(Result(title=e.title or e.url, subtitle=subtitle, kind=Kind.WEB,
                              action=ActionType.OPEN_URL, target=e.url,
                              badge="Bookmark" if bookmarked else "History",
                              score=900.0 - i * 0.1,
                              details={"url": e.url, "source": e.source, "bookmarked": bookmarked}))
        return out
