"""Windows command rows: type `ipconfig` or `ping example.com` and run it.

The plugin only *offers* the command; the trust policy decides whether it runs straight away
(read-only diagnostics) or asks first (anything that could change the machine).
"""
from __future__ import annotations

from ..core import cmdrun
from ..core.models import ActionType, Kind, Mode, Result, SearchContext
from ..core.plugin_api import Plugin


class RunCommandPlugin(Plugin):
    name = "run_command"
    modes = frozenset({Mode.APPS})

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        hit = cmdrun.detect(query)
        if not hit:
            return []
        line, spec = hit
        if spec is not None:
            title = f"Run {spec.name}"
            subtitle = f"{spec.description} · opens in a new console window"
        else:
            title = f"Run: {line}"
            subtitle = "Runs in a new console window"
        return [Result(title=title, subtitle=subtitle, kind=Kind.COMMAND, action=ActionType.RUN_COMMAND,
                       target=line, badge="Command", score=70.0,
                       details={"glyph": "terminal", "confirm_label": "Run it"})]
