"""Small shared window animations for the launcher's companion panels.

The launcher itself has its own intro/outro timeline in :mod:`anim`; the details, preview and help
windows only need a restrained "settle into place" move so they don't pop into existence.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QEasingCurve, QObject, QPoint, QVariantAnimation, Qt
from PySide6.QtWidgets import (QAbstractButton, QAbstractSlider, QComboBox, QGraphicsOpacityEffect,
                               QLineEdit, QScrollBar, QSizeGrip, QTextEdit, QWidget)

from . import motion

SLIDE_MS = 180
FADE_MS = 120
POP_MS = 140


# ----------------------------------------------------------------- movable windows
_INTERACTIVE = (QAbstractButton, QLineEdit, QComboBox, QTextEdit, QAbstractSlider, QScrollBar)


class _DragFilter(QObject):
    """Press-drag anywhere non-interactive in the handles moves the window 1:1.

    The grab offset is respected (the window stays where you took hold of it),
    and the mouse is grabbed for the drag so fast moves don't lose the window.
    """

    def __init__(self, window: QWidget):
        super().__init__(window)
        self.window = window
        self._offset: QPoint | None = None
        self._grip: QSizeGrip | None = None

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            if isinstance(obj, _INTERACTIVE):
                return False
            self._offset = event.globalPosition().toPoint() - self.window.pos()
            self.window.raise_()
            self.window.grabMouse()
            return False
        if kind == QEvent.Type.MouseMove and self._offset is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                self.window.move(event.globalPosition().toPoint() - self._offset)
                return True
            return False
        if kind == QEvent.Type.MouseButtonRelease and self._offset is not None:
            self._offset = None
            self.window.releaseMouse()
            return False
        if kind == QEvent.Type.Resize and self._grip is not None and obj is self.window:
            self._grip.move(max(0, obj.width() - self._grip.width()),
                            max(0, obj.height() - self._grip.height()))
        return False


def make_movable(window: QWidget, handles, grip: bool = False) -> _DragFilter:
    """Make a frameless top-level `window` draggable by `handles` (header widgets).

    Dragging starts on any non-interactive part of a handle (labels, empty
    header space); buttons/fields in the header keep working normally. With
    `grip`, a resize grip is pinned to the window's bottom-right corner.
    """
    filt = _DragFilter(window)
    targets = [window]
    for handle in handles:
        handle.setCursor(Qt.CursorShape.OpenHandCursor)
        targets.append(handle)
        targets.extend(w for w in handle.findChildren(QWidget) if not isinstance(w, _INTERACTIVE))
    for w in targets:
        w.installEventFilter(filt)
    if grip:
        filt._grip = QSizeGrip(window)
        filt._grip.move(max(0, window.width() - filt._grip.width()),
                        max(0, window.height() - filt._grip.height()))
    return filt


def slide_in(widget: QWidget, target: QPoint, animate: bool, dy: int = 10, duration: int = SLIDE_MS) -> None:
    """Move `widget` to `target`, fading/sliding in from `dy` pixels below when `animate`.

    Re-targeting mid-animation continues from the widget's current position and
    opacity (its presentation value) instead of teleporting back to the start.
    """
    previous = getattr(widget, "_slide_anim", None)
    was_running = previous is not None and previous.state() == QVariantAnimation.State.Running
    current_opacity = widget.windowOpacity()
    if previous is not None:
        previous.stop()
    widget.setWindowOpacity(1.0)
    if not animate:
        widget.move(target)
        return
    duration = motion.ms(duration)
    if duration <= 0:                             # reduced motion: land at once
        widget.move(target)
        return
    if was_running:
        start = widget.pos()
        start_opacity = min(1.0, max(0.0, current_opacity))
        remaining = abs(target.y() - start.y()) / dy if dy else 1.0
        duration = max(30, int(duration * min(1.0, remaining)))
    else:
        start = QPoint(target.x(), target.y() + dy)
        start_opacity = 0.0
    widget.move(start)
    widget.setWindowOpacity(start_opacity)

    anim = QVariantAnimation(widget)
    anim.setDuration(duration)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def apply(v: float) -> None:
        widget.move(int(round(start.x() + (target.x() - start.x()) * v)),
                    int(round(start.y() + (target.y() - start.y()) * v)))
        widget.setWindowOpacity(min(1.0, start_opacity + (1.0 - start_opacity) * (0.25 + 0.75 * v)
                                     if start_opacity == 0.0 else start_opacity + (1.0 - start_opacity) * v))

    def done() -> None:
        widget.move(target)
        widget.setWindowOpacity(1.0)

    anim.valueChanged.connect(apply)
    anim.finished.connect(done)
    widget._slide_anim = anim                  # keep a reference: the widget owns the animation
    anim.start()


def fade_in(widget: QWidget, animate: bool, duration: int = FADE_MS, start: float = 0.0) -> None:
    """Fade a child widget's content in (used when a preview or answer swaps its body).

    `start` above zero gives a gentle settle instead of a blank flash when the content is
    rebuilt on every arrow key. Re-targeting mid-fade continues from the opacity on screen.
    """
    previous = getattr(widget, "_fade_anim", None)
    was_running = previous is not None and previous.state() == QVariantAnimation.State.Running
    if was_running:
        fx = widget.graphicsEffect()
        if isinstance(fx, QGraphicsOpacityEffect):
            start = fx.opacity()
    if previous is not None:
        previous.stop()
    widget.setGraphicsEffect(None)
    if not animate:
        return
    duration = motion.ms(duration)
    if duration <= 0:                             # reduced motion: opacity 1, no effect
        return
    fx = QGraphicsOpacityEffect(widget)
    fx.setOpacity(start)
    widget.setGraphicsEffect(fx)

    anim = QVariantAnimation(widget)
    anim.setDuration(duration)
    anim.setStartValue(start)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def apply(v: float) -> None:
        fx.setOpacity(max(0.0, min(1.0, float(v))))

    def done() -> None:
        widget.setGraphicsEffect(None)          # drop the effect so text stays crisp afterwards

    anim.valueChanged.connect(apply)
    anim.finished.connect(done)
    widget._fade_anim = anim
    anim.start()


def pop_in(widget: QWidget, animate: bool, dy: int = 8, duration: int = POP_MS) -> None:
    """Fade/slide a child overlay (actions menu, language picker) up into its current position.

    Calling it again mid-animation re-targets from the position/opacity on screen.
    """
    previous = getattr(widget, "_pop_anim", None)
    was_running = previous is not None and previous.state() == QVariantAnimation.State.Running
    start_opacity = 0.0
    if was_running:
        fx = widget.graphicsEffect()
        if isinstance(fx, QGraphicsOpacityEffect):
            start_opacity = fx.opacity()
    if previous is not None:
        previous.stop()
    widget.setGraphicsEffect(None)
    if not animate:
        return
    target = widget.pos() if not was_running else getattr(widget, "_pop_target", widget.pos())
    duration = motion.ms(duration)
    if duration <= 0:                             # reduced motion: land at once
        widget.move(target)
        return
    start = widget.pos() if was_running else QPoint(target.x(), target.y() + dy)
    if was_running and dy:
        duration = max(30, int(duration * min(1.0, abs(target.y() - start.y()) / dy)))
    widget._pop_target = target
    widget.move(start)
    fx = QGraphicsOpacityEffect(widget)
    fx.setOpacity(start_opacity)
    widget.setGraphicsEffect(fx)

    anim = QVariantAnimation(widget)
    anim.setDuration(duration)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def apply(v: float) -> None:
        widget.move(int(round(start.x() + (target.x() - start.x()) * v)),
                    int(round(start.y() + (target.y() - start.y()) * v)))
        fx.setOpacity(max(0.0, min(1.0, start_opacity + (1.0 - start_opacity) * float(v))))

    def done() -> None:
        widget.move(target)
        widget.setGraphicsEffect(None)

    anim.valueChanged.connect(apply)
    anim.finished.connect(done)
    widget._pop_anim = anim
    anim.start()
