"""Confirmation and shortcut dialogs.

The "Run anyway" prompt deliberately has **no parent**: it is its own always-on-top window, centred
over the launcher, so it can never end up behind the launcher's always-on-top panel.
"""
from __future__ import annotations

import ntpath

from PySide6.QtCore import QEasingCurve, QRect, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit, QPushButton,
                               QVBoxLayout)

from ..core.hotkeys import HotkeyError, normalize, parse_hotkey
from ..core.launch_policy import LaunchDecision
from ..core.models import ActionType, Kind, Result
from . import icons, theme


def _fade_in(window: QDialog, duration: int = 150) -> None:
    """A quick fade so the dialog settles in instead of popping."""
    start = 0.0
    window.setWindowOpacity(start)
    anim = QVariantAnimation(window)
    anim.setDuration(duration)
    anim.setStartValue(start)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)
    anim.valueChanged.connect(lambda v: window.setWindowOpacity(max(0.0, min(1.0, float(v)))))
    anim.finished.connect(lambda: window.setWindowOpacity(1.0))
    window._fade_anim = anim
    anim.start()


class ConfirmRunDialog(QDialog):
    def __init__(self, result: Result, decision: LaunchDecision, parent=None):
        super().__init__(None)
        self._anchor = parent
        cmd = result.kind is Kind.COMMAND
        heading = f"{result.title}?" if cmd else "Run this file?"
        self.setWindowTitle(heading)
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self.setMinimumWidth(470)

        head = QHBoxLayout()
        icon = QLabel(); icon.setPixmap(icons.glyph("warning", 34, theme.FOLDER))
        title = QLabel(heading); title.setStyleSheet("font-size:18px;font-weight:700;")
        head.addWidget(icon); head.addSpacing(8); head.addWidget(title); head.addStretch()

        name = QLabel(result.title if cmd else (ntpath.basename(result.target) or result.target))
        name.setStyleSheet("font-size:15px;font-weight:600;"); name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if cmd and result.action.value == "run_command":
            path = QLabel(result.target)          # the exact command line that will run
        else:
            path = QLabel(result.subtitle if cmd else result.target)
        path.setObjectName("path"); path.setWordWrap(True)
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        why = QLabel(self._why_text(result, decision))
        why.setWordWrap(True); why.setObjectName("muted")

        self.cancel = QPushButton("Cancel"); self.cancel.setObjectName("primary")
        self.run = QPushButton(result.details.get("confirm_label", "Continue") if cmd else "Run Anyway"); self.run.setObjectName("danger")
        for b in (self.cancel, self.run):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel.setDefault(True); self.cancel.setAutoDefault(True); self.run.setAutoDefault(False)
        self.cancel.clicked.connect(self.reject)
        self.run.clicked.connect(self.accept)

        btns = QHBoxLayout(); btns.addStretch(); btns.addWidget(self.run); btns.addWidget(self.cancel)
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 22, 24, 20); lay.setSpacing(10)
        lay.addLayout(head); lay.addSpacing(4); lay.addWidget(name); lay.addWidget(path)
        lay.addSpacing(4); lay.addWidget(why); lay.addSpacing(12); lay.addLayout(btns)
        self.cancel.setFocus()

    @staticmethod
    def _why_text(result: Result, decision: LaunchDecision) -> str:
        """One clear sentence explaining why the launcher is asking."""
        reason = (decision.reason or "").strip().rstrip(".")
        if "administrator" in reason.lower():
            return "You asked to run this as administrator, which gives it full control of your PC."
        if result.action == ActionType.RUN_COMMAND:
            return "This command runs on your PC with your permissions. Read the line before you continue."
        if reason.startswith("."):                        # ".exe files can run code"
            head, _, tail = reason.partition(" ")
            reason = head.lstrip(".").upper() + (f" {tail}" if tail else "")
        elif reason:
            reason = reason[0].upper() + reason[1:]
        if result.kind is Kind.COMMAND:
            if result.target == "empty_recycle_bin":
                return "This can't be undone."
            return "Unsaved work in your open apps may be lost."
        if not reason:
            return "Running it can change your system. Only continue if you trust where it came from."
        return f"{reason}. Running it can change your system. Only continue if you trust where it came from."

    def show_over(self, anchor: QRect | None = None) -> None:
        """Centre on the launcher (or the screen under the mouse) and come to the front."""
        rect = anchor if anchor is not None and anchor.isValid() else None
        if rect is None and self._anchor is not None and hasattr(self._anchor, "geometry"):
            rect = self._anchor.geometry()
        if rect is None:
            scr = QGuiApplication.screenAt(self.cursor().pos()) or QGuiApplication.primaryScreen()
            rect = scr.availableGeometry()
        self.adjustSize()
        x = rect.center().x() - self.width() // 2
        y = rect.center().y() - self.height() // 2
        self.move(x, y)
        self.raise_(); self.activateWindow()

    def showEvent(self, event):
        self.show_over()
        _fade_in(self)
        super().showEvent(event)


class ShortcutDialog(QDialog):
    """Assign one global hotkey to an app (Raycast-style "Assign Hotkey")."""

    def __init__(self, name: str, target: str, existing: str = "", parent=None):
        super().__init__(None)
        self.setWindowTitle("Assign a shortcut")
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(440)
        self.name, self.target = name, target

        head = QHBoxLayout()
        icon = QLabel(); icon.setPixmap(icons.glyph("bolt", 30, theme.ACCENT))
        title = QLabel("Assign a shortcut"); title.setStyleSheet("font-size:17px;font-weight:700;")
        head.addWidget(icon); head.addSpacing(8); head.addWidget(title); head.addStretch()

        app = QLabel(name); app.setStyleSheet("font-size:14px;font-weight:600;")
        path = QLabel(target); path.setObjectName("path"); path.setWordWrap(True)
        self.keys = QKeySequenceEdit(QKeySequence(existing) if existing else QKeySequence())
        self.keys.setMaximumSequenceLength(1)
        self.keys.setToolTip("Press the combination that should launch this app.")
        self.msg = QLabel("The launcher stays closed; the app opens instantly."); self.msg.setObjectName("muted")
        self.msg.setWordWrap(True)

        cancel = QPushButton("Cancel"); cancel.setObjectName("secondary")
        save = QPushButton("Save shortcut"); save.setObjectName("primary"); save.setDefault(True)
        cancel.clicked.connect(self.reject); save.clicked.connect(self._accept)
        btns = QHBoxLayout(); btns.addStretch(); btns.addWidget(cancel); btns.addWidget(save)
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 18); lay.setSpacing(9)
        lay.addLayout(head); lay.addWidget(app); lay.addWidget(path); lay.addSpacing(4)
        lay.addWidget(QLabel("Shortcut")); lay.addWidget(self.keys); lay.addWidget(self.msg)
        lay.addSpacing(6); lay.addLayout(btns)
        self._hotkey = existing

    def _accept(self):
        from .settings_dialog import qt_to_spec
        spec = qt_to_spec(self.keys.keySequence()).strip()
        if not spec:
            self.msg.setText("Press a key combination first."); self.msg.setStyleSheet(f"color:{theme.FOLDER};")
            return
        try:
            spec = normalize(spec); parse_hotkey(spec)
        except HotkeyError as e:
            self.msg.setText(f"⚠ {e}"); self.msg.setStyleSheet("color:#ff8f86;")
            return
        self._hotkey = spec
        super().accept()

    @property
    def hotkey(self) -> str:
        return self._hotkey

    def showEvent(self, event):
        scr = QGuiApplication.screenAt(self.cursor().pos()) or QGuiApplication.primaryScreen()
        avail = scr.availableGeometry()
        self.adjustSize()
        self.move(avail.center().x() - self.width() // 2, avail.center().y() - self.height() // 2)
        self.raise_(); self.activateWindow()
        _fade_in(self, 130)
        QTimer.singleShot(0, self.keys.setFocus)
        super().showEvent(event)
