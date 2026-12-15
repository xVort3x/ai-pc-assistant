"""`!trigger` patterns: `!t` opens the terminal, `!s` opens Spotify.

A pattern is a short bang-word the user defines in Settings. Its target is resolved in this
order, and the first thing that fits wins:

1. one of the launcher's own features ("clipboard", "translator");
2. a URL, with `{}` standing in for anything typed after the bang-word;
3. a path that is absolute or already exists;
4. an installed app, looked up **by the name Windows shows** — which is why `!s -> spotify`
   works without anyone typing a path.

Pure: the app lookup is injected, so the rules are testable without Windows or Qt.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Callable, Iterable

from .features import get as feature_by_id
from .text import fuzzy_score

_URL = re.compile(r"^(?:https?|mailto|tel):", re.I)


@dataclass(frozen=True)
class Target:
    kind: str          # "app" | "feature" | "url" | "path"
    value: str
    name: str = ""


def normalise(raw: str) -> str:
    """'t' and '!T' both become '!t': one spelling for the settings file and the matcher."""
    p = (raw or "").strip()
    if not p:
        return ""
    if p.startswith("!"):
        return p.casefold() if p.strip("!") else ""   # a lone "!" is not a pattern
    return ("!" + p).casefold()


def split(text: str) -> tuple[str, str]:
    """'!t chrome' -> ('!t', 'chrome')."""
    parts = (text or "").strip().split(None, 1)
    if not parts:
        return "", ""
    return normalise(parts[0]), (parts[1].strip() if len(parts) > 1 else "")


def patterns(raw) -> dict[str, dict]:
    """The stored dict, keyed by normalised pattern, with blank targets dropped."""
    out: dict[str, dict] = {}
    if not isinstance(raw, dict):
        return out
    for key, spec in raw.items():
        pat = normalise(key)
        if not pat or not isinstance(spec, dict):
            continue
        target = str(spec.get("target", "")).strip()
        if target:
            out[pat] = {"target": target, "name": str(spec.get("name", "")).strip()}
    return out


def app_lookup(entries: Iterable[tuple[str, str]]) -> Callable[[str], str | None]:
    """Name -> launch target, the way Windows shows an app ('Spotify') rather than its path."""
    table: dict[str, str] = {}
    for name, target in entries:
        label = (name or "").strip().casefold()
        if not label or not target:
            continue
        table.setdefault(label, target)
        stem = os.path.splitext(os.path.basename((target or "").replace("/", "\\")))[0].casefold()
        if stem:
            table.setdefault(stem, target)

    def find(name: str) -> str | None:
        q = (name or "").strip().casefold()
        if not q:
            return None
        if q in table:
            return table[q]
        for label, target in table.items():
            if label.startswith(q):
                return target
        best, best_score = None, 0.0
        for label, target in table.items():
            s = fuzzy_score(q, label)
            if s is not None and s > best_score:
                best, best_score = target, s
        return best if best_score >= 78 else None

    return find


def resolve(text: str, raw_patterns, find_app: Callable[[str], str | None] | None = None) -> Target | None:
    """The target behind a typed `!pattern`, or None when the text is not a defined pattern."""
    token, arg = split(text)
    if not token:
        return None
    spec = patterns(raw_patterns).get(token)
    if spec is None:
        return None
    name, target = spec["name"], spec["target"]
    if "{}" in target:
        target = target.replace("{}", arg)
    if _URL.match(target):
        return Target("url", target, name)
    expanded = os.path.expanduser(target)
    if os.path.isabs(expanded) or (os.sep in expanded and os.path.exists(expanded)):
        return Target("path", expanded, name)
    feat = feature_by_id(target.casefold())
    if feat is not None:
        return Target("feature", feat.id, name or feat.title)
    found = find_app(target) if find_app is not None else None
    return Target("app", found or target, name or target)


def defaults() -> dict:
    """The two patterns the operator asked for by name, live until they are edited in Settings."""
    return {"!t": {"target": "terminal", "name": "Terminal"},
            "!s": {"target": "spotify", "name": "Spotify"}}
