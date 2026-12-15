"""`!trigger` patterns: normalising, splitting and resolving what a pattern points at."""
from __future__ import annotations

import os

from pcassistant.core import triggers


def test_spelling_is_normalised_once():
    assert triggers.normalise("t") == "!t"
    assert triggers.normalise(" !T ") == "!t"
    assert triggers.normalise("") == ""


def test_split_keeps_the_argument():
    assert triggers.split("!t") == ("!t", "")
    assert triggers.split("!g hello world") == ("!g", "hello world")


def test_stored_patterns_drop_rows_without_a_target():
    raw = {"!t": {"target": "terminal", "name": "Terminal"},
           "!x": {"target": "  ", "name": "Nothing"},
           "junk": "terminal",
           "!": {"target": "chrome"}}
    assert triggers.patterns(raw) == {"!t": {"target": "terminal", "name": "Terminal"}}


def test_feature_targets_win_over_apps():
    target = triggers.resolve("!c", {"!c": {"target": "clipboard", "name": ""}},
                               find_app=lambda name: r"C:\fake\clipboard.exe")
    assert target.kind == "feature" and target.value == "clipboard"
    assert target.name == "Clipboard history"


def test_urls_keep_their_argument():
    pats = {"!g": {"target": "https://google.com/search?q={}", "name": "Google"}}
    target = triggers.resolve("!g coffee near me", pats)
    assert target.kind == "url" and target.value.endswith("q=coffee near me")


def test_paths_are_expanded(tmp_path):
    target = triggers.resolve("!d", {"!d": {"target": str(tmp_path), "name": "Docs"}})
    assert target.kind == "path"
    assert os.path.isdir(target.value)


def test_app_lookup_prefers_an_exact_name_then_a_prefix():
    find = triggers.app_lookup([("Spotify", r"C:\Apps\Spotify.exe"),
                                ("Spotify DJ", r"C:\Apps\SpotifyDJ.exe")])
    assert find("spotify") == r"C:\Apps\Spotify.exe"
    assert find("spotify dj") == r"C:\Apps\SpotifyDJ.exe"
    assert find("sp") == r"C:\Apps\Spotify.exe"


def test_an_undefined_pattern_resolves_to_nothing():
    assert triggers.resolve("!q", {"!t": {"target": "terminal"}}) is None
    assert triggers.resolve("terminal", {"!t": {"target": "terminal"}}) is None


def test_the_two_defaults_the_operator_asked_for():
    pats = triggers.defaults()
    assert triggers.resolve("!t", pats).value == "terminal"
    assert triggers.resolve("!s", pats).value == "spotify"
