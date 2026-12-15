"""The always-on details column beside the launcher results.

This is the reference's right-hand pane: a large icon, the name and type, a short list of
actions (with the same keycaps the launcher uses), and the important metadata.  The floating
Ctrl+I panel still exists for a fuller view; this one is part of the launcher frame so the
selected row always has context.
"""
from __future__ import annotations

import os
from typing import Callable

from PySide6.QtCore import QEasingCurve, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..core.actions import ActionSpec, actions_for
from ..core.models import Kind, Result
from . import icons, theme
from .widgets import app_icon_pixmap

_ACTION_GLYPHS = {
    "open": "open", "run_admin": "shield", "reveal": "folder", "copy_path": "copy",
    "pin": "pin", "unpin": "pin", "remove_recent": "clock", "zip": "zip", "extract": "zip",
    "size": "chart", "dupes": "copy", "terminal": "terminal", "ai_summarize": "sparkle",
    "ai_explain": "sparkle", "ai_translate": "translate", "shortcut": "bolt",
    "open_in_vscode": "command", "open_in_terminal": "terminal", "copy_result": "copy",
    "switch_device": "volume", "focus_window": "apps", "more": "more",
}

_KIND_LABEL = {
    Kind.APP: "Application", Kind.FILE: "File", Kind.FOLDER: "Folder", Kind.CALC: "Calculator",
    Kind.WEB: "Web result", Kind.COMMAND: "Command", Kind.AI: "Gemini", Kind.CLIPBOARD: "Clipboard",
    Kind.INFO: "Information",
}


def _cap(text: str) -> QLabel:
    k = QLabel(text)
    k.setStyleSheet("background:rgba(255,255,255,0.075);border:1px solid rgba(255,255,255,0.05);"
                    "border-radius:4px;padding:0px 3px;font-size:9px;font-weight:600;color:#dedede;")
    k.setAlignment(Qt.AlignmentFlag.AlignCenter)
    k.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return k


class _ElideLabel(QLabel):
    """A label that shortens its text instead of forcing the details column wider."""

    def __init__(self, text: str, parent=None, mode: Qt.TextElideMode = Qt.TextElideMode.ElideRight):
        super().__init__(text, parent)
        self._full = text
        self._mode = mode
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setToolTip(text)

    def resizeEvent(self, e):
        fm = QFontMetrics(self.font())
        self.setText(fm.elidedText(self._full, self._mode, max(12, self.width())))
        super().resizeEvent(e)


def _shortcut_caps(shortcut: str) -> list[str]:
    if not shortcut:
        return []
    if shortcut == "⏎":
        return ["Enter"]
    if shortcut.endswith("⏎"):
        parts = [p for p in shortcut.split("+") if p and p != "⏎"]
        return [*parts, "Enter"]
    return [p for p in shortcut.split("+") if p]


class _HoverRow(QWidget):
    """A row that paints a rounded highlight under the cursor."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hover = False
        self._glow = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(100)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_glow)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)

    def _passthrough(self):
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def enterEvent(self, e):
        self._hover = True
        self._animate()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self._animate()
        super().leaveEvent(e)

    def _animate(self):
        target = 1.0 if self._hover else 0.0
        self._anim.stop()
        if abs(target - self._glow) < 0.01:
            self._glow = target
            self.update()
            return
        self._anim.setStartValue(self._glow)
        self._anim.setEndValue(target)
        self._anim.start()

    def _on_glow(self, value):
        self._glow = float(value)
        self.update()

    def paintEvent(self, e):
        if self._glow > 0.01:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.qcolor("TEXT", int(16 * self._glow)))
            p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 7, 7)
            p.end()
        super().paintEvent(e)


class _ActionRow(_HoverRow):
    activated = Signal(str)

    def __init__(self, spec: ActionSpec, parent=None, glyph_name: str | None = None):
        super().__init__(parent)
        self.action_id = spec.id
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(31)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 3, 4, 3)
        lay.setSpacing(5)
        glyph = QLabel()
        glyph.setPixmap(icons.glyph(glyph_name or _ACTION_GLYPHS.get(spec.id, "more"), 16, theme.MUTED))
        glyph.setFixedWidth(18)
        label = _ElideLabel(spec.label)
        label.setStyleSheet(f"color:{theme.TEXT};font-size:12px;")
        lay.addWidget(glyph)
        lay.addWidget(label, 1)
        for text in _shortcut_caps(spec.shortcut):
            lay.addWidget(_cap(text))
        self._passthrough()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.activated.emit(self.action_id)
        super().mouseReleaseEvent(e)


class _MetaRow(QWidget):
    """One Information line: a muted label on the left, the value on the right."""

    def __init__(self, key: str, value: str, parent=None, mode: Qt.TextElideMode = Qt.TextElideMode.ElideRight):
        super().__init__(parent)
        self.setFixedHeight(25)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(12)
        a = QLabel(key)
        a.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        b = _ElideLabel(value, mode=mode)
        b.setStyleSheet(f"color:{theme.TEXT};font-size:11px;")
        b.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(a)
        lay.addStretch()
        lay.addWidget(b, 1)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)


class ResultDetailsPane(QWidget):
    """The launcher's right column."""

    WIDTH = 310

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(self.WIDTH)
        self.on_action: Callable[[str], None] | None = None
        self._key: tuple | None = None

        # The pane is exactly as tall as the results list, so a very long title or a file
        # with every metadata row could over-constrain the column. A frameless scroll area
        # keeps the normal layout unchanged but never clips an action.
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setStyleSheet(
            "QScrollArea{background:transparent;border:none;}"
            "QScrollArea>QWidget>QWidget{background:transparent;}"
            # A slightly stronger handle than the global scrollbar: the details column is
            # narrow, so the 4 px default all but disappears against the dark panel.
            "QScrollBar:vertical{width:10px;background:transparent;margin:4px 2px;}"
            "QScrollBar::handle:vertical{background:rgba(255,255,255,0.24);border-radius:3px;min-height:32px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}"
            "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent;}")
        shell.addWidget(self._scroll)

        self._body = QWidget()
        self._body.setStyleSheet("background:transparent;")
        self._scroll.setWidget(self._body)
        self._lay = QVBoxLayout(self._body)
        self._lay.setContentsMargins(22, 22, 22, 12)
        self._lay.setSpacing(0)
        self._empty()

    # ------------------------------------------------------------------ painting
    def _clear(self):
        while self._lay.count():
            item = self._lay.takeAt(0)
            if item.widget():
                widget = item.widget()
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
            elif item.layout():
                self._drop_layout(item.layout())

    @staticmethod
    def _drop_layout(layout):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                widget = item.widget()
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
            elif item.layout():
                ResultDetailsPane._drop_layout(item.layout())

    def _empty(self):
        self._clear()
        self._key = None
        self._lay.addStretch(1)
        mark = QLabel()
        mark.setPixmap(icons.glyph("mark", 42, theme.ACCENT))
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel("Select something")
        title.setStyleSheet(f"color:{theme.TEXT};font-size:14px;font-weight:600;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint = QLabel("Details show up here.")
        hint.setObjectName("muted")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lay.addWidget(mark)
        self._lay.addSpacing(10)
        self._lay.addWidget(title)
        self._lay.addWidget(hint)
        self._lay.addStretch(2)
        self._scroll.verticalScrollBar().setValue(0)

    # ------------------------------------------------------------------ content
    @staticmethod
    def _kind_label(r: Result) -> str:
        if r.kind is Kind.APP:
            return {"Store app": "Store application (MSIX)"}.get(r.badge, r.badge or "Application")
        if r.kind is Kind.FILE:
            ext = os.path.splitext(r.target)[1].lstrip(".").upper()
            return f"{ext} document" if ext and len(ext) <= 5 else "File"
        if r.kind is Kind.FOLDER:
            return "Folder"
        return _KIND_LABEL.get(r.kind, "Result")

    def fill(self, r: Result, *, pinned: bool, is_recent: bool, uses: tuple[int, str] = (0, "")):
        if r is None:
            if self._key is not None:
                self._empty()
            return
        key = (r.id, pinned, is_recent)
        if key == self._key:
            return
        self._key = key
        self._clear()

        icon = QLabel()
        icon.setPixmap(app_icon_pixmap(r, 64))
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setFixedHeight(66)
        title = QLabel(r.title)
        title.setStyleSheet("font-size:18px;font-weight:700;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setWordWrap(True)
        subtitle = QLabel(self._kind_label(r))
        subtitle.setStyleSheet(f"color:{theme.MUTED};font-size:11px;")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lay.addWidget(icon)
        self._lay.addSpacing(6)
        self._lay.addWidget(title)
        self._lay.addWidget(subtitle)
        self._lay.addSpacing(10)

        actions = actions_for(r, pinned=pinned, is_recent=is_recent)
        if r.kind is Kind.CALC:
            actions = [ActionSpec("copy_result", "Copy result", "⏎")]
        shown = actions[:6]
        for spec in shown:
            row = _ActionRow(spec, glyph_name="sparkle" if r.kind is Kind.AI and spec.id == "open" else None)
            row.activated.connect(self._activate)
            self._lay.addWidget(row)
        if len(actions) > len(shown):
            more = ActionSpec("more", "More actions", "Ctrl+K")
            row = _ActionRow(more)
            row.activated.connect(self._activate)
            self._lay.addWidget(row)

        meta = self._metadata(r)
        if meta:
            line = QWidget()
            line.setFixedHeight(1)
            line.setStyleSheet("background:rgba(255,255,255,0.07);")
            self._lay.addSpacing(8)
            self._lay.addWidget(line)
            self._lay.addSpacing(7)
            for key_text, value in meta:
                self._lay.addWidget(_MetaRow(
                    key_text, value,
                    mode=Qt.TextElideMode.ElideMiddle if key_text == "Path" else Qt.TextElideMode.ElideRight))
        self._lay.addStretch(1)
        self._scroll.verticalScrollBar().setValue(0)

    def _metadata(self, r: Result) -> list[tuple[str, str]]:
        d = r.details
        path = d.get("Path") or (r.target if r.kind in (Kind.APP, Kind.FILE, Kind.FOLDER) else "")
        out: list[tuple[str, str]] = []
        if path:
            out.append(("Path", path))
        if d.get("Version"):
            out.append(("Version", str(d["Version"])))
        if d.get("Size"):
            out.append(("Size", str(d["Size"])))
        if d.get("Modified"):
            out.append(("Modified", str(d["Modified"])))
        out.append(("Type", self._kind_label(r)))
        return out[:5]

    def _activate(self, action_id: str):
        if callable(self.on_action):
            self.on_action(action_id)
