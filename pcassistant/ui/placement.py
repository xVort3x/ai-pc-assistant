"""Window placement across monitors. Pure geometry, so it can be tested without a display."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize


def pick_screen(geometries: list[QRect], pointer: QPoint, primary: int = 0, mode: str = "cursor") -> int:
    """Index of the monitor to open on: the one under the mouse (default) or the primary one."""
    if mode == "primary":
        return primary
    for i, g in enumerate(geometries):
        if g.contains(pointer):
            return i
    return primary


def launcher_position(avail: QRect, size: QSize, y_frac: float = 0.16, margin: int = 8) -> QPoint:
    x = avail.center().x() - size.width() // 2
    y = avail.top() + int(avail.height() * y_frac)
    x = max(avail.left() + margin, min(x, avail.right() - size.width() - margin + 1))
    y = max(avail.top() + margin, min(y, avail.bottom() - size.height() - margin + 1))
    return QPoint(x, y)


def clamp_panel(pos: QPoint, size: QSize, avail: QRect, margin: int = 4) -> QPoint:
    """Slide a panel back inside the screen without changing its size."""
    x = max(avail.left() + margin, min(pos.x(), avail.right() - size.width() - margin + 1))
    y = max(avail.top() + margin, min(pos.y(), avail.bottom() - size.height() - margin + 1))
    return QPoint(x, y)


def side_panel_position(main: QRect, panel: QSize, avail: QRect, gap: int = 14) -> QPoint:
    """Details panel: to the right of the launcher, flipping to the left when it would leave the screen."""
    x = main.right() + 1 + gap
    if x + panel.width() > avail.right() + 1:
        x = main.left() - gap - panel.width()
    x = max(avail.left() + 4, x)
    y = max(avail.top() + 4, min(main.top(), avail.bottom() - panel.height() - 4))
    return QPoint(x, y)


def quicklook_position(main: QRect, panel: QSize, avail: QRect, gap: int = 14) -> QPoint:
    """A standalone Quick Look window: beside the launcher when there's room, otherwise below it.

    A wide preview should not cover the search box, so the fallback goes underneath rather than
    on top of the launcher.
    """
    right = main.right() + 1 + gap
    left = main.left() - gap - panel.width()
    if right + panel.width() <= avail.right() + 1:
        x = right
    elif left >= avail.left() + 4:
        x = left
    else:
        x = avail.center().x() - panel.width() // 2
    x = max(avail.left() + 4, min(x, avail.right() - panel.width() - 3))

    y = main.top()
    overlaps_horizontally = x < main.right() + 1 and x + panel.width() > main.left()
    if overlaps_horizontally or y + panel.height() > avail.bottom() + 1:
        below = main.bottom() + 1 + gap
        if below + panel.height() <= avail.bottom() + 1:
            y = below
        elif y + panel.height() > avail.bottom() + 1:
            y = avail.top() + 4
    y = max(avail.top() + 4, min(y, avail.bottom() - panel.height() - 3))
    return QPoint(x, y)


def preview_position(main: QRect, panel: QSize, avail: QRect, gap: int = 16) -> QPoint:
    """A standalone preview floats centred above the launcher, like Quick Look: on top, not to the side."""
    x = main.center().x() - panel.width() // 2
    x = max(avail.left() + 4, min(x, avail.right() - panel.width() - 3))
    y = main.top() - gap                       # sits just above the launcher band
    y = max(avail.top() + 4, min(y, avail.bottom() - panel.height() - 3))
    return QPoint(x, y)


def help_position(main: QRect, panel: QSize, avail: QRect, gap: int = 14) -> QPoint:
    """F1 cheat sheet: beside the launcher when it fits, otherwise centred like a help sheet."""
    x = main.right() + 1 + gap
    if x + panel.width() > avail.right() + 1:
        x = main.left() - gap - panel.width()
    if x < avail.left() + 4 or x + panel.width() > avail.right() + 1:
        x = avail.center().x() - panel.width() // 2

    below = main.bottom() + 1 + gap
    if below + panel.height() <= avail.bottom() + 1:
        y = below
    elif main.top() + panel.height() <= avail.bottom() + 1:
        y = main.top()
    else:
        y = avail.center().y() - panel.height() // 2

    x = max(avail.left() + 4, min(x, avail.right() - panel.width() - 3))
    y = max(avail.top() + 4, min(y, avail.bottom() - panel.height() - 3))
    return QPoint(x, y)
