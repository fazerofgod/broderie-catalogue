"""Formes de base de l'Atelier (sans Qt) : sous-tracés de cubiques en mm, centrés sur l'origine, Y vers le bas."""
from __future__ import annotations

import math

from core.atelier.digitize.params import Cubic, Pt

KAPPA = 0.5523       # arc de quart de cercle en une cubique
KINDS = ("rect", "ellipse", "polygon", "star", "line")


def _seg(a: Pt, b: Pt) -> Cubic:
    """Segment droit exprimé en cubique (poignées au tiers et aux deux tiers)."""
    return (a, (a[0] + (b[0] - a[0]) / 3, a[1] + (b[1] - a[1]) / 3), (a[0] + (b[0] - a[0]) * 2 / 3, a[1] + (b[1] - a[1]) * 2 / 3), b)


def _poly(pts: list[Pt]) -> list[Cubic]:
    return [_seg(a, b) for a, b in zip(pts, pts[1:] + pts[:1])]


def rect(w: float, h: float) -> list[list[Cubic]]:
    x, y = w / 2, h / 2
    return [_poly([(-x, -y), (x, -y), (x, y), (-x, y)])]


def ellipse(w: float, h: float) -> list[list[Cubic]]:
    rx, ry = w / 2, h / 2
    kx, ky = rx * KAPPA, ry * KAPPA
    return [[((rx, 0), (rx, ky), (kx, ry), (0, ry)), ((0, ry), (-kx, ry), (-rx, ky), (-rx, 0)),
             ((-rx, 0), (-rx, -ky), (-kx, -ry), (0, -ry)), ((0, -ry), (kx, -ry), (rx, -ky), (rx, 0))]]


def _ring(w: float, h: float, n: int, phase: float = 0.0) -> list[Pt]:
    """n sommets sur l'ellipse w×h, premier sommet en haut."""
    return [(w / 2 * math.sin(2 * math.pi * i / n + phase), -h / 2 * math.cos(2 * math.pi * i / n + phase)) for i in range(n)]


def polygon(w: float, h: float, sides: int) -> list[list[Cubic]]:
    return [_poly(_ring(w, h, min(24, max(3, int(sides)))))]


def star(w: float, h: float, points: int, inner: float = 0.5) -> list[list[Cubic]]:
    n, inner = min(24, max(3, int(points))), min(0.95, max(0.10, inner))
    outer, ins = _ring(w, h, 2 * n), _ring(w * inner, h * inner, 2 * n)
    return [_poly([outer[i] if i % 2 == 0 else ins[i] for i in range(2 * n)])]


def line(x0: float, y0: float, x1: float, y1: float) -> list[list[Cubic]]:
    """Trait ouvert, recentré sur son milieu."""
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return [[_seg((x0 - cx, y0 - cy), (x1 - cx, y1 - cy))]]


def from_drag(kind: str, ax: float, ay: float, bx: float, by: float, from_center: bool = False, keep_ratio: bool = False,
              count: int = 5, inner: float = 0.5) -> tuple[list[list[Cubic]], list[bool], tuple[float, float]]:
    """Forme tracée à la souris de A à B (mm) -> (sous-tracés, fermés, centre) ; Alt = depuis le centre, Maj = carré/cercle
    (trait : angle au pas de 45°)."""
    dx, dy = bx - ax, by - ay
    if kind == "line":
        if keep_ratio:
            r, a = math.hypot(dx, dy), round(math.atan2(dy, dx) / (math.pi / 4)) * math.pi / 4
            dx, dy = r * math.cos(a), r * math.sin(a)
        p0, p1 = ((ax - dx, ay - dy), (ax + dx, ay + dy)) if from_center else ((ax, ay), (ax + dx, ay + dy))
        return line(*p0, *p1), [False], ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
    if keep_ratio:                                   # côté = grand écart, direction du glissé conservée
        m = max(abs(dx), abs(dy))
        dx, dy = math.copysign(m, dx or 1), math.copysign(m, dy or 1)
    if from_center:
        w, h, c = 2 * abs(dx), 2 * abs(dy), (ax, ay)
    else:
        w, h, c = abs(dx), abs(dy), (ax + dx / 2, ay + dy / 2)
    subs = {"rect": lambda: rect(w, h), "ellipse": lambda: ellipse(w, h), "polygon": lambda: polygon(w, h, count),
            "star": lambda: star(w, h, count, inner)}[kind]()
    return subs, [True] * len(subs), c
