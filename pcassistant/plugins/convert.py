"""Unit, currency and time-zone conversion rows (sit next to the calculator)."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Callable

from ..convert import currency as cur, timez, units
from ..core.models import ActionType, Kind, Result, SearchContext
from ..core.plugin_api import Plugin

_NUM = re.compile(r"^\s*(?P<sym>[$€£¥₹₦₩]|KSh)?\s*(?P<num>[-+]?\d[\d,]*(?:\.\d+)?|[-+]?\.\d+)(?P<gap>\s*)(?P<rest>.*)$", re.I)
_CONNECTORS = {"in", "to", "into", "as", "=", "->", "→"}


def _split(rest_tokens: list[str]):
    """Yield (from_text, to_text) for every connector position (handles the unit 'in' = inches)."""
    for i, tok in enumerate(rest_tokens):
        if tok.lower() in _CONNECTORS and 0 < i < len(rest_tokens) - 1:
            yield " ".join(rest_tokens[:i]), " ".join(rest_tokens[i + 1:])


def _num(s: str) -> float | None:
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


class ConvertPlugin(Plugin):
    name = "convert"

    MAJOR = frozenset({"USD", "EUR", "GBP", "JPY", "CNY", "INR", "AED", "ZAR", "UGX", "TZS", "CAD", "AUD", "CHF", "SAR", "NGN"})

    def __init__(self, rates: cur.RateCache, now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
                 home_currency: Callable[[], str] = lambda: "KES"):
        self.rates, self._now, self.home_currency = rates, now, home_currency

    def search(self, query: str, ctx: SearchContext) -> list[Result]:
        q = query.strip()
        if len(q) < 2:
            return []
        for fn in (self._time, self._amount):
            r = fn(q)
            if r:
                return [r]
        return []

    # ------------------------------------------------------------------ time zones
    def _time(self, q: str) -> Result | None:
        if not re.search(r"\d|noon|midnight|\bnow\b|\btime\b", q, re.I):
            return None
        a = timez.answer(q, now=self._now())
        if not a:
            return None
        return Result(title=a.expr, subtitle=a.detail, kind=Kind.CALC, action=ActionType.COPY_TEXT, target=a.copy,
                      big_text=f"= {a.big}", score=1000.0)

    # ------------------------------------------------------------------ units + currency
    def _amount(self, q: str) -> Result | None:
        m = _NUM.match(q)
        if not m:
            return None
        value = _num(m.group("num"))
        if value is None:
            return None
        tokens = m.group("rest").split()
        sym = m.group("sym")
        # "2in" (glued) is a measurement, "2 in" is a word: remember which one it was.
        attached = bool(m.group("rest")) and not m.group("gap")
        # allow "100usd to kes" / "5km in miles" (unit glued to the number is already in `rest`)
        for left, right in _split(tokens):
            if sym and not left:
                left = sym
            r = self._try_units(q, value, left, right) or self._try_currency(q, value, left or (sym or ""), right)
            if r:
                return r
        if sym and tokens:                           # "$100 to kes"
            for left, right in _split([sym] + tokens):
                r = self._try_currency(q, value, left, right)
                if r:
                    return r
        return self._defaults(q, value, sym, tokens, attached)

    # ------------------------------------------------------------------ no target given: use my defaults
    def _defaults(self, q: str, value: float, sym: str | None, tokens: list[str],
                  attached: bool = False) -> Result | None:
        text = " ".join(tokens)
        if text:
            pair = units.default_target(text, attached=attached and len(tokens) == 1)
            if pair:
                return self._try_units(q, value, text, pair[1].key)
        code = None
        if sym and not tokens:
            code = self.rates.code_for(sym) if self.rates.ensure() else None
        elif len(tokens) == 1 and tokens[0].upper() in self.MAJOR:
            code = tokens[0].upper()
        home = (self.home_currency() or "KES").upper()
        if code and code != home:
            return self._try_currency(q, value, code, home)
        return None

    def _try_units(self, q: str, value: float, left: str, right: str) -> Result | None:
        a, b = units.lookup(left), units.lookup(right)
        if not a or not b or a.dim != b.dim:
            return None
        try:
            out = units.convert(value, a, b)
            text = units.fmt(out)
        except units.ConversionError:
            return None
        return Result(title=f"{units.fmt(value)} {a.label} → {b.label}", subtitle="", kind=Kind.CALC,
                      action=ActionType.COPY_TEXT, target=text, big_text=f"= {text} {b.label}", score=1000.0)

    def _try_currency(self, q: str, value: float, left: str, right: str) -> Result | None:
        if not (2 <= len(left) <= 12 and 2 <= len(right) <= 12 or left in cur.SYMBOLS):
            return None
        if not self.rates.ensure():
            return None
        a, b = self.rates.code_for(left), self.rates.code_for(right)
        if not a or not b:
            return None
        rate = self.rates.rate(a, b)
        out = value * rate
        text = f"{out:.2f}"
        pretty = f"{out:,.2f}"
        when = self.rates.as_of()
        sub = f"1 {a} = {rate:,.4g} {b} · Rates by Exchange Rate API" + (f" · {when}" if when else "")
        return Result(title=f"{value:,g} {a} → {b}", subtitle=sub, kind=Kind.CALC, action=ActionType.COPY_TEXT,
                      target=text, big_text=f"= {pretty} {b}", score=1000.0, details={"attribution": "https://www.exchangerate-api.com"})
