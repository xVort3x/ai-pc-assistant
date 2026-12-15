"""NL parsing, Everything client (fake es.exe), the backend fallback chain, MSIX icons."""
import os
import struct
import subprocess
import time
from datetime import date

import pytest

from pcassistant.core.everything import (EverythingClient, EverythingNotRunning, everything_args, find_es, parse_csv,
                                         everything_query_text, parse_ipc_reply, _filetime_to_epoch)
from pcassistant.core.models import ActionType, Kind, Mode, SearchContext
from pcassistant.core.msix import find_logo
from pcassistant.core.nl_query import FileQuery, parse_file_query
from pcassistant.core.settings import Settings
from pcassistant.plugins.file_search import FileSearchPlugin

TODAY = date(2026, 11, 5)          # a Thursday
P = lambda q: parse_file_query(q, TODAY)


# ---------------------------------------------------------------- NL parser
def test_headline_example():
    f = P("the invoice pdf I downloaded last week")
    assert (f.terms, f.exts, f.date_field, f.folder_hint) == (["invoice"], ["pdf"], "dc", "downloads")
    assert (f.date_from, f.date_to) == (date(2026, 10, 26), date(2026, 11, 1))       # previous Mon-Sun
    assert "26 Oct" in f.label and "PDF" in f.label and "Downloads" in f.label


@pytest.mark.parametrize("q,a,b", [("report from yesterday", date(2026, 11, 4), date(2026, 11, 4)),
                                   ("notes today", TODAY, TODAY),
                                   ("budget this week", date(2026, 11, 2), TODAY),
                                   ("budget this month", date(2026, 11, 1), TODAY),
                                   ("budget last month", date(2026, 10, 1), date(2026, 10, 31)),
                                   ("budget last year", date(2025, 1, 1), date(2025, 12, 31)),
                                   ("budget past 3 days", date(2026, 11, 2), TODAY),
                                   ("budget in march", date(2026, 3, 1), date(2026, 3, 31)),
                                   ("budget in december", date(2025, 12, 1), date(2025, 12, 31)),
                                   ("budget in 2024", date(2024, 1, 1), date(2024, 12, 31)),
                                   ("budget on 2026-10-30", date(2026, 10, 30), date(2026, 10, 30)),
                                   ("budget since 2026-10-30", date(2026, 10, 30), TODAY),
                                   ("budget 2 days ago", date(2026, 11, 3), date(2026, 11, 3)),
                                   ("budget on monday", date(2026, 11, 2), date(2026, 11, 2))])
def test_date_phrases(q, a, b):
    f = P(q)
    assert (f.date_from, f.date_to) == (a, b), q
    assert f.terms == ["budget"] or q.startswith(("report", "notes"))


@pytest.mark.parametrize("q,exts", [("slides about physics", ["pptx", "ppt"]), ("excel budget", ["xlsx", "xls", "csv"]),
                                    ("word docs essay", ["docx", "doc"]), ("lecture video", ["mp4", "mkv", "mov", "avi", "webm", "wmv"]),
                                    ("holiday photos", ["jpg", "jpeg", "png", "gif", "webp", "heic", "bmp", "tiff", "svg"])])
def test_type_words(q, exts):
    assert P(q).exts == exts


def test_other_filters():
    f = P("videos larger than 500 mb")
    assert f.min_size == 500 * 1024 ** 2 and f.exts
    assert P("files smaller than 2 kb").max_size == 2048
    assert P("latest screenshot").recent_first
    assert P("folders in documents").folders_only and P("folders in documents").folder_hint == "documents"
    assert P("dir: projects").folders_only and P("dir: projects").terms == ["projects"]
    q = P('"tax return" 2025 pdf')
    assert "tax return" in q.terms and q.exts == ["pdf"]


def test_plain_and_glob_queries_are_not_mangled():
    assert not P("budget").structured and P("budget").terms == ["budget"]
    g = P("*.pdf")
    assert g.exts == ["pdf"] and g.terms == []
    assert P("report*.docx").terms == ["report*.docx"]
    assert P("report.docx").terms == ["report.docx"] and P("report.docx").exts == []      # one word = plain name search
    assert P("doc").exts == [] and P("pdf").terms == ["pdf"] and not P("music").structured
    assert P("report docx").exts == ["docx", "doc"]


def test_bad_date_does_not_crash():
    assert P("budget on 2026-13-45").date_from is None


# ---------------------------------------------------------------- Everything args / csv
def args(q, root=None, **k):
    return everything_args(P(q), root, 50, "OUT.csv", **k)


def test_everything_args_for_headline_query():
    a = args("the invoice pdf I downloaded last week", r"C:\Users\kiank\Downloads")
    assert a[:2] == ["-n", "50"] and "-export-csv" in a and a[a.index("-export-csv") + 1] == "OUT.csv"
    assert "-sort" in a and a[a.index("-sort") + 1] == "date-modified-descending"
    assert r"C:\Users\kiank\Downloads" + "\\" in a                      # path restriction token
    assert "ext:pdf" in a and "invoice" in a
    assert "dc:>=2026-10-26" in a and "dc:<2026-11-02" in a             # inclusive of Sun 1 Nov via half-open range
    assert not any(x.startswith("dm:") for x in a)


def test_everything_args_either_date_and_multi_ext_and_size():
    a = args("excel budget past 3 days larger than 1 mb")
    assert "ext:xlsx;xls;csv" in a and "size:>=1048576" in a
    either = [x for x in a if x.startswith("<dm:")][0]
    assert "dc:>=2026-11-02" in either and "|" in either


def test_everything_args_sanitise_terms():
    a = everything_args(FileQuery(terms=['-rf', 'say "hi"', "two words"]), None, 5, "o")
    assert "rf" in a and "say hi" not in a and '"two words"' in a and "-rf" not in a


def test_parse_csv_variants():
    two = parse_csv('Name,Path\r\nsetup.exe,C:\\dl\r\n"a, b.pdf",C:\\x\r\n')
    assert len(two) == 2 and two[0].startswith("C:\\dl") and two[0].endswith("setup.exe") and two[1].endswith("a, b.pdf")
    out = parse_csv('Filename,Path\nreport.pdf,/tmp/x\n')
    assert out[0].endswith("report.pdf") and len(out) == 1               # header dropped
    assert parse_csv("C:\\a\\b.txt\n") == ["C:\\a\\b.txt"]
    assert parse_csv("") == []


# ---------------------------------------------------------------- Everything IPC
def _ipc_packet(items, flags=0x53, sort=1):
    """Build an EVERYTHING_IPC_LIST2 reply, the way Everything sends it over WM_COPYDATA."""
    body = b""
    offsets = []
    base = 20 + 8 * len(items)
    for name, path, size, filetime, item_flags in items:
        offsets.append(base + len(body))
        n, p = name.encode("utf-16-le"), path.encode("utf-16-le")
        body += struct.pack("<I", len(name)) + n + b"\0\0"
        body += struct.pack("<I", len(path)) + p + b"\0\0"
        body += struct.pack("<QQ", size, filetime)
    head = struct.pack("<IIIII", len(items), len(items), 0, flags, sort)
    table = b"".join(struct.pack("<II", f, off) for (_, _, _, _, f), off in zip(items, offsets))
    return head + table + body


def test_everything_ipc_reply_is_parsed():
    ft = int((time.time() + 11_644_473_600) * 10_000_000)
    data = _ipc_packet([("report.pdf", r"C:\Users\k\Documents", 2048, ft, 0),
                        ("Projects", r"C:\Users\k", 0, 0, 1)])
    hits = parse_ipc_reply(data)
    assert [(os.path.basename(h.path), h.is_dir, h.size) for h in hits] == [("report.pdf", False, 2048),
                                                                             ("Projects", True, 0)]
    assert abs(hits[0].mtime - time.time()) < 5
    assert _filetime_to_epoch(0) == 0 and _filetime_to_epoch(0xFFFFFFFFFFFFFFFF) == 0
    assert parse_ipc_reply(b"") == [] and parse_ipc_reply(b"\0" * 20) == []


def test_everything_query_text_mirrors_the_nl_filters():
    q = everything_query_text(P("the invoice pdf I downloaded last week"), r"C:\Users\k\Downloads")
    assert q.startswith(r"C:\Users\k\Downloads" + "\\")
    assert "ext:pdf" in q and "invoice" in q
    assert "dc:>=2026-10-26" in q and "dc:<2026-11-02" in q
    q2 = everything_query_text(FileQuery(terms=['-rf', 'say "hi"', "two words"], folders_only=True),
                               r"C:\Program Files")
    assert 'folder:' in q2 and '"C:\\Program Files\\"' in q2
    # the leading dash is stripped and the inner quotes are closed, never doubled up
    assert "-rf" not in q2 and '"two words"' in q2 and '"say hi"' in q2
    assert '"say "hi""' not in q2 and q2.count('"') % 2 == 0


def fake_es(paths, code=0, fail_sort=False):
    calls = []
    def run(argv, **kw):
        calls.append(argv)
        if code:
            return subprocess.CompletedProcess(argv, code)
        if fail_sort and "-sort" in argv:
            return subprocess.CompletedProcess(argv, 1)
        out = argv[argv.index("-export-csv") + 1]
        with open(out, "w", encoding="utf-8-sig") as f:
            f.write("Name,Path\n" + "\n".join(f"{os.path.basename(p)},{os.path.dirname(p)}" for p in paths))
        return subprocess.CompletedProcess(argv, 0)
    run.calls = calls
    return run


def test_client_returns_only_existing_files(tmp_path):
    a = tmp_path / "a.pdf"; a.write_text("x")
    c = EverythingClient("es.exe", run=fake_es([str(a), str(tmp_path / "ghost.pdf")]))
    assert [h.path for h in c.search(P("a pdf"), None)] == [str(a)]


def test_client_not_running_and_sort_retry(tmp_path):
    with pytest.raises(EverythingNotRunning):
        EverythingClient("es.exe", run=fake_es([], code=8)).search(P("a"), None)
    a = tmp_path / "a.pdf"; a.write_text("x")
    run = fake_es([str(a)], fail_sort=True)
    hits = EverythingClient("es.exe", run=run).search(P("a pdf last week"), None)
    assert len(hits) == 1 and len(run.calls) == 2 and "-sort" not in run.calls[1]     # retried without -sort


def test_find_es_prefers_configured(tmp_path, monkeypatch):
    f = tmp_path / "es.exe"; f.write_text("x")
    assert find_es(str(f)) == str(f)
    monkeypatch.setattr("shutil.which", lambda n: None)
    assert find_es(str(tmp_path / "nope.exe")) != str(tmp_path / "nope.exe")      # a bad configured path is never returned


# ---------------------------------------------------------------- plugin: backends, modes, fallback
class StubClient:
    es_path = "es.exe"
    def __init__(self, hits=None, exc=None): self.hits, self.exc, self.seen = hits or [], exc, []
    def search(self, fq, root, limit=150):
        self.seen.append((fq, root))
        if self.exc: raise self.exc
        return self.hits
    def ping(self): return ""


class NoOwnIndex:
    """The own store, switched off: these tests are about the live backend chain."""
    def ensure(self, root, ttl=0.0): return 0
    def search(self, *a, **k): return []
    def count(self): return 0
    def absorb(self, hits): pass
    def note_open(self, path): pass
    def forget_scans(self): pass


def plugin(tmp_path, client=None, enabled=True, raycast_hits=None, windows_hits=None, own=None):
    known = {k: str(tmp_path / k.capitalize()) for k in ("downloads", "documents", "desktop", "pictures", "music", "videos")}
    p = FileSearchPlugin(lambda: Settings(everything_enabled=enabled), known, today=lambda: TODAY,
                         client_factory=lambda es, inst: client, ipc_factory=None,
                         raycast_search=lambda text, limit=8: list(raycast_hits or []),
                         windows_search=lambda text, limit=8: list(windows_hits or []),
                         own_index=own or NoOwnIndex())
    if client is not None:
        import pcassistant.plugins.file_search as fs
        fs.find_es = lambda path="": "es.exe"
    return p, known


def test_nl_query_in_apps_mode_uses_everything_and_hinted_folder(tmp_path):
    from pcassistant.core.everything import Hit
    f = tmp_path / "Downloads"; f.mkdir(); inv = f / "invoice.pdf"; inv.write_text("x")
    client = StubClient([Hit(str(inv), False, 1, time.time())])
    p, known = plugin(tmp_path, client)
    out = p.search("the invoice pdf I downloaded last week", SearchContext(Mode.APPS))
    assert [r.title for r in out] == ["invoice.pdf"] and out[0].section.startswith("Files · invoice")
    assert client.seen[0][1] == known["downloads"] and out[0].score < 20 and out[0].action is ActionType.OPEN_PATH


def test_apps_mode_asks_the_file_backend_too(tmp_path):
    """The main search finds files and folders, not just apps."""
    from pcassistant.core.everything import Hit
    client = StubClient([Hit(r"C:\Users\k\Documents\invoice.pdf", False, 10, time.time()),
                         Hit(r"C:\Users\k\Documents\Projects", True, 0, time.time())])
    p, _ = plugin(tmp_path, client)
    out = p.search("invoice", SearchContext(Mode.APPS))
    assert [r.title for r in out] == ["invoice.pdf", "Projects"]
    assert [r.kind for r in out] == [Kind.FILE, Kind.FOLDER]
    assert all(r.score < 30 for r in out)             # files stay below the apps


def test_the_main_search_does_not_walk_the_disk_for_every_word(tmp_path):
    """A plain word must not trigger the slow folder walker."""
    p, _ = plugin(tmp_path, StubClient())
    for q in ("chrome", "downloads", "pdf", "visual studio code", "3-2", "how tall is ronaldo"):
        assert p.search(q, SearchContext(Mode.APPS)) == [], q


def test_folders_say_what_they_are_and_files_where_they_are(tmp_path):
    """The reference's rows: a folder names its kind, a file names its folder."""
    from pcassistant.core.everything import Hit
    client = StubClient([Hit(r"C:\docs\invoice.pdf", False, 10, time.time()),
                         Hit(r"C:\docs\Projects", True, 0, time.time()),
                         Hit("C:\\", True, 0, time.time())])
    p, _ = plugin(tmp_path, client)
    rows = {r.title: r for r in p.search("invoice", SearchContext(Mode.APPS))}
    assert rows["invoice.pdf"].subtitle == r"C:\docs"
    assert rows["Projects"].subtitle == "File Folder"
    assert rows["C:"].subtitle == "Local Disk"


def test_the_type_filter_narrows_the_search_to_one_file_type(tmp_path):
    from pcassistant.core.everything import Hit
    client = StubClient([Hit(r"C:\docs\invoice.pdf", False, 10, time.time()),
                         Hit(r"C:\docs\photo.png", False, 10, time.time()),
                         Hit(r"C:\docs\Projects", True, 0, time.time())])
    p, _ = plugin(tmp_path, client)
    pdfs = p.search("invoice", SearchContext(Mode.APPS, exts=("pdf",)))
    assert [r.title for r in pdfs] == ["invoice.pdf"]
    folders = p.search("invoice", SearchContext(Mode.APPS, only_folders=True))
    assert [r.title for r in folders] == ["Projects"]
    files = p.search("invoice", SearchContext(Mode.APPS, only_files=True))
    assert sorted(r.title for r in files) == ["invoice.pdf", "photo.png"]


def test_everything_failure_falls_back_to_raycast(tmp_path):
    from pcassistant.core.raycast import Hit as RayHit
    rows = [RayHit(r"C:\Users\k\Documents\invoice march.pdf", False, 0, time.time())]
    p, _ = plugin(tmp_path, StubClient(exc=EverythingNotRunning("down")), raycast_hits=rows)
    out = p.search("invoice", SearchContext(Mode.APPS))
    assert [r.title for r in out] == ["invoice march.pdf"]


def test_disabled_everything_uses_windows_search(tmp_path):
    from pcassistant.core.winsearch import Hit as WinHit
    rows = [WinHit("x.txt", str(tmp_path / "x.txt"), 12, time.time(), "Document")]
    p, _ = plugin(tmp_path, None, enabled=False, windows_hits=rows)
    assert [r.title for r in p.search("x", SearchContext(Mode.FILES, str(tmp_path)))] == ["x.txt"]
    ok, msg = p.status()
    assert not ok and "off" in msg


def test_junk_paths_are_filtered(tmp_path):
    from pcassistant.core.everything import Hit
    c = StubClient([Hit(r"C:\Users\k\AppData\Local\Temp\a.pdf", False, 1, 1.0), Hit(r"C:\Users\k\Documents\b.pdf", False, 1, 2.0)])
    p, _ = plugin(tmp_path, c)
    assert [r.title for r in p.search("pdf report this year", SearchContext(Mode.APPS))] == ["b.pdf"]


class StubIPC:
    label = "Everything"
    def __init__(self, hits=None, exc=None, alive=True):
        self.hits, self.exc, self.alive, self.seen = hits or [], exc, alive, []
    def available(self): return self.alive
    def search(self, fq, root, limit=150):
        self.seen.append((fq, root))
        if self.exc: raise self.exc
        return self.hits
    def ping(self): return "" if self.alive else "Everything isn't running"


def test_ipc_is_preferred_over_es_and_the_index(tmp_path):
    from pcassistant.core.everything import Hit
    root = tmp_path / "Downloads"; root.mkdir()
    ipc = StubIPC([Hit(str(root / "invoice.pdf"), False, 1, time.time())])
    es = StubClient(exc=AssertionError("es.exe must not be used when IPC works"))
    known = {"downloads": str(root)}
    p = FileSearchPlugin(lambda: Settings(everything_enabled=True), known, today=lambda: TODAY,
                         client_factory=lambda *a: es, ipc_factory=lambda **k: ipc)
    out = p.search("invoice pdf downloaded last week", SearchContext(Mode.APPS))
    assert [r.title for r in out] == ["invoice.pdf"]
    assert ipc.seen and not es.seen


def test_ipc_failure_falls_through_to_es(tmp_path, monkeypatch):
    from pcassistant.core.everything import Hit
    monkeypatch.setattr("pcassistant.plugins.file_search.find_es", lambda path="": "es.exe")
    root = tmp_path / "Downloads"; root.mkdir()
    (root / "fallback.pdf").write_text("x")
    ipc = StubIPC(exc=EverythingNotRunning("down"))
    es = StubClient([Hit(str(root / "fallback.pdf"), False, 1, time.time())])
    p = FileSearchPlugin(lambda: Settings(everything_enabled=True), {"downloads": str(root)},
                         today=lambda: TODAY, client_factory=lambda *a: es, ipc_factory=lambda **k: ipc)
    out = p.search("fallback pdf downloaded last week", SearchContext(Mode.APPS))
    assert [r.title for r in out] == ["fallback.pdf"]       # es.exe answered after IPC failed
    assert ipc.seen and es.seen


# ---------------------------------------------------------------- MSIX icons
def make_pkg(tmp_path, files, manifest):
    d = tmp_path / "Claude_1.0_x64__abc"; (d / "Assets").mkdir(parents=True)
    (d / "AppxManifest.xml").write_text(manifest)
    for f in files:
        (d / "Assets" / f).write_bytes(b"png")
    return str(d)


MANIFEST = '''<?xml version="1.0"?><Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
 xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"><Applications>
 <Application Id="Claude"><uap:VisualElements Square44x44Logo="Assets\\Square44x44Logo.png" BackgroundColor="#D97757"/></Application>
 <Application Id="Other"><uap:VisualElements Square44x44Logo="Assets\\Other.png" BackgroundColor="transparent"/></Application>
 </Applications></Package>'''


def test_msix_picks_unplated_target_size_and_background(tmp_path):
    d = make_pkg(tmp_path, ["Square44x44Logo.scale-200.png", "Square44x44Logo.targetsize-48.png",
                            "Square44x44Logo.targetsize-48_altform-unplated.png"], MANIFEST)
    logo = find_logo(d, "Claude_abc!Claude")
    assert logo.path.endswith("targetsize-48_altform-unplated.png") and logo.background == "#D97757"


def test_msix_scale_fallback_other_app_and_failures(tmp_path):
    d = make_pkg(tmp_path, ["Square44x44Logo.scale-200.png", "Other.scale-100.png"], MANIFEST)
    assert find_logo(d, "x!Claude").path.endswith("scale-200.png")
    other = find_logo(d, "x!Other"); assert other.path.endswith("Other.scale-100.png") and other.background is None
    assert find_logo(d, "x!Missing") is None
    assert find_logo(str(tmp_path / "nowhere"), "x!y") is None
    (tmp_path / "bad").mkdir(); (tmp_path / "bad" / "AppxManifest.xml").write_text("<oops")
    assert find_logo(str(tmp_path / "bad")) is None

# ---------------------------------------------------------------- the own index fusion
def test_the_own_index_answers_before_a_live_backend_is_asked(tmp_path):
    """Everything for speed, Windows Search for accuracy, Raycast for breadth — one store."""
    from pcassistant.core.everything import Hit
    from pcassistant.core.ownindex import OwnIndex
    folder = tmp_path / "Documents"; folder.mkdir()
    target = folder / "invoice_march.pdf"; target.write_text("x")
    own = OwnIndex(tmp_path / "own.db"); own.ensure(str(folder))
    client = StubClient([Hit(r"C:\elsewhere\other.pdf", False, 1, time.time())])
    p, _ = plugin(tmp_path, client, own=own)
    out = p.search("invoice", SearchContext(Mode.FILES, directory=str(folder)))
    assert [r.title for r in out] == ["invoice_march.pdf"]
    assert client.seen == [], "the store answered, so no live backend was touched"


def test_a_live_backend_answer_is_folded_into_the_own_index(tmp_path):
    from pcassistant.core.everything import Hit
    from pcassistant.core.ownindex import OwnIndex
    folder = tmp_path / "Documents"; folder.mkdir()
    target = folder / "quarterly_review.pptx"; target.write_text("x")
    own = OwnIndex(tmp_path / "own.db")
    client = StubClient([Hit(str(target), False, 5, time.time())])
    p, _ = plugin(tmp_path, client, own=own)
    assert [r.title for r in p.search("quarterly", SearchContext(Mode.FILES, directory=str(folder)))] == ["quarterly_review.pptx"]
    assert own.count() == 1, "their breadth became ours"
    client.hits = []
    assert [r.title for r in p.search("quarterly review pptx",
                                      SearchContext(Mode.FILES, directory=str(folder)))] == ["quarterly_review.pptx"]


def test_opening_a_row_lifts_it_and_the_status_reports_the_store(tmp_path):
    from pcassistant.core.ownindex import OwnIndex
    folder = tmp_path / "Documents"; folder.mkdir()
    (folder / "budget_draft.xlsx").write_text("x")
    (folder / "budget_final.xlsx").write_text("x")
    own = OwnIndex(tmp_path / "own.db"); own.ensure(str(folder))
    p, _ = plugin(tmp_path, StubClient(), own=own)
    for _ in range(5):
        p.note_open(str(folder / "budget_draft.xlsx"))
    assert p.search("budget", SearchContext(Mode.FILES, directory=str(folder)))[0].title == "budget_draft.xlsx"
    assert "Own index: 2 files." in p.status()[1]
