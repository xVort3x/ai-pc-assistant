"""Built-in feature rows render their own glyph, distinct per feature."""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from pcassistant.core import features
from pcassistant.core.models import Kind, SearchContext
from pcassistant.plugins.features import FeaturesPlugin
from pcassistant.ui import icons, theme, widgets

CTX = SearchContext()


@pytest.fixture
def qapp():
    app = QApplication.instance() or QApplication([])
    widgets.clear_caches()
    icons._cache.clear()
    yield app
    widgets.clear_caches()
    icons._cache.clear()


def test_every_feature_row_uses_its_glyph_not_a_letter_tile(qapp):
    plugin = FeaturesPlugin()
    for f in features.FEATURES:
        rows = [r for r in plugin.search(f.title, CTX) if r.target == f.id]
        assert rows, f"no row for feature {f.id}"
        row = rows[0]
        assert row.kind is Kind.FEATURE
        widgets.clear_caches()
        pm = widgets.app_icon_pixmap(row, 32)
        expected = icons.glyph(f.glyph, 32, theme.ACCENT)
        assert pm.cacheKey() == expected.cacheKey(), f.id


def test_feature_glyphs_are_distinct():
    glyphs = [f.glyph for f in features.FEATURES]
    assert len(set(glyphs)) == len(glyphs) == len(features.FEATURES)


def test_every_feature_glyph_draws_ink(qapp):
    for f in features.FEATURES:
        pm = icons.glyph(f.glyph, 24, theme.ACCENT)
        img = pm.toImage()
        ink = 0
        for y in range(img.height()):
            for x in range(img.width()):
                if img.pixelColor(x, y).alpha() > 32:
                    ink += 1
        assert ink > 20, f"{f.id} ({f.glyph}) drew {ink} ink pixels"
