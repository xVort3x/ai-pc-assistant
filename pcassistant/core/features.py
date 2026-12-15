"""The launcher's own features, listed once so they can be found, opened and bound to a key.

Before this, `/t` and a couple of hidden keys were the only ways into the launcher's own
surfaces: typing "translator" returned nothing, so most of what the app can do was invisible.
Every feature now carries a title, the words people actually type for it, and how to open it;
the search rows, the settings window and the shortcut system all read this same list.

Pure (no Qt) so the matching rules are testable.
"""
from __future__ import annotations

from dataclasses import dataclass

from .text import fuzzy_score

MIN_QUERY = 2          # one letter matches everything; two is the first useful search
MAX_ROWS = 4


@dataclass(frozen=True)
class Feature:
    id: str
    title: str
    subtitle: str
    keywords: tuple[str, ...] = ()
    glyph: str = "sparkle"
    # ("panel", id) | ("query", search prefix) | ("settings", page id)
    open: tuple[str, str] = ("query", "")


FEATURES: tuple[Feature, ...] = (
    Feature("calculator", "Calculator", "A keypad, algebra and sums written in words",
            ("calc", "math", "maths", "arithmetic", "sum", "percentage"), "calculator",
            ("panel", "calculator")),
    Feature("translator", "Translator", "Translate with Google Translate, side by side",
            ("translate", "translation", "language", "google translate"), "translate",
            ("panel", "translator")),
    Feature("clipboard", "Clipboard history", "Everything you copied, searchable and pinnable",
            ("clip", "paste", "copy history", "clipboard manager"), "clipboard",
            ("panel", "clipboard")),
    Feature("notes", "Notes", "Your encrypted scratchpad and its notes",
            ("note", "memo", "scratchpad"), "doc", ("panel", "notes")),
    Feature("quick_note", "Quick note", "A floating note you can type in straight away",
            ("scratch", "quick note", "floating note"), "snippet", ("panel", "quick_note")),
    Feature("timers", "Timers & reminders", "Count down, or remind yourself in ten minutes",
            ("timer", "reminder", "remind", "countdown"), "clock", ("query", "timer ")),
    Feature("windows", "Window switcher", "Jump to any open window by name",
            ("window", "switch", "focus"), "apps", ("query", "window ")),
    Feature("projects", "Projects", "Open a repository or code folder in your editor",
            ("project", "repo", "workspace", "vscode"), "folder", ("query", "project ")),
    Feature("settings", "Settings", "Every switch in one window",
            ("preferences", "options", "config"), "gear", ("settings", "general")),
    Feature("appearance", "Appearance", "Theme, motion, sounds and density",
            ("theme", "dark mode", "light mode", "colors", "colours"), "sparkle",
            ("settings", "appearance")),
    Feature("search_settings", "Search & index", "What gets indexed and which backend answers",
            ("index", "everything", "file search"), "search", ("settings", "search")),
    Feature("triggers", "Triggers & shortcuts", "!t for the terminal, and keys for everything else",
            ("trigger", "bang", "hotkey", "shortcut"), "command", ("settings", "triggers")),
    Feature("snippets", "Snippets", "Type a trigger, get the text",
            ("snippet", "text expander", "expand"), "snippet", ("settings", "triggers")),
    Feature("ai_settings", "AI settings", "The Gemini key, model and what is sent",
            ("gemini", "api key", "model"), "bolt", ("settings", "ai")),
    Feature("privacy", "Privacy", "What stays on this PC, and what is encrypted",
            ("security", "encrypt", "dpapi"), "shield", ("settings", "privacy")),
    Feature("help", "Keyboard shortcuts", "The keys the launcher answers to",
            ("keys", "cheat sheet", "help"), "info", ("panel", "help")),
)

_BY_ID = {f.id: f for f in FEATURES}


def get(feature_id: str) -> Feature | None:
    return _BY_ID.get((feature_id or "").strip().casefold())


def match(query: str, limit: int = MAX_ROWS) -> list[tuple[float, Feature]]:
    """Features that answer to this query, best first. The query may be words or a keyword."""
    q = " ".join((query or "").split()).casefold()
    if len(q) < MIN_QUERY:
        return []
    hits: list[tuple[float, Feature]] = []
    for f in FEATURES:
        best = fuzzy_score(q, f.title)
        for word in f.keywords:                 # a keyword is as findable as the title itself
            s = fuzzy_score(q, word)
            if s is not None and (best is None or s > best):
                best = s
        if best is not None:
            hits.append((best, f))
    hits.sort(key=lambda t: (-t[0], t[1].title))
    return hits[:limit]


def ids() -> frozenset[str]:
    return frozenset(_BY_ID)
