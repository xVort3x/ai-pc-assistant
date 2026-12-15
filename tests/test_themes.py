"""Selectable launcher themes: registry, persistence, and whole-launcher apply."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from pcassistant.core.settings import DEFAULT_THEME, Settings, SettingsStore, THEMES  # noqa: E402
from pcassistant.ui import preview_web, theme  # noqa: E402
from pcassistant.ui.glass import paint_glass  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def restore_theme(qapp):
    theme.apply_theme(DEFAULT_THEME, qapp)
    yield
    theme.apply_theme(DEFAULT_THEME, qapp)


def test_theme_registry_and_invalid_settings_value():
    assert set(THEMES).issubset(set(theme.theme_ids()))
    assert Settings(theme="does-not-exist").sanitized().theme == DEFAULT_THEME


def test_settings_offers_every_theme_the_ui_can_paint():
    """The settings whitelist and the palette registry must not drift apart."""
    assert set(THEMES) == set(theme.theme_ids())


def test_every_palette_defines_the_same_slots():
    slots = set(next(iter(theme._PALETTES.values())))
    for name, palette in theme._PALETTES.items():
        assert set(palette) == slots, name


@pytest.mark.parametrize("name", theme.theme_ids())
def test_each_theme_applies_and_leaves_no_raw_white(qapp, name):
    theme.apply_theme(name, qapp)
    assert theme.NAME == name
    assert "rgba(255,255,255" not in theme.QSS          # every wash comes from the palette
    assert theme.QSS.strip()


def test_apply_theme_changes_sheet_and_app(qapp):
    before = theme.QSS
    theme.apply_theme("iris", qapp)
    assert theme.NAME == "iris"
    assert theme.QSS != before
    assert qapp.styleSheet() == theme.QSS
    assert theme.BG == "#0b0a14"


def test_theme_overlays_come_from_the_palette(qapp):
    theme.apply_theme("iris", qapp)
    assert "rgba(255,255,255" not in theme.QSS
    assert theme.rgba("TEXT", 0.14) in theme.QSS
    assert theme.rgba("DANGER", 0.22) in theme.QSS


def test_live_widget_styles_refresh_on_theme_change(qapp):
    widget = QWidget()
    theme.set_style(widget, "QWidget{background:rgba(255,255,255,0.05);}")

    theme.apply_theme("forest", qapp)

    assert widget.styleSheet() == theme.css("QWidget{background:rgba(255,255,255,0.05);}")
    assert theme.rgba("TEXT", 0.05) in widget.styleSheet()
    widget.close(); widget.deleteLater(); qapp.processEvents()


def test_glass_and_preview_follow_theme(qapp):
    def sample_glass():
        image = QImage(120, 80, QImage.Format.Format_ARGB32)
        painter = QPainter(image)
        paint_glass(painter, QRectF(0, 0, 120, 80), mode="solid")
        painter.end()
        return image.pixelColor(60, 40)

    theme.apply_theme("midnight", qapp)
    midnight = sample_glass()
    midnight_css = preview_web.document_css()

    theme.apply_theme("iris", qapp)
    assert sample_glass() != midnight
    assert theme.BG in preview_web.document_css()
    assert preview_web.document_css() != midnight_css


def test_settings_dialog_exposes_theme_choice(qapp):
    from pcassistant.ui.settings_dialog import SettingsDialog

    d = SettingsDialog(SettingsStore())
    ids = [d.theme.itemData(i) for i in range(d.theme.count())]
    assert set(THEMES).issubset(ids)
    d.theme.setCurrentIndex(ids.index("forest"))
    assert d.result_settings().theme == "forest"
    d.close(); d.deleteLater(); qapp.processEvents()
