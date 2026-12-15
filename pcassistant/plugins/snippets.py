"""Snippet rows: type ``;eml`` (or any trigger) and press Enter to copy its value.

The launcher also expands a trigger in-place when you press Space or Tab. This plugin makes the
same snippets discoverable while you type, with the real expanded value as the row title.
"""
from __future__ import annotations

from typing import Callable

from ..core.models import ActionType, Kind, Mode, Result, SearchContext
from ..core.snippets import Snippet, expand_tokens, matches_query, snippets_from
from ..core.plugin_api import Plugin


class SnippetsPlugin(Plugin):
    name = "snippets"
    modes = frozenset({Mode.APPS, Mode.FILES})

    def __init__(self, get_snippets: Callable[[], list[Snippet]] | None = None, raw=None):
        if get_snippets is not None:
            self._get = get_snippets
        else:
            fixed = snippets_from(raw)
            self._get = lambda: fixed

    def snippets(self) -> list[Snippet]:
        try:
            return self._get()
        except Exception:
            return []

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        if not query.strip().startswith(";"):
            return []
        out: list[Result] = []
        for index, snippet in enumerate(matches_query(query, self.snippets())):
            value = expand_tokens(snippet.value)
            label = snippet.label or "Snippet"
            if not value.strip():
                out.append(Result(
                    title=f"Set a value for {snippet.trigger} in Settings",
                    subtitle=label,
                    kind=Kind.AI, action=ActionType.OPEN_SETTINGS, target="snippets",
                    badge="Snippet", score=980.0 - index * 0.01,
                    details={"snippet": snippet.trigger},
                ))
                continue
            first = next((line.strip() for line in value.splitlines() if line.strip()), value)
            lines = [line for line in value.splitlines() if line.strip()]
            bits = [label, snippet.trigger, "Copies to clipboard"]
            if len(lines) > 1:
                bits.append(f"{len(lines)} lines")
            out.append(Result(
                title=first[:160],
                subtitle="  ·  ".join(bits),
                kind=Kind.CLIPBOARD, action=ActionType.COPY_TEXT, target=value,
                badge="Snippet", score=980.0 - index * 0.01,
                details={"snippet": snippet.trigger},
            ))
        return out

    def home(self, ctx: SearchContext) -> list[Result]:
        return []
