"""`/sh <request>` — plain English becomes a command line.

The command is written by Gemini and shown before it runs; running it always
goes through the confirmation dialog.
"""
from __future__ import annotations

import re

from ..core.gemini import GeminiClient
from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin
from ..core.shell_ai import SHELL_PROMPT, plan_from_text

_PREFIX = re.compile(r"^/(sh|shell|cmd|run)\s+(?P<q>.+)$", re.I)


class ShellAIPlugin(Plugin):
    """Turns a request into a PowerShell command line."""

    name = "shell_ai"

    def __init__(self, client_factory):
        self.client_factory = client_factory

    @staticmethod
    def request_of(query: str) -> str:
        """The request inside a `/sh ...` query, or "" when this isn't one."""
        m = _PREFIX.match((query or "").strip())
        return m.group("q").strip() if m else ""

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        request = self.request_of(query)
        if not request:
            return []
        client = self.client_factory()
        if client is None:
            return [Result(title="Ask Gemini is not set up", subtitle="Add an API key in Settings to write commands",
                           kind=Kind.INFO, action=ActionType.NOTHING, target="shell:none",
                           score=700.0, details={"glyph": "terminal"})]
        try:
            answer = client.generate(SHELL_PROMPT + "\n\n" + request, "ask")
        except Exception as e:
            return [Result(title="Couldn't write the command", subtitle=str(e)[:140],
                           kind=Kind.INFO, action=ActionType.NOTHING, target="shell:error",
                           score=700.0, details={"glyph": "terminal"})]
        plan = plan_from_text(answer)
        if not plan.ok:
            return [Result(title="No command was written", subtitle=plan.explanation,
                           kind=Kind.INFO, action=ActionType.NOTHING, target="shell:none",
                           score=700.0, details={"glyph": "terminal"})]
        return [Result(title=plan.command, subtitle="PowerShell · press Enter to review and run it",
                       kind=Kind.COMMAND, action=ActionType.RUN_SHELL, target=plan.command,
                       badge="Shell", score=900.0,
                       details={"glyph": "terminal", "confirm_label": "Run Command",
                                "request": request})]
