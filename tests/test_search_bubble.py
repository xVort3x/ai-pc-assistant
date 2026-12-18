"""The search card's pop geometry and the widget itself, on the offscreen platform."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, QSize, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pcassistant.core.winsearch import Hit  # noqa: E402
from pcassistant.ui import search_bubble as sb  # noqa: E402

BAND = (100, 10, 500, 56)
CARD = (200, 72, 460, 184)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def bubble(qapp):
    w = sb.BubblePopup()
    yield w
    w.close(); w.deleteLater(); qapp.processEvents()


def test_box_lands_exactly_on_the_target():
    x, y, w, h = sb.bubble_box(BAND, CARD, 1.0)
    assert (round(x), round(y), round(w), round(h)) == CARD


def test_box_starts_small_and_centred_on_the_band():
    x, y, w, h = sb.bubble_box(BAND, CARD, 0.0)
    assert w < CARD[2] and h < CARD[3]
    assert round(x + w / 2) == round(BAND[0] + BAND[2] / 2)     # grows out of the field
    assert y > CARD[1]                                          # and rises into place

def test_box_overshoots_before_settling():
    peak = max(sb.bubble_box(BAND, CARD, t / 20)[2] for t in range(1, 20))
    assert peak > CARD[2]                                       # back-out puts it past full size


def test_radius_is_a_bubble_while_small():
    from pcassistant.ui import theme
    assert sb.bubble_radius(460, 184, 1.0) == pytest.approx(float(theme.PANEL_RADIUS))
    assert sb.bubble_radius(396, 158, 0.0) > 60


def test_position_hangs_under_the_band_then_flips():
    band = QRect(100, 10, 500, 56)
    screen = QRect(0, 0, 1920, 1040)
    size = QSize(460, 184)
    low = sb.bubble_position(band, size, screen)
    assert low.y() == band.bottom() + 6 and low.x() == band.center().x() - 230
    high = sb.bubble_position(QRect(100, 900, 500, 56), size, screen)
    assert high.y() + size.height() <= 900                      # no room below: it goes above


def test_position_stays_on_screen():
    pos = sb.bubble_position(QRect(1900, 10, 20, 56), QSize(460, 184), QRect(0, 0, 1920, 1040))
    assert pos.x() + 460 <= 1920 - 8


def test_card_height_counts_the_header_and_rows():
    assert sb.card_height(3) == sb.card_height(3, True) > sb.card_height(0)
    assert sb.card_height(3) - sb.card_height(0) == 3 * sb.ROW_H
    assert sb.card_height(3, False) + sb.HEADER_H == sb.card_height(3)


def test_open_without_hits_shows_nothing(bubble):
    bubble.open_at(QRect(100, 10, 500, 56), [], "Windows Search", animate=False)
    assert not bubble.isVisible()


def test_open_places_the_card_under_the_band(bubble, qapp):
    band = QRect(100, 10, 500, 56)
    hits = [Hit("a.txt", r"C:\x\a.txt"), Hit("b.png", r"C:\x\b.png")]
    bubble.open_at(band, hits, "Windows Search", animate=False)
    qapp.processEvents()
    assert bubble.isVisible()
    assert bubble.width() == sb.WIDTH
    assert bubble.height() == sb.card_height(2)
    assert bubble.y() > band.bottom()


def test_open_animates_from_the_small_box(bubble, qapp):
    band = QRect(100, 10, 500, 56)
    bubble.open_at(band, [Hit("a.txt", r"C:\x\a.txt")], "Windows Search", animate=True)
    assert bubble.width() < sb.WIDTH                 # first frame is the popped-out box
    bubble.hide()


def test_clicking_a_row_hands_back_its_path(bubble, qapp):
    picked = []
    bubble.opened.connect(picked.append)
    bubble.open_at(QRect(100, 10, 500, 56), [Hit("a.txt", r"C:\x\a.txt")], "Windows Search", animate=False)
    qapp.processEvents()
    row = bubble._lay.itemAt(1).widget()             # item 0 is the header
    QTest.mouseClick(row, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
    assert picked == [r"C:\x\a.txt"]
