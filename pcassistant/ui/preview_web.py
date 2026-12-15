"""A real browser-class shell for document previews.

``docpreview`` turns local files into HTML fragments.  For years those fragments
were pushed through ``QTextBrowser`` (a subset-of-HTML engine with inline-only
styling).  They now render in Qt WebEngine — the same class of browser Raycast
uses for its previews — which gets us proper headings, tables, fonts and
page layout everywhere documents matter.

The content is **untrusted** (Office documents, e-mail, Markdown): JavaScript is
off, remote content is off, file access is off, and every page carries a
lockdown CSP.  A preview can show a document; it can never touch the network,
the clipboard or your disk.
"""
from __future__ import annotations

import html as _html

from . import theme

try:
    from PySide6.QtCore import Qt, Signal
    from PySide6.QtGui import QColor
    from PySide6.QtWebEngineCore import QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
    _OK = True
except Exception:                     # pragma: no cover - platform without WebEngine
    _OK = False

CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
       "media-src 'self' file:; font-src 'none'; frame-ancestors 'none'; base-uri 'none'")


def webengine_available() -> bool:
    return _OK


_DARK_CSS = (
    "body{margin:0;background:#111111;color:#e7eaf1;"
    "font-family:'Segoe UI','Inter','Calibri',system-ui,sans-serif;font-size:15px;"
    "line-height:150%;}"
    ".page{max-width:880px;margin:0 auto;padding:26px 34px 44px;}"
    "h1{font-size:25px;font-weight:700;color:#f2f2f2;margin:0 0 12px;}"
    "h1.title{text-align:center;}"
    "p{margin:0 0 9px;}"
    "h2{font-size:19px;font-weight:700;color:#d8d8d8;margin:20px 0 7px;}"
    "h3{font-size:16px;font-weight:700;color:#d8d8d8;margin:17px 0 5px;}"
    "h4{font-size:14px;font-weight:700;color:#d8d8d8;margin:14px 0 4px;}"
    "h5{font-size:13px;font-weight:700;color:#c6c6c6;margin:12px 0 3px;}"
    "p.subtitle{font-size:14px;color:#9a9a9a;text-align:center;margin-bottom:16px;}"
    "p.label{font-weight:700;color:#d8d8d8;margin:14px 0 4px;}"
    "p.quote{color:#9aa3b2;font-style:italic;margin-left:24px;}"
    "p.slide{font-size:11px;color:#7d7d7d;margin:18px 0 2px;}"
    "p.note{color:#9a9a9a;font-size:12px;}"
    "table{border-collapse:collapse;margin:6px 0 14px;font-size:14px;}"
    "td,th{border:1px solid #2a2a2a;padding:5px 8px;vertical-align:top;}"
    "th{background:#222222;font-weight:700;}"
    "table.kv th{width:30%;text-align:left;background:#1b1b1b;}"
    "table.files td:first-child{width:72%;}"
    "ul,ol{margin:0 0 9px;padding-left:24px;}"
    "li{margin-bottom:3px;}"
    "hr{border:none;border-top:1px solid #2a2a2a;margin:12px 0;}"
    "pre{font-family:'Cascadia Mono','Consolas',monospace;font-size:12px;"
    "background:#181818;border:1px solid #2a2a2a;border-radius:6px;"
    "padding:10px 12px;margin:6px 0 13px;white-space:pre-wrap;word-break:break-word;}"
    "pre.output{background:#0e1218;border-left:3px solid #3d434b;}"
    "code{font-family:'Cascadia Mono','Consolas',monospace;font-size:12.5px;"
    "background:#222222;border-radius:4px;padding:1px 4px;}"
    "a{color:#d8d8d8;text-decoration:none;}"
    "blockquote{margin:6px 0 12px 24px;padding-left:12px;border-left:3px solid #3d434b;"
    "color:#9aa3b2;font-style:italic;}"
    "::selection{background:#3d434b;}"
    ".tok-c{color:#7d8590;font-style:italic;}"
    ".tok-s{color:#ce9178;}"
    ".tok-k{color:#569cd6;font-weight:600;}"
    ".tok-n{color:#b5cea8;}"
    ".tok-f{color:#dcdcaa;}"
    "img{max-width:100%;height:auto;display:block;margin:10px auto;border-radius:4px;}"
)

# Office documents keep their authored colours (Word writes black runs), so the page
# under them is white paper; a dark page turned every black document invisible.
_LIGHT_CSS = (
    "body{margin:0;background:#ffffff;color:#1c1c1e;"
    "font-family:'Segoe UI','Inter','Calibri',system-ui,sans-serif;font-size:15px;"
    "line-height:150%;}"
    ".page{max-width:880px;margin:0 auto;padding:26px 34px 44px;}"
    "h1{font-size:25px;font-weight:700;color:#111111;margin:0 0 12px;}"
    "h1.title{text-align:center;}"
    "p{margin:0 0 9px;}"
    "h2{font-size:19px;font-weight:700;color:#1a1a1a;margin:20px 0 7px;}"
    "h3{font-size:16px;font-weight:700;color:#1a1a1a;margin:17px 0 5px;}"
    "h4{font-size:14px;font-weight:700;color:#1a1a1a;margin:14px 0 4px;}"
    "h5{font-size:13px;font-weight:700;color:#333333;margin:12px 0 3px;}"
    "p.subtitle{font-size:14px;color:#6b6b6b;text-align:center;margin-bottom:16px;}"
    "p.label{font-weight:700;color:#1a1a1a;margin:14px 0 4px;}"
    "p.quote{color:#555555;font-style:italic;margin-left:24px;}"
    "p.slide{font-size:11px;color:#8a8a8a;margin:18px 0 2px;}"
    "p.note{color:#6b6b6b;font-size:12px;}"
    "table{border-collapse:collapse;margin:6px 0 14px;font-size:14px;}"
    "td,th{border:1px solid #d9d9d9;padding:5px 8px;vertical-align:top;}"
    "th{background:#f2f2f2;font-weight:700;}"
    "table.kv th{width:30%;text-align:left;background:#f7f7f7;}"
    "table.files td:first-child{width:72%;}"
    "ul,ol{margin:0 0 9px;padding-left:24px;}"
    "li{margin-bottom:3px;}"
    "hr{border:none;border-top:1px solid #e2e2e2;margin:12px 0;}"
    "pre{font-family:'Cascadia Mono','Consolas',monospace;font-size:12px;"
    "background:#f6f6f6;border:1px solid #e0e0e0;border-radius:6px;"
    "padding:10px 12px;margin:6px 0 13px;white-space:pre-wrap;word-break:break-word;}"
    "pre.output{background:#fafafa;border-left:3px solid #c9ced6;}"
    "code{font-family:'Cascadia Mono','Consolas',monospace;font-size:12.5px;"
    "background:#f1f1f1;border-radius:4px;padding:1px 4px;}"
    "a{color:#0b57d0;text-decoration:none;}"
    "blockquote{margin:6px 0 12px 24px;padding-left:12px;border-left:3px solid #d0d0d0;"
    "color:#555555;font-style:italic;}"
    "::selection{background:#cfe3ff;}"
    ".tok-c{color:#6a737d;font-style:italic;}"
    ".tok-s{color:#a31515;}"
    ".tok-k{color:#0000ff;font-weight:600;}"
    ".tok-n{color:#098658;}"
    ".tok-f{color:#795e26;}"
    "img{max-width:100%;height:auto;display:block;margin:10px auto;}"
)


def document_css(paper: bool = False) -> str:
    """Document typography for the WebEngine page: dark by default, white paper for Office."""
    if paper:
        return _LIGHT_CSS
    css = _DARK_CSS
    for old, new in {
        "#111111": theme.BG, "#f2f2f2": theme.TEXT, "#e7eaf1": theme.TEXT,
        "#d8d8d8": theme.ACCENT, "#c6c6c6": theme.MUTED, "#9a9a9a": theme.MUTED,
        "#7d7d7d": theme.HEADER, "#2a2a2a": theme.BORDER, "#252525": theme.BORDER,
        "#222222": theme.SURFACE_2, "#1b1b1b": theme.PANEL_TOP, "#181818": theme.SURFACE,
        "#3d434b": theme.SELECT, "#9aa3b2": theme.ACCENT_2, "#7d8590": theme.HEADER,
    }.items():
        css = css.replace(old, new)
    return css


def paper_html(fragment: str, *, title: str = "", paper: bool = False) -> str:
    """Wrap a docpreview fragment in a locked-down full page."""
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<meta http-equiv='Content-Security-Policy' content=\"{CSP}\">"
        f"<title>{_html.escape(title or 'Preview')}</title>"
        f"<style>{document_css(paper)}</style></head>"
        f"<body><div class='page'>{fragment}</div></body></html>"
    )


if _OK:

    class PreviewWebView(QWebEngineView):
        """A document page with Ctrl+wheel zoom and no context menu."""

        zoom_requested = Signal(int)

        def __init__(self, parent=None):
            super().__init__(parent)
            s = self.page().settings()
            for attr, value in (
                ("JavascriptEnabled", False),
                ("LocalContentCanAccessRemoteUrls", False),
                ("LocalContentCanAccessFileUrls", False),
                ("XSSAuditingEnabled", True),
                ("LocalStorageEnabled", False),
                ("AutoLoadImages", True),
            ):
                try:
                    s.setAttribute(getattr(QWebEngineSettings.WebAttribute, attr), value)
                except AttributeError:
                    continue
            self.page().setBackgroundColor(QColor(theme.BG))
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        def wheelEvent(self, e):
            if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
                d = e.angleDelta().y() or e.angleDelta().x()
                if d:
                    self.zoom_requested.emit(1 if d > 0 else -1)
                e.accept()
                return
            super().wheelEvent(e)

        def set_document(self, fragment: str, *, title: str = "", paper: bool = False) -> None:
            from PySide6.QtCore import QUrl
            self.page().setBackgroundColor(QColor("#ffffff" if paper else theme.BG))
            self.setHtml(paper_html(fragment, title=title, paper=paper), QUrl("about:blank"))

else:
    class PreviewWebView:  # type: ignore[no-redef]
        """Placeholder when Qt WebEngine is unavailable; callers must gate on webengine_available()."""


def document_view(fragment: str, parent=None, *, paper: bool = False):
    """Build a PreviewWebView for an HTML fragment, or None when WebEngine is missing."""
    if not _OK:
        return None
    view = PreviewWebView(parent)
    view.set_document(fragment, paper=paper)
    return view
