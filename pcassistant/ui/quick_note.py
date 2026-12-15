"""The floating quick note: a scratchpad you can summon from anywhere.

Ctrl+Shift+N opens a compact, always-on-top window onto the same encrypted notes store
the Notes panel uses. Ctrl+K opens the action palette; Ctrl+P the note switcher.
Esc closes the top layer, then the window. Markdown is just text here — the toolbar
inserts markers, it does not reformat anything.
"""
from __future__ import annotations

import re
from datetime import datetime

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QKeyEvent, QPalette, QTransform
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QTextEdit, QVBoxLayout,
                               QWidget)

from ..core.notes import Note, NoteStore
from ..core.text import fuzzy_score
from . import icons, theme
from .panel_anim import fade_in
from .widgets import panel_paint
from .glass import RADIUS

WIDTH, HEIGHT = 560, 440
MAX_RECENT = 8

ACTIONS = (
    ("new", "New Note", "Ctrl+N", "Create a fresh, empty page"),
    ("browse", "Browse Notes", "Ctrl+P", "Search your notes"),
    ("duplicate", "Duplicate Note", "Ctrl+D", "Copy the current note"),
    ("pin", "Pin Note", "Ctrl+Shift+P", "Keep the note at the top of the library"),
    ("copy_all", "Copy All", "Ctrl+Shift+C", "Copy the whole note to the clipboard"),
    ("delete", "Delete Note", "Del", "Move the note to the trash"),
    ("open_in_notes", "Open in Notes", "Ctrl+O", "The full Notes window"),
    ("back", "Go Back", "Ctrl+[", "The note you were in before this one"),
    ("forward", "Go Forward", "Ctrl+]", "The note you came from"),
)


def _ago(ts: float) -> str:
    if not ts:
        return "never"
    delta = max(0, datetime.now().timestamp() - ts)
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)} minutes ago"
    if delta < 86400:
        hours = int(delta // 3600)
        return f"{hours} hour ago" if hours == 1 else f"{hours} hours ago"
    days = int(delta // 86400)
    return f"{days} day ago" if days == 1 else f"{days} days ago"


def filter_actions(query: str) -> list[tuple[str, str, str, str]]:
    """Actions matching the palette query, best first."""
    q = query.strip().casefold()
    if not q:
        return list(ACTIONS)
    scored = []
    for action in ACTIONS:
        _, label, _, desc = action
        best = fuzzy_score(q, label) or fuzzy_score(q, desc)
        if best is not None:
            scored.append((best, action))
    return [a for _, a in sorted(scored, key=lambda t: -t[0])]


class _PaletteInput(QLineEdit):
    navigate = Signal(int)
    escape = Signal()
    submit = Signal()

    def keyPressEvent(self, e: QKeyEvent) -> None:
        key = e.key()
        if key == Qt.Key.Key_Up:
            self.navigate.emit(-1)
        elif key == Qt.Key.Key_Down:
            self.navigate.emit(1)
        elif key == Qt.Key.Key_Escape:
            self.escape.emit()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.submit.emit()
        else:
            super().keyPressEvent(e)


class _Dropdown(QFrame):
    """A search box + list that drops down over the note body."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("dropdown")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        self.input = _PaletteInput()
        self.input.setPlaceholderText("Search…")
        self.input.navigate.connect(self._move)
        self.input.escape.connect(self.hide)
        lay.addWidget(self.input)
        self.list = QListWidget()
        self.list.setObjectName("dropdownlist")
        self.list.setUniformItemSizes(False)
        lay.addWidget(self.list)
        self.hide()

    def _move(self, delta: int) -> None:
        row = self.list.currentRow()
        row = max(0, min(self.list.count() - 1, row + delta))
        self.list.setCurrentRow(row)

    def show_plain(self, anchor, width: int, *, row_h: int = 46) -> None:
        """Show the dropdown without rebuilding rows (caller fills the list first)."""
        rows = self.list.count()
        self.setGeometry(anchor.x(), anchor.y(), width, min(340, 64 + row_h * max(1, rows)))
        self.show()
        self.raise_()
        self.input.setFocus()

    def keyPressEvent(self, e: QKeyEvent) -> None:  # keep Esc usable from anywhere inside
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(e)


class QuickNoteWindow(QWidget):
    """The compact floating scratchpad (the reference's design, your theme)."""

    on_open_in_notes = None                       # set by the launcher: opens the full panel

    def __init__(self, store: NoteStore):
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                              | Qt.WindowType.WindowStaysOnTopHint)   # independent top-level window
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(WIDTH, HEIGHT)
        self.setStyleSheet(theme.QSS)
        self.store = store
        self._current: Note | None = None
        self._hist: list[str] = []
        self._hist_pos = -1
        self.animate = True
        self._drag_pos: QPoint | None = None
        self._dark_palette()
        self._build()
        self._save_timer = QTimer(self, singleShot=True, interval=350)
        self._save_timer.timeout.connect(self._save_now)
        self._restore_last()

    # ------------------------------------------------------------------ build
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        head = QWidget()
        hl = QHBoxLayout(head)
        hl.setContentsMargins(10, 8, 10, 8)
        hl.setSpacing(4)
        self.browse_btn = self._icon_btn("doc", "Browse notes (Ctrl+P)", self._toggle_browser)
        self.copy_btn = self._icon_btn("copy", "Copy all", self._copy_all)
        self.plus_btn = QPushButton("+")
        self.plus_btn.setObjectName("plusbtn")
        self.plus_btn.setFixedSize(28, 28)
        self.plus_btn.setToolTip("New note (Ctrl+N)")
        self.plus_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.plus_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.plus_btn.clicked.connect(self.new_note)
        hl.addWidget(self.browse_btn)
        hl.addWidget(self.copy_btn)
        hl.addWidget(self.plus_btn)
        hl.addStretch()
        self.title_lab = QLabel("Untitled")
        self.title_lab.setObjectName("quicktitle")
        hl.addWidget(self.title_lab)
        hl.addStretch()
        self.close_btn = self._icon_btn("close", "Close (Esc)", self.hide)
        hl.addWidget(self.close_btn)
        head.setCursor(Qt.CursorShape.OpenHandCursor)
        root.addWidget(head)

        self.editor = QTextEdit()
        self.editor.setObjectName("quickeditor")
        self.editor.setPlaceholderText("Start writing…")
        self.editor.setFrameShape(QFrame.Shape.NoFrame)
        self.editor.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.editor.textChanged.connect(self._schedule_save)
        root.addWidget(self.editor, 1)

        bar = QWidget()
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 6, 10, 10)
        bl.setSpacing(2)
        self._tool(bl, "H", "Heading", self._fmt_heading, menu=[("H1", 1), ("H2", 2), ("H3", 3), ("Plain", 0)])
        self._tool(bl, "I", "Italic", self._fmt_italic)
        self._tool(bl, "link", "Link", self._fmt_link, icon=True)
        self._tool(bl, "</>", "Code", self._fmt_code)
        self._tool(bl, "[ ]", "Checklist", self._fmt_checklist)
        self._tool(bl, "list", "Bullet list", self._fmt_list, icon=True)
        bl.addStretch()
        self.menu_btn = QPushButton()
        self.menu_btn.setObjectName("menudot")
        self.menu_btn.setFixedSize(30, 30)
        self.menu_btn.setToolTip("Browse notes (Ctrl+P)")
        self.menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.menu_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.menu_btn.clicked.connect(self._toggle_browser)
        chevron = icons.glyph("chevron_right", 12, theme.SURFACE).transformed(QTransform().rotate(90))
        self.menu_btn.setIcon(QIcon(chevron))
        self.menu_btn.setIconSize(QSize(12, 12))
        self.menu_btn.setStyleSheet(
            f"QPushButton#menudot{{background:{theme.ACCENT};border:none;border-radius:15px;}}"
        )
        bl.addWidget(self.menu_btn)
        root.addWidget(bar)

        self.palette = _Dropdown(self)
        self.palette.input.setPlaceholderText("Search for actions…")
        self.palette.input.submit.connect(self._palette_submit)
        self.palette.input.textChanged.connect(self._palette_fill)
        self.palette.list.itemActivated.connect(self._palette_pick)
        self.browser = _Dropdown(self)
        self.browser.input.setPlaceholderText("Search for notes…")
        self.browser.input.textChanged.connect(self._browser_fill)
        self.browser.input.submit.connect(self._browser_submit)
        self.browser.list.itemActivated.connect(self._browser_pick)

    def _tool(self, lay, label, tip, slot, *, icon=False, menu=None):
        btn = QPushButton()
        btn.setObjectName("quicktool")
        if icon:
            btn.setIcon(icons.glyph(label, 15, theme.MUTED))
            btn.setIconSize(btn.iconSize())
        else:
            btn.setText(label)
            btn.setStyleSheet("QPushButton{font-size:12px;font-weight:700;color:%s}" % theme.MUTED)
        btn.setFixedHeight(26)
        btn.setMinimumWidth(26)
        btn.setToolTip(tip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if menu:
            m = QMenu(btn)
            for text, level in menu:
                act = m.addAction(text)
                act.triggered.connect(lambda _c=False, l=level: self._set_heading(l))
            btn.clicked.connect(lambda: m.popup(btn.mapToGlobal(QPoint(0, btn.height() + 2))))
        else:
            btn.clicked.connect(slot)
        lay.addWidget(btn)

    def _icon_btn(self, glyph, tip, slot):
        btn = QPushButton()
        btn.setObjectName("iconbtn")
        btn.setIcon(icons.glyph(glyph, 16, theme.MUTED))
        btn.setIconSize(btn.iconSize())
        btn.setFixedSize(28, 28)
        btn.setToolTip(tip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.clicked.connect(slot)
        return btn

    # ------------------------------------------------------------------ window chrome (drag)
    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._drag_pos is not None:
            self.move(e.globalPosition().toPoint() - self._drag_pos)
            e.accept()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(e)

    def paintEvent(self, _e):
        panel_paint(self, None, "solid", RADIUS, flat=True)

    def _dark_palette(self) -> None:
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor(theme.BG))
        pal.setColor(QPalette.ColorRole.Base, QColor(theme.SURFACE))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor(theme.SURFACE_2))
        pal.setColor(QPalette.ColorRole.Text, QColor(theme.TEXT))
        pal.setColor(QPalette.ColorRole.WindowText, QColor(theme.TEXT))
        pal.setColor(QPalette.ColorRole.Button, QColor(theme.SURFACE_2))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor(theme.TEXT))
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(theme.MUTED))
        pal.setColor(QPalette.ColorRole.Highlight, QColor(theme.SELECT))
        self.setPalette(pal)

    # ------------------------------------------------------------------ state
    def _restore_last(self) -> None:
        notes = [n for n in self.store.view("all") if not n.trashed]
        if notes:
            latest = max(notes, key=lambda n: n.updated)
            self._open_note(latest.id, push=False)
        else:
            self._new_note_internal(save_current=False)

    def _new_note_internal(self, *, save_current: bool = True) -> Note:
        if save_current:
            self._save_now()
        note = self.store.create(body="")
        self._open_note(note.id, push=False)
        return note

    def new_note(self) -> None:
        self._new_note_internal()

    def _open_note(self, note_id: str, *, push: bool = True) -> None:
        note = self.store.get(note_id)
        if note is None:
            return
        self._save_timer.stop()
        if push and self._hist and self._hist[self._hist_pos] != note_id:
            self._hist = self._hist[:self._hist_pos + 1]
            self._hist.append(note_id)
            self._hist_pos = len(self._hist) - 1
        elif push and not self._hist:
            self._hist = [note_id]
            self._hist_pos = 0
        self._current = note
        self.editor.blockSignals(True)
        self.editor.setPlainText(note.body)
        self.editor.blockSignals(False)
        self._refresh_title()
        if self.browser.isVisible():
            self._browser_fill()
        self.editor.setFocus()

    def _refresh_title(self) -> None:
        title = self._current.display_title if self._current else "Untitled"
        self.title_lab.setText(title[:44])

    def _schedule_save(self) -> None:
        self._save_timer.start()

    def _save_now(self) -> None:
        if self._current is None:
            return
        self.store.save_body(self._current.id, self.editor.toPlainText())
        note = self.store.get(self._current.id)
        if note is not None:
            self._current = note
        self._refresh_title()
        if self.browser.isVisible():
            self._browser_fill()

    # ------------------------------------------------------------------ showing
    def summon(self) -> None:
        if self._current is None:          # first show only; after that, it's your note where you left it
            self._restore_last()
        self.show()
        self.raise_()
        self.activateWindow()
        self.editor.setFocus()
        self._center_on_cursor()

    def _center_on_cursor(self) -> None:
        pos = QGuiApplication.primaryScreen().availableGeometry().center() - self.rect().center()
        self.move(pos)

    # ------------------------------------------------------------------ formatting
    def _fmt_selection(self, before: str, after: str | None = None) -> None:
        after = before if after is None else after
        cursor = self.editor.textCursor()
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        selected = cursor.selectedText()
        if start != end:
            cursor.insertText(f"{before}{selected}{after}")
            cursor.setPosition(start + len(before) + len(selected))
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

    def _fmt_heading(self) -> None:
        self._set_heading(2)

    def _set_heading(self, level: int) -> None:
        cursor = self.editor.textCursor()
        block = cursor.block()
        text = re.sub(r"^#{1,6}\s*", "", block.text())
        prefix = "#" * level + " " if level else ""
        cursor.movePosition(cursor.MoveOperation.StartOfBlock)
        cursor.movePosition(cursor.MoveOperation.EndOfBlock, cursor.MoveMode.KeepAnchor)
        cursor.insertText(prefix + text)
        self.editor.setTextCursor(cursor)

    def _fmt_italic(self) -> None:
        self._fmt_selection("*")

    def _fmt_code(self) -> None:
        self._fmt_selection("`")

    def _fmt_link(self) -> None:
        cursor = self.editor.textCursor()
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        selected = cursor.selectedText()
        if start != end:
            cursor.insertText(f"[{selected}]()")
            cursor.setPosition(start + len(selected) + 3)   # inside the parens: [x](<here>)
        else:
            cursor.insertText("[]()")
            cursor.setPosition(start + 1)              # inside the brackets
        self.editor.setTextCursor(cursor)

    def _fmt_list(self) -> None:
        self._prefix_line("- ")

    def _fmt_checklist(self) -> None:
        self._prefix_line("- [ ] ")

    # ------------------------------------------------------------------ actions
    def _copy_all(self) -> None:
        if self._current is not None:
            QGuiApplication.clipboard().setText(self._current.body)

    def _pin_current(self) -> None:
        if self._current is None:
            return
        self.store.toggle_pin(self._current.id)

    def _duplicate_current(self) -> None:
        if self._current is None:
            return
        self._save_now()
        copy = self.store.duplicate(self._current.id)
        if copy is not None:
            self._open_note(copy.id)

    def _delete_current(self) -> None:
        if self._current is None:
            return
        current = self._current.id
        self.store.set_flag(current, trashed=True)
        self._current = None
        self._save_timer.stop()
        remaining = [n for n in self.store.view("all") if n.id != current]
        if remaining:
            self._open_note(max(remaining, key=lambda n: n.updated).id, push=False)
        else:
            self._new_note_internal(save_current=False)

    def _open_in_notes(self) -> None:
        if self._current is not None and callable(self.on_open_in_notes):
            self.on_open_in_notes(self._current.id, new=False)

    def _go(self, delta: int) -> None:
        if not self._hist:
            return
        target = min(max(0, self._hist_pos + delta), len(self._hist) - 1)
        if target == self._hist_pos:
            return
        self._hist_pos = target
        self._open_note(self._hist[target], push=False)

    def _run_action(self, action_id: str) -> None:
        {
            "new": self.new_note,
            "browse": self._toggle_browser,
            "duplicate": self._duplicate_current,
            "pin": self._pin_current,
            "copy_all": self._copy_all,
            "delete": self._delete_current,
            "open_in_notes": self._open_in_notes,
            "back": lambda: self._go(-1),
            "forward": lambda: self._go(1),
        }.get(action_id, lambda: None)()

    # ------------------------------------------------------------------ palette
    def _palette_action_rows(self):
        return list(filter_actions(self.palette.input.text()))

    def _palette_row_widget(self, action: str, label: str, shortcut: str, desc: str) -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(8)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(1)
        title = QLabel(label)
        title.setStyleSheet("font-size:13px;font-weight:600;")
        sub = QLabel(desc)
        sub.setStyleSheet("color:#9a9a9a;font-size:11px;")
        text.addWidget(title)
        text.addWidget(sub)
        lay.addLayout(text, 1)
        chip = QLabel(shortcut)
        chip.setObjectName("key")
        chip.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(chip)
        return row

    def _palette_fill(self, _text: str = "") -> None:
        self.palette.list.clear()
        for action, label, shortcut, desc in self._palette_action_rows():
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, action)
            item.setSizeHint(QSize(0, 46))
            self.palette.list.addItem(item)
            self.palette.list.setItemWidget(item, self._palette_row_widget(action, label, shortcut, desc))
        if self.palette.list.count():
            self.palette.list.setCurrentRow(0)

    def _palette_submit(self) -> None:
        item = self.palette.list.currentItem()
        if item is not None:
            self._palette_pick(item)

    def _palette_pick(self, item: QListWidgetItem) -> None:
        action = item.data(Qt.ItemDataRole.UserRole)
        self.palette.hide()
        if action:
            self._run_action(action)

    # ------------------------------------------------------------------ browser
    def _browser_notes(self):
        q = self.browser.input.text().strip().casefold()
        notes = self.store.view("all")
        if q:
            notes = [n for n in notes
                     if q in n.display_title.casefold() or q in n.body.casefold()]
        return sorted(notes, key=lambda n: -n.updated)[:MAX_RECENT]

    def _browser_row_widget(self, note: Note) -> QWidget:
        import html as _h
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(10, 6, 8, 6)
        lay.setSpacing(6)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(2)
        current = self._current is not None and note.id == self._current.id
        marker = QLabel("●")
        marker.setStyleSheet(f"color:{theme.ACCENT};font-size:10px;")
        marker.setFixedWidth(12)
        marker.hide() if not current else marker.show()
        title = QLabel(_h.escape(note.display_title))
        title.setStyleSheet("font-size:13px;font-weight:700;")
        sub = QLabel(f"{'Current · ' if current else ''}Opened {_ago(note.updated)} · {len(note.body)} characters")
        sub.setStyleSheet("color:#9a9a9a;font-size:11px;")
        text.addWidget(title)
        text.addWidget(sub)
        lay.addWidget(marker)
        lay.addLayout(text, 1)
        pin_btn = self._row_btn("pin", "Pin", lambda: self._toggle_pin_note(note.id))
        trash_btn = self._row_btn("trash", "Move to trash", lambda: self._trash_note(note.id))
        lay.addWidget(pin_btn)
        lay.addWidget(trash_btn)
        return row

    def _row_btn(self, glyph: str, tip: str, slot):
        btn = QPushButton()
        btn.setObjectName("rownbtn")
        btn.setIcon(icons.glyph(glyph, 14, theme.MUTED))
        btn.setIconSize(QSize(14, 14))
        btn.setFixedSize(26, 26)
        btn.setToolTip(tip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.clicked.connect(slot)
        return btn

    def _toggle_pin_note(self, note_id: str) -> None:
        self.store.toggle_pin(note_id)
        self._browser_fill()

    def _trash_note(self, note_id: str) -> None:
        self.store.set_flag(note_id, trashed=True)
        if self._current is not None and self._current.id == note_id:
            self._delete_current()
        else:
            self._browser_fill()

    def _browser_fill(self, _text: str = "") -> None:
        self.browser.list.clear()
        for note in self._browser_notes():
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, note.id)
            item.setSizeHint(QSize(0, 52))
            self.browser.list.addItem(item)
            self.browser.list.setItemWidget(item, self._browser_row_widget(note))
        if self.browser.list.count():
            self.browser.list.setCurrentRow(0)

    def _browser_submit(self) -> None:
        item = self.browser.list.currentItem()
        if item is not None:
            self._browser_pick(item)

    def _browser_pick(self, item: QListWidgetItem) -> None:
        note_id = item.data(Qt.ItemDataRole.UserRole)
        self.browser.hide()
        if note_id:
            self._open_note(note_id)

    # ------------------------------------------------------------------ toggles
    def _toggle_palette(self) -> None:
        if self.palette.isVisible():
            self.palette.hide()
            return
        self.browser.hide()
        self._palette_fill("")
        self.palette.show_plain(self._anchor(), 380)
        fade_in(self.palette, self.animate, 90)

    def _toggle_browser(self) -> None:
        if self.browser.isVisible():
            self.browser.hide()
            return
        self.palette.hide()
        self._browser_fill("")
        self.browser.show_plain(self._anchor(), 440, row_h=52)
        fade_in(self.browser, self.animate, 90)

    def _anchor(self) -> QPoint:
        return QPoint(14, 56)

    # ------------------------------------------------------------------ keys
    def keyPressEvent(self, e: QKeyEvent) -> None:
        mods, key = e.modifiers(), e.key()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        if key == Qt.Key.Key_Escape:
            if self.palette.isVisible():
                self.palette.hide()
            elif self.browser.isVisible():
                self.browser.hide()
            else:
                self.hide()
            return
        if ctrl and key == Qt.Key.Key_N:
            self.new_note(); return
        if ctrl and key == Qt.Key.Key_P and shift:
            self._pin_current(); return
        if ctrl and key == Qt.Key.Key_P:
            self._toggle_browser(); return
        if ctrl and key == Qt.Key.Key_K:
            self._toggle_palette(); return
        if ctrl and key == Qt.Key.Key_D:
            self._duplicate_current(); return
        if ctrl and key == Qt.Key.Key_O:
            self._open_in_notes(); return
        if ctrl and shift and key == Qt.Key.Key_C:
            self._copy_all(); return
        if ctrl and key == Qt.Key.Key_BracketLeft:
            self._go(-1); return
        if ctrl and key == Qt.Key.Key_BracketRight:
            self._go(1); return
        if key == Qt.Key.Key_Delete and not ctrl:
            self._delete_current(); return
        super().keyPressEvent(e)
