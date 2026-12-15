"""The Windows Search query builder and row parser. Nothing here touches a real index."""
import base64
import re

from pcassistant.core import winsearch as ws


def test_sql_for_matches_each_word_and_the_phrase():
    sql = ws.sql_for("annual invoice", 5)
    assert sql.startswith("SELECT TOP 5 ")
    assert "System.ItemNameDisplay LIKE '%annual%'" in sql
    assert "System.ItemNameDisplay LIKE '%invoice%'" in sql
    assert "FREETEXT(System.Search.Contents, '\"annual invoice\"')" in sql
    assert "$Recycle.Bin" in sql                       # recycle-bin noise never reaches the card
    assert sql.endswith("ORDER BY System.DateModified DESC")


def test_sql_for_escapes_single_quotes():
    sql = ws.sql_for("o'brien", 3)
    assert "%o''brien%" in sql and "o'brien'" not in sql


def test_sql_for_bounds_limit_and_words():
    assert "SELECT TOP 50 " in ws.sql_for("a", 9999)       # capped
    assert "SELECT TOP 1 " in ws.sql_for("a", 0)           # floored
    sql = ws.sql_for("one two three four five six", 4)
    assert "%four%" in sql and "%five%" not in sql         # four words is the ceiling


def test_sql_for_empty_text_selects_nothing():
    assert "WHERE 0=1" in ws.sql_for("   ", 5)


def test_ps_script_carries_the_sql_as_base64():
    sql = ws.sql_for("o'brien")
    script = ws.ps_script(sql)
    encoded = re.search(r"FromBase64String\('([^']+)'\)", script).group(1)
    assert base64.b64decode(encoded).decode("utf-8") == sql


def test_parse_rows_array():
    payload = ('[{"n":"a.txt","p":"C:\\\\x\\\\a.txt","s":"120","m":"2026-12-06T13:21:09.0000000",'
               '"t":"Text Document"},{"n":"b.md","p":"C:\\\\x\\\\b.md"}]')
    hits = ws.parse_rows(payload)
    assert [h.name for h in hits] == ["a.txt", "b.md"]
    assert hits[0].path == r"C:\x\a.txt"
    assert hits[0].size == 120 and hits[0].kind == "Text Document"
    assert hits[0].modified > 0 and hits[1].modified == 0.0


def test_parse_rows_single_object_and_rubbish():
    assert [h.name for h in ws.parse_rows('{"n":"one.txt","p":"C:\\\\one.txt"}')] == ["one.txt"]
    assert ws.parse_rows("") == [] and ws.parse_rows("null") == [] and ws.parse_rows("<html>") == []
    assert ws.parse_rows('[{"n":"","p":""}]') == []       # a row with no path is not a hit


def test_name_falls_back_to_the_file_name():
    assert ws.parse_rows('[{"p":"C:\\\\x\\\\only.md"}]')[0].name == "only.md"


def test_parse_sc_state():
    assert ws.parse_sc_state("STATE              : 4  RUNNING") == "RUNNING"
    assert ws.parse_sc_state("STATE : 1  STOPPED\n") == "STOPPED"
    assert ws.parse_sc_state("The specified service does not exist") == ""


def test_blank_search_never_starts_powershell(monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("subprocess must not run for an empty query")
    monkeypatch.setattr(ws.subprocess, "run", boom)
    assert ws.search("   ") == []
