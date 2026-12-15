"""The calculator window: a keypad, live algebra, and sums typed as words.

It reuses the same safe evaluator the `/` search row uses (`plugins.calculator`), so
`2^10`, `sqrt(2)` and `five times three` all work here exactly as they do in the
search field. The result is previewed as you type; Enter commits it to the history
strip and copies nothing until you ask.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout, QWidget)

from ..core import calcwords
from ..plugins.calculator import CalcError, evaluate, format_number
from . import theme
from .glass import RADIUS
from .panel_anim import make_movable, slide_in
from .placement import quicklook_position
from .widgets import panel_paint

WIDTH = 330
# Five columns: the keypad reads left to right the way a hand calculator does.
_KEYS: tuple[tuple[str, ...], ...] = (
    ("C", "(", ")", "⌫", "÷"),
    ("7", "8", "9", "%", "×"),
    ("4", "5", "6", "√", "−"),
    ("1", "2", "3", "^", "+"),
    ("0", ".", "pi", "=", "="),
)
_ACCENT = {"=", "+", "−", "×", "÷"}          # the keys you reach for most


class CalculatorPanel(QWidget):
    """A small always-on-top calculator, opened from the launcher or its own key."""

    def __init__(self, parent=None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint)   # independent top-level window
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(WIDTH)
        self.setWindowTitle("Calculator - AI PC Assistant")
        self.setStyleSheet(theme.QSS)
        self.animate = True
        self.on_copy = None                  # set by the launcher: copy the shown result
        self._history: list[str] = []
        self._build()

    # ------------------------------------------------------------------ build
    def _build(self):
        root = QVBoxLayout(self); root.setContentsMargins(0, 0, 0, 0)
        body = QWidget(self)
        root.addWidget(body)
        lay = QVBoxLayout(body); lay.setContentsMargins(14, 12, 14, 12); lay.setSpacing(8)

        head_w = QWidget(); head = QHBoxLayout(head_w); head.setContentsMargins(0, 0, 0, 0); head.setSpacing(6)
        title = QLabel("Calculator"); title.setObjectName("muted")
        head.addWidget(title); head.addStretch(1)
        self.copy_btn = QPushButton("Copy"); self.copy_btn.setObjectName("quicktool")
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy)
        close = QPushButton("✕"); close.setObjectName("iconbtn")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(self.hide)
        head.addWidget(self.copy_btn); head.addWidget(close)
        lay.addWidget(head_w)
        make_movable(self, [head_w])

        self.history = QLabel(""); self.history.setObjectName("muted")
        self.history.setCursor(Qt.CursorShape.PointingHandCursor)
        self.history.setToolTip("Your last calculation — click to put it back")
        self.history.mousePressEvent = lambda _e: self._restore()
        lay.addWidget(self.history)

        self.field = QLineEdit()
        self.field.setPlaceholderText("5 × 3, or five times three")
        self.field.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.field.setStyleSheet(theme.css(
            "QLineEdit { background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.08);"
            " border-radius: 10px; padding: 10px 12px; font-size: 20px; }"))
        self.field.textChanged.connect(self._preview)
        self.field.returnPressed.connect(self._commit)
        lay.addWidget(self.field)

        self.result = QLabel("")
        self.result.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.result.setStyleSheet(theme.css("QLabel { font-size: 26px; font-weight: 600; }"))
        self.result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.result)

        line = QFrame(); line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet(theme.css("QFrame { color: rgba(255,255,255,0.08); }"))
        lay.addWidget(line)

        pad = QGridLayout(); pad.setSpacing(6)
        for row, keys in enumerate(_KEYS):
            for col, key in enumerate(keys):
                if row == 4 and col == 4:               # "=" already spans the last two cells
                    continue
                btn = self._key(key)
                span = 2 if key == "=" else 1
                pad.addWidget(btn, row, col, 1, span)
        lay.addLayout(pad)

    def _key(self, key: str) -> QPushButton:
        b = QPushButton(key)
        b.setFixedHeight(34)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)     # typing must stay in the field
        weight = " font-weight: 600;" if key in _ACCENT else ""
        bg = "rgba(255,255,255,0.14)" if key == "=" else "rgba(255,255,255,0.055)"
        b.setStyleSheet(theme.css(
            f"QPushButton {{ background: {bg}; border: 1px solid rgba(255,255,255,0.07);"
            f" border-radius: 8px; font-size: 14px;{weight} }}"
            "QPushButton:hover { background: rgba(255,255,255,0.16); }"
            "QPushButton:pressed { background: rgba(255,255,255,0.24); }"))
        b.clicked.connect(lambda _=False, k=key: self._press(k))
        return b

    # ------------------------------------------------------------------ keys
    def _press(self, key: str) -> None:
        if key == "C":
            self.field.clear()
        elif key == "⌫":
            text = self.field.text()
            self.field.setText(text[:-1]); self.field.setCursorPosition(len(self.field.text()))
        elif key == "=":
            self._commit()
            return
        elif key in ("√", "pi"):
            insert = "sqrt(" if key == "√" else "pi"
            self.field.insert(insert)
        else:
            self.field.insert(key)
        self.field.setFocus()

    def _expression(self) -> str:
        """What the field means: symbols as typed, or the sum when it is written in words."""
        text = self.field.text().strip()
        return calcwords.to_expression(text) or text

    def _value(self) -> str:
        expr = self._expression()
        if not expr:
            return ""
        try:
            return format_number(evaluate(expr))
        except CalcError:
            return ""

    def _preview(self, _text: str = "") -> None:
        value = self._value()
        # An empty preview is a dot, not a blank gap: the window must not resize as you type.
        self.result.setText(value or "·")
        self.result.setStyleSheet(theme.css(
            "QLabel { font-size: 26px; font-weight: 600; }" if value
            else "QLabel { font-size: 26px; font-weight: 600; color: rgba(255,255,255,0.25); }"))

    def _commit(self) -> None:
        value = self._value()
        if not value:
            return
        typed = self.field.text().strip()
        self._history.insert(0, f"{typed} = {value}")
        del self._history[8:]                          # the strip is a memory, not a log
        self.history.setText(self._history[0])
        self.field.setText(value); self.field.setCursorPosition(len(value))

    def _restore(self) -> None:
        if not self._history:
            return
        self.field.setText(self._history[0].split(" = ")[0])
        self.field.setFocus()

    def _copy(self) -> None:
        value = self._value() or self.field.text()
        QGuiApplication.clipboard().setText(value)
        if callable(self.on_copy):
            self.on_copy(value)

    # ------------------------------------------------------------------ show
    def paintEvent(self, _e):
        panel_paint(self, None, "solid", RADIUS)

    def show_at(self, anchor: QRect | None = None, seed: str = "") -> None:
        """Open under the launcher (or wherever `anchor` says), optionally with a sum waiting.

        Already open: just raise it where it is — an independent window keeps
        the place (and size) the user put it.
        """
        self._preview()
        if self.isVisible():
            self.raise_(); self.activateWindow(); self.field.setFocus()
            if seed:
                self.field.setText(seed); self.field.selectAll()
            return
        self.adjustSize()
        screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect(0, 0, 1280, 800)
        slide_in(self, quicklook_position(anchor or avail, self.size(), avail),
                 self.animate, dy=8, duration=140)
        self.show(); self.raise_(); self.activateWindow()
        self.field.setFocus()
        if seed:
            self.field.setText(seed)
            self.field.selectAll()
        else:
            self.field.selectAll()

    def keyPressEvent(self, event):                      # Esc closes the window
        if event.key() == Qt.Key.Key_Escape:
            self.hide(); return
        super().keyPressEvent(event)
