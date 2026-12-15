"""Text transforms that would otherwise need a website: base64, JWT and JSON.

Everything here is pure and offline, so the launcher can format a secret or a
payload without sending it anywhere.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import dataclass

# A JWT: three base64url parts separated by dots.
_JWT = re.compile(r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*$")
_B64 = re.compile(r"^[A-Za-z0-9+/=\s_-]{16,}$")


@dataclass(frozen=True)
class FormatResult:
    """The outcome of a transform."""

    ok: bool
    text: str
    label: str                    # what the transform did ("Base64 · encoded")
    error: str = ""


def _b64decode(text: str) -> bytes:
    """Decode base64 or base64url, tolerating missing padding."""
    clean = "".join(text.split())
    clean = clean.replace("-", "+").replace("_", "/")
    clean += "=" * (-len(clean) % 4)
    return base64.b64decode(clean, validate=False)


def looks_like_base64(text: str) -> bool:
    """Is this probably a base64 blob?"""
    clean = "".join(text.split())
    if len(clean) < 16 or "=" in clean[:-2]:
        return False
    if not _B64.match(text):
        return False
    try:
        _b64decode(clean)
    except (binascii.Error, ValueError):
        return False
    # It has to decode to something that looks like text, not random bytes.
    try:
        raw = _b64decode(clean).decode("utf-8")
    except (UnicodeDecodeError, binascii.Error, ValueError):
        return False
    return bool(raw.strip()) and all(ch == "\n" or ch == "\t" or ch >= " " for ch in raw)


def looks_like_jwt(text: str) -> bool:
    """Is this a JSON Web Token?"""
    t = text.strip()
    if not _JWT.match(t):
        return False
    try:
        header = json.loads(_b64decode(t.split(".")[0]))
        payload = json.loads(_b64decode(t.split(".")[1]))
    except Exception:
        return False
    return isinstance(header, dict) and isinstance(payload, dict)


def looks_like_json(text: str) -> bool:
    """Is this a JSON document (or a JSON fragment)?"""
    t = text.strip()
    if not t or t[0] not in "[{":
        return False
    try:
        json.loads(t)
        return True
    except ValueError:
        return False


def encode_base64(text: str) -> FormatResult:
    raw = base64.b64encode(text.encode("utf-8")).decode("ascii")
    return FormatResult(True, raw, "Base64 · encoded")


def decode_base64(text: str) -> FormatResult:
    try:
        raw = _b64decode(text).decode("utf-8")
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return FormatResult(False, "", "Base64", "That isn't valid base64 text.")
    return FormatResult(True, raw, "Base64 · decoded")


def decode_jwt(token: str) -> FormatResult:
    """Show the header and the payload of a JWT (the signature is not verified)."""
    parts = token.strip().split(".")
    if len(parts) < 2:
        return FormatResult(False, "", "JWT", "That isn't a JSON Web Token.")
    try:
        header = json.loads(_b64decode(parts[0]))
        payload = json.loads(_b64decode(parts[1]))
    except Exception:
        return FormatResult(False, "", "JWT", "That token could not be decoded.")
    out = json.dumps({"header": header, "payload": payload}, indent=2, ensure_ascii=False)
    return FormatResult(True, out, "JWT · decoded")


def format_json(text: str) -> FormatResult:
    try:
        data = json.loads(text)
    except ValueError as e:
        return FormatResult(False, "", "JSON", f"That isn't valid JSON: {e}")
    return FormatResult(True, json.dumps(data, indent=2, ensure_ascii=False), "JSON · formatted")


def minify_json(text: str) -> FormatResult:
    try:
        data = json.loads(text)
    except ValueError as e:
        return FormatResult(False, "", "JSON", f"That isn't valid JSON: {e}")
    return FormatResult(True, json.dumps(data, separators=(",", ":"), ensure_ascii=False), "JSON · minified")


def url_encode(text: str) -> FormatResult:
    from urllib.parse import quote, unquote
    if "%" in text:
        try:
            return FormatResult(True, unquote(text), "URL · decoded")
        except Exception:
            pass
    return FormatResult(True, quote(text, safe=""), "URL · encoded")


def url_decode(text: str) -> FormatResult:
    from urllib.parse import unquote
    return FormatResult(True, unquote(text), "URL · decoded")


def escape_json(text: str) -> FormatResult:
    return FormatResult(True, json.dumps(text)[1:-1], "JSON string · escaped")


def unescape_json(text: str) -> FormatResult:
    try:
        return FormatResult(True, json.loads(f'"{text}"'), "JSON string · unescaped")
    except ValueError:
        return FormatResult(False, "", "JSON string", "That isn't an escaped JSON string.")


# The transforms the launcher offers, in the order they are tried.
TRANSFORMS = (
    ("decode", decode_jwt),
    ("decode", decode_base64),
    ("encode", encode_base64),
    ("format", format_json),
    ("minify", minify_json),
    ("unescape", unescape_json),
    ("escape", escape_json),
    ("decode", url_decode),
    ("encode", url_encode),
)


def detect(text: str) -> FormatResult | None:
    """The transform that fits this text best, or None when nothing applies."""
    t = (text or "").strip()
    if not t:
        return None
    if looks_like_jwt(t):
        return decode_jwt(t)
    if looks_like_json(t):
        return format_json(t)
    if looks_like_base64(t):
        return decode_base64(t)
    return None


def apply_transform(text: str, name: str) -> FormatResult:
    """Run one named transform."""
    for key, fn in TRANSFORMS:
        if key == name:
            return fn(text)
    return FormatResult(False, "", name, "That transform isn't available.")
