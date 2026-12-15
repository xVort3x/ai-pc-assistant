"""Quick Look: a standalone, scrollable preview window for images, PDFs, text and folders.

It opens centred above the launcher and floats on top of it, movable by the title band, like the
Quick Look window itself. It deliberately does not take keyboard focus, so ↑/↓ keep moving the
selection while the preview follows it. Space/Esc still close it from the launcher.

The window has a fixed, generous size and its body fills the remaining space: text and folder
listings use a real QTextBrowser, images and PDFs live inside a QScrollArea with both scrollbars,
so the content can always be read or panned instead of being clipped to a teaser.
"""
from __future__ import annotations

import os

from PySide6.QtCore import (QEasingCurve, QEvent, QPoint, QRect, QSize, Qt, QTimer, QVariantAnimation,
                            Signal)
from PySide6.QtGui import (QFontDatabase, QGuiApplication, QImage, QImageReader, QPixmap)
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QTextBrowser,
                               QVBoxLayout, QWidget)

from ..core.models import Kind, Result
from ..core.preview import PreviewData, build_preview
from . import icons, theme
from .glass import RADIUS
from .panel_anim import fade_in, slide_in
from .placement import preview_position
from .preview_web import PreviewWebView, webengine_available
from .media_player import MediaPlayerView, format_time, multimedia_available
from .smooth import SmoothScroller
from .widgets import app_icon_pixmap, panel_paint

MAX_IMG = QSize(1800, 1800)
# A Quick Look window has to hold a real page, not a teaser: the old 460 x 340 showed
# about a paragraph of a Word document before the scrollbar took over.
_W, _H = 900, 640
PAD = 18
BODY_W = _W - PAD * 2
# Documents are set larger than they read on paper, so they open zoomed out: at 60% a page
# fits the window instead of running off the right edge.
DEFAULT_ZOOM = 0.6
FULL_MAX_LINES, FULL_MAX_CHARS, FULL_MAX_ENTRIES = 12_000, 400_000, 800
FULL_READ_LIMIT = 600_000

# Office/ODF/RTF/EPUB carry their own black run colours, so they render on white paper.
_PAPER_EXTS = frozenset({
    "docx", "docm", "dotx", "dotm", "xlsx", "xlsm", "xltx", "pptx", "pptm", "potx",
    "odt", "ods", "odp", "rtf", "epub",
})

# Code and data stay monospaced; prose, Markdown and Office extracts read like a document.
_MONO_EXTS = frozenset({
    "txt", "log", "csv", "tsv", "json", "jsonl", "xml", "yml", "yaml", "toml", "ini", "cfg", "conf",
    "py", "pyw", "js", "jsx", "ts", "tsx", "html", "htm", "css", "scss", "java", "kt", "c", "h", "cpp",
    "hpp", "cs", "go", "rs", "rb", "php", "sql", "sh", "bat", "cmd", "ps1", "lua", "swift", "tex",
    "srt", "vtt", "env", "gitignore",
})
_MARKDOWN_EXTS = frozenset({"md", "markdown"})

_SCROLL_QSS = (
    "QScrollBar:horizontal{height:8px;background:transparent;margin:2px 4px;}"
    "QScrollBar::handle:horizontal{background:rgba(255,255,255,0.16);border-radius:3px;min-width:30px;}"
    "QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal{width:0;}"
    "QScrollBar::add-page:horizontal,QScrollBar::sub-page:horizontal{background:transparent;}"
)


def _document_css(zoom: float, paper: bool = False) -> str:
    """Paper-like typography for document previews; sizes scale with the preview zoom.

    Office documents keep their authored run colours (Word writes black), so their page is
    white paper; everything else uses the launcher's dark page.
    """
    def px(n: float) -> int:
        return max(1, int(round(n * zoom)))

    if paper:
        return (
            f"p{{margin-top:0;margin-bottom:{px(9)}px;line-height:150%;}}"
            f"h1{{font-size:{px(25)}px;font-weight:700;color:#111111;"
            f"margin-top:0;margin-bottom:{px(12)}px;}}"
            f"h1.title{{text-align:center;}}"
            f"h2{{font-size:{px(18)}px;font-weight:700;color:#1a1a1a;"
            f"margin-top:{px(16)}px;margin-bottom:{px(6)}px;}}"
            f"h3{{font-size:{px(16)}px;font-weight:700;color:#1a1a1a;"
            f"margin-top:{px(13)}px;margin-bottom:{px(4)}px;}}"
            f"h4{{font-size:{px(14)}px;font-weight:700;color:#1a1a1a;"
            f"margin-top:{px(11)}px;margin-bottom:{px(3)}px;}}"
            f"h5{{font-size:{px(13)}px;font-weight:700;color:#333333;"
            f"margin-top:{px(9)}px;margin-bottom:{px(3)}px;}}"
            f"p.subtitle{{font-size:{px(14)}px;color:#6b6b6b;text-align:center;"
            f"margin-bottom:{px(15)}px;}}"
            f"p.label{{font-weight:700;color:#1a1a1a;"
            f"margin-top:{px(14)}px;margin-bottom:{px(4)}px;}}"
            f"p.quote{{color:#555555;font-style:italic;margin-left:{px(24)}px;}}"
            f"p.bullet{{margin-bottom:{px(3)}px;}}"
            f"p.slide{{font-size:{px(11)}px;color:#8a8a8a;"
            f"margin-top:{px(16)}px;margin-bottom:{px(2)}px;}}"
            f"p.note{{color:#6b6b6b;font-size:{px(12)}px;}}"
            f"table{{border-collapse:collapse;margin-top:{px(6)}px;margin-bottom:{px(12)}px;}}"
            f"td,th{{border:1px solid #d9d9d9;padding:{px(5)}px {px(7)}px;vertical-align:top;}}"
            f"th{{background-color:#f2f2f2;font-weight:700;}}"
            f"table.kv th{{width:30%;text-align:left;background-color:#f7f7f7;}}"
            f"table.files td:first-child{{width:72%;}}"
            f"ul,ol{{margin-top:0;margin-bottom:{px(8)}px;}}"
            f"li{{margin-bottom:{px(3)}px;}}"
            f"hr{{border:none;border-top:1px solid #e2e2e2;margin:{px(10)}px 0;}}"
            f"pre{{font-family:'Cascadia Mono','Consolas',monospace;font-size:{px(12)}px;"
            f"background-color:#f6f6f6;border:1px solid #e0e0e0;padding:{px(10)}px;"
            f"margin-top:{px(6)}px;margin-bottom:{px(12)}px;}}"
            f"pre.code{{line-height:135%;}}"
            f"pre.hex,pre.strings{{font-size:{px(11)}px;}}"
            f"pre.output{{background-color:#fafafa;border-left:{px(3)}px solid #c9ced6;}}"
            f"code{{font-family:'Cascadia Mono','Consolas',monospace;font-size:{px(12)}px;"
            f"background-color:#f1f1f1;}}"
            f"a{{color:#0b57d0;}}"
            f"blockquote{{margin-left:{px(24)}px;color:#555555;font-style:italic;}}"
            f".tok-c{{color:#6a737d;font-style:italic;}}"
            f".tok-s{{color:#a31515;}}"
            f".tok-k{{color:#0000ff;font-weight:600;}}"
            f".tok-n{{color:#098658;}}"
            f".tok-f{{color:#795e26;}}"
        )

    return theme.css(
        f"p{{margin-top:0;margin-bottom:{px(9)}px;line-height:150%;}}"
        f"h1{{font-size:{px(25)}px;font-weight:700;color:#f2f2f2;"
        f"margin-top:0;margin-bottom:{px(12)}px;}}"
        f"h1.title{{text-align:center;}}"
        f"h2{{font-size:{px(18)}px;font-weight:700;color:#d8d8d8;"
        f"margin-top:{px(16)}px;margin-bottom:{px(6)}px;}}"
        f"h3{{font-size:{px(16)}px;font-weight:700;color:#d8d8d8;"
        f"margin-top:{px(13)}px;margin-bottom:{px(4)}px;}}"
        f"h4{{font-size:{px(14)}px;font-weight:700;color:#d8d8d8;"
        f"margin-top:{px(11)}px;margin-bottom:{px(3)}px;}}"
        f"h5{{font-size:{px(13)}px;font-weight:700;color:#c6c6c6;"
        f"margin-top:{px(9)}px;margin-bottom:{px(3)}px;}}"
        f"p.subtitle{{font-size:{px(14)}px;color:#9a9a9a;text-align:center;"
        f"margin-bottom:{px(15)}px;}}"
        f"p.label{{font-weight:700;color:#d8d8d8;"
        f"margin-top:{px(14)}px;margin-bottom:{px(4)}px;}}"
        f"p.quote{{color:#9a9a9a;font-style:italic;margin-left:{px(24)}px;}}"
        f"p.bullet{{margin-bottom:{px(3)}px;}}"
        f"p.slide{{font-size:{px(11)}px;color:#7d7d7d;"
        f"margin-top:{px(16)}px;margin-bottom:{px(2)}px;}}"
        f"p.note{{color:#7d7d7d;font-size:{px(12)}px;}}"
        f"table{{border-collapse:collapse;margin-top:{px(6)}px;margin-bottom:{px(12)}px;}}"
        f"td,th{{border:1px solid #2a2a2a;padding:{px(5)}px {px(7)}px;vertical-align:top;}}"
        f"th{{background-color:#252525;font-weight:700;}}"
        f"table.kv th{{width:30%;text-align:left;background-color:#1d1d1d;}}"
        f"table.files td:first-child{{width:72%;}}"
        f"ul,ol{{margin-top:0;margin-bottom:{px(8)}px;}}"
        f"li{{margin-bottom:{px(3)}px;}}"
        f"hr{{border:none;border-top:1px solid #2a2a2a;margin:{px(10)}px 0;}}"
        f"pre{{font-family:'Cascadia Mono','Consolas',monospace;font-size:{px(12)}px;"
        f"background-color:#1d1d1d;border:1px solid #2a2a2a;padding:{px(10)}px;"
        f"margin-top:{px(6)}px;margin-bottom:{px(12)}px;}}"
        f"pre.code{{line-height:135%;}}"
        f"pre.hex,pre.strings{{font-size:{px(11)}px;}}"
        f"pre.output{{background-color:#1a1a1a;border-left:{px(3)}px solid #3d434b;}}"
        f"code{{font-family:'Cascadia Mono','Consolas',monospace;font-size:{px(12)}px;"
        f"background-color:#252525;}}"
        f"a{{color:#d8d8d8;}}"
        f"blockquote{{margin-left:{px(24)}px;color:#9a9a9a;font-style:italic;}}"
        f".tok-c{{color:#7d8590;font-style:italic;}}"
        f".tok-s{{color:#ce9178;}}"
        f".tok-k{{color:#569cd6;font-weight:600;}}"
        f".tok-n{{color:#b5cea8;}}"
        f".tok-f{{color:#dcdcaa;}}"
    )


def _pdf_pages(path: str, width: int, max_pages: int = 8) -> tuple[QImage | None, int]:
    """The first pages, stacked into one tall image, and how many pages were left out.

    A preview that shows one page of a ten-page PDF dead-ends the reader; stacking keeps the
    existing pan/zoom canvas and makes the whole document scrollable. Rendering stops at
    `max_pages` so a 400-page manual cannot freeze the launcher.
    """
    try:
        from PySide6.QtPdf import QPdfDocument
    except Exception:
        return None, 0
    doc = QPdfDocument(None)
    try:
        if doc.load(path) != QPdfDocument.Error.None_ or doc.pageCount() < 1:
            return None, 0
        count = min(doc.pageCount(), max_pages)
        images = []
        for i in range(count):
            size = doc.pagePointSize(i)
            if size.width() <= 0:
                continue
            h = int(width * size.height() / size.width())
            img = doc.render(i, QSize(width, min(h, 2600)))
            if img is not None and not img.isNull():
                images.append(img)
        if not images:
            return None, 0
        gap = 12
        height = sum(i.height() for i in images) + gap * (len(images) - 1)
        canvas = QImage(width, height, QImage.Format.Format_ARGB32)
        canvas.fill(0)
        from PySide6.QtGui import QPainter
        p = QPainter(canvas)
        y = 0
        for img in images:
            p.drawImage(0, y, img)
            y += img.height() + gap
        p.end()
        return canvas, max(0, doc.pageCount() - len(images))
    except Exception:
        return None, 0
    finally:
        doc.close()


class _SmoothTextBrowser(QTextBrowser):
    """Text preview with the launcher's eased wheel scrolling and Ctrl+wheel zoom."""

    zoom_requested = Signal(int)

    def __init__(self):
        super().__init__()
        self.scroller = SmoothScroller(self.verticalScrollBar())

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            d = e.angleDelta().y() or e.angleDelta().x()
            if d:
                self.zoom_requested.emit(1 if d > 0 else -1)
            e.accept(); return
        self.scroller.wheel(e)


class _PanScrollArea(QScrollArea):
    """Image/PDF canvas you can grab and drag, with Ctrl+wheel zoom."""

    zoom_requested = Signal(int)

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(False)
        self._drag: QPoint | None = None
        self.viewport().installEventFilter(self)
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)

    def watch(self, widget: QWidget) -> None:
        widget.installEventFilter(self)
        widget.setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            d = e.angleDelta().y() or e.angleDelta().x()
            if d:
                self.zoom_requested.emit(1 if d > 0 else -1)
            e.accept(); return
        super().wheelEvent(e)

    def eventFilter(self, obj, ev):
        kind = ev.type()
        if kind == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
            self._drag = ev.globalPosition().toPoint()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            return True
        if kind == QEvent.Type.MouseMove and self._drag is not None:
            now = ev.globalPosition().toPoint()
            delta = now - self._drag
            self._drag = now
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            return True
        if kind == QEvent.Type.MouseButtonRelease and self._drag is not None:
            self._drag = None
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            return True
        return super().eventFilter(obj, ev)


class PreviewPanel(QWidget):
    WIDTH, HEIGHT = _W, _H

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.setStyleSheet(theme.QSS)
        self.backdrop, self.mode = None, "solid"
        self.kind = ""                                   # what is currently shown (for tests)
        self.on_open = None                              # set by LauncherWindow: respects trust policy
        self.on_close = None
        self.on_copy_path = None                         # set by LauncherWindow: copies the row's path
        self._data: PreviewData | None = None
        self._result: Result | None = None
        self._path = ""
        self._zoom = DEFAULT_ZOOM
        self._image: QImage | None = None
        self._light = False                              # Office documents use the paper theme
        self._paper = False                              # white page (Office), not the dark page
        self.animate = True                              # off in synchronous tests / reduced motion
        self._mv_press: tuple | None = None             # (global press pos, window pos) while dragging
        self._zoom_anim = QVariantAnimation(self)
        self._zoom_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._zoom_anim.setDuration(130)
        self._zoom_anim.valueChanged.connect(self._apply_zoom)

        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(PAD, 16, PAD, 12)
        self._lay.setSpacing(10)
        self._build()
        self._apply_theme()

    # ------------------------------------------------------------------ chrome
    def paintEvent(self, _e):
        # The window chrome always keeps the dark launcher look; only the document page
        # itself switches to paper (`_light`), so previews stay part of the same design.
        panel_paint(self, None, "solid", RADIUS)

    def _apply_theme(self):
        """Keep the window chrome dark; the page inside is styled by the body builders."""
        self.setStyleSheet(theme.QSS)
        color = theme.MUTED
        for button, glyph in ((self.close_btn, "close"), (self.open_btn, "open"),
                              (self.copy_path_btn, "copy"),
                              (self.zoom_out, "zoom_out"), (self.zoom_in, "zoom_in")):
            button.setIcon(icons.glyph(glyph, 16, color))
        self.title.setStyleSheet(f"font-size:15px;font-weight:700;color:{theme.TEXT};")
        self.update()

    @staticmethod
    def _btn(glyph: str, tooltip: str, text: str = "") -> QPushButton:
        b = QPushButton(text)
        b.setObjectName("footerbtn")
        b.setIcon(icons.glyph(glyph, 16, theme.MUTED))
        b.setIconSize(QSize(16, 16))
        b.setToolTip(tooltip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return b

    def _build(self):
        self.head = QWidget(); hl = QHBoxLayout(self.head); hl.setContentsMargins(2, 0, 0, 0); hl.setSpacing(10)
        self.icon = QLabel(); self.icon.setFixedSize(34, 34)
        col = QVBoxLayout(); col.setSpacing(1)
        self.title = QLabel(""); self.title.setStyleSheet("font-size:15px;font-weight:700;")
        self.meta = QLabel(""); self.meta.setObjectName("muted")
        col.addWidget(self.title); col.addWidget(self.meta)
        self.close_btn = self._btn("close", "Close preview")
        self.close_btn.setObjectName("winbtn")
        self.close_btn.setFixedSize(28, 28)
        self.close_btn.clicked.connect(self._close_clicked)
        hl.addWidget(self.icon); hl.addLayout(col, 1)
        hl.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignTop)
        self._lay.addWidget(self.head)

        self.body_box = QWidget(); self.body_lay = QVBoxLayout(self.body_box)
        self.body_lay.setContentsMargins(0, 0, 0, 0); self.body_lay.setSpacing(0)
        self._lay.addWidget(self.body_box, 1)             # fills all space between header and footer

        bar = QWidget(); bl = QHBoxLayout(bar); bl.setContentsMargins(2, 0, 0, 0); bl.setSpacing(6)
        self.open_btn = QPushButton(" Open"); self.open_btn.setObjectName("secondary")
        self.open_btn.setIcon(icons.glyph("open", 15, theme.MUTED)); self.open_btn.setIconSize(QSize(15, 15))
        self.open_btn.setFixedHeight(30)
        self.open_btn.setCursor(Qt.CursorShape.PointingHandCursor); self.open_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.open_btn.clicked.connect(self._open_clicked)
        self.copy_path_btn = QPushButton("Copy path"); self.copy_path_btn.setObjectName("secondary")
        self.copy_path_btn.setIcon(icons.glyph("copy", 15, theme.MUTED)); self.copy_path_btn.setIconSize(QSize(15, 15))
        self.copy_path_btn.setFixedHeight(30)
        self.copy_path_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_path_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.copy_path_btn.setToolTip("Copy the file's full path to the clipboard")
        self.copy_path_btn.clicked.connect(self._copy_path_clicked)
        self.zoom_out = self._btn("zoom_out", "Zoom out")
        self.zoom_in = self._btn("zoom_in", "Zoom in")
        for b in (self.zoom_out, self.zoom_in):
            b.setObjectName("iconbtn")
            b.setFixedSize(26, 26)
        self.zoom_out.clicked.connect(lambda: self._set_zoom(self._zoom - 0.15))
        self.zoom_in.clicked.connect(lambda: self._set_zoom(self._zoom + 0.15))
        self.zoom_lab = QLabel(f"{int(DEFAULT_ZOOM * 100)}%"); self.zoom_lab.setObjectName("muted"); self.zoom_lab.setFixedWidth(38)
        self.zoom_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll_hint = QLabel("Esc closes   ·   ↑ ↓ browses")
        self.scroll_hint.setObjectName("muted")
        self.scroll_hint.setStyleSheet(f"color:{theme.HEADER};font-size:11px;")
        bl.addWidget(self.open_btn); bl.addWidget(self.copy_path_btn); bl.addSpacing(6)
        bl.addWidget(self.zoom_out); bl.addWidget(self.zoom_lab); bl.addWidget(self.zoom_in)
        bl.addStretch(); bl.addWidget(self.scroll_hint)
        self._lay.addWidget(bar)

    def _close_clicked(self):
        if callable(self.on_close):
            self.on_close()
        else:
            self.hide()

    def _open_clicked(self):
        if callable(self.on_open):
            self.on_open()

    def _copy_path_clicked(self):
        if callable(self.on_copy_path):
            self.on_copy_path()

    # ------------------------------------------------------------------ content
    @staticmethod
    def previewable(r: Result | None) -> bool:
        return r is not None and r.kind in (Kind.FILE, Kind.FOLDER)

    def fill(self, r: Result) -> bool:
        """Build the preview for a result. False if there is nothing to show (moved/deleted)."""
        if (self.isVisible() and r.target == self._path and self.kind in ("video", "audio")
                and self._media_view() is not None):
            return True                                  # the same clip again (the list re-selected it): keep playing
        data = build_preview(r.target, max_lines=FULL_MAX_LINES, max_chars=FULL_MAX_CHARS,
                             max_entries=FULL_MAX_ENTRIES, read_limit=FULL_READ_LIMIT)
        if data is None:
            self.kind = ""
            return False
        self._zoom_anim.stop()
        self.kind, self._data, self._result, self._path, self._zoom = data.kind, data, r, r.target, DEFAULT_ZOOM
        self._image = None
        self._light = True                               # every preview uses the light paper look
        self._paper = os.path.splitext(r.target)[1][1:].lower() in _PAPER_EXTS
        self._resize_for(data.kind)                      # a player needs more room than a text preview
        self._apply_theme()
        self.icon.setPixmap(app_icon_pixmap(r, 42))
        self.title.setText(data.title)
        self.meta.setText("  ·  ".join(data.meta))
        self.zoom_lab.setText("100%")
        zoomable = data.kind in ("image", "pdf", "text", "folder", "font")
        for wd in (self.zoom_out, self.zoom_in, self.zoom_lab):
            wd.setVisible(zoomable)
        self.scroll_hint.setVisible(True)
        if data.kind in ("video", "audio"):
            hint = "Ctrl+Space plays / pauses   ·   Ctrl+← → seeks   ·   Esc closes"
        elif data.kind in ("image", "pdf"):
            hint = "Drag or scroll to pan   ·   Ctrl+wheel zooms   ·   Space / Esc closes"
        else:
            hint = "Scroll to read   ·   Ctrl+wheel zooms   ·   Space / Esc closes"
        self.scroll_hint.setText(hint)
        self._render_body(fade=self.isVisible())
        return True

    def _set_zoom(self, value: float, animate: bool = True):
        target = max(0.6, min(2.5, value))
        # Smooth zoom is only cheap for raster canvases; text re-lays out the document, so it snaps.
        smooth = animate and self.animate and self.kind in ("image", "pdf", "")
        if not smooth:
            self._zoom_anim.stop()
            self._apply_zoom(target)
            return
        self._zoom_anim.stop()
        self._zoom_anim.setStartValue(self._zoom)
        self._zoom_anim.setEndValue(target)
        self._zoom_anim.start()

    def _apply_zoom(self, value: float):
        self._zoom = max(0.6, min(2.5, float(value)))
        self.zoom_lab.setText(f"{int(round(self._zoom * 100))}%")
        web = self._body_web()
        if web is not None:
            web.setZoomFactor(self._zoom)          # the browser re-lays out itself: no rebuild, no flash
            return
        self._render_body(keep_scroll=True)

    def _body_web(self):
        for i in range(self.body_lay.count()):
            widget = self.body_lay.itemAt(i).widget()
            if isinstance(widget, PreviewWebView):
                return widget
        return None

    def _web_document(self, html: str):
        view = PreviewWebView()
        view.zoom_requested.connect(lambda d: self._set_zoom(self._zoom + 0.1 * d))
        view.setZoomFactor(self._zoom)
        bg = "#ffffff" if self._paper else "#161616"
        view.setStyleSheet(
            f"QWebEngineView{{background:{bg};border:1px solid rgba(0,0,0,0.12);border-radius:12px;}}")
        view.set_document(html, title=(self._data.title if self._data else ""), paper=self._paper)
        return view

    def _current_view(self):
        for i in range(self.body_lay.count()):
            widget = self.body_lay.itemAt(i).widget()
            if isinstance(widget, (QTextBrowser, QScrollArea, PreviewWebView)):
                return widget
        return None

    @staticmethod
    def _scroll_bars(view):
        if view is None:
            return None
        try:
            return view.verticalScrollBar(), view.horizontalScrollBar()
        except AttributeError:
            return None

    def _scroll_fractions(self) -> tuple[float, float]:
        bars = self._scroll_bars(self._current_view())
        if bars is None:
            return (0.0, 0.0)
        vbar, hbar = bars
        return (vbar.value() / vbar.maximum() if vbar.maximum() else 0.0,
                hbar.value() / hbar.maximum() if hbar.maximum() else 0.0)

    def _restore_scroll(self, vfrac: float, hfrac: float) -> None:
        bars = self._scroll_bars(self._current_view())
        if bars is None:
            return
        vbar, hbar = bars
        vbar.setValue(int(round(vfrac * vbar.maximum())))
        hbar.setValue(int(round(hfrac * hbar.maximum())))

    def _clear_body(self):
        while self.body_lay.count():
            it = self.body_lay.takeAt(0)
            if it.widget():
                wd = it.widget()
                stop = getattr(wd, "shutdown", None)
                if callable(stop):
                    stop()                               # a player must stop (and let go of its file) first
                wd.hide(); wd.setParent(None); wd.deleteLater()

    def _render_body(self, *, fade: bool = False, keep_scroll: bool = False):
        vfrac, hfrac = self._scroll_fractions() if keep_scroll else (0.0, 0.0)
        self._clear_body()
        d = self._data
        if d is None:
            return
        body = self._make_body(d)
        if body is not None:
            self.body_lay.addWidget(body)
            if keep_scroll:
                if isinstance(body, QScrollArea):
                    self._restore_scroll(vfrac, hfrac)
                else:
                    QTimer.singleShot(0, lambda: self._restore_scroll(vfrac, hfrac))
        if fade:
            fade_in(self.body_box, self.animate, 110, start=0.45)
        self.update()

    def _make_body(self, d: PreviewData) -> QWidget | None:
        if d.kind == "image":
            if self._image is None:
                rd = QImageReader(self._path); rd.setAutoTransform(True)
                native = rd.size()
                if native.isValid():
                    rd.setScaledSize(native.scaled(MAX_IMG, Qt.AspectRatioMode.KeepAspectRatio))
                self._image = rd.read()
                if native.isValid() and self._image is not None and not self._image.isNull() \
                        and not any(" × " in m for m in d.meta):
                    d.meta.append(f"{native.width()} × {native.height()}")
                    self.meta.setText("  ·  ".join(d.meta))
            if self._image is None or self._image.isNull():
                return self._note("This image needs a Qt image plug-in that isn't installed. "
                                  "Press Enter to open it.")
            pm = QPixmap.fromImage(self._image)
            target_w = max(80, int(BODY_W * self._zoom))
            pm = pm.scaledToWidth(target_w, Qt.TransformationMode.SmoothTransformation)
            return self._pixmap_area(pm)
        if d.kind == "pdf":
            img, left = _pdf_pages(self._path, int(BODY_W * 2 * self._zoom))
            if img is None or img.isNull():
                return self._note("PDF preview isn't available. Press Enter to open it.")
            pm = QPixmap.fromImage(img); pm.setDevicePixelRatio(2.0)
            if left:
                self.scroll_hint.setText(f"{left} more page{'s' if left != 1 else ''}  ·  Enter opens the file")
            return self._pixmap_area(pm)
        if d.kind == "text":
            if d.html:
                return self._document_body(d.html)
            ext = os.path.splitext(self._path)[1][1:].lower()
            markdown = ext in _MARKDOWN_EXTS
            mono = ext in _MONO_EXTS
            return self._text_body(d.text, mono=mono, wrap=markdown or not mono, markdown=markdown)
        if d.kind == "folder":
            if d.html:
                return self._document_body(d.html)
            lines = [name + ("/" if is_dir else "") for name, is_dir in d.entries]
            if d.more:
                lines.append(f"… + {d.more} more")
            if not lines:
                lines.append("This folder is empty.")
            return self._text_body("\n".join(lines), mono=False, wrap=True)
        if d.kind == "font":
            return self._font_body(d)
        if d.kind in ("video", "audio"):
            return self._media_body(d)
        return self._note("No preview for this file type. Press Enter to open it.")

    def _text_body(self, text: str, *, mono: bool, wrap: bool, markdown: bool = False) -> QTextBrowser:
        view = _SmoothTextBrowser()
        view.zoom_requested.connect(lambda d: self._set_zoom(self._zoom + 0.1 * d))
        view.setFrameShape(QFrame.Shape.NoFrame)
        view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        view.setOpenExternalLinks(False)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        view.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth if wrap
                             else QTextBrowser.LineWrapMode.NoWrap)
        px = max(9, int(round((13 if mono else 14) * self._zoom)))
        family = "Cascadia Mono, Consolas, monospace" if mono else "Segoe UI, sans-serif"
        bg, fg = ("#161616", "#f2f2f2") if self._light else ("rgba(0,0,0,0.22)", "#e6e8ef")
        border = "1px solid rgba(0,0,0,0.12)" if self._light else "none"
        handle = "rgba(0,0,0,0.18)" if self._light else "rgba(255,255,255,0.16)"
        scroll_qss = (
            "QScrollBar:vertical{width:8px;background:transparent;margin:4px 2px;}"
            f"QScrollBar::handle:vertical{{background:{handle};border-radius:3px;min-height:30px;}}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
            "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}"
            "QScrollBar:horizontal{height:8px;background:transparent;margin:2px 4px;}"
            f"QScrollBar::handle:horizontal{{background:{handle};border-radius:3px;min-width:30px;}}"
            "QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal{width:0;}"
            "QScrollBar::add-page:horizontal,QScrollBar::sub-page:horizontal{background:transparent;}"
        )
        view.setStyleSheet(
            f"QTextBrowser{{background:{bg};border:{border};border-radius:12px;"
            f"color:{fg};font-family:{family};font-size:{px}px;}}"
            + scroll_qss)
        view.document().setDocumentMargin(16)
        if markdown:
            view.setMarkdown(text)
        else:
            view.setPlainText(text)
        view.verticalScrollBar().setValue(0)
        return view

    def _document_body(self, html: str):
        """A document on a light paper page, rendered in a real browser engine when it can."""
        if webengine_available():
            return self._web_document(html)
        return self._document_view(html)          # fallback: no WebEngine (offscreen builds, old Qt)

    def _media_body(self, d: PreviewData) -> QWidget:
        """A real player (Qt Multimedia) for video and audio.  A web page cannot do this here: the preview
        page is locked down (no file access), so the player is a native widget."""
        if not multimedia_available():
            return self._document_body(d.html) if d.html else self._note("Press Enter to open this file.")
        view = MediaPlayerView(self._path, video=(d.kind == "video"))
        view.duration_known.connect(self._media_duration)
        return view

    def _font_body(self, d: PreviewData) -> QTextBrowser:
        """Show the actual typeface for a font file, falling back to a generic sample."""
        family = ""
        try:
            font_id = QFontDatabase.addApplicationFont(self._path)
            families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
            family = families[0] if families else ""
        except Exception:
            family = ""
        family = family.replace("'", "").replace('"', "").replace(",", "")
        return self._document_view(d.html, font_family=family)

    def _document_view(self, html: str, *, font_family: str = "") -> QTextBrowser:
        view = _SmoothTextBrowser()
        view.zoom_requested.connect(lambda d: self._set_zoom(self._zoom + 0.1 * d))
        view.setFrameShape(QFrame.Shape.NoFrame)
        view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        view.setOpenExternalLinks(False)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        view.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        px = max(10, int(round(15 * self._zoom)))
        family = f"'{font_family}', " if font_family else ""
        bg, fg = ("#ffffff", "#1c1c1e") if self._paper else ("#161616", "#f2f2f2")
        view.setStyleSheet(
            f"QTextBrowser{{background:{bg};border:1px solid rgba(0,0,0,0.12);border-radius:12px;"
            f"color:{fg};font-family:{family}'Segoe UI','Calibri',sans-serif;font-size:{px}px;}}"
            "QScrollBar:vertical{width:8px;background:transparent;margin:4px 2px;}"
            "QScrollBar::handle:vertical{background:rgba(0,0,0,0.18);border-radius:3px;min-height:30px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
            "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}"
            "QScrollBar:horizontal{height:8px;background:transparent;margin:2px 4px;}"
            "QScrollBar::handle:horizontal{background:rgba(0,0,0,0.18);border-radius:3px;min-width:30px;}"
            "QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal{width:0;}"
            "QScrollBar::add-page:horizontal,QScrollBar::sub-page:horizontal{background:transparent;}")
        view.document().setDocumentMargin(34)
        view.document().setDefaultStyleSheet(_document_css(self._zoom, paper=self._paper))
        view.setHtml(html)
        view.verticalScrollBar().setValue(0)
        return view

    def _pixmap_area(self, pm: QPixmap) -> QScrollArea:
        area = _PanScrollArea()
        area.zoom_requested.connect(lambda d: self._set_zoom(self._zoom + 0.1 * d))
        area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        if self._light:
            area.setStyleSheet(
                "QScrollArea{background:#f3f3ef;border:1px solid rgba(0,0,0,0.10);border-radius:12px;}"
                "QScrollArea>QWidget>QWidget{background:transparent;}"
                "QScrollBar:vertical{width:8px;background:transparent;margin:4px 2px;}"
                "QScrollBar::handle:vertical{background:rgba(0,0,0,0.18);border-radius:3px;min-height:30px;}"
                "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
                "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}"
                "QScrollBar:horizontal{height:8px;background:transparent;margin:2px 4px;}"
                "QScrollBar::handle:horizontal{background:rgba(0,0,0,0.18);border-radius:3px;min-width:30px;}"
                "QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal{width:0;}"
                "QScrollBar::add-page:horizontal,QScrollBar::sub-page:horizontal{background:transparent;}")
        else:
            area.setStyleSheet(
                "QScrollArea{background:rgba(0,0,0,0.22);border:none;border-radius:12px;}"
                "QScrollArea>QWidget>QWidget{background:transparent;}"
                "QScrollBar:vertical{width:8px;background:transparent;margin:4px 2px;}"
                "QScrollBar::handle:vertical{background:rgba(255,255,255,0.16);border-radius:3px;min-height:30px;}"
                "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
                "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}"
                + _SCROLL_QSS)
        lab = QLabel()
        lab.setPixmap(pm)
        lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lab.setStyleSheet("background:transparent;")
        area.setWidget(lab)
        area.watch(lab)
        area.verticalScrollBar().setValue(0)
        area.horizontalScrollBar().setValue(0)
        return area

    @staticmethod
    def _note(text: str) -> QLabel:
        l = QLabel(text); l.setObjectName("muted"); l.setWordWrap(True)
        l.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return l

    # ------------------------------------------------------------------ video / audio
    _SIZES = {"video": (1080, 760), "audio": (600, 380)}    # a player wants room; documents use 900 x 640

    def _resize_for(self, kind: str) -> None:
        width, height = self._SIZES.get(kind, (self.WIDTH, self.HEIGHT))
        if (width, height) != (self.width(), self.height()):
            self.setFixedSize(width, height)

    def _media_view(self) -> MediaPlayerView | None:
        for i in range(self.body_lay.count()):
            widget = self.body_lay.itemAt(i).widget()
            if isinstance(widget, MediaPlayerView):
                return widget
        return None

    def _media_duration(self, ms: int) -> None:
        """Add the clip's length to the header once the player knows it."""
        data = self._data
        if data is None or any(m.startswith("Length") for m in data.meta):
            return
        data.meta.append(f"Length {format_time(ms)}")
        self.meta.setText("  ·  ".join(data.meta))

    def handle_media_key(self, key, ctrl: bool) -> bool:
        """Ctrl+Space plays/pauses and Ctrl+← / Ctrl+→ seek 5 s, while a clip is open.  The launcher keeps the
        keyboard (this window never takes focus), so it forwards those keys here."""
        view = self._media_view()
        if view is None or not ctrl:
            return False
        if key == Qt.Key.Key_Space:
            view.toggle()
        elif key == Qt.Key.Key_Left:
            view.seek_by(-5000)
        elif key == Qt.Key.Key_Right:
            view.seek_by(5000)
        else:
            return False
        return True

    def hideEvent(self, e) -> None:
        view = self._media_view()
        if view is not None:
            view.shutdown()                              # closing the preview stops the sound at once
        super().hideEvent(e)

    # ------------------------------------------------------------------ placement
    def show_overlay(self, main: QRect, animate: bool = False):
        """Open as a top-level Quick Look-style window: centred over the launcher, floating on top."""
        scr = QGuiApplication.screenAt(main.center()) or QGuiApplication.primaryScreen()
        self.mode = "solid"
        pos = preview_position(main, self.size(), scr.availableGeometry())
        slide_in(self, pos, animate and not self.isVisible())   # settle once, not on every selection
        self.show(); self.update()

    def show_quicklook(self, main: QRect, animate: bool = False):
        self.show_overlay(main, animate)

    # ------------------------------------------------------------------ move
    def _move_grab(self, pos) -> bool:
        """Only presses in the title band drag the window; buttons and content don't."""
        if pos.y() > self.head.height() + 2:
            return False
        return not isinstance(self.childAt(pos), QPushButton)

    def mousePressEvent(self, e) -> None:
        if (e.buttons() & Qt.MouseButton.LeftButton) and self._move_grab(e.position()):
            self._mv_press = (e.globalPosition().toPoint(), QPoint(self.x(), self.y()))
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._mv_press is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            press, start = self._mv_press                # where the cursor and the window were at the press
            now = e.globalPosition().toPoint()
            self.move(QPoint(start.x() + now.x() - press.x(), start.y() + now.y() - press.y()))
        else:
            super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        self._mv_press = None
        super().mouseReleaseEvent(e)
