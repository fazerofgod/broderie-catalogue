"""Pathfinder de base (sans widgets) : opérations booléennes sur des PathSource placées, via QPainterPath."""
from __future__ import annotations

from functools import reduce

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainterPath, QPolygonF, QTransform

from core.atelier.digitize.params import Cubic, DigitizeParams, PathSource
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


def placed_path(obj) -> QPainterPath:
    """Chemin (mm) d'un objet tracé tel qu'il est posé sur la page : miroir, rotation puis translation, comme StitchObject.matrix."""
    t = QTransform()
    t.translate(obj.dx / 10, obj.dy / 10)
    t.rotate(obj.angle)
    t.scale(-1.0 if obj.mirror_x else 1.0, -1.0 if obj.mirror_y else 1.0)
    return t.map(to_qpath(obj.source))


def fill_region(paths: list[QPainterPath], x: float, y: float, rgb: int) -> tuple[PathSource, tuple[float, float]] | None:
    """Pot de peinture : la zone fermée sous (x, y) mm, délimitée par les formes `paths` (règle pair-impair), en nouvelle forme
    remplie ; None si le point est dehors (zone non fermée) ou pile sur un contour.
    Zone = intersection des formes qui contiennent le point moins celles qui ne le contiennent pas ; aucune ne le contient : la
    partie bornée du vide autour (le trou d'un anneau, l'espace entre des formes qui se touchent)."""
    pt = QPointF(x, y)
    inside = [q for q in paths if q.contains(pt)]
    outside = [q for q in paths if not q.contains(pt)]
    if inside:
        region = reduce(lambda a, b: a.intersected(b), inside)
    elif outside:
        box = reduce(lambda a, b: a.united(b), [q.boundingRect() for q in outside])
        region = QPainterPath()
        region.addRect(box.adjusted(-10, -10, 10, 10))
    else:
        return None
    for q in outside:
        region = region.subtracted(q)
    rings = [r for r in region.simplified().toSubpathPolygons() if r.count() >= 4]
    depth = [sum(o.containsPoint(r.first(), Qt.FillRule.OddEvenFill) for o in rings if o is not r) for r in rings]
    outer = [i for i, r in enumerate(rings) if depth[i] % 2 == 0 and r.containsPoint(pt, Qt.FillRule.OddEvenFill)]
    if not outer:
        return None
    k = max(outer, key=lambda i: depth[i])                        # le contour extérieur le plus profond qui entoure le point
    if not inside and depth[k] == 0:                              # c'est la boîte : le point est dans le vide non fermé
        return None
    holes = [r for i, r in enumerate(rings) if depth[i] == depth[k] + 1 and rings[k].containsPoint(r.first(), Qt.FillRule.OddEvenFill)]
    subs = [_poly(_points(r)) for r in (rings[k], *holes)]
    return PathSource(subs, [True] * len(subs), rgb, DigitizeParams(kind="fill", outline=False)).centred()


def _points(poly: QPolygonF) -> list[tuple[float, float]]:
    pts = [(p.x(), p.y()) for p in poly]
    return pts[:-1] if len(pts) > 1 and pts[0] == pts[-1] else pts
