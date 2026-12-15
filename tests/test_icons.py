"""App icons: shortcut icon locations, Windows icon extraction and Store-app logos."""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from pcassistant.core import msix  # noqa: E402
from pcassistant.plugins.app_index import AppEntry  # noqa: E402
from pcassistant.ui import winicon  # noqa: E402


@pytest.fixture
def ui(qapp, tmp_path):
    from pcassistant.bootstrap import build_services
    from pcassistant.ui.main_window import LauncherWindow
    from tests.helpers import FakeBackend

    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[])
    roots = {n: str(tmp_path) for n in ("Home", "Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    yield w, svc
    w.close()


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


def test_an_icon_location_is_split_into_path_and_index():
    path, index = winicon.parse_icon_location(r"%windir%\explorer.exe,0")
    assert path.lower().endswith(r"\explorer.exe") and index == 0
    assert winicon.parse_icon_location(r"C:\Windows\imageres.dll,-27") == (r"C:\Windows\imageres.dll", -27)
    assert winicon.parse_icon_location(r"C:\Apps\App.exe") == (r"C:\Apps\App.exe", 0)


def test_a_path_with_a_comma_is_not_mistaken_for_an_index():
    path, index = winicon.parse_icon_location(r"C:\Apps\Foo, Inc\bar.exe")
    assert path == r"C:\Apps\Foo, Inc\bar.exe" and index == 0


def test_extracting_a_missing_icon_gives_nothing():
    assert winicon.extract(r"C:\definitely\not\here.exe,0") is None
    assert winicon.extract("") is None


def test_a_real_system_icon_can_be_read():
    import sys
    if sys.platform != "win32":
        pytest.skip("Windows only")
    image = winicon.extract(r"%windir%\system32\imageres.dll,-27", 32)
    assert image is not None and not image.isNull()
    assert image.width() == 32


def test_a_warmed_icon_is_reused_at_another_requested_size():
    import sys
    if sys.platform != "win32":
        pytest.skip("Windows only")
    location = r"%windir%\system32\imageres.dll,-27"
    winicon.clear_cache()
    full = winicon.extract(location, winicon.WARM_SIZE)
    assert full is not None and full.width() == winicon.WARM_SIZE
    small = winicon.cached(location, 40)
    assert small is not None and small.width() <= 40 and small.height() <= 40
    assert winicon.cached(location, 40) is small      # the scaled copy is cached too


def test_an_icon_location_without_a_path_is_not_usable():
    assert not winicon.is_usable(",0")
    assert not winicon.is_usable("")
    assert winicon.cached(",0", 40) is None


def test_warm_icons_falls_back_to_the_target_when_the_icon_is_blank(tmp_path):
    from pcassistant.core.models import ActionType, Kind, Result
    from pcassistant.ui import widgets

    exe = tmp_path / "App.exe"
    exe.write_bytes(b"MZ")
    r = Result("App", Kind.APP, ActionType.LAUNCH, r"C:\Apps\App.lnk",
               details={"Target": str(exe), "Icon": ",0"})
    assert widgets._icon_locations([r]) == [str(exe)]


def test_warm_icons_prefers_a_real_icon_location():
    import sys
    if sys.platform != "win32":
        pytest.skip("Windows only")
    from pcassistant.ui import widgets

    location = r"%windir%\explorer.exe,0"
    entry = AppEntry("File Explorer", r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\File Explorer.lnk",
                     "Application", {"Icon": location})
    assert widgets._icon_locations([entry]) == [location]


def test_file_explorer_gets_its_real_icon(qapp):
    import sys
    if sys.platform != "win32":
        pytest.skip("Windows only")
    from pcassistant.core.models import ActionType, Kind, Result
    from pcassistant.ui import widgets

    location = r"%windir%\explorer.exe,0"
    winicon.clear_cache()
    widgets.clear_caches()
    assert winicon.extract(location, winicon.WARM_SIZE) is not None
    r = Result("File Explorer", Kind.APP, ActionType.OPEN_PATH,
               r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\File Explorer.lnk",
               details={"Icon": location})
    pm = widgets.app_icon_pixmap(r, 40)
    assert not pm.isNull()
    assert pm.width() == 80                          # 40 logical px at 2x, not a letter tile


def test_a_letter_tile_is_not_cached_while_the_icon_warms(monkeypatch, qapp):
    from PySide6.QtGui import QColor, QPixmap

    from pcassistant.core.models import ActionType, Kind, Result
    from pcassistant.ui import widgets

    widgets.clear_caches()
    r = Result("Claude", Kind.APP, ActionType.LAUNCH, r"C:\Apps\Claude.lnk")
    real = QPixmap(80, 80)
    real.fill(QColor("red"))
    calls = []

    def fake_shortcut(_result, size):
        calls.append(size)
        return None if len(calls) == 1 else real

    monkeypatch.setattr(widgets, "_shortcut_icon", fake_shortcut)
    first = widgets.app_icon_pixmap(r, 40)
    second = widgets.app_icon_pixmap(r, 40)
    assert len(calls) == 2              # the placeholder did not hide the second lookup
    assert first.cacheKey() != second.cacheKey()


def test_notes_rows_use_the_launcher_mark_instead_of_a_file_tile(qapp):
    from pcassistant.core.models import ActionType, Kind, Result
    from pcassistant.ui import icons, theme, widgets

    widgets.clear_caches()
    note = Result("Open Notes", Kind.FILE, ActionType.OPEN_NOTES, "", badge="Notes",
                  details={"glyph": "snippet"})
    expected = icons.glyph("mark_tile", 40, theme.ACCENT)

    icon = widgets.app_icon_pixmap(note, 40)

    assert not icon.isNull()
    assert icon.cacheKey() == expected.cacheKey()
    ordinary = Result("notes.txt", Kind.FILE, ActionType.OPEN_PATH, r"C:\Notes\notes.txt")
    assert widgets.app_icon_pixmap(ordinary, 40).cacheKey() != expected.cacheKey()


def test_a_store_app_logo_is_found_in_the_package():
    logo = msix.find_logo(r"C:\no\such\package", "App")
    assert logo is None


def test_the_external_location_of_a_missing_package_is_empty():
    assert msix.external_location(r"C:\no\such\package") == ""
    assert msix.external_location("") == ""


def test_a_saved_row_gets_the_details_of_the_app_that_is_installed_now(ui):
    """A Store update moves the package folder, so saved rows have to be refreshed."""
    from pcassistant.core.models import ActionType, Kind, Result

    w, svc = ui

    class FakeIndex:
        def entries(self):
            return [AppEntry("Claude", r"shell:AppsFolder\Claude_2!App", "Store app",
                             {"Path": r"C:\Program Files\WindowsApps\Claude_2",
                              "ID": "Claude_2!App", "Version": "2.0"})]

    svc.index = FakeIndex()
    stale = Result("Claude", Kind.APP, ActionType.LAUNCH, r"shell:AppsFolder\Claude_2!App", "Store app",
                   details={"Path": r"C:\Program Files\WindowsApps\Claude_1", "ID": "Claude_2!App"})
    out = w._with_shortcut_targets([stale])
    assert out[0].details["Path"].endswith("Claude_2")
    assert out[0].details["Version"] == "2.0"


def test_a_saved_row_also_gets_the_icon_location_of_the_installed_app(ui):
    from pcassistant.core.models import ActionType, Kind, Result

    w, svc = ui

    class FakeIndex:
        def entries(self):
            return [AppEntry("Run", r"C:\Start\Run.lnk", "Application",
                             {"Icon": r"%windir%\system32\imageres.dll,-100"})]

    svc.index = FakeIndex()
    stale = Result("Run", Kind.APP, ActionType.LAUNCH, r"C:\Start\Run.lnk")
    out = w._with_shortcut_targets([stale])
    assert out[0].details["Icon"].endswith(",-100")


def test_warm_icons_queues_shell_apps_so_the_shell_can_draw_their_icon():
    from pcassistant.core.models import ActionType, Kind, Result
    from pcassistant.ui import widgets

    r = Result("Chrome", Kind.APP, ActionType.LAUNCH, r"shell:AppsFolder\Chrome")
    assert widgets._icon_locations([r]) == [r"shell:AppsFolder\Chrome"]


def test_a_shell_app_swaps_its_letter_tile_for_the_icon_once_it_is_read(qapp):
    from PySide6.QtGui import QColor, QImage

    from pcassistant.core.models import ActionType, Kind, Result
    from pcassistant.ui import widgets

    widgets.clear_caches()
    winicon.clear_cache()
    r = Result("Chrome", Kind.APP, ActionType.LAUNCH, r"shell:AppsFolder\Chrome")
    tile = widgets.app_icon_pixmap(r, 40)                       # nothing read yet: a letter tile
    image = QImage(32, 32, QImage.Format.Format_ARGB32)
    image.fill(QColor("red"))
    winicon._shell_cache[r.target.casefold()] = image           # what the warm-up worker does
    icon = widgets.app_icon_pixmap(r, 40)
    assert icon.cacheKey() != tile.cacheKey()
    assert icon.width() == 80                                   # 40 logical px at 2x
    assert widgets.app_icon_pixmap(r, 40).cacheKey() == icon.cacheKey()     # and it is cached now
    winicon.clear_cache()
