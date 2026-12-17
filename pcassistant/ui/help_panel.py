"""F1 help: a standalone Raycast-style "Keyboard shortcuts and tips" window.

It opens beside the launcher and does not take keyboard focus, so the launcher keeps its
selection and F1/Esc still close it. The layout is a two-column cheat sheet with key caps.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics, QGuiApplication
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

from . import icons, theme
from .glass import RADIUS
from .panel_anim import make_movable, slide_in
from .placement import clamp_panel, help_position
from .widgets import panel_paint

# (section title, [(description, shortcut), ...])
SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
    ("General", [
        ("Open the launcher", "Alt+Space"),
        ("Settings", "Ctrl+,"),
        ("Keyboard shortcuts and tips", "F1"),
        ("Close / go back", "Esc"),
    ]),
    ("Search & navigation", [
        ("Move selection", "↑ ↓"),
        ("Jump a page", "PgUp PgDn"),
        ("Browse files", "Ctrl+F"),
        ("Go up a folder", "Backspace"),
        ("Open the selected item", "Enter"),
    ]),
    ("Actions", [
        ("Actions menu", "Ctrl+K"),
        ("Show details", "Ctrl+I"),
        ("Pin or unpin", "Ctrl+D"),
        ("Assign an app shortcut", "Ctrl+Shift+S"),
        ("Remove from recents", "Ctrl+Shift+R"),
        ("Run as administrator", "Ctrl+Shift+Enter"),
        ("Reindex apps and files", "Ctrl+R"),
    ]),
    ("Files & preview", [
        ("Quick Look", "Space"),
        ("Preview", "Ctrl+Q"),
        ("Scroll the preview", "Wheel"),
        ("Zoom the preview", "Ctrl+Wheel"),
        ("Pan images and PDFs", "Drag"),
        ("Open file location", "Ctrl+Shift+E"),
        ("Copy path", "Ctrl+Shift+C"),
    ]),
    ("Clipboard & AI", [
        ("Clipboard history", "Ctrl+Shift+V"),
        ("Clipboard history", "Alt+V"),
        ("Clipboard command", "/c"),
        ("Quick AI", "Tab"),
        ("Ask Gemini", "/g"),
        ("Summarize", "/sum"),
        ("Explain", "/explain"),
        ("Translate to English", "/translate"),
        ("Fix grammar", "/fix"),
    ]),
    ("Notes & commands", [
        ("Quick note", "Ctrl+Shift+N"),
        ("Open Notes", "notes"),
        ("Notes command palette", ">"),
        ("New note", "Ctrl+N"),
        ("Pin / duplicate a note", "Ctrl+P Ctrl+D"),
        ("Move a note to the archive", "Ctrl+Shift+A"),
        ("Run a command", "ipconfig"),
        ("Write a command in plain English", "/sh"),
        ("Switch to an open window", "window"),
        ("Set the volume", "volume 60"),
        ("Open a project folder", "projects"),
        ("Format base64, JSON or a token", "decode"),
        ("Search the browser history", "history"),
        ("Search inside documents", "/text"),
        ("Preview a copied picture", "Ctrl+Q"),
    ]),
    ("Tips", [
        ("Timer", "25m"),
        ("Miles to km and back", "5mi · 5km"),
        ("Temperature either way", "72f · 22c"),
        ("Currency", "100 usd to kes"),
        ("File filters", "*.pdf · dir:"),
        ("System commands", "system"),
    ]),
    ("Snippets", [
        ("Expand a snippet", "Space / Tab"),
        ("My e-mail address", ";eml"),
        ("Today's date", ";date"),
        ("Em dash", ";dash"),
        ("Edit snippets", "Settings"),
    ]),
]


def _font(px: int, bold: bool = False) -> QFont:
    f = QFont()
    f.setFamilies([s.strip() for s in theme.FONT.split(",")])
    f.setPixelSize(px)
    f.setBold(bold)
    return f


def _chip_width(text: str) -> int:
    # 8 px padding on each side plus the 1 px border.
    return QFontMetrics(_font(11, True)).horizontalAdvance(text) + 20


def _keys_width(text: str) -> int:
    parts = [p.strip() for p in text.split("+")]
    width = 0
    for i, part in enumerate(parts):
        if i:                                  # "chip + chip": two 4 px gaps and the plus
            width += 8 + QFontMetrics(_font(10)).horizontalAdvance("+")
        width += _chip_width(part)
    return width


def _row_width(label: str, keys: str) -> int:
    return QFontMetrics(_font(12)).horizontalAdvance(label) + 10 + _keys_width(keys)


def _section_width(title: str, rows: list[tuple[str, str]]) -> int:
    return max(QFontMetrics(_font(10, True)).horizontalAdvance(title.upper()),
               max((_row_width(label, keys) for label, keys in rows), default=0))


def _split_sections() -> tuple[list[tuple[str, list[tuple[str, str]]]],
                               list[tuple[str, list[tuple[str, str]]]]]:
    """Split the cheat sheet into two columns of roughly equal height, keeping its order."""
    counts = [len(rows) for _title, rows in SECTIONS]
    total = sum(counts)
    best_cut, best_score = 1, total
    running = 0
    for cut, count in enumerate(counts[:-1], start=1):
        running += count
        score = abs(running - (total - running))
        if score < best_score:
            best_cut, best_score = cut, score
    return SECTIONS[:best_cut], SECTIONS[best_cut:]


def _chip(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("key")
    lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lab.setStyleSheet("background: rgba(255,255,255,0.09); border: 1px solid rgba(255,255,255,0.07);"
                      "border-radius: 6px; padding: 2px 8px; font-size: 11px; font-weight: 600; color: #eeeeee;")
    return lab


def _keys(text: str) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(4)
    parts = [p.strip() for p in text.split("+")]
    for i, part in enumerate(parts):
        if i:
            plus = QLabel("+"); plus.setStyleSheet(f"color:{theme.MUTED};font-size:10px;")
            h.addWidget(plus)
        h.addWidget(_chip(part))
    return w


def _row(label: str, keys: str) -> QWidget:
    w = QWidget()
    h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(10)
    text = QLabel(label); text.setStyleSheet(f"color:{theme.TEXT};font-size:12px;")
    text.setWordWrap(False)
    # The description gives way first; the key caps must never be pushed out of the panel.
    text.setMinimumWidth(0)
    text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    text.setToolTip(label)
    h.addWidget(text, 1)
    h.addWidget(_keys(keys), 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return w


def _section(title: str, rows: list[tuple[str, str]]) -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box); lay.setContentsMargins(0, 0, 0, 12); lay.setSpacing(0)
    head = QLabel(title.upper())
    head.setStyleSheet(f"color:{theme.HEADER};font-size:10px;font-weight:700;")
    lay.addWidget(head); lay.addSpacing(5)
    for label, keys in rows:
        lay.addWidget(_row(label, keys))
    return box


class HelpPanel(QWidget):
    """Keyboard cheat sheet in its own small window, two columns when the screen allows it."""

    WIDTH = 560                    # compatibility: the minimum width, not a hard cap
    MIN_WIDTH = 560
    MAX_WIDTH = 820
    BODY_H = 560
    CHROME_H = 149                 # header, rule, margins and footer around the scroll area
    TWO_COL_GAP = 36
    MARGINS = 44                   # 22 px on each side

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)   # independent top-level window
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Help — AI PC Assistant")
        self.setStyleSheet(theme.QSS)
        self.backdrop, self.mode = None, "solid"
        self.on_close = None
        self._body: QWidget | None = None
        self._two_columns = True
        self.setMinimumWidth(self.MIN_WIDTH)
        self._build()

    def paintEvent(self, _e):
        panel_paint(self, None, "solid", RADIUS)

    def _build(self):
        lay = QVBoxLayout(self); lay.setContentsMargins(22, 20, 22, 14); lay.setSpacing(12)

        head_w = QWidget(); head = QHBoxLayout(head_w); head.setContentsMargins(0, 0, 0, 0); head.setSpacing(12)
        icon = QLabel(); icon.setPixmap(icons.glyph("mark", 26, theme.ACCENT))
        col = QVBoxLayout(); col.setSpacing(1)
        title = QLabel("Keyboard shortcuts and tips")
        title.setStyleSheet("font-size:19px;font-weight:700;")
        sub = QLabel("Everything you can do without leaving the keyboard")
        sub.setObjectName("muted")
        col.addWidget(title); col.addWidget(sub)
        close = QPushButton(); close.setObjectName("iconbtn")
        close.setIcon(icons.glyph("close", 18, theme.MUTED))
        close.setIconSize(QSize(18, 18))
        close.setToolTip("Close (Esc)")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.clicked.connect(self._close_clicked)
        head.addWidget(icon); head.addLayout(col, 1); head.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(head_w)
        make_movable(self, [head_w], grip=True)

        sep = QFrame(); sep.setObjectName("sep"); sep.setFixedHeight(1)
        lay.addWidget(sep)

        self._area = QScrollArea()
        self._area.setWidgetResizable(True)
        self._area.setFrameShape(QFrame.Shape.NoFrame)
        self._area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._area.setStyleSheet("QScrollArea{background:transparent;border:none;}"
                                 "QScrollArea>QWidget>QWidget{background:transparent;}")
        self._area.setFixedHeight(self.BODY_H)
        lay.addWidget(self._area, 1)
        self._set_body(True)

        foot = QHBoxLayout(); foot.setSpacing(6)
        hint = QLabel("Tip: F1 toggles this window"); hint.setObjectName("muted")
        foot.addWidget(hint); foot.addStretch()
        foot.addWidget(_chip("F1")); foot.addWidget(_chip("Esc"))
        lay.addLayout(foot)

        self.resize(self.MIN_WIDTH, self.CHROME_H + self.BODY_H)

    def _set_body(self, two_columns: bool) -> None:
        body = QWidget()
        if two_columns:
            columns = QHBoxLayout(body); columns.setContentsMargins(0, 0, 0, 0)
            columns.setSpacing(self.TWO_COL_GAP)
            left = QVBoxLayout(); right = QVBoxLayout()
            left.setSpacing(0); right.setSpacing(0)
            left_sections, right_sections = _split_sections()
            for section, rows in left_sections:
                left.addWidget(_section(section, rows))
            for section, rows in right_sections:
                right.addWidget(_section(section, rows))
            left.addStretch(); right.addStretch()
            columns.addLayout(left, 1); columns.addLayout(right, 1)
        else:
            column = QVBoxLayout(body); column.setContentsMargins(0, 0, 0, 0); column.setSpacing(0)
            for section, rows in SECTIONS:
                column.addWidget(_section(section, rows))
            column.addStretch()
        self._area.setWidget(body)               # deletes the previous body
        self._body = body

    def _natural_window_width(self, columns) -> int:
        widths = [max((_section_width(title, rows) for title, rows in column), default=0)
                  for column in columns]
        body = sum(widths) + self.TWO_COL_GAP * (len(columns) - 1)
        return body + self.MARGINS + 14          # 14 px for the scrollbar

    def _fit_panel(self, avail: QRect) -> None:
        """Choose the layout and size that keep every key cap inside the screen."""
        left, right = _split_sections()
        two_w = self._natural_window_width([left, right])
        one_w = self._natural_window_width([SECTIONS])
        two_columns = two_w <= min(self.MAX_WIDTH, avail.width() - 8)
        width = two_w if two_columns else one_w
        limit = max(240, avail.width() - 8)
        width = max(240, min(width, self.MAX_WIDTH, limit))
        width = max(min(self.MIN_WIDTH, limit), width)
        if two_columns != self._two_columns or self._body is None:
            self._set_body(two_columns)
            self._two_columns = two_columns
        self.setFixedWidth(width)

        self._body.ensurePolished()
        body_layout = self._body.layout()
        if body_layout is not None:
            body_layout.activate()
            natural_h = body_layout.sizeHint().height()
        else:
            natural_h = self.BODY_H
        max_h = max(220, avail.height() - self.CHROME_H - 16)
        body_h = min(max(280, natural_h), max_h)
        self._area.setFixedHeight(body_h)
        self.setFixedHeight(self.CHROME_H + body_h)

    def _close_clicked(self):
        if callable(self.on_close):
            self.on_close()
        else:
            self.hide()

    def show_help(self, main: QRect, animate: bool = False):
        if self.isVisible():                     # already open: raise it where it is
            self.raise_(); self.activateWindow(); self.update()
            return
        scr = QGuiApplication.screenAt(main.center()) or QGuiApplication.primaryScreen()
        avail = scr.availableGeometry()
        self._fit_panel(avail)
        pos = clamp_panel(help_position(main, self.size(), avail), self.size(), avail)
        slide_in(self, pos, animate)
        self.show(); self.raise_(); self.update()
