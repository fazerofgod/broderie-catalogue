"""Curseurs de l'Atelier : icône de l'outil (icons.SHAPES, jetons du thème) + badge, 32 px, en cache."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QCursor, QPainter, QPen, QPixmap

from ui.atelier.toolbar import tool_specs
from ui.theme import icons, tokens as tk

SIZE, DPR = 32, 2
_NATIVE = {"arrow": Qt.CursorShape.ArrowCursor, "hand": Qt.CursorShape.OpenHandCursor}   # Qt ferme la main pendant le glisser
_FACE = {"nodes": "tool-select"}                    # flèche creuse de sélection directe
_HOT = {"nodes": (6.0, 3.5), "zoom": (10.5, 10.5), "pipette": (4.0, 20.0)}  # pointe, dans la grille 24×24 de l'icône
_ALT = {"zoom": "-"}                                # badge quand Option est maintenu
_cache: dict[tuple, QCursor] = {}


def _badge(p: QPainter, badge: str) -> None:
    c, r = QPointF(25, 25), 5.0
    if badge == "o":
        p.drawEllipse(QPointF(16, 16), 9, 9)
        p.drawPoint(QPointF(16, 16))
    elif badge in ("+", "-", "="):
        p.drawLine(QPointF(c.x() - r, c.y()), QPointF(c.x() + r, c.y()))
        if badge == "+":
            p.drawLine(QPointF(c.x(), c.y() - r), QPointF(c.x(), c.y() + r))
        elif badge == "=":
            p.drawLine(QPointF(c.x() - r, c.y() + 3), QPointF(c.x() + r, c.y() + 3))
    elif badge == "^":
        p.drawPolyline([QPointF(c.x() - r, c.y() + 3), QPointF(c.x(), c.y() - 3), QPointF(c.x() + r, c.y() + 3)])
    elif badge == "x":
        p.drawLine(QPointF(16, 3), QPointF(16, 29))
        p.drawLine(QPointF(3, 16), QPointF(29, 16))


def cursor_for(tool: str, mods: Qt.KeyboardModifier, t: tk.Tokens) -> QCursor:
    spec = next(s for s in tool_specs() if s.name == tool)
    if spec.cursor in _NATIVE:
        return QCursor(_NATIVE[spec.cursor])
    badge = _ALT.get(tool, spec.cursor) if mods & Qt.KeyboardModifier.AltModifier else spec.cursor
    key = (tool, badge, t.name)
    if key not in _cache:
        px = QPixmap(SIZE * DPR, SIZE * DPR)
        px.fill(Qt.GlobalColor.transparent)
        p = QPainter(px)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(DPR, DPR)
        p.drawPixmap(QRectF(3, 3, 26, 26), icons.pixmap(_FACE.get(tool, spec.icon), t.text, 26 * DPR, DPR), QRectF(0, 0, 26 * DPR, 26 * DPR))
        pen = QPen(tk.qcolor(t.accent), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        _badge(p, badge)
        p.end()
        px.setDevicePixelRatio(DPR)
        hx, hy = _HOT.get(tool, (12.0, 12.0))
        _cache[key] = QCursor(px, round(3 + hx * 26 / 24), round(3 + hy * 26 / 24))
    return _cache[key]
