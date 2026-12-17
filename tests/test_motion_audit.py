"""Motion audit: every animation is short, unified, and collapses under reduced motion."""
from __future__ import annotations

import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from pcassistant.core.models import ActionType, Kind, Mode, Result  # noqa: E402
from pcassistant.ui import anim, motion, panel_anim, smooth  # noqa: E402
from pcassistant.ui.hover_band import GLIDE_MS  # noqa: E402
from pcassistant.ui.panel_anim import fade_in, pop_in, slide_in  # noqa: E402
from pcassistant.ui.smooth import SmoothListView  # noqa: E402
from pcassistant.ui.widgets import ResultModel  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


@pytest.fixture(autouse=True)
def motion_on():
    motion.set_enabled(True)
    yield
    motion.set_enabled(True)


@pytest.fixture
def window(qapp, tmp_path):
    from pcassistant.bootstrap import build_services
    from pcassistant.plugins.app_index import AppEntry
    from pcassistant.ui.main_window import LauncherWindow
    from tests.helpers import FakeBackend, builtin_preview

    apps = [AppEntry("Spotify", r"C:\Apps\Spotify.exe", "Application", {"Path": r"C:\Apps\Spotify.exe"})]
    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: apps])
    svc.index.refresh()
    builtin_preview(svc)
    roots = {n: str(tmp_path) for n in ("Home", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    yield w
    w.details.close()
    w.close()


def _three_rows() -> ResultModel:
    model = ResultModel()
    model.set_results([Result(f"row {i}", Kind.APP, ActionType.LAUNCH, rf"C:\Apps\Tool{i}.exe")
                       for i in range(3)])
    return model


def test_all_motion_durations_stay_under_250ms():
    durations = [anim.INTRO_MS, anim.OUTRO_MS, smooth.REVEAL_MS,
                 panel_anim.SLIDE_MS, panel_anim.FADE_MS, panel_anim.POP_MS, GLIDE_MS]
    assert all(0 < d <= 250 for d in durations), durations
    assert motion.scroll_duration(10_000) <= 320
    assert smooth.REVEAL_MS == 140
    assert smooth.REVEAL_STAGGER == 0.015
    assert smooth.REVEAL_CAP == 0.09


def test_motion_off_collapses_durations_and_reveal(qapp):
    motion.set_enabled(False)
    try:
        assert motion.ms(140) == 0
        assert motion.scroll_duration(500) == 0
        view = SmoothListView()
        view.setModel(_three_rows())
        view.start_reveal()
        assert view._reveal_on is False
        assert view.reveal_for(0) == 1.0
        view.deleteLater()
        qapp.processEvents()
    finally:
        motion.set_enabled(True)


def test_reveal_progress_is_monotonic_and_bounded():
    kw = dict(duration_ms=140, stagger_s=0.015, cap_s=0.09)
    assert motion.reveal_progress(0.0, 0, **kw) == 0.0
    assert motion.reveal_progress(0.09 + 0.14, 100, **kw) == 1.0
    assert motion.reveal_progress(0.09, 100, **kw) == 0.0          # delay is capped at cap_s
    assert motion.reveal_progress(0.075, 5, **kw) == 0.0           # row 5 waits 5 * stagger
    assert motion.reveal_progress(0.0, 0, duration_ms=0, stagger_s=0.0, cap_s=0.0) == 1.0
    for step in range(60):
        elapsed = step / 100
        for row in (0, 5, 100):
            now = motion.reveal_progress(elapsed, row, **kw)
            assert 0.0 <= now <= 1.0
            assert now >= motion.reveal_progress(max(0.0, elapsed - 0.01), row, **kw)
            assert now <= motion.reveal_progress(elapsed, 0, **kw)


def test_reveal_starts_only_on_summon_mode_or_first_results(window):
    calls: list[int] = []
    window.list.start_reveal = lambda: calls.append(1)

    window.summon()
    assert len(calls) == 1

    for text in ("a", "ab"):
        window.edit.setText(text)
        window._on_text(text)
        window._refresh()
    assert len(calls) == 1

    window._set_mode(Mode.FILES)
    assert len(calls) == 2


def test_panel_anim_helpers_snap_when_motion_off(qapp):
    motion.set_enabled(False)
    try:
        w = QWidget()
        w.resize(100, 60)
        fade_in(w, True, 140)
        assert w.graphicsEffect() is None
        assert getattr(w, "_fade_anim", None) is None

        target = QPoint(40, 40)
        slide_in(w, target, True, dy=10, duration=180)
        assert w.pos() == target
        assert w.windowOpacity() == 1.0

        w.move(10, 10)
        pop_in(w, True, dy=8, duration=140)
        assert w.pos() == QPoint(10, 10)
        assert w.graphicsEffect() is None
        w.deleteLater()
        qapp.processEvents()
    finally:
        motion.set_enabled(True)


def test_reduced_motion_setting_wires_to_motion_module(window):
    from pcassistant.ui.main_window import LauncherWindow

    settings = window.s.settings
    settings.value.animations_enabled = False
    try:
        second = LauncherWindow(window.s, window.tab_roots, auto_hide=False, sync=True)
        try:
            assert motion.ENABLED is False
        finally:
            second.details.close()
            second.close()

        settings.value.animations_enabled = True
        window._apply_motion_setting()
        assert motion.ENABLED is True
        settings.value.animations_enabled = False
        window._apply_motion_setting()
        assert motion.ENABLED is False
    finally:
        settings.value.animations_enabled = True
        motion.set_enabled(True)
