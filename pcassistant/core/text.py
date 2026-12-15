from __future__ import annotations

import re
from functools import lru_cache

_SEP = re.compile(r"[\s\-_.()/\\]+")


def _words(text: str) -> list[str]:
    return [w for w in _SEP.split(text.casefold()) if w]


@lru_cache(maxsize=4096)
def _prepared(text: str) -> tuple[str, tuple[str, ...], str, frozenset[str]]:
    """The derived forms of a piece of text: lowercase, words, initials and its character set.

    Search runs over the same names (every installed app, every file) on every keystroke,
    so these are computed once per text and reused.  The character set is what lets the
    expensive edit-distance check be skipped for names that cannot possibly match.
    """
    low = text.casefold()
    words = tuple(w for w in _SEP.split(low) if w)
    initials = "".join(w[0] for w in words)
    return low, words, initials, frozenset(low)


def acronym(text: str) -> str:
    """Initials of the words: 'Visual Studio Code' -> 'vsc'."""
    return "".join(w[0] for w in _words(text))


def _osa_distance(a: str, b: str, limit: int) -> int:
    """Optimal string alignment (Damerau-Levenshtein with adjacent transpositions).

    Returns limit + 1 as soon as it is clear the distance is larger, so this stays cheap.
    """
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: list[int] | None = None
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        row_min = cur[0]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
            row_min = min(row_min, cur[j])
        if row_min > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def _typo_score(q: str, t: str, t_chars: frozenset[str] | None = None,
                words: tuple[str, ...] | None = None) -> float | None:
    """A close-enough whole-string or single-word match (catches 'chorme' -> 'chrome')."""
    if len(q) < 4:
        return None
    limit = 2 if len(q) >= 7 else 1
    # Cheap necessary condition first: within `limit` edits, at most `limit` of the query's
    # characters can be missing from the target.  Checking that against the character set
    # skips the O(n*m) edit distance for the vast majority of non-matching names.
    if t_chars is not None:
        missing = sum(1 for ch in set(q) if ch not in t_chars)
        if missing > limit:
            return None
    d = _osa_distance(q, t, limit)
    if d <= limit:
        return 48.0 - d * 4.0
    best = None
    for w in (words if words is not None else _words(t)):
        if len(w) < 3 or abs(len(w) - len(q)) > limit:
            continue
        if sum(1 for ch in set(q) if ch not in w) > limit:
            continue
        d = _osa_distance(q, w, limit)
        if d <= limit:
            score = 52.0 - d * 4.0
            best = score if best is None else max(best, score)
    return best


def fuzzy_score(query: str, text: str) -> float | None:
    """Higher is better; None means no match.

    Handles exact/prefix/word matches, acronyms ('vsc' -> Visual Studio Code),
    ordered subsequences, and small typos ('chorme' -> Chrome).
    """
    q = query.casefold().strip()
    if not q:
        return 0.0
    t, words, initials, chars = _prepared(text)
    if t == q:
        return 100.0
    if t.startswith(q):
        return 90.0 - min(len(t) - len(q), 30) * 0.1
    if any(w.startswith(q) for w in words):
        return 75.0
    idx = t.find(q)
    if idx >= 0:
        return 60.0 - min(idx, 40) * 0.2

    if len(q) >= 2 and initials:
        if initials == q:
            return 58.0
        if initials.startswith(q):
            return 56.0
        if q in initials:
            return 54.0

    typo = _typo_score(q, t, chars, words)
    if typo is not None:
        return typo

    if len(q) >= 2 and initials:
        it_i = iter(initials)
        if all(ch in it_i for ch in q):
            return 40.0
    it = iter(t)                                   # ordered subsequence
    if all(ch in it for ch in q):
        return 25.0
    return None
