"""Timer and reminder rows: "timer 25m", "remind me in 10 minutes to stretch"."""
from __future__ import annotations

import time

from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin
from ..core.timers import TimerService, format_seconds, parse_timer


class TimersPlugin(Plugin):
    name = "timers"

    def __init__(self, service: TimerService):
        self.service = service

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = query.strip()
        spec = parse_timer(q)
        if spec:
            when = format_seconds(spec.seconds)
            if spec.label:
                title = f"Reminder in {when}  ·  {spec.label}"
                target = spec.label
            else:
                title = f"Timer  ·  {when}"
                target = f"{when} timer"
            subtitle = "Press Enter to start the countdown"
            return [Result(
                title=title, subtitle=subtitle, kind=Kind.COMMAND, action=ActionType.TIMER,
                target=target, badge="Timer", score=880.0,
                details={"seconds": spec.seconds, "glyph": "clock"},
            )]
        if q.casefold() in ("timers", "reminders", "active timers", "my timers"):
            now = time.time()
            rows = []
            for entry in self.service.active():
                left = max(0, int(entry.due - now))
                rows.append(Result(
                    title=f"{format_seconds(left)} left", subtitle=entry.label or "Timer",
                    kind=Kind.INFO, action=ActionType.NOTHING, target=f"timer:{entry.id}",
                    badge="Timer", score=700.0 - len(rows), section="Timers",
                    details={"glyph": "clock"},
                ))
            if not rows:
                rows.append(Result(
                    title="No timers running", subtitle="Try “timer 25m” or “remind me in 10 minutes”",
                    kind=Kind.INFO, action=ActionType.NOTHING, target="timers:none",
                    badge="Timer", score=700.0,
                    details={"glyph": "clock"},
                ))
            return rows
        return []
