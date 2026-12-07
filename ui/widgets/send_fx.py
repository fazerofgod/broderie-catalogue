"""Petits éléments visuels du dialogue d'envoi : médaillon, pastille, coche tracée, tremblement d'erreur.

Couleurs : uniquement les jetons du thème (tokens_for) ou les rôles QSS ; animations via ui.anim.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QLabel, QWidget

from ui import anim
from ui.theme import icons
from ui.widgets.color_model import tokens_for


def _tone_color(tone: str) -> str:
    t = tokens_for()
    return {"ok": t.success, "warn": t.warning, "error": t.danger}.get(tone, t.accent)


class Medallion(QWidget):
    """Pictogramme dans un disque teinté (ton : ok | warn | error | accent)."""

    def __init__(self, icon_name: str, tone: str = "accent", size: int = 48) -> None:
        super().__init__()
        self._icon, self._tone, self._size = icon_name, tone, size
        self.setFixedSize(size, size)
        self._timer = QTimer(self)
        self._timer.setInterval(1100)
        self._timer.timeout.connect(lambda: anim.pulse(self, 2 * anim.NORMAL, 0.55))

    def set_look(self, icon_name: str, tone: str) -> None:
        self._icon, self._tone = icon_name, tone
        self.update()

    def start_pulse(self) -> None:
        self._timer.start()

    def stop_pulse(self) -> None:
        self._timer.stop()

    def paintEvent(self, _e) -> None:
        col = QColor.fromString(_tone_color(self._tone))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        disc = QColor.fromString(col.name())        # copie : l'alpha du disque ne touche pas le pictogramme
        disc.setAlphaF(0.16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(disc)
        p.drawEllipse(QRectF(0, 0, self._size, self._size))
        px = icons.pixmap(self._icon, col.name(), round(self._size * 0.5))
        side = self._size * 0.5
        p.drawPixmap(QRectF((self._size - side) / 2, (self._size - side) / 2, side, side).toRect(), px)


class Badge(QLabel):
    """Pastille de texte (ton : ok | warn | neutral), stylée par le rôle QSS « tagbadge »."""

    def __init__(self, text: str, tone: str = "neutral") -> None:
        super().__init__(text)
        self.setProperty("role", "tagbadge")
        self.setProperty("tone", tone)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)


class CheckAnim(QWidget):
    """Coche tracée progressivement (immédiate si les animations sont coupées)."""

    _PTS = (QPointF(0.18, 0.55), QPointF(0.42, 0.78), QPointF(0.84, 0.28))

    def __init__(self, size: int = 28) -> None:
        super().__init__()
        self.progress = 0.0
        self.setFixedSize(size, size)

    def sizeHint(self) -> QSize:
        return self.size()

    def start(self) -> None:
        self.progress = 0.0
        anim.value(self, 0.0, 1.0, self._set, ms=2 * anim.NORMAL)

    def _set(self, v: float) -> None:
        self.progress = float(v)
        self.update()

    def paintEvent(self, _e) -> None:
        w, h = self.width(), self.height()
        pts = [QPointF(q.x() * w, q.y() * h) for q in self._PTS]
        seg = [math.dist((a.x(), a.y()), (b.x(), b.y())) for a, b in zip(pts, pts[1:])]
        left = self.progress * sum(seg)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor.fromString(_tone_color("ok")), 2.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        for (a, b), ln in zip(zip(pts, pts[1:]), seg):
            if left <= 0:
                break
            f = min(1.0, left / ln)
            p.drawLine(a, QPointF(a.x() + (b.x() - a.x()) * f, a.y() + (b.y() - a.y()) * f))
            left -= ln


def shake(w: QWidget) -> None:
    """Léger tremblement horizontal (erreur) ; sans effet si les animations sont coupées."""
    if not anim.enabled():
        return
    base = w.pos()
    anim.value(w, 0.0, 1.0, lambda v: w.move(base.x() + round(math.sin(v * math.pi * 6) * 5 * (1 - v)), base.y()),
               on_done=lambda: w.move(base), ms=2 * anim.NORMAL, easing=QEasingCurve.Type.Linear)


class ClickablePanel(QFrame):
    """Carte cliquable (souris, Entrée, Espace) : curseur main, focus clavier."""

    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setProperty("role", "panel")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(e)
