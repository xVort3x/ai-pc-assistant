"""Panel painting: a flat, dark rounded surface (no blur, sheen or rim light).

The window is a flat translucent Qt window, so any corner radius works. `blur_backdrop` is kept
for the tests, but the launcher itself paints the plain surface.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient)

from . import theme

RADIUS = theme.PANEL_RADIUS


def blur_backdrop(src: QPixmap, down: int = 9, saturation: float = 1.5, lift: float = 1.0) -> QPixmap:
    """Cheap, smooth frosted blur: shrink, boost saturation on the tiny image, enlarge with bilinear filtering."""
    if src.isNull():
        return src
    dpr = src.devicePixelRatio()
    img = src.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    w, h = img.width(), img.height()
    sw, sh = max(4, w // down), max(4, h // down)
    small = img.scaled(sw, sh, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    # second, smaller pass spreads the blur further than one bilinear step can
    small = small.scaled(max(3, sw // 3), max(3, sh // 3), Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation).scaled(
        sw, sh, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    for y in range(sh):
        for x in range(sw):
            c = small.pixelColor(x, y)
            hh, s, l, a = c.getHslF()
            c.setHslF(max(hh, 0.0), min(1.0, s * saturation), min(1.0, l * lift), a)
            small.setPixelColor(x, y, c)
    out = QPixmap.fromImage(small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
    out.setDevicePixelRatio(dpr)
    return out


def capture_behind(screen, global_rect: QRect) -> QPixmap | None:
    """Blurred snapshot of the desktop under `global_rect` (call before the window is shown)."""
    try:
        geo = screen.geometry()
        r = global_rect.intersected(geo).translated(-geo.topLeft())
        if r.isEmpty():
            return None
        pm = screen.grabWindow(0, r.x(), r.y(), r.width(), r.height())
        return None if pm.isNull() else blur_backdrop(pm)
    except Exception:
        return None


def _rounded(rect: QRectF, r: float) -> QPainterPath:
    p = QPainterPath()
    p.addRoundedRect(rect, r, r)
    return p


def paint_glass(p: QPainter, rect: QRectF, backdrop: QPixmap | None = None, *, radius: float = RADIUS,
                mode: str = "solid", src: QRectF | None = None, flat: bool = False) -> None:
    """Paint the launcher surface: a flat, dark rounded panel with a hairline border.

    `backdrop`, `mode` and `src` are accepted for compatibility with the old glass look and ignored.
    Two very quiet blue glows give the panel the same aurora depth as the reference without a
    backdrop grab, so it stays cheap to repaint. `flat` paints the same panel without the glows
    for the windows whose reference is a plain dark surface (Notes, tool windows).
    """
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    body = rect.adjusted(0.5, 0.5, -0.5, -0.5)
    path = _rounded(body, radius)
    fill = QLinearGradient(body.topLeft(), body.bottomLeft())
    if flat:
        fill.setColorAt(0.0, QColor(theme.SURFACE))
        fill.setColorAt(1.0, QColor(theme.BG))
    else:
        fill.setColorAt(0.0, QColor(theme.PANEL_TOP))
        fill.setColorAt(0.55, QColor(theme.SURFACE))
        fill.setColorAt(1.0, QColor(theme.PANEL_BOTTOM))
    p.fillPath(path, fill)

    if not flat:
        p.save()
        p.setClipPath(path)
        glow = QRadialGradient(QPointF(body.right() - body.width() * 0.16, body.top() + body.height() * 0.02),
                               body.width() * 0.75)
        accent = QColor(theme.ACCENT)
        glow.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 12))
        glow.setColorAt(0.55, QColor(accent.red(), accent.green(), accent.blue(), 5))
        glow.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))
        p.fillRect(body, glow)
        glow2 = QRadialGradient(QPointF(body.left() + body.width() * 0.08, body.bottom() + body.height() * 0.18),
                                body.width() * 0.65)
        glow2.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 7))
        glow2.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))
        p.fillRect(body, glow2)
        p.restore()

    p.setBrush(Qt.BrushStyle.NoBrush)
    border = QColor(theme.BORDER)
    p.setPen(QPen(QColor(border.red(), border.green(), border.blue(), 90), 1))
    p.drawPath(path)
    p.restore()
