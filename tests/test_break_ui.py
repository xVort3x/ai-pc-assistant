"""Harness sanity for the break-ui tool: ink scanning detects overflow and clean rows."""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication
import pytest

from pcassistant.core.models import ActionType, Kind, Result
from tools import break_ui


@pytest.fixture
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


def test_ink_scan_detects_pixels_past_the_row_edge(qapp):
    img = QImage(300, 68, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.fillRect(QRect(150, 0, 120, 68), QColor(255, 255, 255))
    p.end()
    lo, hi = break_ui.ink_span(img)
    assert lo == 150 and hi >= 269
    finding = break_ui.judge("synthetic", 200, lo, hi, title="x")
    assert finding and finding["kind"] == "OVERFLOW"


def test_short_row_stays_inside_its_width_and_has_ink(qapp):
    res = Result("Quarterly report", Kind.FILE, ActionType.OPEN_PATH, r"C:\q.pdf",
                 subtitle=r"C:\Users\kiank\Documents")
    lo, hi = break_ui.ink_bounds(res, 600, True)
    assert 0 < lo <= hi <= 600
    assert break_ui.judge("short", 600, lo, hi, title=res.title) is None
