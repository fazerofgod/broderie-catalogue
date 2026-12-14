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
    """Ombres Lovable, interpolées par `prog` : repos « card » (0 1 2 .05 + 0 1 3 .06) → survol « pop »
    (0 8 24 .12 + 0 2 6 .06). Chaque couche = (décalage y, flou, alpha) ; le flou est peint en rectangles concentriques."""
    layers = ((1 + 7 * prog, 2 + 22 * prog, 0.05 + 0.07 * prog), (1 + prog, 3 + 3 * prog, 0.06))
    out = QPainterPath()
    out.addRect(card.adjusted(-PAD, -PAD, PAD, PAD))
    hole = QPainterPath()
    hole.addRoundedRect(card, radius, radius)
    p.save()
    p.setClipPath(out.subtracted(hole), Qt.ClipOperation.IntersectClip)
    p.setPen(Qt.PenStyle.NoPen)
    for dy, blur, a in layers:
        steps = max(2, round(min(blur, PAD) / 1.5))
        for k in range(1, steps + 1):
            g = blur / 2 * k / steps
            p.setBrush(tk.alpha(t.shadow, a * (0.55 if t.dark else 0.4) / steps * 2))
            p.drawRoundedRect(card.adjusted(-g, -g, g, g).translated(0, dy), radius + g, radius + g)
    p.restore()
