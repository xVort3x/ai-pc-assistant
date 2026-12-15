"""v10: the new features — /sh, the window switcher, audio, projects, encoding,
browser history, the plugin loader and the sync helpers."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from pcassistant.core import sync  # noqa: E402
from pcassistant.core.encoding import (FormatResult, decode_base64, decode_jwt, detect,  # noqa: E402
                                        encode_base64, format_json, looks_like_base64,
                                        looks_like_json, looks_like_jwt, minify_json)
from pcassistant.core.launch_policy import LaunchPolicy, Verdict  # noqa: E402
from pcassistant.core.models import ActionType, Kind, Result, SearchContext  # noqa: E402
from pcassistant.core.plugin_api import Plugin  # noqa: E402
from pcassistant.core.plugin_loader import discover, plugin_dir  # noqa: E402
from pcassistant.core.shell_ai import clean, is_safe, plan_from_text  # noqa: E402
from pcassistant.core.workspace import Workspace, scan  # noqa: E402
from pcassistant.plugins.audio_control import AudioControlPlugin  # noqa: E402
from pcassistant.plugins.browser_history import BrowserHistoryPlugin  # noqa: E402
from pcassistant.plugins.encoding import EncodingPlugin  # noqa: E402
from pcassistant.plugins.shell_ai import ShellAIPlugin  # noqa: E402
from pcassistant.plugins.window_switcher import WindowSwitcherPlugin  # noqa: E402
from pcassistant.plugins.workspace import WorkspacePlugin  # noqa: E402

CTX = SearchContext()


# ============================================================ /sh
class _FakeClient:
    def __init__(self, answer):
        self.answer = answer
        self.asked = []

    def generate(self, question, mode="ask"):
        self.asked.append((question, mode))
        return self.answer


def test_the_shell_prefix_is_recognised():
    assert ShellAIPlugin.request_of("/sh find big files") == "find big files"
    assert ShellAIPlugin.request_of("/shell list disks") == "list disks"
    assert ShellAIPlugin.request_of("chrome") == ""


def test_a_request_becomes_a_command_row():
    client = _FakeClient("Get-ChildItem C:\\Users -Recurse -Filter *.mp4 | Sort-Object Length -Descending")
    plugin = ShellAIPlugin(lambda: client)
    rows = plugin.search("/sh find large mp4s", CTX)
    assert len(rows) == 1
    row = rows[0]
    assert row.action is ActionType.RUN_SHELL
    assert row.kind is Kind.COMMAND
    assert row.target.startswith("Get-ChildItem")
    assert "find large mp4s" in client.asked[0][0]


def test_a_destructive_command_is_never_offered():
    plugin = ShellAIPlugin(lambda: _FakeClient("format C:"))
    rows = plugin.search("/sh wipe the disk", CTX)
    assert rows and rows[0].action is ActionType.NOTHING
    assert "destroy" in rows[0].title.lower() or "not offered" in rows[0].subtitle.lower()


def test_a_fenced_answer_is_unwrapped():
    assert clean("```powershell\nGet-Process\n```") == "Get-Process"
    assert clean("Here you go:\nGet-Process") == "Here you go:"


def test_the_safety_check_catches_the_obvious_dangers():
    assert not is_safe("format C:")
    assert not is_safe("Remove-Item C:\\x -Recurse")
    assert is_safe("Get-Process | Select-Object -First 5")


def test_the_shell_command_is_always_confirmed():
    policy = LaunchPolicy()
    row = Result("Get-Process", Kind.COMMAND, ActionType.RUN_SHELL, "Get-Process",
                 source_plugin="shell_ai")
    decision = policy.decide(row)
    assert decision.verdict is Verdict.CONFIRM


def test_another_plugin_cannot_claim_to_run_shell_commands():
    policy = LaunchPolicy()
    row = Result("Get-Process", Kind.COMMAND, ActionType.RUN_SHELL, "Get-Process",
                 source_plugin="file_search")
    assert policy.decide(row).verdict is Verdict.DENY


# ============================================================ the window switcher
class _Win:
    def __init__(self, hwnd, title, app):
        self.hwnd, self.title, self.app, self.pid = hwnd, title, app, 1


def test_the_window_switcher_lists_the_open_windows():
    plugin = WindowSwitcherPlugin(lister=lambda: [_Win(1, "Inbox — Mail", "Mail"),
                                                 _Win(2, "report.odt — Writer", "soffice")])
    rows = plugin.search("window", CTX)
    assert len(rows) == 2
    assert rows[0].action is ActionType.ACTIVATE_WINDOW
    assert rows[0].target == "1"


def test_the_window_switcher_filters_by_title():
    plugin = WindowSwitcherPlugin(lister=lambda: [_Win(1, "Inbox — Mail", "Mail"),
                                                 _Win(2, "report.odt — Writer", "soffice")])
    rows = plugin.search("window writer", CTX)
    assert len(rows) == 1 and rows[0].title.startswith("report")


def test_the_window_switcher_says_when_nothing_is_open():
    plugin = WindowSwitcherPlugin(lister=lambda: [])
    rows = plugin.search("window", CTX)
    assert rows and rows[0].action is ActionType.NOTHING


def test_focusing_a_window_is_not_confirmed():
    policy = LaunchPolicy()
    row = Result("Mail", Kind.APP, ActionType.ACTIVATE_WINDOW, "1", source_plugin="window_switcher")
    assert policy.decide(row).verdict is Verdict.PASSTHROUGH


# ============================================================ audio
def test_the_volume_can_be_set():
    class FakeAudio:
        def __init__(self):
            self.level, self.muted, self.device = 40, False, ""

        def get_volume(self):
            return self.level

        def is_muted(self):
            return self.muted

        def list_devices(self):
            return []

    import pcassistant.plugins.audio_control as ac
    fake = FakeAudio()
    original = (ac.get_volume, ac.is_muted, ac.list_devices)
    ac.get_volume, ac.is_muted, ac.list_devices = fake.get_volume, fake.is_muted, fake.list_devices
    try:
        plugin = AudioControlPlugin()
        rows = plugin.search("volume 60", CTX)
        assert rows and rows[0].action is ActionType.SET_VOLUME
        assert rows[0].details["level"] == 60

        rows = plugin.search("mute", CTX)
        assert rows and rows[0].details["muted"] is True
    finally:
        ac.get_volume, ac.is_muted, ac.list_devices = original


def test_audio_commands_are_only_allowed_from_the_audio_plugin():
    policy = LaunchPolicy()
    row = Result("60%", Kind.COMMAND, ActionType.SET_VOLUME, "60", details={"level": 60},
                 source_plugin="audio_control")
    assert policy.decide(row).verdict is Verdict.PASSTHROUGH
    row = replace_source(row, "file_search")
    assert policy.decide(row).verdict is Verdict.DENY


def replace_source(row, name):
    from dataclasses import replace
    return replace(row, source_plugin=name)


# ============================================================ projects
def test_the_workspace_scan_finds_git_repositories(tmp_path):
    (tmp_path / "code" / "app").mkdir(parents=True)
    (tmp_path / "code" / "app" / ".git").mkdir()
    (tmp_path / "code" / "app" / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "code" / "site").mkdir()
    (tmp_path / "code" / "site" / "pyproject.toml").write_text("[project]", encoding="utf-8")

    found = scan([str(tmp_path)])
    names = {w.name for w in found}
    assert {"app", "site"} <= names
    app = next(w for w in found if w.name == "app")
    assert app.kind == "git"


def test_the_workspace_plugin_lists_the_projects(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "package.json").write_text("{}", encoding="utf-8")
    plugin = WorkspacePlugin([str(tmp_path)])
    rows = plugin.search("projects", CTX)
    assert rows and rows[0].action is ActionType.OPEN_WORKSPACE
    assert rows[0].title == "app"


# ============================================================ encoding
def test_base64_round_trips():
    encoded = encode_base64("hello world")
    assert encoded.ok and encoded.text == "aGVsbG8gd29ybGQ="
    decoded = decode_base64(encoded.text)
    assert decoded.ok and decoded.text == "hello world"


def test_json_is_formatted_and_minified():
    assert format_json('{"b":1,"a":[2,3]}').text == '{\n  "b": 1,\n  "a": [\n    2,\n    3\n  ]\n}'
    assert minify_json('{"a": 1}').text == '{"a":1}'


def test_a_jwt_is_decoded():
    # {"alg":"HS256","typ":"JWT"} . {"sub":"1234"} . signature
    token = ("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
             "eyJzdWIiOiIxMjM0In0.signature")
    result = decode_jwt(token)
    assert result.ok
    assert '"sub": "1234"' in result.text
    assert looks_like_jwt(token)


def test_the_detector_picks_the_right_transform():
    assert detect('{"a": 1}').label.startswith("JSON")
    assert detect(encode_base64("hello world there").text).label.startswith("Base64")
    assert detect("just some words") is None


def test_the_encoding_plugin_offers_a_transform():
    plugin = EncodingPlugin()
    rows = plugin.search("base64 hello", CTX)
    assert rows and rows[0].action is ActionType.FORMAT_TEXT
    assert rows[0].target == encode_base64("hello").text


def test_formatting_is_only_allowed_from_the_encoding_plugin():
    policy = LaunchPolicy()
    row = Result("{}", Kind.CLIPBOARD, ActionType.FORMAT_TEXT, "{}", source_plugin="encoding")
    assert policy.decide(row).verdict is Verdict.PASSTHROUGH
    assert policy.decide(replace_source(row, "file_search")).verdict is Verdict.DENY


# ============================================================ browser history
def test_the_browser_plugin_finds_visited_pages():
    from pcassistant.core.browser_history import BrowserEntry

    entries = [BrowserEntry("Example Domain", "https://example.com", 100.0, "Chrome"),
               BrowserEntry("Another site", "https://other.org", 90.0, "Edge")]

    class Fake:
        def history_reader(self, limit=200):
            return entries

        def bookmarks_reader(self, limit=200):
            return []

    plugin = BrowserHistoryPlugin(history_reader=Fake().history_reader,
                                  bookmarks_reader=Fake().bookmarks_reader)
    rows = plugin.search("history example", CTX)
    assert len(rows) == 1
    assert rows[0].title == "Example Domain"
    assert rows[0].action is ActionType.OPEN_URL


# ============================================================ the plugin loader
def test_a_third_party_plugin_is_loaded(tmp_path):
    folder = tmp_path / "plugins"
    folder.mkdir()
    (folder / "hello.py").write_text(
        "from pcassistant.core.models import ActionType, Kind, Result\n"
        "class HelloPlugin:\n"
        "    name = 'hello'\n"
        "    modes = frozenset()\n"
        "    def home(self, ctx): return []\n"
        "    def search(self, query, ctx):\n"
        "        return [Result('Hi', Kind.INFO, ActionType.NOTHING, 'hi')]\n",
        encoding="utf-8")
    plugins = discover(folder)
    assert len(plugins) == 1
    assert plugins[0].name == "hello"
    rows = plugins[0].search("hi", CTX)
    assert rows and rows[0].title == "Hi"


def test_a_broken_plugin_is_reported_not_raised(tmp_path):
    folder = tmp_path / "plugins"
    folder.mkdir()
    (folder / "broken.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    errors = []
    plugins = discover(folder, on_error=lambda name, message: errors.append(name))
    assert plugins == []
    assert errors == ["broken"]


def test_the_plugin_folder_is_where_the_settings_are(tmp_path):
    assert plugin_dir(tmp_path) == tmp_path


# ============================================================ sync
def test_snippets_are_exported_and_imported(tmp_path):
    path = tmp_path / "bundle.json"
    snippets = [{"trigger": ";eml", "value": "me@example.com", "label": "Email"}]
    result = sync.export_to_file(path, snippets)
    assert result.ok and path.exists()

    got, error = sync.import_from_file(path)
    assert not error
    assert got == snippets


def test_two_snippet_lists_are_merged():
    local = [{"trigger": ";a", "value": "1"}, {"trigger": ";b", "value": "2"}]
    remote = [{"trigger": ";b", "value": "22"}, {"trigger": ";c", "value": "3"}]
    merged = sync.merge(local, remote)
    triggers = {m["trigger"]: m["value"] for m in merged}
    assert triggers == {";a": "1", ";b": "22", ";c": "3"}


def test_a_broken_bundle_is_reported(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    _snippets, error = sync.import_from_file(path)
    assert error
