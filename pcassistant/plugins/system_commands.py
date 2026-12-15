from __future__ import annotations

from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin
from ..core.syscmd import COMMANDS
from ..core.text import fuzzy_score


class SystemCommandsPlugin(Plugin):
    """Lock, sleep, restart, shut down, sign out, empty recycle bin, toggle dark mode.

    The plugin only *lists* commands; the trust policy decides which need confirmation.
    """
    name = "system_commands"

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = query.strip()
        if len(q) < 2:
            return []
        out = []
        for spec in COMMANDS.values():
            scores = [fuzzy_score(q, n) for n in (spec.title, *spec.keywords)]
            best = max((s for s in scores if s is not None), default=None)
            if best is None or best < 55:                 # prefix / word / substring / initials only
                continue
            out.append(Result(title=spec.title, subtitle=spec.description, kind=Kind.COMMAND,
                              action=ActionType.SYSTEM_COMMAND, target=spec.id, badge="System",
                              score=best * 0.9, details={"glyph": spec.glyph, "confirm_label": spec.confirm_label}))
        return out
