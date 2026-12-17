"""Vector glyphs drawn with QPainter (no font or image-asset dependencies)."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform


def _pen(c: QColor, w: float = 1.8) -> QPen:
    p = QPen(c, w)
    p.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return p


def _poly(p: QPainter, pts):
    p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in pts]))


def _folder_path() -> QPainterPath:
    path = QPainterPath()
    path.moveTo(3, 7); path.lineTo(9, 7); path.lineTo(11, 9.5); path.lineTo(21, 9.5)
    path.lineTo(21, 19); path.lineTo(3, 19); path.closeSubpath()
    return path


def _draw(name: str, p: QPainter, c: QColor) -> None:
    p.setPen(_pen(c)); p.setBrush(Qt.BrushStyle.NoBrush)
    if name == "search":
        p.drawEllipse(QPointF(10.5, 10.5), 6.5, 6.5); p.drawLine(QPointF(15.3, 15.3), QPointF(21, 21))
    elif name == "folder":
        p.drawPath(_folder_path())
    elif name == "folder_filled":
        p.setBrush(c); p.setPen(Qt.PenStyle.NoPen); p.drawPath(_folder_path())
    elif name == "refresh":
        p.drawArc(QRectF(4.5, 4.5, 15, 15), 60 * 16, 270 * 16)
        _poly(p, [(12.5, 1.8), (16.8, 5.2), (12.0, 8.0)])
    elif name == "chevron_right":
        _poly(p, [(9, 5), (16, 12), (9, 19)])
    elif name == "chevron_left":
        _poly(p, [(15, 5), (8, 12), (15, 19)])
    elif name == "home":
        _poly(p, [(3, 11), (12, 3.5), (21, 11)]); _poly(p, [(5.5, 9.5), (5.5, 20.5), (18.5, 20.5), (18.5, 9.5)])
    elif name == "download":
        p.drawLine(QPointF(12, 4), QPointF(12, 15)); _poly(p, [(7, 11), (12, 16), (17, 11)])
        p.drawLine(QPointF(5, 20), QPointF(19, 20))
    elif name == "doc":
        _poly(p, [(6, 3.5), (14, 3.5), (19, 8.5), (19, 20.5), (6, 20.5), (6, 3.5)])
        p.drawLine(QPointF(9, 13), QPointF(16, 13)); p.drawLine(QPointF(9, 16.5), QPointF(16, 16.5))
    elif name == "image":
        p.drawRoundedRect(QRectF(3.5, 5, 17, 14), 2, 2); p.drawEllipse(QPointF(9, 10), 1.6, 1.6)
        _poly(p, [(4, 18), (10, 13), (14, 16), (17, 13), (20, 16)])
    elif name == "music":
        p.drawEllipse(QPointF(8, 17.5), 2.8, 2.8); p.drawEllipse(QPointF(17, 15.5), 2.8, 2.8)
        _poly(p, [(10.8, 17.5), (10.8, 6), (19.8, 4), (19.8, 15.5)])
    elif name == "video":
        p.drawRoundedRect(QRectF(3.5, 5.5, 17, 13), 2.5, 2.5)
        p.setBrush(c); p.drawPolygon(QPolygonF([QPointF(10, 9), QPointF(15, 12), QPointF(10, 15)]))
    elif name == "close":
        p.drawLine(QPointF(6.5, 6.5), QPointF(17.5, 17.5)); p.drawLine(QPointF(17.5, 6.5), QPointF(6.5, 17.5))
    elif name == "enter":
        _poly(p, [(19, 6), (19, 13), (6, 13)]); _poly(p, [(10, 9), (6, 13), (10, 17)])
    elif name == "open":
        # launch/open: an arrow leaving a tray (external-link style)
        _poly(p, [(13, 4), (20, 4), (20, 11)])
        p.drawLine(QPointF(20, 4), QPointF(11.5, 12.5))
        _poly(p, [(10, 6), (5, 6), (5, 19), (18, 19), (18, 14)])
    elif name == "lock":
        p.drawRoundedRect(QRectF(5, 11, 14, 10), 2.5, 2.5); p.drawArc(QRectF(8, 3.5, 8, 9), 0, 180 * 16)
        p.drawLine(QPointF(8, 8), QPointF(8, 11)); p.drawLine(QPointF(16, 8), QPointF(16, 11))
    elif name == "power":
        p.drawArc(QRectF(5, 5.5, 14, 14), 130 * 16, 280 * 16); p.drawLine(QPointF(12, 3), QPointF(12, 12))
    elif name == "moon":
        path = QPainterPath(); path.addEllipse(QRectF(4, 4, 16, 16))
        cut = QPainterPath(); cut.addEllipse(QRectF(9.5, 1.5, 15, 15)); p.drawPath(path.subtracted(cut))
    elif name == "trash":
        p.drawLine(QPointF(4, 7), QPointF(20, 7)); _poly(p, [(6, 7), (7, 20), (17, 20), (18, 7)])
        _poly(p, [(9, 7), (9, 4), (15, 4), (15, 7)])
        p.drawLine(QPointF(10, 10.5), QPointF(10, 17)); p.drawLine(QPointF(14, 10.5), QPointF(14, 17))
    elif name == "sun":
        p.drawEllipse(QPointF(12, 12), 4, 4)
        for a in range(8):
            import math
            dx, dy = math.cos(a * math.pi / 4), math.sin(a * math.pi / 4)
            p.drawLine(QPointF(12 + dx * 7, 12 + dy * 7), QPointF(12 + dx * 9.5, 12 + dy * 9.5))
    elif name == "signout":
        _poly(p, [(10, 4), (4, 4), (4, 20), (10, 20)]); p.drawLine(QPointF(9, 12), QPointF(20, 12))
        _poly(p, [(16, 8), (20, 12), (16, 16)])
    elif name == "sparkle":
        p.setBrush(c); p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(*q) for q in [(12, 2.5), (14.2, 9.8), (21.5, 12), (14.2, 14.2), (12, 21.5),
                                                       (9.8, 14.2), (2.5, 12), (9.8, 9.8)]]))
    elif name == "gear":
        import math
        p.drawEllipse(QPointF(12, 12), 3.2, 3.2); p.drawEllipse(QPointF(12, 12), 7, 7)
        for a in range(8):
            dx, dy = math.cos(a * math.pi / 4), math.sin(a * math.pi / 4)
            p.drawLine(QPointF(12 + dx * 7, 12 + dy * 7), QPointF(12 + dx * 10, 12 + dy * 10))
    elif name == "desktop":
        p.drawRoundedRect(QRectF(3, 4.5, 18, 12), 2, 2); p.drawLine(QPointF(12, 16.5), QPointF(12, 20)); p.drawLine(QPointF(8, 20), QPointF(16, 20))
    elif name == "warning":
        p.drawPolygon(QPolygonF([QPointF(12, 3.5), QPointF(21.5, 20), QPointF(2.5, 20)]))
        p.drawLine(QPointF(12, 9.5), QPointF(12, 14.5)); p.drawPoint(QPointF(12, 17.3))
    elif name == "play":
        p.setBrush(c); p.drawPolygon(QPolygonF([QPointF(8, 5), QPointF(19, 12), QPointF(8, 19)]))
        p.setBrush(Qt.BrushStyle.NoBrush); p.drawLine(QPointF(4.5, 5), QPointF(4.5, 19))
    elif name == "next":
        p.setBrush(c); p.drawPolygon(QPolygonF([QPointF(5, 5), QPointF(15, 12), QPointF(5, 19)]))
        p.drawRect(QRectF(16.5, 5, 2.5, 14))
    elif name == "prev":
        p.setBrush(c); p.drawPolygon(QPolygonF([QPointF(19, 5), QPointF(9, 12), QPointF(19, 19)]))
        p.drawRect(QRectF(5, 5, 2.5, 14))
    elif name in ("volume", "volume_up", "volume_down"):
        p.setBrush(c)
        p.drawPolygon(QPolygonF([QPointF(4, 9.5), QPointF(8, 9.5), QPointF(12.5, 5), QPointF(12.5, 19), QPointF(8, 14.5),
                                 QPointF(4, 14.5)]))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if name == "volume":
            p.drawArc(QRectF(12, 8, 7, 8), -60 * 16, 120 * 16)
            p.drawArc(QRectF(12, 5.5, 11, 13), -60 * 16, 120 * 16)
        elif name == "volume_up":
            p.drawLine(QPointF(16, 12), QPointF(22, 12)); p.drawLine(QPointF(19, 9), QPointF(19, 15))
        else:
            p.drawLine(QPointF(16, 12), QPointF(22, 12))
    elif name == "mute":
        p.setBrush(c)
        p.drawPolygon(QPolygonF([QPointF(3, 9.5), QPointF(7, 9.5), QPointF(11.5, 5), QPointF(11.5, 19), QPointF(7, 14.5),
                                 QPointF(3, 14.5)]))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawLine(QPointF(15, 9), QPointF(21, 15)); p.drawLine(QPointF(21, 9), QPointF(15, 15))
    elif name == "chart":
        p.drawLine(QPointF(3.5, 20), QPointF(21, 20))
        for x, top in ((6, 13), (10.5, 8), (15, 11), (19.5, 5)):
            p.drawLine(QPointF(x, 20), QPointF(x, top))
    elif name == "battery":
        p.drawRoundedRect(QRectF(2.5, 7, 17, 10), 2.2, 2.2)
        p.drawRect(QRectF(20.5, 10, 2.2, 4))
        p.setBrush(c); p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(4.5, 9, 9, 6), 1, 1)
    elif name == "network":
        p.drawArc(QRectF(3, 10, 18, 18), 20 * 16, 140 * 16)
        p.drawArc(QRectF(7, 14, 10, 10), 20 * 16, 140 * 16)
        p.setBrush(c); p.drawEllipse(QPointF(12, 19), 1.3, 1.3)
    elif name == "bluetooth":
        _poly(p, [(12, 3), (18, 8), (7, 16), (12, 21), (18, 16), (7, 8), (12, 3)])
    elif name == "mouse":
        p.drawRoundedRect(QRectF(6.5, 3, 11, 18), 5.5, 5.5)
        p.drawLine(QPointF(12, 3.5), QPointF(12, 10))
    elif name == "keyboard":
        p.drawRoundedRect(QRectF(2.5, 7, 19, 11), 2.2, 2.2)
        for x in (6, 9.5, 13, 16.5, 20):
            p.drawPoint(QPointF(x, 11))
        p.drawLine(QPointF(7, 15), QPointF(17, 15))
    elif name == "calculator":
        p.drawRoundedRect(QRectF(5, 2.5, 14, 19), 2.4, 2.4)
        p.drawLine(QPointF(8, 7.5), QPointF(16, 7.5))
        for y in (12, 15.5, 19):
            for x in (8.5, 12, 15.5):
                p.drawPoint(QPointF(x, y))
    elif name == "clock":
        p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        p.drawLine(QPointF(12, 7.5), QPointF(12, 12)); p.drawLine(QPointF(12, 12), QPointF(16, 14))
    elif name == "disk":
        p.drawEllipse(QRectF(4, 4.5, 16, 5))
        p.drawLine(QPointF(4, 7), QPointF(4, 17)); p.drawLine(QPointF(20, 7), QPointF(20, 17))
        p.drawArc(QRectF(4, 14.5, 16, 5), 180 * 16, 180 * 16)
        p.drawEllipse(QRectF(4, 4.5, 16, 5))
    elif name == "list":
        for y in (7, 12, 17):
            p.drawPoint(QPointF(5, y)); p.drawLine(QPointF(9, y), QPointF(20, y))
    elif name == "memory":
        p.drawRoundedRect(QRectF(4, 7, 16, 10), 2, 2)
        for x in (8, 12, 16):
            p.drawLine(QPointF(x, 4), QPointF(x, 7)); p.drawLine(QPointF(x, 17), QPointF(x, 20))
    elif name == "zip":
        p.drawRoundedRect(QRectF(4, 4, 16, 16), 2.5, 2.5)
        for y in (6.5, 9.5, 12.5, 15.5):
            p.drawPoint(QPointF(12, y))
        p.drawLine(QPointF(10.5, 18), QPointF(13.5, 18))
    elif name == "terminal":
        p.drawRoundedRect(QRectF(3, 4.5, 18, 15), 2.5, 2.5)
        _poly(p, [(7, 9), (10, 12), (7, 15)]); p.drawLine(QPointF(12.5, 15), QPointF(17, 15))
    elif name == "info":
        p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        p.drawLine(QPointF(12, 10.5), QPointF(12, 17)); p.drawPoint(QPointF(12, 7.5))
    elif name == "clipboard":
        p.drawRoundedRect(QRectF(5, 5, 14, 16), 2.5, 2.5)
        p.drawRoundedRect(QRectF(8.5, 2.5, 7, 4.5), 1.5, 1.5)
        p.drawLine(QPointF(8, 11), QPointF(16, 11)); p.drawLine(QPointF(8, 14.5), QPointF(16, 14.5))
        p.drawLine(QPointF(8, 18), QPointF(13, 18))
    elif name == "zoom_in":
        p.drawEllipse(QPointF(10.5, 10.5), 6.5, 6.5); p.drawLine(QPointF(15.3, 15.3), QPointF(21, 21))
        p.drawLine(QPointF(10.5, 7.5), QPointF(10.5, 13.5)); p.drawLine(QPointF(7.5, 10.5), QPointF(13.5, 10.5))
    elif name == "zoom_out":
        p.drawEllipse(QPointF(10.5, 10.5), 6.5, 6.5); p.drawLine(QPointF(15.3, 15.3), QPointF(21, 21))
        p.drawLine(QPointF(7.5, 10.5), QPointF(13.5, 10.5))
    elif name == "bolt":
        p.setBrush(c); p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(13.5, 2.5), QPointF(5, 13.5), QPointF(11, 13.5),
                                 QPointF(9.5, 21.5), QPointF(19, 10), QPointF(13, 10)]))
    elif name == "snippet":
        p.drawRoundedRect(QRectF(4, 5, 16, 14), 3, 3)
        p.drawLine(QPointF(8, 9.5), QPointF(16, 9.5))
        p.drawLine(QPointF(8, 13), QPointF(16, 13))
        p.drawLine(QPointF(8, 16.5), QPointF(12.5, 16.5))
    elif name == "command":
        p.drawRoundedRect(QRectF(4.5, 5.5, 15, 13), 2, 2)
        p.drawLine(QPointF(7.5, 10), QPointF(10.5, 10))
        p.drawLine(QPointF(7.5, 13), QPointF(13, 13))
    elif name == "terminal":
        p.drawRoundedRect(QRectF(3.5, 5, 17, 13), 2.2, 2.2)
        _poly(p, [(7, 9.5), (10.5, 12), (7, 14.5)])
        p.drawLine(QPointF(12.5, 14.5), QPointF(17, 14.5))
    elif name == "copy":
        p.drawRoundedRect(QRectF(8, 8, 12, 12), 2.2, 2.2)
        _poly(p, [(5.5, 16), (4, 16), (4, 4), (16, 4), (16, 5.5)])
    elif name == "pin":
        p.drawLine(QPointF(9, 3), QPointF(15, 3)); p.drawLine(QPointF(10.5, 3), QPointF(10.5, 9))
        p.drawLine(QPointF(13.5, 3), QPointF(13.5, 9))
        _poly(p, [(7, 9), (17, 9), (14.5, 13.5), (14.5, 17), (9.5, 17), (9.5, 13.5), (7, 9)])
        p.drawLine(QPointF(12, 17), QPointF(12, 21.5))
    elif name == "check":
        _poly(p, [(5, 12.5), (10, 17.5), (19.5, 6.5)])
    elif name == "translate":
        p.drawLine(QPointF(3, 5), QPointF(13, 5)); p.drawLine(QPointF(8, 3), QPointF(8, 5))
        _poly(p, [(5, 5), (5.5, 10), (8, 13.5), (11, 15.5)])
        p.drawLine(QPointF(12, 21), QPointF(17, 11)); p.drawLine(QPointF(17, 11), QPointF(22, 21))
        p.drawLine(QPointF(14, 17.5), QPointF(20, 17.5))
    elif name == "command":
        p.drawRoundedRect(QRectF(8, 8, 8, 8), 1.5, 1.5)
        for cx, cy in ((6.5, 6.5), (17.5, 6.5), (6.5, 17.5), (17.5, 17.5)):
            p.drawEllipse(QPointF(cx, cy), 2.2, 2.2)
    elif name == "apps":
        for x in (5, 12, 19):
            for y in (5, 12, 19):
                p.drawRoundedRect(QRectF(x - 1.6, y - 1.6, 3.2, 3.2), 1, 1)
    elif name == "link":
        p.drawRoundedRect(QRectF(3.5, 8.5, 9, 7), 3.5, 3.5)
        p.drawRoundedRect(QRectF(11.5, 8.5, 9, 7), 3.5, 3.5)
        p.drawLine(QPointF(10, 12), QPointF(14, 12))
    elif name == "minimize":
        p.drawLine(QPointF(6, 17), QPointF(18, 17))
    elif name == "maximize":
        p.drawRoundedRect(QRectF(6.5, 6.5, 11, 11), 1.6, 1.6)
    elif name == "star":
        import math
        pts = []
        for i in range(10):
            r = 8.5 if i % 2 == 0 else 3.8
            a = math.pi / 2 + i * math.pi / 5
            pts.append((12 + r * math.cos(a), 12 - r * math.sin(a)))
        p.setBrush(c); p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
    elif name == "archive":
        p.drawRoundedRect(QRectF(3.5, 5, 17, 4), 1.2, 1.2)
        p.drawRoundedRect(QRectF(5.5, 9.5, 13, 9.5), 1.8, 1.8)
        p.drawLine(QPointF(10, 13.5), QPointF(14, 13.5))
    elif name == "shield":
        path = QPainterPath()
        path.moveTo(12, 2.8); path.lineTo(20, 6.2); path.lineTo(18.4, 14.2)
        path.lineTo(12, 21.2); path.lineTo(5.6, 14.2); path.lineTo(4, 6.2); path.closeSubpath()
        p.drawPath(path)
        _poly(p, [(8.8, 12), (11.2, 14.4), (15.6, 9.4)])
    elif name == "more":
        p.setBrush(c); p.setPen(Qt.PenStyle.NoPen)
        for x in (6, 12, 18):
            p.drawEllipse(QPointF(x, 12), 1.4, 1.4)
    elif name == "chevron_up":
        _poly(p, [(5, 15), (12, 8), (19, 15)])
    elif name == "chevron_down":
        _poly(p, [(5, 9), (12, 16), (19, 9)])
    elif name == "quick_note":
        p.drawRoundedRect(QRectF(3.5, 4.5, 11.5, 14.5), 2, 2)
        p.drawLine(QPointF(6.5, 9), QPointF(11, 9))
        p.drawLine(QPointF(6.5, 12), QPointF(10, 12))
        _poly(p, [(10.5, 18.5), (19.5, 9.5), (21, 11), (12, 20), (9, 21), (10, 18.5)])
        p.drawLine(QPointF(17.8, 11.2), QPointF(19.3, 12.7))
    elif name == "appearance":
        p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        half = QPainterPath()
        half.moveTo(12, 3.5)
        half.arcTo(QRectF(3.5, 3.5, 17, 17), 90, -180)
        half.closeSubpath()
        p.setBrush(c); p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(half)
    elif name == "snippets":
        _poly(p, [(8.5, 4), (6.5, 4), (6.5, 10), (4.5, 12), (6.5, 14), (6.5, 20), (8.5, 20)])
        _poly(p, [(15.5, 4), (17.5, 4), (17.5, 10), (19.5, 12), (17.5, 14), (17.5, 20), (15.5, 20)])
        p.drawLine(QPointF(9.5, 10.5), QPointF(14.5, 10.5))
        p.drawLine(QPointF(10, 14), QPointF(14, 14))
    elif name == "mark":
        _draw_mark(p, c)
    elif name == "mark_tile":
        _draw_mark_tile(p, c)


# ---- the launcher logo, traced from the brand artwork ------------------------------------------
# Reference artwork bounds x 358..795, y 123..563 are fitted into the 24x24 glyph box. Shapes are
# built at 100x so Qt's boolean operations keep the circle smooth, then scaled back down.
_MK_BIG = 100.0
_MK_S = 22.0 / 442.0 * _MK_BIG
_MK_CX, _MK_CY = 576.5, 343.0


def _mk_pt(x: float, y: float) -> QPointF:
    return QPointF((x - _MK_CX) * _MK_S + 12.0 * _MK_BIG, (y - _MK_CY) * _MK_S + 12.0 * _MK_BIG)


def _mk_rounded_poly(pts, radius: float) -> QPainterPath:
    """A closed polygon with every corner rounded."""
    pts = [(q.x(), q.y()) for q in pts]
    n = len(pts)
    path = QPainterPath()
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        v1 = (p0[0] - p1[0], p0[1] - p1[1]); v2 = (p2[0] - p1[0], p2[1] - p1[1])
        l1, l2 = math.hypot(*v1), math.hypot(*v2)
        r = min(radius, l1 / 2.2, l2 / 2.2)
        a = (p1[0] + v1[0] / l1 * r, p1[1] + v1[1] / l1 * r)
        b = (p1[0] + v2[0] / l2 * r, p1[1] + v2[1] / l2 * r)
        if i == 0:
            path.moveTo(QPointF(*a))
        else:
            path.lineTo(QPointF(*a))
        path.quadTo(QPointF(*p1), QPointF(*b))
    path.closeSubpath()
    return path


def _mk_capsule(x1: float, y1: float, x2: float, y2: float, w: float) -> QPainterPath:
    a, b = _mk_pt(x1, y1), _mk_pt(x2, y2)
    length = math.hypot(b.x() - a.x(), b.y() - a.y())
    ang = math.degrees(math.atan2(b.y() - a.y(), b.x() - a.x()))
    ww = w * _MK_S
    path = QPainterPath()
    path.addRoundedRect(QRectF(-ww / 2, -ww / 2, length + ww, ww), ww * 0.42, ww * 0.42)
    t = QTransform(); t.translate(a.x(), a.y()); t.rotate(ang)
    return t.map(path)


def _draw_mark(p: QPainter, c: QColor) -> None:
    """The launcher logo: a tilted tag with a magnifier-shaped cut-out and four strokes beside it."""
    accent = c if c.isValid() else QColor("#b8b8b8")
    strokes = QPainterPath()
    strokes.addPath(_mk_capsule(381, 341, 413, 373, 40))          # short capsule
    strokes.addPath(_mk_capsule(425, 297, 612, 490, 38))          # long capsule
    strokes.addPath(_mk_capsule(462, 424, 563, 535, 40))          # lower capsule
    spike = QPainterPath()                                         # the thin wedge
    spike.moveTo(_mk_pt(452, 246)); spike.lineTo(_mk_pt(484, 226)); spike.lineTo(_mk_pt(545, 351))
    spike.lineTo(_mk_pt(534, 353)); spike.closeSubpath()
    strokes.addPath(spike)

    head = _mk_rounded_poly([_mk_pt(586, 124), _mk_pt(795, 336), _mk_pt(661, 476), _mk_pt(506, 198)],
                            1.7 * _MK_BIG)
    circle = QPainterPath()
    circle.addEllipse(_mk_pt(650, 320), 55 * _MK_S, 55 * _MK_S)
    head = head.subtracted(circle.united(_mk_capsule(650, 320, 698, 372, 44)))

    down = QTransform.fromScale(1.0 / _MK_BIG, 1.0 / _MK_BIG)
    head, strokes = down.map(head), down.map(strokes)
    g = QLinearGradient(down.map(_mk_pt(520, 140)), down.map(_mk_pt(760, 470)))
    g.setColorAt(0.0, QColor("#f5f5f5")); g.setColorAt(0.55, QColor("#d0d0d0")); g.setColorAt(1.0, accent)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g); p.drawPath(head)
    g2 = QLinearGradient(down.map(_mk_pt(380, 300)), down.map(_mk_pt(560, 540)))
    g2.setColorAt(0.0, QColor("#ececec")); g2.setColorAt(1.0, QColor("#b0b0b0"))
    p.setBrush(g2); p.drawPath(strokes)


def _draw_mark_old(p: QPainter, c: QColor) -> None:
    """The previous launcher logo (kept for reference): a tilted squircle head and a fan of strokes.

    Drawn as a path so it scales cleanly to a tray icon, a window icon or a big hero mark.
    The white-to-blue gradient is part of the design, so the brush carries it.

    Geometry (in the 24x24 glyph space): the head sits in the upper right and the four strokes
    fan out to the lower left.  The strokes are parallel capsules that are deliberately kept
    apart -- they must never merge into one blob, which is what made the mark unreadable at
    small sizes.  They are drawn *first*, and clipped around the head's hole, so the cut-out
    stays a real knockout and the strokes read as coming from behind the head.
    """
    from PySide6.QtGui import QLinearGradient

    accent = c if c.isValid() else QColor("#b0b0b0")

    # ---- the head's geometry (shared by the strokes' clip and the head itself)
    hx, hy, hw, hh = 14.5, 9.4, 10.4, 9.8        # centre, width, height
    hrot, hole_r, hole_x, hole_y = -31.0, 2.8, 0.85, 0.6
    rad = math.radians(hrot)
    # the hole's centre in screen space, so the strokes can be clipped away from it
    cx = hx + hole_x * math.cos(rad) - hole_y * math.sin(rad)
    cy = hy + hole_x * math.sin(rad) + hole_y * math.cos(rad)

    # ---- the fan of strokes (behind the head)
    clip = QPainterPath()
    clip.addRect(QRectF(-2.0, -2.0, 28.0, 28.0))
    hole = QPainterPath()
    hole.addEllipse(QPointF(cx, cy), hole_r, hole_r)
    clip.addPath(hole)
    clip.setFillRule(Qt.FillRule.OddEvenFill)

    theta = 133.0                                 # the strokes run down and to the left
    t = math.radians(theta)
    dx, dy = math.cos(t), math.sin(t)
    nx, ny = math.sin(t), -math.cos(t)            # perpendicular: the fan's spread
    p.save()
    p.setClipPath(clip)
    p.setPen(Qt.PenStyle.NoPen)
    for i, length in enumerate((11.4, 10.6, 9.6, 8.6)):
        ax, ay = 10.3 + i * nx * 2.5, 12.3 + i * ny * 2.5
        p.save()
        p.translate(ax - dx * 0.5, ay - dy * 0.5)
        p.rotate(theta)
        bar = QPainterPath()
        bar.addRoundedRect(QRectF(0.0, -0.81, length, 1.62), 0.81, 0.81)
        g = QLinearGradient(0.0, 0.0, length, 0.0)
        g.setColorAt(0.0, QColor("#ededed"))
        g.setColorAt(0.5, QColor("#cfcfcf"))
        g.setColorAt(1.0, QColor("#9a9a9a"))
        p.setBrush(g)
        p.drawPath(bar)
        p.restore()
    p.restore()

    # ---- the head: a tilted squircle with a big round hole (odd-even fill cuts it out)
    p.save()
    p.translate(hx, hy)
    p.rotate(hrot)
    gradient = QLinearGradient(-6.0, -6.0, 6.0, 6.0)
    gradient.setColorAt(0.0, QColor("#ffffff"))
    gradient.setColorAt(0.45, QColor("#e8e8e8"))
    gradient.setColorAt(1.0, accent)
    head = QPainterPath()
    head.addRoundedRect(QRectF(-hw / 2, -hh / 2, hw, hh), 2.7, 2.7)
    hp = QPainterPath()
    hp.addEllipse(QPointF(hole_x, hole_y), hole_r, hole_r)
    head.addPath(hp)
    head.setFillRule(Qt.FillRule.OddEvenFill)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(gradient)
    p.drawPath(head)
    p.restore()


def _draw_mark_tile(p: QPainter, c: QColor) -> None:
    """The logo on its dark squircle tile — the app/tray icon."""
    from PySide6.QtGui import QLinearGradient

    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    tile = QLinearGradient(0.0, 0.0, 24.0, 24.0)
    tile.setColorAt(0.0, QColor("#1c1c1c"))
    tile.setColorAt(1.0, QColor("#0a0a0a"))
    p.setBrush(tile)
    p.drawRoundedRect(QRectF(0.5, 0.5, 23.0, 23.0), 5.5, 5.5)
    p.restore()
    p.save()
    p.translate(1.4, 1.4)
    p.scale(0.875, 0.875)
    _draw_mark(p, c)
    p.restore()


_cache: dict[tuple, QPixmap] = {}


def app_icon():
    """The app's own icon: assets/app.ico when it exists, the drawn mark otherwise.

    Windows gets the multi-size .ico (the shell picks 16 for the title bar, 32 for the
    tray, 256 for the large views); the drawn mark is only the fallback for a checkout
    without the asset.
    """
    from pathlib import Path

    from PySide6.QtGui import QIcon

    from . import theme

    path = Path(__file__).resolve().parents[2] / "assets" / "app.ico"
    if path.exists():
        icon = QIcon(str(path))
        if not icon.isNull():
            return icon
    return QIcon(glyph("mark_tile", 64, theme.ACCENT))


def glyph(name: str, size: int = 20, color: str | QColor = "#e8e8e8", dpr: float = 2.0) -> QPixmap:
    col = QColor(color)
    key = (name, size, col.name(QColor.NameFormat.HexArgb), dpr)
    if key in _cache:
        return _cache[key]
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 24, size / 24)
    _draw(name, p, col)
    p.end()
    _cache[key] = pm
    return pm
