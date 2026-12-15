"""Shortcuts point at an app, a launcher feature, a web address or a file — old files still load."""
from __future__ import annotations

from pcassistant.core.shortcuts import MAX_SHORTCUTS, AppShortcut, duplicate_hotkeys, shortcuts_from


def test_a_shortcut_written_before_kinds_existed_reads_as_an_app():
    s = AppShortcut.from_dict({"name": "Chrome", "target": "chrome.exe", "hotkey": "Alt+1"})
    assert s.kind == "app" and s.name == "Chrome"


def test_a_feature_shortcut_takes_its_name_from_the_registry():
    s = AppShortcut.from_dict({"target": "calculator", "hotkey": "Ctrl+Alt+1", "kind": "feature"})
    assert s.name == "Calculator" and s.kind == "feature"


def test_a_feature_that_no_longer_exists_is_dropped():
    assert AppShortcut.from_dict({"target": "gone", "hotkey": "Alt+1", "kind": "feature"}) is None


def test_an_unknown_kind_falls_back_to_app():
    s = AppShortcut.from_dict({"target": "x", "hotkey": "Alt+1", "kind": "wat"})
    assert s.kind == "app"


def test_rows_without_a_hotkey_or_target_are_dropped():
    assert AppShortcut.from_dict({"target": "x", "hotkey": ""}) is None
    assert AppShortcut.from_dict({"target": "", "hotkey": "Alt+1"}) is None
    assert AppShortcut.from_dict("nonsense") is None


def test_duplicate_hotkeys_keep_the_first_and_are_reported():
    raw = [{"name": "One", "target": "a", "hotkey": "Alt+1"},
           {"name": "Two", "target": "b", "hotkey": "alt+1"},
           {"name": "Three", "target": "c", "hotkey": "Alt+2"}]
    rows = shortcuts_from(raw)
    assert [r.name for r in rows] == ["One", "Three"]
    assert duplicate_hotkeys(raw) == ["alt+1"]


def test_the_count_is_capped():
    letters = "abcdefghijklmnopqrstuvwxyz"
    raw = [{"name": c, "target": c, "hotkey": f"Ctrl+Alt+{c}"} for c in letters]
    assert len(shortcuts_from(raw)) == MAX_SHORTCUTS
