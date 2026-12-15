"""Interruptible motion: re-targeting continues from the value on screen.

Covers the Apple-design pass: panel animations and the hover band must not
teleport back to their start when re-targeted mid-flight, and scroll duration
must grow with distance instead of being one fixed rush.
"""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect, QScrollBar, QWidget  # noqa: E402

from pcassistant.ui.hover_band import HoverBand  # noqa: E402
from pcassistant.ui.panel_anim import fade_in, pop_in, slide_in  # noqa: E402
from pcassistant.ui.smooth import SmoothScroller  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


@pytest.fixture()
def host(qapp):
    w = QWidget()
    w.resize(300, 200)
    w.show()
    qapp.processEvents()
    yield w
    w.close()
    w.deleteLater()
    qapp.processEvents()


def _pump(qapp, ms=50):
    QTest.qWait(ms)


def test_slide_in_retargets_from_current_position_and_opacity(qapp, host):
    slide_in(host, QPoint(100, 100), True, dy=10, duration=180)
    _pump(qapp, 50)
    pos_before, opacity_before = host.pos(), host.windowOpacity()
    assert pos_before.y() < 110                      # already travelling up

    slide_in(host, QPoint(200, 100), True, dy=10, duration=180)
    assert host.pos() == pos_before                  # no teleport back to a start offset
    assert host.windowOpacity() <= opacity_before + 0.01
    assert host.windowOpacity() < 1.0


def test_pop_in_retargets_from_current_position(qapp, host):
    host.move(100, 100)
    pop_in(host, True, dy=8, duration=160)
    _pump(qapp, 40)
    pos_before = host.pos()
    assert pos_before.y() < 108

    pop_in(host, True, dy=8, duration=160)
    assert host.pos() == pos_before


def test_fade_in_retargets_from_current_opacity(qapp, host):
    fade_in(host, True, duration=300, start=0.0)
    _pump(qapp, 70)
    fx = host.graphicsEffect()
    assert isinstance(fx, QGraphicsOpacityEffect)
    mid = fx.opacity()
    assert 0.0 < mid < 1.0

    fade_in(host, True, duration=300, start=0.0)
    fx = host.graphicsEffect()
    assert isinstance(fx, QGraphicsOpacityEffect)
    assert abs(fx.opacity() - mid) < 0.15            # continues from here, no flash to 0 or 1


def test_hover_band_glides_and_retargets_without_teleporting(qapp):
    band = HoverBand(qapp, animate=True)
    band._timer.stop()
    a, b = QRect(10, 10, 80, 30), QRect(200, 120, 80, 30)
    band._show_rect(a)
    qapp.processEvents()
    assert band.geometry() == a

    band._show_rect(b)
    assert band.geometry() == a                      # glide started; not teleported to b
    for _ in range(40):
        _pump(qapp, 10)
        if band.geometry() == b:
            break
    assert band.geometry() == b
    band.close(); band.deleteLater()


def test_hover_band_snaps_when_animation_is_off(qapp):
    band = HoverBand(qapp, animate=False)
    band._timer.stop()
    band._show_rect(QRect(10, 10, 80, 30))
    band._show_rect(QRect(200, 120, 80, 30))
    assert band.geometry() == QRect(200, 120, 80, 30)
    band.close(); band.deleteLater()


def test_scroller_duration_grows_with_distance(qapp):
    bar = QScrollBar()
    bar.setRange(0, 1000)
    bar.setValue(0)
    scroller = SmoothScroller(bar)

    scroller.scroll_to(20)
    short = scroller.anim.duration()
    scroller.scroll_to(1000)
    long = scroller.anim.duration()

    assert 90 <= short < long <= 320
