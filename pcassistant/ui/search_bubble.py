"""The Windows Search flyout bubble: a rounded card that pops out of the search band.

Opening is a scale-and-drop from the band's centre with a back-out overshoot (the same curve the
launcher's intro uses), so the card reads as growing out of the field rather than fading onto the
screen.  The geometry is pure maths in :func:`bubble_box` / :func:`bubble_radius` /
:func:`bubble_position`, so it can be measured without a display; :class:`BubblePopup` is the
frameless translucent window that walks those numbers.

It is a sibling top-level window (like the details panel), not a child: a child would be clipped
to the launcher, and this card hangs below the search band.
"""
from __future__ import annotations

import os
from typing import Callable, Sequence

from PySide6.QtCore import QEasingCurve, QPoint, QRect, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from . import icons, theme
from .anim import back_out, lerp
from .glass import RADIUS
from .widgets import panel_paint

WIDTH = 460
ROW_H = 46
PAD = 10
HEADER_H = 26
OPEN_MS = 210
START_SCALE = 0.86           # the card starts at 86% and pops to full size
DROP = 16                    # px below its resting place, so it rises as it grows
GAP = 6                      # between the band and the card
MARGIN = 8                   # keep this far inside the screen


# ---- geometry (pure) ------------------------------------------------------
def bubble_box(anchor: tuple, target: tuple, t: float) -> tuple:
    """Card rect (x, y, w, h) at open-progress `t`.

    `anchor` is the search band and `target` the resting card, both in the same coordinates.
    Horizontal centring follows the band, so the card grows out of the field it belongs to.
    """
    ax, _ay, aw, _ah = anchor
    tx, ty, tw, th = target
    k = back_out(t)                                  # 0 -> 1, overshooting slightly
    s = START_SCALE + (1.0 - START_SCALE) * k
    w, h = tw * s, th * s
    centre = lerp(tx + tw / 2.0, ax + aw / 2.0, 1.0 - k)   # grows out of the band, lands on target
    return centre - w / 2.0, ty + (1.0 - k) * DROP + (th - h) / 2.0, w, h


def bubble_radius(w: float, h: float, t: float) -> float:
    """Round like a bubble while small, settle on the panel radius once it is open."""
    k = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
    return RADIUS + max(0.0, min(w, h) / 2.0 - RADIUS) * (1.0 - k) ** 2


def bubble_position(anchor: QRect, size: QSize, avail: QRect, gap: int = GAP) -> QPoint:
    """Where the card rests: under the band, flipped above it when the screen ends, then clamped."""
    x = anchor.center().x() - size.width() // 2
    y = anchor.bottom() + gap
    if y + size.height() > avail.bottom() - MARGIN:
        y = anchor.top() - size.height() - gap
    x = max(avail.left() + MARGIN, min(x, avail.right() - size.width() - MARGIN + 1))
    y = max(avail.top() + MARGIN, min(y, avail.bottom() - size.height() - MARGIN + 1))
    return QPoint(x, y)


def card_height(rows: int, title: bool = True) -> int:
    """Height of the resting card: padding, the optional header, one row per hit."""
    return PAD * 2 + (HEADER_H if title else 0) + max(0, rows) * ROW_H


# ---- widgets --------------------------------------------------------------
_GLYPHS = (("image", ("png", "jpg", "jpeg", "gif", "bmp", "webp", "svg", "ico")),
           ("music", ("mp3", "wav", "flac", "m4a", "ogg", "aac")),
           ("video", ("mp4", "mkv", "avi", "mov", "webm", "wmv")))


def glyph_for(path: str) -> str:
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    for name, exts in _GLYPHS:
        if ext in exts:
            return name
    return "doc"


class _Row(QWidget):
    """One hit: icon, name, folder. Hover lifts the row; a click hands back the path."""

    def __init__(self, hit, on_pick: Callable[[str], None], parent=None):
        super().__init__(parent)
        self.path = getattr(hit, "path", "")
        self._hover = False
        self.setFixedHeight(ROW_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.setSpacing(12)

        self.icon = QLabel(self)
        self.icon.setPixmap(icons.glyph(glyph_for(self.path), 18, theme.ACCENT_2))
        self.icon.setFixedSize(18, 18)
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)

        col = QVBoxLayout(); col.setContentsMargins(0, 0, 0, 0); col.setSpacing(1)
        self.title = QLabel(self); self.folder = QLabel(self)
        self.folder.setStyleSheet(f"color:{theme.MUTED};font-size:11px;background:transparent;")
        for lab in (self.title, self.folder):
            lab.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        # Elided up front: the card has a fixed width and a long path must not stretch it.
        fm = QFontMetrics(self.title.font())
        self.title.setText(fm.elidedText(str(getattr(hit, "name", "")), Qt.TextElideMode.ElideMiddle,
                                         WIDTH - 76))
        self.folder.setText(fm.elidedText(os.path.dirname(self.path), Qt.TextElideMode.ElideMiddle,
                                          WIDTH - 76))
        col.addWidget(self.title); col.addWidget(self.folder)
        lay.addLayout(col, 1)
        self._on_pick = on_pick

    def paintEvent(self, _e):
        if self._hover:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.qcolor("SURFACE_2", 210))
            p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 8, 8)
            p.end()

    def enterEvent(self, _e):
        self._hover = True; self.update()

    def leaveEvent(self, _e):
        self._hover = False; self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.path:
            self._on_pick(self.path)


class BubblePopup(QWidget):
    """The popup card. `open_at` grows it out of `anchor`; `hide()` drops it."""

    opened = Signal(str)                       # the path of the row that was clicked

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet(theme.QSS)
        self._radius = float(RADIUS)
        self._anchor = QRect()
        self._target = QRect()
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(PAD, PAD, PAD, PAD)
        self._lay.setSpacing(0)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(OPEN_MS)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.Linear)   # back_out() already shapes the move
        self._anim.valueChanged.connect(self._apply)

    # -- content
    def _clear(self) -> None:
        while self._lay.count():
            item = self._lay.takeAt(0)
            if item.widget() is not None:
                item.widget().hide(); item.widget().deleteLater()

    def _fill(self, hits: Sequence, title: str) -> None:
        self._clear()
        if title:
            head = QLabel(title, self)
            head.setStyleSheet(f"color:{theme.MUTED};font-size:11px;"
                               "letter-spacing:1px;background:transparent;")
            head.setFixedHeight(HEADER_H)
            self._lay.addWidget(head)
        for hit in hits:
            self._lay.addWidget(_Row(hit, self.opened.emit, self))

    # -- animation
    def _apply(self, value) -> None:
        x, y, w, h = bubble_box(self._anchor.getRect(), self._target.getRect(), float(value))
        self.setGeometry(int(round(x)), int(round(y)), max(1, int(round(w))), max(1, int(round(h))))
        self._radius = bubble_radius(w, h, float(value))
        self.update()

    def open_at(self, anchor: QRect, hits: Sequence, title: str = "", animate: bool = True) -> None:
        """Pop the card out of `anchor` (a global rect) with `hits`; nothing to show means no card."""
        hits = list(hits)
        if not hits:
            self.hide()
            return
        self._fill(hits, title)
        size = QSize(WIDTH, card_height(len(hits), bool(title)))
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        origin = bubble_position(anchor, size, screen.availableGeometry())
        self._anchor = QRect(anchor)
        self._target = QRect(origin, size)
        self.resize(size)
        self._apply(0.0)                                  # place it before showing: no flash at 0,0
        self.show(); self.raise_()
        if animate:
            self._anim.stop(); self._anim.start()
        else:
            self._apply(1.0)

    def hideEvent(self, e):
        self._anim.stop()
        super().hideEvent(e)

    def paintEvent(self, _e):
        panel_paint(self, None, "solid", self._radius)
