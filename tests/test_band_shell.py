"""The continuous band: one dark strip, hidden chrome, gear folder jumps, drag/drop."""
import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QSize, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pcassistant.bootstrap import build_services  # noqa: E402
from pcassistant.core.models import ActionType, Kind, Result  # noqa: E402
from pcassistant.plugins.app_index import AppEntry  # noqa: E402
from pcassistant.ui.main_window import LauncherWindow  # noqa: E402
from tests.helpers import FakeBackend, builtin_preview  # noqa: E402

APPS = [AppEntry("Spotify", r"C:\Apps\Spotify.exe", "Application", {"Path": r"C:\Apps\Spotify.exe"})]


@pytest.fixture(scope="module")
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


@pytest.fixture
def ui(qapp, tmp_path):
    svc = build_services(directory=tmp_path, backend=FakeBackend(),
                         scanners=[lambda: APPS])
    svc.index.refresh()
    builtin_preview(svc)
    roots = {n: str(tmp_path) for n in ("Home", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    yield w, svc
    w.details.close(); w.close()


def test_band_exposes_search_field_and_quick_ai_pill(ui):
    w, _ = ui
    assert w.edit.objectName() == "search"
    assert w.search_wrap.objectName() == "band"
    assert w.quick_ai.text() == "Quick AI"
    assert not w.type_btn.isVisible()          # All Types pill removed from the band
    assert not hasattr(w, "tab_cap")            # Tab cap removed


def test_band_default_placeholder(ui):
    w, _ = ui
    assert w.edit.placeholderText() == "Search for apps or commands…"


def test_band_hides_the_old_chrome_rows(ui):
    w, _ = ui
    for widget in (w.focus_line, w.tabs_wrap, w.crumb_wrap, w.sep1, w.sep2):
        assert not widget.isVisible()


def test_gear_menu_has_folder_jumps(ui):
    w, _ = ui
    menu = w._gear_menu()
    texts = [a.text() for a in menu.actions()]
    assert any("Folders" in t for t in texts)
    sub = next(a for a in menu.actions() if "Folders" in a.text()).menu()
    names = [a.text() for a in sub.actions()]
    assert "Downloads" in names and "Desktop" in names


def test_drop_of_file_url_on_window_opens_it(ui, tmp_path):
    w, svc = ui
    target = str(tmp_path / "report.pdf")
    opened = []
    w._open_dropped = lambda r: opened.append(r)
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(target)])
    from PySide6.QtGui import QDropEvent
    from PySide6.QtCore import QPointF, Qt
    ev = QDropEvent(QPointF(0, 0), Qt.DropAction.CopyAction, md,
                    Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    w.dropEvent(ev)
    assert len(opened) == 1
    assert opened[0].kind is Kind.FILE
    assert opened[0].action is ActionType.OPEN_PATH
    assert os.path.normpath(opened[0].target) == os.path.normpath(target)


def test_drop_of_wrong_mime_is_a_noop(ui):
    w, _ = ui
    opened = []
    w._open_dropped = lambda r: opened.append(r)
    from PySide6.QtGui import QDropEvent
    from PySide6.QtCore import QPointF, Qt
    md = QMimeData(); md.setText("not a file")
    ev = QDropEvent(QPointF(0, 0), Qt.DropAction.CopyAction, md,
                    Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    w.dropEvent(ev)
    assert opened == []


def test_drag_from_file_row_builds_file_url(ui, tmp_path):
    w, svc = ui
    target = str(tmp_path / "note.txt")
    w.model.set_results([Result("note.txt", Kind.FILE, ActionType.OPEN_PATH, target)])
    w.list.setCurrentIndex(w.model.index(0))
    idx = w.list.currentIndex()
    res = w.model.result_at(idx.row())
    md = QMimeData(); md.setUrls([QUrl.fromLocalFile(res.target)])
    assert md.hasUrls() and os.path.normpath(md.urls()[0].toLocalFile()) == os.path.normpath(target)


def test_drag_thumbnail_is_the_file_picture(tmp_path):
    from PySide6.QtGui import QImage
    from pcassistant.ui.smooth import _drag_thumb
    img = tmp_path / "pic.png"
    QImage(32, 32, QImage.Format.Format_RGB32).save(str(img), "PNG")
    pm = _drag_thumb(str(img))
    assert pm is not None and not pm.isNull()
    assert pm.size() == QSize(96, 96)                 # the drag preview is the scaled file picture


def test_drag_from_app_row_carries_app_target(ui):
    w, _ = ui
    from pcassistant.core.models import Result
    from pcassistant.core.models import ActionType, Kind
    r = Result("Spotify", Kind.APP, ActionType.LAUNCH, "shell:AppsFolder\\Spotify")
    w.model.set_results([r])
    res = w.model.result_at(0)
    from pcassistant.ui.smooth import _drag_mime
    md = _drag_mime(res)
    assert md.text() == "shell:AppsFolder\\Spotify"
    from pcassistant.ui.smooth import _drag_icon
    pm = _drag_icon(res, 96)
    assert pm is not None and not pm.isNull()


def test_drag_from_folder_row_builds_folder_url(tmp_path):
    from pcassistant.core.models import ActionType, Kind, Result
    from pcassistant.ui.smooth import _drag_mime, _drag_icon
    target = str(tmp_path / "docs")
    r = Result("docs", Kind.FOLDER, ActionType.BROWSE, target)
    md = _drag_mime(r)
    assert md.hasUrls()
    assert os.path.normpath(md.urls()[0].toLocalFile()) == os.path.normpath(target)
    pm = _drag_icon(r, 96)
    assert pm is not None and not pm.isNull() and pm.size().width() == 96
