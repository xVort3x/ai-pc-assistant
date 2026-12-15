"""Frecency: how often *and* how recently something is used.

The launcher already records launches in ``StateStore.uses``; this module turns
that into a small ranking boost.  The boost is bounded on purpose: it nudges
near-ties, it never outranks a better fuzzy match on the name.
"""
from __future__ import annotations

import math
import time
from datetime import datetime

HALF_LIFE_DAYS = 14.0
MAX_OPENS = 40          # beyond this the boost stops growing
BOOST = 3.0             # points per effective open (small vs. fuzzy scores)


def _days_since(last_used: str | float | None, now: float) -> float:
    ts: float | None = None
    if isinstance(last_used, (int, float)):
        ts = float(last_used)
    elif last_used:
        try:
            ts = datetime.fromisoformat(str(last_used)).timestamp()
        except ValueError:
            ts = None
    if ts is None:
        return 10**6                      # unknown history: no recency credit
    return max(0.0, (now - ts) / 86400.0)


def frecency_score(opens: int, last_used: str | float | None, now: float | None = None) -> float:
    """Boost points for a result with ``opens`` recorded opens."""
    if opens <= 0:
        return 0.0
    now = time.time() if now is None else now
    days = _days_since(last_used, now)
    return min(opens, MAX_OPENS) * (1.0 + math.log1p(min(opens, MAX_OPENS))) * (0.5 ** (days / HALF_LIFE_DAYS)) * BOOST


def boost_for(uses: tuple[int, str], now: float | None = None) -> float:
    """The boost for one entry of ``StateStore.uses()``."""
    opens, last = uses
    return frecency_score(opens, last, now)
