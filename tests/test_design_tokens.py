"""Launcher surfaces read the astryx-vocabulary geometry and tint tokens, never literals."""
from __future__ import annotations

import inspect
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionViewItem  # noqa: E402

from pcassistant.core.models import ActionType, Kind, Result  # noqa: E402
from pcassistant.core.settings import DEFAULT_THEME  # noqa: E402
from pcassistant.ui import band_shell, glass, theme, widgets  # noqa: E402
from pcassistant.ui.widgets import ResultDelegate, ResultModel, elide_title  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


@pytest.fixture(autouse=True)
def default_theme(qapp):
    theme.apply_theme(DEFAULT_THEME, qapp)
    yield
    theme.apply_theme(DEFAULT_THEME, qapp)


def _paint_selected(qapp, text: str, width: int = 600) -> QImage:
    model = ResultModel()
    model.set_results([Result(text, Kind.APP, ActionType.LAUNCH, r"C:\Apps\Tool.exe")])
    model.searched = True
    delegate = ResultDelegate()
    img = QImage(width, 60, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, width, 60)
    option.state = QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Selected
    p = QPainter(img)
    delegate.paint(p, option, model.index(0))
    p.end()
    return img


def test_row_paint_uses_theme_geometry():
    assert widgets.ROW_PAD_X == theme.ROW_PAD_X == theme.SPACE["3"]
    assert widgets.ROW_RADIUS == theme.radius("element")
    assert widgets.ICON_TILE == theme.ICON_TILE == 30
    assert band_shell.BAND_PAD_X == theme.ROW_PAD_X
    assert band_shell.BAND_GAP == theme.SPACE["2"]
    assert band_shell.BAND_HEIGHT == theme.SPACE["6"] + theme.SPACE["5"]


def test_selected_row_tint_is_token_derived(qapp):
    expected = theme.qcolor("ACCENT", theme.SELECTED_TINT_ALPHA)
    assert widgets.selection_tint().rgba() == expected.rgba()

    theme.apply_theme("midnight", qapp)
    mid = _paint_selected(qapp, "x").pixelColor(6, 30)
    theme.apply_theme("light", qapp)
    light = _paint_selected(qapp, "x").pixelColor(6, 30)

    assert mid.alpha() == theme.SELECTED_TINT_ALPHA
    assert light.alpha() == theme.SELECTED_TINT_ALPHA
    assert light.red() < 40 and mid.red() > 180    # light accent is blue; midnight accent is gray


def test_row_title_is_elided_with_ellipsis(qapp):
    font = widgets._font(theme.ROW_TITLE_PX)
    title = "Northwind Quarterly Forecast " * 12
    width = 120
    expected = QFontMetrics(font).elidedText(title, Qt.TextElideMode.ElideRight, width)
    assert elide_title(title, font, width) == expected
    assert "…" in expected

    img = _paint_selected(qapp, title)
    ink = [x for x in range(img.width()) for y in range(20, 45, 3) if img.pixelColor(x, y).alpha() > 8]
    assert ink, "title ink vanished"
    assert max(ink) < img.width()


def test_glass_panel_default_radius_is_container_token():
    assert glass.RADIUS == theme.PANEL_RADIUS == theme.radius("container")
    default = inspect.signature(glass.paint_glass).parameters["radius"].default
    assert default == theme.PANEL_RADIUS
