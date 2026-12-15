"""v3 features: /g and /fix, open-intent file search, process killer, x multiplication, defaults, preview."""
import json
import os
import time
from datetime import date, datetime, timedelta, timezone

import pytest

from pcassistant.convert.currency import RateCache
from pcassistant.core import processes as P
from pcassistant.core.controller import ActivationController, Status
from pcassistant.core.gemini import GeminiClient, fix_prompt, system_prompt
from pcassistant.core.launch_policy import LaunchPolicy, Verdict
from pcassistant.core.launcher import Launcher
from pcassistant.core.models import ActionType, Kind, Mode, Result, SearchContext
from pcassistant.core.nl_query import parse_file_query
from pcassistant.core.preview import build_preview
from pcassistant.core.settings import Settings
from pcassistant.core.state import StateStore
from pcassistant.core.textextract import extract_text
from pcassistant.plugins.ask_ai import AskAIPlugin, parse_command
from pcassistant.plugins.calculator import CalculatorPlugin, evaluate, looks_like_math
from pcassistant.plugins.convert import ConvertPlugin
from pcassistant.plugins.file_search import FileSearchPlugin
from pcassistant.plugins.process_killer import ProcessKillerPlugin
from tests.helpers import FakeBackend

CTX = SearchContext()
TODAY = date(2026, 11, 7)


# ------------------------------------------------------------------ Gemini: /g and /fix
def _ai(key=True, enabled=True):
    return AskAIPlugin(lambda: Settings(ask_ai_enabled=enabled), lambda: key)


def test_g_command_always_asks_even_when_not_question_shaped():
    r = _ai().search("/g ronaldo height", CTX)[0]
    assert r.action is ActionType.ASK_AI and r.target == "ronaldo height" and r.details["mode"] == "ask" and r.score >= 900
    assert _ai().search("/ask what is 2+2", CTX)[0].action is ActionType.ASK_AI
    assert _ai().search("ronaldo height", CTX) == []                      # no command, not a question


def test_g_alone_shows_hint_row_and_disabled_or_missing_key_are_safe():
    r = _ai().search("/g", CTX)[0]
    assert r.target == "" and "after /g" in r.subtitle
    assert _ai(enabled=False).search("/g hello there", CTX) == []
    setup = _ai(key=False).search("/g hello there", CTX)[0]
    assert setup.action is ActionType.OPEN_SETTINGS                       # never pretends to ask without a key


def test_fix_command_variants():
    assert parse_command("/fix i has a apple") == ("fix", "i has a apple")
    assert parse_command("fix: teh cat") == ("fix", "teh cat")
    assert parse_command("fix my wifi") is None                           # plain words are not a command
    r = _ai().search("/fix", CTX)[0]
    assert r.details["use_clipboard"] is True and r.details["mode"] == "fix"
    r2 = _ai().search("/fix teh cat", CTX)[0]
    assert r2.target == "teh cat" and r2.details["use_clipboard"] is False


def test_fix_mode_uses_grammar_prompt_and_low_temperature():
    c = GeminiClient("k", "m")
    body = json.loads(c.request("teh cat", "fix").data)
    assert body["systemInstruction"]["parts"][0]["text"] == fix_prompt()
    assert body["generationConfig"]["temperature"] <= 0.2
    ask = json.loads(c.request("q").data)
    assert ask["systemInstruction"]["parts"][0]["text"] == system_prompt(date.today())


# ------------------------------------------------------------------ open-intent file search
def test_parse_open_phrases():
    q = parse_file_query("open dewier 20k", TODAY)
    assert q.explicit and q.terms == ["dewier", "20k"] and q.structured
    q = parse_file_query("open latest download", TODAY)
    assert q.folder_hint == "downloads" and q.recent_first and q.files_only and not q.terms
    q = parse_file_query("open latest word document", TODAY)
    assert q.exts == ["docx", "doc"] and q.recent_first and not q.terms
    q = parse_file_query("open downloads", TODAY)
    assert q.open_folder and q.folder_hint == "downloads"
    q = parse_file_query("open desktop", TODAY)
    assert q.open_folder and q.folder_hint == "desktop"


@pytest.fixture
def home(tmp_path):
    d = {k: tmp_path / k.capitalize() for k in ("downloads", "documents", "desktop")}
    for p in d.values():
        p.mkdir()
    return tmp_path, d


def _touch(path, age_hours, text="x"):
    path.write_text(text)
    t = time.time() - age_hours * 3600
    os.utime(path, (t, t))
    return path


def _plugin(tmp, d):
    s = Settings(everything_enabled=False)
    return FileSearchPlugin(lambda: s, {k: str(v) for k, v in d.items()}, today=lambda: TODAY)


def test_open_folder_returns_folder_row(home):
    tmp, d = home
    rows = _plugin(tmp, d).search("open downloads", CTX)
    assert len(rows) == 1 and rows[0].kind is Kind.FOLDER and rows[0].action is ActionType.BROWSE
    assert rows[0].target == str(d["downloads"])


# ------------------------------------------------------------------ calculator x
@pytest.mark.parametrize("q,val", [("5 x 3", 15), ("5x3", 15), ("2.5 X 4", 10), ("(2+3)x(4)", 20), ("12 x 3 + 1", 37)])
def test_x_means_multiply(q, val):
    assert looks_like_math(q) and evaluate(q) == val
    assert CalculatorPlugin().search(q, CTX)[0].big_text == f"= {val}"


@pytest.mark.parametrize("q", ["0x1F", "2x+3", "max 5", "3 x", "x 3", "10x20.png"])
def test_x_does_not_hijack_other_text(q):
    assert CalculatorPlugin().search(q, CTX) == []


# ------------------------------------------------------------------ defaults: local time, metric, home currency
def _conv(tmp_path, home="KES"):
    rc = RateCache(tmp_path / "r.json", lambda: {"base": "USD", "time": "x", "rates": {"USD": 1, "KES": 129.0, "EUR": 0.9}})
    now = datetime(2026, 11, 7, 10, 0, tzinfo=timezone(timedelta(hours=3)))
    return ConvertPlugin(rc, now=lambda: now, home_currency=lambda: home)


def test_time_without_target_converts_into_your_time(tmp_path):
    r = _conv(tmp_path).search("5 am utc", CTX)[0]
    assert r.big_text == "= 8:00 AM" and "your time" in r.subtitle
    assert _conv(tmp_path).search("5pm est", CTX)[0].big_text == "= 1:00 AM"
    assert _conv(tmp_path).search("5 am", CTX) == []                          # no zone = nothing to convert
    assert _conv(tmp_path).search("5 amsterdam", CTX) == []


@pytest.mark.parametrize("q,expect", [
    ("5 mi", "= 8.04672 km"), ("6 inches", "= 15.24 cm"), ("3 gallons", "= 11.356235 L"), ("10 lb", "= 4.535924 kg"),
    ("12 oz", "= 340.194277 g"), ("60 mph", "= 96.56064 km/h"), ("72 f", "= 22.222222 °C"), ("100 ft", "= 30.48 m"),
    ("5 km", "= 3.106856 mi"), ("10 kg", "= 22.046226 lb"), ("22 c", "= 71.6 °F")])
def test_bare_amounts_convert_both_ways(tmp_path, q, expect):
    assert _conv(tmp_path).search(q, CTX)[0].big_text == expect


@pytest.mark.parametrize("q", ["5 st", "100 kes", "5 apples"])
def test_defaults_leave_ambiguous_words_alone(tmp_path, q):
    assert _conv(tmp_path).search(q, CTX) == []


def test_a_glued_ambiguous_unit_still_converts(tmp_path):
    assert _conv(tmp_path).search("2st", CTX)[0].big_text == "= 12.700586 kg"


def test_bare_foreign_currency_goes_to_home_currency(tmp_path):
    assert _conv(tmp_path).search("100 usd", CTX)[0].big_text == "= 12,900.00 KES"
    assert _conv(tmp_path, "EUR").search("100 usd", CTX)[0].big_text == "= 90.00 EUR"
    assert _conv(tmp_path).search("100 try", CTX) == []                        # ambiguous code, not in the safe list


# ------------------------------------------------------------------ processes
TASKLIST = ('"chrome.exe","100","Console","1","200,000 K"\r\n"chrome.exe","101","Console","1","100,000 K"\r\n'
            '"svchost.exe","4","Services","0","9,000 K"\r\n"System","4","Services","0","1,000 K"\r\n'
            '"Code.exe","200","Console","1","50,000 K"\r\n')


def test_parse_tasklist_groups_and_drops_protected():
    g = P.parse_tasklist(TASKLIST)
    assert [(x.image, x.count, x.mem_kb) for x in g] == [("chrome.exe", 2, 300000), ("Code.exe", 1, 50000)]
    assert g[0].name == "Chrome" and g[0].mem_label == "293 MB"


def test_killable_rules():
    assert P.is_killable("chrome.exe") and P.is_killable("Notepad++.exe")
    for bad in ("csrss.exe", "SVCHOST.EXE", "System", "chrome", "a\\b.exe", "chrome.exe /F", "../x.exe", ""):
        assert not P.is_killable(bad)


def test_kill_image_errors_are_readable():
    class CP:                                                                  # noqa: D401
        def __init__(self, rc): self.returncode = rc
    P.kill_image("chrome.exe", run=lambda *a, **k: CP(0))
    with pytest.raises(P.ProcessError, match="isn't running"):
        P.kill_image("chrome.exe", run=lambda *a, **k: CP(128))
    with pytest.raises(P.ProcessError, match="administrator"):
        P.kill_image("chrome.exe", run=lambda *a, **k: CP(1))
    with pytest.raises(P.ProcessError):
        P.kill_image("lsass.exe", run=lambda *a, **k: CP(0))


GROUPS = [P.ProcGroup("chrome.exe", 14, 1_300_000), P.ProcGroup("Code.exe", 6, 800_000), P.ProcGroup("notepad.exe", 1, 9_000)]


def test_kill_plugin_lists_matches_and_bare_kill_lists_heaviest():
    pl = ProcessKillerPlugin(lambda: GROUPS)
    rows = pl.search("kill chrome", CTX)
    assert [r.target for r in rows] == ["chrome.exe"] and rows[0].action is ActionType.KILL_PROCESS
    assert rows[0].title == "End Chrome" and "14 processes" in rows[0].subtitle
    assert [r.target for r in pl.search("kill", CTX)] == ["chrome.exe", "Code.exe", "notepad.exe"]
    assert pl.search("end", CTX) == [] and pl.search("kill zzzz", CTX) == [] and pl.search("chrome", CTX) == []


def _killrow(target="chrome.exe", source="process_killer"):
    return Result(title="End X", kind=Kind.COMMAND, action=ActionType.KILL_PROCESS, target=target, source_plugin=source)


def test_kill_always_confirms_and_other_sources_or_protected_targets_are_denied():
    pol = LaunchPolicy()
    assert pol.decide(_killrow()).verdict is Verdict.CONFIRM
    assert pol.decide(_killrow(source="file_search")).verdict is Verdict.DENY
    assert pol.decide(_killrow(source="app_launcher")).verdict is Verdict.DENY
    assert pol.decide(_killrow("lsass.exe")).verdict is Verdict.DENY
    assert pol.decide(_killrow("x.exe /F")).verdict is Verdict.DENY


def _controller(tmp_path, approve):
    be = FakeBackend()
    c = ActivationController(policy=LaunchPolicy(), launcher=Launcher(be), state=StateStore(tmp_path / "s.json"),
                             confirm=lambda r, d: approve)
    return c, be


def test_kill_runs_only_after_approval(tmp_path):
    c, be = _controller(tmp_path, approve=False)
    assert c.activate(_killrow()).status is Status.CANCELLED and be.calls == []
    c, be = _controller(tmp_path, approve=True)
    assert c.activate(_killrow()).status is Status.LAUNCHED and be.calls == [("kill", "chrome.exe")]
    c, be = _controller(tmp_path, approve=True)
    assert c.activate(_killrow(source="web_search")).status is Status.DENIED and be.calls == []


def test_extract_text_rejects_binary_and_huge_office_members(tmp_path):
    b = tmp_path / "x.txt"; b.write_bytes(b"abc\x00def")
    assert extract_text(str(b)) is None
    bad = tmp_path / "bad.docx"; bad.write_text("not a zip")
    assert extract_text(str(bad)) is None
    assert extract_text(str(tmp_path / "nope.txt")) is None


def test_info_row_enter_does_nothing_and_is_not_an_error(tmp_path):
    c, be = _controller(tmp_path, approve=True)
    r = Result(title="No files", kind=Kind.INFO, action=ActionType.NOTHING, target="no-match:x", source_plugin="file_search")
    assert c.activate(r).status is Status.CANCELLED and be.calls == []


# ------------------------------------------------------------------ preview data
def test_build_preview_kinds(tmp_path):
    (tmp_path / "a.txt").write_text("\n".join(f"line {i}" for i in range(100)))
    (tmp_path / "p.png").write_bytes(b"x"); (tmp_path / "d.pdf").write_bytes(b"%PDF"); (tmp_path / "z.bin").write_bytes(b"\x00\x01")
    sub = tmp_path / "sub"; sub.mkdir()
    for i in range(20):
        (sub / f"f{i}.txt").write_text("x")
    t = build_preview(str(tmp_path / "a.txt"))
    assert t.kind == "text" and t.text.endswith("…") and "line 0" in t.text and "line 99" not in t.text
    assert build_preview(str(tmp_path / "p.png")).kind == "image"
    assert build_preview(str(tmp_path / "d.pdf")).kind == "pdf"
    binary = build_preview(str(tmp_path / "z.bin"))
    assert binary.kind == "text" and "Hex preview" in binary.html
    f = build_preview(str(sub))
    assert f.kind == "folder" and len(f.entries) == 14 and f.more == 6
    assert build_preview(str(tmp_path / "gone.txt")) is None


def test_explicit_open_with_no_match_shows_info_row_not_silence(home):
    tmp, d = home
    rows = _plugin(tmp, d).search("open latest download", CTX)
    assert len(rows) == 1 and rows[0].kind is Kind.INFO and rows[0].action is ActionType.NOTHING
    assert "Downloads" in rows[0].subtitle
    assert _plugin(tmp, d).search("invoice pdf last week", CTX) == []          # no verb: stays quiet
