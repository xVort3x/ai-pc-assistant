"""Timers and reminders: pure parsing + a small thread-backed service.

    timer 25m
    timer 1h30m
    remind me in 10 minutes to stretch
    remind me at 15:30 to call Alex
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

MAX_SECONDS = 24 * 3600

_TIMER = re.compile(r"^(?:timer|countdown|remind(?:er)?(?:\s+me)?)\b(?P<rest>.*)$", re.I | re.S)
_DURATION = re.compile(r"(?P<n>\d+)\s*(?P<unit>hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)(?![a-z])",
                       re.I)
_AT = re.compile(r"^\s*at\s+(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>am|pm)?\b(?P<rest>.*)$", re.I | re.S)
_IN = re.compile(r"^\s*in\s+(?P<rest>.*)$", re.I | re.S)
_TO = re.compile(r"(?:^|\s)to\s+(?P<label>.+)$", re.I | re.S)

_UNIT = {"h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
         "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
         "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1}


@dataclass(frozen=True)
class TimerSpec:
    seconds: int
    label: str = ""


def format_seconds(seconds: int) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def parse_timer(query: str, now: datetime | None = None) -> TimerSpec | None:
    m = _TIMER.match(query.strip())
    if not m:
        return None
    rest = m.group("rest").strip()
    if not rest:
        return None
    now = now or datetime.now()

    at = _AT.match(rest)
    if at:
        hour, minute = int(at.group("h")), int(at.group("m") or 0)
        ap = (at.group("ap") or "").lower()
        if ap == "pm" and hour < 12:
            hour += 12
        elif ap == "am" and hour == 12:
            hour = 0
        if not (0 <= hour <= 23) or not (0 <= minute <= 59):
            return None
        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        seconds = int((target - now).total_seconds())
        label = _label(at.group("rest"))
        if 0 < seconds <= MAX_SECONDS:
            return TimerSpec(seconds, label)
        return None
    inner = _IN.match(rest)
    if inner:
        rest = inner.group("rest")
    label = _label(rest)
    rest = _TO.sub("", rest)
    total = 0
    found = False
    for dm in _DURATION.finditer(rest):
        found = True
        total += int(dm.group("n")) * _UNIT[dm.group("unit").lower()]
    if not found or total <= 0 or total > MAX_SECONDS:
        return None
    return TimerSpec(total, label)


def _label(rest: str) -> str:
    m = _TO.search(rest)
    return m.group("label").strip() if m else ""


@dataclass
class TimerEntry:
    id: int
    due: float                    # unix time
    seconds: int
    label: str


class TimerService:
    """Thread-backed timers. `on_fire(label)` is called from the timer thread, so a UI
    callback must marshal back to its own event loop."""

    def __init__(self, on_fire=None, timer_factory=threading.Timer, clock=time.time):
        self.on_fire = on_fire
        self._factory = timer_factory
        self._clock = clock
        self._lock = threading.RLock()
        self._next = 1
        self._timers: dict[int, tuple[TimerEntry, object]] = {}

    def add(self, seconds: int, label: str = "") -> TimerEntry:
        seconds = max(0, int(seconds))
        with self._lock:
            entry = TimerEntry(self._next, self._clock() + seconds, seconds, label)
            self._next += 1
            timer = self._factory(seconds, self._fire, args=(entry.id,))
            timer.daemon = True
            self._timers[entry.id] = (entry, timer)
        timer.start()
        return entry

    def _fire(self, timer_id: int) -> None:
        with self._lock:
            item = self._timers.pop(timer_id, None)
        if item is None:
            return
        entry = item[0]
        cb = self.on_fire
        if cb:
            try:
                cb(entry.label)
            except Exception:
                pass

    def cancel(self, timer_id: int) -> bool:
        with self._lock:
            item = self._timers.pop(timer_id, None)
        if item is None:
            return False
        try:
            item[1].cancel()
        except Exception:
            pass
        return True

    def cancel_all(self) -> None:
        with self._lock:
            items = list(self._timers.values())
            self._timers.clear()
        for _entry, timer in items:
            try:
                timer.cancel()
            except Exception:
                pass

    def active(self) -> list[TimerEntry]:
        with self._lock:
            return sorted((e for e, _t in self._timers.values()), key=lambda e: e.due)
