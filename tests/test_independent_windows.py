"""Calculator, translator, clipboard, help, notes and quick-note are independent
top-level windows: real Window flags (taskbar/Alt+Tab citizens), draggable by
their headers, resizable where it makes sense, and uncoupled from the
launcher's summon/dismiss lifecycle.
"""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QSizeGrip  # noqa: E402

from pcassistant.core.clipboard import ClipboardHistory  # noqa: E402
from pcassistant.core.notes import NoteStore  # noqa: E402
from pcassistant.ui.calculator_panel import CalculatorPanel  # noqa: E402
from pcassistant.ui.clipboard_panel import ClipboardPanel  # noqa: E402
from pcassistant.ui.help_panel import HelpPanel  # noqa: E402
from pcassistant.ui.notes_panel import NotesPanel  # noqa: E402
from pcassistant.ui.quick_note import QuickNoteWindow  # noqa: E402
from pcassistant.ui.translate_panel import TranslatePanel  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


def _is_independent(w) -> bool:
    # WindowType is a bitmask field (Window=0x1, Tool=0xB): compare the field, not bits.
    return (int(w.windowFlags()) & 0xFF) == int(Qt.WindowType.Window)


@pytest.fixture(params=[
    lambda tmp: CalculatorPanel(),
    lambda tmp: TranslatePanel(),
    lambda tmp: ClipboardPanel(ClipboardHistory(tmp / "clip.json")),
    lambda tmp: HelpPanel(),
    lambda tmp: NotesPanel(NoteStore(tmp / "notes.db")),
    lambda tmp: QuickNoteWindow(NoteStore(tmp / "quick.db")),
], ids=["calculator", "translator", "clipboard", "help", "notes", "quick-note"])
def panel(qapp, tmp_path, request):
    w = request.param(tmp_path)
    yield w
    w.close()
    w.deleteLater()
    qapp.processEvents()


def test_panels_are_independent_windows(panel):
    assert _is_independent(panel), panel.windowFlags()


def test_resizable_panels_have_a_grip_and_no_fixed_width(panel):
    if isinstance(panel, (TranslatePanel, ClipboardPanel, HelpPanel)):
        assert panel.maximumWidth() > panel.minimumWidth()
        assert panel.findChildren(QSizeGrip)


def _mouse(kind, target, global_pos, buttons=Qt.MouseButton.NoButton):
    local = target.mapFromGlobal(global_pos)
    return QMouseEvent(kind, local, global_pos, Qt.MouseButton.LeftButton,
                       buttons, Qt.KeyboardModifier.NoModifier)


def test_calculator_drags_by_its_header_with_grab_offset(qapp):
    panel = CalculatorPanel()
    panel.move(100, 100)
    panel.show()
    qapp.processEvents()
    title = next(w for w in panel.findChildren(QLabel) if w.text() == "Calculator")

    press_at = title.mapToGlobal(QPoint(5, 5))
    QApplication.sendEvent(title, _mouse(QEvent.Type.MouseButtonPress, title, press_at,
                                         Qt.MouseButton.LeftButton))
    QApplication.sendEvent(panel, _mouse(QEvent.Type.MouseMove, panel, QPoint(145, 130),
                                         Qt.MouseButton.LeftButton))
    QApplication.sendEvent(panel, _mouse(QEvent.Type.MouseButtonRelease, panel, QPoint(145, 130)))
    qapp.processEvents()
    # grabbed 5px into the title at window pos (100,100): offset (press_global - 100,100) preserved
    expected = press_at - QPoint(100, 100)
    assert panel.pos() == QPoint(145, 130) - expected
    panel.close(); panel.deleteLater()


def test_calculator_does_not_drag_from_its_field(qapp):
    panel = CalculatorPanel()
    panel.move(100, 100)
    panel.show()
    qapp.processEvents()
    field_press = panel.field.mapToGlobal(QPoint(10, 10))
    QApplication.sendEvent(panel.field, _mouse(QEvent.Type.MouseButtonPress, panel.field, field_press,
                                               Qt.MouseButton.LeftButton))
    QApplication.sendEvent(panel, _mouse(QEvent.Type.MouseMove, panel, QPoint(200, 200),
                                         Qt.MouseButton.LeftButton))
    qapp.processEvents()
    assert panel.pos() == QPoint(100, 100)
    panel.close(); panel.deleteLater()


def test_reopening_a_window_raises_it_without_moving_it(qapp):
    panel = CalculatorPanel()
    panel.show_at()
    qapp.processEvents()
    panel.move(150, 160)
    panel.show_at()
    qapp.processEvents()
    assert panel.pos() == QPoint(150, 160)
    panel.close(); panel.deleteLater()


def test_dismissing_the_launcher_leaves_independent_windows_open(qapp, tmp_path):
    from pcassistant.bootstrap import build_services
    from tests.helpers import FakeBackend

    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: []])
    from pcassistant.ui.main_window import LauncherWindow
    roots = {n: str(tmp_path) for n in ("Home", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    qapp.processEvents()
    w.translate.show()
    w.help.show_help(w.geometry())
    assert w.open_feature("calculator")          # lazily creates + shows the panel
    assert w.calculator_panel is not None
    qapp.processEvents()
    assert w.translate.isVisible() and w.help.isVisible() and w.calculator_panel.isVisible()

    w._dismiss(animate=False, sound=False)
    qapp.processEvents()
    assert not w.isVisible()
    assert w.translate.isVisible()
    assert w.help.isVisible()
    assert w.calculator_panel.isVisible()
    w.close()
    w.deleteLater()
    qapp.processEvents()
