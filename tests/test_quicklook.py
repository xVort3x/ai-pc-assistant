"""QuickLook (the Windows preview app) integration."""
from __future__ import annotations

import os
from dataclasses import replace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from pcassistant.bootstrap import build_services  # noqa: E402
from pcassistant.core import quicklook  # noqa: E402
from pcassistant.core.models import Mode  # noqa: E402
from pcassistant.plugins.app_index import AppEntry  # noqa: E402
from pcassistant.ui.main_window import LauncherWindow  # noqa: E402
from tests.helpers import FakeBackend  # noqa: E402

APPS = [AppEntry("Claude", r"C:\Apps\Claude.lnk", "Application", {"Path": r"C:\Apps\Claude.lnk"})]


@pytest.fixture(scope="module")
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


@pytest.fixture
def ui(qapp, tmp_path):
    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: APPS])
    svc.index.refresh()
    roots = {n: str(tmp_path) for n in ("Home", "Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    yield w, svc
    w.preview.close(); w.details.close(); w.close()


# ---------------------------------------------------------------- the pipe protocol
def test_the_message_format_is_the_one_quicklook_expects():
    assert quicklook.build_message(quicklook.TOGGLE, r"C:\a.txt") == \
        r"QuickLook.App.PipeMessages.Toggle|C:\a.txt|"
    assert quicklook.build_message(quicklook.SWITCH, r"C:\a.txt", ["a", "b"]) == \
        r"QuickLook.App.PipeMessages.Switch|C:\a.txt|a,b"
    assert quicklook.build_message(quicklook.CLOSE) == "QuickLook.App.PipeMessages.Close||"


def test_the_pipe_of_the_running_app_is_found(monkeypatch):
    monkeypatch.setattr(quicklook, "pipe_names", lambda: ["something", "QuickLook.App.Pipe.S-1-5-21-1"])
    assert quicklook.pipe_name() == "QuickLook.App.Pipe.S-1-5-21-1"
    assert quicklook.running() is True
    monkeypatch.setattr(quicklook, "pipe_names", lambda: [])
    assert quicklook.pipe_name() is None
    assert quicklook.running() is False


def test_one_line_is_written_to_the_pipe(monkeypatch):
    written: list[bytes] = []

    class FakePipe:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def write(self, data): written.append(data)
        def flush(self): pass

    monkeypatch.setattr(quicklook, "pipe_name", lambda: "QuickLook.App.Pipe.X")
    monkeypatch.setattr(quicklook, "_open_pipe", lambda name: FakePipe())
    assert quicklook.send(quicklook.TOGGLE, r"C:\a.txt") is True
    assert written == [b"QuickLook.App.PipeMessages.Toggle|C:\\a.txt|\r\n"]


def test_sending_without_the_app_running_fails(monkeypatch):
    monkeypatch.setattr(quicklook, "pipe_name", lambda: None)
    assert quicklook.send(quicklook.TOGGLE, r"C:\a.txt") is False


# ---------------------------------------------------------------- in the launcher
def _select_file(w, tmp_path, name="notes.txt"):
    (tmp_path / name).write_text("hello", encoding="utf-8")
    w._set_mode(Mode.FILES, refresh=False)
    w._browse(str(tmp_path))
    index = next(i for i, row in enumerate(w.model.rows) if row.result and row.result.title == name)
    w.list.setCurrentIndex(w.model.index(index))


def test_the_quicklook_app_gets_the_file_and_the_launcher_stays_open(ui, tmp_path, monkeypatch):
    w, svc = ui
    svc.settings.update(replace(svc.settings.value, preview_backend="quicklook"))
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(quicklook, "running", lambda: True)
    monkeypatch.setattr(quicklook, "send",
                        lambda cmd, path="", options=None: sent.append((cmd, path)) or True)
    monkeypatch.setattr(quicklook, "show_in_front", lambda x, y: True)
    _select_file(w, tmp_path)
    w._toggle_preview()
    assert sent == [(quicklook.TOGGLE, str(tmp_path / "notes.txt"))]
    assert w._ql_path == str(tmp_path / "notes.txt")
    assert w.isVisible()          # the launcher stays open behind the preview


def test_the_preview_follows_the_highlighted_file(ui, tmp_path, monkeypatch):
    w, svc = ui
    svc.settings.update(replace(svc.settings.value, preview_backend="quicklook"))
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(quicklook, "running", lambda: True)
    monkeypatch.setattr(quicklook, "send",
                        lambda cmd, path="", options=None: sent.append((cmd, path)) or True)
    monkeypatch.setattr(quicklook, "show_in_front", lambda x, y: True)
    (tmp_path / "second.txt").write_text("second", encoding="utf-8")
    _select_file(w, tmp_path, "notes.txt")
    w._toggle_preview()
    sent.clear()
    index = next(i for i, row in enumerate(w.model.rows) if row.result and row.result.title == "second.txt")
    w.list.setCurrentIndex(w.model.index(index))
    assert sent == [(quicklook.SWITCH, str(tmp_path / "second.txt"))]


def test_closing_the_launcher_closes_the_preview(ui, tmp_path, monkeypatch):
    w, svc = ui
    svc.settings.update(replace(svc.settings.value, preview_backend="quicklook"))
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(quicklook, "running", lambda: True)
    monkeypatch.setattr(quicklook, "send",
                        lambda cmd, path="", options=None: sent.append((cmd, path)) or True)
    monkeypatch.setattr(quicklook, "show_in_front", lambda x, y: True)
    monkeypatch.setattr(quicklook, "restore_zorder", lambda: True)
    _select_file(w, tmp_path)
    w._toggle_preview()
    w._dismiss(animate=False, sound=False)
    assert (quicklook.CLOSE, "") in sent
    assert w._ql_path == ""


def test_the_same_file_twice_closes_the_preview(ui, tmp_path, monkeypatch):
    w, svc = ui
    svc.settings.update(replace(svc.settings.value, preview_backend="quicklook"))
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(quicklook, "running", lambda: True)
    monkeypatch.setattr(quicklook, "send",
                        lambda cmd, path="", options=None: sent.append((cmd, path)) or True)
    _select_file(w, tmp_path)
    w._toggle_preview()
    w._toggle_preview()
    assert sent[0][0] == quicklook.TOGGLE
    assert sent[-1] == (quicklook.CLOSE, "")


def test_without_quicklook_the_built_in_preview_is_used(ui, tmp_path, monkeypatch):
    w, svc = ui
    svc.settings.update(replace(svc.settings.value, preview_backend="quicklook"))
    monkeypatch.setattr(quicklook, "running", lambda: False)
    monkeypatch.setattr(quicklook, "launch", lambda: False)
    _select_file(w, tmp_path)
    w._toggle_preview()
    assert w.preview.isVisible()
    assert w.preview.kind == "text"


def test_the_builtin_engine_never_talks_to_quicklook(ui, tmp_path, monkeypatch):
    w, svc = ui
    svc.settings.update(replace(svc.settings.value, preview_backend="webengine"))
    calls: list[str] = []
    monkeypatch.setattr(quicklook, "running", lambda: True)
    monkeypatch.setattr(quicklook, "send", lambda *a, **k: calls.append("send") or True)
    _select_file(w, tmp_path)
    w._toggle_preview()
    assert calls == []
    assert w.preview.isVisible()
