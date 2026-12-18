"""Qt teardown hygiene: delete every widget and pixmap cache while the QApplication still exists.
Without this, objects are garbage-collected after the QApplication is gone and Python segfaults on exit."""
import gc
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="session", autouse=True)
def _no_live_everything():
    """Keep the tests off the machine's real file indexes.

    The three file-search backends (Everything, Raycast, Windows Search) search the whole
    disk, so on a machine where they run the tests would answer differently from one where
    they do not.  Everything path is faked below; Raycast and Windows Search are stubbed to
    "not here", and the tests that need them inject their own hits.
    """
    from pcassistant.core import raycast, winsearch
    from pcassistant.core.everything import EverythingIPCClient
    import pcassistant.plugins.file_search as file_search

    EverythingIPCClient.available = lambda self: False
    file_search.find_es = lambda path="": None
    # The originals stay reachable as `_real_*` so test_raycast can exercise the parser and search.
    raycast._real_search = raycast.search
    raycast.available = lambda: False
    raycast.search = lambda *a, **k: []
    winsearch.search = lambda *a, **k: []
    yield


@pytest.fixture(autouse=True)
def _fresh_own_index(tmp_path_factory, monkeypatch):
    """Give every test its own file index, so no test sees another's rows."""
    monkeypatch.setenv("AIPC_INDEX_DB", str(tmp_path_factory.mktemp("ownindex") / "index.db"))


@pytest.fixture(autouse=True)
def _drop_test_widgets():
    """Close and delete every top-level widget after each test.

    A test that shows a LauncherWindow leaves ~2 000 child widgets alive; Qt re-polishes
    every one of them on each ``theme.apply_theme`` call, so without this cleanup the
    suite's later theme switches get slower and slower (full run took hours instead of
    minutes).
    """
    yield
    try:
        from PySide6.QtWidgets import QApplication
    except Exception:
        return
    from PySide6.QtCore import QCoreApplication, QEvent
    app = QApplication.instance()
    if app is None:
        return
    for w in QApplication.topLevelWidgets():
        w.close()
        w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


@pytest.fixture(scope="session", autouse=True)
def _qt_cleanup():
    yield
    try:
        from PySide6.QtWidgets import QApplication
    except Exception:
        return
    app = QApplication.instance()
    if app is None:
        return
    from pcassistant.ui.widgets import clear_caches
    clear_caches()
    for w in QApplication.topLevelWidgets():
        w.close(); w.deleteLater()
    app.processEvents()
    gc.collect()
    app.processEvents()
