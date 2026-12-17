"""App search hides helper/system entries from fuzzy matching; exact names still launch."""
from __future__ import annotations

from pcassistant.bootstrap import build_services
from pcassistant.core.models import Kind, SearchContext
from pcassistant.plugins.app_index import AppEntry
from tests.helpers import FakeBackend

CTX = SearchContext()


def _entry(name: str, target: str, cls: str, confidence: float = 0.9,
           reason: str = "start-menu") -> AppEntry:
    return AppEntry(name, target, "Application",
                    {"Target": target, "Surface": "start_menu",
                     "class": cls, "class_source": "rule",
                     "class_confidence": confidence, "class_reason": reason})


def _services(tmp_path, entries):
    svc = build_services(directory=tmp_path, backend=FakeBackend(),
                         scanners=[lambda: list(entries)])
    svc.index.refresh()
    return svc


ENTRIES = [
    _entry("Slack", r"C:\Users\kiank\AppData\Local\Programs\Slack\slack.exe", "app"),
    _entry("slack-updater", r"C:\Users\kiank\AppData\Local\Programs\Slack\slack-updater.exe",
           "helper"),
    _entry("weird-tool", r"C:\Tools\weird-tool.exe", "app", 0.60, "unclassified-exe"),
    _entry("spoolsv", r"C:\Windows\System32\spoolsv.exe", "system"),
]


def test_helper_hidden_from_fuzzy_but_exact_name_finds(tmp_path):
    svc = _services(tmp_path, ENTRIES)
    fuzzy = [r.title for r in svc.router.search("slack", CTX) if r.kind is Kind.APP]
    assert "Slack" in fuzzy
    assert "slack-updater" not in fuzzy

    exact = [r.title for r in svc.router.search("slack-updater", CTX) if r.kind is Kind.APP]
    assert "slack-updater" in exact

    prefixed = [r.title for r in svc.router.search("open slack-updater", CTX)
                if r.kind is Kind.APP]
    assert "slack-updater" in prefixed


def test_unclassified_exe_still_found(tmp_path):
    svc = _services(tmp_path, ENTRIES)
    titles = [r.title for r in svc.router.search("weird", CTX) if r.kind is Kind.APP]
    assert "weird-tool" in titles


def test_system_entries_hidden_from_fuzzy(tmp_path):
    svc = _services(tmp_path, ENTRIES)
    fuzzy = [r.title for r in svc.router.search("spool", CTX) if r.kind is Kind.APP]
    assert "spoolsv" not in fuzzy
    exact = [r.title for r in svc.router.search("spoolsv", CTX) if r.kind is Kind.APP]
    assert "spoolsv" in exact
