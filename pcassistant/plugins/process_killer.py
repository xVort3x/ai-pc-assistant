"""`kill chrome` -> a row that force-closes every chrome.exe (after the confirmation dialog)."""
from __future__ import annotations

import re
from typing import Callable

from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin
from ..core.processes import ProcGroup, list_processes
from ..core.text import fuzzy_score

_RE = re.compile(r"^(?P<verb>kill|killall|taskkill|end task|end|force quit|force close|quit)\b\s*(?P<name>.*)$", re.I)
_BARE_OK = {"kill", "killall", "taskkill"}          # these alone list the heaviest apps; "end" alone is just a word


class ProcessKillerPlugin(Plugin):
    name = "process_killer"

    def __init__(self, lister: Callable[[], list[ProcGroup]] = list_processes):
        self.lister = lister

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        m = _RE.match(query.strip())
        if not m:
            return []
        verb, needle = m.group("verb").lower(), m.group("name").strip()
        if not needle and verb not in _BARE_OK:
            return []
        groups = self.lister()
        if needle:
            scored = []
            for g in groups:
                s = max((x for x in (fuzzy_score(needle, g.name), fuzzy_score(needle, g.image[:-4])) if x is not None), default=None)
                if s is not None and s >= 55:
                    scored.append((s, g))
            scored.sort(key=lambda t: (-t[0], -t[1].mem_kb))
            picked = [g for _s, g in scored[:6]]
        else:
            picked = groups[:8]
        return [self._row(g, 900.0 - i) for i, g in enumerate(picked)]

    @staticmethod
    def _row(g: ProcGroup, score: float) -> Result:
        n = f"{g.count} process{'es' if g.count != 1 else ''}"
        return Result(title=f"End {g.name}", subtitle=f"{g.image} · {n} · {g.mem_label}", kind=Kind.COMMAND,
                      action=ActionType.KILL_PROCESS, target=g.image, badge="Process", score=score,
                      details={"glyph": "close", "confirm_label": "End Task", "count": g.count})
