"""The WebEngine document shell: the fragments are wrapped in a locked-down page."""
import pytest

from pcassistant.ui import theme
from pcassistant.ui.preview_web import CSP, document_css, paper_html, webengine_available


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


def test_paper_html_wraps_fragment_with_locked_down_csp():
    out = paper_html("<p>hello</p>", title="doc")
    assert "default-src 'none'" in out
    assert "img-src data:" in out             # pictures are inlined as data: URIs, never loaded remote
    assert "script-src" not in out              # no JS allowance anywhere in the policy
    assert "<p>hello</p>" in out
    assert "<title>doc</title>" in out


def test_paper_html_escapes_the_title():
    out = paper_html("<p>x</p>", title="<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in out
    assert "&lt;script&gt;" in out


def test_paper_html_has_no_remote_references_or_scripts():
    out = paper_html("<p>x</p>")
    assert "<script" not in out
    assert "http://" not in out and "https://" not in out


def test_document_css_uses_the_active_theme():
    css = document_css()
    assert f"background:{theme.BG}" in css  # themed document background
    assert theme.ACCENT in css              # themed headings
    assert "#a8c0ee" not in css and "#1a5fb4" not in css  # no periwinkle/blue tint
    assert "Cascadia Mono" in css           # monospace for code


def test_office_paper_is_white_with_dark_text():
    css = document_css(paper=True)
    assert "#ffffff" in css and "color:#1c1c1e" in css   # black Word runs stay readable
    assert "color:#111111" in css
    assert "background:#111111" not in css               # no dark page under a document
    page = paper_html("<p>x</p>", paper=True)
    assert "#ffffff" in page and "default-src 'none'" in page
    assert "#ffffff" not in paper_html("<p>x</p>")       # normal previews stay dark


@pytest.mark.skipif(not webengine_available(), reason="Qt WebEngine is not available")
def test_webengine_offscreen_loads_a_locked_down_document(qapp):
    from PySide6.QtCore import QTimer
    from PySide6.QtWebEngineWidgets import QWebEngineView

    view = QWebEngineView()
    loaded = []
    view.loadFinished.connect(loaded.append)
    view.setHtml(paper_html("<h1>locked</h1>", title="t"))
    QTimer.singleShot(2500, qapp.quit)
    qapp.exec()
    assert loaded == [True]
