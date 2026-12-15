"""v7: snippets, app shortcuts, clipboard summon and the separate confirmation window."""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QKeySequence  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pcassistant.bootstrap import build_services  # noqa: E402
from pcassistant.core.models import ActionType, Kind, Mode, Result, SearchContext  # noqa: E402
from pcassistant.core.settings import DEFAULT_MODEL, Settings  # noqa: E402
from pcassistant.core.shortcuts import AppShortcut, duplicate_hotkeys, shortcuts_from  # noqa: E402
from pcassistant.core.snippets import (Snippet, expand_tokens, find_exact, match_suffix,  # noqa: E402
                                       snippets_from)
from pcassistant.plugins.app_index import AppEntry  # noqa: E402
from pcassistant.plugins.snippets import SnippetsPlugin  # noqa: E402
from pcassistant.ui.main_window import LauncherWindow  # noqa: E402
from tests.helpers import FakeBackend, builtin_preview  # noqa: E402

APPS = [AppEntry("Claude", r"C:\Apps\Claude.lnk", "Application", {"Path": r"C:\Apps\Claude.lnk"})]


@pytest.fixture(scope="module")
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


@pytest.fixture
def ui(qapp, tmp_path):
    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: APPS])
    svc.index.refresh()
    builtin_preview(svc)
    roots = {n: str(tmp_path) for n in ("Home", "Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    yield w, svc
    w.details.close(); w.close()


# ---------------------------------------------------------------- model default
def test_default_model_is_gemini_36_and_old_defaults_upgrade():
    assert DEFAULT_MODEL == "gemini-3.6-flash"
    assert Settings().sanitized().gemini_model == DEFAULT_MODEL
    for old in ("gemini-3.5-flash-lite", "gemini-3.5-flash"):
        assert Settings(gemini_model=old).sanitized().gemini_model == DEFAULT_MODEL
    assert Settings(gemini_model="gemini-custom").sanitized().gemini_model == "gemini-custom"


# ---------------------------------------------------------------- snippets
def test_snippet_matching_and_dynamic_tokens():
    snippets = [Snippet(";eml", "me@example.com", "E-mail"), Snippet(";sig", "Best,\nKian", "Sign-off")]
    assert find_exact(";EML", snippets) == snippets[0]
    assert find_exact(";eml ", snippets) is None
    assert match_suffix("hello ;eml", snippets) == snippets[0]
    assert match_suffix("hello ;em", snippets) is None
    assert expand_tokens("Today is {date}") != "Today is {date}"
    assert expand_tokens("{date} {time}") .count("/") == 2


def test_snippets_are_sanitised_and_duplicates_are_dropped():
    raw = [{"trigger": ";eml", "value": "a@b.c"}, {"trigger": " ;eml ", "value": "second"},
           {"trigger": "", "value": "ignored"}, {"trigger": ";x", "value": "kept"}]
    out = snippets_from(raw)
    assert [s.trigger for s in out] == [";eml", ";x"]
    assert out[0].value == "a@b.c"


def test_snippets_plugin_shows_the_expanded_value():
    plugin = SnippetsPlugin(raw=[{"trigger": ";eml", "value": "me@example.com", "label": "E-mail"}])
    row = plugin.search(";eml", SearchContext())[0]
    assert row.kind is Kind.CLIPBOARD and row.target == "me@example.com"
    assert row.details["snippet"] == ";eml"
    assert plugin.search("eml", SearchContext()) == []
    empty = SnippetsPlugin(raw=[{"trigger": ";blank", "value": ""}]).search(";blank", SearchContext())[0]
    assert empty.action.value == "open_settings"


def test_snippet_expands_in_the_launcher_and_copies(ui):
    w, svc = ui
    w._expand_snippet(Snippet(";eml", "me@example.com", "E-mail"))
    assert w.edit.text() == "me@example.com"
    assert QApplication.clipboard().text() == "me@example.com"
    assert svc.clipboard is not None and any(item.text == "me@example.com" for item in svc.clipboard.items())


# ---------------------------------------------------------------- app shortcuts
def test_app_shortcuts_are_sanitised_and_duplicate_hotkeys_are_reported():
    raw = [{"name": "Editor", "target": r"C:\Apps\ed.exe", "hotkey": "Ctrl+Alt+E"},
           {"name": "Dup", "target": r"C:\Apps\other.exe", "hotkey": "ctrl+alt+e"},
           {"name": "Bad", "target": r"C:\Apps\bad.exe", "hotkey": "not-a-key"},
           {"name": "", "target": "", "hotkey": "Ctrl+Alt+X"}]
    out = shortcuts_from(raw)
    assert [s.name for s in out] == ["Editor"]
    assert duplicate_hotkeys(raw) == ["ctrl+alt+e"]
    assert AppShortcut.from_dict({"target": "x", "hotkey": "K"}) is None


def test_settings_roundtrip_keeps_shortcuts_snippets_and_clipboard_hotkey(tmp_path):
    from pcassistant.core.settings import SettingsStore
    store = SettingsStore(tmp_path / "settings.json")
    store.update(Settings(clipboard_hotkey="ctrl+alt+v",
                          app_shortcuts=[{"name": "Editor", "target": r"C:\ed.exe", "hotkey": "Ctrl+Alt+E"}],
                          snippets=[{"trigger": ";eml", "value": "me@example.com", "label": "E-mail"}],
                          expand_snippets_globally=False))
    again = SettingsStore(tmp_path / "settings.json").value
    assert again.clipboard_hotkey == "Ctrl+Alt+V"
    assert again.app_shortcuts == [{"name": "Editor", "target": r"C:\ed.exe", "hotkey": "Ctrl+Alt+E"}]
    assert again.snippets == [{"trigger": ";eml", "value": "me@example.com", "label": "E-mail"}]
    assert again.expand_snippets_globally is False


def test_settings_dialog_exposes_shortcut_and_snippet_rows(qapp, tmp_path):
    from pcassistant.core.settings import SettingsStore
    from pcassistant.ui.settings_dialog import SettingsDialog
    store = SettingsStore(tmp_path / "s.json")
    store.update(Settings(app_shortcuts=[{"name": "Editor", "target": r"C:\ed.exe", "hotkey": "Ctrl+Alt+E"}],
                          snippets=[{"trigger": ";eml", "value": "me@example.com", "label": "E-mail"}]))
    dlg = SettingsDialog(store)
    assert len(dlg.shortcut_rows) == 1 and len(dlg.snippet_rows) == 1
    row = dlg._add_shortcut("Browser", r"C:\browser.exe", "Ctrl+Alt+B")
    assert row.name.text() == "Browser"
    new = dlg.result_settings()
    assert {"name": "Editor", "target": r"C:\ed.exe", "hotkey": "Ctrl+Alt+E"} in new.app_shortcuts
    assert {"trigger": ";eml", "value": "me@example.com", "label": "E-mail"} in new.snippets
    dlg.close()


# ---------------------------------------------------------------- clipboard + dialog
def test_summon_clipboard_lands_on_history(ui):
    w, _svc = ui
    w.summon_clipboard()
    assert w.mode is Mode.APPS
    assert w.edit.text() == "clip "
    assert "clipboard" in w.edit.placeholderText().casefold()
    assert w.stack.currentIndex() == 0


def test_confirm_dialog_is_its_own_front_window(qapp):
    from pcassistant.core.launch_policy import LaunchDecision, TrustLevel, Verdict
    from pcassistant.ui.dialogs import ConfirmRunDialog
    d = ConfirmRunDialog(Result("setup.exe", Kind.FILE, "open", r"C:\x\setup.exe"),
                         LaunchDecision(Verdict.CONFIRM, TrustLevel.EXECUTABLE, ".exe files can run code"))
    assert d.parent() is None
    assert d.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert d.cancel.isDefault() and not d.run.isDefault()
    d.close()


def test_alt_v_key_opens_clipboard_in_the_launcher(ui):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    w, _svc = ui
    ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_V, Qt.KeyboardModifier.AltModifier)
    assert w._on_key(ev) is True
    assert w.edit.text() == "clip "


# ---------------------------------------------------------------- preview freshness
def test_preview_rebuilds_every_time_it_opens(ui, tmp_path):
    w, _svc = ui
    target = tmp_path / "fresh.txt"
    target.write_text("first version", encoding="utf-8")
    row = Result("fresh.txt", Kind.FILE, ActionType.OPEN_PATH, str(target))
    assert w.preview.fill(row) and "first version" in w.preview._data.text
    target.write_text("second version", encoding="utf-8")
    assert w.preview.fill(row) and "second version" in w.preview._data.text
    w.preview.hide()


def test_odt_preview_reads_the_document_not_the_zip(tmp_path):
    import zipfile
    from pcassistant.core.preview import build_preview
    odt = tmp_path / "report.odt"
    with zipfile.ZipFile(odt, "w") as archive:
        archive.writestr("content.xml",
                         '<?xml version="1.0"?><office:document-content '
                         'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                         'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
                         '<office:body><office:text><text:h text:outline-level="1">Quarterly Report</text:h>'
                         '<text:p>Revenue grew steadily.</text:p></office:text></office:body>'
                         '</office:document-content>')
    data = build_preview(str(odt), max_lines=1000, max_chars=100_000, max_entries=100, read_limit=200_000)
    assert data is not None
    assert "Quarterly Report" in data.html and "Revenue grew steadily." in data.html
    assert "Hex preview" not in data.html

