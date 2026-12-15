"""Sums written in words: "five times three", "twenty percent of 250", "half of 80".

Pure and small on purpose: the calculator plugin already evaluates expressions safely with
`ast`, so this only has to turn English into that expression and say plainly whether it found
one. Anything it does not recognise comes back as "" and the symbol path takes over.
"""
from __future__ import annotations

import re

UNITS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
         "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
         "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
         "nineteen": 19}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
        "eighty": 80, "ninety": 90}
SCALES = {"hundred": 100, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
FRACTIONS = {"half": "0.5", "quarter": "0.25", "third": "(1/3)"}

# Longest phrases first: "divided by" must not be read as "divided".
OPERATORS: tuple[tuple[str, str], ...] = (
    ("multiplied by", "*"), ("divided by", "/"), ("times", "*"), ("plus", "+"), ("minus", "-"),
    ("added to", "+"), ("subtract", "-"), ("over", "/"),
    ("squared", "**2"), ("cubed", "**3"),
)
_PERCENT = re.compile(r"\b(?:percent|per cent)\s+of\b|\b%\s*of\b", re.I)
_PREFIX = re.compile(r"^(?:what(?:'s| is)|how much is|calculate|compute|work out|solve)\s+", re.I)
_NOISE = re.compile(r"\b(?:please|a|an|the answer to|equals?|and)\b", re.I)
_SEPARATORS = re.compile(r"[\s,\-]+")


def _clean(text: str) -> str:
    s = _PREFIX.sub("", (text or "").strip()).rstrip(" ?.!=")
    return _NOISE.sub(" ", _PERCENT.sub(" pcntof ", s))


def _number(tokens: list[str]) -> int | None:
    """['twenty','five'] -> 25, ['one','thousand','five','hundred'] -> 1500."""
    total, current, seen = 0, 0, False
    for tok in tokens:
        if tok.isdigit():                       # "250" stays as it was typed
            current += int(tok); seen = True
        elif tok in UNITS:
            current += UNITS[tok]; seen = True
        elif tok in TENS:
            current += TENS[tok]; seen = True
        elif tok in SCALES:
            scale = SCALES[tok]
            if scale >= 1000:
                total += (current or 1) * scale
                current = 0
            else:
                current = (current or 1) * scale
            seen = True
        else:
            return None
    return total + current if seen else None


def _is_number(atom: str) -> bool:
    return bool(atom) and (atom[0].isdigit() or atom[0] == "(")


def to_expression(text: str) -> str:
    """The arithmetic behind a sentence, or "" when the sentence is not a sum."""
    tokens = [t for t in _SEPARATORS.split(_clean(text).casefold()) if t]
    out: list[str] = []
    pending: list[str] = []

    def flush() -> bool:
        if not pending:
            return True
        value = _number(pending)
        if value is None:
            return False
        out.append(str(value)); pending.clear()
        return True

    def push_implicit() -> None:
        """A fraction directly before a number multiplies: 'half 80'."""
        if not pending and out and out[-1] in FRACTIONS.values():
            out.append("*")

    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in FRACTIONS:
            if not flush():
                return ""
            out.append(FRACTIONS[tok])
            i += 1
            continue
        if tok == "of" and out and (_is_number(out[-1]) or out[-1] in FRACTIONS.values()):
            i += 1                            # "half of 80": the multiply is already implied
            continue
        if tok == "pcntof":
            if not flush() or not out or not _is_number(out[-1]):
                return ""
            out[-1] = f"({out[-1]}/100)"
            out.append("*")                   # "twenty percent of 250" -> (20/100)*250
            i += 1
            continue
        matched = False
        for phrase, symbol in OPERATORS:
            words = phrase.split()
            if tokens[i:i + len(words)] == words:
                if not flush():
                    return ""
                out.append(symbol)
                i += len(words)
                matched = True
                break
        if matched:
            continue
        if tok in UNITS or tok in TENS or tok in SCALES or tok.isdigit():
            push_implicit()
            pending.append(tok)
            i += 1
            continue
        return ""
    if not flush():
        return ""
    expr = "".join(out)
    return expr if any(c.isdigit() for c in expr) and any(c in expr for c in "+-*/") else ""
