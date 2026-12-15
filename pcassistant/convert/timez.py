"""Time-zone conversion: "3pm EST in Nairobi", "15:00 utc to tokyo", "time in london"."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from functools import lru_cache

try:
    from zoneinfo import ZoneInfo, available_timezones
except ImportError:                                           # pragma: no cover
    ZoneInfo = None                                           # type: ignore

ABBR = {"est": "America/New_York", "edt": "America/New_York", "et": "America/New_York", "cst": "America/Chicago",
        "cdt": "America/Chicago", "ct": "America/Chicago", "mst": "America/Denver", "mdt": "America/Denver",
        "mt": "America/Denver", "pst": "America/Los_Angeles", "pdt": "America/Los_Angeles", "pt": "America/Los_Angeles",
        "akst": "America/Anchorage", "hst": "Pacific/Honolulu", "utc": "UTC", "gmt": "UTC", "z": "UTC",
        "bst": "Europe/London", "cet": "Europe/Paris", "cest": "Europe/Paris", "eet": "Europe/Athens",
        "eest": "Europe/Athens", "msk": "Europe/Moscow", "eat": "Africa/Nairobi", "cat": "Africa/Maputo",
        "wat": "Africa/Lagos", "sast": "Africa/Johannesburg", "ist": "Asia/Kolkata", "pkt": "Asia/Karachi",
        "gst": "Asia/Dubai", "sgt": "Asia/Singapore", "hkt": "Asia/Hong_Kong", "jst": "Asia/Tokyo", "kst": "Asia/Seoul",
        "aest": "Australia/Sydney", "aedt": "Australia/Sydney", "acst": "Australia/Adelaide",
        "awst": "Australia/Perth", "nzst": "Pacific/Auckland", "nzdt": "Pacific/Auckland"}
PLACES = {"nyc": "America/New_York", "new york city": "America/New_York", "la": "America/Los_Angeles",
          "sf": "America/Los_Angeles", "san francisco": "America/Los_Angeles", "california": "America/Los_Angeles",
          "texas": "America/Chicago", "florida": "America/New_York", "uk": "Europe/London", "england": "Europe/London",
          "britain": "Europe/London", "kenya": "Africa/Nairobi", "india": "Asia/Kolkata", "japan": "Asia/Tokyo",
          "china": "Asia/Shanghai", "beijing": "Asia/Shanghai", "uae": "Asia/Dubai", "germany": "Europe/Berlin",
          "france": "Europe/Paris", "australia": "Australia/Sydney", "south africa": "Africa/Johannesburg",
          "nigeria": "Africa/Lagos", "egypt": "Africa/Cairo", "uganda": "Africa/Kampala", "tanzania": "Africa/Dar_es_Salaam",
          "ethiopia": "Africa/Addis_Ababa", "rwanda": "Africa/Kigali", "ghana": "Africa/Accra", "korea": "Asia/Seoul",
          "russia": "Europe/Moscow", "brazil": "America/Sao_Paulo", "mexico": "America/Mexico_City",
          "canada": "America/Toronto", "spain": "Europe/Madrid", "italy": "Europe/Rome", "turkey": "Europe/Istanbul"}


class TimeError(ValueError):
    pass


@lru_cache(maxsize=1)
def _city_index() -> dict[str, str]:
    idx: dict[str, str] = {}
    if ZoneInfo is None:
        return idx
    for name in available_timezones():
        if "/" in name:
            idx.setdefault(name.rsplit("/", 1)[-1].replace("_", " ").lower(), name)
    idx.setdefault("utc", "UTC")
    return idx


def resolve_zone(text: str) -> tuple[tzinfo, str] | None:
    """-> (tz, display name) or None."""
    t = re.sub(r"\s+", " ", text.strip().lower().replace("time", "").strip().rstrip("."))
    if not t or ZoneInfo is None:
        return None
    key = ABBR.get(t) or PLACES.get(t) or _city_index().get(t)
    if not key and "/" in t:
        key = next((n for n in _city_index().values() if n.lower() == t), None)
    if not key:
        return None
    try:
        tz = ZoneInfo(key)
    except Exception:
        return None
    if t in ABBR:
        name = {"utc": "UTC", "gmt": "UTC", "z": "UTC"}.get(t, key.rsplit("/", 1)[-1].replace("_", " "))
        return tz, f"{t.upper()} ({name})" if t not in ("utc", "gmt", "z") else "UTC"
    return tz, key.rsplit("/", 1)[-1].replace("_", " ")


def _clock(dt: datetime) -> str:
    h = dt.hour % 12 or 12
    return f"{h}:{dt.minute:02d} {'AM' if dt.hour < 12 else 'PM'}"


def _abbr(dt: datetime) -> str:
    n = dt.tzname() or ""
    return n if n.isalpha() else f"UTC{dt.strftime('%z')[:3]}" if dt.strftime("%z") else n


_TIME = r"(?P<time>noon|midnight|now|\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.)?)"
_CONN = r"(?:in|to|into|->|=|as)"
_RE_CONVERT = re.compile(rf"^{_TIME}\s*(?P<src>[a-z][a-z .'/_-]*?)?\s+{_CONN}\s+(?P<dst>[a-z][a-z .'/_-]*)$", re.I)
_RE_NOW = re.compile(r"^(?:what(?:'s| is)?\s+(?:the\s+)?)?(?:current\s+)?time\s+(?:is\s+it\s+)?(?:in|at)\s+(?P<dst>[a-z][a-z .'/_-]*?)\s*\??$", re.I)


_RE_TO_LOCAL = re.compile(rf"^{_TIME}\s*(?P<src>[a-z][a-z .'/_-]*)$", re.I)     # "5 am utc" = into the user's own zone


@dataclass(frozen=True)
class TimeAnswer:
    expr: str
    big: str            # "11:00 PM"
    detail: str         # "3:00 PM EST → EAT (Nairobi) · same day"
    copy: str


def _parse_clock(s: str, now: datetime) -> tuple[int, int] | None:
    s = s.lower().replace(".", "").replace(" ", "")
    if s == "noon": return 12, 0
    if s == "midnight": return 0, 0
    if s == "now": return now.hour, now.minute
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(am|pm)?", s)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap:
        if not 1 <= h <= 12: return None
        h = h % 12 + (12 if ap == "pm" else 0)
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return None
    if not ap and m.group(2) is None:        # bare "5 to 6" is a range, not a time
        return None
    return h, mi


def answer(query: str, now: datetime | None = None, local: tzinfo | None = None) -> TimeAnswer | None:
    """`now` must be timezone-aware (UTC is fine). `local` is the user's own zone, used when no source zone is given."""
    if ZoneInfo is None:
        return None
    q = query.strip()
    now = now or datetime.now().astimezone()
    local = local or now.tzinfo
    m = _RE_NOW.match(q)
    if m:
        dst = resolve_zone(m.group("dst"))
        if not dst:
            return None
        t = now.astimezone(dst[0])
        return TimeAnswer(f"Time in {dst[1]}", _clock(t), f"{t:%A %d %b} · {_abbr(t)}", _clock(t))
    m = _RE_CONVERT.match(q)
    if m:
        dst = resolve_zone(m.group("dst"))
        src_txt = (m.group("src") or "").strip()
    else:                                                 # no "in/to": convert into the user's own time
        m = _RE_TO_LOCAL.match(q)
        if not m or not resolve_zone(m.group("src")):
            return None
        dst, src_txt = (local, "your time"), m.group("src").strip()
    if not dst:
        return None
    src = resolve_zone(src_txt) if src_txt else (local, "local time")
    if src is None:
        return None
    base = now.astimezone(src[0])
    hm = _parse_clock(m.group("time"), base)
    if hm is None:
        return None
    start = base.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
    out = start.astimezone(dst[0])
    diff = (out.date() - start.date()).days
    day = "same day" if diff == 0 else "next day" if diff == 1 else "previous day" if diff == -1 else f"{diff:+d} days"
    left = f"{_clock(start)} {_abbr(start)}" if src_txt else f"{_clock(start)} {src[1]}"
    target = f"your time ({_abbr(out)})" if dst[1] == "your time" else f"{_abbr(out)} ({dst[1]})"
    return TimeAnswer(q, _clock(out), f"{left} → {target} · {day}", _clock(out))
