"""Small shared window animations for the launcher's companion panels.

The launcher itself has its own intro/outro timeline in :mod:`anim`; the details, preview and help
windows only need a restrained "settle into place" move so they don't pop into existence.
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QVariantAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget


def slide_in(widget: QWidget, target: QPoint, animate: bool, dy: int = 10, duration: int = 180) -> None:
    """Move `widget` to `target`, fading/sliding in from `dy` pixels below when `animate`."""
    previous = getattr(widget, "_slide_anim", None)
    if previous is not None:
        previous.stop()
    widget.setWindowOpacity(1.0)
    if not animate:
        widget.move(target)
        return
    start = QPoint(target.x(), target.y() + dy)
    widget.move(start)
    widget.setWindowOpacity(0.0)

    anim = QVariantAnimation(widget)
    anim.setDuration(duration)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def apply(v: float) -> None:
        widget.move(int(round(start.x() + (target.x() - start.x()) * v)),
                    int(round(start.y() + (target.y() - start.y()) * v)))
        widget.setWindowOpacity(min(1.0, 0.25 + 0.75 * v))

    def done() -> None:
        widget.move(target)
        widget.setWindowOpacity(1.0)

    anim.valueChanged.connect(apply)
    anim.finished.connect(done)
    widget._slide_anim = anim                  # keep a reference: the widget owns the animation
    anim.start()


def fade_in(widget: QWidget, animate: bool, duration: int = 120, start: float = 0.0) -> None:
    """Fade a child widget's content in (used when a preview or answer swaps its body).

    `start` above zero gives a gentle settle instead of a blank flash when the content is
    rebuilt on every arrow key.
    """
    previous = getattr(widget, "_fade_anim", None)
    if previous is not None:
        previous.stop()
    widget.setGraphicsEffect(None)
    if not animate:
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


def pop_in(widget: QWidget, animate: bool, dy: int = 8, duration: int = 140) -> None:
    """Fade/slide a child overlay (actions menu, language picker) up into its current position."""
    previous = getattr(widget, "_pop_anim", None)
    if previous is not None:
        previous.stop()
    widget.setGraphicsEffect(None)
    if not animate:
        return
    target = widget.pos()
    start = QPoint(target.x(), target.y() + dy)
    widget.move(start)
    fx = QGraphicsOpacityEffect(widget)
    fx.setOpacity(0.0)
    widget.setGraphicsEffect(fx)

    anim = QVariantAnimation(widget)
    anim.setDuration(duration)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def apply(v: float) -> None:
        widget.move(int(round(start.x() + (target.x() - start.x()) * v)),
                    int(round(start.y() + (target.y() - start.y()) * v)))
        fx.setOpacity(max(0.0, min(1.0, float(v))))

    def done() -> None:
        widget.move(target)
        widget.setGraphicsEffect(None)

    anim.valueChanged.connect(apply)
    anim.finished.connect(done)
    widget._pop_anim = anim
    anim.start()
