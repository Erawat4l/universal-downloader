"""Crisp monochrome vector icons rendered via QPainter (SVG-equivalent paths)."""

from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

from .. import theme


def _stroke_pen(color: str, width: float = 1.9) -> QPen:
    return QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def draw_icon(painter: QPainter, name: str, size: int, color: str, stroke: float = 1.9) -> None:
    """Paint a 24x24 vector icon scaled cleanly to `size`."""
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    scale = max(1, size) / 24.0
    painter.scale(scale, scale)
    pen = _stroke_pen(color, stroke)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)

    key = (name or "").lower().strip()

    if key == "link":
        # Two diagonal/interlocked capsule links
        p1 = QPainterPath()
        p1.moveTo(10.0, 13.0)
        p1.cubicTo(11.1, 14.5, 13.4, 14.6, 14.8, 13.2)
        p1.lineTo(17.8, 10.2)
        p1.cubicTo(19.6, 8.4, 19.6, 5.5, 17.8, 3.8)
        p1.cubicTo(16.0, 2.0, 13.1, 2.0, 11.4, 3.8)
        p1.lineTo(9.7, 5.5)
        painter.drawPath(p1)

        p2 = QPainterPath()
        p2.moveTo(14.0, 11.0)
        p2.cubicTo(12.9, 9.5, 10.6, 9.4, 9.2, 10.8)
        p2.lineTo(6.2, 13.8)
        p2.cubicTo(4.4, 15.6, 4.4, 18.5, 6.2, 20.2)
        p2.cubicTo(8.0, 22.0, 10.9, 22.0, 12.6, 20.2)
        p2.lineTo(14.3, 18.5)
        painter.drawPath(p2)

    elif key == "folder":
        path = QPainterPath()
        path.moveTo(3.0, 6.5)
        path.quadTo(3.0, 4.5, 5.0, 4.5)
        path.lineTo(9.5, 4.5)
        path.lineTo(11.5, 7.0)
        path.lineTo(19.0, 7.0)
        path.quadTo(21.0, 7.0, 21.0, 9.0)
        path.lineTo(21.0, 17.5)
        path.quadTo(21.0, 19.5, 19.0, 19.5)
        path.lineTo(5.0, 19.5)
        path.quadTo(3.0, 19.5, 3.0, 17.5)
        path.closeSubpath()
        painter.drawPath(path)

    elif key == "search":
        painter.drawEllipse(QPointF(10.5, 10.5), 6.2, 6.2)
        painter.drawLine(QPointF(15.2, 15.2), QPointF(20.0, 20.0))

    elif key == "back":
        painter.drawLine(QPointF(19.5, 12.0), QPointF(5.0, 12.0))
        painter.drawPolyline(QPolygonF([QPointF(11.0, 6.0), QPointF(5.0, 12.0), QPointF(11.0, 18.0)]))

    elif key in ("chevron", "chevron_right"):
        painter.drawPolyline(QPolygonF([QPointF(9.5, 6.0), QPointF(15.5, 12.0), QPointF(9.5, 18.0)]))

    elif key == "chevron_down":
        painter.drawPolyline(QPolygonF([QPointF(6.0, 9.5), QPointF(12.0, 15.5), QPointF(18.0, 9.5)]))

    elif key == "chevron_up":
        painter.drawPolyline(QPolygonF([QPointF(6.0, 14.5), QPointF(12.0, 8.5), QPointF(18.0, 14.5)]))

    elif key == "pencil":
        path = QPainterPath()
        path.moveTo(15.5, 4.0)
        path.lineTo(20.0, 8.5)
        path.lineTo(8.5, 20.0)
        path.lineTo(4.0, 20.0)
        path.lineTo(4.0, 15.5)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPointF(13.0, 6.5), QPointF(17.5, 11.0))

    elif key == "check":
        painter.drawPolyline(QPolygonF([QPointF(4.8, 12.5), QPointF(9.8, 17.2), QPointF(19.2, 6.8)]))

    elif key == "copy":
        painter.drawRoundedRect(QRectF(9.0, 9.0, 11.5, 11.5), 2.2, 2.2)
        path = QPainterPath()
        path.moveTo(15.0, 9.0)
        path.lineTo(15.0, 5.7)
        path.quadTo(15.0, 3.8, 13.0, 3.8)
        path.lineTo(5.8, 3.8)
        path.quadTo(3.8, 3.8, 3.8, 5.8)
        path.lineTo(3.8, 13.0)
        path.quadTo(3.8, 15.0, 5.7, 15.0)
        path.lineTo(9.0, 15.0)
        painter.drawPath(path)

    elif key == "play":
        tri = QPolygonF([QPointF(7.0, 5.0), QPointF(19.0, 12.0), QPointF(7.0, 19.0)])
        painter.setBrush(QColor(color))
        painter.drawPolygon(tri)

    elif key == "pause":
        painter.setBrush(QColor(color))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(QRectF(6.5, 5.0, 3.8, 14.0), 1.3, 1.3)
        painter.drawRoundedRect(QRectF(13.7, 5.0, 3.8, 14.0), 1.3, 1.3)

    elif key == "close":
        painter.drawLine(QPointF(6.0, 6.0), QPointF(18.0, 18.0))
        painter.drawLine(QPointF(18.0, 6.0), QPointF(6.0, 18.0))

    elif key in ("download", "activity"):
        painter.drawLine(QPointF(12.0, 4.0), QPointF(12.0, 15.0))
        painter.drawPolyline(QPolygonF([QPointF(7.2, 10.5), QPointF(12.0, 15.2), QPointF(16.8, 10.5)]))
        path = QPainterPath()
        path.moveTo(4.5, 15.8)
        path.lineTo(4.5, 18.5)
        path.quadTo(4.5, 19.8, 5.8, 19.8)
        path.lineTo(18.2, 19.8)
        path.quadTo(19.5, 19.8, 19.5, 18.5)
        path.lineTo(19.5, 15.8)
        painter.drawPath(path)

    elif key == "home":
        path = QPainterPath()
        path.moveTo(3.5, 10.5)
        path.lineTo(12.0, 3.5)
        path.lineTo(20.5, 10.5)
        path.moveTo(5.8, 9.2)
        path.lineTo(5.8, 19.5)
        path.lineTo(18.2, 19.5)
        path.lineTo(18.2, 9.2)
        path.moveTo(9.8, 19.5)
        path.lineTo(9.8, 13.8)
        path.lineTo(14.2, 13.8)
        path.lineTo(14.2, 19.5)
        painter.drawPath(path)

    elif key == "library":
        path = QPainterPath()
        path.moveTo(3.5, 6.5)
        path.quadTo(3.5, 4.5, 5.5, 4.5)
        path.lineTo(9.8, 4.5)
        path.lineTo(11.6, 6.8)
        path.lineTo(18.5, 6.8)
        path.quadTo(20.5, 6.8, 20.5, 8.8)
        path.lineTo(20.5, 17.5)
        path.quadTo(20.5, 19.5, 18.5, 19.5)
        path.lineTo(5.5, 19.5)
        path.quadTo(3.5, 19.5, 3.5, 17.5)
        path.closeSubpath()
        painter.drawPath(path)

    elif key == "settings":
        points = []
        for i in range(24):
            radius = 9.4 if i % 3 else 7.1
            angle = math.pi * 2 * i / 24.0 - math.pi / 2.0
            points.append(QPointF(12.0 + radius * math.cos(angle), 12.0 + radius * math.sin(angle)))
        painter.drawPolygon(QPolygonF(points))
        painter.drawEllipse(QPointF(12.0, 12.0), 3.0, 3.0)

    elif key == "refresh":
        painter.drawArc(QRectF(4.8, 4.8, 14.4, 14.4), 35 * 16, 290 * 16)
        painter.drawPolyline(QPolygonF([QPointF(16.0, 4.5), QPointF(19.5, 6.5), QPointF(17.5, 10.0)]))

    elif key == "lock":
        painter.drawRoundedRect(QRectF(5.5, 10.5, 13.0, 9.5), 2.2, 2.2)
        path = QPainterPath()
        path.moveTo(8.2, 10.5)
        path.lineTo(8.2, 7.6)
        path.cubicTo(8.2, 5.0, 15.8, 5.0, 15.8, 7.6)
        path.lineTo(15.8, 10.5)
        painter.drawPath(path)

    elif key == "unlock":
        painter.drawRoundedRect(QRectF(5.5, 10.5, 13.0, 9.5), 2.2, 2.2)
        path = QPainterPath()
        path.moveTo(8.2, 10.5)
        path.lineTo(8.2, 7.2)
        path.cubicTo(8.2, 4.8, 15.5, 4.8, 15.8, 7.0)
        painter.drawPath(path)

    elif key == "volume":
        poly = QPolygonF([
            QPointF(4.5, 9.5), QPointF(8.5, 9.5), QPointF(13.2, 5.5),
            QPointF(13.2, 18.5), QPointF(8.5, 14.5), QPointF(4.5, 14.5),
        ])
        painter.drawPolygon(poly)
        painter.drawArc(QRectF(14.0, 8.2, 4.5, 7.6), -65 * 16, 130 * 16)
        painter.drawArc(QRectF(15.5, 5.8, 5.8, 12.4), -65 * 16, 130 * 16)

    elif key == "mute":
        poly = QPolygonF([
            QPointF(4.5, 9.5), QPointF(8.5, 9.5), QPointF(13.2, 5.5),
            QPointF(13.2, 18.5), QPointF(8.5, 14.5), QPointF(4.5, 14.5),
        ])
        painter.drawPolygon(poly)
        painter.drawLine(QPointF(16.2, 9.2), QPointF(20.5, 14.8))
        painter.drawLine(QPointF(20.5, 9.2), QPointF(16.2, 14.8))

    elif key == "fullscreen":
        painter.drawPolyline(QPolygonF([QPointF(4.5, 9.0), QPointF(4.5, 4.5), QPointF(9.0, 4.5)]))
        painter.drawPolyline(QPolygonF([QPointF(15.0, 4.5), QPointF(19.5, 4.5), QPointF(19.5, 9.0)]))
        painter.drawPolyline(QPolygonF([QPointF(19.5, 15.0), QPointF(19.5, 19.5), QPointF(15.0, 19.5)]))
        painter.drawPolyline(QPolygonF([QPointF(9.0, 19.5), QPointF(4.5, 19.5), QPointF(4.5, 15.0)]))

    elif key == "subtitles":
        painter.drawRoundedRect(QRectF(3.5, 5.5, 17.0, 13.0), 2.5, 2.5)
        painter.drawLine(QPointF(7.0, 13.0), QPointF(11.0, 13.0))
        painter.drawLine(QPointF(13.0, 13.0), QPointF(17.0, 13.0))
        painter.drawLine(QPointF(7.0, 15.8), QPointF(14.5, 15.8))

    elif key == "info":
        painter.drawEllipse(QPointF(12.0, 12.0), 8.5, 8.5)
        painter.drawLine(QPointF(12.0, 11.2), QPointF(12.0, 16.0))
        painter.setBrush(QColor(color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(12.0, 8.2), 1.1, 1.1)

    elif key == "rewind10":
        painter.drawArc(QRectF(5.0, 5.5, 14.0, 14.0), 90 * 16, -270 * 16)
        painter.drawPolyline(QPolygonF([QPointF(9.0, 3.8), QPointF(12.5, 5.5), QPointF(9.5, 7.8)]))

    elif key == "forward10":
        painter.drawArc(QRectF(5.0, 5.5, 14.0, 14.0), 90 * 16, 270 * 16)
        painter.drawPolyline(QPolygonF([QPointF(15.0, 3.8), QPointF(11.5, 5.5), QPointF(14.5, 7.8)]))

    else:
        painter.drawEllipse(QPointF(12.0, 12.0), 6.0, 6.0)

    painter.restore()


@lru_cache(maxsize=256)
def pixmap(name: str, color: str = theme.ARC_WHITE, size: int = 18, stroke: float = 1.9) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    draw_icon(p, name, size, color, stroke)
    p.end()
    return pm


def icon(name: str, color: str = theme.ARC_WHITE, size: int = 18, stroke: float = 1.9) -> QIcon:
    q = QIcon()
    q.addPixmap(pixmap(name, color, size, stroke), QIcon.Normal, QIcon.Off)
    q.addPixmap(pixmap(name, color, size, stroke), QIcon.Active, QIcon.Off)
    q.addPixmap(pixmap(name, color, size, stroke), QIcon.Disabled, QIcon.Off)
    return q


def nav_icon(name: str) -> QIcon:
    q = QIcon()
    q.addPixmap(pixmap(name, theme.ARC_MUTED, 20), QIcon.Normal, QIcon.Off)
    q.addPixmap(pixmap(name, theme.ARC_WHITE, 20), QIcon.Active, QIcon.Off)
    q.addPixmap(pixmap(name, theme.ARC_BLACK, 20), QIcon.Normal, QIcon.On)
    return q
