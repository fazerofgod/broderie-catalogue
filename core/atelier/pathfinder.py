"""Pathfinder de base (sans widgets) : opérations booléennes sur des PathSource placées, via QPainterPath."""
from __future__ import annotations

from functools import reduce

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainterPath

from core.atelier.digitize.params import Cubic, PathSource
from core.atelier.shapes import _poly

Placed = tuple[PathSource, float, float]       # source, dx_mm, dy_mm


def to_qpath(src: PathSource, dx_mm: float = 0.0, dy_mm: float = 0.0) -> QPainterPath:
    """Chemin placé (mm) en règle pair-impair ; les tracés ouverts sont fermés (un trait n'a pas de surface)."""
    qp = QPainterPath()
    for b in src.subpaths:
        if not b:
            continue
        qp.moveTo(b[0][0][0] + dx_mm, b[0][0][1] + dy_mm)
        for _, p1, p2, p3 in b:
            qp.cubicTo(p1[0] + dx_mm, p1[1] + dy_mm, p2[0] + dx_mm, p2[1] + dy_mm, p3[0] + dx_mm, p3[1] + dy_mm)
        qp.closeSubpath()
    qp.setFillRule(Qt.OddEvenFill)
    return qp


def from_qpath(path: QPainterPath) -> list[list[Cubic]]:
    # shortcut: courbes aplaties en segments droits (précision 1 px/mm), pas de re-ajustement de Bézier ; à reprendre si la fidélité des arcs compte
    subs = []
    for poly in path.toSubpathPolygons():
        pts = [(p.x(), p.y()) for p in poly]
        if len(pts) > 1 and pts[0] == pts[-1]:
            pts.pop()
        if len(pts) >= 3:
            subs.append(_poly(pts))
    return subs


def _combine(items: list[Placed], op) -> tuple[PathSource, tuple[float, float]] | None:
    res = op([to_qpath(*it) for it in items])
    subs = from_qpath(res.simplified())
    if not subs:
        return None
    first = items[0][0]
    return PathSource(subs, [True] * len(subs), first.rgb, first.params).centred()


def unite(items: list[Placed]):
    return _combine(items, lambda q: reduce(lambda a, b: a.united(b), q))


def subtract(first: Placed, others: list[Placed]):
    return _combine([first], lambda q: reduce(lambda a, b: a.subtracted(b), [to_qpath(*o) for o in others], q[0]))


def intersect(items: list[Placed]):
    return _combine(items, lambda q: reduce(lambda a, b: a.intersected(b), q))


def exclude(items: list[Placed]):
    """Union moins intersection (deux objets) ; au-delà, repli par paire : la différence symétrique itérée (parité des recouvrements)."""
    def xor(a, b):
        return a.united(b).subtracted(a.intersected(b))
    return _combine(items, lambda q: reduce(xor, q))
