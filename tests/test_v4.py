"""v4 features: fuzzy/acronyms, dashboard, media, timers, folder tools, file actions,
intents, and the Space Quick Look preview."""
from __future__ import annotations

import io
import json
import os
import zipfile
from datetime import datetime
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pcassistant.bootstrap import build_services  # noqa: E402
from pcassistant.core import foldertools as F  # noqa: E402
from pcassistant.core import intents as I  # noqa: E402
from pcassistant.core.actions import actions_for  # noqa: E402
from pcassistant.core.controller import ActivationController, Status  # noqa: E402
from pcassistant.core.gemini import (  # noqa: E402
    GeminiClient, explain_prompt, prompt_for, summarize_prompt, translate_prompt,
)
from pcassistant.core.launch_policy import LaunchPolicy, Verdict  # noqa: E402
from pcassistant.core.launcher import Launcher  # noqa: E402
from pcassistant.core.models import ActionType, Kind, Mode, Result, SearchContext  # noqa: E402
from pcassistant.core.router import Router  # noqa: E402
from pcassistant.core.settings import Settings  # noqa: E402
from pcassistant.core.state import StateStore  # noqa: E402
from pcassistant.core.syscmd import COMMANDS, CONFIRM_COMMANDS, MEDIA_KEYS, run_command  # noqa: E402
from pcassistant.core.sysstats import Stats, human_bytes, human_uptime, snapshot  # noqa: E402
from pcassistant.core.text import acronym, fuzzy_score  # noqa: E402
from pcassistant.plugins.app_index import AppEntry  # noqa: E402
from pcassistant.plugins.ask_ai import AskAIPlugin, parse_command  # noqa: E402
from pcassistant.plugins.folder_tools import FolderToolsPlugin  # noqa: E402
from pcassistant.plugins.intents import IntentsPlugin  # noqa: E402
from pcassistant.plugins.system_commands import SystemCommandsPlugin  # noqa: E402
from pcassistant.plugins.system_monitor import SystemMonitorPlugin  # noqa: E402
from pcassistant.ui.main_window import LauncherWindow  # noqa: E402
from pcassistant.ui.preview_panel import PreviewPanel  # noqa: E402
from tests.helpers import FakeBackend, builtin_preview  # noqa: E402

CTX = SearchContext()
APPS = [AppEntry("Claude", r"C:\Apps\Claude.lnk", "Application", {"Path": r"C:\Apps\Claude.lnk"})]


# ================================================================== fuzzy / acronyms
def test_acronym_and_exact_prefix_word_matches():
    assert acronym("Visual Studio Code") == "vsc"
    assert acronym("Google-Chrome") == "gc"
    assert fuzzy_score("Visual Studio Code", "Visual Studio Code") == 100.0
    assert fuzzy_score("visual", "Visual Studio Code") > 85
    assert fuzzy_score("studio", "Visual Studio Code") == 75.0
    assert fuzzy_score("vsc", "Visual Studio Code") == 58.0


def test_typos_and_subsequences_still_match_but_garbage_does_not():
    assert fuzzy_score("chorme", "Google Chrome") is not None
    assert fuzzy_score("chorme", "Google Chrome") > 40
    assert fuzzy_score("gch", "Google Chrome") is not None
    assert fuzzy_score("zzzzzz", "Google Chrome") is None
    assert fuzzy_score("", "anything") == 0.0


# ================================================================== system dashboard
def test_human_helpers():
    assert human_bytes(None) == "—"
    assert human_bytes(0) == "0 B"
    assert human_bytes(1024) == "1.0 KB"
    assert human_bytes(1024 ** 3) == "1.0 GB"
    assert human_uptime(None) == "—"
    assert human_uptime(90) == "1m"
    assert human_uptime(3700) == "1h 1m"
    assert human_uptime(90061) == "1d 1h"


def test_snapshot_is_best_effort_and_never_raises():
    s = snapshot()
    assert isinstance(s, Stats)
    assert s.cpu_count >= 1
    assert s.disk_total is None or s.disk_total > 0


def test_system_monitor_rows(monkeypatch):
    import pcassistant.plugins.system_monitor as SM
    s = Stats(cpu_percent=12.0, cpu_count=8, mem_used=4 * 1024 ** 3, mem_total=8 * 1024 ** 3,
              disk_used=100 * 1024 ** 3, disk_total=500 * 1024 ** 3, disk_root="C:\\",
              battery_percent=80, battery_plugged=True, net_sent=1000, net_recv=2000,
              uptime_seconds=90061, processes=120)
    monkeypatch.setattr(SM, "snapshot", lambda: s)
    rows = SystemMonitorPlugin().search("system", CTX)
    titles = [r.title for r in rows]
    assert any(t.startswith("CPU") and "12%" in t for t in titles)
    assert any(t.startswith("Memory") and "4.0 GB of 8.0 GB" in t for t in titles)
    assert any(t.startswith("Disk C:\\") and "400.0 GB free" in t for t in titles)
    assert any(t.startswith("Battery") and "80%" in t for t in titles)
    assert any("1d 1h" in t for t in titles)
    assert all(r.kind is Kind.INFO and r.action is ActionType.NOTHING and r.section == "System"
               and r.details.get("glyph") for r in rows)


def test_system_monitor_ignores_unrelated_queries_and_missing_data(monkeypatch):
    import pcassistant.plugins.system_monitor as SM
    assert SystemMonitorPlugin().search("s", CTX) == []
    assert SystemMonitorPlugin().search("zzzz", CTX) == []
    monkeypatch.setattr(SM, "snapshot", lambda: Stats())
    assert SystemMonitorPlugin().search("system", CTX) == []


# ================================================================== media / system commands
def test_media_commands_are_present_and_never_confirm():
    for cmd in ("play_pause", "next_track", "prev_track", "mute", "volume_up", "volume_down"):
        assert cmd in COMMANDS and cmd in MEDIA_KEYS and cmd not in CONFIRM_COMMANDS
    assert COMMANDS["play_pause"].glyph == "play"
    assert MEDIA_KEYS["volume_up"] == 0xAF
    with pytest.raises(ValueError):
        run_command("not-a-real-command")


@pytest.mark.parametrize("query,cmd", [
    ("mute", "mute"), ("volume up", "volume_up"), ("volume down", "volume_down"),
    ("next song", "next_track"), ("previous song", "prev_track"), ("play", "play_pause"),
    ("flush dns", "flush_dns"), ("task manager", "task_manager"),
])
def test_system_commands_plugin_finds_media_and_utilities(query, cmd):
    rows = SystemCommandsPlugin().search(query, CTX)
    assert cmd in [r.target for r in rows]
    assert all(r.kind is Kind.COMMAND and r.action is ActionType.SYSTEM_COMMAND for r in rows)


# ================================================================== folder tools
def _make_tree(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.txt").write_text("hello")
    (root / "b.txt").write_text("hello")
    (root / "c.txt").write_text("different")
    sub = root / "sub"; sub.mkdir(); (sub / "d.txt").write_text("hello")
    skipped = root / "node_modules"; skipped.mkdir(); (skipped / "huge.bin").write_bytes(b"x" * 4096)
    return root


def test_folder_size_counts_files_and_skips_noise(tmp_path):
    root = _make_tree(tmp_path)
    size = F.folder_size(str(root))
    assert size.files == 4 and size.dirs >= 2 and size.bytes > 0
    assert "4 files" in size.label and "partial" not in size.label


def test_folder_size_is_bounded(tmp_path):
    root = tmp_path / "wide"
    for i in range(4):
        d = root / f"d{i}"; d.mkdir(parents=True); (d / "f.txt").write_text("x")
    size = F.folder_size(str(root), max_entries=2)
    assert size.truncated and "partial" in size.label


def test_zip_round_trip_and_unique_names(tmp_path):
    root = _make_tree(tmp_path)
    z1 = F.make_zip(str(root))
    assert os.path.exists(z1) and z1.endswith("proj.zip")
    with zipfile.ZipFile(z1) as z:
        names = set(z.namelist())
    assert {"a.txt", "b.txt", "c.txt", "sub/d.txt"} <= names
    assert not any("node_modules" in n for n in names)

    z2 = F.make_zip(str(root))
    assert z2 != z1 and "(2)" in z2

    single = tmp_path / "one.txt"; single.write_text("one")
    z3 = F.make_zip(str(single))
    dest = F.extract_zip(z3)
    assert os.path.exists(os.path.join(dest, "one.txt"))


def test_extract_zip_rejects_zip_slip(tmp_path):
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("../escape.txt", "bad")
        z.writestr("safe.txt", "good")
    dest = F.extract_zip(str(evil))
    assert os.path.exists(os.path.join(dest, "safe.txt"))
    assert not os.path.exists(str(tmp_path / "escape.txt"))


def test_find_duplicates_groups_identical_files(tmp_path):
    root = _make_tree(tmp_path)
    groups = F.find_duplicates(str(root))
    names = sorted(os.path.basename(p) for g in groups for p in g)
    assert names == ["a.txt", "b.txt", "d.txt"]


def test_run_tool_prefixes_and_readable_errors(tmp_path):
    root = _make_tree(tmp_path)
    ok, msg = F.run_tool("size:" + str(root))
    assert ok and "4 files" in msg
    ok, msg = F.run_tool("zip:" + str(root))
    assert ok and msg.startswith("Created ")
    ok, msg = F.run_tool("dupes:" + str(root))
    assert ok and "1 duplicate group" in msg
    ok, msg = F.run_tool("size:alias", {"alias": str(root)})
    assert ok and "4 files" in msg
    assert F.run_tool("bogus:x") == (False, "Unknown tool.")
    assert F.run_tool("size:" + str(tmp_path / "gone")) == (False, "That folder no longer exists.")
    bad = tmp_path / "bad.zip"; bad.write_text("not a zip")
    assert F.run_tool("extract:" + str(bad)) == (False, "That isn't a readable ZIP file.")


def test_folder_tools_plugin_lists_rows_only_for_folders(tmp_path):
    ctx = SearchContext(mode=Mode.FILES, directory=str(tmp_path))
    plugin = FolderToolsPlugin()
    assert {r.target.split(":")[0] for r in plugin.search("size", ctx)} == {"size"}
    assert {r.target.split(":")[0] for r in plugin.search("zip", ctx)} == {"zip"}
    assert {r.target.split(":")[0] for r in plugin.search("find duplicates", ctx)} == {"dupes"}
    assert {r.target.split(":")[0] for r in plugin.search("terminal", ctx)} == {"terminal"}
    assert plugin.search("s", ctx) == []
    assert plugin.search("size", SearchContext(mode=Mode.FILES, directory=str(tmp_path / "gone"))) == []


# ================================================================== intents
def test_intent_table_targets_and_scaling():
    for spec in I.INTENTS:
        if spec.action is ActionType.OPEN_URI:
            assert spec.target.startswith("ms-settings:")
    wifi = next(s for s in I.INTENTS if s.id == "wifi")
    row = I.intent_result(wifi, 200)
    assert row.score == pytest.approx(110.0) and row.badge == "Settings" and row.details["intent"] == "wifi"
    cmd = next(s for s in I.INTENTS if s.id == "flush_dns")
    assert I.intent_result(cmd, 100).badge == "System"
    tool = next(s for s in I.INTENTS if s.id == "battery_report")
    assert I.intent_result(tool, 100).badge == "Tool"


def test_match_intents_and_intents_for():
    assert I.match_intents("") == []
    assert I.match_intents("turn off wifi")[0][1].id == "wifi"
    rows = I.intents_for("turn off wifi")
    assert rows and rows[0].target == "ms-settings:network-wifi"
    assert rows[0].action is ActionType.OPEN_URI
    assert len(rows) <= 5


def test_dynamic_info_for_ip_and_uptime(monkeypatch):
    monkeypatch.setattr(I, "local_ip", lambda: "10.1.2.3")
    row = I.intents_for("what's my ip")[0]
    assert row.title == "Your IP address is 10.1.2.3" and row.target == "ip:10.1.2.3"
    assert row.action is ActionType.NOTHING and row.badge == "Info"

    monkeypatch.setattr(I, "snapshot", lambda: Stats(uptime_seconds=90061))
    row = I.intents_for("how long has this pc been on")[0]
    assert row.title == "Uptime: 1d 1h" and row.action is ActionType.NOTHING

    assert I.dynamic_info("nothing here") == []


def test_intents_plugin_ignores_short_queries_and_router_ranks_real_commands_first():
    assert IntentsPlugin().search("wi", CTX) == []
    assert IntentsPlugin().search("turn off wifi", CTX)[0].target == "ms-settings:network-wifi"

    assert I.intents_for("restart")[0].target == "restart_explorer"

    rows = Router([SystemCommandsPlugin(), IntentsPlugin()]).search("restart", CTX)
    assert rows[0].target == "restart" and rows[0].source_plugin == "system_commands"
    assert rows[0].score > next(r.score for r in I.intents_for("restart"))

    stamped = Router([IntentsPlugin()]).search("turn off wifi", CTX)
    assert stamped[0].source_plugin == "intents"


# ================================================================== launch policy
def _row(action, target, source, kind=Kind.COMMAND):
    return Result(title="x", kind=kind, action=action, target=target, source_plugin=source)


def test_open_uri_only_from_intents_and_only_ms_settings():
    pol = LaunchPolicy()
    assert pol.decide(_row(ActionType.OPEN_URI, "ms-settings:bluetooth", "intents")).verdict is Verdict.PASSTHROUGH
    assert pol.decide(_row(ActionType.OPEN_URI, "http://evil", "intents")).verdict is Verdict.DENY
    assert pol.decide(_row(ActionType.OPEN_URI, "ms-settings:bluetooth", "file_search")).verdict is Verdict.DENY


def test_tool_policy_checks_source_and_prefix():
    pol = LaunchPolicy()
    assert pol.decide(_row(ActionType.TOOL, "zip:C:\\x", "folder_tools")).verdict is Verdict.PASSTHROUGH
    assert pol.decide(_row(ActionType.TOOL, "battery_report", "intents")).verdict is Verdict.PASSTHROUGH
    assert pol.decide(_row(ActionType.TOOL, "zip:C:\\x", "app_launcher")).verdict is Verdict.DENY
    assert pol.decide(_row(ActionType.TOOL, "bogus:x", "folder_tools")).verdict is Verdict.DENY


def test_system_commands_from_intents_are_trusted_but_still_confirm_destructive_ones():
    pol = LaunchPolicy()
    assert pol.decide(_row(ActionType.SYSTEM_COMMAND, "flush_dns", "intents")).verdict is Verdict.PASSTHROUGH
    assert pol.decide(_row(ActionType.SYSTEM_COMMAND, "restart", "intents")).verdict is Verdict.CONFIRM
    assert pol.decide(_row(ActionType.SYSTEM_COMMAND, "flush_dns", "file_search")).verdict is Verdict.DENY
    assert pol.decide(_row(ActionType.SYSTEM_COMMAND, "nope", "intents")).verdict is Verdict.DENY


# ================================================================== controller
class FakeTimers:
    def __init__(self):
        self.added = []

    def add(self, seconds, label=""):
        self.added.append((seconds, label))
        return SimpleNamespace(id=len(self.added))


def _controller(tmp_path, *, tools=None):
    backend = FakeBackend()
    c = ActivationController(policy=LaunchPolicy(), launcher=Launcher(backend),
                             state=StateStore(tmp_path / "state.json"), tools=tools)
    return c, backend


def test_controller_opens_trusted_uris(tmp_path):
    c, backend = _controller(tmp_path)
    out = c.activate(_row(ActionType.OPEN_URI, "ms-settings:bluetooth", "intents"))
    assert out.status is Status.OPENED and backend.calls == [("uri", "ms-settings:bluetooth")]
    out = c.activate(_row(ActionType.OPEN_URI, "http://evil", "intents"))
    assert out.status is Status.DENIED and backend.calls == [("uri", "ms-settings:bluetooth")]


def test_controller_runs_tools_and_reports_outcomes(tmp_path):
    calls = []

    def tools(target):
        calls.append(target)
        return True, "Created proj.zip"
    c, _backend = _controller(tmp_path, tools=tools)
    out = c.activate(_row(ActionType.TOOL, "zip:C:\\proj", "folder_tools"))
    assert out.status is Status.TOOLED and out.message == "Created proj.zip"
    out = c.activate(_row(ActionType.TOOL, "terminal:C:\\proj", "folder_tools"))
    assert out.status is Status.OPENED
    assert calls == ["zip:C:\\proj", "terminal:C:\\proj"]

    c2, _ = _controller(tmp_path, tools=lambda _t: (False, "Nope"))
    assert c2.activate(_row(ActionType.TOOL, "zip:x", "folder_tools")).status is Status.FAILED
    c3, _ = _controller(tmp_path)
    assert c3.activate(_row(ActionType.TOOL, "zip:x", "folder_tools")).status is Status.FAILED


def test_controller_run_tool_for_resolves_the_row_path(tmp_path):
    calls = []
    c, _ = _controller(tmp_path, tools=lambda t: (calls.append(t) or True, "ok"))
    path = str(tmp_path / "a.txt"); (tmp_path / "a.txt").write_text("x")
    out = c.run_tool_for("zip", Result(title="a.txt", kind=Kind.FILE, action=ActionType.OPEN_PATH, target=path))
    assert out.status is Status.TOOLED and calls == [f"zip:{path}"]
    assert c.run_tool_for("zip", Result(title="i", kind=Kind.INFO, action=ActionType.NOTHING,
                                        target="i")).status is Status.FAILED


def test_controller_resolve_path_for_apps_and_info(tmp_path):
    c, backend = _controller(tmp_path)
    link = r"C:\Apps\Claude.lnk"
    backend.shortcuts[link] = r"C:\Real\Claude.exe"
    assert c.resolve_path(Result(title="", kind=Kind.APP, action=ActionType.LAUNCH, target=link)) == r"C:\Real\Claude.exe"
    assert c.resolve_path(Result(title="", kind=Kind.APP, action=ActionType.LAUNCH, target="shell:AppsFolder\\x",
                                 details={"Path": r"C:\Store\App"})) == r"C:\Store\App"
    assert c.resolve_path(Result(title="", kind=Kind.INFO, action=ActionType.NOTHING, target="x")) is None


# ================================================================== file actions
def _kind_row(kind, target):
    return Result(title=os.path.basename(target) or "x", kind=kind, action=ActionType.OPEN_PATH, target=target)


def test_folder_and_file_action_menus():
    folder_ids = [a.id for a in actions_for(_kind_row(Kind.FOLDER, r"C:\proj"), pinned=False, is_recent=False)]
    assert {"size", "dupes", "zip", "terminal"} <= set(folder_ids)
    assert "ai_summarize" not in folder_ids

    text_ids = [a.id for a in actions_for(_kind_row(Kind.FILE, r"C:\notes.txt"), pinned=False, is_recent=False)]
    assert {"zip", "ai_summarize", "ai_explain", "ai_translate"} <= set(text_ids)
    assert "extract" not in text_ids and "size" not in text_ids

    zip_ids = [a.id for a in actions_for(_kind_row(Kind.FILE, r"C:\bundle.zip"), pinned=False, is_recent=False)]
    assert "extract" in zip_ids and "ai_summarize" not in zip_ids

    docx_ids = [a.id for a in actions_for(_kind_row(Kind.FILE, r"C:\report.docx"), pinned=False, is_recent=False)]
    assert "ai_summarize" in docx_ids and "extract" not in docx_ids


def test_pin_recent_and_empty_action_menus():
    pinned = [a.id for a in actions_for(_kind_row(Kind.FILE, r"C:\a.txt"), pinned=True, is_recent=True)]
    assert "unpin" in pinned and "remove_recent" in pinned and "pin" not in pinned
    fresh = [a.id for a in actions_for(_kind_row(Kind.FILE, r"C:\a.txt"), pinned=False, is_recent=False)]
    assert "pin" in fresh and "remove_recent" not in fresh
    assert actions_for(Result(title="i", kind=Kind.INFO, action=ActionType.NOTHING, target="i"),
                       pinned=False, is_recent=False) == []
    assert [a.id for a in actions_for(Result(title="5", kind=Kind.CALC, action=ActionType.NOTHING, target="5"),
                                      pinned=False, is_recent=False)] == []


# ================================================================== AI commands
def _ai(key=True, enabled=True):
    return AskAIPlugin(lambda: Settings(ask_ai_enabled=enabled), lambda: key)


@pytest.mark.parametrize("query,mode,text", [
    ("/sum hello", "sum", "hello"),
    ("/summarize hello", "sum", "hello"),
    ("summarise: hello", "sum", "hello"),
    ("/explain print(1)", "explain", "print(1)"),
    ("explain: x = 1", "explain", "x = 1"),
    ("/translate to French hello", "translate", "to French hello"),
    ("translate: hola", "translate", "hola"),
    ("/fix teh cat", "fix", "teh cat"),
])
def test_parse_ai_commands(query, mode, text):
    assert parse_command(query) == (mode, text)


def test_ai_command_rows_use_clipboard_when_empty_and_need_a_key():
    r = _ai().search("/sum", CTX)[0]
    assert r.action is ActionType.ASK_AI and r.details["mode"] == "sum" and r.details["use_clipboard"] is True
    assert r.score >= 900
    r = _ai().search("/explain some code", CTX)[0]
    assert r.target == "some code" and r.details["use_clipboard"] is False
    assert _ai(key=False).search("/translate hello", CTX)[0].action is ActionType.OPEN_SETTINGS
    assert _ai(enabled=False).search("/sum hello", CTX) == []
    assert _ai().search("/sum", CTX)[0].subtitle.startswith("Copy some text")


def test_ai_prompts_and_request_config_for_each_mode():
    assert prompt_for("sum") == summarize_prompt()
    assert prompt_for("explain") == explain_prompt()
    assert prompt_for("translate") == translate_prompt()
    client = GeminiClient("k", "m")
    for mode, prompt in (("sum", summarize_prompt()), ("explain", explain_prompt()),
                         ("translate", translate_prompt())):
        body = json.loads(client.request("text", mode).data)
        assert body["systemInstruction"]["parts"][0]["text"] == prompt
        assert body["generationConfig"]["temperature"] == 0.2
        assert body["generationConfig"]["maxOutputTokens"] == 2000


# ================================================================== Quick Look / UI
def sse(*texts):
    lines = "".join("data: " + json.dumps({"candidates": [{"content": {"parts": [{"text": t}]}}]}) + "\n\n"
                    for t in texts)
    return io.BytesIO(lines.encode())


class FakeResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


@pytest.fixture(scope="module")
def qapp():
    from pcassistant.ui.widgets import clear_caches
    app = QApplication.instance() or QApplication([])
    yield app
    clear_caches()


@pytest.fixture
def ui4(qapp, tmp_path):
    seen, tool_calls = [], []

    def opener(req, timeout=0):
        seen.append(json.loads(req.data))
        return sse("Done")

    svc = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[lambda: APPS], ai_opener=opener,
                         tools=lambda target: (tool_calls.append(target) or True, "Tool ran"))
    svc.index.refresh()
    svc.settings.set_api_key("k"); svc.settings.save()
    builtin_preview(svc)
    roots = {n: str(tmp_path) for n in ("Home", "Desktop", "Downloads", "Documents", "Pictures", "Music", "Videos")}
    w = LauncherWindow(svc, roots, auto_hide=False, sync=True)
    w.show()
    yield w, svc, seen, tmp_path, tool_calls
    w.preview.close(); w.details.close(); w.close()


def _type(w, text):
    QTest.keyClicks(w.edit, text); w._refresh()


def _select_file(w, tmp_path, name, text="hello"):
    (tmp_path / name).write_text(text)
    w._set_mode(Mode.FILES, refresh=False)
    w._browse(str(tmp_path))
    i = next(i for i, row in enumerate(w.model.rows) if row.result and row.result.title == name)
    w.list.setCurrentIndex(w.model.index(i))


def test_quick_look_previewable_is_files_and_folders_only():
    assert not PreviewPanel.previewable(None)
    assert not PreviewPanel.previewable(Result(title="a", kind=Kind.APP, action=ActionType.LAUNCH, target="a"))
    assert PreviewPanel.previewable(Result(title="f", kind=Kind.FILE, action=ActionType.OPEN_PATH, target="f"))
    assert PreviewPanel.previewable(Result(title="d", kind=Kind.FOLDER, action=ActionType.OPEN_PATH, target="d"))
    assert PreviewPanel.WIDTH >= 860 and PreviewPanel.HEIGHT >= 600     # a real page, not a teaser


def test_space_opens_and_closes_quick_look_when_search_is_empty(ui4):
    w, _svc, _seen, tmp, _tools = ui4
    _select_file(w, tmp, "note.txt", "line one\nline two")
    assert w.edit.text() == ""
    QTest.keyClick(w.edit, Qt.Key.Key_Space)
    assert w.preview.isVisible() and w.preview.kind == "text"
    QTest.keyClick(w.edit, Qt.Key.Key_Space)
    assert not w.preview.isVisible()
    QTest.keyClick(w.edit, Qt.Key.Key_Space)
    assert w.preview.isVisible()
    QTest.keyClick(w.edit, Qt.Key.Key_Escape)
    assert not w.preview.isVisible() and w.isVisible() and w.mode is Mode.FILES


def test_space_does_nothing_while_searching_or_on_an_app(ui4):
    w, _svc, _seen, _tmp, _tools = ui4
    QTest.keyClick(w.edit, Qt.Key.Key_Space)                 # home view: the app row isn't previewable
    assert not w.preview.isVisible()
    w.edit.clear()
    _type(w, "hello")
    QTest.keyClick(w.edit, Qt.Key.Key_Space)
    assert not w.preview.isVisible()


def test_file_tool_action_runs_and_toasts(ui4):
    w, _svc, _seen, tmp, tool_calls = ui4
    _select_file(w, tmp, "note.txt", "hello")
    w._run_action("zip")
    assert tool_calls == [f"zip:{tmp / 'note.txt'}"]
    assert w.toast.text() == "Tool ran"


def test_summarize_file_action_streams_with_the_summary_prompt(ui4):
    w, _svc, seen, tmp, _tools = ui4
    _select_file(w, tmp, "note.txt", "hello world, this is a note")
    w._run_action("ai_summarize")
    assert w.stack.currentIndex() == 1
    assert "Done" in w.answer.toPlainText()
    body = seen[0]
    assert body["systemInstruction"]["parts"][0]["text"] == summarize_prompt()
    assert body["generationConfig"]["temperature"] == 0.2
    assert body["contents"][0]["parts"][0]["text"] == "hello world, this is a note"
