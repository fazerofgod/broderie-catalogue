"""Édition des points d'un objet (sans Qt). Les opérations touchent UNIQUEMENT les commandes STITCH : sauts, coupes et
changements de couleur restent en place. Les coordonnées de `pattern` sont locales (avant miroir, rotation, translation) ;
les fonctions `*_global` convertissent depuis la scène (0,1 mm) par l'inverse de `StitchObject.transformed()`."""
from __future__ import annotations

import math
from dataclasses import replace
from typing import Iterable

import pyembroidery as pe
from pyembroidery import EmbPattern

from core.atelier.document import StitchObject, _copy

UNDO_LIMIT = 20
Affine = tuple[float, float, float, float, float, float]       # x' = a x + c y + e ; y' = b x + d y + f
_PROBE = 1000.0


def stitch_indices(pat: EmbPattern) -> list[int]:
    """Indices (dans `pat.stitches`) des points cousus, dans l'ordre."""
    return [i for i, s in enumerate(pat.stitches) if s[2] & pe.COMMAND_MASK == pe.STITCH]


def affine(obj: StitchObject) -> Affine:
    """Transformation local -> scène de l'objet, lue sur trois points-sondes passés par `transformed()` lui-même."""
    probe = EmbPattern()
    for x, y in ((0, 0), (_PROBE, 0), (0, _PROBE)):
        probe.add_stitch_absolute(pe.STITCH, x, y)
    (e, f, _), (x1, y1, _), (x2, y2, _) = replace(obj, pattern=probe, base=None).transformed().stitches[:3]
    return ((x1 - e) / _PROBE, (y1 - f) / _PROBE, (x2 - e) / _PROBE, (y2 - f) / _PROBE, e, f)


def apply(m: Affine, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def invert(m: Affine) -> Affine:
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        raise ValueError("transformation non inversible")
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return (ia, ib, ic, id_, -(ia * e + ic * f), -(ib * e + id_ * f))


def global_points(obj: StitchObject, idx: Iterable[int] | None = None) -> list[tuple[float, float]]:
    """Positions en scène des points cousus `idx` (par défaut tous)."""
    m, st = affine(obj), obj.pattern.stitches
    return [apply(m, st[i][0], st[i][1]) for i in (stitch_indices(obj.pattern) if idx is None else idx)]


def to_local(obj: StitchObject, x: float, y: float) -> tuple[float, float]:
    return apply(invert(affine(obj)), x, y)


def local_delta(obj: StitchObject, dx: float, dy: float) -> tuple[float, float]:
    """Vecteur de scène -> vecteur local (partie linéaire de l'inverse seulement)."""
    a, b, c, d, _e, _f = invert(affine(obj))
    return (a * dx + c * dy, b * dx + d * dy)


def move(pat: EmbPattern, idx: Iterable[int], dx: float, dy: float) -> None:
    """Déplace de (dx, dy) local les points `idx` ; les entrées qui ne sont pas des STITCH sont ignorées."""
    for i in idx:
        s = pat.stitches[i]
        if s[2] & pe.COMMAND_MASK == pe.STITCH:
            s[0] += dx
            s[1] += dy


def move_global(obj: StitchObject, idx: Iterable[int], gdx: float, gdy: float) -> None:
    move(obj.pattern, idx, *local_delta(obj, gdx, gdy))


def delete(pat: EmbPattern, idx: Iterable[int]) -> int:
    """Supprime les points STITCH `idx` ; refuse (0) de retirer tous les points du motif. Retourne le nombre supprimé."""
    drop = {i for i in idx if 0 <= i < len(pat.stitches) and pat.stitches[i][2] & pe.COMMAND_MASK == pe.STITCH}
    if not drop or len(drop) >= len(stitch_indices(pat)):
        return 0
    pat.stitches[:] = [s for i, s in enumerate(pat.stitches) if i not in drop]
    return len(drop)


def segments(pat: EmbPattern) -> list[int]:
    """Indices i dont l'entrée suivante est aussi un STITCH : segments cousus où l'on peut insérer un point."""
    st = pat.stitches
    return [i for i in range(len(st) - 1)
            if st[i][2] & pe.COMMAND_MASK == pe.STITCH and st[i + 1][2] & pe.COMMAND_MASK == pe.STITCH]


def nearest_segment(pat: EmbPattern, x: float, y: float, tol: float) -> tuple[int, float, float] | None:
    """(i, px, py) : segment cousu le plus proche de (x, y) local (à `tol` près) et projection du point dessus."""
    best, st = None, pat.stitches
    for i in segments(pat):
        (x0, y0, _), (x1, y1, _) = st[i], st[i + 1]
        dx, dy = x1 - x0, y1 - y0
        L = dx * dx + dy * dy
        t = 0.0 if L == 0 else min(max(((x - x0) * dx + (y - y0) * dy) / L, 0.0), 1.0)
        px, py = x0 + t * dx, y0 + t * dy
        d = math.hypot(x - px, y - py)
        if d <= tol and (best is None or d < best[0]):
            best = (d, i, px, py)
    return best[1:] if best else None


def insert(pat: EmbPattern, i: int, x: float, y: float) -> int:
    """Insère un STITCH en (x, y) local entre les entrées i et i+1 (deux STITCH) ; retourne l'indice du nouveau point."""
    if i not in segments(pat):
        raise ValueError("pas de segment cousu à cet endroit")
    pat.stitches.insert(i + 1, [x, y, pe.STITCH])
    return i + 1


# --- annuler -------------------------------------------------------------------------------------------
def snapshot(obj: StitchObject) -> tuple:
    """État restaurable de l'objet : points, base d'échelle, échelle, source."""
    return (_copy(obj.pattern), _copy(obj.base) if obj.base is not None else None, obj.scale, obj.source)


def restore(obj: StitchObject, snap: tuple) -> None:
    obj.pattern, obj.base, obj.scale, obj.source = _copy(snap[0]), (_copy(snap[1]) if snap[1] is not None else None), snap[2], snap[3]


def detach(obj: StitchObject) -> None:
    """Après une édition : les points deviennent la référence (plus de source à régénérer, plus de base d'échelle)."""
    obj.source, obj.base, obj.scale = None, None, 1.0


def push(stack: list, snap: tuple) -> None:
    stack.append(snap)
    del stack[:-UNDO_LIMIT]
