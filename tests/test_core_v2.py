"""System commands, quick actions, settings, hotkeys."""
import pytest

from pcassistant.core import settings as S
from pcassistant.core.actions import actions_for
from pcassistant.core.controller import ActivationController, Status
from pcassistant.core.hotkeys import HotkeyError, MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, parse_hotkey
from pcassistant.core.launch_policy import LaunchPolicy, Verdict
from pcassistant.core.launcher import Launcher
from pcassistant.core.models import ActionType, Kind, Result
from pcassistant.core.state import StateStore
from pcassistant.core.syscmd import ARGV, COMMANDS, CONFIRM_COMMANDS
from tests.helpers import FakeBackend, app, command, res

P = LaunchPolicy()


def ctl(tmp_path, answer=False):
    b = FakeBackend()
    c = ActivationController(policy=P, launcher=Launcher(b), state=StateStore(tmp_path / "s.json"))
    asked = []
    c.confirm = lambda r, d: (asked.append((r.target, d.reason)), answer)[1]
    c.clipboard = lambda t: b.calls.append(("clip", t))
    return c, b, asked


# ---------------------------------------------------------------- system commands
def test_confirm_set_is_exactly_the_destructive_ones():
    assert CONFIRM_COMMANDS == {"restart", "shutdown", "signout", "empty_recycle_bin"}


@pytest.mark.parametrize("cid", ["restart", "shutdown", "signout", "empty_recycle_bin"])
def test_destructive_commands_confirm_and_cancel_runs_nothing(tmp_path, cid):
    c, b, asked = ctl(tmp_path, answer=False)
    out = c.activate(command(cid))
    assert out.status is Status.CANCELLED and b.calls == [] and asked[0][0] == cid and asked[0][1]


@pytest.mark.parametrize("cid", ["restart", "shutdown", "signout", "empty_recycle_bin"])
def test_destructive_commands_run_once_after_confirm(tmp_path, cid):
    c, b, _ = ctl(tmp_path, answer=True)
    assert c.activate(command(cid)).status is Status.LAUNCHED and b.calls == [("cmd", cid)]


@pytest.mark.parametrize("cid", ["lock", "sleep", "dark_mode"])
def test_harmless_commands_run_without_dialog(tmp_path, cid):
    c, b, asked = ctl(tmp_path)
    assert c.activate(command(cid)).status is Status.LAUNCHED and asked == [] and b.calls == [("cmd", cid)]
    assert c.state.recents() == []                                   # commands never enter recents


@pytest.mark.parametrize("src", ["", "file_search", "evil", "app_launcher"])
def test_commands_from_other_sources_are_denied(tmp_path, src):
    c, b, _ = ctl(tmp_path, answer=True)
    assert c.activate(command("shutdown", src)).status is Status.DENIED and b.calls == []


def test_unknown_command_denied_and_wrong_kind_denied(tmp_path):
    c, b, _ = ctl(tmp_path, answer=True)
    assert c.activate(command("format_c")).status is Status.DENIED
    r = Result("x", Kind.FILE, ActionType.SYSTEM_COMMAND, "lock", source_plugin="system_commands")
    assert c.activate(r).status is Status.DENIED and b.calls == []


def test_command_argv_table():
    assert ARGV["restart"] == ["shutdown.exe", "/r", "/t", "0"]
    assert ARGV["shutdown"][:2] == ["shutdown.exe", "/s"] and ARGV["signout"] == ["shutdown.exe", "/l"]
    assert ARGV["lock"][-1] == "user32.dll,LockWorkStation" and "Suspend" in ARGV["sleep"][-1]
    assert set(ARGV) | {"empty_recycle_bin", "dark_mode", "restart_explorer", "battery_report",
                        "play_pause", "next_track", "prev_track", "mute", "volume_up", "volume_down", "high_contrast", "color_filters", "text_size", "sticky_keys"} == set(COMMANDS)


# ---------------------------------------------------------------- quick actions
def test_reveal_and_copy_path_for_files_and_apps(tmp_path):
    c, b, asked = ctl(tmp_path)
    f = res(r"C:\Users\k\setup.exe", "file_search")
    assert c.reveal(f).status is Status.OPENED and b.calls[-1] == ("reveal", r"C:\Users\k\setup.exe") and asked == []
    b.shortcuts[r"C:\SM\Chrome.lnk"] = r"C:\Program Files\Chrome\chrome.exe"
    a = app(r"C:\SM\Chrome.lnk")
    c.reveal(a); assert b.calls[-1] == ("reveal", r"C:\Program Files\Chrome\chrome.exe")
    assert c.copy_path(a).status is Status.COPIED and b.calls[-1][0] == "clip"
    assert b.calls[-1][1].endswith("chrome.exe")


def test_reveal_never_executes_or_confirms(tmp_path):
    c, b, asked = ctl(tmp_path)
    c.reveal(res(r"C:\x\evil.bat", "file_search"))
    assert asked == [] and [x[0] for x in b.calls] == ["reveal"]


def test_store_app_location_and_missing_location(tmp_path):
    c, b, _ = ctl(tmp_path)
    st = Result("Claude", Kind.APP, ActionType.LAUNCH, r"shell:AppsFolder\C!App", details={"Path": r"C:\WA\Claude"})
    assert c.resolve_path(st) == r"C:\WA\Claude"
    assert c.reveal(Result("x", Kind.APP, ActionType.LAUNCH, r"shell:AppsFolder\x!y")).status is Status.FAILED
    assert c.copy_path(Result("1", Kind.CALC, ActionType.COPY_TEXT, "1")).status is Status.FAILED


def test_reveal_missing_file_reports_failure(tmp_path):
    c, b, _ = ctl(tmp_path)
    b.existing = False
    assert c.reveal(res(r"C:\gone.txt", "file_search")).status is Status.FAILED


def test_actions_for():
    ids = lambda r, **k: [a.id for a in actions_for(r, pinned=k.get("pinned", False), is_recent=k.get("recent", False))]
    assert ids(app("x.lnk")) == ["open", "run_admin", "reveal", "copy_path", "copy_name", "copy_uri",
                                 "pin", "uninstall", "shortcut"]
    assert ids(app("x.lnk"), pinned=True, recent=True)[-4:] == ["unpin", "uninstall", "shortcut", "remove_recent"]
    assert ids(command("lock")) == ["open"]
    assert ids(Result("1", Kind.CALC, ActionType.COPY_TEXT, "1")) == []
    assert "reveal" in ids(res("C:\\x", "f", Kind.FOLDER))


def test_ask_and_settings_actions_are_outcomes_not_launches(tmp_path):
    c, b, _ = ctl(tmp_path)
    ask = Result("Ask", Kind.AI, ActionType.ASK_AI, "how tall is x")
    assert c.activate(ask).status is Status.ASK and c.activate(ask).message == "how tall is x"
    assert c.activate(Result("s", Kind.AI, ActionType.OPEN_SETTINGS, "")).status is Status.SETTINGS and b.calls == []


# ---------------------------------------------------------------- trusted sources configurable
def test_untrusting_app_launcher_makes_apps_ask_first(tmp_path):
    c, b, asked = ctl(tmp_path)
    c.policy.trusted_sources = frozenset({"pinned_apps"})
    assert c.policy.decide(app("x.exe", "app_launcher")).verdict is Verdict.CONFIRM
    assert c.policy.decide(app("x.exe", "pinned_apps")).verdict is Verdict.LAUNCH_NOW
    c.policy.trusted_sources = frozenset()
    assert c.policy.decide(app("x.exe", "pinned_apps")).verdict is Verdict.CONFIRM


def test_settings_cannot_trust_arbitrary_plugins():
    s = S.Settings(trusted_sources=["app_launcher", "file_search", "evil", "calculator"]).sanitized()
    assert s.trusted_sources == ["app_launcher"]


# ---------------------------------------------------------------- settings store + secrets
def test_settings_roundtrip_and_defaults(tmp_path):
    st = S.SettingsStore(tmp_path / "c.json")
    assert st.value.hotkey == "Alt+Space" and st.value.gemini_model == "gemini-3.6-flash"
    st.value.hotkey = "Ctrl+Alt+Space"; st.set_api_key("AIza-secret"); st.save()
    raw = (tmp_path / "c.json").read_text()
    assert "AIza-secret" not in raw                                  # never stored as readable text
    st2 = S.SettingsStore(tmp_path / "c.json")
    assert st2.value.hotkey == "Ctrl+Alt+Space" and st2.api_key() == "AIza-secret"


def test_env_var_overrides_stored_key(tmp_path, monkeypatch):
    st = S.SettingsStore(tmp_path / "c.json"); st.set_api_key("stored")
    monkeypatch.setenv("GEMINI_API_KEY", "from-env")
    assert st.api_key() == "from-env"


def test_corrupt_or_unknown_settings_do_not_crash(tmp_path):
    (tmp_path / "c.json").write_text('{"hotkey": "F8", "hotkey_alt_space": true, "bogus": 1, "backdrop": "weird"}')
    st = S.SettingsStore(tmp_path / "c.json")
    assert st.value.hotkey == "F8" and st.value.backdrop == "glass"
    (tmp_path / "d.json").write_text("not json")
    assert S.SettingsStore(tmp_path / "d.json").value.hotkey == "Alt+Space"


def test_old_settings_files_move_to_alt_space_once(tmp_path):
    (tmp_path / "c.json").write_text('{"hotkey": "F9"}')
    st = S.SettingsStore(tmp_path / "c.json")
    assert st.value.hotkey == "Alt+Space"
    st.value.hotkey = "F9"; st.save()                                # a later, deliberate choice sticks
    assert S.SettingsStore(tmp_path / "c.json").value.hotkey == "F9"


# ---------------------------------------------------------------- hotkeys
@pytest.mark.parametrize("spec,mods,vk", [("F9", 0, 0x78), ("Ctrl+Space", MOD_CONTROL, 0x20), ("Alt+Space", MOD_ALT, 0x20),
                                          ("Ctrl+Alt+K", MOD_CONTROL | MOD_ALT, ord("K")), ("Win+Shift+S", MOD_WIN | MOD_SHIFT, ord("S")),
                                          ("Meta+Space", MOD_WIN, 0x20), ("ctrl + shift + f12", MOD_CONTROL | MOD_SHIFT, 0x7B)])
def test_parse_hotkey(spec, mods, vk):
    assert parse_hotkey(spec) == (mods, vk)


@pytest.mark.parametrize("bad", ["", "K", "Space", "Ctrl", "Ctrl+", "Foo+K", "Ctrl+Ã", "Alt+F4", "Ctrl+Esc", "5"])
def test_parse_hotkey_rejects(bad):
    with pytest.raises(HotkeyError):
        parse_hotkey(bad)
