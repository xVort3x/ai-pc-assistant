"""The translator window: two panes, a language on each, Google Translate in between.

The shape follows the page everyone already knows — the language you are reading on the
left, the one you want on the right, a swap arrow between them, and a live translation as
you type. Google is the engine; `on_translate` is asked for the text and `set_result` /
`set_error` report back, so a slow network call never blocks typing.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QPlainTextEdit,
                               QPushButton, QVBoxLayout, QWidget)

from ..core.translate import LANGUAGES, looks_english
from . import icons, theme
from .glass import RADIUS
from .panel_anim import make_movable, slide_in
from .placement import quicklook_position
from .widgets import panel_paint

WIDTH, HEIGHT = 780, 460
MAX_CHARS = 5000                       # Google's own limit for one request
AUTO = "auto"
_CODES = {name: code for name, code in LANGUAGES}
_NAMES = {code: name for name, code in LANGUAGES}
# The default target language is English: whatever the source, text comes back
# in English unless the user picks otherwise.
DEFAULT_TARGET = "English"


class _Pane(QWidget):
    """One side: a language selector on top, the text under it, a counter along the bottom."""

    def __init__(self, placeholder: str, editable: bool, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(6)
        self.box = QPlainTextEdit()
        self.box.setPlaceholderText(placeholder)
        self.box.setReadOnly(not editable)
        self.box.setFrameShape(QFrame.Shape.NoFrame)
        self.box.setStyleSheet(theme.css(
            "QPlainTextEdit { background: rgba(255,255,255,0.035); border: 1px solid rgba(255,255,255,0.07);"
            " border-radius: 10px; padding: 10px; font-size: 15px; }"))
        lay.addWidget(self.box, 1)
        self.status = QLabel(""); self.status.setObjectName("muted")
        self.status.setStyleSheet("font-size: 11px;")
        lay.addWidget(self.status)


class TranslatePanel(QWidget):
    """The translator window. Made on first use; the launcher wires the callbacks."""

    def __init__(self, parent=None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint)   # independent top-level window
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Translator - AI PC Assistant")
        self.setStyleSheet(theme.QSS)
        self.animate = True
        self.on_translate = None          # (text, source_code, target_code) -> the engine
        self.on_copy = None
        self.on_ask_gemini = None         # (text, source_name, target_name) -> the fallback
        self._detected = ""
        self._busy = False
        self._editing = False             # set while programmatically swapping text
        self._timer = QTimer(self); self._timer.setSingleShot(True); self._timer.setInterval(420)
        self._timer.timeout.connect(self._request)
        self._build()

    # ------------------------------------------------------------------ build
    def _build(self):
        root = QVBoxLayout(self); root.setContentsMargins(0, 0, 0, 0)
        body = QWidget(self); root.addWidget(body)
        lay = QVBoxLayout(body); lay.setContentsMargins(16, 12, 16, 12); lay.setSpacing(10)

        head_w = QWidget(); head = QHBoxLayout(head_w); head.setContentsMargins(0, 0, 0, 0); head.setSpacing(8)
        title = QLabel("Translate"); title.setStyleSheet(theme.css("QLabel { font-size: 14px; font-weight: 600; }"))
        self.engine_lab = QLabel("Google Translate"); self.engine_lab.setObjectName("muted")
        head.addWidget(title); head.addWidget(self.engine_lab); head.addStretch()
        close = QPushButton("✕"); close.setObjectName("iconbtn")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(self.hide)
        head.addWidget(close)
        lay.addWidget(head_w)
        make_movable(self, [head_w], grip=True)

        # ---- the two language bars, with the swap arrow between them
        bars = QHBoxLayout(); bars.setSpacing(8)
        self.src_combo = self._combo(auto=True)
        self.dst_combo = self._combo(auto=False)
        self.swap_btn = QPushButton("⇄")
        self.swap_btn.setObjectName("iconbtn")
        self.swap_btn.setStyleSheet(theme.css("QPushButton { font-size: 15px; padding: 4px 8px; }"))
        self.swap_btn.setToolTip("Swap the two languages")
        self.swap_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.swap_btn.clicked.connect(self._swap)
        bars.addWidget(self.src_combo, 1)
        bars.addWidget(self.swap_btn)
        bars.addWidget(self.dst_combo, 1)
        lay.addLayout(bars)

        # ---- the text, side by side
        panes = QHBoxLayout(); panes.setSpacing(10)
        self.left = _Pane("Type or paste the text to translate", True)
        self.right = _Pane("Translation", False)
        panes.addWidget(self.left, 1); panes.addWidget(self.right, 1)
        lay.addLayout(panes, 1)
        self.left.box.textChanged.connect(self._typed)

        # ---- the action row, in the order the reference puts it
        acts = QHBoxLayout(); acts.setSpacing(6)
        self.ask_btn = QPushButton("Ask Gemini"); self.ask_btn.setObjectName("quicktool")
        self.ask_btn.setToolTip("Fall back to Gemini when Google cannot answer")
        self.ask_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ask_btn.clicked.connect(self._ask_gemini)
        self.clear_btn = QPushButton("Clear"); self.clear_btn.setObjectName("quicktool")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.clicked.connect(self._clear)
        self.copy_btn = QPushButton(" Copy"); self.copy_btn.setObjectName("secondary")
        self.copy_btn.setIcon(icons.glyph("copy", 14, theme.MUTED))
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy)
        self.speak_btn = QPushButton(); self.speak_btn.setObjectName("iconbtn")
        self.speak_btn.setIcon(icons.glyph("volume_up", 15, theme.MUTED))
        self.speak_btn.setToolTip("Read the translation aloud")
        self.speak_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.speak_btn.clicked.connect(self._speak)
        acts.addWidget(self.ask_btn); acts.addWidget(self.clear_btn); acts.addStretch()
        acts.addWidget(self.copy_btn); acts.addWidget(self.speak_btn)
        lay.addLayout(acts)

        self.setMinimumWidth(WIDTH)

    def _combo(self, auto: bool) -> QComboBox:
        c = QComboBox()
        c.setCursor(Qt.CursorShape.PointingHandCursor)
        if auto:
            c.addItem("Detect language", AUTO)
        for name, code in LANGUAGES:
            c.addItem(name, code)
        c.setCurrentIndex(c.findData(AUTO if auto else _CODES.get(DEFAULT_TARGET, "en")))
        c.currentIndexChanged.connect(self._language_changed)
        return c

    # ------------------------------------------------------------------ text in
    def _typed(self) -> None:
        if self._editing:
            return
        n = len(self.left.box.toPlainText())
        self.left.status.setText(f"{n}/{MAX_CHARS}" if n else "")
        self._timer.start()
        if n > MAX_CHARS:
            self.left.status.setText(f"{n}/{MAX_CHARS} — the first {MAX_CHARS} are sent")

    def _request(self) -> None:
        text = self.left.box.toPlainText().strip()[:MAX_CHARS]
        if not text or not callable(self.on_translate):
            self.right.box.clear(); self.right.status.setText("")
            return
        self._busy = True
        self.right.status.setText("Translating…")
        self.on_translate(text, self.src_combo.currentData(),
                          self.dst_combo.currentData() or "en")

    def _language_changed(self, _i=None) -> None:
        self._timer.start()                # re-translate the same text into the new language

    # ------------------------------------------------------------------ text out
    def set_result(self, text: str, detected: str = "") -> None:
        """The engine answered: show it, and say which language it thinks the source was."""
        self._busy = False
        self._detected = detected or ""
        self.right.box.setPlainText(text)
        self.right.box.verticalScrollBar().setValue(0)
        self.right.status.setText(self._source_note())

    def set_error(self, message: str) -> None:
        self._busy = False
        self.right.box.setPlainText("")
        self.right.status.setText(message)

    def _source_note(self) -> str:
        src = self.src_combo.currentData()
        if src == AUTO and self._detected:
            return f"Detected: {_NAMES.get(self._detected, self._detected)}"
        return ""

    # ------------------------------------------------------------------ actions
    def _copy(self) -> None:
        text = self.right.box.toPlainText()
        if not text:
            return
        QGuiApplication.clipboard().setText(text)
        if callable(self.on_copy):
            self.on_copy(text)

    def _clear(self) -> None:
        self.left.box.clear(); self.right.box.clear()
        self.right.status.setText(""); self.left.status.setText("")
        self.left.box.setFocus()

    def _swap(self) -> None:
        """Exchange the two languages, and the two texts when there is a translation."""
        src, dst = self.src_combo.currentData(), self.dst_combo.currentData()
        if src == AUTO:                        # "detect" cannot be a target: use what was found
            src = self._detected or "en"
        self.src_combo.setCurrentIndex(self.src_combo.findData(dst))
        self.dst_combo.setCurrentIndex(self.dst_combo.findData(src))
        self._editing = True
        try:
            translated = self.right.box.toPlainText()
            if translated:
                self.left.box.setPlainText(translated)
        finally:
            self._editing = False
        self._request()

    def _ask_gemini(self) -> None:
        text = self.left.box.toPlainText().strip()
        if text and callable(self.on_ask_gemini):
            self.on_ask_gemini(text, self._source_name(), self._target_name())

    def _source_name(self) -> str:
        code = self.src_combo.currentData()
        if code == AUTO:
            return _NAMES.get(self._detected, "")
        return _NAMES.get(code, self.src_combo.currentText())

    def _target_name(self) -> str:
        return _NAMES.get(self.dst_combo.currentData(), self.dst_combo.currentText())

    def _speak(self) -> None:
        """Read the translation with the Windows speech voice (when there is one)."""
        text = (self.right.box.toPlainText() or "").strip()
        if not text:
            return
        import os
        import subprocess
        import sys
        import tempfile
        if sys.platform != "win32":
            return
        try:
            # The text goes through a file, so it never ends up in the command line.
            handle, path = tempfile.mkstemp(prefix="pcassistant-say-", suffix=".txt")
            with os.fdopen(handle, "w", encoding="utf-8") as fh:
                fh.write(text)
            script = ("Add-Type -AssemblyName System.Speech; "
                      "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                      "$s.Speak([IO.File]::ReadAllText($env:PCASSIST_SAY))")
            subprocess.Popen(["powershell.exe", "-NoProfile", "-Command", script],
                             env=dict(os.environ, PCASSIST_SAY=path),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception:
            pass

    # ------------------------------------------------------------------ show
    def paintEvent(self, _e):
        panel_paint(self, None, "solid", RADIUS)

    def show_panel(self, anchor: QRect | None = None, seed: str = "", target: str = "") -> None:
        """Open under the launcher with `seed` waiting, and translate it straight away."""
        if seed:
            self._editing = True
            self.left.box.setPlainText(seed)
            self._editing = False
            self.src_combo.setCurrentIndex(0)                     # Detect language
            code = _CODES.get(target) or _CODES.get(
                DEFAULT_TARGET if looks_english(seed) else "English", "en")
            self.dst_combo.setCurrentIndex(self.dst_combo.findData(code))
        if self.isVisible():
            self.raise_(); self.activateWindow()
            self.left.box.setFocus()
            if seed:
                self._request()
            return
        self.adjustSize()
        self.resize(WIDTH, HEIGHT)
        screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect(0, 0, 1280, 800)
        slide_in(self, quicklook_position(anchor or avail, self.size(), avail),
                 self.animate, dy=8, duration=140)
        self.show(); self.raise_(); self.activateWindow()
        self.left.box.setFocus()
        if seed:
            self._request()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide(); return
        super().keyPressEvent(event)
