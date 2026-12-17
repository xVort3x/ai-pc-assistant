"""The launcher research doc: dated, linked rows with love/hate/action, and the X check."""
from __future__ import annotations

import re
from pathlib import Path

DOC = Path(__file__).resolve().parents[1] / "docs" / "research" / "launcher-research.md"


def _table_rows(text: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in text.splitlines():
        line = line.strip()
        if not (line.startswith("|") and line.endswith("|")):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) != 6:
            continue
        if cells[0].casefold() == "date" or set(cells[0]) <= set("-: "):
            continue
        rows.append(cells)
    return rows


def test_research_table_has_dated_linked_rows_with_actions():
    text = DOC.read_text(encoding="utf-8")
    rows = _table_rows(text)
    assert len(rows) >= 8, f"only {len(rows)} research rows"

    for date, source, link, love, hate, action in rows:
        assert re.search(r"\d{4}-\d{2}-\d{2}", date), f"undated row: {source}"
        assert re.search(r"https?://", link), f"unlinked row: {source}"
        assert source.strip(), date
        assert love.strip(), f"missing love: {source}"
        assert hate.strip(), f"missing hate: {source}"
        assert action.strip(), f"missing action: {source}"

    assert "xurl" in text, "the X availability check is not recorded"
    assert "2026-12-17" in text
