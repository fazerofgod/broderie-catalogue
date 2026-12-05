"""Survol animé et ombre portée peinte pour les vignettes dessinées par un delegate (pas de widgets, donc pas
de QGraphicsDropShadowEffect)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath

from ui import anim
from ui.theme import tokens as tk

LIFT = 2.0                      # remontée max (px) au survol
PAD = 8                         # marge de repeinture autour d'une carte (ombre + remontée)


class HoverFx(QObject):
    """Progression de survol 0 → 1 par ligne d'une vue à mouse tracking, animée (FAST)."""

    def __init__(self, view) -> None:
        super().__init__(view)
        self.view = view
        self.prog: dict[int, float] = {}
        self._anims: dict[int, object] = {}
        self._cur: int | None = None
        view.entered.connect(lambda i: self._enter(i.row()))
        view.viewportEntered.connect(lambda: self._enter(None))
        view.viewport().installEventFilter(self)

    def p(self, row: int) -> float:
        return self.prog.get(row, 0.0)

    def eventFilter(self, obj, e) -> bool:
        if e.type() == QEvent.Type.Leave:
            self._enter(None)
        return False

    def _enter(self, row: int | None) -> None:
        if row == self._cur:
            return
        old, self._cur = self._cur, row
        if old is not None:
            self._go(old, 0.0)
        if row is not None:
            self._go(row, 1.0)

    def _go(self, row: int, end: float) -> None:
        anim.stop(self._anims.pop(row, None))
        self._anims[row] = anim.value(self, self.p(row), end, lambda v, r=row: self._set(r, v), None, anim.FAST)

    def _set(self, row: int, v: float) -> None:
        if v <= 0:
            self.prog.pop(row, None)
        else:
            self.prog[row] = float(v)
        m = self.view.model()
        if m is not None and 0 <= row < m.rowCount():
            r = self.view.visualRect(m.index(row, 0))
            self.view.viewport().update(r.adjusted(-PAD, -PAD, PAD, PAD))


def paint_shadow(p: QPainter, card: QRectF, radius: float, t: tk.Tokens, prog: float = 0.0) -> None:
    """3 rectangles arrondis concentriques (≈ 2 % chacun, cumulés 6 % près de la carte), clippés hors de la carte."""
    base = 0.012 if t.dark else 0.02
    off = 1.0 + 1.5 * prog
    out = QPainterPath()
    out.addRect(card.adjusted(-PAD, -PAD, PAD, PAD))
    hole = QPainterPath()
    hole.addRoundedRect(card, radius, radius)
    p.save()
    p.setClipPath(out.subtracted(hole), Qt.ClipOperation.IntersectClip)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(tk.alpha(tk.SHADOW, base * (1 + 0.5 * prog)))
    for k in (1, 2, 3):
        g = k * (1 + 0.3 * prog)
        p.drawRoundedRect(card.adjusted(-g, -g, g, g).translated(0, off), radius + g, radius + g)
    p.restore()
