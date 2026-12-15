"""Format text without leaving the launcher: base64, JSON, JWT and URLs.

`base64 <text>` encodes, `decode <text>` works out what a blob is, and plain
text that looks like base64, JSON or a JWT is offered on its own.
"""
from __future__ import annotations

import re

from ..core.encoding import apply_transform, detect, looks_like_base64, looks_like_json, looks_like_jwt
from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin

_ENCODE = re.compile(r"^\s*(?:base64|b64|encode)\s+(?P<q>.+)$", re.I | re.S)
_DECODE = re.compile(r"^\s*(?:decode|base64 decode|json|format)\s+(?P<q>.+)$", re.I | re.S)
_TRIGGER = re.compile(r"^\s*(?:base64|b64|encode|decode|format|json|jwt)\b", re.I)


class EncodingPlugin(Plugin):
    """Base64 / JSON / JWT transforms."""

    name = "encoding"

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = (query or "").strip()
        if not q:
            return []

        m = _ENCODE.match(q)
        if m:
            from ..core.encoding import encode_base64
            result = encode_base64(m.group("q").strip())
            return [self._row(result.text, result.label, result.ok, result.error)]

        m = _DECODE.match(q)
        if m:
            result = detect(m.group("q").strip())
            if result is None:
                return [Result(title="That isn't something I can decode",
                               subtitle="Try base64, JSON or a JSON Web Token",
                               kind=Kind.INFO, action=ActionType.NOTHING, target="encode:none",
                               score=700.0, details={"glyph": "command"})]
            return [self._row(result.text, result.label, result.ok, result.error)]

        # Bare text: offer the transform that fits it.
        if looks_like_jwt(q):
            from ..core.encoding import decode_jwt
            result = decode_jwt(q)
            return [self._row(result.text, result.label, result.ok, result.error)]
        if looks_like_json(q):
            from ..core.encoding import format_json
            result = format_json(q)
            return [self._row(result.text, result.label, result.ok, result.error)]
        if looks_like_base64(q):
            from ..core.encoding import decode_base64
            result = decode_base64(q)
            return [self._row(result.text, result.label, result.ok, result.error)]
        return []

    @staticmethod
    def _row(text: str, label: str, ok: bool, error: str) -> Result:
        if not ok:
            return Result(title=error or "That didn't work", subtitle="Nothing was changed",
                           kind=Kind.INFO, action=ActionType.NOTHING, target="encode:none",
                           score=700.0, details={"glyph": "command"})
        preview = text if len(text) <= 200 else text[:200] + "…"
        return Result(title=preview, subtitle=f"{label} · press Enter to copy it",
                       kind=Kind.CLIPBOARD, action=ActionType.FORMAT_TEXT, target=text,
                       badge="Format", score=900.0,
                       details={"glyph": "command", "label": label})
