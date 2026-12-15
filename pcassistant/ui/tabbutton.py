"""A tab button with an animated hover wash and active pill.

Qt stylesheets can't interpolate colours, so the background is painted here while the text and icon
keep using the shared QSS. Hover fades in over ~120 ms and the active pill grows in over ~160 ms.
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QPushButton

from . import theme


class TabButton(QPushButton):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._hover = 0.0
        self._active = 0.0
        self.animate = True
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(120)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._set_hover)
        self._active_anim = QVariantAnimation(self)
        self._active_anim.setDuration(160)
        self._active_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._active_anim.valueChanged.connect(self._set_active_value)

    def _animate(self, anim: QVariantAnimation, start: float, end: float) -> None:
        anim.stop()
        anim.setStartValue(start)
        anim.setEndValue(end)
        anim.start()

    def _set_hover(self, value) -> None:
        self._hover = float(value)
        self.update()

    def _set_active_value(self, value) -> None:
        self._active = float(value)
        self.update()

    def enterEvent(self, event):
        if self.animate:
            self._animate(self._hover_anim, self._hover, 1.0)
        else:
            self._hover = 1.0; self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self.animate:
            self._animate(self._hover_anim, self._hover, 0.0)
        else:
            self._hover = 0.0; self.update()
        super().leaveEvent(event)

    def set_active(self, active: bool) -> None:
        if not self.animate:
            self._active_anim.stop()
            self._active = 1.0 if active else 0.0
            self.update()
            return
        self._animate(self._active_anim, self._active, 1.0 if active else 0.0)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self._active > 0.004:
            alpha = int(84 * self._active)
            painter.setBrush(theme.qcolor("SELECT", alpha))
            painter.setPen(QPen(theme.qcolor("ACCENT", int(42 * self._active)), 1))
            painter.drawRoundedRect(rect, 10, 10)
        elif self._hover > 0.004:
            painter.setBrush(theme.qcolor("TEXT", int(18 * self._hover)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 10, 10)
        painter.end()
        super().paintEvent(event)
