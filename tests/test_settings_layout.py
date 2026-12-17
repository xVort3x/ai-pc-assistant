"""Settings dialog must not clip controls at any page.

Regression coverage for the reported cut-off fields: the content column is
narrow (dialog − 168px sidebar − page margins = 408px at the 620px floor) and
several form labels are long, so forms used to push their fields past the
right edge where the horizontal scrollbar is disabled.

Font metrics differ between the offscreen platform (used suite-wide) and real
Windows, so these asserts are structural and font-independent: forms must
wrap long-labelled rows, editable row widgets must fit the column width from
their fixed/minimum widths alone, the dialog must not shrink below its
design width, and sidebar labels must stay short. Visual confirmation with
real fonts is a separate manual check.
"""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFormLayout, QHBoxLayout  # noqa: E402

from pcassistant.core.settings import SettingsStore  # noqa: E402
from pcassistant.ui.settings_dialog import (SettingsDialog, _ShortcutRow,  # noqa: E402
                                            _SnippetRow, _TriggerRow)

from pcassistant.ui import theme  # noqa: E402

CONTENT_WIDTH = theme.SETTINGS_MIN_W - theme.SETTINGS_SIDEBAR - 44  # dialog − sidebar − content inset


@pytest.fixture(scope="module")
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


@pytest.fixture()
def dlg(qapp):
    d = SettingsDialog(SettingsStore())
    d.show()
    qapp.processEvents()
    yield d
    d.close()
    d.deleteLater()
    qapp.processEvents()


def test_all_forms_wrap_instead_of_overflowing(dlg):
    """Every form must wrap long-labelled rows and let fields grow/shrink."""
    forms = dlg.findChildren(QFormLayout)
    assert forms, "expected the dialog's forms to exist"
    for form in forms:
        assert form.rowWrapPolicy() == QFormLayout.RowWrapPolicy.WrapLongRows
        assert form.fieldGrowthPolicy() == QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow


def test_dialog_never_shrinks_below_its_design_width(dlg):
    assert dlg.minimumWidth() >= theme.SETTINGS_MIN_W


def _row_minimum(row) -> int:
    """Width the row needs from fixed/minimum widths alone (font-independent)."""
    layout = row.layout()
    assert isinstance(layout, QHBoxLayout)
    total = layout.spacing() * max(0, layout.count() - 1)
    for i in range(layout.count()):
        w = layout.itemAt(i).widget()
        if w is not None:
            total += w.maximumWidth() if w.minimumWidth() == w.maximumWidth() else w.minimumWidth()
    return total


@pytest.mark.parametrize("make_row", [
    lambda: _ShortcutRow("n", "t", "Ctrl+Alt+Space"),
    lambda: _SnippetRow(";x", "value", "label"),
    lambda: _TriggerRow("!t", "terminal", "Terminal"),
])
def test_editable_rows_fit_the_content_column(qapp, make_row):
    assert _row_minimum(make_row()) <= CONTENT_WIDTH


def test_sidebar_labels_stay_short(dlg):
    """Sidebar buttons clip long text (see 'Triggers & shortcuts'); keep labels short."""
    for btn in dlg._side_btns:
        assert len(btn.text().strip()) <= 16, btn.text()


def test_form_labels_sit_against_their_fields(dlg):
    """Right-aligned labels + deliberate rhythm: proximity must imply relationship."""
    from PySide6.QtCore import Qt
    for form in dlg.findChildren(QFormLayout):
        assert form.labelAlignment() & Qt.AlignmentFlag.AlignRight
        assert form.verticalSpacing() == 10
        assert form.horizontalSpacing() == 14


def test_search_page_note_is_not_duplicated(dlg):
    from PySide6.QtWidgets import QLabel
    texts = [w.text() for w in dlg.findChildren(QLabel)]
    note = "Your own index answers first; Everything, Raycast's recent files and Windows Search take over when it can't. Nothing leaves this PC."
    assert texts.count(note) == 1


def test_page_headings_track_tighter(dlg):
    """Large text gets negative tracking (Apple typography §15)."""
    from PySide6.QtGui import QFont
    for i in range(dlg.stack.count()):
        page = dlg.stack.widget(i).widget()
        heading = page.layout().itemAt(0).widget()
        spacing = heading.font().letterSpacing()
        value = spacing[1] if isinstance(spacing, tuple) else spacing
        assert heading.font().letterSpacingType() == QFont.SpacingType.PercentageSpacing
        assert value == pytest.approx(97.0)
