"""Golden matrix: every shot renders, motion settles to one frame, settings survive 200% text."""
from __future__ import annotations

import os
import re
from dataclasses import replace

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pcassistant.core.settings import DEFAULT_THEME  # noqa: E402
from pcassistant.ui import theme  # noqa: E402
from pcassistant.ui.settings_dialog import SettingsDialog  # noqa: E402
from tools import capture_launcher  # noqa: E402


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


def _sampled(img, step: int = 4):
    for y in range(0, img.height(), step):
        for x in range(0, img.width(), step):
            yield x, y, img.pixelColor(x, y)


def _ink_fraction(img) -> float:
    points = list(_sampled(img))
    return sum(1 for _, _, c in points if c.alpha() > 8) / len(points)


def _text_rows(img, step: int = 4, threshold: int = 14) -> list[int]:
    """Rows carrying text: rows with many distinct sampled colours (a flat fill has few)."""
    rows = []
    for y in range(0, img.height(), step):
        colors = {img.pixelColor(x, y).rgba() for x in range(0, img.width(), step)}
        if len(colors) >= threshold:
            rows.append(y)
    return rows


@pytest.mark.parametrize("shot", capture_launcher.SHOTS,
                         ids=[s.name for s in capture_launcher.SHOTS])
def test_every_shot_renders_non_blank_and_in_bounds(qapp, shot):
    shot = replace(shot, scale=1.0)          # the full 2x matrix is produced by the tool
    img = capture_launcher.render(shot)
    assert not img.isNull()
    assert img.size() == capture_launcher.expected_size(shot)
    assert _ink_fraction(img) > 0.01
    rows = _text_rows(img)
    assert len(rows) >= (4 if shot.surface == "results" else 8)
    assert rows[-1] - rows[0] >= (100 if shot.surface == "results" else 200)   # text across the surface
    ink = [(x, y) for x, y, c in _sampled(img) if c.alpha() > 8]
    assert ink
    assert max(x for x, _ in ink) < img.width()
    assert max(y for _, y in ink) < img.height()


@pytest.mark.parametrize("surface", ["results", "settings"])
def test_two_x_pair_renders_at_double_size(qapp, surface):
    shot = next(s for s in capture_launcher.SHOTS
                if s.width == 600 and s.scale == 2.0 and s.theme == "midnight"
                and s.surface == surface and s.motion)
    img = capture_launcher.render(shot)
    assert img.size() == capture_launcher.expected_size(shot)
    assert _ink_fraction(img) > 0.01


def test_motion_on_and_off_final_frames_match(qapp):
    on = capture_launcher.render(capture_launcher.Shot("on", 600, 1.0, "midnight", "results", True))
    off = capture_launcher.render(capture_launcher.Shot("off", 600, 1.0, "midnight", "results", False))
    assert bytes(on.constBits()) == bytes(off.constBits())


def _doubled(font: QFont) -> QFont:
    out = QFont(font)
    if out.pixelSize() > 0:
        out.setPixelSize(out.pixelSize() * 2)
    elif out.pointSizeF() > 0:
        out.setPointSizeF(out.pointSizeF() * 2)
    return out


def _scaled_qss(qss: str, scale: float) -> str:
    return re.sub(r"font-size:\s*(\d+(?:\.\d+)?)px",
                  lambda m: f"font-size: {round(float(m.group(1)) * scale)}px", qss)


def test_settings_fits_at_200_percent(qapp, tmp_path):
    from pcassistant.bootstrap import build_services
    from tests.helpers import FakeBackend, builtin_preview

    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[])
    builtin_preview(svc)
    old_font = qapp.font()
    dlg = SettingsDialog(svc.settings, page="appearance")
    try:
        qapp.setFont(_doubled(old_font))
        dlg.setStyleSheet(_scaled_qss(theme.QSS, 2.0))
        dlg.show()
        qapp.processEvents()
        assert theme.SETTINGS_MIN_W <= dlg.width() <= theme.SETTINGS_MAX_W
        assert len(dlg._side_btns) == 8
        side = dlg._side_btns[0].parentWidget()
        for btn in dlg._side_btns:
            assert btn.isVisible()
            assert btn.geometry().bottom() <= side.height()
    finally:
        qapp.setFont(old_font)
        dlg.close()
