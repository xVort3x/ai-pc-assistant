"""Harness sanity for the break-ui tool: ink scanning detects overflow and clean rows."""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication
import pytest

from pcassistant.bootstrap import build_services
from pcassistant.core.models import ActionType, Kind, Result
from pcassistant.plugins.app_index import AppEntry
from pcassistant.ui.main_window import LauncherWindow
from pcassistant.ui.widgets import ResultModel
from tests.helpers import FakeBackend, builtin_preview
from tools import break_ui

APPS = [AppEntry("Spotify", r"C:\Apps\Spotify.exe", "Application", {"Path": r"C:\Apps\Spotify.exe"})]
WORST_CASES = break_ui.worst_case_results()


@pytest.fixture
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


@pytest.fixture
def window(qapp, tmp_path):
    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: APPS])
    svc.index.refresh()
    builtin_preview(svc)
    svc.settings.value.compact_mode = False       # full layout: the list is visible even when empty
    roots = {n: str(tmp_path) for n in ("Home", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    qapp.processEvents()
    yield w
    w.details.close()
    w.close()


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


@pytest.mark.parametrize("width", break_ui.WIDTHS)
@pytest.mark.parametrize("name,res", WORST_CASES, ids=[name for name, _ in WORST_CASES])
def test_worst_case_rows_never_overflow(qapp, name, res, width):
    for selected in (True, False):
        state = "selected" if selected else "unselected"
        lo, hi = break_ui.ink_bounds(res, width, selected)
        assert 0 <= lo <= hi <= width, (name, width, state, lo, hi)
        assert break_ui.judge(name, width, lo, hi, title=res.title) is None, (name, width, state)
        if res.title.strip():
            assert hi > 0, f"{name} @ {width}px {state}: title vanished"


def test_feature_rows_and_note_rows_paint_inside_row(qapp):
    cases = break_ui.feature_note_results()
    assert any(res.kind is Kind.FEATURE for _, res in cases)
    assert any(res.action is ActionType.OPEN_NOTES for _, res in cases)
    for name, res in cases:
        for width in break_ui.WIDTHS:
            for selected in (True, False):
                lo, hi = break_ui.ink_bounds(res, width, selected)
                assert 0 <= lo <= hi <= width, (name, width, lo, hi)
                assert break_ui.judge(name, width, lo, hi, title=res.title) is None
                assert hi > 0, f"{name} @ {width}px: nothing painted"


def test_zero_results_empty_state_is_clean(window):
    window.model.set_results([], sections=False)
    window._fit_list()
    window._fit_window()
    assert window.model.rowCount() == 0
    pixmap = window.list.viewport().grab()
    assert not pixmap.isNull()
    image = pixmap.toImage()
    assert image.size() == window.list.viewport().size()
    lo, hi = break_ui.ink_span(image)
    assert (lo, hi) == (0, 0), "the empty list painted ghost ink"


def test_500_rows_model_rowcount_and_paint(qapp):
    model = ResultModel()
    model.set_results([break_ui.R(f"file_{i:04}.pdf", Kind.FILE, subtitle=rf"C:\d\sub{i % 7}")
                       for i in range(500)], sections=False, searched=True)
    assert model.rowCount() == 500
    last = model.result_at(499)
    lo, hi = break_ui.row_ink(model, 499, 600)
    assert 0 < lo <= hi <= 600
    assert break_ui.judge("last row", 600, lo, hi, title=last.title) is None

    ok, line = break_ui.large_model_report()
    assert ok, line
