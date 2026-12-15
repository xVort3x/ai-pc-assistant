"""Text-expansion snippets: type ``;eml`` and get your e-mail address.

Snippets are tiny trigger -> value pairs stored with the other settings. The launcher expands
them in its search box, and :mod:`pcassistant.ui.expansion` can expand them in any app on Windows.

Pure stdlib, so the matching rules stay unit-testable without Qt.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path

MAX_TRIGGER = 24
MAX_VALUE = 4000

_EMAIL_RE = re.compile(r"(?im)^\s*email\s*=\s*(\S+@\S+?)\s*$")


@dataclass(frozen=True)
class Snippet:
    trigger: str
    value: str
    label: str = ""

    def to_dict(self) -> dict:
        return {"trigger": self.trigger, "value": self.value, "label": self.label}

    @staticmethod
    def from_dict(raw: dict) -> "Snippet | None":
        if not isinstance(raw, dict):
            return None
        trigger = normalize_trigger(str(raw.get("trigger", "")))
        value = str(raw.get("value", ""))[:MAX_VALUE]
        label = str(raw.get("label", ""))[:80]
        return Snippet(trigger, value, label) if trigger else None


def normalize_trigger(text: str) -> str:
    """A trigger is one short token; spaces would make it impossible to type."""
    value = re.sub(r"\s+", "", str(text or ""))[:MAX_TRIGGER]
    return value


@lru_cache(maxsize=1)
def detected_email() -> str:
    """Best-effort local guess: environment first, then git's user.email."""
    for name in ("GIT_AUTHOR_EMAIL", "EMAIL"):
        value = os.environ.get(name, "").strip()
        if "@" in value:
            return value
    for candidate in (Path.home() / ".gitconfig", Path.home() / ".config" / "git" / "config"):
        try:
            match = _EMAIL_RE.search(candidate.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if match:
            return match.group(1).strip()
    return ""


def default_snippets() -> list[Snippet]:
    """The starter set. ``;eml`` is filled from git when we can find an address."""
    return [
        Snippet(";eml", detected_email(), "My e-mail"),
        Snippet(";sig", "Best regards,", "Sign-off"),
        Snippet(";date", "{date}", "Today's date"),
        Snippet(";time", "{time}", "Current time"),
        Snippet(";dash", "—", "Em dash"),
    ]


def default_snippet_dicts() -> list[dict]:
    return [s.to_dict() for s in default_snippets()]


def snippets_from(raw) -> list[Snippet]:
    """Sanitise the settings list, keeping order and dropping duplicate triggers."""
    out: list[Snippet] = []
    seen: set[str] = set()
    for item in raw or []:
        snippet = Snippet.from_dict(item) if isinstance(item, dict) else None
        if snippet is None or snippet.trigger.casefold() in seen:
            continue
        seen.add(snippet.trigger.casefold())
        out.append(snippet)
    return out


def expand_tokens(value: str, now: datetime | None = None) -> str:
    """Replace the tiny dynamic tokens (``{date}``, ``{time}``) at expansion time."""
    if not value:
        return ""
    moment = now or datetime.now()
    return (value.replace("{date}", moment.strftime("%d/%m/%Y"))
                 .replace("{time}", moment.strftime("%H:%M"))
                 .replace("{datetime}", moment.strftime("%d/%m/%Y %H:%M")))


def find_exact(text: str, snippets: list[Snippet]) -> Snippet | None:
    """The snippet whose trigger is exactly ``text`` (case-insensitive)."""
    key = text.casefold()
    return next((s for s in snippets if s.trigger.casefold() == key), None)


def match_suffix(buffer: str, snippets: list[Snippet]) -> Snippet | None:
    """Longest snippet trigger that ends the typed ``buffer`` (for global expansion)."""
    low = buffer.casefold()
    best: Snippet | None = None
    for snippet in snippets:
        trigger = snippet.trigger.casefold()
        if trigger and low.endswith(trigger) and (best is None or len(trigger) > len(best.trigger)):
            best = snippet
    return best


def matches_query(query: str, snippets: list[Snippet]) -> list[Snippet]:
    """Snippets shown while typing: exact trigger first, then prefix matches."""
    q = query.strip().casefold()
    if not q.startswith(";"):
        return []
    exact = [s for s in snippets if s.trigger.casefold() == q]
    starts = [s for s in snippets if s.trigger.casefold().startswith(q) and s not in exact]
    contains = [s for s in snippets if q in s.trigger.casefold() and s not in exact and s not in starts]
    return exact + starts + contains
