"""Contours d'un masque binaire : suivi des arêtes de pixels, groupés en formes (extérieur + trous)."""
from __future__ import annotations

import numpy as np

Poly = list[tuple[int, int]]


def area(poly) -> float:
    """Aire signée (shoelace) : > 0 pour un contour extérieur, < 0 pour un trou."""
    p = np.asarray(poly, dtype=float)
    return float((p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1]).sum() / 2)


def contours(mask: np.ndarray) -> list[Poly]:
    """Boucles fermées en pixels ; matière à droite du sens de marche (extérieurs d'aire > 0, trous < 0).
    Matière 4-connexe : aux sommets ambigus on tourne serré autour de la matière."""
    h, w = mask.shape
    pad = np.pad(mask, 1)
    core = pad[1:-1, 1:-1]
    sx, sy, ex, ey = [], [], [], []
    for sel, a, b, c, d in (
        (core & ~pad[:-2, 1:-1], 0, 0, 1, 0), (core & ~pad[1:-1, 2:], 1, 0, 1, 1),
        (core & ~pad[2:, 1:-1], 1, 1, 0, 1), (core & ~pad[1:-1, :-2], 0, 1, 0, 0),
    ):
        ys, xs = np.nonzero(sel)
        sx.append(xs + a), sy.append(ys + b), ex.append(xs + c), ey.append(ys + d)
    sx, sy, ex, ey = (np.concatenate(v) for v in (sx, sy, ex, ey))
    if sx.size == 0:
        return []
    W = w + 1
    sk, ek = (sy * W + sx).tolist(), (ey * W + ex).tolist()
    dx, dy = (ex - sx).tolist(), (ey - sy).tolist()
    out: dict[int, list[int]] = {}
    for i, k in enumerate(sk):
        out.setdefault(k, []).append(i)

    def nxt(i: int) -> int:
        c = out[ek[i]]
        if len(c) == 1:
            return c[0]
        return next(j for j in c if (dx[j], dy[j]) == (-dy[i], dx[i]))     # virage à droite

    used = bytearray(len(sk))
    loops: list[Poly] = []
    for i0 in range(len(sk)):
        if used[i0]:
            continue
        ids, i = [], i0
        while not used[i]:
            used[i] = 1
            ids.append(i)
            i = nxt(i)
        p = np.array([(sk[i] % W, sk[i] // W) for i in ids])
        a, b = np.roll(p, 1, 0), np.roll(p, -1, 0)
        keep = ((p - a)[:, 0] * (b - p)[:, 1] - (p - a)[:, 1] * (b - p)[:, 0]) != 0     # retire les points alignés
        loops.append([(int(x), int(y)) for x, y in p[keep]])
    return loops


def _inside(pt: tuple[float, float], poly: np.ndarray) -> bool:
    x, y = pt
    x0, y0 = poly[:, 0], poly[:, 1]
    x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
    m = (y0 <= y) != (y1 <= y)
    xs = x0[m] + (y - y0[m]) * (x1[m] - x0[m]) / (y1[m] - y0[m])
    return bool((xs > x).sum() % 2)


def shapes(mask: np.ndarray) -> list[list[Poly]]:
    """Formes = [extérieur, *trous] ; chaque trou est rattaché au plus petit extérieur qui le contient."""
    loops = contours(mask)
    outers = sorted((p for p in loops if area(p) > 0), key=area)
    arr = [np.asarray(p, dtype=float) for p in outers]
    boxes = [(a.min(0), a.max(0)) for a in arr]
    res = [[p] for p in outers]
    for h in loops:
        if area(h) > 0:
            continue
        (x0, y0), (x1, y1) = h[0], h[1]
        n = np.hypot(x1 - x0, y1 - y0)
        pt = ((x0 + x1) / 2 - 0.25 * (y1 - y0) / n, (y0 + y1) / 2 + 0.25 * (x1 - x0) / n)   # côté matière
        for k, a in enumerate(arr):
            lo, hi = boxes[k]
            if lo[0] <= pt[0] <= hi[0] and lo[1] <= pt[1] <= hi[1] and _inside(pt, a):
                res[k].append(h)
                break
    return res
