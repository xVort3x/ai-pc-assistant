"""Natural-language file queries: "the invoice pdf I downloaded last week" -> FileQuery.

Pure rule-based parsing (no network, no AI): predictable, instant, testable. The resolved filters are
shown to the user in the result header so they can see exactly what was searched.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

MONTHS = {n.lower(): i for i, n in enumerate(calendar.month_name) if n}
MONTHS.update({n.lower(): i for i, n in enumerate(calendar.month_abbr) if n})
WEEKDAYS = {n.lower(): i for i, n in enumerate(calendar.day_name)}
FOLDERS = {"download": "downloads", "downloads": "downloads", "document": "documents", "documents": "documents",
           "desktop": "desktop", "picture": "pictures", "pictures": "pictures", "music": "music",
           "video": "videos", "videos": "videos"}

_IMG = ["jpg", "jpeg", "png", "gif", "webp", "heic", "bmp", "tiff", "svg"]
_VID = ["mp4", "mkv", "mov", "avi", "webm", "wmv"]
_AUD = ["mp3", "wav", "flac", "m4a", "ogg", "aac"]
# (regex, extensions, label) — first-listed wins where words overlap
TYPE_RULES: list[tuple[str, list[str], str]] = [
    (r"\bpdfs?\b", ["pdf"], "PDF"),
    (r"\b(?:docx?|word (?:docs?|documents?|files?))\b", ["docx", "doc"], "Word"),
    (r"\b(?:excel|spreadsheets?|sheets?|xlsx?|csv)\b", ["xlsx", "xls", "csv"], "Spreadsheet"),
    (r"\b(?:powerpoints?|presentations?|slides?|slide decks?|decks?|pptx?)\b", ["pptx", "ppt"], "Presentation"),
    (r"\b(?:images?|photos?|pictures?|pics?|screenshots?|jpe?gs?|pngs?)\b", _IMG, "Image"),
    (r"\b(?:recordings?)\b", _VID + _AUD, "Recording"),
    (r"\b(?:videos?|movies?|clips?|mp4s?)\b", _VID, "Video"),
    (r"\b(?:audio|music|songs?|mp3s?|podcasts?)\b", _AUD, "Audio"),
    (r"\b(?:zips?|archives?|rar|7z)\b", ["zip", "rar", "7z"], "Archive"),
    (r"\b(?:text files?|txt|markdown)\b", ["txt", "md"], "Text"),
    (r"\b(?:installers?|exe|msi)\b", ["exe", "msi"], "Installer"),
    (r"\bdocuments?\b", ["doc", "docx", "pdf", "odt", "rtf", "txt"], "Document"),
]
STOPWORDS = {"the", "a", "an", "my", "me", "i", "ive", "i've", "that", "which", "file", "files", "find", "show", "search",
             "open", "get", "for", "of", "about", "from", "with", "named", "called", "containing", "have", "had", "has",
             "got", "was", "were", "is", "it", "this", "those", "these", "all", "any", "some", "please", "where",
             "to", "in", "on", "at", "and", "or", "last", "new", "folder", "folders", "that", "i'd", "id", "during", "since"}


@dataclass
class FileQuery:
    terms: list[str] = field(default_factory=list)
    exts: list[str] = field(default_factory=list)
    date_field: str = "any"               # "dm" | "dc" | "any"
    date_from: date | None = None
    date_to: date | None = None           # inclusive
    folder_hint: str | None = None
    min_size: int | None = None
    max_size: int | None = None
    folders_only: bool = False
    recent_first: bool = False
    files_only: bool = False              # "latest ..." means files, not folders
    explicit: bool = False                # started with a verb: "open ...", "find ..."
    open_folder: bool = False             # "open downloads" -> go to that folder
    label: str = ""

    @property
    def structured(self) -> bool:
        return bool(self.exts or self.date_from or self.folder_hint or self.min_size is not None
                    or self.max_size is not None or self.recent_first or self.folders_only or self.explicit)

    @property
    def has_date(self) -> bool:
        return self.date_from is not None


# ----------------------------------------------------------------- dates
def _add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _month_range(y: int, m: int) -> tuple[date, date]:
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def _span(today: date, n: int, unit: str) -> date:
    return {"day": today - timedelta(days=n), "week": today - timedelta(weeks=n),
            "month": _add_months(today, -n), "year": _add_months(today, -12 * n)}[unit]


def _fmt(d: date) -> str:
    return f"{d.day} {d:%b}" + (f" {d.year}" if d.year != date.today().year else "")


def _range_label(a: date, b: date, today: date) -> str:
    if a == b:
        return "today" if a == today else "yesterday" if a == today - timedelta(days=1) else _fmt(a)
    return f"{_fmt(a)} – {_fmt(b)}"


def _find_date(text: str, today: date) -> tuple[date, date, str, tuple[int, int]] | None:
    monday = today - timedelta(days=today.weekday())
    simple = [
        (r"\btoday\b", lambda m: (today, today)),
        (r"\byesterday\b", lambda m: (today - timedelta(days=1),) * 2),
        (r"\b(?:this|current) week\b", lambda m: (monday, today)),
        (r"\b(?:last|previous|prev) week\b", lambda m: (monday - timedelta(days=7), monday - timedelta(days=1))),
        (r"\bpast week\b", lambda m: (today - timedelta(days=6), today)),
        (r"\b(?:this|current) month\b", lambda m: (today.replace(day=1), today)),
        (r"\b(?:last|previous|prev) month\b", lambda m: _month_range(_add_months(today.replace(day=1), -1).year,
                                                                      _add_months(today.replace(day=1), -1).month)),
        (r"\bpast month\b", lambda m: (_add_months(today, -1), today)),
        (r"\b(?:this|current) year\b", lambda m: (date(today.year, 1, 1), today)),
        (r"\b(?:last|previous|prev) year\b", lambda m: (date(today.year - 1, 1, 1), date(today.year - 1, 12, 31))),
    ]
    # relative counts first: "past 3 days", "last 2 weeks"
    m = re.search(r"\b(?:past|last|previous) (\d+) (day|week|month|year)s?\b", text)
    if m:
        a = _span(today, int(m.group(1)), m.group(2))
        return a, today, f"last {m.group(1)} {m.group(2)}s", m.span()
    m = re.search(r"\b(\d+) (day|week|month|year)s? ago\b", text)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        c = _span(today, n, unit)
        pad = {"day": 0, "week": 3, "month": 15, "year": 90}[unit]
        return c - timedelta(days=pad), min(today, c + timedelta(days=pad)), m.group(0), m.span()
    for pat, fn in simple:
        m = re.search(pat, text)
        if m:
            a, b = fn(m)
            return a, b, m.group(0), m.span()
    mon = "|".join(sorted(MONTHS, key=len, reverse=True))
    m = re.search(rf"\b(?:in|during|from|of) ({mon})(?: (20\d\d))?\b", text)
    if m:
        mo = MONTHS[m.group(1)]
        y = int(m.group(2)) if m.group(2) else (today.year if mo <= today.month else today.year - 1)
        a, b = _month_range(y, mo)
        return a, b, f"{calendar.month_name[mo]} {y}", m.span()
    m = re.search(r"\b(?:in|during|from|of) (20\d\d)\b", text)
    if m:
        y = int(m.group(1))
        return date(y, 1, 1), date(y, 12, 31), str(y), m.span()
    m = re.search(r"\b(on|since) (\d{4})-(\d{2})-(\d{2})\b", text)
    if m:
        try:
            d = date(int(m.group(2)), int(m.group(3)), int(m.group(4)))
        except ValueError:
            d = None
        if d:
            return d, (today if m.group(1) == "since" else d), m.group(0), m.span()
    m = re.search(r"\b(?:on |last )?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", text)
    if m:
        back = (today.weekday() - WEEKDAYS[m.group(1)]) % 7 or 7
        d = today - timedelta(days=back)
        return d, d, m.group(1), m.span()
    return None


_VERB = re.compile(r"^\s*(?:please\s+)?(open|launch|go to|find|locate|search for|show me|show)\s+(?:me\s+)?(.+)$", re.I)
_SIZE_UNITS = {"kb": 1024, "mb": 1024 ** 2, "gb": 1024 ** 3}


def parse_file_query(raw: str, today: date | None = None) -> FileQuery:
    today = today or date.today()
    fq = FileQuery()
    text = raw.strip()
    if text.lower().startswith("dir:"):
        fq.folders_only, text = True, text[4:].strip()

    verb = _VERB.match(text)
    if verb and verb.group(2).strip():                     # "open dewier 20k", "find invoice pdf last week"
        fq.explicit, text = True, verb.group(2).strip()
    opening = bool(verb and verb.group(1).lower() in ("open", "launch", "go to"))

    if len(text.split()) == 1 and not any(c in text for c in "*?\""):
        # one bare word is a name search ("doc", "music", "report.docx"), never a type/date phrase
        fq.terms = [text.rstrip(".")] if text else []
        if opening and text.lower() in FOLDERS:           # "open downloads" -> that folder
            fq.folder_hint, fq.terms, fq.open_folder = FOLDERS[text.lower()], [], True
        fq.label = " ".join(fq.terms) + (" · Folders" if fq.folders_only and fq.terms else "")
        return fq

    quoted = re.findall(r'"([^"]+)"', text)
    text = re.sub(r'"[^"]+"', " ", text)
    glob_exts: list[str] = []
    glob_terms: list[str] = []
    for g in re.findall(r"\S*[*?]\S*", text):                 # protect wildcards from the word rules
        m = re.fullmatch(r"\*\.(\w+)", g)
        (glob_exts.append(m.group(1).lower()) if m else glob_terms.append(g))
    text = re.sub(r"\S*[*?]\S*", " ", text)
    low = text.lower()
    cut: list[tuple[int, int]] = []

    def eat(span: tuple[int, int]):
        cut.append(span)

    # date
    found = _find_date(low, today)
    date_label = ""
    if found:
        fq.date_from, fq.date_to, phrase, span = found
        eat(span)
        date_label = _range_label(fq.date_from, fq.date_to, today)
        if phrase in ("today", "yesterday"):
            date_label = phrase.capitalize() if fq.date_from == fq.date_to else date_label
        elif fq.date_from != fq.date_to:
            date_label = f"{phrase} ({date_label})" if re.match(r"(this|last|past|previous|current)", phrase) else date_label

    # what the date means
    for pat, fld in ((r"\bdownloaded\b", "dc"), (r"\b(?:created|made|saved)\b", "dc"),
                     (r"\b(?:modified|edited|changed|updated|worked on)\b", "dm")):
        m = re.search(pat, low)
        if m:
            eat(m.span())
            if fld == "dc" and "download" in m.group(0):
                fq.folder_hint = "downloads"
            if fq.date_field == "any":
                fq.date_field = fld

    # location
    m = re.search(r"\b(?:in|from|on|under|inside) (?:my |the |your )?(downloads?|documents?|desktop|pictures?|music|videos?)(?: folder)?\b", low)
    if m:
        fq.folder_hint = FOLDERS[m.group(1)]
        eat(m.span())

    # size
    m = re.search(r"\b(?:larger|bigger|greater|more|over|above|at least) (?:than )?(\d+(?:\.\d+)?) ?(kb|mb|gb)\b", low)
    if m:
        fq.min_size = int(float(m.group(1)) * _SIZE_UNITS[m.group(2)]); eat(m.span())
    m = re.search(r"\b(?:smaller|less|under|below|at most) (?:than )?(\d+(?:\.\d+)?) ?(kb|mb|gb)\b", low)
    if m:
        fq.max_size = int(float(m.group(1)) * _SIZE_UNITS[m.group(2)]); eat(m.span())

    # recency
    m = re.search(r"\b(?:latest|newest|most recent|recently|recent)\b", low)
    if m:
        fq.recent_first = True; eat(m.span())
        if fq.folder_hint is None:                      # "latest download(s)" -> look in Downloads
            d = re.search(r"\bdownloads?\b", low)
            if d and not any(a <= d.start() < b for a, b in cut):
                fq.folder_hint = "downloads"; eat(d.span())

    # type (first matching rule wins, but all overlapping words are consumed)
    type_label = ""
    for pat, exts, label in TYPE_RULES:
        m = re.search(pat, low)
        if m and not any(a <= m.start() < b for a, b in cut):
            if not type_label:
                fq.exts, type_label = list(exts), label
            eat(m.span())
    m = re.search(r"\b(?:folders?|directories|directory)\b", low)
    if m:
        fq.folders_only = True; eat(m.span())

    # whatever is left = name terms
    keep, pos = [], 0
    for a, b in sorted(cut):
        keep.append(low[pos:a]); pos = max(pos, b)
    keep.append(low[pos:])
    leftovers = re.findall(r"[\w*?.\-']+", " ".join(keep))
    fq.terms = [t.rstrip(".") for t in leftovers if t.strip(".-'") and t not in STOPWORDS] + quoted + glob_terms
    fq.exts = list(dict.fromkeys(glob_exts + fq.exts))
    fq.files_only = fq.recent_first and not fq.folders_only

    parts = []
    if fq.terms: parts.append(" ".join(fq.terms))
    if type_label: parts.append(type_label)
    if fq.folders_only and not type_label: parts.append("Folders")
    if fq.folder_hint: parts.append(fq.folder_hint.capitalize())
    if date_label: parts.append(date_label)
    if fq.min_size is not None: parts.append(f">{_human(fq.min_size)}")
    if fq.max_size is not None: parts.append(f"<{_human(fq.max_size)}")
    if fq.recent_first and not date_label: parts.append("newest first")
    fq.label = " · ".join(parts)
    return fq


def _human(n: int) -> str:
    for unit, f in (("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= f:
            return f"{n / f:g} {unit}"
    return f"{n} B"
