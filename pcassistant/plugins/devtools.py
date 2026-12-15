"""Developer rows: `hash hello`, `uuid 3`, `epoch 1700000000`, `port 443`, `color #ff8800`, `cron ...`.

The answer is one row you can copy; nothing is sent anywhere.
"""
from __future__ import annotations

from ..core import devtools
from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin


class DevToolsPlugin(Plugin):
    name = "devtools"

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        a = devtools.answer(query)
        if a is None:
            return []
        return [Result(title=a.title, subtitle=a.detail, kind=Kind.CALC, action=ActionType.COPY_TEXT,
                       target=a.value, big_text=a.value.splitlines()[0] if a.value else "",
                       badge="Dev", score=1000.0, details={"devtools": True})]
