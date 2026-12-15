"""Small developer answers: hashes, UUIDs, epochs, ports, colours, cron.

Each one takes the phrase the operator typed and returns a `DevAnswer` (what it is, the
copyable value, and the detail line), or None when the phrase is not for it. Pure, so the
whole set is testable without Qt or a network.
"""
from __future__ import annotations

import colorsys
import hashlib
import re
import socket
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class DevAnswer:
    title: str          # what was asked, in words ("SHA-256 of 'hello'")
    value: str          # the thing to copy
    detail: str = ""    # the extra line (other hashes, the date in both zones, ...)


_HASH = re.compile(r"^(?:hash|sha256|sha-256|md5|sha1|sha-1)\s+(?P<text>.+)$", re.I | re.S)
_UUID = re.compile(r"^(?:uuid|guid)(?:\s+(?P<n>\d+))?$", re.I)
_EPOCH = re.compile(r"^(?:epoch|unix|timestamp)\s+(?P<n>-?\d+(?:\.\d+)?)$", re.I)
_PORT = re.compile(r"^(?:port|service)\s+(?P<n>\d{1,5})$", re.I)
_COLOUR = re.compile(r"^(?:colou?r|hex)\s+(?P<hex>#?[0-9a-f]{3,8})$", re.I)
_CRON = re.compile(r"^cron\s+(?P<expr>[\d*/,\-?LW#]+\s+[\d*/,\-?LW#]+\s+[\d*/,\-?LW#]+\s+[\d*/,\-?LW#]+\s+[\d*/,\-?LW#]+)$", re.I)


def hashes(text: str) -> DevAnswer:
    raw = text.encode("utf-8")
    sha256 = hashlib.sha256(raw).hexdigest()
    md5 = hashlib.md5(raw).hexdigest()
    sha1 = hashlib.sha1(raw).hexdigest()
    return DevAnswer(f"SHA-256 of “{_short(text)}”", sha256, f"MD5 {md5}  ·  SHA-1 {sha1}")


def uuids(n: int = 1) -> DevAnswer:
    n = max(1, min(6, n))
    made = [str(uuid.uuid4()) for _ in range(n)]
    return DevAnswer("UUID" + ("s" if n > 1 else ""), "\n".join(made),
                     "Version 4 (random)" if n == 1 else f"{n} version 4 UUIDs, one per line")


def epoch(value: float) -> DevAnswer:
    seconds = value / 1000 if abs(value) > 10_000_000_000 else value   # milliseconds are common too
    when = datetime.fromtimestamp(seconds, tz=timezone.utc).astimezone()
    utc = datetime.fromtimestamp(seconds, tz=timezone.utc)
    return DevAnswer(f"{seconds:g} → {when.strftime('%d %b %Y %H:%M:%S')}",
                     when.strftime("%Y-%m-%d %H:%M:%S %Z"),
                     f"UTC {utc.strftime('%Y-%m-%d %H:%M:%S')}  ·  ISO {when.isoformat()}")


def port(number: int) -> DevAnswer | None:
    if not 0 <= number <= 65535:
        return None
    try:
        name = socket.getservbyport(number, "tcp")
    except OSError:
        name = ""
    detail = f"TCP service “{name}”" if name else "No well-known TCP service on that port"
    return DevAnswer(f"Port {number}", str(number), detail)


def colour(hex_text: str) -> DevAnswer | None:
    h = hex_text.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) == 8:
        h = h[:6]
    if len(h) != 6:
        return None
    try:
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None
    hh, ll, ss = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    hsl = f"hsl({hh * 360:.0f} {ss * 100:.0f}% {ll * 100:.0f}%)"
    return DevAnswer(f"#{h.upper()}",
                     f"rgb({r}, {g}, {b})",
                     f"{hsl}  ·  {r}, {g}, {b}  ·  alpha 255")


_FIELD = (("minute", 0, 59), ("hour", 0, 23), ("day of month", 1, 31),
          ("month", 1, 12), ("day of week", 0, 6))


def _describe_field(part: str, name: str, lo: int, hi: int) -> str:
    if part in ("*", "?"):
        return f"every {name}"
    if part.startswith("*/"):
        try:
            step = int(part[2:])
        except ValueError:
            return f"every {name}"
        return f"every {step} {name}s" if step != 1 else f"every {name}"
    if "," in part:
        return f"{name} {part}"
    if "-" in part:
        return f"{name} {part.replace('-', ' to ')}"
    return f"{name} {part}"


def cron(expr: str) -> DevAnswer:
    parts = expr.split()
    bits = [_describe_field(p, n, lo, hi) for p, (n, lo, hi) in zip(parts, _FIELD)]
    when = ", ".join(bits)
    return DevAnswer(f"cron {expr}", when,
                     "Runs at " + when + " (server local time)")


def answer(query: str) -> DevAnswer | None:
    """The one dev answer this text asks for, or None."""
    q = (query or "").strip()
    if not q:
        return None
    if m := _HASH.match(q):
        return hashes(m.group("text"))
    if m := _UUID.match(q):
        return uuids(int(m.group("n") or 1))
    if m := _EPOCH.match(q):
        return epoch(float(m.group("n")))
    if m := _PORT.match(q):
        return port(int(m.group("n")))
    if m := _COLOUR.match(q):
        return colour(m.group("hex"))
    if m := _CRON.match(q):
        return cron(" ".join(m.group("expr").split()))
    return None


def _short(text: str, n: int = 40) -> str:
    one = " ".join(text.split())
    return one if len(one) <= n else one[: n - 1].rstrip() + "…"
