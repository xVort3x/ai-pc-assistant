"""DigUp integration: hit parsing, the search-service client, and the dig: plugin.

The client tests run against a fake helper implementing DigUp's search-service
JSON-lines protocol (Sources/digup/SearchService.swift) — no real DigUp needed.
Nothing here touches the machine's real DigUp install or index.
"""
import json
import subprocess
import sys
import time

import pytest

from pcassistant.core import digup as dg
from pcassistant.core.digup import DigUpClient, DigUpError, DigUpHit, DigUpTimeout
from pcassistant.core.models import ActionType, Kind, Mode, SearchContext
from pcassistant.core.settings import Settings
from pcassistant.plugins.digup_search import DigUpPlugin

HIT_PDF = {"path": "C:/Users/me/Documents/lease.pdf", "kind": "pdf", "segment": "page",
           "segment_id": 7, "score": 12.5, "z": 3.1, "cosine": 0.71, "loc": 4,
           "excerpt": "Tenant may keep pets with written consent.", "size": 90210,
           "modified": 1700000000.0}
HIT_DOC = {"path": "C:/Users/me/Documents/lease.pdf", "kind": "pdf", "segment": "page",
           "segment_id": 9, "score": 9.0, "loc": 9, "excerpt": "second segment, same file"}

FAKE_HELPER = r'''
import json, sys, time
print(json.dumps({"event": "ready", "index": "fake"}), flush=True)
for line in sys.stdin:
    try:
        req = json.loads(line)
    except ValueError:
        continue
    op, rid = req.get("op"), req.get("id")
    def send(obj):
        obj["id"] = rid
        print(json.dumps(obj), flush=True)
    if op == "quit":
        send({"ok": True}); break
    if op == "search":
        q = req.get("q", "")
        if "slow" in q:
            time.sleep(1.2)
        if "boom" in q:
            send({"ok": False, "error": "index is locked"}); continue
        print(json.dumps({"event": "encoder", "state": "ready", "seconds": 0.01}), flush=True)
        send({"hits": [{"path": "C:/Docs/lease.pdf", "kind": "pdf", "segment": "page",
                        "segment_id": 7, "score": 12.5, "z": 3.1, "loc": 4,
                        "excerpt": "pets clause for " + q}],
              "strong": 1, "meaning": True, "ms": {"embed": 3, "search": 4}})
    elif op == "status":
        send({"encoder": "ready", "vectors": 42, "files": 10, "searchable": 9,
              "pending": 1, "unfinished": 0, "index": "fake"})
    elif op == "reload":
        send({"ok": True, "vectors": 42, "code_vectors": 0})
    else:
        send({"ok": False, "error": "unknown op"})
'''


@pytest.fixture()
def fake_exe(tmp_path):
    """A digup.exe stand-in: a python script the client spawns via sys.executable."""
    script = tmp_path / "fake_digup.py"
    script.write_text(FAKE_HELPER, encoding="utf-8")
    return str(script)


def real_client(exe, **kw):
    def popen(args, **pkw):
        return subprocess.Popen([sys.executable, exe] + args[1:], **pkw)
    return DigUpClient(exe, ["C:/Docs"], popen=popen, **kw)


# --------------------------------------------------------------- hit parsing
def test_hit_from_dict_full_and_sparse():
    h = dg.hit_from_dict(HIT_PDF)
    assert (h.path, h.kind, h.segment, h.segment_id) == (HIT_PDF["path"], "pdf", "page", 7)
    assert h.score == 12.5 and h.z == 3.1 and h.loc == 4.0 and h.size == 90210
    sparse = dg.hit_from_dict({"path": "C:/x.txt"})
    assert sparse.excerpt == "" and sparse.z is None and sparse.loc is None


# ---------------------------------------------------------------- discovery
def test_find_digup_configured_wins(tmp_path):
    exe = tmp_path / "digup.exe"
    exe.write_text("", encoding="utf-8")
    assert dg.find_digup(str(exe)) == str(exe)


def test_find_digup_install_folder(tmp_path, monkeypatch):
    helper = tmp_path / "Programs" / "DigUp" / "helper" / "digup.exe"
    helper.parent.mkdir(parents=True)
    helper.write_text("", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(dg.shutil, "which", lambda name=None: None)
    assert dg.find_digup("") == str(helper)


def test_own_settings_reads_digup_folders(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"folders": ["C:/Docs"], "skipped": ["C:/Docs/Media"],
                             "skipTypes": ["heic"], "codeFolders": ["C:/src"]}),
                 encoding="utf-8")
    own = dg.own_settings(p)
    assert own["folders"] == ["C:/Docs"] and own["skipped"] == ["C:/Docs/Media"]
    assert own["skip_types"] == ["heic"] and own["code_folders"] == ["C:/src"]
    assert dg.own_settings(tmp_path / "missing.json") == {}


def test_settings_sanitize_digup_fields():
    assert Settings(digup_folders="C:\\x").sanitized().digup_folders == []
    s = Settings(digup_folders=[" a ", ""], digup_path="  C:\\DigUp\\digup.exe ").sanitized()
    assert s.digup_folders == ["a"] and s.digup_path == r"C:\DigUp\digup.exe"


# ------------------------------------------------------------------- client
def test_client_search_status_reload(fake_exe):
    c = real_client(fake_exe)
    try:
        hits, meaning = c.search("pets clause", timeout=5)
        assert meaning and len(hits) == 1
        assert hits[0].path == "C:/Docs/lease.pdf" and hits[0].loc == 4.0
        assert "pets clause" in hits[0].excerpt          # event line without id was skipped, not fatal
        st = c.status(timeout=5)
        assert st["vectors"] == 42 and st["searchable"] == 9
        c.reload(timeout=5)
    finally:
        c.close()


def test_client_timeout_then_recovers(fake_exe):
    c = real_client(fake_exe)
    try:
        with pytest.raises(DigUpTimeout):
            c.search("slow query", timeout=0.25)
        time.sleep(1.3)                                   # let the fake finish; helper stays alive
        hits, _ = c.search("fast", timeout=5)
        assert hits and hits[0].kind == "pdf"
    finally:
        c.close()


def test_client_error_reply_and_missing_binary(fake_exe, tmp_path):
    c = real_client(fake_exe)
    try:
        with pytest.raises(DigUpError, match="index is locked"):
            c.search("boom", timeout=5)
    finally:
        c.close()
    with pytest.raises(dg.DigUpNotFound):
        DigUpClient(str(tmp_path / "nope.exe"), ["C:/Docs"])


# ------------------------------------------------------------------- plugin
class FakeClient:
    def __init__(self, hits=(), meaning=True, exc=None):
        self.hits, self.meaning, self.exc = list(hits), meaning, exc
        self.calls = []

    def search(self, q, limit=20, code=False, timeout=0.85):
        self.calls.append({"q": q, "code": code})
        if self.exc:
            raise self.exc
        return list(self.hits), self.meaning

    def reload(self):
        pass

    def close(self):
        pass


def plugin_with(client, **settings_kw):
    made = []
    def factory(exe, s):
        made.append(exe)
        return client
    p = DigUpPlugin(lambda: Settings(**settings_kw), client_factory=factory)
    p._exe = lambda configured="": "fake-digup.exe"      # pretend the helper is installed
    return p, made


def pdf_hit(**kw):
    base = dict(path="C:/Users/me/Documents/lease.pdf", kind="pdf", segment="page",
                segment_id=7, score=12.5, excerpt="Tenant may keep pets.", loc=4.0)
    base.update(kw)
    return DigUpHit(**base)


def test_no_prefix_no_spawn_no_results():
    client = FakeClient([pdf_hit()])
    p, made = plugin_with(client)
    assert p.search("lease", SearchContext()) == []
    assert p.search("invoice pdf last week", SearchContext(mode=Mode.FILES)) == []
    assert made == [] and client.calls == []            # startup/keystroke cost: zero


def test_dig_prefix_rows_open_the_file():
    client = FakeClient([pdf_hit(), dg.hit_from_dict(HIT_DOC), pdf_hit(path="C:/notes.txt", kind="doc",
                                     segment="chunk", loc=2.0, excerpt="pets   are\nallowed")])
    p, _ = plugin_with(client)
    rows = p.search("dig: clause about pets", SearchContext())
    assert len(rows) == 2                               # same-file second segment deduped
    r = rows[0]
    assert r.title == "lease.pdf" and r.kind is Kind.FILE and r.action is ActionType.OPEN_PATH
    assert r.target == "C:/Users/me/Documents/lease.pdf"
    assert "pets" in r.subtitle and r.badge == "DigUp · PDF"
    assert r.details["Location"] == "page 4" and r.details["Match"]
    assert rows[0].score > rows[1].score
    assert rows[1].details["Location"] == "part 2"
    assert client.calls == [{"q": "clause about pets", "code": False}]


def test_content_alias_and_code_passthrough():
    client = FakeClient([pdf_hit()])
    p, _ = plugin_with(client)
    assert p.search("content: lease", SearchContext())
    assert p.search("dig: code: retry a failed call", SearchContext())
    assert client.calls[0] == {"q": "lease", "code": False}
    assert client.calls[1] == {"q": "retry a failed call", "code": True}


def test_words_only_badge_when_encoder_down():
    p, _ = plugin_with(FakeClient([pdf_hit()], meaning=False))
    rows = p.search("dig: lease", SearchContext())
    assert "words only" in rows[0].badge


def test_info_rows_for_empty_off_warming_and_missing():
    p, _ = plugin_with(FakeClient([]))
    row = p.search("dig:", SearchContext())[0]
    assert row.kind is Kind.INFO and "Describe" in row.subtitle
    row = p.search("dig: nothing matches this", SearchContext())[0]
    assert row.kind is Kind.INFO and "No DigUp matches" in row.subtitle

    p_off, made = plugin_with(FakeClient([pdf_hit()]), digup_enabled=False)
    row = p_off.search("dig: lease", SearchContext())[0]
    assert row.kind is Kind.INFO and "off" in row.subtitle and made == []

    warming = plugin_with(FakeClient(exc=DigUpTimeout("t")))[0]
    row = warming.search("dig: lease", SearchContext())[0]
    assert "starting" in row.subtitle

    missing = DigUpPlugin(lambda: Settings(digup_path=""))
    missing._exe = lambda configured="": None
    row = missing.search("dig: lease", SearchContext())[0]
    assert row.kind is Kind.INFO and "isn't installed" in row.subtitle


def test_status_is_spawn_free():
    p, made = plugin_with(FakeClient([]))
    ok, msg = p.status()
    assert made == []                                   # checks files only; never starts the helper
    assert "DigUp" in msg


# -------------------------------------------------------------- bootstrap end
def test_bootstrap_registers_digup_and_answers(tmp_path):
    from pcassistant.bootstrap import build_services

    (tmp_path / "settings.json").write_text(json.dumps(
        {"digup_enabled": True, "digup_path": str(tmp_path / "absent" / "digup.exe")}),
        encoding="utf-8")
    services = build_services(directory=tmp_path)
    assert any(pl.name == "digup_search" for pl in services.router.plugins)
    rows = services.router.search("dig: the clause about pets", SearchContext())
    digup_rows = [r for r in rows if r.source_plugin == "digup_search"]
    assert len(digup_rows) == 1 and digup_rows[0].kind is Kind.INFO
    assert "isn't installed" in digup_rows[0].subtitle or "n't be found" in digup_rows[0].subtitle \
        or "DigUp" in digup_rows[0].title
