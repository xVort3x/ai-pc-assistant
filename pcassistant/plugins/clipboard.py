"""Clipboard history rows: type `clip`, `clipboard`, `/c` or press Ctrl+Shift+V / Alt+V.

Every row copies its text back to the clipboard, so it doubles as a pinboard for snippets,
addresses and commands. History is local-only and stored by :mod:`pcassistant.core.clipboard`.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from ..core.clipboard import ClipItem, ClipboardHistory
from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin

_CMD = re.compile(r"^(?:/c|clip|clipboard|paste)(?:\s+(?P<q>.*))?$", re.I | re.S)
_WHITESPACE = re.compile(r"\s+")


def _age(ts: float) -> str:
    if ts <= 0:
        return "earlier"
    seconds = max(0, int(datetime.now(timezone.utc).timestamp() - ts))
    if seconds < 45:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 86_400:
        return f"{seconds // 3600} h ago"
    if seconds < 7 * 86_400:
        return f"{seconds // 86_400} d ago"
    return datetime.fromtimestamp(ts).strftime("%d/%m/%Y")


def _preview(text: str, width: int = 110) -> str:
    line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    line = _WHITESPACE.sub(" ", line)
    if len(line) > width:
        line = line[:width - 1].rstrip() + "…"
    return line or "(whitespace)"


class ClipboardPlugin(Plugin):
    name = "clipboard"

    def __init__(self, history: ClipboardHistory):
        self.history = history

    @staticmethod
    def command(query: str) -> str | None:
        """The search text after `clip`/`clipboard`, or None when this isn't a clipboard query."""
        m = _CMD.match(query.strip())
        return None if m is None else (m.group("q") or "").strip()

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        terms = self.command(query)
        if terms is None:
            return []
        items = self.history.visible_search(terms, limit=30)
        if not items:
            title = "No matching clipboard entries" if terms else "Clipboard history is empty"
            sub = "Copy something and it will show up here" if not terms else "Try fewer words"
            return [Result(title=title, subtitle=sub, kind=Kind.INFO, action=ActionType.NOTHING,
                           target="clipboard:empty", score=900.0)]
        return [self._result(e, i) for i, e in enumerate(items)]

    def _result(self, e: ClipItem, index: int) -> Result:
        if e.image:                                   # a picture that was copied
            return Result(
                title=e.text or "Clipboard image",
                subtitle="  ·  ".join([_age(e.at), "Image", "Ctrl+Q previews it"]),
                kind=Kind.FILE, action=ActionType.OPEN_PATH, target=e.image,
                badge="Clipboard", score=900.0 - index * 0.01,
                details={"index": index, "copied": e.at, "Path": e.image, "image": True,
                         "glyph": "image", "favorite": e.favorite, "pinned": e.pinned},
            )
        lines = [ln for ln in e.text.splitlines() if ln.strip()]
        bits = [_age(e.at), f"{len(e.text):,} characters"]
        if len(lines) > 1:
            bits.append(f"{len(lines)} lines")
        return Result(
            title=_preview(e.text),
            subtitle="  ·  ".join(bits),
            kind=Kind.CLIPBOARD, action=ActionType.COPY_TEXT, target=e.text,
            badge="Clipboard", score=900.0 - index * 0.01,
            details={"index": index, "copied": e.at, "favorite": e.favorite, "pinned": e.pinned},
        )

    def home(self, ctx: SearchContext) -> list[Result]:
        # Keep the home dashboard clean; history is one Tab/keystroke away.
        return []
