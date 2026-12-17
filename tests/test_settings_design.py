"""Apple-design pass on Settings: token-only colour, token dimensions, 8 pages, nav QSS."""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget  # noqa: E402

from pcassistant.core.settings import DEFAULT_THEME, SettingsStore  # noqa: E402
from pcassistant.ui import theme  # noqa: E402
from pcassistant.ui.settings_dialog import (SettingsDialog, _SnippetRow,  # noqa: E402
                                            _ShortcutRow, _TriggerRow)

SRC = Path(__file__).resolve().parents[1] / "pcassistant" / "ui" / "settings_dialog.py"
PAGES = ["general", "appearance", "search", "ai", "privacy", "triggers", "snippets", "advanced"]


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


def test_settings_dialog_has_no_literal_colors():
    text = SRC.read_text(encoding="utf-8")
    hits = re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", text)
    assert hits == [], hits


def test_settings_uses_token_dimensions(dlg):
    assert dlg.minimumWidth() == theme.SETTINGS_MIN_W
    assert dlg.maximumWidth() == theme.SETTINGS_MAX_W
    side = dlg.findChild(QWidget, "settingsside")
    assert side is not None
    assert side.width() == theme.SETTINGS_SIDEBAR
    assert side.minimumWidth() == side.maximumWidth() == theme.SETTINGS_SIDEBAR


def test_all_eight_pages_exist_and_are_reachable(dlg, qapp):
    assert dlg._page_ids == PAGES
    assert dlg.stack.count() == len(PAGES)
    for i, btn in enumerate(dlg._side_btns):
        btn.click()
        qapp.processEvents()
        assert dlg.stack.currentIndex() == i
        assert btn.isChecked()


def test_settings_nav_is_styled_by_theme_qss():
    try:
        theme.apply_theme("midnight")
        assert "#settingsside" in theme.QSS
        assert "#settingsnav" in theme.QSS
        assert f"border-radius: {theme.radius('element')}px" in theme.QSS
        assert f"{theme.BORDER_WIDTH * 2}px solid" in theme.QSS
        theme.apply_theme("light")
        assert "232,232,232" not in theme.QSS
        assert "rgba(" in theme.QSS
    finally:
        theme.apply_theme(DEFAULT_THEME)


def _row_minimum(row) -> int:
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
def test_editable_rows_fit_the_token_content_width(qapp, make_row):
    content = theme.SETTINGS_MIN_W - theme.SETTINGS_SIDEBAR - 44
    assert _row_minimum(make_row()) <= content
