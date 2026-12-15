"""Raycast's recent-files list: parsing and the name search over it. No real Raycast install."""
import json

import pytest

from pcassistant.core import raycast


@pytest.fixture(autouse=True)
def _live_search(monkeypatch):
    """conftest stubs raycast.search for the app tests; this file tests the real one."""
    monkeypatch.setattr(raycast, "search", raycast._real_search)


def _payload(entries):
    return json.dumps({"version": 1, "entries": entries})


def test_parse_payload_keeps_paths_kind_and_time():
    raw = _payload([
        {"path": r"C:\Users\k\Documents\budget.xlsx", "isDirectory": False, "modifiedAt": 1700000000,
         "lastusedAt": 1700000500, "contentType": {"field0": "org.openxmlformats.spreadsheet"}, "source": "file"},
        {"path": r"C:\Users\k\Projects", "isDirectory": True, "modifiedAt": 1690000000, "lastusedAt": 1690000000},
    ])
    hits = raycast.parse_payload(raw)
    assert [h.path for h in hits] == [r"C:\Users\k\Documents\budget.xlsx", r"C:\Users\k\Projects"]
    assert [h.is_dir for h in hits] == [False, True]
    assert hits[0].mtime == 1700000000.0 and hits[1].mtime == 1690000000.0


def test_parse_payload_survives_junk():
    assert raycast.parse_payload("") == []
    assert raycast.parse_payload("not json") == []
    assert raycast.parse_payload(json.dumps({"entries": "nope"})) == []
    assert raycast.parse_payload(_payload([{"path": ""}, "a string", {"path": r"C:\x.txt", "modifiedAt": "bad"}])), \
        "a timestamp that isn't a number must not drop the row"
    assert raycast.parse_payload(_payload([{"path": r"C:\x.txt", "modifiedAt": "bad"}]))[0].mtime == 0.0


def test_search_matches_every_word_newest_first(tmp_path):
    source = tmp_path / "recent-files.json"
    source.write_text(_payload([
        {"path": r"C:\a\invoice-2024.pdf", "modifiedAt": 100},
        {"path": r"C:\b\invoice-2026.pdf", "modifiedAt": 300},
        {"path": r"C:\c\budget.xlsx", "modifiedAt": 500},
    ]), encoding="utf-8")
    assert [h.path for h in raycast.search("invoice", path=source)] == [r"C:\b\invoice-2026.pdf",
                                                                       r"C:\a\invoice-2024.pdf"]
    assert [h.path for h in raycast.search("invoice pdf", path=source)] == [r"C:\b\invoice-2026.pdf",
                                                                           r"C:\a\invoice-2024.pdf"]
    assert raycast.search("nothing-like-this", path=source) == []


def test_search_is_empty_when_raycast_never_ran(tmp_path):
    assert raycast.search("invoice", path=tmp_path / "missing.json") == []
    assert raycast.search("", path=tmp_path / "missing.json") == []
