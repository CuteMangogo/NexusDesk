"""Crisp vector QPainter icon generator for NexusDesk v3 (Neutral Titanium theme)."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)


def _new_canvas(size: int, dpr: int = 2) -> tuple[QPixmap, QPainter]:
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    return pm, p


def make_nexus_logo(size: int = 22) -> QPixmap:
    """Geometric prism emblem in sapphire-violet-cyan gradient."""
    pm, p = _new_canvas(size)
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#4F46E5"))
    grad.setColorAt(0.55, QColor("#2563EB"))
    grad.setColorAt(1.0, QColor("#0891B2"))

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(grad))
    p.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), size * 0.28, size * 0.28)

    pen = QPen(QColor("#FFFFFF"), max(1.6, size * 0.095))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    m = size * 0.27
    p.drawLine(QPointF(m, size - m), QPointF(m, m))
    p.drawLine(QPointF(m, m), QPointF(size - m, size - m))
    p.drawLine(QPointF(size - m, size - m), QPointF(size - m, m))
    p.end()
    return pm


def make_brand_pixmap(slot_key: str, size: int = 18) -> QPixmap:
    """Crisp minimalist brand emblem for DSH, Antigravity, or Gemini."""
    pm, p = _new_canvas(size)
    cx, cy = size / 2.0, size / 2.0

    if slot_key == "dsh":
        grad = QLinearGradient(0, 0, size, size)
        grad.setColorAt(0.0, QColor("#3B82F6"))
        grad.setColorAt(1.0, QColor("#1D4ED8"))
        pen = QPen(QBrush(grad), max(1.6, size * 0.105))
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        r = size * 0.38
        path = QPainterPath()
        for i in range(6):
            ang = math.radians(60 * i - 30)
            pt = QPointF(cx + r * math.cos(ang), cy + r * math.sin(ang))
            if i == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        path.closeSubpath()
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(grad))
        p.drawEllipse(QPointF(cx, cy), size * 0.13, size * 0.13)

    elif slot_key == "antigravity":
        grad = QLinearGradient(0, size, size, 0)
        grad.setColorAt(0.0, QColor("#6D28D9"))
        grad.setColorAt(1.0, QColor("#9333EA"))
        pen = QPen(QBrush(grad), max(1.6, size * 0.10))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(cx - size * 0.28, cy + size * 0.30)
        path.quadTo(cx, cy - size * 0.56, cx + size * 0.28, cy + size * 0.30)
        p.drawPath(path)
        p.drawLine(QPointF(cx - size * 0.22, cy + size * 0.06), QPointF(cx + size * 0.22, cy + size * 0.06))

    else:
        grad = QLinearGradient(0, 0, size, size)
        grad.setColorAt(0.0, QColor("#0284C7"))
        grad.setColorAt(0.5, QColor("#0891B2"))
        grad.setColorAt(1.0, QColor("#6366F1"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(grad))
        r = size * 0.42
        k = size * 0.09
        path = QPainterPath()
        path.moveTo(cx, cy - r)
        path.quadTo(cx + k, cy - k, cx + r, cy)
        path.quadTo(cx + k, cy + k, cx, cy + r)
        path.quadTo(cx - k, cy + k, cx - r, cy)
        path.quadTo(cx - k, cy - k, cx, cy - r)
        path.closeSubpath()
        p.drawPath(path)

    p.end()
    return pm


def make_icon(name: str, color: str = "#475569", size: int = 16) -> QIcon:
    """Crisp 1.6px vector icons including native window controls (minimize/maximize/restore/close)."""
    pm, p = _new_canvas(size)
    pen = QPen(QColor(color), max(1.4, size * 0.095))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    s = float(size)
    cx, cy = s / 2.0, s / 2.0

    if name == "chat":
        path = QPainterPath()
        path.addRoundedRect(QRectF(s * 0.14, s * 0.16, s * 0.72, s * 0.52), s * 0.14, s * 0.14)
        p.drawPath(path)
        p.drawLine(QPointF(s * 0.30, s * 0.68), QPointF(s * 0.22, s * 0.84))
        p.drawLine(QPointF(s * 0.22, s * 0.84), QPointF(s * 0.44, s * 0.68))

    elif name == "refresh":
        r = QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64)
        p.drawArc(r, 35 * 16, 290 * 16)
        p.drawLine(QPointF(s * 0.78, s * 0.18), QPointF(s * 0.78, s * 0.38))
        p.drawLine(QPointF(s * 0.58, s * 0.38), QPointF(s * 0.78, s * 0.38))

    elif name == "detach":
        p.drawLine(QPointF(s * 0.54, s * 0.20), QPointF(s * 0.82, s * 0.20))
        p.drawLine(QPointF(s * 0.82, s * 0.20), QPointF(s * 0.82, s * 0.48))
        p.drawLine(QPointF(s * 0.46, s * 0.54), QPointF(s * 0.82, s * 0.20))
        path = QPainterPath()
        path.moveTo(s * 0.42, s * 0.24)
        path.lineTo(s * 0.22, s * 0.24)
        path.lineTo(s * 0.22, s * 0.78)
        path.lineTo(s * 0.76, s * 0.78)
        path.lineTo(s * 0.76, s * 0.58)
        p.drawPath(path)

    elif name == "settings":
        p.drawEllipse(QPointF(cx, cy), s * 0.17, s * 0.17)
        for i in range(8):
            ang = math.radians(i * 45)
            p.drawLine(
                QPointF(cx + s * 0.26 * math.cos(ang), cy + s * 0.26 * math.sin(ang)),
                QPointF(cx + s * 0.39 * math.cos(ang), cy + s * 0.39 * math.sin(ang)),
            )

    elif name == "plus":
        p.drawLine(QPointF(cx, s * 0.22), QPointF(cx, s * 0.78))
        p.drawLine(QPointF(s * 0.22, cy), QPointF(s * 0.78, cy))

    elif name == "close":
        p.drawLine(QPointF(s * 0.26, s * 0.26), QPointF(s * 0.74, s * 0.74))
        p.drawLine(QPointF(s * 0.74, s * 0.26), QPointF(s * 0.26, s * 0.74))

    elif name == "minimize":
        p.drawLine(QPointF(s * 0.22, cy), QPointF(s * 0.78, cy))

    elif name == "maximize":
        p.drawRoundedRect(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56), s * 0.08, s * 0.08)

    elif name == "restore":
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.32, s * 0.48, s * 0.48), s * 0.06, s * 0.06)
        path = QPainterPath()
        path.moveTo(s * 0.34, s * 0.32)
        path.lineTo(s * 0.34, s * 0.20)
        path.lineTo(s * 0.80, s * 0.20)
        path.lineTo(s * 0.80, s * 0.66)
        path.lineTo(s * 0.68, s * 0.66)
        p.drawPath(path)

    elif name == "chevron_down":
        p.drawLine(QPointF(s * 0.26, s * 0.38), QPointF(cx, s * 0.64))
        p.drawLine(QPointF(cx, s * 0.64), QPointF(s * 0.74, s * 0.38))

    elif name == "eye":
        path = QPainterPath()
        path.moveTo(s * 0.12, cy)
        path.quadTo(cx, s * 0.14, s * 0.88, cy)
        path.quadTo(cx, s * 0.86, s * 0.12, cy)
        p.drawPath(path)
        p.drawEllipse(QPointF(cx, cy), s * 0.13, s * 0.13)

    elif name == "users":
        p.drawEllipse(QPointF(s * 0.40, s * 0.34), s * 0.14, s * 0.14)
        arc = QPainterPath()
        arc.moveTo(s * 0.16, s * 0.78)
        arc.quadTo(s * 0.40, s * 0.52, s * 0.64, s * 0.78)
        p.drawPath(arc)
        p.drawEllipse(QPointF(s * 0.68, s * 0.38), s * 0.10, s * 0.10)

    elif name == "send":
        p.drawLine(QPointF(cx, s * 0.76), QPointF(cx, s * 0.24))
        p.drawLine(QPointF(s * 0.28, s * 0.46), QPointF(cx, s * 0.24))
        p.drawLine(QPointF(s * 0.72, s * 0.46), QPointF(cx, s * 0.24))

    elif name == "copy":
        p.drawRoundedRect(QRectF(s * 0.34, s * 0.32, s * 0.48, s * 0.50), s * 0.08, s * 0.08)
        path = QPainterPath()
        path.moveTo(s * 0.64, s * 0.32)
        path.lineTo(s * 0.64, s * 0.18)
        path.lineTo(s * 0.18, s * 0.18)
        path.lineTo(s * 0.18, s * 0.68)
        path.lineTo(s * 0.34, s * 0.68)
        p.drawPath(path)

    elif name == "back":
        p.drawLine(QPointF(s * 0.74, cy), QPointF(s * 0.26, cy))
        p.drawLine(QPointF(s * 0.48, s * 0.28), QPointF(s * 0.26, cy))
        p.drawLine(QPointF(s * 0.48, s * 0.72), QPointF(s * 0.26, cy))

    elif name == "search":
        p.drawEllipse(QPointF(s * 0.44, s * 0.44), s * 0.24, s * 0.24)
        p.drawLine(QPointF(s * 0.62, s * 0.62), QPointF(s * 0.84, s * 0.84))

    elif name == "check":
        p.drawLine(QPointF(s * 0.20, s * 0.52), QPointF(s * 0.42, s * 0.74))
        p.drawLine(QPointF(s * 0.42, s * 0.74), QPointF(s * 0.82, s * 0.28))

    elif name == "reply":
        p.drawLine(QPointF(s * 0.42, s * 0.24), QPointF(s * 0.18, s * 0.46))
        p.drawLine(QPointF(s * 0.18, s * 0.46), QPointF(s * 0.42, s * 0.68))
        path = QPainterPath()
        path.moveTo(s * 0.20, s * 0.46)
        path.lineTo(s * 0.62, s * 0.46)
        path.quadTo(s * 0.84, s * 0.46, s * 0.84, s * 0.74)
        p.drawPath(path)

    elif name == "bolt":
        path = QPainterPath()
        path.moveTo(s * 0.56, s * 0.14)
        path.lineTo(s * 0.26, s * 0.54)
        path.lineTo(s * 0.50, s * 0.54)
        path.lineTo(s * 0.44, s * 0.86)
        path.lineTo(s * 0.74, s * 0.46)
        path.lineTo(s * 0.50, s * 0.46)
        path.closeSubpath()
        p.drawPath(path)

    elif name == "command":
        r = s * 0.13
        p.drawRoundedRect(QRectF(s * 0.36, s * 0.36, s * 0.28, s * 0.28), 1, 1)
        p.drawEllipse(QPointF(s * 0.26, s * 0.26), r, r)
        p.drawEllipse(QPointF(s * 0.74, s * 0.26), r, r)
        p.drawEllipse(QPointF(s * 0.26, s * 0.74), r, r)
        p.drawEllipse(QPointF(s * 0.74, s * 0.74), r, r)

    elif name == "filter":
        p.drawLine(QPointF(s * 0.16, s * 0.26), QPointF(s * 0.84, s * 0.26))
        p.drawLine(QPointF(s * 0.28, s * 0.50), QPointF(s * 0.72, s * 0.50))
        p.drawLine(QPointF(s * 0.40, s * 0.74), QPointF(s * 0.60, s * 0.74))

    p.end()
    return QIcon(pm)
