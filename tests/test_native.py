"""The Rust core must produce byte-identical HTML to the regex reference it replaces."""
from __future__ import annotations

from pathlib import Path

import pytest

from pcassistant.core import docpreview, native

pytestmark = pytest.mark.skipif(not native.available(), reason="the Rust core is not built")

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = [ROOT / "pcassistant" / "ui" / "main_window.py",
           ROOT / "pcassistant" / "core" / "docpreview.py",
           ROOT / "pyproject.toml",
           ROOT / "README.md"]


def _python_only(text: str, ext: str) -> str:
    """The reference implementation, forced by hiding the native path."""
    real = native.highlight_code
    native.highlight_code = lambda *a, **k: None
    try:
        return docpreview._highlight_code(text, ext)
    finally:
        native.highlight_code = real


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.name)
def test_rust_matches_the_python_reference(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    ext = path.suffix.lstrip(".")
    assert docpreview._highlight_code(text, ext) == _python_only(text, ext)


@pytest.mark.parametrize("text,ext", [
    ('a = "unterminated\nb', "py"),
    ("x = '''unterminated triple", "py"),
    ("/* open comment", "css"),
    ("<!-- open html comment", "html"),
    ("1abc 12.5.3 _9", "txt"),
    ("", "py"),
    ("héllo wörld # ünïcode", "py"),
])
def test_rust_matches_on_the_awkward_edges(text, ext):
    assert docpreview._highlight_code(text, ext) == _python_only(text, ext)
