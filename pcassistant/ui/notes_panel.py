"""The Notes window: library on the left, the note list in the middle, the editor on the right.

Like the rest of the launcher it is a flat dark panel, but it *does* take the keyboard: you
type in it directly.  Notes save themselves while you type, so nothing is ever lost.

It is a floating window: it stays above the app you are working in, can be dragged and
resized anywhere, and reopens exactly where you left it.
"""
from __future__ import annotations

import logging
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Callable

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton,
                               QScrollArea, QSizeGrip, QTextBrowser, QTextEdit, QVBoxLayout,
                               QWidget)

from ..core.docpreview import render_text_html
from ..core.notes import TEMPLATE_ORDER, TEMPLATES, Note, NoteStore
from . import icons, theme
from .glass import RADIUS
from .panel_anim import fade_in, slide_in
from .placement import quicklook_position
from .widgets import panel_paint

log = logging.getLogger(__name__)

WIDTH, HEIGHT = 1080, 680
MIN_W, MIN_H = 980, 520
AUTOSAVE_MS = 350
SIDEBAR_W = 168
LIST_W = 330


def _ago(ts: float) -> str:
    if not ts:
        return ""
    delta = max(0, datetime.now().timestamp() - ts)
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)} min ago"
    if delta < 86400:
        return f"{int(delta // 3600)} h ago"
    if delta < 7 * 86400:
        return f"{int(delta // 86400)} d ago"
    return datetime.fromtimestamp(ts).strftime("%d %b %I:%M %p").lstrip("0")


def _group_label(ts: float) -> str:
    """The 'Today' / 'Yesterday' / date heading a note is filed under."""
    if not ts:
        return "Earlier"
    day = datetime.fromtimestamp(ts).date()
    today = datetime.now().date()
    if day == today:
        return "Today"
    if day == today - timedelta(days=1):
        return "Yesterday"
    if day >= today - timedelta(days=7):
        return datetime.fromtimestamp(ts).strftime("%A")
    return datetime.fromtimestamp(ts).strftime("%d %b %Y")


_TODO_RE = re.compile(r"^(\s*[-*+]\s+)\[( |x|X)\]")


def _link_checkboxes(html: str, source: str) -> str:
    """Wrap rendered `[ ]`/`[x]` list markers in tappable anchors.

    The markdown renderer keeps the brackets as literal text inside <li>, so the Nth
    marker in the output maps to the Nth checkbox line in the source.
    """
    todo_lines = iter(i for i, line in enumerate(source.splitlines()) if _TODO_RE.match(line))

    def repl(m):
        try:
            idx = next(todo_lines)
        except StopIteration:
            return m.group(0)
        mark = "x" if m.group(1).lower() == "x" else " "
        box = f"[{mark}]"             # ASCII: renders in every font, taps the same
        return f'<a class="todobox" href="todo:{idx}">{box}</a> '

    return re.sub(r"<li>\[( |x|X)\]\s*", repl, html)


def _elide(label: QLabel, text: str, width: int) -> None:
    """Shorten the text so the card keeps its width."""
    fm = QFontMetrics(label.font())
    label.setText(fm.elidedText(text, Qt.TextElideMode.ElideRight, max(40, width)))
    label.setToolTip(text)


def _key_hint(text: str, keys: str = "") -> QWidget:
    box = QWidget()
    row = QHBoxLayout(box); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(6)
    label = QLabel(text); label.setObjectName("muted")
    row.addWidget(label)
    for key in [k for k in keys.split("+") if k]:
        cap = QLabel(key); cap.setObjectName("key")
        row.addWidget(cap)
    return box


class _DragBar(QWidget):
    """The strip that drags the window around.

    The Notes window has no title bar of its own, so the header doubles as one: press
    and hold it and the window follows the mouse.
    """

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._offset: QPoint | None = None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._offset = e.globalPosition().toPoint() - self.window().frameGeometry().topLeft()
            self.window().raise_()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._offset is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.window().move(e.globalPosition().toPoint() - self._offset)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._offset = None
        super().mouseReleaseEvent(e)


class _Card(QWidget):
    """One note in the list: title, a line of the text, when it changed, and an open button."""

    clicked = Signal(str)
    opened = Signal(str)

    def __init__(self, note: Note, parent=None):
        super().__init__(parent)
        self.note_id = note.id
        self._hover = False
        self._selected = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self); lay.setContentsMargins(12, 9, 10, 9); lay.setSpacing(9)

        doc = QLabel(); doc.setPixmap(icons.glyph("doc", 18, theme.MUTED))
        doc.setFixedWidth(20); doc.setAlignment(Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout(); text.setSpacing(2)
        text.setAlignment(Qt.AlignmentFlag.AlignTop)
        title = QLabel(note.display_title)
        title.setStyleSheet(f"color:{theme.TEXT};font-size:13px;font-weight:600;")
        title.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        preview = QLabel(note.preview or "Empty note")
        preview.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        preview.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        preview.setWordWrap(False)
        text.addWidget(title); text.addWidget(preview)
        _elide(title, note.display_title, 205)
        _elide(preview, note.preview or "Empty note", 205)
        lay.addWidget(doc); lay.addLayout(text, 1)

        right = QVBoxLayout(); right.setSpacing(4)
        right.setAlignment(Qt.AlignmentFlag.AlignTop)
        when = QLabel(_ago(note.updated))
        when.setStyleSheet(f"color:{theme.HEADER};font-size:10px;")
        when.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        right.addWidget(when)
        self.open_btn = QPushButton(); self.open_btn.setObjectName("iconbtn")
        self.open_btn.setIcon(icons.glyph("enter", 13, theme.MUTED))
        self.open_btn.setFixedSize(24, 22)
        self.open_btn.setToolTip("Open")
        self.open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_btn.clicked.connect(lambda: self.opened.emit(self.note_id))
        right.addWidget(self.open_btn, 0, Qt.AlignmentFlag.AlignRight)
        lay.addLayout(right)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)

        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_selected(self, on: bool) -> None:
        self._selected = on
        self.update()

    def enterEvent(self, e):
        self._hover = True; self.update(); super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False; self.update(); super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.note_id)
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        if self._selected or self._hover:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.qcolor("ACCENT", 26) if self._selected else theme.qcolor("TEXT", 12))
            p.drawRoundedRect(self.rect().adjusted(4, 1, -4, -1), 10, 10)
            if self._selected:
                p.setBrush(theme.qcolor("ACCENT", 200))
                p.drawRoundedRect(QRectF(4, 10, 2.5, self.height() - 20), 1.2, 1.2)
            p.end()
        super().paintEvent(e)


class _CommandRow(QWidget):
    """One row in the command palette: an icon, a name and a description."""

    clicked = Signal(str)

    def __init__(self, key: str, label: str, description: str, glyph: str, shortcut: str = "", parent=None):
        super().__init__(parent)
        self.key = key
        self._hover = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self); lay.setContentsMargins(10, 6, 10, 6); lay.setSpacing(9)
        icon = QLabel(); icon.setPixmap(icons.glyph(glyph, 16, theme.MUTED))
        text = QVBoxLayout(); text.setSpacing(0)
        name = QLabel(label); name.setStyleSheet(f"color:{theme.TEXT};font-size:12px;font-weight:600;")
        desc = QLabel(description); desc.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        text.addWidget(name); text.addWidget(desc)
        lay.addWidget(icon); lay.addLayout(text, 1)
        if shortcut:
            cap = QLabel(shortcut); cap.setObjectName("key")
            lay.addWidget(cap)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def enterEvent(self, e):
        self._hover = True; self.update(); super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False; self.update(); super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.key)
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        if self._hover:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.qcolor("TEXT", 12))
            p.drawRoundedRect(self.rect().adjusted(2, 0, -2, 0), 8, 8)
            p.end()
        super().paintEvent(e)


class _CommandPalette(QFrame):
    """The `>` command palette: create a note, use a template, and so on."""

    picked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFixedWidth(320)
        self._lay = QVBoxLayout(self); self._lay.setContentsMargins(8, 8, 8, 8); self._lay.setSpacing(2)
        self._rows: list[_CommandRow] = []
        self.hide()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(1, 1, -1, -1)
        p.setBrush(theme.qcolor("SURFACE", 242)); p.setPen(theme.qcolor("BORDER", 60)); p.drawRoundedRect(r, 14, 14)

    def open_with(self, commands: list[tuple[str, str, str, str, str]],
                  anchor: QPoint | None = None) -> None:
        """commands: (key, label, description, glyph, shortcut)."""
        while self._lay.count():
            it = self._lay.takeAt(0)
            if it.widget():
                w = it.widget(); w.hide(); w.setParent(None); w.deleteLater()
        self._rows = []
        for key, label, desc, glyph, shortcut in commands:
            row = _CommandRow(key, label, desc, glyph, shortcut)
            row.clicked.connect(self.picked)
            self._rows.append(row)
            self._lay.addWidget(row)
        if not self._rows:
            self.hide()
            return
        self.adjustSize()
        if anchor is not None:
            self.move(anchor.x(), anchor.y())
        else:
            par = self.parentWidget()
            self.move(0, par.height() - self.height() - 46)
        self.raise_(); self.show()


class _NewNoteRow(QWidget):
    """The 'New Note' entry at the foot of the note list."""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hover = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self); lay.setContentsMargins(12, 9, 10, 9); lay.setSpacing(9)
        doc = QLabel(); doc.setPixmap(icons.glyph("doc", 18, theme.MUTED))
        doc.setFixedWidth(20); doc.setAlignment(Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout(); text.setSpacing(2)
        title = QLabel("New Note"); title.setStyleSheet(f"color:{theme.TEXT};font-size:13px;font-weight:600;")
        hint = QLabel("Create a new note"); hint.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        text.addWidget(title); text.addWidget(hint)
        lay.addWidget(doc); lay.addLayout(text, 1)
        cap = QLabel("Ctrl  N"); cap.setObjectName("key")
        lay.addWidget(cap, 0, Qt.AlignmentFlag.AlignTop)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def enterEvent(self, e):
        self._hover = True; self.update(); super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False; self.update(); super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        if self._hover:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.qcolor("TEXT", 12))
            p.drawRoundedRect(self.rect().adjusted(4, 1, -4, -1), 10, 10)
            p.end()
        super().paintEvent(e)


class _GroupHeader(QWidget):
    """A 'Today' / 'Yesterday' heading between groups of note cards."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self); lay.setContentsMargins(12, 10, 12, 2); lay.setSpacing(0)
        label = QLabel(text.upper())
        label.setStyleSheet(f"color:{theme.HEADER};font-size:10px;font-weight:700;")
        lay.addWidget(label)
        lay.addStretch()
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)


class _SideRow(QWidget):
    """A sidebar entry: an icon, a name and a count."""

    clicked = Signal(str)

    def __init__(self, key: str, label: str, glyph: str, count: int = 0, parent=None):
        super().__init__(parent)
        self.key = key
        self._hover = False
        self._active = False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(27)
        row = QHBoxLayout(self); row.setContentsMargins(10, 0, 10, 0); row.setSpacing(9)
        icon = QLabel(); icon.setPixmap(icons.glyph(glyph, 15, theme.MUTED))
        self.text_label = QLabel(label); self.text_label.setStyleSheet(f"color:{theme.TEXT};font-size:12px;")
        self.count_label = QLabel(str(count))
        self.count_label.setStyleSheet(f"color:{theme.HEADER};font-size:11px;")
        row.addWidget(icon); row.addWidget(self.text_label); row.addStretch()
        row.addWidget(self.count_label)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_active(self, on: bool) -> None:
        self._active = on
        weight = "600" if on else "400"
        self.text_label.setStyleSheet(f"color:{theme.TEXT};font-size:12px;font-weight:{weight};")
        self.update()

    def set_count(self, count: int) -> None:
        self.count_label.setText(str(count))

    def enterEvent(self, e):
        self._hover = True; self.update(); super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False; self.update(); super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.key)
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        if self._active or self._hover:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.qcolor("TEXT", 17) if self._active else theme.qcolor("TEXT", 10))
            p.drawRoundedRect(self.rect().adjusted(2, 0, -2, 0), 7, 7)
            p.end()
        super().paintEvent(e)


class NotesPanel(QWidget):
    """The Notes window: a floating panel that stays where you put it."""

    def __init__(self, store: NoteStore, settings=None):
        # A floating window: it lives above the app you are working in, it is moved
        # with the mouse and it can be resized, just like the other panels.
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)   # independent top-level window
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(MIN_W, MIN_H)
        self.resize(WIDTH, HEIGHT)
        self.setWindowTitle("Notes — AI PC Assistant")
        self.setStyleSheet(theme.QSS)
        self.store = store
        self.settings = settings            # optional SettingsStore: remembers the window
        self.animate = True
        self.on_copy: Callable[[str], None] | None = None
        self._current: Note | None = None
        self._view = "all"
        self._maximized = False
        self._normal_geo = QRect(0, 0, WIDTH, HEIGHT)
        self._placed = False                # the window already has a place of its own
        self._float = True                  # it floats above the other windows
        self._build()
        self._save_timer = QTimer(self, singleShot=True, interval=AUTOSAVE_MS)
        self._save_timer.timeout.connect(self._save_now)
        self._restore_state()

    # ------------------------------------------------------------------ build
    def _build(self):
        root = QVBoxLayout(self); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)
        body = QWidget(self)
        root.addWidget(body)
        lay = QVBoxLayout(body); lay.setContentsMargins(14, 12, 14, 12); lay.setSpacing(10)

        # ---- header: the mark, the name, the search box, the gear
        head = QHBoxLayout(); head.setSpacing(10)
        logo = QLabel(); logo.setPixmap(icons.glyph("mark", 26, theme.ACCENT))
        title = QLabel("Notes"); title.setStyleSheet("font-size:17px;font-weight:700;")
        head.addWidget(logo); head.addWidget(title); head.addSpacing(16)

        self.search = QLineEdit(); self.search.setObjectName("notesearch")
        self.search.setPlaceholderText("Search notes…")
        self.search.textChanged.connect(self._on_search)
        search_box = QHBoxLayout(); search_box.setContentsMargins(11, 0, 6, 0); search_box.setSpacing(7)
        mag = QLabel(); mag.setPixmap(icons.glyph("search", 15, theme.MUTED))
        search_box.addWidget(mag)
        search_box.addWidget(self.search, 1)
        chip = QLabel("Ctrl  K"); chip.setObjectName("key")
        search_box.addWidget(chip)
        holder = QWidget(); holder.setObjectName("notesearchwrap"); holder.setLayout(search_box)
        holder.setMinimumWidth(240); holder.setMaximumWidth(604); holder.setFixedHeight(34)
        head.addWidget(holder, 1)

        self.new_btn = QPushButton("  New note"); self.new_btn.setObjectName("newnote")
        self.new_btn.setIcon(icons.glyph("snippet", 14, "#ffffff"))
        self.new_btn.setIconSize(QSize(14, 14))
        self.new_btn.setFixedHeight(30)
        self.new_btn.setMinimumWidth(118)
        self.new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_btn.clicked.connect(lambda: self.new_note())
        head.addWidget(self.new_btn)
        self.gear = QPushButton(); self.gear.setObjectName("iconbtn")
        self.gear.setIcon(icons.glyph("gear", 16, theme.MUTED))
        self.gear.setToolTip("Settings")
        self.gear.setFixedSize(30, 30)
        self.gear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.gear.clicked.connect(self._settings_hint)
        head.addWidget(self.gear)

        # The float button: the window stays above everything else until you let it go.
        self.float_btn = QPushButton(); self.float_btn.setObjectName("iconbtn")
        self.float_btn.setIcon(icons.glyph("pin", 15, theme.MUTED))
        self.float_btn.setToolTip("Keep the window on top")
        self.float_btn.setFixedSize(30, 30)
        self.float_btn.setCheckable(True)
        self.float_btn.setChecked(True)
        self.float_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.float_btn.clicked.connect(self._toggle_float)
        head.addWidget(self.float_btn)

        # the window buttons, like every other window on the desktop
        self.min_btn = QPushButton(); self.min_btn.setObjectName("winbtn")
        self.min_btn.setIcon(icons.glyph("minimize", 14, theme.MUTED))
        self.min_btn.setToolTip("Minimise")
        self.min_btn.setFixedSize(30, 30)
        self.min_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.min_btn.clicked.connect(self.showMinimized)
        head.addWidget(self.min_btn)
        self.max_btn = QPushButton(); self.max_btn.setObjectName("winbtn")
        self.max_btn.setIcon(icons.glyph("maximize", 13, theme.MUTED))
        self.max_btn.setToolTip("Maximise")
        self.max_btn.setFixedSize(30, 30)
        self.max_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.max_btn.clicked.connect(self._toggle_maximized)
        head.addWidget(self.max_btn)
        self.close_btn = QPushButton(); self.close_btn.setObjectName("winbtn close")
        self.close_btn.setIcon(icons.glyph("close", 14, theme.MUTED))
        self.close_btn.setToolTip("Close")
        self.close_btn.setFixedSize(30, 30)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self.close)
        head.addWidget(self.close_btn)

        # the "..." menu: the note actions, in one place
        self.more_btn = QPushButton("…"); self.more_btn.setObjectName("winbtn")
        self.more_btn.setToolTip("More")
        self.more_btn.setFixedSize(30, 30)
        self.more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_btn.clicked.connect(self._open_menu)
        head.addWidget(self.more_btn)

        # The header doubles as the drag handle: the window moves with the mouse.
        self._drag = _DragBar(self)
        self._drag.setFixedHeight(46)
        self._drag.setCursor(Qt.CursorShape.OpenHandCursor)
        drag_lay = QHBoxLayout(self._drag)
        drag_lay.setContentsMargins(14, 8, 14, 8); drag_lay.setSpacing(10)
        drag_lay.addLayout(head)
        lay.addWidget(self._drag)

        # ---- three panes: library, list, editor
        panes = QHBoxLayout(); panes.setSpacing(14)

        self.sidebar = QWidget(); self.sidebar.setFixedWidth(SIDEBAR_W)
        side_lay = QVBoxLayout(self.sidebar); side_lay.setContentsMargins(0, 8, 0, 0); side_lay.setSpacing(2)
        self.side_rows: dict[str, _SideRow] = {}
        for key, label, glyph in (("all", "All Notes", "doc"), ("favorites", "Favorites", "star"),
                                  ("checklists", "Checklists", "check"),
                                  ("list", "List", "list"), ("archived", "Archive", "archive"),
                                  ("trashed", "Trash", "trash")):
            row = _SideRow(key, label, glyph)
            row.clicked.connect(self._set_view)
            self.side_rows[key] = row
            side_lay.addWidget(row)
        side_lay.addStretch()
        # the "New Note" button lives at the foot of the library, as in the reference
        side_new = QPushButton("  New Note"); side_new.setObjectName("secondary")
        side_new.setIcon(icons.glyph("snippet", 15, theme.MUTED))
        side_new.setIconSize(QSize(15, 15))
        side_new.setFixedHeight(34)
        side_new.setToolTip("Ctrl+N")
        side_new.setCursor(Qt.CursorShape.PointingHandCursor)
        side_new.clicked.connect(lambda: self.new_note())
        side_lay.addWidget(side_new)
        panes.addWidget(self.sidebar)

        self.list_box = QWidget(); self.list_box.setFixedWidth(LIST_W)
        list_outer = QVBoxLayout(self.list_box); list_outer.setContentsMargins(0, 0, 0, 0); list_outer.setSpacing(0)
        self.list_holder = QWidget()
        self.list_lay = QVBoxLayout(self.list_holder)
        self.list_lay.setContentsMargins(0, 0, 4, 0); self.list_lay.setSpacing(2)
        list_outer.addWidget(self.list_holder)
        self.list_area = QScrollArea()
        self.list_area.setWidget(self.list_holder)
        self.list_area.setWidgetResizable(True)
        self.list_area.setFrameShape(QFrame.Shape.NoFrame)
        self.list_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_area.setStyleSheet(
            "QScrollArea{background:transparent;border:none;}"
            "QScrollArea>QWidget>QWidget{background:transparent;}"
            "QScrollBar:vertical{width:8px;background:transparent;margin:4px 2px;}"
            "QScrollBar::handle:vertical{background:rgba(255,255,255,0.16);border-radius:3px;min-height:30px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}")
        list_outer.addWidget(self.list_area)
        panes.addWidget(self.list_box)

        right = QVBoxLayout(); right.setSpacing(8); right.setContentsMargins(0, 8, 0, 0)
        self.title_edit = QLineEdit(); self.title_edit.setPlaceholderText("Title")
        self.title_edit.setObjectName("notetitle")
        self.title_edit.setFixedHeight(40)
        self.title_edit.setStyleSheet(
            f"QLineEdit{{background:transparent;border:none;color:{theme.TEXT};"
            "font-size:24px;font-weight:700;padding:0 2px;}}")
        self.title_edit.textChanged.connect(lambda _t: self._schedule_save())
        right.addWidget(self.title_edit)

        editor_row = QHBoxLayout(); editor_row.setSpacing(8)
        self.editor = QTextEdit(); self.editor.setObjectName("noteeditor")
        self.editor.setFrameShape(QFrame.Shape.NoFrame)
        self.editor.setStyleSheet(
            f"QTextEdit{{background:transparent;border:none;color:{theme.TEXT};font-size:14px;}}")
        self.editor.textChanged.connect(self._schedule_save)
        editor_row.addWidget(self.editor, 1)
        self.preview = QTextBrowser()
        self.preview.setOpenExternalLinks(True)
        self.preview.anchorClicked.connect(self._preview_clicked)
        self.preview.setStyleSheet(
            "QTextBrowser{background:#161616;border:1px solid rgba(0,0,0,0.12);border-radius:10px;padding:12px;"
            "color:#f2f2f2;font-size:13px;}")
        self.preview.hide()
        editor_row.addWidget(self.preview, 1)
        right.addLayout(editor_row, 1)

        # the formatting toolbar sits under the page, with the word count beside it
        tools = QHBoxLayout(); tools.setSpacing(12); tools.setContentsMargins(8, 0, 8, 0)
        for glyph, tip, action in (("H", "Heading", self._fmt_heading), ("B", "Bold", self._fmt_bold),
                                   ("I", "Italic", self._fmt_italic), ("S", "Strikethrough", self._fmt_strike),
                                   ("<>", "Code", self._fmt_code)):
            btn = QPushButton(glyph); btn.setObjectName("iconbtn")
            btn.setFixedSize(24, 24)
            btn.setStyleSheet(f"QPushButton{{color:{theme.MUTED};font-size:12px;font-weight:600;}}"
                              f"QPushButton:hover{{color:{theme.TEXT};background:rgba(255,255,255,0.07);"
                              "border-radius:6px;}")
            btn.setToolTip(tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(action)
            tools.addWidget(btn)
        for glyph, tip, action in (("link", "Link", self._fmt_link), ("list", "Bullet list", self._fmt_list),
                                   ("check", "Checklist", self._fmt_checklist)):
            btn = QPushButton(); btn.setObjectName("iconbtn")
            btn.setIcon(icons.glyph(glyph, 15, theme.MUTED))
            btn.setIconSize(QSize(15, 15))
            btn.setFixedSize(24, 24)
            btn.setToolTip(tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(action)
            tools.addWidget(btn)
        tools.addStretch()
        self.count_lab = QLabel(""); self.count_lab.setObjectName("muted")
        tools.addWidget(self.count_lab)
        right.addLayout(tools)

        bar = QHBoxLayout(); bar.setSpacing(6)
        self.preview_btn = QPushButton("Preview"); self.preview_btn.setObjectName("secondary")
        self.preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_btn.clicked.connect(self._toggle_preview)
        bar.addWidget(self.preview_btn)
        self.pin_btn = QPushButton("Pin"); self.pin_btn.setObjectName("secondary")
        self.pin_btn.setToolTip("Ctrl+P")
        self.pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pin_btn.clicked.connect(self._toggle_pin)
        bar.addWidget(self.pin_btn)
        self.dup_btn = QPushButton("Duplicate"); self.dup_btn.setObjectName("secondary")
        self.dup_btn.setToolTip("Ctrl+D")
        self.dup_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dup_btn.clicked.connect(self._duplicate)
        bar.addWidget(self.dup_btn)
        self.copy_btn = QPushButton("Copy"); self.copy_btn.setObjectName("secondary")
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy)
        bar.addWidget(self.copy_btn)
        self.archive_btn = QPushButton("Archive"); self.archive_btn.setObjectName("secondary")
        self.archive_btn.setToolTip("Ctrl+Shift+A")
        self.archive_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.archive_btn.clicked.connect(self._archive)
        bar.addWidget(self.archive_btn)
        self.delete_btn = QPushButton("Delete"); self.delete_btn.setObjectName("danger")
        self.delete_btn.setToolTip("Del")
        self.delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.delete_btn.clicked.connect(self._delete)
        bar.addStretch()
        bar.addWidget(self.delete_btn)
        for btn in (self.preview_btn, self.pin_btn, self.dup_btn, self.copy_btn,
                    self.archive_btn, self.delete_btn):
            btn.setFixedHeight(32)
            # the buttons keep their text: the window can be narrow, but never ugly
            btn.setMinimumWidth(btn.fontMetrics().horizontalAdvance(btn.text()) + 26)
        # the note actions live in the "..." menu, as in the reference; the buttons stay
        # alive (unparented) because other code reads and updates them.
        panes.addLayout(right, 1)
        lay.addLayout(panes, 1)

        # ---- the command palette (the `>` prefix in the search box)
        self.commands = _CommandPalette(self)
        self.commands.picked.connect(self._run_command)

        # ---- the footer with the key hints
        foot = QHBoxLayout(); foot.setSpacing(16)
        foot.addWidget(_key_hint("Navigate", "Up+Down"))
        foot.addWidget(_key_hint("Open", "Return"))
        foot.addWidget(_key_hint("New Note", "Ctrl+N"))
        foot.addWidget(_key_hint("Delete", "Del"))
        foot.addStretch()
        self.status = QLabel(""); self.status.setObjectName("muted")
        foot.addWidget(self.status)
        # the size grip: the floating window can be resized from its corner
        grip = QSizeGrip(self); grip.setFixedSize(16, 16)
        foot.addWidget(grip)
        lay.addLayout(foot)

        self._reload_list()

    def paintEvent(self, _e):
        panel_paint(self, None, "solid", RADIUS, flat=True)

    # ------------------------------------------------------------------ list
    def _on_search(self, text: str) -> None:
        """The `>` prefix opens the command palette; anything else filters the notes."""
        if text.startswith(">"):
            self.commands.open_with(self._command_list(text[1:].strip()),
                                    anchor=self._palette_anchor())
            self.list_area.hide()
            return
        self.commands.hide()
        self.list_area.show()
        self._reload_list()

    def _palette_anchor(self) -> QPoint:
        """Just under the search box, where the palette belongs."""
        holder = self.search.parentWidget()
        pos = holder.mapTo(self, QPoint(0, holder.height() + 6))
        return pos

    def _command_list(self, q: str) -> list[tuple[str, str, str, str, str]]:
        """The commands the palette offers, filtered by what has been typed."""
        commands: list[tuple[str, str, str, str, str]] = [
            ("new", "Create new note", "Start with an empty page", "snippet", "Ctrl+N"),
            ("checklist", "Create checklist", "A list of tick boxes", "check", ""),
            ("from_template", "Create from template", "Start with a prepared layout", "doc", ""),
            ("daily", "Open today's note", "One note per day, always waiting for you", "clock", ""),
            ("empty_trash", "Empty Trash", "Delete every note in the bin, forever", "trash", ""),
        ]
        if not q:
            return commands
        low = q.casefold()
        return [c for c in commands if low in c[1].casefold() or low in c[2].casefold()]

    def _template_rows(self) -> list[tuple[str, str, str, str, str]]:
        """The templates, as they are listed in the reference."""
        hints = {
            "blank": "A clean slate",
            "meeting": "Structured notes for meetings",
            "daily": "Reflect on your day",
            "todo": "A simple checklist",
        }
        return [(f"template:{key}", TEMPLATES[key][0], hints.get(key, ""), "doc", "")
                for key in TEMPLATE_ORDER]

    def _run_command(self, key: str) -> None:
        self.commands.hide()
        self.search.clear()
        self.list_area.show()
        if key == "new":
            self.new_note()
        elif key == "checklist":
            self.new_note(body="## Checklist\n\n- [ ] ")
        elif key == "daily":
            self._open_daily_note()
        elif key == "empty_trash":
            self._empty_trash()
        elif key == "from_template":
            self._show_templates()
        elif key.startswith("template:"):
            name = key.partition(":")[2]
            body = TEMPLATES.get(name, ("", ""))[1]
            self.new_note(body=body)

    def _open_daily_note(self) -> None:
        """Open (or create) the note for today — one page per day, always there for you."""
        note = self.store.get_or_create(date.today().isoformat())
        self._reload_list()
        self._select(note.id)
        self.editor.setFocus()

    def _show_templates(self) -> None:
        """Open the template picker under the search box."""
        self.commands.open_with(self._template_rows(), anchor=self._palette_anchor())

    def _reload_list(self):
        while self.list_lay.count():
            item = self.list_lay.takeAt(0)
            if item.widget():
                w = item.widget(); w.hide(); w.setParent(None); w.deleteLater()
        notes = self.store.view(self._view, self.search.text())
        last_group = None
        for note in notes:
            group = _group_label(note.updated)
            if group != last_group:
                self.list_lay.addWidget(_GroupHeader(group))
                last_group = group
            card = _Card(note)
            card.clicked.connect(self._select)
            card.opened.connect(self._select)
            self.list_lay.addWidget(card)
        if not notes:
            empty = QWidget()
            box = QVBoxLayout(empty); box.setContentsMargins(0, 46, 0, 0); box.setSpacing(12)
            mark = QLabel(); mark.setPixmap(icons.glyph("mark", 54, theme.ACCENT))
            mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
            caption = QLabel("No notes yet" if not self.store.notes() else "Nothing here")
            caption.setStyleSheet(f"color:{theme.TEXT};font-size:14px;font-weight:600;")
            caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hint = QLabel("Capture your first thought.")
            hint.setObjectName("muted"); hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.addWidget(mark); box.addWidget(caption); box.addWidget(hint)
            self.list_lay.addWidget(empty)
        self.list_lay.addStretch()          # the cards keep their natural height
        for name, row in self.side_rows.items():
            row.set_count(self.store.count(name))
        self.side_rows[self._view].set_active(True)
        self._refresh_cards()

    def _refresh_cards(self):
        for i in range(self.list_lay.count()):
            widget = self.list_lay.itemAt(i).widget()
            if isinstance(widget, _Card):
                widget.set_selected(self._current is not None and widget.note_id == self._current.id)

    def _set_view(self, name: str):
        self._view = name
        for key, row in self.side_rows.items():
            row.set_active(key == name)
        self._reload_list()

    def _select(self, note_id: str):
        note = self.store.get(note_id)
        if note is None:
            return
        self._save_timer.stop()
        self._current = note
        self.title_edit.blockSignals(True); self.title_edit.setText(note.title); self.title_edit.blockSignals(False)
        self.editor.blockSignals(True); self.editor.setPlainText(note.body); self.editor.blockSignals(False)
        self.pin_btn.setText("Unpin" if note.pinned else "Pin")
        self.pin_btn.setMinimumWidth(self.pin_btn.fontMetrics().horizontalAdvance(self.pin_btn.text()) + 26)
        self._update_status()
        self._render_preview()
        self._refresh_cards()
        self.editor.setFocus()

    # ------------------------------------------------------------------ editing
    def _schedule_save(self):
        self._save_timer.start()
        self._update_status(saving=True)

    def _save_now(self):
        if self._current is None:
            return
        body = self.editor.toPlainText()
        title = self.title_edit.text().strip()
        self.store.save_body(self._current.id, body, title)
        note = self.store.get(self._current.id)
        if note is not None:
            self._current = note
        self._update_status()
        self._reload_list()

    def _update_status(self, saving: bool = False):
        note = self._current
        if note is None:
            self.status.setText(""); self.count_lab.setText(""); return
        if saving:
            self.status.setText("Saving…"); return
        self.status.setText(f"Saved · {_ago(note.updated)}")
        self.count_lab.setText(f"{note.words} words")

    def new_note(self, body: str = "") -> Note:
        note = self.store.create(body=body)
        self._view = "all"
        for key, row in self.side_rows.items():
            row.set_active(key == "all")
        self._reload_list()
        self._select(note.id)
        self.editor.setFocus()
        return note

    def open_note(self, note_id: str | None = None) -> None:
        """Show the window, optionally with a note open."""
        if note_id:
            self._select(note_id)
        else:
            self._reload_list()
            notes = self.store.view(self._view, self.search.text())
            if notes and self._current is None:
                self._select(notes[0].id)
        self.show_notes()

    # ------------------------------------------------------------------ actions
    def _toggle_pin(self):
        if self._current is None:
            return
        self.store.toggle_pin(self._current.id)
        self._select(self._current.id)
        self._reload_list()

    def _duplicate(self):
        """Copy the current note and open the copy."""
        if self._current is None:
            return
        copy = self.store.duplicate(self._current.id)
        if copy is None:
            return
        self._reload_list()
        self._select(copy.id)
        self.status.setText("Duplicated")

    def _copy(self):
        if self._current is None:
            return
        text = self._current.body
        QGuiApplication.clipboard().setText(text)
        if callable(self.on_copy):
            self.on_copy(text)
        self.status.setText("Copied to clipboard")

    def _archive(self):
        if self._current is None:
            return
        self.store.set_flag(self._current.id, archived=True)
        self._current = None
        self.title_edit.clear(); self.editor.clear()
        self._reload_list()

    def _delete(self):
        """Move the note to the trash (it stays there until you empty it)."""
        if self._current is None:
            return
        self.store.set_flag(self._current.id, trashed=True)
        self._current = None
        self.title_edit.clear(); self.editor.clear()
        self._reload_list()

    def _empty_trash(self):
        """Empty the trash: every note in it goes for good."""
        trashed = self.store.view("trashed")
        if not trashed:
            self.status.setText("The trash is already empty")
            return
        for note in trashed:
            self.store.delete(note.id)
        self._current = None
        self.title_edit.clear(); self.editor.clear()
        self._reload_list()
        self.status.setText(f"Emptied the trash ({len(trashed)} notes)")

    def _settings_hint(self):
        self.status.setText("Settings live in the launcher (Ctrl+,)")

    def _open_menu(self):
        """The '...' menu: the note actions, as in the reference."""
        menu = QMenu(self)
        menu.setStyleSheet(theme.QSS)
        has_note = self._current is not None
        pin = menu.addAction("Pin note" if not (has_note and self._current.pinned) else "Unpin note")
        pin.setShortcut("Ctrl+P"); pin.setEnabled(has_note)
        dup = menu.addAction("Duplicate"); dup.setShortcut("Ctrl+D"); dup.setEnabled(has_note)
        archive = menu.addAction("Move to archive"); archive.setShortcut("Ctrl+Shift+A"); archive.setEnabled(has_note)
        menu.addSeparator()
        empty = menu.addAction("Empty trash"); empty.setEnabled(bool(self.store.view("trashed")))
        template = menu.addAction("Create from template…")
        menu.addSeparator()
        preview = menu.addAction("Preview"); preview.setEnabled(has_note)
        copy = menu.addAction("Copy"); copy.setEnabled(has_note)
        delete = menu.addAction("Delete"); delete.setEnabled(has_note)

        pin.triggered.connect(self._toggle_pin)
        dup.triggered.connect(self._duplicate)
        archive.triggered.connect(self._archive)
        empty.triggered.connect(self._empty_trash)
        template.triggered.connect(self._show_templates)
        preview.triggered.connect(self._toggle_preview)
        copy.triggered.connect(self._copy)
        delete.triggered.connect(self._delete)
        menu.exec(self.more_btn.mapToGlobal(QPoint(0, self.more_btn.height())))

    def _toggle_maximized(self):
        """Fill the screen, or go back to the normal size."""
        if self._maximized:
            self._maximized = False
            self.setGeometry(self._normal_geo)
        else:
            self._maximized = True
            self._normal_geo = self.geometry()
            screen = QGuiApplication.primaryScreen()
            self.setGeometry(screen.availableGeometry())
        self._reload_list()

    def _toggle_preview(self):
        showing = not self.preview.isVisible()
        self.preview.setVisible(showing)
        self.editor.setVisible(not showing)
        self.preview_btn.setText("Edit" if showing else "Preview")
        if showing:
            self._render_preview()

    def _render_preview(self):
        if not self.preview.isVisible():
            return
        source = self.editor.toPlainText()
        html = render_text_html("note.md", source)
        html = _link_checkboxes(html, source)
        self.preview.setHtml(
            f"<style>a{{color:{theme.ACCENT};text-decoration:none;font-weight:700;}}"
            f" .todobox{{color:{theme.ACCENT};}}</style>" + html)

    def _preview_clicked(self, url):
        """A tapped checklist box flips [ ] to [x] and saves."""
        s = url.toString()
        if not s.startswith("todo:"):
            return
        try:
            lineno = int(s[5:])
        except ValueError:
            return
        lines = self.editor.toPlainText().split("\n")
        if not (0 <= lineno < len(lines)):
            return
        line = lines[lineno]
        toggled = re.sub(r"^(\s*[-*+]\s+)\[( |x|X)\]",
                         lambda m: m.group(1) + ("[ ]" if m.group(2).lower() == "x" else "[x]"),
                         line, count=1)
        if toggled == line:
            return
        lines[lineno] = toggled
        self.editor.blockSignals(True)
        self.editor.setPlainText("\n".join(lines))
        self.editor.blockSignals(False)
        self._save_now()
        self._render_preview()

    # ------------------------------------------------------------------ formatting
    def _selected_text(self) -> tuple[int, int, str]:
        cursor = self.editor.textCursor()
        return cursor.selectionStart(), cursor.selectionEnd(), cursor.selectedText()

    def _wrap_selection(self, before: str, after: str | None = None) -> None:
        """Put ``before``/``after`` around the selection (or insert them at the cursor)."""
        after = before if after is None else after
        start, end, text = self._selected_text()
        cursor = self.editor.textCursor()
        if start != end:
            cursor.insertText(f"{before}{text}{after}")
            cursor.setPosition(start + len(before) + len(text))
        else:
            cursor.insertText(f"{before}{after}")
            cursor.setPosition(start + len(before))
        self.editor.setTextCursor(cursor)

    def _prefix_line(self, prefix: str) -> None:
        cursor = self.editor.textCursor()
        block = cursor.block()
        text = block.text()
        if text.startswith(prefix):
            cursor.movePosition(cursor.MoveOperation.StartOfBlock)
            cursor.movePosition(cursor.MoveOperation.Right, len(prefix))
            cursor.removeSelectedText()
        else:
            cursor.movePosition(cursor.MoveOperation.StartOfBlock)
            cursor.insertText(prefix)
        self.editor.setTextCursor(cursor)

    def _fmt_heading(self):
        self._prefix_line("## ")

    def _fmt_bold(self):
        self._wrap_selection("**")

    def _fmt_italic(self):
        self._wrap_selection("*")

    def _fmt_strike(self):
        self._wrap_selection("~~")

    def _fmt_code(self):
        self._wrap_selection("`")

    def _fmt_link(self):
        start, end, text = self._selected_text()
        if start == end:
            self._wrap_selection("[", "](https://)")
        else:
            self._wrap_selection("[", "](https://)")

    def _fmt_list(self):
        self._prefix_line("- ")

    def _fmt_checklist(self):
        self._prefix_line("- [ ] ")

    # ------------------------------------------------------------------ window
    def keyPressEvent(self, e):
        """The Notes shortcuts: Ctrl+N / Ctrl+P / Ctrl+D / Ctrl+Shift+A / Del."""
        key, mods = e.key(), e.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        if ctrl and key == Qt.Key.Key_N:
            self.new_note(); return
        if ctrl and key == Qt.Key.Key_P:
            self._toggle_pin(); return
        if ctrl and key == Qt.Key.Key_D:
            self._duplicate(); return
        if ctrl and shift and key == Qt.Key.Key_A:
            self._archive(); return
        if key == Qt.Key.Key_Delete and self.editor.hasFocus() is False:
            self._delete(); return
        super().keyPressEvent(e)

    # ---- floating: on top, in place, remembered
    def _toggle_float(self):
        """Float above every other window, or sit in the normal window order."""
        was_visible = self.isVisible()
        self._float = not self._float
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self._float)
        self.float_btn.setChecked(self._float)
        self.float_btn.setIcon(icons.glyph("pin", 15, theme.ACCENT if self._float else theme.MUTED))
        if was_visible:                 # changing the flag hides the window: bring it back
            self.show(); self.raise_()
        self._persist_state()

    def _on_screen(self) -> bool:
        """True when the window still hangs on one of the screens."""
        rect = self.geometry()
        for screen in QGuiApplication.screens():
            avail = screen.availableGeometry()
            if rect.intersects(avail) and not (rect.right() < avail.left() or rect.left() > avail.right()):
                return True
        return False

    def _target_pos(self, anchor: QRect | None, avail: QRect) -> QPoint:
        """Where the window should open: where it was left, or next to the launcher."""
        if self._placed and self._on_screen():
            return self.pos()
        return quicklook_position(anchor or avail, self.size(), avail)

    def _restore_state(self) -> None:
        """Put the window back where it was, and float it if it was floating."""
        store = self.settings
        if store is None:
            return
        try:
            value = store.value
            self._float = bool(getattr(value, "notes_float", True))
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self._float)
            self.float_btn.setChecked(self._float)
            self.float_btn.setIcon(icons.glyph("pin", 15, theme.ACCENT if self._float else theme.MUTED))
            geo = self._parse_geometry(getattr(value, "notes_geometry", ""))
            if geo is not None:
                self.setGeometry(geo)
                self._placed = self._on_screen()
        except Exception:
            log.debug("couldn't restore the notes window state", exc_info=True)

    def _persist_state(self) -> None:
        """Remember the place and the size, so the window reopens where it was."""
        store = self.settings
        if store is None:
            return
        try:
            geo = self.geometry()
            text = f"{geo.x()},{geo.y()},{geo.width()},{geo.height()}"
            store.update(replace(store.value, notes_float=self._float, notes_geometry=text))
        except Exception:
            log.debug("couldn't save the notes window state", exc_info=True)

    @staticmethod
    def _parse_geometry(text: str) -> QRect | None:
        try:
            x, y, w, h = (int(v) for v in text.split(","))
        except (ValueError, AttributeError):
            return None
        if w < MIN_W or h < MIN_H:
            return None
        return QRect(x, y, w, h)

    def moveEvent(self, e):
        self._placed = True
        super().moveEvent(e)

    def resizeEvent(self, e):
        self._placed = True
        super().resizeEvent(e)

    def show_notes(self, anchor: QRect | None = None) -> None:
        scr = QGuiApplication.screenAt(QPoint(anchor.center()) if anchor else QGuiApplication.primaryScreen().geometry().center())
        scr = scr or QGuiApplication.primaryScreen()
        avail = scr.availableGeometry()
        pos = self._target_pos(anchor, avail)
        slide_in(self, pos, self.animate, dy=8, duration=140)
        self.show(); self.raise_(); self.activateWindow()
        fade_in(self, self.animate, 130, start=0.4)
        self.search.setFocus()
        self.search.selectAll()

    def hideEvent(self, e):
        self._persist_state()
        super().hideEvent(e)

    def closeEvent(self, e):
        self._save_timer.stop()
        self._save_now()
        self._persist_state()
        super().closeEvent(e)
