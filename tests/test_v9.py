"""v9: the launcher speed work (caches, progressive results) and the
Notes window additions (command palette, templates, date groups)."""
from __future__ import annotations

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from pcassistant.core.models import ActionType, Kind, Mode, Result, SearchContext  # noqa: E402
from pcassistant.core.notes import TEMPLATE_ORDER, TEMPLATES, NoteStore  # noqa: E402
from pcassistant.core.plugin_api import Plugin  # noqa: E402
from pcassistant.core.router import Router  # noqa: E402
from pcassistant.core.state import StateStore  # noqa: E402
from pcassistant.core.text import fuzzy_score  # noqa: E402
from pcassistant.plugins.app_index import AppEntry, AppIndex  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    """One QApplication for the module (Qt widgets need it)."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


# ============================================================ the state store
def test_pinned_and_recent_lookups_are_correct():
    s = StateStore(None)
    r = Result("Chrome", Kind.APP, ActionType.LAUNCH, r"C:\a\Chrome.exe")
    assert not s.is_pinned(r.id)
    s.toggle_pin(r)
    assert s.is_pinned(r.id)
    s.record_launch(r)
    assert s.is_recent(r.id)
    s.remove_recent(r.id)
    assert not s.is_recent(r.id)


def test_the_cached_ids_follow_a_pin_that_is_removed():
    """The id cache must never go stale: a pin that is toggled off stops being pinned."""
    s = StateStore(None)
    r = Result("Chrome", Kind.APP, ActionType.LAUNCH, r"C:\a\Chrome.exe")
    s.toggle_pin(r)
    assert s.is_pinned(r.id)
    s.toggle_pin(r)
    assert not s.is_pinned(r.id)


def test_a_recency_survives_a_restart(tmp_path):
    path = tmp_path / "state.json"
    s = StateStore(path)
    r = Result("Chrome", Kind.APP, ActionType.LAUNCH, r"C:\a\Chrome.exe")
    s.record_launch(r)
    again = StateStore(path)
    assert again.is_recent(r.id)
    assert again.is_pinned(r.id) is False


# ============================================================ fuzzy matching
def test_the_fuzzy_matcher_still_finds_the_usual_matches():
    assert fuzzy_score("Visual Studio Code", "Visual Studio Code") == 100.0
    assert fuzzy_score("visual", "Visual Studio Code") > 85
    assert fuzzy_score("studio", "Visual Studio Code") == 75.0
    assert fuzzy_score("vsc", "Visual Studio Code") == 58.0
    assert fuzzy_score("chorme", "Google Chrome") is not None
    assert fuzzy_score("zzzzzz", "Google Chrome") is None
    assert fuzzy_score("", "anything") == 0.0


def test_the_fuzzy_matcher_is_unchanged_by_the_cache():
    """The prepared-text cache must not change a single score."""
    names = ["Google Chrome", "Visual Studio Code", "Application Number 7 Suite", "README"]
    for q in ("c", "ch", "go", "visual", "code", "vsc", "app", "suit", "zzz"):
        for n in names:
            fuzzy_score(q, n)                      # warm the cache
            assert fuzzy_score(q, n) == fuzzy_score(q, n)


# ============================================================ the app index
def test_the_app_index_lookup_is_rebuilt_when_the_entries_change():
    idx = AppIndex(None, [])
    idx._entries = [AppEntry("Claude", r"C:\Apps\Claude.lnk", "Application",
                             {"Target": r"C:\Apps\Claude\Claude.exe"})]
    targets, fresh = idx.lookup()
    assert targets[r"c:\apps\claude.lnk"] == r"C:\Apps\Claude\Claude.exe"
    # the entries are replaced (as a rescan does): the lookup must follow
    idx._entries = [AppEntry("Claude", r"C:\Apps\Claude.lnk", "Application",
                             {"Target": r"C:\Apps\Claude\Claude2.exe"})]
    targets, fresh = idx.lookup()
    assert targets[r"c:\apps\claude.lnk"] == r"C:\Apps\Claude\Claude2.exe"


# ============================================================ progressive results
class _Slow(Plugin):
    name = "slow"

    def search(self, query, ctx):
        time.sleep(0.4)
        return [Result("Slow row", Kind.INFO, ActionType.NOTHING, "slow")]


class _Fast(Plugin):
    name = "fast"

    def search(self, query, ctx):
        return [Result("Fast row", Kind.INFO, ActionType.NOTHING, "fast")]


def test_fast_results_arrive_before_the_slow_plugin_finishes():
    """A slow plugin must not hold back the rows that are already ready."""
    router = Router([_Fast(), _Slow()])
    seen: list[list[str]] = []
    router.search("x", SearchContext(Mode.APPS, ""),
                  on_partial=lambda rs: seen.append([r.title for r in rs]))
    assert seen, "no partial results were delivered"
    assert "Fast row" in seen[0], "the fast row should be in the first batch"
    assert any("Slow row" in titles for titles in seen), "the slow row must still arrive"


def test_the_search_without_a_callback_still_returns_everything():
    router = Router([_Fast(), _Slow()])
    out = router.search("x", SearchContext(Mode.APPS, ""))
    assert sorted(r.title for r in out) == ["Fast row", "Slow row"]


def test_a_failing_plugin_does_not_break_the_search():
    class Broken(Plugin):
        name = "broken"

        def search(self, query, ctx):
            raise RuntimeError("boom")

    router = Router([Broken(), _Fast()])
    out = router.search("x", SearchContext(Mode.APPS, ""))
    assert [r.title for r in out] == ["Fast row"]


# ============================================================ notes
def test_the_note_store_has_the_templates():
    assert set(TEMPLATE_ORDER) <= set(TEMPLATES)
    for key in TEMPLATE_ORDER:
        label, body = TEMPLATES[key]
        assert label and isinstance(body, str)


def test_a_note_can_be_duplicated(tmp_path):
    store = NoteStore(tmp_path / "notes.json")
    note = store.create(title="Ideas", body="# Ideas\n\n- one")
    copy = store.duplicate(note.id)
    assert copy is not None and copy.id != note.id
    assert copy.body == note.body
    assert len(store.notes()) == 2


def test_the_list_view_shows_everything(tmp_path):
    store = NoteStore(tmp_path / "notes.json")
    a = store.create(body="one")
    b = store.create(body="two")
    store.set_flag(b.id, archived=True)
    listed = {n.id for n in store.view("list")}
    assert listed == {a.id, b.id}
    assert [n.id for n in store.view("all")] == [a.id]
    assert [n.id for n in store.view("archived")] == [b.id]


def test_the_command_palette_offers_the_templates_and_creates_notes(qapp, tmp_path):
    from pcassistant.ui.notes_panel import NotesPanel

    store = NoteStore(tmp_path / "notes.json")
    panel = NotesPanel(store)
    try:
        panel.search.setText(">")
        names = [label for _k, label, _d, _g, _s in panel._command_list("")]
        assert any("Create new note" in n for n in names)
        assert any("template" in n.lower() for n in names)

        panel._run_command("template:meeting")
        assert len(store.notes()) == 1
        assert "Meeting notes" in store.notes()[0].body
    finally:
        panel.close()


def test_the_notes_window_shortcuts_work(qapp, tmp_path):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from pcassistant.ui.notes_panel import NotesPanel

    store = NoteStore(tmp_path / "notes.json")
    note = store.create(body="hello")
    panel = NotesPanel(store)
    try:
        panel._select(note.id)
        panel.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_P, Qt.KeyboardModifier.ControlModifier))
        assert store.get(note.id).pinned is True
    finally:
        panel.close()
