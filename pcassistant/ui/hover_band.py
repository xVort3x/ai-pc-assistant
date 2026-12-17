"""One neutral hover band for every launcher surface.

A single transparent, click-through window follows the pointer and paints the rect of
the actionable widget (or list row) underneath it.  It avoids touching each panel's
custom paintEvent, so the same behaviour covers the launcher, popups and tool windows.

The band is scoped to the launcher window: it only paints widgets that are inside
the launcher's own geometry, so it does not wander into settings pages or other apps.
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QRect, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSpinBox, QApplication,
                               QComboBox, QLineEdit, QScrollBar, QSlider, QTabBar, QWidget)

from . import motion, theme

_ACTION_WIDGETS = (QAbstractButton, QLineEdit, QComboBox, QAbstractSpinBox, QSlider, QScrollBar, QTabBar)
_SEARCH_SPACE = frozenset({"search"})     # the field you type in is not a target to wash over
_BAND_ALPHA = theme.HOVER_ALPHA           # a neutral gray at this alpha, tinted from the active theme's text
GLIDE_MS = 110                           # the band's settle between targets


class HoverBand(QWidget):
    """A frameless gray wash over the widget the pointer is on."""

    def __init__(self, app: QApplication, launcher: QWidget | None = None, interval_ms: int = 50,
                 animate: bool | None = None):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                 | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus
                 | Qt.WindowType.WindowStaysOnTopHint)
        super().__init__(None, flags)
        self.setObjectName("hoverband")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._app = app
        self._launcher = launcher          # launcher window; band only paints inside it
        self._pin = QRect()
        self._pin_timer = QTimer(self)
        self._pin_timer.setSingleShot(True)
        self._pin_timer.timeout.connect(self.clear_pin)
        self._timer = QTimer(self, interval=interval_ms)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        # The band glides to its target (critically damped feel) and re-targets from
        # wherever it currently is, instead of teleporting between rows every poll.
        self._animate = bool(getattr(launcher, "_animate", True)) if animate is None else animate
        self._target_rect = QRect()
        self._glide_from = QRect()
        self._glide_anim = QVariantAnimation(self)
        self._glide_anim.setDuration(motion.ms(GLIDE_MS))
        self._glide_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glide_anim.valueChanged.connect(self._apply_glide)

    def band_for(self, widget: QWidget | None, global_pos: QPoint) -> QRect:
        """Global rect of the band for ``widget``, or an empty rect for inert surface."""
        if widget is None or widget is self or not widget.isVisible():
            return QRect()

        view = widget.parentWidget()
        if isinstance(view, QAbstractItemView) and view.viewport() is widget:
            index = view.indexAt(view.viewport().mapFromGlobal(global_pos))
            if not index.isValid():
                return QRect()
            row = view.visualRect(index).intersected(view.viewport().rect())
            if row.isEmpty():
                return QRect()
            return QRect(view.viewport().mapToGlobal(row.topLeft()), row.size())

        node = widget
        candidate = None
        hand_run = None
        while node is not None:
            explicit = (isinstance(node, _ACTION_WIDGETS)
                        or node.testAttribute(Qt.WidgetAttribute.WA_Hover))
            if explicit:
                candidate = node
                break
            # Qt inherits the cursor into children, so keep the outermost node of a
            # pointing-hand run; that is the clickable row, not its label.
            if node.cursor().shape() == Qt.CursorShape.PointingHandCursor:
                hand_run = node
            elif hand_run is not None:
                candidate = hand_run
                break
            if node.window() is node:
                candidate = hand_run
                break
            node = node.parentWidget()
        if candidate is not None and candidate.isVisible() and not candidate.rect().isEmpty():
            if candidate.objectName() in _SEARCH_SPACE:
                return QRect()               # the search field is where you type, not a target
            return QRect(candidate.mapToGlobal(QPoint(0, 0)), candidate.size())
        return QRect()

    def pin_rect(self, rect: QRect, ttl_ms: int = 900) -> None:
        """Hold the band on a keyboard-selected row for a short beat, then resume pointer tracking."""
        self._pin = QRect(rect)
        self._pin_timer.stop()
        if self._pin.isEmpty():
            self.clear_pin()
            return
        if ttl_ms > 0:
            self._pin_timer.start(ttl_ms)
        self._show_rect(self._pin)

    def clear_pin(self) -> None:
        self._pin = QRect()
        self._pin_timer.stop()
        self._tick()

    def _show_rect(self, rect: QRect) -> None:
        if rect == self._target_rect and (self._glide_anim.state() == QVariantAnimation.State.Running
                                          or self.geometry() == rect):
            if not self.isVisible():
                self.show()
            self.raise_()
            return
        self._target_rect = QRect(rect)
        duration = motion.ms(GLIDE_MS)
        if not self._animate or duration <= 0 or not self.isVisible() or self.geometry().isEmpty():
            self._glide_anim.stop()
            self.setGeometry(rect)
        else:
            self._glide_from = QRect(self.geometry())   # presentation value: retarget from here
            self._glide_anim.setDuration(duration)
            self._glide_anim.setStartValue(0.0)
            self._glide_anim.setEndValue(1.0)
            self._glide_anim.start()
        if not self.isVisible():
            self.show()
        self.raise_()

    def _apply_glide(self, v: float) -> None:
        a, b, t = self._glide_from, self._target_rect, float(v)
        self.setGeometry(int(round(a.x() + (b.x() - a.x()) * t)),
                         int(round(a.y() + (b.y() - a.y()) * t)),
                         int(round(a.width() + (b.width() - a.width()) * t)),
                         int(round(a.height() + (b.height() - a.height()) * t)))

    def _tick(self) -> None:
        if not self._pin.isEmpty():
            self._show_rect(self._pin)
            return
        # Only paint the band when the launcher is the active top-level window.
        # This prevents the band from wandering into settings pages or other apps.
        if self._launcher is not None and QApplication.activeWindow() is not self._launcher:
            self.hide()
            return
        if QApplication.activeWindow() is None:
            self.hide()
            return
        pos = QCursor.pos()
        # Further restrict: only paint over widgets that are inside the launcher's geometry.
        launcher_rect = self._launcher.geometry()
        if not launcher_rect.contains(pos):
            self.hide()
            return
        rect = self.band_for(QApplication.widgetAt(pos), pos)
        # Only show if the widget under the cursor is inside the launcher.
        if not rect.isEmpty() and launcher_rect.contains(rect):
            self._show_rect(rect)
        else:
            self.hide()

    def paintEvent(self, _event) -> None:
        path = QPainterPath()
        path.addRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.qcolor("TEXT", _BAND_ALPHA))
        painter.drawPath(path)


def install_hover_band(app: QApplication, launcher: QWidget | None = None, interval_ms: int = 50) -> HoverBand:
    """Install the shared band; keep the returned object alive for the app's lifetime.
    
    If ``launcher`` is given, the band will only paint over widgets inside that
    launcher window, preventing it from wandering into other UIs (settings, other apps).
    The glide follows the launcher's own reduced-motion setting.
    """
    return HoverBand(app, launcher, interval_ms, animate=bool(getattr(launcher, "_animate", True)))
