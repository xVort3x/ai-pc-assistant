"""/t translator helpers. Pure (no Qt, no network) so the language logic is testable.

    /t <text>            non-English text is translated to English automatically;
                         English text asks which language you want
    /t to french <text>  skips the question and translates straight into that language
    /t                   uses the text on the clipboard

Language detection is a deliberate local heuristic (script + common-word ratio): it decides
*English or not* instantly and offline. Gemini then detects the actual source language when it translates.
"""
from __future__ import annotations

import re

# (display name, code). Order is the order of the picker; Swahili first for this user's region.
LANGUAGES: list[tuple[str, str]] = [
    ("Swahili", "sw"), ("French", "fr"), ("Spanish", "es"), ("German", "de"), ("Arabic", "ar"),
    ("Portuguese", "pt"), ("Italian", "it"), ("Chinese (Simplified)", "zh"), ("Japanese", "ja"),
    ("Korean", "ko"), ("Hindi", "hi"), ("Russian", "ru"), ("Turkish", "tr"), ("Dutch", "nl"),
    ("Somali", "so"), ("Amharic", "am"), ("Zulu", "zu"), ("Yoruba", "yo"), ("Igbo", "ig"),
    ("Hausa", "ha"), ("Kikuyu", "ki"), ("Luo", "luo"), ("Polish", "pl"), ("Swedish", "sv"),
    ("Indonesian", "id"), ("Vietnamese", "vi"), ("Thai", "th"), ("Greek", "el"), ("Hebrew", "he"),
    ("Urdu", "ur"), ("Bengali", "bn"), ("Ukrainian", "uk"), ("Romanian", "ro"), ("Czech", "cs"),
    ("Chinese (Traditional)", "zh-tw"), ("English", "en"),
]

_ALIASES = {"chinese": "Chinese (Simplified)", "mandarin": "Chinese (Simplified)", "simplified": "Chinese (Simplified)",
            "traditional": "Chinese (Traditional)", "kiswahili": "Swahili"}
_BY_KEY: dict[str, str] = {}
for _name, _code in LANGUAGES:
    _BY_KEY[_name.casefold()] = _name
    _BY_KEY[_code.casefold()] = _name
_BY_KEY.update(_ALIASES)

_CMD = re.compile(r"^/t(?:\s+(?P<rest>.*))?$", re.I | re.S)
_TO = re.compile(r"^(?:to|into|in)\s+(?P<lang>[A-Za-z()\-]+(?:\s+[A-Za-z()\-]+)?)\b\s*:?\s*(?P<text>.*)$", re.S | re.I)


def resolve_language(token: str) -> str | None:
    """'fr', 'French' or 'french' -> 'French'. None when it isn't a language we know."""
    return _BY_KEY.get(token.strip().casefold())


def parse_translate(query: str) -> tuple[str, str] | None:
    """-> (text, language). `language` is "" unless the user named one ("/t to french hello").
    None when the query is not a /t command."""
    m = _CMD.match(query.strip())
    if m is None:
        return None
    rest = (m.group("rest") or "").strip()
    t = _TO.match(rest)
    if t:
        words = t.group("lang").split()
        for n in (2, 1):
            if len(words) >= n:
                lang = resolve_language(" ".join(words[:n]))
                if lang:
                    leftover = " ".join(words[n:])
                    text = (leftover + " " + t.group("text")).strip()
                    return text, lang
    return rest, ""


# Common English words: enough to tell English from other Latin-script languages without a network call.
_ENGLISH = frozenset("""
a about above after again all also am an and any are aren't as at be because been before being below between both but by
can can't cannot could couldn't did didn't do does doesn't doing don't down during each few for from further had hadn't
has hasn't have haven't having he her here hers him his how i i'd i'll i'm i've if in into is isn't it it's its just let
me more most my myself no nor not now of off on once only or other our ours out over own same she should shouldn't so
some such than that that's the their theirs them then there these they this those through to too under until up very was
wasn't we were weren't what what's when where which while who whom why will with won't would wouldn't you you'd you'll
you're you've your yours
hello hi hey thanks thank please sorry yes okay ok good great bad morning evening night today tomorrow yesterday
love like want need know think see come go going get got make made say said tell give take work time day man woman people
way thing things name home house water food money friend friends family world life new old big small long little right
left well back even still much many every really maybe sure how's where's who's
meeting email message call phone file folder open close save send review report project team plan list task
""".split())
_WORD = re.compile(r"[A-Za-zÀ-ɏ']+")

# Common words of the languages people most often paste (Swahili first). A word in both sets counts for neither.
_FOREIGN = frozenset("""
na ya wa kwa ni la za katika kuwa hii huu hizi yako yangu wangu wako sana habari asante karibu pole sijui nina sina
ninaenda nyumbani kesho leo jana ndiyo hapana tafadhali samahani nataka naomba mimi wewe yeye sisi nyinyi wao kila
lakini kwamba hata pia bado sasa hapa pale hivyo kama ili au bali mkubwa mdogo nzuri mbaya rafiki chakula maji pesa
le la les un une des du de et est sont pas que qui dans pour avec sur vous nous je tu il elle ce cette mais ou où bonjour merci
el los las una unos del y es son no que por con para como pero hola gracias buenos días
der die das ein eine und ist sind nicht ich du er sie wir ihr mit von zu auf für aber oder hallo danke
o os as um uma dos das e é são não eu você ele ela nós com para por mas olá obrigado
il lo gli di che sono non io tu lui lei noi voi ciao grazie
""".split())
_FOREIGN -= _ENGLISH


def looks_english(text: str) -> bool:
    """True when `text` reads as English. Non-Latin scripts, and Latin text with more foreign than English
    words, are not. Unknown words lean English only once there are three or more of them."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return True                       # digits / symbols only: nothing to translate, treat like English
    foreign_chars = sum(1 for c in letters if ord(c) > 0x024F)   # Cyrillic, Arabic, CJK, Devanagari, ...
    if foreign_chars / len(letters) > 0.25:
        return False
    words = [w.casefold().strip("'") for w in _WORD.findall(text.replace("’", "'"))]
    words = [w for w in words if w]
    if not words:
        return False
    hits = sum(1 for w in words if w in _ENGLISH)
    fhits = sum(1 for w in words if w in _FOREIGN)
    accented = sum(1 for c in letters if 0xC0 <= ord(c) <= 0x24F)
    if fhits > hits:
        return False
    if accented and hits < len(words) / 2:
        return False
    if hits:
        return True
    return len(words) >= 3


def target_for(text: str, explicit: str = "") -> str:
    """The language to translate into, or "" when the user must be asked (English input, no language named)."""
    if explicit:
        return explicit
    return "" if looks_english(text) else "English"


def matches(filter_text: str, names: list[str] | None = None) -> list[str]:
    """Language names for the picker, filtered by what the user has typed (name prefix/substring or code)."""
    names = names if names is not None else [n for n, _ in LANGUAGES]
    f = filter_text.strip().casefold()
    if not f:
        return list(names)
    codes = {n: c for n, c in LANGUAGES}
    starts = [n for n in names if n.casefold().startswith(f) or codes.get(n, "").casefold() == f]
    rest = [n for n in names if n not in starts and f in n.casefold()]
    return starts + rest
