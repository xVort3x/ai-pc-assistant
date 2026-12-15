"""Gemini rows: the automatic "Ask Gemini" row for questions, plus the explicit commands.

    /g <question>      always asks (also /ask, /gemini)
    /fix <text>        grammar & spelling fix (also fix: <text>); `/fix` alone fixes the clipboard text
    /sum <text>        summarize text (also /summarize); `/sum` alone summarizes the clipboard
    /explain <text>    explain text or code (also explain: <text>); clipboard when empty
    /translate <text>  translate text (also translate: <text>); clipboard when empty
    /t <text>          opens the translator window; Google does the translation

Nothing is sent anywhere until the user presses Enter on the row.
"""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Callable

from ..core.gemini import looks_like_question
from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin
from ..core.settings import Settings
from ..core.translate import target_for
from ..plugins.calculator import looks_like_math

_ASK = re.compile(r"^/(?:g|ask|gemini)(?:\s+(?P<q>.*))?$", re.I | re.S)
_FIX = re.compile(r"^(?:/fix|fix:)(?:\s+(?P<t>.*))?$", re.I | re.S)
_SUM = re.compile(r"^(?:/sum(?:marize|marise|mary)?|summari[sz]e:)(?:\s+(?P<t>.*))?$", re.I | re.S)
_EXPLAIN = re.compile(r"^(?:/explain|explain:)(?:\s+(?P<t>.*))?$", re.I | re.S)
_TRANSLATE = re.compile(r"^(?:/translate|translate:)(?:\s+(?P<t>.*))?$", re.I | re.S)
_AUTO_TRANSLATE = re.compile(r"^/t(?:\s+(?P<t>.*))?$", re.I | re.S)

_TITLES = {
    "fix": ("Fix grammar of “{text}”", "Fix grammar of the text on your clipboard"),
    "sum": ("Summarize “{text}”", "Summarize the text on your clipboard"),
    "explain": ("Explain “{text}”", "Explain the text on your clipboard"),
    "translate": ("Translate “{text}”", "Translate the text on your clipboard"),
}


def parse_command(q: str) -> tuple[str, str] | None:
    """-> (mode, text) for an explicit AI command, else None. Text may be empty."""
    m = _ASK.match(q.strip())
    if m:
        return "ask", (m.group("q") or "").strip()
    for mode, pattern in (("fix", _FIX), ("sum", _SUM), ("explain", _EXPLAIN), ("translate", _TRANSLATE),
                          ("translate_auto", _AUTO_TRANSLATE)):
        m = pattern.match(q.strip())
        if m:
            return mode, (m.group("t") or "").strip()
    return None


class AskAIPlugin(Plugin):
    name = "ask_ai"

    def __init__(self, get_settings: Callable[[], Settings], has_key: Callable[[], bool]):
        self.get_settings, self.has_key = get_settings, has_key

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        if not self.get_settings().ask_ai_enabled:
            return []
        q = query.strip()
        cmd = parse_command(q)
        if cmd:
            return [self._command_row(*cmd, q)]
        if looks_like_math(q) or not looks_like_question(q):
            return []
        return [self._ask_row(q, "ask")]

    def _setup_row(self, title: str, q: str, mode: str) -> Result:
        return Result(title=title, subtitle="Add your Gemini API key in Settings to turn this on", kind=Kind.AI,
                      action=ActionType.OPEN_SETTINGS, target="setup", badge="Setup", score=0.0,
                      details={"query": q, "mode": mode})

    def _ask_row(self, q: str, mode: str) -> Result:
        if not self.has_key():
            return self._setup_row(f"Ask Gemini “{q}”", q, mode)
        return Result(title=f"Ask Gemini “{q}”", kind=Kind.AI, action=ActionType.ASK_AI, target=q, badge="Gemini",
                      score=0.0, details={"query": q, "mode": mode})

    def _command_row(self, mode: str, text: str, raw: str) -> Result:
        if mode == "ask":
            if not text:
                return Result(title="Ask Gemini", subtitle="Type your question after /g", kind=Kind.AI,
                              action=ActionType.ASK_AI, target="", badge="Gemini", score=900.0,
                              details={"query": "", "mode": "ask"})
            row = self._ask_row(text, "ask")
        elif mode == "translate_auto":
            row = self._auto_translate_row(text)
        else:
            with_text, empty = _TITLES[mode]
            title = with_text.format(text=text) if text else empty
            if not self.has_key():
                row = self._setup_row(title, text, mode)
            else:
                row = Result(title=title, subtitle="" if text else "Copy some text first, then press Enter",
                             kind=Kind.AI, action=ActionType.ASK_AI, target=text, badge="Gemini", score=0.0,
                             details={"query": text, "mode": mode, "use_clipboard": not text})
        return replace(row, score=900.0)             # an explicit command outranks everything else

    def _auto_translate_row(self, text: str) -> Result:
        """`/t`: Enter opens the translator window; Google does the work, so no key is needed."""
        target = target_for(text) if text else ""
        title = f"Translate “{text}”" if text else "Translate clipboard text"
        subtitle = (f"Google Translate · into {target}" if target
                    else "Google Translate · pick the language in the window")
        return Result(title=title, subtitle=subtitle, kind=Kind.AI, action=ActionType.ASK_AI, target=text,
                      badge="Translate", score=0.0,
                      details={"query": text, "mode": "translate", "use_clipboard": not text,
                               "auto_translate": True, "target": target})
