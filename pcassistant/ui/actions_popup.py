"""Ctrl+K action menu. A child overlay of the launcher; the search box keeps keyboard focus
and the launcher forwards Up/Down/Enter/Esc here, so it behaves like a menu without stealing focus."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core.actions import ActionSpec
from . import theme
from .panel_anim import pop_in


class _Row(QWidget):
    def __init__(self, spec: ActionSpec):
        super().__init__()
        self.spec, self.active, self._hover = spec, False, False
        self._glow = 0.0
        self._glow_anim = QVariantAnimation(self)
        self._glow_anim.setDuration(100)
        self._glow_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glow_anim.valueChanged.connect(self._on_glow)
        h = QHBoxLayout(self); h.setContentsMargins(10, 4, 10, 4); h.setSpacing(8)
        self.label = QLabel(spec.label)
        self.label.setStyleSheet(f"color:{theme.TEXT};font-size:12px;")
        if spec.shortcut in ("⏎", "Enter"):
            k = QLabel("Enter"); k.setObjectName("key")
            k.setToolTip("Enter")
        else:
            k = QLabel(spec.shortcut); k.setObjectName("key")
        h.addWidget(self.label); h.addStretch(); h.addWidget(k)

    def set_active(self, on: bool):
        self.active = on; self._animate_glow()

    def enterEvent(self, e):
        self._hover = True; self._animate_glow(); super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False; self._animate_glow(); super().leaveEvent(e)

    def _animate_glow(self):
        target = 1.0 if (self.active or self._hover) else 0.0
        self._glow_anim.stop()
        if abs(target - self._glow) < 0.01:
            self._glow = target; self.update(); return
        self._glow_anim.setStartValue(self._glow); self._glow_anim.setEndValue(target)
        self._glow_anim.start()

    def _on_glow(self, v):
        self._glow = float(v); self.update()

    def paintEvent(self, _e):
        if self._glow > 0.01:
            p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
            alpha = int((78 if self.active else 34) * self._glow)
            p.setBrush(theme.qcolor("SELECT", alpha)); p.setPen(QPen(theme.qcolor("ACCENT", 26), 1))
            p.drawRoundedRect(self.rect().adjusted(2, 1, -2, -1), 8, 8)


class ActionsPopup(QFrame):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFixedWidth(268)
        self._lay = QVBoxLayout(self); self._lay.setContentsMargins(8, 8, 8, 8); self._lay.setSpacing(1)
        self._rows: list[_Row] = []; self._i = 0
        self.hide()

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(1, 1, -1, -1)
        p.setBrush(QColor(theme.PANEL_TOP)); p.setPen(QPen(theme.qcolor("BORDER", 60), 1)); p.drawRoundedRect(r, 12, 12)

    def open_with(self, specs: list[ActionSpec]) -> bool:
        while self._lay.count():
            it = self._lay.takeAt(0)
            if it.widget():
                w = it.widget(); w.hide(); w.setParent(None); w.deleteLater()
        self._rows = [_Row(s) for s in specs]
        if not self._rows:
            return False
        for r in self._rows:
            self._lay.addWidget(r)
        self._i = 0; self._sync(); self.adjustSize()
        par = self.parentWidget()
        self.move(par.width() - self.width() - 18, par.height() - self.height() - 46)
        self.raise_(); self.show()
        pop_in(self, getattr(par, "_animate", True))
        return True

    def _sync(self):
        for i, r in enumerate(self._rows):
            r.set_active(i == self._i)

    def move_sel(self, d: int):
        if self._rows:
            self._i = (self._i + d) % len(self._rows); self._sync()

    def current_id(self) -> str:
        return self._rows[self._i].spec.id if self._rows else ""
