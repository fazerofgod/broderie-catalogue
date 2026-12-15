"""Remplissage tatami (règle pair-impair, trous respectés) et point droit."""
from __future__ import annotations

import math

import numpy as np

from core.atelier.digitize.params import Pt


def running(poly: list[Pt], stitch_len: float) -> list[Pt]:
    """Contour fermé au point droit : sommets conservés, arêtes subdivisées ; le point de départ est répété à la fin."""
    out: list[Pt] = []
    for a, b in zip(poly, poly[1:] + poly[:1]):
        n = max(1, math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / stitch_len))
        out += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]
    return out + out[:1]


def _row(xa: float, xb: float, k: int, stitch_len: float, offset: float) -> list[float]:
    """Pénétrations d'une rangée sur une grille décalée de `offset` à chaque rangée (évite l'alignement)."""
    sh = ((k * offset) % 1.0) * stitch_len
    m = np.arange(math.ceil((xa - sh) / stitch_len), math.floor((xb - sh) / stitch_len) + 1) * stitch_len + sh
    return [xa] + [float(x) for x in m if xa + 1e-6 < x < xb - 1e-6] + [xb]


def tatami(rings: list[list[Pt]], angle: float, spacing: float, stitch_len: float,
           pull_comp: float = 0.0, offset_pattern: float = 1 / 3) -> list[list[Pt]]:
    """Rangées parallèles (boustrophédon) ; un tracé continu par bande de rangées connexes."""
    rings = [r for r in rings if len(r) >= 3]
    if not rings:
        return []
    ca, sa = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    rot = [np.array([(x * ca + y * sa, -x * sa + y * ca) for x, y in r]) for r in rings]
    x0 = np.concatenate([r[:, 0] for r in rot])
    y0 = np.concatenate([r[:, 1] for r in rot])
    x1 = np.concatenate([np.roll(r[:, 0], -1) for r in rot])
    y1 = np.concatenate([np.roll(r[:, 1], -1) for r in rot])
    ok = y0 != y1
    x0, y0, x1, y1 = x0[ok], y0[ok], x1[ok], y1[ok]
    ys = np.arange(y0.min() + spacing / 2, max(y0.max(), y1.max()), spacing)
    rows: list[list[list[float]]] = []
    for y in ys:
        m = (y0 <= y) != (y1 <= y)
        xs = np.sort(x0[m] + (y - y0[m]) * (x1[m] - x0[m]) / (y1[m] - y0[m]))
        rows.append([[a - pull_comp, b + pull_comp, 0] for a, b in zip(xs[0::2], xs[1::2]) if b - a + 2 * pull_comp > 1e-6])
    out: list[list[Pt]] = []
    for k0, row in enumerate(rows):
        for s0 in row:
            if s0[2]:
                continue
            s0[2] = 1
            chain, cur, fwd = [(k0, s0, True)], s0, True
            for k in range(k0 + 1, len(rows)):
                cx = cur[1] if fwd else cur[0]                   # point de sortie de la rangée courante
                nxt = None
                for s in rows[k]:
                    nx = s[1] if fwd else s[0]                   # point d'entrée (même côté : boustrophédon)
                    if not s[2] and s[0] < cur[1] and s[1] > cur[0] and math.hypot(nx - cx, spacing) <= stitch_len:
                        nxt = s
                        break
                if nxt is None:
                    break
                nxt[2] = 1
                fwd = not fwd
                chain.append((k, nxt, fwd))
                cur = nxt
            line: list[Pt] = []
            for k, s, f in chain:
                xs_ = _row(s[0], s[1], k, stitch_len, offset_pattern)
                y = float(ys[k])
                line += [(x * ca - y * sa, x * sa + y * ca) for x in (xs_ if f else xs_[::-1])]
            out.append(line)
    return out
