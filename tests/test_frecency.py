"""Frecency ranking: the part that decides what you see first."""
import time
from datetime import datetime, timedelta

from pcassistant.core.frecency import boost_for, frecency_score
from pcassistant.core.models import ActionType, Kind, Result, SearchContext
from pcassistant.core.plugin_api import Plugin
from pcassistant.core.router import Router
from pcassistant.core.state import StateStore
from tests.helpers import res

CTX = SearchContext()


# ---- frecency math
def test_no_opens_no_boost():
    assert frecency_score(0, None) == 0.0
    assert boost_for((0, "")) == 0.0


def test_more_opens_more_boost():
    now = time.time()
    iso = datetime.now().isoformat(timespec="seconds")
    assert frecency_score(1, iso, now) < frecency_score(5, iso, now) < frecency_score(20, iso, now)


def test_boost_decays_with_age():
    now = time.time()
    recent = frecency_score(10, datetime.now().isoformat(timespec="seconds"), now)
    month_old = frecency_score(10, (datetime.now() - timedelta(days=30)).isoformat(timespec="seconds"), now)
    year_old = frecency_score(10, (datetime.now() - timedelta(days=365)).isoformat(timespec="seconds"), now)
    assert recent > month_old > year_old > 0


def test_boost_is_capped_and_bounded():
    iso = datetime.now().isoformat(timespec="seconds")
    assert frecency_score(10_000, iso) <= 40 * (1 + 4) * 3.0      # capped at MAX_OPENS, whatever the raw count
    assert frecency_score(40, iso) < 600
    assert frecency_score(1, iso) < 10


def test_unknown_history_earns_no_boost_until_first_fresh_open():
    now = time.time()
    iso = datetime.now().isoformat(timespec="seconds")
    assert frecency_score(5, "not a date", now) < frecency_score(5, iso, now)
    assert frecency_score(5, "", now) == 0.0                      # never recorded = no boost
    assert frecency_score(5, None, now) == 0.0


# ---- router applies frecency once, after the merge
class _Fixed(Plugin):
    def __init__(self, name, rows):
        self.name, self._rows = name, rows

    def search(self, q, ctx):
        return list(self._rows)


def _row(title, score, target):
    return Result(title, Kind.FILE, ActionType.OPEN_PATH, target, score=score)


def test_frecency_breaks_a_tie_in_favour_of_the_used_file():
    a = _row("budget.xlsx", 50.0, r"C:\data\budget.xlsx")
    b = _row("report.pdf", 50.0, r"C:\data\report.pdf")
    r = Router([_Fixed("p1", [a, b])], frecency=lambda rid: 40.0 if "budget" in rid else 0.0)
    assert [x.title for x in r.search("budget", CTX)][:2] == ["budget.xlsx", "report.pdf"]


def test_frecency_none_keeps_plain_score_order():
    a = _row("budget.xlsx", 50.0, r"C:\data\budget.xlsx")
    b = _row("report.pdf", 60.0, r"C:\data\report.pdf")
    r = Router([_Fixed("p1", [a, b])])
    assert [x.title for x in r.search("x", CTX)][0] == "report.pdf"


def test_crashing_frecency_does_not_break_search():
    a = _row("budget.xlsx", 50.0, r"C:\data\budget.xlsx")

    def boom(_rid):
        raise RuntimeError("state blew up")

    r = Router([_Fixed("p1", [a])], frecency=boom)
    assert r.search("budget", CTX)[0].title == "budget.xlsx"


# ---- record_open: used ones float, but never become "recent apps"
def test_record_open_bumps_uses_not_recents(tmp_path):
    st = StateStore(tmp_path / "state.json")
    r = res(r"C:\x\budget.xlsx", "file_search")
    st.record_open(r)
    st.record_open(r)
    assert st.uses(r.id)[0] == 2
    assert st.recents() == []                     # trust hygiene: opens don't make "recents"
