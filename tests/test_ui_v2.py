"""Tests for glass/placement/startup/settings/ask/actions UI pieces (offscreen)."""
import io
import json
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, QSize, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QPainter, QPixmap  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pcassistant.bootstrap import build_services  # noqa: E402
from pcassistant.core.startup import startup_command  # noqa: E402
from pcassistant.plugins.app_index import AppEntry  # noqa: E402
from pcassistant.ui.glass import blur_backdrop, paint_glass  # noqa: E402
from pcassistant.ui.main_window import LauncherWindow  # noqa: E402
from pcassistant.ui.placement import launcher_position, pick_screen, side_panel_position  # noqa: E402
from pcassistant.ui.settings_dialog import SettingsDialog, qt_to_spec  # noqa: E402
from pcassistant.ui.widgets import ResultDelegate  # noqa: E402
from tests.helpers import FakeBackend, builtin_preview  # noqa: E402

APPS = [AppEntry("Claude", r"C:\Apps\Claude.lnk", "Application", {"Path": r"C:\Apps\Claude.lnk"})]


@pytest.fixture(scope="module")
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()                              # release pixmaps before the QApplication goes away


class FakeResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


def sse(*texts):
    lines = "".join("data: " + json.dumps({"candidates": [{"content": {"parts": [{"text": t}]}}]}) + "\n\n" for t in texts)
    return FakeResp(lines.encode())


@pytest.fixture
def ui(qapp, tmp_path):
    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: APPS],
                         ai_opener=lambda req, timeout=0: sse("Hello ", "**world**"))
    svc.index.refresh()
    builtin_preview(svc)
    roots = {n: str(tmp_path) for n in ("Home", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    yield w, svc
    w.details.close(); w.close()


def type_text(w, text):
    QTest.keyClicks(w.edit, text); w._refresh()


# ---- pure geometry
def test_pick_screen_follows_the_mouse_or_primary():
    geos = [QRect(0, 0, 1920, 1080), QRect(1920, 0, 1920, 1080)]
    assert pick_screen(geos, QPoint(2500, 300), 0, "cursor") == 1
    assert pick_screen(geos, QPoint(2500, 300), 0, "primary") == 0
    assert pick_screen(geos, QPoint(-50, -50), 0, "cursor") == 0       # pointer off-screen -> primary


def test_launcher_position_is_centred_and_clamped_on_second_monitor():
    avail = QRect(1920, 0, 1920, 1040)
    p = launcher_position(avail, QSize(700, 400))
    assert p.x() == avail.center().x() - 350 and p.y() == int(1040 * 0.16)
    tiny = launcher_position(QRect(0, 0, 500, 300), QSize(700, 400))
    assert tiny.x() >= 0 and tiny.y() >= 0


def test_details_panel_flips_left_at_screen_edge():
    avail = QRect(0, 0, 1920, 1080)
    right = side_panel_position(QRect(300, 100, 700, 400), QSize(318, 300), avail)
    assert right.x() == 300 + 700 + 14
    left = side_panel_position(QRect(1300, 100, 700 - 80, 400), QSize(318, 300), avail)
    assert left.x() + 318 <= 1920 and left.x() < 1300


# ---- startup
def test_startup_command_uses_pythonw_and_quotes_paths():
    cmd = startup_command(r"C:\Python 311\python.exe", r"C:\My Apps\main.py")
    assert cmd == r'"C:\Python 311\pythonw.exe" "C:\My Apps\main.py"'
    assert startup_command(r"C:\x\app.exe", "ignored", frozen=True) == r'"C:\x\app.exe"'


# ---- glass painting
def test_glass_paints_without_errors(qapp):
    from PySide6.QtCore import QRectF
    wall = QPixmap(300, 200); wall.fill(Qt.GlobalColor.red)
    pm = QPixmap(300, 200); pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    for mode in ("glass", "acrylic", "solid"):
        paint_glass(p, QRectF(0, 0, 300, 200), blur_backdrop(wall), mode=mode)
    p.end()
    assert pm.toImage().pixelColor(150, 100).alpha() > 0
    assert pm.toImage().pixelColor(0, 0).alpha() == 0                  # rounded corner stays transparent


# ---- Ask flow
def set_key(svc):
    svc.settings.set_api_key("k"); svc.settings.save()


def test_ask_row_without_key_opens_settings_not_network(ui, monkeypatch):
    w, svc = ui
    opened = []
    monkeypatch.setattr(w, "open_settings", lambda: opened.append(1))
    type_text(w, "how tall is ronaldo")
    ask = w.model.first_result()
    assert ask.action.value == "open_settings"
    w._activate()
    assert opened == [1]


def test_ask_streams_inline_and_enter_copies(ui):
    w, svc = ui
    set_key(svc)
    type_text(w, "how tall is ronaldo")
    w.list.setCurrentIndex(w.model.index(w.model.first_selectable()))
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert w.stack.currentIndex() == 1 and "world" in w.answer.toPlainText()
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert QGuiApplication.clipboard().text() == "Hello **world**"


def test_escape_returns_from_answer_to_results(ui):
    w, svc = ui
    set_key(svc); type_text(w, "how tall is ronaldo")
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    QTest.keyClick(w.edit, Qt.Key.Key_Escape)
    assert w.stack.currentIndex() == 0 and w.isVisible()


def test_ask_error_is_shown_and_not_copyable(ui):
    w, svc = ui
    set_key(svc)
    svc.ai_opener = lambda req, timeout=0: (_ for _ in ()).throw(OSError("down"))
    type_text(w, "what is the capital of kenya")
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert "Can't reach Gemini" in w.answer.toPlainText()
    QGuiApplication.clipboard().setText("keep")
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert QGuiApplication.clipboard().text() == "keep"


def test_typing_while_answer_open_goes_back_to_results(ui):
    w, svc = ui
    set_key(svc); type_text(w, "how tall is ronaldo")
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    QTest.keyClicks(w.edit, "x")
    assert w.stack.currentIndex() == 0


def test_quick_ai_answer_expands_the_panel_and_escape_gives_it_back(ui):
    """The compact panel is a sliver until there is an answer to read."""
    w, svc = ui
    set_key(svc)
    w._compact = True
    w._apply_compact()
    type_text(w, "how tall is ronaldo")
    QApplication.instance().processEvents()
    before = w.height()

    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    QApplication.instance().processEvents()

    assert w.stack.currentIndex() == 1
    assert w.stack.height() == LauncherWindow.ANSWER_H
    assert w.height() > before

    QTest.keyClick(w.edit, Qt.Key.Key_Escape)
    QApplication.instance().processEvents()
    assert w.stack.currentIndex() == 0
    assert w.stack.height() < LauncherWindow.ANSWER_H


# ---- actions popup & shortcuts
def test_ctrl_k_menu_and_copy_path(ui):
    w, svc = ui
    type_text(w, "claude")
    QTest.keyClick(w.edit, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    assert w.popup.isVisible() and w.popup.current_id() == "open"
    for _ in range(3):
        QTest.keyClick(w.edit, Qt.Key.Key_Down)
    assert w.popup.current_id() == "copy_path"
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert not w.popup.isVisible() and "Claude" in QGuiApplication.clipboard().text()


def test_ctrl_shift_e_reveals_through_backend(ui):
    w, svc = ui
    type_text(w, "claude")
    QTest.keyClick(w.edit, Qt.Key.Key_E, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert any(c[0] == "reveal" for c in svc.launcher.backend.calls)


def test_restart_command_goes_through_confirmation_and_cancel_runs_nothing(ui):
    w, svc = ui
    asked = []
    svc.controller.confirm = lambda r, d: (asked.append(r.title), False)[1]
    type_text(w, "restart")
    assert w.current().title == "Restart"
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert asked == ["Restart"] and not [c for c in svc.launcher.backend.calls if c[0] == "command"]


# ---- settings dialog
def test_settings_dialog_validates_hotkey_and_saves(qapp, tmp_path):
    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: APPS])
    d = SettingsDialog(svc.settings)
    d.hotkey_text.setText("A")                                          # no modifier -> rejected
    d.accept()
    assert d.result() == 0 and "modifier" in d.hotkey_msg.text()
    d.hotkey_text.setText("ctrl+alt+space"); d.login.setChecked(True); d.sources["recent_apps"].setChecked(False)
    d.key.setText("  secret  "); d.model.setText(""); d.notes_float.setChecked(False)
    d.accept()
    new = d.apply()
    assert new.hotkey == "Ctrl+Alt+space" or new.hotkey.lower() == "ctrl+alt+space"
    assert new.run_at_login and "recent_apps" not in new.trusted_sources and new.gemini_model
    assert new.notes_float is False
    assert svc.settings.api_key() == "secret"
    assert "secret" not in (tmp_path / "settings.json").read_text()        # never stored in plain text
    svc.apply_settings()
    assert "recent_apps" not in svc.policy.trusted_sources


def test_settings_blank_key_keeps_existing(qapp, tmp_path):
    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: APPS])
    svc.settings.set_api_key("old"); svc.settings.save()
    d = SettingsDialog(svc.settings); d.hotkey_text.setText("F9"); d.accept(); d.apply()
    assert svc.settings.api_key() == "old"


def test_qt_to_spec_maps_meta_to_win():
    from PySide6.QtGui import QKeySequence
    assert qt_to_spec(QKeySequence("Meta+Space")) == "Win+Space"


def test_acrylic_is_a_noop_off_windows():
    from pcassistant.ui.effects import enable_acrylic
    assert enable_acrylic(123) is False


def test_summon_places_window_on_a_screen_in_every_look(ui):
    w, svc = ui
    from dataclasses import replace
    for backdrop in ("glass", "acrylic", "solid"):
        for monitor in ("cursor", "primary"):
            svc.settings.update(replace(svc.settings.value, backdrop=backdrop, monitor=monitor))
            w.summon()
            assert w.isVisible() and w.stack.currentIndex() == 0
            scr = QGuiApplication.primaryScreen().availableGeometry()
            assert scr.contains(w.pos())
    w.toggle(); assert not w.isVisible()


# ================================================================ v3 UI
from pcassistant.core.models import Kind, Mode  # noqa: E402
from pcassistant.core.processes import ProcGroup  # noqa: E402


@pytest.fixture
def ui3(qapp, tmp_path):
    seen = []

    def opener(req, timeout=0):
        seen.append(json.loads(req.data))
        return sse("Fixed ", "text")
    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: APPS], ai_opener=opener,
                         process_lister=lambda: [ProcGroup("chrome.exe", 3, 500_000)])
    svc.index.refresh(); svc.settings.set_api_key("k"); svc.settings.save()
    builtin_preview(svc)
    roots = {n: str(tmp_path) for n in ("Home", "Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    yield w, svc, seen, tmp_path
    w.preview.close(); w.details.close(); w.close()


def test_desktop_tab_exists_and_browses_its_folder(ui3):
    w, svc, seen, tmp = ui3
    assert list(w.tab_btns)[:3] == ["Home", "Desktop", "Downloads"]
    d = tmp / "Desk"; d.mkdir(); (d / "shortcut.txt").write_text("x")
    w.tab_roots["Desktop"] = str(d)
    w._set_mode(Mode.FILES); w._select_tab("Desktop")
    assert [r.result.title for r in w.model.rows if r.result] == ["shortcut.txt"]


def _select_file(w, tmp, name, text="hello"):
    (tmp / name).write_text(text)
    w._set_mode(Mode.FILES, refresh=False); w._browse(str(tmp))
    i = next(i for i, r in enumerate(w.model.rows) if r.result and r.result.title == name)
    w.list.setCurrentIndex(w.model.index(i))


def test_ctrl_q_previews_selected_file_and_esc_closes_only_the_preview(ui3):
    w, svc, seen, tmp = ui3
    _select_file(w, tmp, "note.txt", "line one\nline two")
    QTest.keyClick(w.edit, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    assert w.preview.isVisible() and w.preview.kind == "text"
    QTest.keyClick(w.edit, Qt.Key.Key_Escape)
    assert not w.preview.isVisible() and w.isVisible() and w.mode is Mode.FILES
    QTest.keyClick(w.edit, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(w.edit, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    assert not w.preview.isVisible()


def test_preview_follows_selection_and_hides_for_non_files(ui3):
    w, svc, seen, tmp = ui3
    (tmp / "b.txt").write_text("bbb")
    _select_file(w, tmp, "a.txt", "aaa")
    QTest.keyClick(w.edit, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(w.edit, Qt.Key.Key_Down)
    assert w.preview.isVisible()
    w._set_mode(Mode.APPS); type_text(w, "5 x 3")
    assert not w.preview.isVisible()


def test_the_highlighted_row_carries_the_shortcuts(ui3):
    """There is no footer: the shortcuts sit on the highlighted row itself."""
    w, svc, seen, tmp = ui3
    _select_file(w, tmp, "a.txt")
    assert "Ctrl Q" in w.list.row_hints and "Ctrl K" in w.list.row_hints
    w._set_mode(Mode.APPS); type_text(w, "5 x 3")
    assert "Ctrl Q" not in w.list.row_hints      # a calculator row cannot be previewed


# ---- the "All Types" menu: files, folders and every file type
def test_the_type_menu_offers_files_folders_and_every_file_type(ui):
    from pcassistant.core.filetypes import FILE_TYPES
    w, _svc = ui
    labels = [a.text() for a in w._type_menu().actions()]
    assert "All Types" in labels and "Files" in labels and "Folders" in labels
    assert "Any file type" in labels
    for name in FILE_TYPES:
        assert name in labels, name


def test_picking_a_file_type_only_shows_that_type(ui):
    from pcassistant.core.models import ActionType, Kind, Result
    w, _svc = ui
    rows = [Result("Claude", Kind.APP, ActionType.LAUNCH, r"C:\Apps\Claude.lnk"),
            Result("invoice.pdf", Kind.FILE, ActionType.OPEN_PATH, r"C:\docs\invoice.pdf"),
            Result("photo.png", Kind.FILE, ActionType.OPEN_PATH, r"C:\docs\photo.png"),
            Result("Projects", Kind.FOLDER, ActionType.BROWSE, r"C:\docs\Projects")]
    w._set_file_type("PDF")
    assert [r.title for r in w._filter_results(rows)] == ["invoice.pdf"]
    assert w.type_btn.text().strip().startswith("PDF")
    w._set_type_filter(Kind.FOLDER)
    assert [r.title for r in w._filter_results(rows)] == ["Projects"]
    assert w.type_btn.text().strip().startswith("Folder")
    w._set_file_type(None)
    assert len(w._filter_results(rows)) == 4


def test_the_search_context_carries_the_type_filter(ui):
    from pcassistant.core.filetypes import FILE_TYPES
    from pcassistant.core.models import Kind
    w, _svc = ui
    w._set_type_filter(Kind.FOLDER)
    ctx = w._context()
    assert ctx.only_folders and not ctx.only_files and ctx.exts == ()
    w._set_file_type("Images")
    ctx = w._context()
    assert ctx.exts == FILE_TYPES["Images"] and not ctx.only_folders and not ctx.only_files


# ---- the compact floating launcher
def test_the_compact_launcher_is_small_and_content_sized(ui):
    from pcassistant.core.models import ActionType, Kind, Result
    w, _svc = ui
    w._compact = True
    w._apply_compact()
    w.edit.setText("invoice"); w._refresh()
    app = QApplication.instance(); app.processEvents()
    assert w.width() == LauncherWindow.COMPACT_W == 600
    assert not w.details_pane.isVisible()          # no inline column
    assert w.list.row_height() == ResultDelegate.H_ROW_S        # the reference's roomier rows
    assert w.height() < 420                       # it is a small panel
    # ... and it grows with the results, but never past the cap
    w.model.set_results([Result(f"r{i}", Kind.FILE, ActionType.OPEN_PATH, f"C:\\{i}.txt") for i in range(6)],
                        sections=True)
    w._fit_list()
    full = w.list.rows_height() + 8
    assert w.stack.height() == full                # all six rows fit on this screen
    assert 100 < w.stack.height() <= LauncherWindow.COMPACT_LIST_MAX
    w.model.set_results([Result(f"r{i}", Kind.FILE, ActionType.OPEN_PATH, f"C:\\{i}.txt") for i in range(40)],
                        sections=True)
    w._fit_list()
    w._fit_window()
    assert w.stack.height() <= LauncherWindow.COMPACT_LIST_MAX
    # A long list stops on a whole-row boundary, never halfway through a row.  The
    # padding under the last row lives outside the viewport, so the next row cannot
    # peek through as an 8 px sliver.
    used, heights = 8, [w.list.itemDelegate().height_of(r) for r in w.model.rows]
    for row_h in heights:
        if used + row_h > w.stack.height():
            break
        used += row_h
    assert used == w.stack.height()
    app = QApplication.instance(); app.processEvents()
    visible = 0
    for row_h in heights:
        if visible + row_h > w.list.viewport().height():
            break
        visible += row_h
    assert visible == w.list.viewport().height()
    screen = QGuiApplication.screenAt(w.geometry().center()) or QGuiApplication.primaryScreen()
    assert screen.availableGeometry().contains(w.geometry())
    w._compact = False; w._apply_compact()

def test_the_compact_header_is_the_mark_a_separator_the_text_and_the_gear(ui):
    """The small window looks like the reference: the mark, a rule, the text, the gear."""
    w, _svc = ui
    w._compact = True
    w._apply_compact()
    app = QApplication.instance(); app.processEvents()
    assert w.search_wrap.isVisible() and w.gear_btn.isVisible()
    assert not w.type_btn.isVisible()             # the All Types pill was removed from the band
    assert w.mode_btn.isVisible()                 # the Files toggle stays
    assert w.search_sep.isVisible()               # the rule between the mark and the text
    assert not hasattr(w, "hotkey_caps")          # no hotkey caps in the field
    w._compact = False; w._apply_compact()


def test_the_gear_button_is_outside_the_search_field(ui):
    w, _svc = ui
    app = QApplication.instance(); app.processEvents()
    field = w.search_wrap.geometry()
    gear = w.gear_btn.geometry()
    assert gear.left() >= field.right()           # the gear is not inside the field


def test_the_clear_button_empties_the_search(ui):
    w, _svc = ui
    w.edit.setText("invoice")
    w._on_text("invoice")
    app = QApplication.instance(); app.processEvents()
    assert w.clear_btn.isVisible()
    w.clear_btn.click()
    app.processEvents()
    assert w.edit.text() == "" and not w.clear_btn.isVisible()


def test_files_mode_shows_the_current_path_in_the_field(ui):
    w, _svc = ui
    w._set_mode(Mode.FILES, refresh=False)
    w._browse("C:\\Users\\kiank")
    app = QApplication.instance(); app.processEvents()
    assert w.edit.placeholderText() == "C:\\Users\\kiank"     # the path is in the field
    assert not w.crumb_wrap.isVisible()                      # and not below it


def test_the_calculator_shows_the_answer_and_its_two_actions(ui):
    from pcassistant.core.models import ActionType, Kind
    w, _svc = ui
    w.edit.setText("25 * 4")
    w._refresh()
    app = QApplication.instance(); app.processEvents()
    rows = [r for r in w.model.rows if r.result]
    card, copy, calc = rows[0].result, rows[1].result, rows[2].result
    assert card.kind is Kind.CALC and card.details["equation"] == "25 × 4 = 100"
    assert copy.title == "Copy result" and copy.action is ActionType.COPY_TEXT
    assert calc.title == "Open in Calculator" and calc.action is ActionType.OPEN_CALCULATOR
    # the card is taller than a row: the list is measured row by row, so nothing is cut off
    assert w.stack.height() >= w.list.rows_height()


def test_the_calculator_action_opens_the_launchers_own_calculator(ui):
    from pcassistant.core.models import ActionType, Kind, SearchContext
    w, svc = ui
    b = svc.launcher.backend
    row = next(r for r in svc.router.search("25 * 4", SearchContext())
               if r.kind is Kind.QUICK and r.action is ActionType.OPEN_CALCULATOR)
    svc.controller.activate(row)
    assert not any(c[0] == "uri" for c in b.calls)      # nothing external is launched
    # the panel is made on first use and seeded with the sum that was typed
    from pcassistant.core.controller import Outcome, Status
    w._handle(Outcome(Status.CALCULATOR, row.target), row)
    assert w.calculator_panel is not None
    assert w.calculator_panel.field.text() == "25 * 4"
    assert w.calculator_panel.result.text() == "100"


def test_the_small_window_is_just_the_search_bar_until_there_is_something(ui):
    """Idle means idle: no pinned, recent or suggested apps, just the field."""
    w, _svc = ui
    app = QApplication.instance(); app.processEvents()
    w._compact = True
    w._apply_compact()
    w.summon()
    app.processEvents()
    idle_h = w.height()
    assert w.model.rows == []                     # no recent or suggested apps
    assert idle_h < 120                           # the panel is just the search bar
    # ... and it grows as soon as there is something to show
    w.edit.setText("invoice")
    w._refresh()
    app.processEvents()
    assert w.model.rows and w.height() > idle_h
    # ... and folds back down when the search is cleared
    w.edit.clear()
    w._refresh()
    app.processEvents()
    assert w.model.rows == [] and w.height() == idle_h


def test_the_gear_menu_holds_the_actions_the_footer_used_to_have(ui):
    w, _svc = ui
    # Qt menus read a single "&" as a mnemonic marker; "&&" is how a literal one is written.
    labels = [a.text().replace("&&", "&") for a in w._gear_menu().actions()]
    assert "Settings…" in labels
    assert "All Types…" in labels
    assert "Reindex apps & files" in labels
    assert "Keyboard shortcuts & tips" in labels


def test_the_full_layout_is_still_there(ui):
    w, _svc = ui
    w._compact = False
    w._apply_compact()
    app = QApplication.instance(); app.processEvents()
    assert w.width() == LauncherWindow.WIDTH == 820
    assert w.details_pane.isVisible()
    assert not w.type_btn.isVisible()             # All Types stays in the gear menu
    assert w.mode_btn.isVisible()                  # the Files toggle is back
    w._compact = True; w._apply_compact()


def test_ctrl_shift_m_switches_the_layout(ui):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    w, _svc = ui
    before = w._compact
    QTest.keyClick(w.edit, Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert w._compact is not before
    assert w.width() == (LauncherWindow.COMPACT_W if w._compact else LauncherWindow.WIDTH)


def test_coming_back_from_files_keeps_the_panel_small(ui):
    """The Files page is taller (tabs + breadcrumb); the Apps page must fold back down."""
    w, _svc = ui
    w._compact = False
    w._apply_compact()
    app = QApplication.instance(); app.processEvents()
    apps_h = w.height()
    w._set_mode(Mode.FILES, refresh=False); app.processEvents()
    # The band look has no tabs/breadcrumb rows, so Files mode no longer adds height.
    assert w.height() == apps_h
    w._set_mode(Mode.APPS, refresh=False); app.processEvents()
    assert w.height() == apps_h                         # still the one continuous band
    w._compact = True; w._apply_compact()


def test_preview_image_and_pdf_paths_do_not_crash(ui3):
    from PySide6.QtGui import QImage, QPdfWriter, QPainter as QP
    w, svc, seen, tmp = ui3
    img = QImage(40, 30, QImage.Format.Format_RGB32); img.fill(0xff3366); img.save(str(tmp / "pic.png"))
    pdf = QPdfWriter(str(tmp / "doc.pdf")); p = QP(pdf); p.drawText(100, 100, "hello"); p.end()
    for name, kind in (("pic.png", "image"), ("doc.pdf", "pdf")):
        w._set_mode(Mode.FILES, refresh=False); w._browse(str(tmp))
        i = next(i for i, r in enumerate(w.model.rows) if r.result and r.result.title == name)
        w.list.setCurrentIndex(w.model.index(i)); w._preview_on = False
        QTest.keyClick(w.edit, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
        assert w.preview.isVisible() and w.preview.kind == kind


def test_g_streams_inline_without_google_row_selected(ui3):
    w, svc, seen, tmp = ui3
    type_text(w, "/g ronaldo height")
    assert w.model.first_result().title.startswith("Ask Gemini")
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert w.stack.currentIndex() == 1 and "Fixed text" in w.answer.toPlainText()
    assert seen[0]["contents"][0]["parts"][0]["text"] == "ronaldo height"


def test_fix_uses_clipboard_and_returns_plain_text(ui3):
    w, svc, seen, tmp = ui3
    QGuiApplication.clipboard().setText("i has a apple *really*")
    type_text(w, "/fix")
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert seen[0]["contents"][0]["parts"][0]["text"] == "i has a apple *really*"
    assert "grammar" in seen[0]["systemInstruction"]["parts"][0]["text"].lower()
    assert w.answer_head.text().startswith("Grammar fix")
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert QGuiApplication.clipboard().text() == "Fixed text"


def test_fix_with_empty_clipboard_and_empty_g_toast_instead_of_sending(ui3):
    w, svc, seen, tmp = ui3
    QGuiApplication.clipboard().setText("")
    type_text(w, "/fix"); QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert seen == [] and w.stack.currentIndex() == 0
    w.edit.clear(); type_text(w, "/g"); QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert seen == []


def test_kill_flow_confirm_cancel_and_approve(ui3):
    w, svc, seen, tmp = ui3
    asked = []
    svc.controller.confirm = lambda r, d: (asked.append(r.title), False)[1]
    type_text(w, "kill chrome")
    assert w.current().title == "End Chrome"
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert asked == ["End Chrome"] and not [c for c in svc.launcher.backend.calls if c[0] == "kill"]
    svc.controller.confirm = lambda r, d: True
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    assert ("kill", "chrome.exe") in svc.launcher.backend.calls


def test_a_query_with_no_local_match_falls_back_to_web_and_enter_is_harmless(ui3):
    w, svc, _seen, _tmp = ui3
    type_text(w, "zzzqq")
    row = w.current()
    assert row.kind is Kind.WEB and "zzzqq" in row.target       # no local match: only the web row
    QTest.keyClick(w.edit, Qt.Key.Key_Return)
    calls = svc.launcher.backend.calls
    assert calls and calls[-1][0] == "url"                       # the web row opens the search
    assert [c for c in calls if c[0] != "url"] == []            # and nothing on this machine


def test_settings_home_currency_validation(qapp, tmp_path):
    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: APPS])
    d = SettingsDialog(svc.settings); d.hotkey_text.setText("F9")
    d.currency.setText("eur"); assert d.result_settings().home_currency == "EUR"
    d.currency.setText("x"); assert d.result_settings().home_currency == "KES"
