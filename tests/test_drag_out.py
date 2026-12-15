"""Dragging a result row out of the launcher: what it carries, its thumbnail, and when it must not start."""
from __future__ import annotations

import os
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pcassistant.core.models import ActionType, Kind, Result  # noqa: E402
from pcassistant.ui import widgets  # noqa: E402
from pcassistant.ui.main_window import ResultListView  # noqa: E402
from pcassistant.ui.widgets import APP_MIME, ResultDelegate, ResultModel  # noqa: E402

STORE_APP = r"shell:AppsFolder\Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def view(qapp):
    model = ResultModel()
    v = ResultListView()
    v.setModel(model)
    v.setItemDelegate(ResultDelegate(v))
    v.resize(420, 320)
    v.show()
    yield v
    v.close()


def _file(path) -> Result:
    return Result(os.path.basename(str(path)), Kind.FILE, ActionType.OPEN_PATH, str(path))


def _folder(path) -> Result:
    return Result(os.path.basename(str(path)), Kind.FOLDER, ActionType.BROWSE, str(path))


def _app(target: str) -> Result:
    return Result("Calculator", Kind.APP, ActionType.LAUNCH, target)


def _has_picture(pixmap) -> bool:
    """Not null, and something is actually drawn (not an all-transparent square)."""
    if pixmap.isNull():
        return False
    image = pixmap.toImage()
    return any(image.pixelColor(x, y).alpha() > 0
               for x in range(0, image.width(), 3) for y in range(0, image.height(), 3))


def _drag_for(view, result: Result):
    view.model().set_results([result])
    return view.build_drag(view.model().index(0))


def _local_files(mime: QMimeData) -> list[str]:
    return [os.path.normcase(os.path.normpath(u.toLocalFile())) for u in mime.urls()]


def test_a_dragged_file_carries_its_path_as_a_uri_list_and_its_icon(view, tmp_path):
    f = tmp_path / "report.txt"
    f.write_text("hello")
    drag = _drag_for(view, _file(f))
    assert drag is not None
    mime = drag.mimeData()
    assert "text/uri-list" in mime.formats()
    assert _local_files(mime) == [os.path.normcase(os.path.normpath(str(f)))]
    assert _has_picture(drag.pixmap())


def test_a_dragged_folder_carries_its_path_as_a_uri_list_and_the_folder_icon(view, tmp_path):
    d = tmp_path / "Projects"
    d.mkdir()
    drag = _drag_for(view, _folder(d))
    assert drag is not None
    mime = drag.mimeData()
    assert "text/uri-list" in mime.formats()
    assert _local_files(mime) == [os.path.normcase(os.path.normpath(str(d)))]
    assert _has_picture(drag.pixmap())


def test_a_dragged_store_app_carries_its_launch_target_and_its_icon(view):
    drag = _drag_for(view, _app(STORE_APP))
    assert drag is not None
    mime = drag.mimeData()
    assert mime.text() == STORE_APP
    assert bytes(mime.data(APP_MIME)).decode("utf-8") == STORE_APP
    assert not mime.hasUrls()                      # there is no file to hand over, only a launch target
    assert _has_picture(drag.pixmap())


def test_a_dragged_program_carries_its_launch_target_and_its_path(view, tmp_path):
    exe = tmp_path / "tool.exe"
    exe.write_bytes(b"MZ")
    drag = _drag_for(view, _app(str(exe)))
    mime = drag.mimeData()
    assert mime.text() == str(exe)
    assert bytes(mime.data(APP_MIME)).decode("utf-8") == str(exe)
    assert _local_files(mime) == [os.path.normcase(os.path.normpath(str(exe)))]
    assert _has_picture(drag.pixmap())


def test_the_thumbnail_is_a_square_of_the_drag_size(view, tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("x")
    pixmap = _drag_for(view, _file(f)).pixmap()
    side = pixmap.deviceIndependentSize().toSize()
    assert (side.width(), side.height()) == (widgets.DRAG_THUMB, widgets.DRAG_THUMB)


def test_rows_that_are_not_files_folders_or_apps_do_not_drag(view, tmp_path):
    gone = tmp_path / "deleted.txt"                # in the index, but no longer on disk
    for result in (Result("Lock", Kind.COMMAND, ActionType.RUN_COMMAND, "lock"),
                   Result("Search the web", Kind.WEB, ActionType.OPEN_URL, "https://example.com"),
                   _file(gone)):
        assert _drag_for(view, result) is None
    assert widgets.drag_mime(None) is None


def test_a_section_heading_does_not_drag(view, tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("x")
    view.model().set_results([replace(_file(f), section="Files")])
    assert view.model().rows[0].header == "Files"
    assert view.build_drag(view.model().index(0)) is None          # the heading
    assert view.build_drag(view.model().index(1)) is not None      # the file under it


# ---- the mouse: a drag starts only after the pointer has moved, with the left button held

def _mouse(kind, pos: QPoint, button, buttons) -> QMouseEvent:
    p = QPointF(pos)
    return QMouseEvent(kind, p, p, button, buttons, Qt.KeyboardModifier.NoModifier)


def _press(view, pos: QPoint) -> None:
    view.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, pos, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))


def _move(view, pos: QPoint, held=Qt.MouseButton.LeftButton) -> None:
    view.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, pos, Qt.MouseButton.NoButton, held))


@pytest.fixture
def started(view, monkeypatch):
    """Every drag the list starts, recorded instead of entering the system's drag loop."""
    drags = []
    monkeypatch.setattr(view, "_exec_drag", drags.append)
    return drags


def _row_centre(view, tmp_path) -> QPoint:
    f = tmp_path / "report.txt"
    f.write_text("hello")
    view.model().set_results([_file(f)])
    return view.visualRect(view.model().index(0)).center()


def test_pulling_a_row_out_starts_a_drag_with_the_row_s_data(view, started, tmp_path):
    start = _row_centre(view, tmp_path)
    _press(view, start)
    _move(view, start + QPoint(40, 6))
    assert len(started) == 1
    drag = started[0]
    assert drag.mimeData().hasUrls() and _has_picture(drag.pixmap())
    assert _local_files(drag.mimeData()) == [os.path.normcase(os.path.normpath(str(tmp_path / "report.txt")))]


def test_a_click_with_a_small_wobble_does_not_start_a_drag(view, started, tmp_path):
    start = _row_centre(view, tmp_path)
    _press(view, start)
    _move(view, start + QPoint(1, 1))
    assert started == []


def test_moving_without_the_button_held_does_not_start_a_drag(view, started, tmp_path):
    start = _row_centre(view, tmp_path)
    _press(view, start)
    _move(view, start + QPoint(60, 0), held=Qt.MouseButton.NoButton)
    assert started == []


def test_one_pull_starts_one_drag(view, started, tmp_path):
    start = _row_centre(view, tmp_path)
    _press(view, start)
    _move(view, start + QPoint(40, 0))
    _move(view, start + QPoint(80, 0))
    assert len(started) == 1


# ---- the window: dropping files onto it still opens them, but not a row that came from its own list

class _FakeDragEvent:
    def __init__(self, mime: QMimeData, source=None):
        self._mime, self._source = mime, source
        self.accepted = self.ignored = False

    def mimeData(self):
        return self._mime

    def source(self):
        return self._source

    def acceptProposedAction(self):
        self.accepted = True

    def ignore(self):
        self.ignored = True


@pytest.fixture
def window(qapp, tmp_path):
    from pcassistant.bootstrap import build_services
    from pcassistant.ui.main_window import LauncherWindow
    from tests.helpers import FakeBackend

    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[])
    roots = {n: str(tmp_path) for n in ("Home", "Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    yield w
    w.close()


def _urls_mime(path) -> QMimeData:
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(str(path))])
    return md


def test_the_launcher_list_supports_drag_out(window):
    assert isinstance(window.list, ResultListView)


def test_a_file_dropped_from_outside_is_still_accepted_and_opened(window, tmp_path, monkeypatch):
    f = tmp_path / "dropped.txt"
    f.write_text("x")
    opened = []
    monkeypatch.setattr(window, "_open_dropped", opened.append)
    event = _FakeDragEvent(_urls_mime(f))
    window.dragEnterEvent(event)
    assert event.accepted and not event.ignored
    window.dropEvent(event)
    assert [os.path.normcase(os.path.normpath(r.target)) for r in opened] == [os.path.normcase(os.path.normpath(str(f)))]


def test_a_row_let_go_inside_the_launcher_is_not_opened(window, tmp_path, monkeypatch):
    f = tmp_path / "mine.txt"
    f.write_text("x")
    opened = []
    monkeypatch.setattr(window, "_open_dropped", opened.append)
    event = _FakeDragEvent(_urls_mime(f), source=window.list)
    window.dragEnterEvent(event)
    assert event.ignored and not event.accepted
    window.dropEvent(event)
    assert opened == []
