"""Currency rates: open.er-api.com (no key, includes KES), cached on disk, refreshed at most daily.

Attribution is required by the provider: the result row shows "Rates by Exchange Rate API".
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)
URL = "https://open.er-api.com/v6/latest/USD"
TTL = 24 * 3600
RETRY_AFTER = 600          # after a failed fetch, wait 10 min (the provider asks for gentle use)

ALIASES = {"dollar": "USD", "dollars": "USD", "usd": "USD", "bucks": "USD", "euro": "EUR", "euros": "EUR",
           "pound": "GBP", "pounds": "GBP", "quid": "GBP", "sterling": "GBP", "yen": "JPY", "rupee": "INR", "rupees": "INR",
           "shilling": "KES", "shillings": "KES", "ksh": "KES", "kshs": "KES", "naira": "NGN", "rand": "ZAR",
           "yuan": "CNY", "rmb": "CNY", "franc": "CHF", "francs": "CHF", "dirham": "AED", "dirhams": "AED",
           "peso": "MXN", "pesos": "MXN", "real": "BRL", "reais": "BRL", "lira": "TRY", "won": "KRW", "baht": "THB",
           "ugx": "UGX", "tzs": "TZS", "rwf": "RWF", "cedi": "GHS", "cedis": "GHS"}
SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "₹": "INR", "₦": "NGN", "₩": "KRW", "KSh": "KES"}


def default_fetch(timeout: float = 4.0) -> dict:
    req = urllib.request.Request(URL, headers={"User-Agent": "AI-PC-Assistant/0.2"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


class RateCache:
    def __init__(self, path: Path | None = None, fetch: Callable[[], dict] = default_fetch,
                 now: Callable[[], float] = time.time):
        self._path, self._fetch, self._now = path, fetch, now
        self._lock = threading.Lock()
        self.rates: dict[str, float] = {}
        self.fetched = 0.0
        self.provider_updated = 0.0
        self._failed_at = 0.0
        self._refreshing = False
        if path and path.exists():
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
                self.rates, self.fetched = d["rates"], d["fetched"]
                self.provider_updated = d.get("updated", 0.0)
            except Exception:
                log.exception("rates cache unreadable")

    @property
    def stale(self) -> bool:
        return not self.rates or self._now() - self.fetched >= TTL

    def _do_fetch(self) -> bool:
        try:
            d = self._fetch()
            rates = d["rates"]
            if d.get("result", "success") != "success" or not isinstance(rates, dict) or "USD" not in rates:
                raise ValueError("unexpected response")
        except Exception as e:
            log.warning("rate fetch failed: %s", e)
            self._failed_at = self._now()
            return False
        with self._lock:
            self.rates = {k.upper(): float(v) for k, v in rates.items() if isinstance(v, (int, float)) and v > 0}
            self.fetched, self.provider_updated = self._now(), float(d.get("time_last_update_unix", 0) or 0)
        if self._path:
            try:
                tmp = self._path.with_suffix(".tmp")
                tmp.write_text(json.dumps({"rates": self.rates, "fetched": self.fetched, "updated": self.provider_updated}),
                               encoding="utf-8")
                os.replace(tmp, self._path)
            except OSError:
                log.exception("couldn't write rates cache")
        return True

    def ensure(self) -> bool:
        """True when some rates are available. Blocks only when there's nothing cached at all; a stale
        cache is used immediately while a background refresh runs."""
        if not self.stale:
            return True
        if self._failed_at and self._now() - self._failed_at < RETRY_AFTER:
            return bool(self.rates)
        if not self.rates:
            return self._do_fetch()
        if not self._refreshing:
            self._refreshing = True

            def bg():
                try:
                    self._do_fetch()
                finally:
                    self._refreshing = False
            threading.Thread(target=bg, daemon=True, name="rates").start()
        return True

    def code_for(self, text: str) -> str | None:
        t = text.strip()
        for sym, code in SYMBOLS.items():
            if t == sym:
                return code
        low = t.lower().rstrip(".")
        if low in ALIASES:
            return ALIASES[low]
        up = t.upper()
        return up if len(up) == 3 and up.isalpha() and up in self.rates else None

    def rate(self, src: str, dst: str) -> float:
        return self.rates[dst] / self.rates[src]

    def as_of(self) -> str:
        ts = self.provider_updated or self.fetched
        return datetime.fromtimestamp(ts).strftime("%d %b") if ts else ""
