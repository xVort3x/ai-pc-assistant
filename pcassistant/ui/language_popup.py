"""Target-language picker for `/t` when the typed text is already English.

Like :mod:`actions_popup`, this is a child overlay: the search box keeps keyboard focus and the
launcher forwards ↑/↓/Enter/Esc here, so it feels like a menu without stealing focus.
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core.translate import LANGUAGES
from . import theme
from .panel_anim import pop_in

AUTO_DETECT = "Auto-detect"
_CODES = {name: code for name, code in LANGUAGES}
# The picker offers every language the translator knows; English first when choosing a target.
SOURCE_LANGUAGES: tuple[str, ...] = tuple(_CODES)
TARGET_LANGUAGES: tuple[str, ...] = ("English",) + tuple(n for n in _CODES if n != "English")


class _LanguageRow(QWidget):
    def __init__(self, name: str, hint: str, on_pick):
        super().__init__()
        self.name, self.active, self._hover = name, False, False
        self._pick = on_pick
        self._glow = 0.0
        self._glow_anim = QVariantAnimation(self)
        self._glow_anim.setDuration(100)
        self._glow_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glow_anim.valueChanged.connect(self._on_glow)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        h = QHBoxLayout(self); h.setContentsMargins(10, 4, 10, 4)
        self.label = QLabel(name); self.label.setStyleSheet(f"color:{theme.TEXT};font-size:12px;")
        h.addWidget(self.label)
        if hint:
            h.addStretch()
            self.hint = QLabel(hint); self.hint.setObjectName("muted")
            h.addWidget(self.hint)
        else:
            self.hint = None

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

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._pick(self.name)

    def paintEvent(self, _e):
        if self._glow > 0.01:
            p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
            alpha = int((78 if self.active else 34) * self._glow)
            p.setBrush(theme.qcolor("SELECT", alpha))
            p.setPen(QPen(theme.qcolor("ACCENT", 26), 1))
            p.drawRoundedRect(self.rect().adjusted(2, 1, -2, -1), 8, 8)


class LanguagePopup(QFrame):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFixedWidth(560)
        self._lay = QVBoxLayout(self); self._lay.setContentsMargins(8, 8, 8, 8); self._lay.setSpacing(0)
        self._rows: list[_LanguageRow] = []
        self._i = 0
        self.on_pick = None
        self.hide()

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(1, 1, -1, -1)
        p.setBrush(QColor(theme.PANEL_TOP)); p.setPen(QPen(theme.qcolor("BORDER", 60), 1))
        p.drawRoundedRect(r, 12, 12)

    def _clear(self):
        while self._lay.count():
            it = self._lay.takeAt(0)
            if it.widget():
                w = it.widget(); w.hide(); w.setParent(None); w.deleteLater()

    def open_with(self, languages: tuple[str, ...] = TARGET_LANGUAGES, title: str = "Translate to",
                  auto: bool = False):
        self._clear()
        head = QLabel(title); head.setObjectName("muted"); head.setContentsMargins(12, 4, 12, 6)
        self._lay.addWidget(head)
        names = ((AUTO_DETECT,) + tuple(languages)) if auto else tuple(languages)
        self._rows = [_LanguageRow(name, "", self._choose) for name in names]
        grid_host = QWidget(); grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0); grid.setHorizontalSpacing(0); grid.setVerticalSpacing(0)
        per_col = (len(self._rows) + 2) // 3
        for i, row in enumerate(self._rows):
            grid.addWidget(row, i % per_col, i // per_col)
        for col in range(3):
            grid.setColumnStretch(col, 1)
        self._lay.addWidget(grid_host)
        hint = QLabel("↑ ↓ choose   ·   Enter continues   ·   Esc cancels")
        hint.setObjectName("muted"); hint.setContentsMargins(12, 6, 12, 2)
        self._lay.addWidget(hint)
        self._i = 0; self._sync(); self.adjustSize()
        par = self.parentWidget()
        self.move(max(8, par.width() - self.width() - 18), max(8, par.height() - self.height() - 46))
        self.raise_(); self.show()
        pop_in(self, getattr(par, "_animate", True))

    def _sync(self):
        for i, row in enumerate(self._rows):
            row.set_active(i == self._i)

    def move_sel(self, d: int):
        if self._rows:
            self._i = (self._i + d) % len(self._rows); self._sync()

    def current(self) -> str:
        return self._rows[self._i].name if self._rows else ""

    def _choose(self, name: str):
        self.hide()                              # first: the callback may open the next step
        if callable(self.on_pick):
            self.on_pick(name)
