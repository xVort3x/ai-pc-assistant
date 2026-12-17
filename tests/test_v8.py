"""v8: Windows commands, the Notes window and clipboard images."""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from pcassistant.core import cmdrun  # noqa: E402
from pcassistant.core.launch_policy import LaunchPolicy, Verdict  # noqa: E402
from pcassistant.core.models import ActionType, Kind, Mode, Result, SearchContext  # noqa: E402
from pcassistant.core.notes import Note, NoteStore  # noqa: E402
from pcassistant.plugins.clipboard import ClipboardPlugin  # noqa: E402
from pcassistant.plugins.notes import NotesPlugin  # noqa: E402
from pcassistant.plugins.run_command import RunCommandPlugin  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

CTX = SearchContext()


@pytest.fixture(scope="module")
def qapp():
    """One QApplication for the module (Qt widgets need it)."""
    app = QApplication.instance() or QApplication([])
    yield app


# ---------------------------------------------------------------- commands
def test_a_known_command_is_recognised():
    hit = cmdrun.detect("ipconfig")
    assert hit and hit[0] == "ipconfig" and hit[1] is not None and hit[1].safe
    assert cmdrun.detect("ping example.com")[1].name == "ping"
    assert cmdrun.detect("dir")[1].builtin


def test_the_run_prefix_runs_anything():
    hit = cmdrun.detect("run format c:")
    assert hit and hit[0] == "format c:" and hit[1] is None


def test_ordinary_words_are_not_commands():
    for q in ("chrome", "hello world", "notes", "2in", "invoice 2417"):
        assert cmdrun.detect(q) is None


def test_the_plugin_offers_the_command():
    rows = RunCommandPlugin().search("ipconfig", CTX)
    assert rows and rows[0].action is ActionType.RUN_COMMAND
    assert rows[0].target == "ipconfig"
    assert "network" in rows[0].subtitle


def test_read_only_commands_run_and_others_ask():
    policy = LaunchPolicy()
    safe = Result("ipconfig", Kind.COMMAND, ActionType.RUN_COMMAND, "ipconfig", source_plugin="run_command")
    assert policy.decide(safe).verdict is Verdict.PASSTHROUGH
    risky = Result("del", Kind.COMMAND, ActionType.RUN_COMMAND, "del x.txt", source_plugin="run_command")
    assert policy.decide(risky).verdict is Verdict.CONFIRM
    foreign = Result("x", Kind.COMMAND, ActionType.RUN_COMMAND, "del x", source_plugin="file_search")
    assert policy.decide(foreign).verdict is Verdict.DENY


def test_the_command_row_does_not_outrank_apps():
    """Typing "code" must still find Visual Studio Code first."""
    from pcassistant.core.router import Router

    class Fake:
        name = "app_launcher"
        modes = frozenset({Mode.APPS})

        def search(self, q, ctx):
            return [Result("Visual Studio Code", Kind.APP, ActionType.LAUNCH, "C:\\vs.lnk", score=95.0)]

    router = Router([Fake(), RunCommandPlugin()])
    rows = router.search("code", CTX)
    assert rows[0].title == "Visual Studio Code"


# ---------------------------------------------------------------- notes
def test_the_sidebar_rows_switch_the_view(qapp, tmp_path):
    """All / Favorites / Archived / Trashed must be clickable."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from pcassistant.ui.notes_panel import NotesPanel

    store = NoteStore(tmp_path / "notes.json")
    store.create(body="a note")
    panel = NotesPanel(store)
    panel.show()
    QApplication.processEvents()
    for view in ("favorites", "archived", "trashed", "all"):
        QTest.mouseClick(panel.side_rows[view], Qt.MouseButton.LeftButton)
        QApplication.processEvents()
        assert panel._view == view
        assert panel.side_rows[view]._active is True
    panel.close()


def test_the_window_buttons_exist(qapp, tmp_path):
    from pcassistant.ui.notes_panel import NotesPanel

    panel = NotesPanel(NoteStore(tmp_path / "notes.json"))
    for button in (panel.min_btn, panel.max_btn, panel.close_btn):
        assert button.icon().isNull() is False
    assert panel.close_btn.toolTip() == "Close"
    panel.close()


def test_the_notes_window_really_floats(qapp, tmp_path):
    """It stays above the other apps, it can be resized, and it can be let go."""
    from PySide6.QtCore import Qt
    from pcassistant.ui.notes_panel import MIN_H, MIN_W, NotesPanel

    panel = NotesPanel(NoteStore(tmp_path / "notes.json"))
    try:
        assert panel.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
        assert panel.float_btn.isChecked() and panel.float_btn.toolTip() == "Keep the window on top"
        assert (panel.minimumWidth(), panel.minimumHeight()) == (MIN_W, MIN_H)
        panel.resize(1000, 640)
        assert panel.size().width() == 1000                   # it is not a fixed-size window
        panel._toggle_float()
        assert not (panel.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        assert not panel.float_btn.isChecked()
        panel._toggle_float()
        assert panel.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    finally:
        panel.close()


def test_the_notes_window_remembers_where_it_was(qapp, tmp_path):
    from pcassistant.core.settings import SettingsStore
    from pcassistant.ui.notes_panel import NotesPanel

    store = SettingsStore(tmp_path / "settings.json")
    panel = NotesPanel(NoteStore(tmp_path / "notes.json"), store)
    again = None
    try:
        panel.setGeometry(40, 60, 1000, 640)
        panel._persist_state()
        assert store.value.notes_geometry == "40,60,1000,640"
        assert store.value.notes_float is True
        again = NotesPanel(NoteStore(tmp_path / "notes.json"), store)
        assert again.geometry() == panel.geometry()           # it reopens where it was left
    finally:
        panel.close()
        if again is not None:
            again.close()


def test_notes_are_stored_pinned_and_deleted(tmp_path):
    store = NoteStore(tmp_path / "notes.json")
    note = store.create(body="# Shopping\nMilk, bread")
    assert note.display_title == "Shopping"
    assert store.search("milk")[0].id == note.id
    store.toggle_pin(note.id)
    assert store.get(note.id).pinned is True
    assert store.search("")[0].id == note.id          # pinned notes come first
    assert store.delete(note.id) is True
    assert store.notes() == []


def test_notes_survive_a_restart(tmp_path):
    path = tmp_path / "notes.json"
    store = NoteStore(path)
    store.create(title="Idea", body="a thought")
    again = NoteStore(path)
    assert again.notes() and again.notes()[0].body == "a thought"


def test_the_notes_plugin_finds_notes():
    store = NoteStore()
    store.create(body="buy milk")
    plugin = NotesPlugin(store)
    hits = plugin.search("milk", CTX)
    assert hits and hits[0].title == "buy milk"
    assert hits[0].action is ActionType.OPEN_NOTES
    assert hits[0].details.get("note_id")
    assert plugin.search("notes", CTX) == []      # no note body matches; no open row from this plugin
    store.create(body="project notes")
    rows = plugin.search("notes", CTX)
    assert rows and all(r.details.get("note_id") for r in rows)


def test_the_note_display_title_falls_back_to_untitled():
    assert Note(body="").display_title == "Untitled"
    assert Note(body="   \n\n").display_title == "Untitled"


# ---------------------------------------------------------------- clipboard images
def test_a_copied_picture_becomes_a_previewable_row(tmp_path):
    from pcassistant.core.clipboard import ClipboardHistory
    history = ClipboardHistory(tmp_path / "clip.json")
    png = tmp_path / "shot.png"
    png.write_bytes(b"\x89PNG")
    history.add_image(str(png), "Clipboard image")
    rows = ClipboardPlugin(history).search("clip", CTX)
    assert rows and rows[0].kind is Kind.FILE
    assert rows[0].target == str(png)
    assert rows[0].details.get("image") is True


def test_the_clipboard_history_keeps_images_across_a_restart(tmp_path):
    from pcassistant.core.clipboard import ClipboardHistory
    path = tmp_path / "clip.json"
    ClipboardHistory(path).add_image("C:/tmp/a.png", "an image")
    again = ClipboardHistory(path)
    assert again.items()[0].image == "C:/tmp/a.png"
