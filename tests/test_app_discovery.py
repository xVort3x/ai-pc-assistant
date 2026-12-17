"""App discovery: the App Paths surface and cache change detection.

The index used to be write-once: once every shortcut carried ``TargetChecked``/``IconChecked``
the cache never refreshed, so anything installed after the last scan stayed invisible. These
tests pin the two mechanisms that fixed it, modelled on Raycast's ``change-journal.json``.
"""
from __future__ import annotations

import json
import sys
from dataclasses import asdict

import pytest

from pcassistant.plugins.app_index import (
    AppEntry,
    AppIndex,
    _app_path_entries,
    _surface_signature,
    default_scanners,
)


@pytest.fixture
def start_menu(tmp_path, monkeypatch):
    """An empty Start Menu tree the test can add shortcuts to."""
    programs = tmp_path / "ProgramData" / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    programs.mkdir(parents=True)
    empty = tmp_path / "Roaming"
    empty.mkdir()
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "ProgramData"))
    monkeypatch.setenv("APPDATA", str(empty))
    return programs


def _scanner(*names):
    return lambda: [AppEntry(n, rf"C:\Apps\{n}.exe", details={"Target": rf"C:\Apps\{n}.exe"})
                    for n in names]


def test_surface_signature_tracks_the_shortcut_count(start_menu):
    assert _surface_signature() == [0, 0]
    (start_menu / "Glaido.lnk").write_bytes(b"")
    assert _surface_signature()[0] == 1


def test_a_new_shortcut_invalidates_a_warm_cache(start_menu, tmp_path):
    cache = tmp_path / "apps.json"
    idx = AppIndex(cache, [_scanner("Old")])
    idx.refresh()
    assert not idx.needs_refresh()

    (start_menu / "Glaido.lnk").write_bytes(b"")
    assert idx.needs_refresh(), "an install after the last scan must trigger a rescan"


def test_the_cache_round_trips_its_signature(start_menu, tmp_path):
    cache = tmp_path / "apps.json"
    AppIndex(cache, [_scanner("Old")]).refresh()

    written = json.loads(cache.read_text(encoding="utf-8"))
    assert set(written) == {"signature", "entries"}
    assert not AppIndex(cache, [_scanner("Old")]).needs_refresh()


def test_a_legacy_bare_list_cache_forces_one_rescan(start_menu, tmp_path):
    cache = tmp_path / "apps.json"
    legacy = AppEntry("Old", r"C:\Apps\Old.exe", details={"Target": r"C:\Apps\Old.exe"})
    cache.write_text(json.dumps([asdict(legacy)]), encoding="utf-8")

    assert AppIndex(cache, [_scanner("Old")]).needs_refresh()


def test_no_scanners_keeps_the_old_checked_shortcut_behaviour(start_menu, tmp_path):
    """``scanners=[]`` has nothing to rescan, so the signature check must stay out of it."""
    cache = tmp_path / "apps.json"
    checked = AppEntry("Run", r"C:\Run.lnk",
                       details={"Path": r"C:\Run.lnk", "TargetChecked": True, "IconChecked": True})
    cache.write_text(json.dumps([asdict(checked)]), encoding="utf-8")
    (start_menu / "Glaido.lnk").write_bytes(b"")

    assert not AppIndex(cache, []).needs_refresh()


def test_app_paths_drops_helper_binaries(tmp_path):
    real = tmp_path / "pwsh.exe"
    real.write_bytes(b"")
    helper = tmp_path / "SDXHelper.exe"
    helper.write_bytes(b"")

    rows = [
        ("pwsh.exe", str(real)),
        ("SDXHelper.exe", str(helper)),
        ("claude-ssh-proxy.exe", str(real)),
        ("Uninstall.exe", str(real)),
        ("Gone.exe", str(tmp_path / "missing.exe")),
    ]
    assert [e.name for e in _app_path_entries(rows)] == ["pwsh"]


def test_app_paths_entry_carries_its_target(tmp_path):
    exe = tmp_path / "winget.exe"
    exe.write_bytes(b"")
    (entry,) = _app_path_entries([("winget.exe", str(exe))])
    assert entry.target == str(exe)
    assert entry.details["Target"] == str(exe)
    assert entry.details["Source"] == "App Paths"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows discovery surface")
def test_app_paths_is_scanned_after_the_start_menu():
    """Later scanners lose a name collision, so the richer Start Menu name wins."""
    assert [s.__name__ for s in default_scanners()] == [
        "scan_uwp", "scan_start_menu", "scan_app_paths",
    ]


def test_app_paths_does_not_duplicate_a_binary_the_start_menu_names(tmp_path, start_menu):
    exe = r"C:\Users\k\AppData\Local\Programs\Microsoft VS Code\Code.exe"
    start_menu_scan = lambda: [AppEntry("Visual Studio Code", r"C:\ProgramData\...\Code.lnk",
                                       details={"Target": exe})]
    app_paths_scan = lambda: [AppEntry("code", exe, details={"Target": exe, "Source": "App Paths"})]

    idx = AppIndex(tmp_path / "apps.json", [start_menu_scan, app_paths_scan])
    idx.refresh()
    assert [e.name for e in idx.entries()] == ["Visual Studio Code"]


def test_two_start_menu_shortcuts_to_one_exe_both_survive(tmp_path, start_menu):
    """Distinct launches (a second profile, an admin variant) must not be collapsed."""
    exe = r"C:\Apps\Chrome\chrome.exe"
    scan = lambda: [
        AppEntry("Chrome", r"C:\sm\Chrome.lnk", details={"Target": exe}),
        AppEntry("Chrome Work", r"C:\sm\Chrome Work.lnk", details={"Target": exe}),
    ]
    idx = AppIndex(tmp_path / "apps.json", [scan])
    idx.refresh()
    assert [e.name for e in idx.entries()] == ["Chrome", "Chrome Work"]


def test_cache_entry_without_class_is_backfilled_on_load(tmp_path):
    """A cache written before classification existed still loads classified, offline."""
    from pcassistant.core.app_classify import read

    cache = tmp_path / "apps.json"
    exe = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    legacy = AppEntry("Chrome", exe, "Application",
                      {"Path": exe, "Target": exe, "Surface": "start_menu"})
    cache.write_text(json.dumps({"signature": None, "entries": [asdict(legacy)]}), encoding="utf-8")

    (entry,) = AppIndex(cache, []).entries()
    c = read(entry.details)
    assert c is not None and c.kind == "app" and c.source == "rule"
    # Backfill is in memory until the next refresh writes the cache.
    assert "class" not in json.loads(cache.read_text(encoding="utf-8"))["entries"][0]["details"]
