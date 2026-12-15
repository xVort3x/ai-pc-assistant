"""Code preview highlighting (the Raycast Quick Look behaviour ported over)."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcassistant.core.docpreview import (  # noqa: E402
    _code_html,
    _code_family,
    _highlight_code,
)


def test_code_html_wraps_source_in_the_code_pre():
    assert _code_html("x = 1", "py").startswith('<pre class="code">')
    assert _code_html("x = 1", "py").endswith("</pre>")


def test_python_keywords_get_the_keyword_token():
    html = _code_html("def greet(name):\n    return name\n", "py")
    assert '<span class="tok-k">def</span>' in html
    assert '<span class="tok-k">return</span>' in html


def test_python_comments_get_the_comment_token():
    html = _code_html("# heading\nvalue = 1\n", "py")
    assert '<span class="tok-c"># heading</span>' in html


def test_python_strings_and_numbers_get_their_token_kinds():
    html = _code_html('name = "hello world"\nlimit = 12\n', "py")
    assert '<span class="tok-s">' in html and "hello world" in html
    assert '<span class="tok-n">12</span>' in html


def test_json_keys_are_highlighted_as_keys():
    html = _code_html('{"name": "x", "count": 3}', "json")
    assert '<span class="tok-k">"name"</span>' in html
    assert '<span class="tok-k">"count"</span>' in html
    assert '<span class="tok-n">3</span>' in html


def test_html_is_escaped_before_tokenising():
    html = _code_html("<script>alert(1)</script>", "html")
    assert "&lt;" in html and "&gt;" in html
    assert "<script>" not in html


def test_plain_text_uses_identifier_tokens():
    html = _code_html("just some text\n", "txt")
    assert '<span class="tok-i">just</span>' in html


def test_the_language_family_is_resolved_per_extension():
    assert _code_family("py") == "python"
    assert _code_family("css") == "css"
    assert _code_family("zzz") == "generic"


def test_long_source_is_clipped_to_the_line_cap():
    src = "\n".join(f"line {i}" for i in range(5000))
    assert "…" in _code_html(src, "py")
