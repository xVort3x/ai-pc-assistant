"""The row painter under worst-case data: nothing may leave its row, and no title may vanish.

The delegate paints with QPainter directly, so the only honest check is ink on a canvas wider
than the row: paint one row at a hostile width and look at where the pixels actually landed.
"""
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from pcassistant.core.models import ActionType, Kind, Result
from pcassistant.ui.widgets import ResultDelegate

H = 68
EMAIL = (r"C:\Users\bartholomew.fitzgerald\AppData\Local\Microsoft\Windows\INetCache\IE\Q7ZK3M8P"
         r"\bartholomew.fitzgerald@northwind-industries-holdings.example.com")


def row(title, kind=Kind.FILE, **kw):
    return Result(title, kind, ActionType.OPEN_PATH, title, **kw)


CASES = {
    "long name": row("a" * 220 + "_quarterly_forecast_final_v7_copy(2).xlsx", subtitle=r"C:\Users\kiank"),
    "email path": row("paystub.pdf", subtitle=EMAIL),
    "unicode": row("議事録_2026年第四半期_最終版_承認待ち_👩‍💻_🚀.pdf", subtitle="C:\\Users\\kiank\\Documents\\仕事"),
    "long badge": row("Chrome", kind=Kind.APP, badge="B" * 200),
    "quick": row("T" * 300, kind=Kind.QUICK, details={"shortcut": "Ctrl+Shift+Alt+Meta+F12"}),
    "web": row("Search the web", kind=Kind.WEB, details={"query": "q" * 300}),
    "badge + sub": row("f.pdf", subtitle="x" * 300, badge="y" * 300),
}


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def paint(res, width, selected=True, parent=None):
    """Ink bounds (left, right) of one row painted on a canvas much wider than the row."""
    img = QImage(width + 600, H, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    ResultDelegate(parent)._paint_row(p, QRectF(0, 0, width, H), res, selected)
    p.end()
    xs = [x for x in range(img.width()) for y in range(0, H, 3) if img.pixelColor(x, y).alpha() > 8]
    return (min(xs), max(xs)) if xs else (0, 0)


@pytest.mark.parametrize("name", list(CASES))
@pytest.mark.parametrize("width", [200, 340, 560])
def test_a_row_never_paints_past_its_right_edge(app, name, width):
    _lo, hi = paint(CASES[name], width)
    assert hi <= width, f"{name} at {width}px painted to {hi}"


def test_the_action_keycaps_stop_before_the_title_on_a_narrow_row(app):
    """Four hints plus the action cap used to run off the left edge of a narrow row."""
    class Host(QWidget):
        row_hints = ["↑↓", "⏎", "⌥", "⌘"]

    host = Host()                                   # owns the delegate: keep it alive
    lo, hi = paint(CASES["badge + sub"], 150, parent=host)
    assert 8 <= lo <= hi <= 150

    img = QImage(750, H, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    ResultDelegate(host)._paint_row(p, QRectF(0, 0, 150, H), CASES["badge + sub"], True)
    p.end()
    title_ink = sum(1 for x in range(60, 130) for y in range(20, 50, 4) if img.pixelColor(x, y).alpha() > 8)
    assert title_ink > 20, "the title must survive the keycap strip"


def test_a_zero_and_a_thousand_row_model(app):
    from pcassistant.ui.widgets import ResultModel
    m = ResultModel()
    m.set_results([], sections=True, searched=True)
    assert (m.rowCount(), m.first_result(), m.first_selectable()) == (0, None, -1)
    m.set_results([row(f"file_{i:04}.pdf", subtitle=f"C:\\d\\sub{i % 7}") for i in range(1000)],
                  sections=True, searched=True)
    assert m.rowCount() > 1000 and m.first_result().title == "file_0000.pdf"
