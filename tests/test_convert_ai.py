import io
import json
import urllib.error
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from pcassistant.bootstrap import build_services
from pcassistant.convert import currency as cur, timez, units
from pcassistant.core.gemini import GeminiClient, GeminiError, looks_like_question, system_prompt
from pcassistant.core.models import ActionType, Kind, SearchContext
from pcassistant.core.settings import Settings
from pcassistant.plugins.ask_ai import AskAIPlugin
from pcassistant.plugins.convert import ConvertPlugin
from pcassistant.plugins.system_commands import SystemCommandsPlugin
from tests.helpers import FakeBackend

CTX = SearchContext()
NOW = datetime(2026, 11, 6, 9, 0, tzinfo=ZoneInfo("Africa/Nairobi"))
FAKE = {"result": "success", "time_last_update_unix": 1793700000,
        "rates": {"USD": 1, "KES": 129.2, "EUR": 0.86, "GBP": 0.76, "JPY": 150.0}}


def conv(fetch=lambda: FAKE, tmp=None):
    rc = cur.RateCache(tmp, fetch)
    return ConvertPlugin(rc, now=lambda: NOW), rc


# ------------------------------------------------------------------ units
@pytest.mark.parametrize("q,big", [("5 km in miles", "= 3.106856 mi"), ("5km to mi", "= 3.106856 mi"), ("72 f to c", "= 22.222222 °C"),
                                   ("0 c in f", "= 32 °F"), ("100 c in k", "= 373.15 K"), ("1 gb in mb", "= 1000 MB"),
                                   ("1 gib in mib", "= 1024 MiB"), ("2 hours in minutes", "= 120 min"),
                                   ("5 in to cm", "= 12.7 cm"), ("10 lbs to kg", "= 4.535924 kg"),
                                   ("60 mph in km/h", "= 96.56064 km/h"), ("1 acre in m2", "= 4046.856422 m²"),
                                   ("1,000 m in km", "= 1 km"), ("3 cups in ml", "= 709.764709 ml")])
def test_unit_conversions(q, big):
    p, _ = conv()
    r = p.search(q, CTX)
    assert r and r[0].big_text == big and r[0].action is ActionType.COPY_TEXT and r[0].kind is Kind.CALC, q


@pytest.mark.parametrize("q,big", [("5mi", "= 8.04672 km"), ("5km", "= 3.106856 mi"),
                                   ("22c", "= 71.6 °F"), ("72f", "= 22.222222 °C"),
                                   ("10kg", "= 22.046226 lb"), ("5gb", "= 5000 MB"),
                                   ("5min", "= 300 s"), ("5b", "= 40 bit")])
def test_bare_amounts_convert_automatically_in_both_directions(q, big):
    p, _ = conv()
    r = p.search(q, CTX)
    assert r and r[0].big_text == big, q


@pytest.mark.parametrize("q", ["5 km in kg", "chrome", "5 apples in pears", "km in miles", "hello world there"])
def test_unit_nonsense_returns_nothing(q):
    p, _ = conv()
    assert p.search(q, CTX) == []


def test_inches_convert_without_being_told_the_target():
    """2in means 2 inches: the word "in" must not stop the conversion."""
    p, _ = conv()
    assert p.search("2in", CTX)[0].big_text == "= 5.08 cm"
    assert p.search("2 in", CTX)[0].big_text == "= 5.08 cm"


def test_copy_target_is_the_plain_number():
    p, _ = conv()
    assert p.search("5 km in miles", CTX)[0].target == "3.106856"
    assert p.search("100 usd to kes", CTX)[0].target == "12920.00"


# ------------------------------------------------------------------ currency
def test_currency_rows_aliases_and_attribution():
    p, _ = conv()
    r = p.search("100 usd to kes", CTX)[0]
    assert r.big_text == "= 12,920.00 KES" and "Exchange Rate API" in r.subtitle and "1 USD = 129.2 KES" in r.subtitle
    assert p.search("$100 to kes", CTX)[0].target == "12920.00"
    assert p.search("10 euros in shillings", CTX)[0].big_text.endswith("KES")
    assert p.search("100 kes to usd", CTX)[0].target == "{:.2f}".format(100 / 129.2)
    assert p.search("100 xyz to kes", CTX) == []


def test_currency_unavailable_offline_returns_nothing_not_crash():
    def boom(): raise OSError("offline")
    p, _ = conv(boom)
    assert p.search("100 usd to kes", CTX) == []


def test_rates_cached_to_disk_and_reused_for_a_day(tmp_path):
    calls = []
    clock = [1_000_000.0]
    def fetch(): calls.append(1); return FAKE
    rc = cur.RateCache(tmp_path / "r.json", fetch, now=lambda: clock[0])
    assert rc.ensure() and len(calls) == 1
    clock[0] += 3600 * 5
    assert rc.ensure() and len(calls) == 1                       # still fresh
    rc2 = cur.RateCache(tmp_path / "r.json", fetch, now=lambda: clock[0])   # new process, same day
    assert rc2.ensure() and len(calls) == 1 and rc2.rate("USD", "KES") == 129.2
    assert (tmp_path / "r.json").exists()


def test_stale_cache_is_used_immediately_and_failures_back_off(tmp_path):
    clock = [1_000_000.0]
    rc = cur.RateCache(tmp_path / "r.json", lambda: FAKE, now=lambda: clock[0]); rc.ensure()
    clock[0] += 3 * 86400
    fails = []
    def bad(): fails.append(1); raise OSError("down")
    rc._fetch = bad
    assert rc.stale and rc.ensure()                                # stale rates still answer
    import time; time.sleep(0.1)
    n = len(fails); clock[0] += 5
    rc.ensure(); rc.ensure(); time.sleep(0.1)
    assert len(fails) == n                                          # no hammering after a failure


def test_bad_provider_payload_is_rejected():
    rc = cur.RateCache(None, lambda: {"result": "error", "rates": {}})
    assert not rc.ensure() and rc.rates == {}


# ------------------------------------------------------------------ time zones
@pytest.mark.parametrize("q,big,detail", [("3pm EST in Nairobi", "= 11:00 PM", "3:00 PM EST → EAT (Nairobi) · same day"),
                                          ("15:00 utc to tokyo", "= 12:00 AM", "next day"),
                                          ("9am pst in new york", "= 12:00 PM", "same day"),
                                          ("noon in london", "= 9:00 AM", "same day"),
                                          ("11pm nairobi to los angeles", "= 12:00 PM", "same day")])
def test_timezone_conversions(q, big, detail):
    p, _ = conv()
    r = p.search(q, CTX)
    assert r and r[0].big_text == big and detail in r[0].subtitle, (q, r and (r[0].big_text, r[0].subtitle))


def test_time_in_city_and_bad_inputs():
    p, _ = conv()
    assert p.search("time in tokyo", CTX)[0].big_text == "= 3:00 PM"
    assert p.search("what time is it in london", CTX)[0].big_text == "= 6:00 AM"
    for bad in ("25pm in nairobi", "3pm in atlantis", "5 to 6", "hello in nairobi"):
        assert p.search(bad, CTX) == [], bad


def test_next_and_previous_day_labels():
    a = timez.answer("11pm EST in tokyo", now=NOW); assert "next day" in a.detail
    b = timez.answer("1am tokyo in new york", now=NOW); assert "previous day" in b.detail


# ------------------------------------------------------------------ question detection + Ask row
@pytest.mark.parametrize("q", ["how tall is cristiano ronaldo", "what is the capital of kenya", "why is the sky blue",
                               "is python faster than go", "explain quantum computing", "tallest mountain in africa?",
                               "who won the 2022 world cup"])
def test_questions(q):
    assert looks_like_question(q)


@pytest.mark.parametrize("q", ["chrome", "how", "is it", "visual studio code", "3-2", "downloads", "word", "spotify premium"])
def test_not_questions(q):
    assert not looks_like_question(q)


def ask(has_key=True, enabled=True):
    return AskAIPlugin(lambda: Settings(ask_ai_enabled=enabled), lambda: has_key)


def test_ask_row_states():
    r = ask().search("how tall is ronaldo", CTX)[0]
    assert r.action is ActionType.ASK_AI and r.target == "how tall is ronaldo" and r.badge == "Gemini" and r.kind is Kind.AI
    s = ask(has_key=False).search("how tall is ronaldo", CTX)[0]
    assert s.action is ActionType.OPEN_SETTINGS and "API key" in s.subtitle
    assert ask(enabled=False).search("how tall is ronaldo", CTX) == []
    assert ask().search("5 km in miles", CTX) == [] and ask().search("2+2", CTX) == []


def test_ask_row_sits_above_google_row(tmp_path):
    s = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[])
    kinds = [r.kind for r in s.router.search("how tall is ronaldo", CTX)]
    assert kinds.index(Kind.AI) < kinds.index(Kind.WEB) and kinds[-1] is Kind.WEB


# ------------------------------------------------------------------ Gemini client (fake transport)
class FakeResp:
    def __init__(self, lines): self.lines = [l.encode() for l in lines]
    def __iter__(self): return iter(self.lines)
    def __enter__(self): return self
    def __exit__(self, *a): return False


def sse(*chunks):
    return FakeResp([f"data: {json.dumps({'candidates': [{'content': {'parts': [{'text': c}]}}]})}\n" for c in chunks] + ["\n"])


def client(opener, key="K"):
    return GeminiClient(key, "gemini-3.5-flash-lite", opener=opener, today=lambda: date(2026, 11, 6))


def test_stream_yields_chunks_and_request_is_well_formed():
    seen = {}
    def opener(req, timeout):
        seen["req"] = req; return sse("He is ", "187 cm.")
    c = client(opener)
    assert list(c.stream("how tall is ronaldo")) == ["He is ", "187 cm."]
    req = seen["req"]
    assert req.full_url.endswith("gemini-3.5-flash-lite:streamGenerateContent?alt=sse")
    assert req.get_header("X-goog-api-key") == "K" and "K" not in req.full_url          # key in header only
    body = json.loads(req.data)
    assert body["contents"][0]["parts"][0]["text"] == "how tall is ronaldo"
    assert "Friday 06 November 2026" in body["systemInstruction"]["parts"][0]["text"]
    assert body["generationConfig"]["maxOutputTokens"] > 0


def http_error(code, msg=""):
    body = json.dumps({"error": {"message": msg}}).encode()
    def opener(req, timeout): raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(body))
    return opener


@pytest.mark.parametrize("code,msg,expect", [(400, "API key not valid. Please pass a valid API key.", "isn't valid"),
                                             (403, "denied", "rejected the API key"), (404, "model not found", "doesn't know a model"),
                                             (429, "quota", "rate limit"), (503, "overloaded", "trouble")])
def test_http_errors_become_friendly_messages(code, msg, expect):
    with pytest.raises(GeminiError) as e:
        list(client(http_error(code, msg)).stream("q"))
    assert expect in str(e.value) and e.value.status == code


def test_network_down_missing_key_blocked_and_empty():
    def down(req, timeout): raise urllib.error.URLError("dns")
    with pytest.raises(GeminiError, match="internet"):
        list(client(down).stream("q"))
    with pytest.raises(GeminiError, match="API key"):
        list(client(down, key="").stream("q"))
    blocked = FakeResp([f"data: {json.dumps({'promptFeedback': {'blockReason': 'SAFETY'}})}\n"])
    with pytest.raises(GeminiError, match="declined"):
        list(client(lambda r, timeout: blocked).stream("q"))
    with pytest.raises(GeminiError, match="empty"):
        list(client(lambda r, timeout: FakeResp(["\n"])).stream("q"))


def test_thought_parts_and_garbage_lines_are_ignored():
    r = FakeResp(["data: not json\n", f"data: {json.dumps({'candidates': [{'content': {'parts': [{'text': 'hidden', 'thought': True}, {'text': 'ok'}]}}]})}\n",
                  ": keepalive\n", "data: [DONE]\n"])
    assert client(lambda req, timeout: r).generate("q") == "ok"


def test_services_ai_client_follows_settings(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    s = build_services(directory=tmp_path, backend=FakeBackend(), scanners=[])
    assert s.ai_client() is None
    s.settings.set_api_key("abc"); s.settings.value.gemini_model = "gemini-x"
    c = s.ai_client(); assert c.api_key == "abc" and c.model == "gemini-x"
    s.settings.value.ask_ai_enabled = False
    assert s.ai_client() is None


def test_system_prompt_mentions_date():
    assert "Friday 06 November 2026" in system_prompt(date(2026, 11, 6))


# ------------------------------------------------------------------ system command rows
@pytest.mark.parametrize("q,expect", [("lock", "lock"), ("rest", "restart"), ("shut", "shutdown"), ("reboot", "restart"),
                                      ("dark", "dark_mode"), ("recycle", "empty_recycle_bin"), ("sign", "signout"), ("sleep", "sleep"),
                                      ("log off", "signout"), ("empty", "empty_recycle_bin")])
def test_system_command_search(q, expect):
    out = SystemCommandsPlugin().search(q, CTX)
    assert expect in [r.target for r in out], q


def test_system_commands_do_not_flood_normal_searches():
    p = SystemCommandsPlugin()
    for q in ("chrome", "spotify", "x", "visual studio code", "discord"):
        assert p.search(q, CTX) == [], q
