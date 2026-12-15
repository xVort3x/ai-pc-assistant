"""v5: native file index, clipboard history, Quick AI (Tab), and shortcut icon targets."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QRect, QSize, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pcassistant.bootstrap import build_services  # noqa: E402
from pcassistant.core.clipboard import ClipboardHistory  # noqa: E402
from pcassistant.core.models import Mode, SearchContext  # noqa: E402
from pcassistant.core.settings import Settings, SettingsStore  # noqa: E402
from pcassistant.plugins.app_index import AppEntry, scan_start_menu  # noqa: E402
from pcassistant.plugins.clipboard import ClipboardPlugin  # noqa: E402
from pcassistant.ui.details_panel import _ActionRow  # noqa: E402
from pcassistant.ui.help_panel import HelpPanel  # noqa: E402
from pcassistant.ui.main_window import LauncherWindow  # noqa: E402
from pcassistant.ui.placement import preview_position, quicklook_position  # noqa: E402
from pcassistant.ui.preview_panel import PreviewPanel  # noqa: E402
from tests.helpers import FakeBackend, builtin_preview  # noqa: E402

APPS = [AppEntry("Claude", r"C:\Apps\Claude.lnk", "Application", {"Path": r"C:\Apps\Claude.lnk"})]


# ---------------------------------------------------------------- clipboard
def test_clipboard_history_dedupes_persists_and_searches(tmp_path):
    path = tmp_path / "clipboard.json"
    h = ClipboardHistory(path, limit=3)
    assert h.add("first") and h.add("second")
    assert not h.add("second")                         # repeat moves to top, doesn't duplicate
    assert [e.text for e in h.items()] == ["second", "first"]
    h.add("third"); h.add("fourth")
    assert len(h) == 3 and h.items()[0].text == "fourth"
    assert h.search("fir") == []                       # dropped by the 3-item cap
    assert h.search("sec")[0].text == "second"
    h.clear(); assert len(h) == 0
    h.add("kept")
    assert [e.text for e in ClipboardHistory(path).items()] == ["kept"]


def test_the_clipboard_history_caps_itself_at_150_items(tmp_path):
    h = ClipboardHistory(tmp_path / "clip.json")
    for i in range(160):
        assert h.add(f"item {i}")
    assert len(h) == 150 and h.items()[0].text == "item 159"


def test_clipboard_plugin_only_answers_clip_queries(tmp_path):
    h = ClipboardHistory(tmp_path / "clip.json")
    h.add("https://example.com\nsecond line")
    p = ClipboardPlugin(h)
    assert p.command("clipboard") == "" and p.command("clip report") == "report"
    assert p.command("chrome") is None
    assert p.search("chrome", SearchContext()) == []
    rows = p.search("clip", SearchContext())
    assert rows and rows[0].kind.value == "clipboard" and rows[0].target.startswith("https://")
    assert "Clipboard" in rows[0].badge and "line" in rows[0].subtitle
    assert p.search("clip nomatch", SearchContext())[0].kind.value == "info"


def test_settings_default_to_everything():
    s = Settings()
    assert s.everything_enabled is True
    assert s.compact_mode is True


def test_old_settings_without_everything_migrate_to_it(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"hotkey": "F9"}), encoding="utf-8")
    s = SettingsStore(p).value
    assert s.everything_enabled is True
    assert not hasattr(s, "file_index_enabled")          # the built-in index is gone


def test_start_menu_entries_carry_resolved_shortcut_targets(tmp_path, monkeypatch):
    sm = tmp_path / "ProgramData" / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    sm.mkdir(parents=True); (sm / "Claude.lnk").write_bytes(b"")
    empty = tmp_path / "Roaming"
    empty.mkdir()
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "ProgramData"))
    monkeypatch.setenv("APPDATA", str(empty))
    monkeypatch.setattr("pcassistant.plugins.app_index._shortcut_resolver",
                        lambda: (lambda _p: {"target": r"C:\Apps\Claude\Claude.exe", "icon": ""}))
    entries = scan_start_menu()
    assert entries and entries[0].details["Target"] == r"C:\Apps\Claude\Claude.exe"


def test_quicklook_falls_below_instead_of_covering_a_wide_launcher():
    avail = QRect(0, 0, 1920, 1080)
    main = QRect(610, 170, 700, 380)
    panel = QSize(640, 354)
    pos = quicklook_position(main, panel, avail)
    assert pos.y() > main.bottom()                     # no room beside: go underneath, not on top


def test_the_preview_window_floats_centred_above_the_launcher():
    avail = QRect(0, 0, 1920, 1080)
    main = QRect(610, 170, 700, 380)
    panel = QSize(460, 340)
    pos = preview_position(main, panel, avail)
    assert pos.x() + panel.width() // 2 == main.center().x()   # centred over the launcher …
    assert pos.y() + panel.height() <= avail.bottom()        # … and fully on screen
    assert pos.y() < main.top()                               # … floating above it, not beside it
    assert avail.contains(QRect(pos, panel))


def test_help_window_is_centred_and_fully_on_screen_when_it_cannot_fit_beside():
    from pcassistant.ui.placement import help_position
    avail = QRect(0, 0, 1920, 1080)
    main = QRect(610, 170, 700, 380)
    panel = QSize(760, 709)
    pos = help_position(main, panel, avail)
    assert avail.contains(QRect(pos, panel))
    assert pos.x() > avail.left() and pos.x() + panel.width() < avail.right()


# ---------------------------------------------------------------- UI: Tab Quick AI, clipboard, preview
@pytest.fixture(scope="module")
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


@pytest.fixture
def ui5(qapp, tmp_path):
    class FakeResp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    payload = b'data: {"candidates":[{"content":{"parts":[{"text":"Hello"}]}}]}\n\n'

    def opener(_req, timeout=0): return FakeResp(payload)

    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: APPS], ai_opener=opener)
    svc.index.refresh(); svc.settings.set_api_key("k"); svc.settings.save()
    builtin_preview(svc)
    roots = {n: str(tmp_path) for n in ("Home", "Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    yield w, svc, tmp_path
    w.preview.close(); w.details.close(); w.help.close(); w.close()


def test_tab_opens_quick_ai_and_escape_returns_to_search(ui5):
    w, _svc, _tmp = ui5
    assert not w._quick_ai
    QTest.keyClick(w.edit, Qt.Key.Key_Tab)
    assert w._quick_ai and w.ai_chip.isVisible()
    assert "Gemini" in w.edit.placeholderText()
    QTest.keyClick(w.edit, Qt.Key.Key_Escape)
    assert not w._quick_ai and not w.ai_chip.isVisible()
    assert w.edit.placeholderText().startswith("Search for apps or commands")


def test_quick_ai_enter_sends_the_question(ui5):
    w, _svc, _tmp = ui5
    QTest.keyClick(w.edit, Qt.Key.Key_Tab)
    QTest.keyClicks(w.edit, "how tall is ronaldo")
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert w.stack.currentIndex() == 1 and "Hello" in w.answer.toPlainText()


def test_ctrl_shift_v_opens_clipboard_history_and_copies(ui5):
    w, svc, _tmp = ui5
    svc.clipboard.add("copied earlier")
    QTest.keyClick(w.edit, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert w.edit.text() == "clip " and w._quick_ai is False
    assert any(row.result and row.result.title == "copied earlier" for row in w.model.rows)
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert QGuiApplication.clipboard().text() == "copied earlier"


def test_clipboard_capture_records_external_copies(ui5):
    w, svc, _tmp = ui5
    QGuiApplication.clipboard().setText("from another app")
    w._capture_clipboard()
    assert any(e.text == "from another app" for e in svc.clipboard.items())


def test_quick_look_is_a_standalone_window_with_toolbar(ui5):
    w, _svc, tmp = ui5
    (tmp / "note.txt").write_text("line one\nline two")
    w._set_mode(Mode.FILES, refresh=False); w._browse(str(tmp))
    i = next(i for i, row in enumerate(w.model.rows) if row.result and row.result.title == "note.txt")
    w.list.setCurrentIndex(w.model.index(i))
    QTest.keyClick(w.edit, Qt.Key.Key_Space)
    assert w.preview.isVisible() and w.preview.kind == "text"
    assert w.preview.width() == PreviewPanel.WIDTH
    assert w.preview.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert w.preview.open_btn.isVisible() and w.preview.zoom_in.isVisible()
    w._close_preview()
    assert not w.preview.isVisible()


def test_f1_opens_the_dedicated_help_window_and_escape_closes_it(ui5):
    w, _svc, _tmp = ui5
    QTest.keyClick(w.edit, Qt.Key.Key_F1)
    assert w.help.isVisible() and HelpPanel.MIN_WIDTH <= w.help.width() <= HelpPanel.MAX_WIDTH
    assert (QGuiApplication.screenAt(w.help.geometry().center())
            or QGuiApplication.primaryScreen()).availableGeometry().contains(w.help.geometry())
    assert w.help.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    QTest.keyClick(w.edit, Qt.Key.Key_Escape)
    assert not w.help.isVisible()


def test_help_panel_keeps_every_key_cap_inside_the_window(qapp):
    from PySide6.QtWidgets import QLabel
    panel = HelpPanel()
    panel._fit_panel(QRect(0, 0, 1280, 800))
    panel.show()
    qapp.processEvents()
    assert panel._two_columns
    assert panel._area.viewport().width() >= panel._body.minimumSizeHint().width()
    for chip in panel.findChildren(QLabel):
        if chip.objectName() != "key":
            continue
        right = chip.mapTo(panel, chip.rect().topRight()).x()
        assert right <= panel.width() - 22
    panel.close()


def test_help_panel_reflows_to_one_column_on_a_narrow_screen(qapp):
    panel = HelpPanel()
    panel._fit_panel(QRect(0, 0, 460, 720))
    panel.show()
    qapp.processEvents()
    assert not panel._two_columns
    assert panel.width() <= 452
    assert panel._area.viewport().width() >= panel._body.minimumSizeHint().width()
    panel.close()


def test_details_panel_actions_are_clickable(ui5):
    w, svc, _tmp = ui5
    w.edit.setText("claude"); w._refresh()
    w.list.setCurrentIndex(w.model.index(w.model.first_selectable()))
    w._toggle_details()
    assert w.details.isVisible()
    rows = w.details.findChildren(_ActionRow)
    assert rows and all(r.cursor().shape() == Qt.CursorShape.PointingHandCursor for r in rows)
    pin = next(r for r in rows if r.action_id == "pin")
    QTest.mouseClick(pin, Qt.MouseButton.LeftButton)
    assert svc.state.is_pinned(w.current().id)


def test_shortcut_without_a_resolved_target_never_uses_the_lnk_icon(monkeypatch):
    from pcassistant.core.models import ActionType, Kind, Result
    from pcassistant.ui import widgets

    class ExplodingProvider:
        def icon(self, *_a):
            raise AssertionError("a .lnk icon would carry the shortcut-arrow overlay")

    widgets.clear_caches()
    monkeypatch.setattr(widgets, "_provider", ExplodingProvider())
    r = Result("Claude", Kind.APP, ActionType.LAUNCH, r"C:\Apps\Claude.lnk")
    pm = widgets.app_icon_pixmap(r, 36)
    assert not pm.isNull()


def test_pinned_shortcut_gets_its_target_from_the_app_index(ui5):
    from pcassistant.core.models import ActionType, Kind, Result

    w, svc, _tmp = ui5
    svc.index._entries = [AppEntry("Claude", r"C:\Apps\Claude.lnk", "Application",
                                   {"Path": r"C:\Apps\Claude.lnk", "Target": r"C:\Apps\Claude\Claude.exe",
                                    "TargetChecked": True})]
    old = Result("Claude", Kind.APP, ActionType.LAUNCH, r"C:\Apps\Claude.lnk")
    out = w._with_shortcut_targets([old])
    assert out[0].details["Target"] == r"C:\Apps\Claude\Claude.exe"


def test_powershell_shortcut_fallback_uses_an_env_file(monkeypatch):
    from pcassistant.plugins import app_index

    captured = {}

    class CP:
        stdout = '{"C:\\\\A.lnk":{"t":"C:\\\\A.exe","i":"C:\\\\A.exe,0"}}'
        stderr = ""

    def fake_run(args, **kwargs):
        captured["args"] = args
        captured["env"] = kwargs["env"]
        captured["file"] = Path(kwargs["env"]["PCASSIST_SHORTCUTS"]).read_text(encoding="utf-8-sig")
        return CP()

    monkeypatch.setattr(app_index.subprocess, "run", fake_run)
    out = app_index._resolve_shortcuts_powershell([r"C:\A.lnk"])
    assert out == {r"C:\A.lnk": {"target": r"C:\A.exe", "icon": r"C:\A.exe,0"}}
    assert captured["file"] == r"C:\A.lnk"
    assert "PCASSIST_SHORTCUTS" in captured["env"]


def test_unresolved_but_checked_shortcuts_do_not_force_rescans(tmp_path):
    from dataclasses import asdict

    from pcassistant.plugins.app_index import AppIndex

    cache = tmp_path / "apps.json"
    checked = AppEntry("Run", r"C:\Run.lnk",
                       details={"Path": r"C:\Run.lnk", "TargetChecked": True, "IconChecked": True})
    cache.write_text(json.dumps([asdict(checked)]), encoding="utf-8")
    assert not AppIndex(cache, scanners=[]).needs_refresh()

    old = AppEntry("Run", r"C:\Run.lnk", details={"Path": r"C:\Run.lnk"})
    cache.write_text(json.dumps([asdict(old)]), encoding="utf-8")
    assert AppIndex(cache, scanners=[]).needs_refresh()

    no_icon = AppEntry("Run", r"C:\Run.lnk", details={"Path": r"C:\Run.lnk", "TargetChecked": True})
    cache.write_text(json.dumps([asdict(no_icon)]), encoding="utf-8")
    assert AppIndex(cache, scanners=[]).needs_refresh()      # the icon location was never read


def test_start_menu_batch_resolves_every_shortcut(tmp_path, monkeypatch):
    sm = tmp_path / "ProgramData" / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    sm.mkdir(parents=True); (sm / "Claude.lnk").write_bytes(b""); (sm / "Code.lnk").write_bytes(b"")
    empty = tmp_path / "Roaming"; empty.mkdir()
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "ProgramData"))
    monkeypatch.setenv("APPDATA", str(empty))
    seen: list[str] = []

    class BatchResolver:
        def __call__(self, _path):
            return {"target": "", "icon": ""}

        def resolve_many(self, paths):
            seen.extend(paths)
            return {p: {"target": r"C:\Apps\Thing\Thing.exe", "icon": ""} for p in paths}

    monkeypatch.setattr("pcassistant.plugins.app_index._shortcut_resolver", lambda: BatchResolver())
    entries = scan_start_menu()
    assert len(seen) == 2
    assert all(e.details["Target"] == r"C:\Apps\Thing\Thing.exe" for e in entries)
