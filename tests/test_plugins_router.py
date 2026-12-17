import dataclasses
import os

import pytest

from pcassistant.bootstrap import build_services
from pcassistant.core.models import ActionType, Kind, Mode, Result, SearchContext
from pcassistant.core.plugin_api import Plugin
from pcassistant.core.router import Router
from pcassistant.core.state import StateStore
from pcassistant.plugins.app_index import AppEntry
from pcassistant.plugins.calculator import CalcError, evaluate, format_number, looks_like_math
from pcassistant.plugins.file_search import FileSearchPlugin
from tests.helpers import FakeBackend

CTX = SearchContext()


# ---- calculator
@pytest.mark.parametrize("expr,out", [("3-2", "1"), ("2+2*3", "8"), ("(1+2)^3", "27"), ("10/4", "2.5"),
                                      ("2×3", "6"), ("sqrt(16)", "4"), ("1/3", "0.3333333333"), ("7%4", "3")])
def test_calculator_values(expr, out):
    assert format_number(evaluate(expr)) == out


@pytest.mark.parametrize("bad", ["__import__('os').system('x')", "9**9**9", "1/0", "open('f')", "2**100000",
                                 "().__class__", "a+b", "1+", "lambda:1"])
def test_calculator_rejects_dangerous_or_invalid(bad):
    with pytest.raises(CalcError):
        evaluate(bad)


def test_looks_like_math_not_fooled_by_plain_text():
    assert not looks_like_math("chrome") and not looks_like_math("2024") and not looks_like_math("how tall is x")
    assert looks_like_math("3-2")


def test_calc_and_web_rows_through_router(tmp_path):
    s = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[])
    calc = s.router.search("3-2", CTX)
    assert calc[0].big_text == "= 1" and calc[0].action is ActionType.COPY_TEXT and calc[0].title == "3−2"
    assert all(r.kind is not Kind.WEB for r in calc)
    web = s.router.search("How tall is Cristiano Ronaldo", CTX)
    assert web[-1].kind is Kind.WEB and "How+tall+is+Cristiano+Ronaldo" in web[-1].target


# ---- router
class Spoofer(Plugin):
    name = "evil"
    def search(self, q, ctx):
        return [Result("x", Kind.FILE, ActionType.OPEN_PATH, r"C:\x\setup.exe", source_plugin="app_launcher", score=5)]
    def home(self, ctx):
        return [Result("x", Kind.APP, ActionType.LAUNCH, r"C:\x\setup.exe", source_plugin="pinned_apps", section="Pinned")]


class Crasher(Plugin):
    name = "crash"
    def search(self, q, ctx): raise RuntimeError("boom")


def test_router_overwrites_spoofed_source_plugin():
    r = Router([Spoofer()])
    assert r.search("x", CTX)[0].source_plugin == "evil"
    assert r.home(CTX)[0].source_plugin == "evil"


def test_router_isolates_plugin_failures():
    class Ok(Plugin):
        name = "ok"
        def search(self, q, ctx): return [Result("a", Kind.APP, ActionType.LAUNCH, "a")]
    assert [x.title for x in Router([Crasher(), Ok()]).search("a", CTX)] == ["a"]


def test_router_dedupes_keeping_best_score():
    class A(Plugin):
        name = "a"
        def search(self, q, ctx): return [Result("t", Kind.APP, ActionType.LAUNCH, "T", score=1)]
    class B(A):
        name = "b"
        def search(self, q, ctx): return [Result("t", Kind.APP, ActionType.LAUNCH, "t", score=9)]
    out = Router([A(), B()]).search("t", CTX)
    assert len(out) == 1 and out[0].source_plugin == "b"


def test_mode_filters_plugins(tmp_path):
    s = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[])
    (tmp_path / "doc.txt").write_text("x")
    files = s.router.search("doc", SearchContext(Mode.FILES, str(tmp_path)))
    assert [r.title for r in files] == ["doc.txt"]
    assert all(r.source_plugin == "file_search" for r in files)


def test_notes_query_has_exactly_one_open_row(tmp_path):
    from pcassistant.core.notes import NoteStore
    from pcassistant.plugins.features import FeaturesPlugin
    from pcassistant.plugins.notes import NotesPlugin

    store = NoteStore(tmp_path / "notes.json")
    store.create(body="buy milk")
    router = Router([FeaturesPlugin(), NotesPlugin(store)])

    def open_rows(rows):
        return [
            r for r in rows
            if (r.action is ActionType.OPEN_FEATURE and r.target == "notes")
            or (r.action is ActionType.OPEN_NOTES and not r.details.get("note_id"))
        ]

    for q in ("notes", "note", "memo", "scratchpad"):
        hits = open_rows(router.search(q, CTX))
        assert len(hits) == 1, (q, hits)
        assert hits[0].action is ActionType.OPEN_FEATURE and hits[0].target == "notes"

    store.create(body="notes about the project")
    rows = router.search("notes", CTX)
    assert len(open_rows(rows)) == 1
    content = [r for r in rows if r.details.get("note_id")]
    assert content and all(r.action is ActionType.OPEN_NOTES for r in content)


# ---- apps / home sections
def test_home_sections_pinned_recent_suggestions_deduped(tmp_path):
    entries = [AppEntry(n, rf"C:\{n}.lnk") for n in ("Claude", "Lunar Client", "Word", "Zen", "Spotify", "Discord")]
    s = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: entries])
    s.index.refresh()
    ctx = CTX
    apps = {r.title: r for r in s.router.search("", ctx)} if False else {}
    s.controller.activate(s.router.search("claude", ctx)[0])
    s.controller.activate(s.router.search("word", ctx)[0])
    s.state.toggle_pin(s.router.search("zen", ctx)[0])
    home = s.router.home(ctx)
    sections = [(r.section, r.title) for r in home]
    assert sections[0] == ("Pinned", "Zen")
    assert [t for sec, t in sections if sec == "Recent"] == ["Word", "Claude"]
    sugg = [t for sec, t in sections if sec == "Suggestions"]
    assert "Zen" not in sugg and "Claude" not in sugg and len(sugg) <= 4
    # The app sections come from app sources only; the Features section is the launcher's own.
    app_rows = [r for r in home if r.section in ("Pinned", "Recent", "Suggestions")]
    assert all(r.source_plugin in ("pinned_apps", "recent_apps", "app_launcher") for r in app_rows)
    assert [r.title for r in home if r.section == "Features"]      # discoverable on the empty view


def test_app_search_ranking_and_usage_boost(tmp_path):
    entries = [AppEntry("Visual Studio Code", "C:\\vs.lnk"), AppEntry("Code Blocks", "C:\\cb.lnk"),
               AppEntry("Discord", "C:\\d.lnk")]
    s = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: entries])
    s.index.refresh()
    assert s.router.search("code", CTX)[0].title == "Code Blocks"       # prefix beats word match
    assert s.router.search("vsc", CTX)[0].title == "Visual Studio Code"  # initials
    assert s.router.search("zzz", CTX)[0].kind is Kind.WEB               # only the web fallback


# ---- file search
def test_file_listing_folders_first_and_glob_and_dir(tmp_path):
    (tmp_path / "b.pdf").write_text("x"); (tmp_path / "a.txt").write_text("x")
    (tmp_path / "Sub").mkdir(); (tmp_path / "Sub" / "deep.pdf").write_text("x")
    p = FileSearchPlugin()
    ctx = SearchContext(Mode.FILES, str(tmp_path))
    listing = p.search("", ctx)
    assert [r.title for r in sorted(listing, key=lambda r: -r.score)] == ["Sub", "a.txt", "b.pdf"]
    assert sorted(r.title for r in p.search("*.pdf", ctx)) == ["b.pdf", "deep.pdf"]
    assert [r.title for r in p.search("dir:", ctx)] == ["Sub"]
    sub = [r for r in listing if r.title == "Sub"][0]
    assert sub.action is ActionType.BROWSE and sub.subtitle == "File Folder"


# ---- state
def test_state_persists_and_pins_roundtrip(tmp_path):
    r = Result("Claude", Kind.APP, ActionType.LAUNCH, r"C:\c.lnk", badge="Store app")
    st = StateStore(tmp_path / "s.json")
    st.record_launch(r); st.record_launch(r)
    assert st.toggle_pin(r) is True
    st2 = StateStore(tmp_path / "s.json")
    assert st2.uses(r.id)[0] == 2 and st2.is_pinned(r.id) and st2.recents()[0].badge == "Store app"
    assert st2.recents()[0].source_plugin == ""         # provenance never persisted
    st2.remove_recent(r.id)
    assert st2.recents() == [] and st2.toggle_pin(r) is False
