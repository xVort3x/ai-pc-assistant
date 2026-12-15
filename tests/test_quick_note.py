"""The floating quick note window: pure palette logic + offscreen behavior."""
import pytest

from pcassistant.core.notes import NoteStore
from pcassistant.ui.quick_note import ACTIONS, QuickNoteWindow, filter_actions


def test_empty_query_returns_all_actions():
    assert filter_actions("") == list(ACTIONS)


def test_query_matches_label():
    assert filter_actions("new")[0][0] == "new"
    assert any(a[0] == "duplicate" for a in filter_actions("duplicate"))


def test_query_matches_description():
    assert any(a[0] == "copy_all" for a in filter_actions("clipboard"))


def test_query_with_no_match_returns_nothing():
    assert filter_actions("zzzzqqq") == []


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


def _key(w, key, modifiers=None):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    mod = modifiers if modifiers is not None else Qt.KeyboardModifier.NoModifier
    w.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, mod))


def test_typing_autosaves_and_title_follows_the_first_line(qapp, tmp_path):
    store = NoteStore(tmp_path / "notes.db")
    w = QuickNoteWindow(store)
    w.editor.setPlainText("## Groceries\n\n- eggs\n- bread")
    w._save_now()
    assert store.search("eggs")
    assert w.title_lab.text() == "Groceries"
    w.close()


def test_escape_closes_the_palette_first_then_the_window(qapp, tmp_path):
    from PySide6.QtCore import Qt
    store = NoteStore(tmp_path / "notes.db")
    w = QuickNoteWindow(store)
    w.show()
    w._toggle_palette()
    assert w.palette.isVisible()
    _key(w, Qt.Key.Key_Escape)
    assert not w.palette.isVisible() and w.isVisible()
    _key(w, Qt.Key.Key_Escape)
    assert not w.isVisible()
    w.close()


def test_delete_moves_current_note_to_trash_and_opens_the_next(qapp, tmp_path):
    store = NoteStore(tmp_path / "notes.db")
    keep = store.create(body="keep me")
    doomed = store.create(body="delete me")
    w = QuickNoteWindow(store)
    w._open_note(doomed.id, push=False)
    w._delete_current()
    assert doomed.id in {n.id for n in store.view("trashed")}
    assert w._current is not None and w._current.id == keep.id
    assert doomed.id not in {n.id for n in store.view("all")}
    w.close()


def test_ctrl_k_opens_the_palette_and_new_note_action_creates_a_note(qapp, tmp_path):
    from PySide6.QtCore import Qt
    store = NoteStore(tmp_path / "notes.db")
    w = QuickNoteWindow(store)
    before = len(store.notes())          # window creation opens/creates the initial note
    w.show()
    _key(w, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    assert w.palette.isVisible()
    w.palette.list.setCurrentRow(0)          # "New Note"
    w._palette_submit()
    assert not w.palette.isVisible()
    assert len(store.notes()) == before + 1
    w.close()


def test_browser_lists_recent_notes_with_metadata(qapp, tmp_path):
    store = NoteStore(tmp_path / "notes.db")
    store.create(body="hello from the browser")
    w = QuickNoteWindow(store)
    notes = w._browser_notes()
    assert notes and "hello from the browser" in notes[0].body
    w._browser_fill("")
    assert w.browser.list.count() == 1
    w.close()
