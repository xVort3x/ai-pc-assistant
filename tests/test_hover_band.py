"""Native feedback: icon buttons keep gray hover; only searched rows highlight."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import (QApplication, QLineEdit, QListWidget, QPushButton,  # noqa: E402
                               QStyle, QStyleOptionButton, QStyleOptionViewItem, QWidget)

from pcassistant.core.models import ActionType, Kind, Mode, Result  # noqa: E402
from pcassistant.core.settings import DEFAULT_THEME  # noqa: E402
from pcassistant.ui import theme  # noqa: E402
from pcassistant.ui.hover_band import HoverBand  # noqa: E402
from pcassistant.ui.widgets import ResultDelegate, ResultModel  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def default_theme(qapp):
    theme.apply_theme(DEFAULT_THEME, qapp)
    yield
    theme.apply_theme(DEFAULT_THEME, qapp)


def _paint_button(button, state):
    image = QImage(button.size(), QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    option = QStyleOptionButton()
    option.initFrom(button)
    option.rect = button.rect()
    option.state = state
    painter = QPainter(image)
    button.style().drawControl(QStyle.ControlElement.CE_PushButton, option, painter, button)
    painter.end()
    return image.pixelColor(5, image.height() // 2)


def _paint_row(delegate, index, state):
    image = QImage(300, 60, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, 300, 60)
    option.state = state
    painter = QPainter(image)
    delegate.paint(painter, option, index)
    painter.end()
    return image.pixelColor(6, 30)


@pytest.fixture
def row_delegate():
    from PySide6.QtWidgets import QWidget

    host = QWidget()
    host.mode = Mode.APPS
    model = ResultModel()
    model.set_results([Result("Claude", Kind.APP, ActionType.LAUNCH, r"C:\Apps\Claude.lnk")])
    delegate = ResultDelegate(host)
    yield host, delegate, model, model.index(0)


def test_icon_button_hover_and_press_paint_gray(qapp):
    button = QPushButton()
    button.setObjectName("iconbtn")
    button.resize(80, 40)
    button.style().polish(button)

    plain = _paint_button(button, QStyle.StateFlag.State_Enabled)
    hover = _paint_button(button, QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_MouseOver)
    pressed = _paint_button(button, QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Sunken)

    assert plain.alpha() == 0
    assert hover.alpha() == 35 and hover.red() > 200
    assert hover.red() == hover.green() == hover.blue()
    assert pressed.alpha() == 51 and pressed.red() > 200
    assert pressed.red() == pressed.green() == pressed.blue()


def test_default_apps_selection_has_no_fill(row_delegate):
    host, delegate, _, index = row_delegate
    host.mode = Mode.APPS

    plain = _paint_row(delegate, index, QStyle.StateFlag.State_Enabled)
    selected = _paint_row(delegate, index,
                          QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Selected)

    assert plain.alpha() == 0
    assert selected.alpha() == 0


def test_default_files_selection_has_no_fill(row_delegate):
    host, delegate, _, index = row_delegate
    host.mode = Mode.FILES

    selected = _paint_row(delegate, index,
                          QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Selected)

    assert selected.alpha() == 0


def test_searched_selection_gets_the_keyboard_highlight(row_delegate):
    _, delegate, model, index = row_delegate
    model.searched = True

    selected = _paint_row(delegate, index,
                          QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Selected)

    assert selected.alpha() == theme.SELECTED_TINT_ALPHA
    assert selected.rgba() != QColor(theme.SELECT).rgba()
    expected = theme.qcolor("ACCENT", theme.SELECTED_TINT_ALPHA)
    assert abs(selected.red() - expected.red()) <= 8


def test_hovered_result_row_has_no_wash(row_delegate):
    _, delegate, _, index = row_delegate

    hover = _paint_row(delegate, index,
                       QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_MouseOver)

    assert hover.alpha() == 0


# ---- the band window: one gray wash over whatever the pointer is on
@pytest.fixture
def band_host(qapp):
    host = QWidget()
    host.resize(400, 300)
    shell = QWidget(host); shell.setObjectName("band")
    edit = QLineEdit(shell); edit.setObjectName("search"); edit.setGeometry(10, 10, 200, 30)
    gear = QPushButton(shell); gear.setObjectName("iconbtn"); gear.setGeometry(220, 10, 32, 32)
    host.show(); qapp.processEvents()
    yield host, shell, edit, gear
    host.close(); host.deleteLater()


def test_band_covers_buttons_but_never_the_search_field(qapp, band_host):
    _host, _shell, edit, gear = band_host
    band = HoverBand(qapp)
    band._timer.stop()                          # the test drives it, not the clock

    assert band.band_for(edit, edit.mapToGlobal(QPoint(5, 5))).isEmpty()
    assert band.band_for(gear, gear.mapToGlobal(QPoint(5, 5))) == \
        QRect(gear.mapToGlobal(QPoint(0, 0)), gear.size())

    band.close(); band.deleteLater()


def test_band_covers_a_list_row(qapp, band_host):
    host, _shell, _edit, _gear = band_host
    view = QListWidget(host); view.setGeometry(10, 60, 300, 120)
    view.addItems(["one", "two", "three"]); view.show(); qapp.processEvents()

    band = HoverBand(qapp); band._timer.stop()
    rect = band.band_for(view.viewport(), view.viewport().mapToGlobal(QPoint(5, 5)))

    assert not rect.isEmpty() and rect.height() > 0
    assert rect.width() == view.viewport().width()
    band.close(); band.deleteLater()


def test_band_wash_follows_the_active_theme(qapp, band_host):
    def sample(band):
        image = QImage(band.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        band.render(image)
        return image.pixelColor(band.width() // 2, band.height() // 2)

    band = HoverBand(qapp); band._timer.stop(); band.resize(40, 20)
    theme.apply_theme("midnight", qapp)
    midnight = sample(band)
    theme.apply_theme("ember", qapp)
    ember = sample(band)

    assert midnight.alpha() == ember.alpha() == 26
    assert midnight != ember                    # the wash is tinted from the palette, not a fixed gray
    band.close(); band.deleteLater()
