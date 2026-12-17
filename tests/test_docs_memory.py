"""Docs memory: the index is complete, QA logs stay out of the repo root, README has the command."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "docs" / "INDEX.md"
BACKTICK = re.compile(r"`([^`]+)`")
LOG_PATTERNS = (".pytest_*.txt", "pytest_ui.log", "out*.txt", "suite_after_report.txt")
TEST_COMMAND = r".venv\Scripts\python.exe -m pytest tests"


def _entries() -> list[str]:
    return BACKTICK.findall(INDEX.read_text(encoding="utf-8"))


def _is_pattern(entry: str) -> bool:
    return any(ch in entry for ch in "*?[")


def test_every_indexed_doc_exists():
    for entry in _entries():
        if _is_pattern(entry):
            assert list(ROOT.glob(entry)), f"index pattern matches nothing: {entry}"
        else:
            assert (ROOT / entry).exists(), f"index points at a missing path: {entry}"


def test_every_docs_markdown_is_indexed():
    entries = _entries()
    literals = {e for e in entries if not _is_pattern(e)}
    patterns = [e for e in entries if _is_pattern(e)]
    for path in (ROOT / "docs").rglob("*.md"):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith("docs/qa/archive/") or rel == "docs/INDEX.md":
            continue
        assert rel in literals or any(path.match(p) for p in patterns), f"unindexed doc: {rel}"


def test_no_pytest_logs_in_repo_root():
    for pattern in LOG_PATTERNS:
        leftovers = sorted(p.name for p in ROOT.glob(pattern) if p.is_file())
        assert not leftovers, f"{pattern} still in the repo root: {leftovers}"


def test_readme_has_test_command():
    assert TEST_COMMAND in (ROOT / "README.md").read_text(encoding="utf-8")
