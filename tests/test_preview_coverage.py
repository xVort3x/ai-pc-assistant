"""Phase 3: the wider preview coverage (.ics, .vcf, sqlite) and the 60% default."""
from __future__ import annotations

import sqlite3

from pcassistant.core.preview import build_preview, sqlite_html


def test_ics_preview_lists_events(tmp_path):
    path = tmp_path / "cal.ics"
    path.write_text("BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Standup\nDTSTART:20260101T090000\n"
                    "DTEND:20260101T093000\nLOCATION:Room 1\nEND:VEVENT\nEND:VCALENDAR\n",
                    encoding="utf-8")
    d = build_preview(str(path))
    assert d is not None and "Standup" in d.html and "Room 1" in d.html


def test_vcf_preview_shows_the_card(tmp_path):
    path = tmp_path / "who.vcf"
    path.write_text("BEGIN:VCARD\nFN:Ada Lovelace\nORG:Analytical\nEMAIL:ada@example.com\nEND:VCARD\n",
                    encoding="utf-8")
    d = build_preview(str(path))
    assert d is not None and "Ada Lovelace" in d.html and "ada@example.com" in d.html


def test_sqlite_preview_shows_tables_and_rows(tmp_path):
    path = tmp_path / "x.db"
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE people (name TEXT, age INT)")
    conn.execute("INSERT INTO people VALUES ('ada', 36)")
    conn.commit()
    conn.close()
    html = sqlite_html(str(path), 10_000)
    assert "people" in html and "ada" in html and "1 rows" in html
    d = build_preview(str(path))
    assert d is not None and d.kind == "text" and "people" in d.html


def test_sqlite_preview_is_empty_for_a_non_database(tmp_path):
    path = tmp_path / "not.db"
    path.write_text("just text", encoding="utf-8")
    assert sqlite_html(str(path), 1000) == ""


def test_quick_look_starts_at_sixty_percent():
    from pcassistant.ui.preview_panel import DEFAULT_ZOOM
    assert DEFAULT_ZOOM == 0.6


def test_heic_is_offered_as_an_image_with_a_fallback(tmp_path):
    path = tmp_path / "photo.heic"
    path.write_bytes(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 32)
    d = build_preview(str(path))
    assert d is not None and d.kind == "image"
