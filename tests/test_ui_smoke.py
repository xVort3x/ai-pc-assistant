"""Offscreen UI tests. Skipped when PySide6 isn't installed."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionButton  # noqa: E402

from pcassistant.bootstrap import build_services  # noqa: E402
from pcassistant.core.models import Kind  # noqa: E402
from pcassistant.plugins.app_index import AppEntry  # noqa: E402
from pcassistant.ui.main_window import LauncherWindow  # noqa: E402
from tests.helpers import FakeBackend, builtin_preview  # noqa: E402

APPS = [AppEntry(n, rf"C:\Apps\{n}.lnk", b, {"Path": rf"C:\Apps\{n}.lnk"}) for n, b in
        [("Claude", "Store app"), ("Lunar Client", "Application"), ("Windows PowerShell", "Application"),
         ("Word", "Application"), ("Zen", "Application")]]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ui(qapp, tmp_path):
    b = FakeBackend()
    docs = tmp_path / "home"; docs.mkdir()
    (docs / "setup.exe").write_text("x"); (docs / "notes.docx").write_text("x"); (docs / "Sub").mkdir()
    svc = build_services(directory=tmp_path, backend=b, scanners=[lambda: APPS])
    svc.index.refresh()
    builtin_preview(svc)
    roots = {n: str(docs) for n in ("Home", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    w.confirm_answers, w.confirm_asked = [], []
    orig = svc.controller.confirm
    svc.controller.confirm = lambda r, d: (w.confirm_asked.append(r.title), w.confirm_answers.pop(0))[1]
    yield w, b, svc
    w.details.close(); w.close()


def type_text(w, text):
    QTest.keyClicks(w.edit, text)
    w._refresh()          # bypass the debounce


def press(w, key, mods=Qt.KeyboardModifier.NoModifier):
    QTest.keyClick(w.edit, key, mods)


def test_home_view_has_sections_and_selection(ui):
    w, _, _ = ui
    # The small window starts as just the search bar; the home view is the full layout.
    assert w.model.rows == []
    w._compact = False
    w._apply_compact()
    w._refresh()
    assert w.model.rows[0].header == "Suggestions"
    assert w.current() is not None and w.current().kind is Kind.APP


def test_enter_launches_trusted_app_and_hides(ui):
    w, b, svc = ui
    type_text(w, "claude")
    press(w, Qt.Key.Key_Return)
    assert b.calls and b.calls[0][0] == "startfile" and "Claude" in b.calls[0][1]
    assert not w.isVisible()                                   # window closed
    assert [r.title for r in svc.state.recents()] == ["Claude"]


def test_enter_on_calculator_copies_result(ui):
    w, b, _ = ui
    type_text(w, "3-2")
    assert w.model.first_result().big_text == "= 1"
    assert not w.hint.isVisible()          # the answer is on the card, not in the field
    press(w, Qt.Key.Key_Return)
    from PySide6.QtGui import QGuiApplication
    assert QGuiApplication.clipboard().text() == "1"


def test_enter_on_web_row_opens_browser(ui):
    w, b, _ = ui
    type_text(w, "How tall is Cristiano Ronaldo")
    assert w.model.first_result().kind is Kind.AI                  # Ask row sits above the Google row
    w.list.setCurrentIndex(w.model.index(len(w.model.rows) - 1))
    assert w.current().kind is Kind.WEB
    press(w, Qt.Key.Key_Return)
    assert b.calls[0][0] == "url" and "google.com/search" in b.calls[0][1]


def test_files_mode_executable_needs_confirmation_cancel_default(ui):
    w, b, _ = ui
    w._set_mode(__import__("pcassistant.core.models", fromlist=["Mode"]).Mode.FILES)
    assert [r.title for r in (w.model.result_at(i) for i in range(len(w.model.rows)))][:3] == ["Sub", "notes.docx", "setup.exe"]
    w.list.setCurrentIndex(w.model.index(2))
    w.confirm_answers.append(False)
    press(w, Qt.Key.Key_Return)
    assert w.confirm_asked == ["setup.exe"] and b.calls == [] and w.isVisible()   # cancelled -> nothing ran
    w.confirm_answers.append(True)
    press(w, Qt.Key.Key_Return)
    assert len(b.calls) == 1 and b.calls[0][0] == "startfile"


def test_files_mode_ordinary_file_opens_with_no_dialog(ui):
    w, b, _ = ui
    from pcassistant.core.models import Mode
    w._set_mode(Mode.FILES)
    w.list.setCurrentIndex(w.model.index(1))
    press(w, Qt.Key.Key_Return)
    assert w.confirm_asked == [] and b.calls[0][0] == "startfile"


def test_folder_enter_browses_into_it(ui, tmp_path):
    w, b, _ = ui
    from pcassistant.core.models import Mode
    w._set_mode(Mode.FILES)
    w.list.setCurrentIndex(w.model.index(w.model.first_selectable()))
    press(w, Qt.Key.Key_Return)
    assert w.cur_dir.endswith("Sub") and b.calls == []


def test_missing_file_shows_toast_not_silence(ui):
    w, b, svc = ui
    b.existing = False
    type_text(w, "zen")
    press(w, Qt.Key.Key_Return)
    assert w.toast.isVisible() and "Zen" in w.toast.text() and w.isVisible()


def test_pin_and_remove_recent_shortcuts(ui):
    w, b, svc = ui
    type_text(w, "word"); press(w, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
    assert len(svc.state.pins()) == 1
    w.edit.clear(); w._refresh()
    assert w.model.rows == []                 # the small window is just the search bar
    w._compact = False
    w._apply_compact()
    w._refresh()
    assert w.model.rows[0].header == "Pinned"


def test_admin_shortcut_confirms_even_for_trusted(ui):
    w, b, _ = ui
    type_text(w, "word"); w.confirm_answers.append(False)
    press(w, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert w.confirm_asked == ["Word"] and b.calls == []


def test_details_panel_content(ui):
    w, _, _ = ui
    type_text(w, "claude"); press(w, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
    assert w.details.isVisible()


def test_confirm_dialog_defaults_to_cancel(ui):
    w, _, _ = ui
    from pcassistant.core.launch_policy import LaunchDecision, TrustLevel, Verdict
    from pcassistant.ui.dialogs import ConfirmRunDialog
    from tests.helpers import res
    d = ConfirmRunDialog(res(r"C:\x\setup.exe", "file_search"), LaunchDecision(Verdict.CONFIRM, TrustLevel.EXECUTABLE, ".exe files can run code"))
    assert d.cancel.isDefault() and not d.run.isDefault()
    QTest.keyClick(d, Qt.Key.Key_Return)
    assert d.result() == 0                        # Enter == Cancel


def _button_pixel(qapp, button, state):
    from pcassistant.core.settings import DEFAULT_THEME
    from pcassistant.ui import theme

    theme.apply_theme(DEFAULT_THEME, qapp)
    button.style().polish(button)
    image = QImage(button.size(), QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    option = QStyleOptionButton()
    option.initFrom(button)
    option.rect = button.rect()
    option.state = state
    painter = QPainter(image)
    button.style().drawControl(QStyle.ControlElement.CE_PushButton, option, painter, button)
    painter.end()
    return image.pixelColor(4, image.height() // 2)


def test_settings_and_files_icons_get_native_gray_hover(ui, qapp):
    w, _, _ = ui

    for button in (w.gear_btn, w.mode_btn):
        plain = _button_pixel(qapp, button, QStyle.StateFlag.State_Enabled)
        hover = _button_pixel(qapp, button,
                              QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_MouseOver)
        assert plain.alpha() == 0
        assert hover.alpha() > 0


def test_apps_arrow_keys_move_the_native_selection(ui):
    from pcassistant.core.models import Mode

    w, _, _ = ui
    w._compact = False
    w._apply_compact()
    w._refresh()
    assert w.mode is Mode.APPS

    w.list.setCurrentIndex(w.model.index(w.model.first_selectable()))
    before = w.list.currentIndex().row()
    press(w, Qt.Key.Key_Down)
    after = w.list.currentIndex().row()

    assert after > before
    assert w.model.result_at(after) is not None


def test_files_arrow_keys_move_selection_without_apps_mode(ui):
    from pcassistant.core.models import Mode

    w, _, _ = ui
    w._set_mode(Mode.FILES)
    w.list.setCurrentIndex(w.model.index(w.model.first_selectable()))
    before = w.list.currentIndex().row()
    press(w, Qt.Key.Key_Down)

    assert w.mode is Mode.FILES
    assert w.list.currentIndex().row() > before
