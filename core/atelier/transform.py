"""Transformations globales (rotation, miroir autour d'un pivot) et ordres de couture (casquette, moins de changements). Sans Qt ; 0,1 mm, Y vers le bas."""
from __future__ import annotations

import math
from collections.abc import Callable

from core.atelier import edit
from core.atelier.document import GRAY, StitchObject, _pos

Box = tuple[float, float, float, float]
LAYERED = 5.0      # 0,5 mm : deux objets plus proches se recouvrent peut-être une fois cousus (comme ZigZag)


def _box(o: StitchObject) -> Box | None:
    """Boîte englobante de l'objet transformé ; None s'il n'a aucun point."""
    return o.bounds() if _pos(o.pattern) else None


def union_bounds(objs: list[StitchObject]) -> Box:
    boxes = [b for b in map(_box, objs) if b]
    if not boxes:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def center(objs: list[StitchObject]) -> tuple[float, float]:
    x0, y0, x1, y1 = union_bounds(objs)
    return ((x0 + x1) / 2, (y0 + y1) / 2)


def _norm(a: float) -> float:
    """Angle ramené à ]-180, 180]."""
    a = (a + 180) % 360 - 180
    return 180.0 if a == -180 else a


def rotate(objs: list[StitchObject], deg: float, pivot: tuple[float, float] | None = None) -> None:
    """Tourne les objets non verrouillés de `deg` degrés (positif = sens horaire à l'écran, Y vers le bas) autour du pivot (centre de l'union par défaut)."""
    px, py = pivot or center(objs)
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    for o in objs:
        if o.locked:
            continue
        x, y = o.dx - px, o.dy - py
        o.dx, o.dy = px + x * c - y * s, py + x * s + y * c
        o.angle = _norm(o.angle + deg)


def flip(objs: list[StitchObject], axis: str, pivot: tuple[float, float] | None = None) -> None:
    """Miroir global autour du pivot : « h » = gauche/droite, « v » = haut/bas ; les objets verrouillés ne bougent pas."""
    if axis not in ("h", "v"):
        raise ValueError(axis)
    px, py = pivot or center(objs)
    for o in objs:
        if o.locked:
            continue
        if axis == "h":
            o.mirror_x, o.dx = not o.mirror_x, 2 * px - o.dx
        else:
            o.mirror_y, o.dy = not o.mirror_y, 2 * py - o.dy
        o.angle = _norm(-o.angle)


def scale_about(objs: list[StitchObject], sx: float, sy: float, anchor: tuple[float, float]) -> None:
    """Mise à l'échelle (sx, sy), non uniforme possible, des objets non verrouillés autour de `anchor` (scène). Les facteurs
    s'appliquent aux axes de la scène : les points sont recalculés (« cuits ») dans le motif et l'objet devient un fichier de points
    (plus de source à régénérer, cf. edit.detach)."""
    if not sx or not sy:
        raise ValueError("facteur d'échelle nul")
    ax, ay = anchor
    for o in objs:
        if o.locked:
            continue
        m, inv = edit.affine(o), edit.invert(edit.affine(o))
        baked = []                                      # nouvelle liste : l'ancienne reste celle des instantanés d'historique
        for s in o.pattern.stitches:
            gx, gy = edit.apply(m, s[0], s[1])
            baked.append([*edit.apply(inv, ax + (gx - ax) * sx, ay + (gy - ay) * sy), *s[2:]])
        o.pattern.stitches = baked
        edit.detach(o)


def _colors(o: StitchObject) -> list[int]:
    return [int(t.color) & 0xFFFFFF for t in o.pattern.threadlist] or [GRAY]


def first_color(o: StitchObject) -> int:
    return _colors(o)[0]


def cap_order(objs: list[StitchObject], colors_of: Callable[[StitchObject], int] = first_color) -> list[StitchObject]:
    """Ordre « casquette » de ZigZag (sew_order, hat) : du centre vers l'extérieur, de bas en haut ; un objet reste après
    les précédents qui le recouvrent. Renvoie une nouvelle liste."""
    # shortcut: boîtes englobantes au lieu de la géométrie réelle, plus prudent ; passer aux contours si l'ordre est trop contraint
    n = len(objs)
    boxes = [_box(o) for o in objs]
    real = [b for b in boxes if b]
    if not real:
        return list(objs)
    bottom = max(b[3] for b in real)
    mid_x = (min(b[0] for b in real) + max(b[2] for b in real)) / 2

    def over(a: Box | None, b: Box | None) -> bool:
        return bool(a and b and a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3])

    deps = [[i for i in range(j) if over(boxes[i], boxes[j])] for j in range(n)]
    done = [False] * n
    out: list[int] = []
    cur = None
    while len(out) < n:
        def key(j: int) -> tuple[int, float]:
            b = boxes[j] or (0.0, 0.0, 0.0, 0.0)
            return (int(cur is not None and colors_of(objs[j]) != cur),
                    abs((b[0] + b[2]) / 2 - mid_x) + 0.5 * (bottom - (b[1] + b[3]) / 2))
        pick = min((j for j in range(n) if not done[j] and all(done[i] for i in deps[j])), key=key)
        done[pick] = True
        cur = colors_of(objs[pick])
        out.append(pick)
    return [objs[i] for i in out]


def fewest_changes(objs: list[StitchObject]) -> list[StitchObject]:
    """« Grouper les couleurs » (fewest_changes de ZigZag) : regroupe les fils sans inverser deux objets proches de
    couleurs différentes ; à fil égal l'ordre de la liste est conservé. Renvoie une nouvelle liste."""
    # shortcut: boîtes englobantes au lieu de la géométrie réelle, plus prudent ; passer aux contours si l'ordre est trop contraint
    m = len(objs)
    if m < 3:
        return list(objs)
    first = [first_color(o) for o in objs]
    boxes = [_box(o) if o.visible else None for o in objs]     # un objet masqué n'est pas cousu : aucune contrainte
    after: list[list[int]] = [[] for _ in range(m)]
    waits = [0] * m

    def link(x: int, y: int) -> None:
        after[x].append(y)
        waits[y] += 1

    for x in range(m):
        for y in range(x + 1, m):
            bx, by = boxes[x], boxes[y]
            if bx and by and first[x] != first[y]:
                gap = math.hypot(max(bx[0] - by[2], by[0] - bx[2], 0), max(bx[1] - by[3], by[1] - bx[3], 0))
                if gap <= LAYERED:
                    link(x, y)
    last_of: dict[int, int] = {}                  # même fil : ordre de la liste
    for k in range(m):
        if first[k] in last_of:
            link(last_of[first[k]], k)
        last_of[first[k]] = k
    ready = sorted(k for k in range(m) if waits[k] == 0)
    out: list[int] = []
    needle = None
    while ready:
        pick = next((k for k in ready if first[k] == needle), ready[0])
        ready.remove(pick)
        needle = _colors(objs[pick])[-1]
        out.append(pick)
        for y in after[pick]:
            waits[y] -= 1
            if waits[y] == 0:
                ready.append(y)
        ready.sort()
    return [objs[i] for i in out]
