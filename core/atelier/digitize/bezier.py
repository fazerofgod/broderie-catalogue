"""Simplification (RDP), ajustement de courbes de Bézier cubiques (Schneider) et aplatissement."""
from __future__ import annotations

import math

import numpy as np

from core.atelier.digitize.params import Cubic, Pt


def _rdp(p: np.ndarray, tol: float) -> np.ndarray:
    keep = np.zeros(len(p), bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(p) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        d = p[b] - p[a]
        n = math.hypot(*d)
        seg = p[a + 1:b] - p[a]
        dist = np.hypot(*seg.T) if n < 1e-12 else np.abs(seg[:, 0] * d[1] - seg[:, 1] * d[0]) / n
        k = int(dist.argmax())
        if dist[k] > tol:
            keep[a + 1 + k] = True
            stack += [(a, a + 1 + k), (a + 1 + k, b)]
    return p[keep]


def simplify(poly: list[Pt], tol: float) -> list[Pt]:
    """RDP d'un polygone fermé (coupé au point le plus éloigné du premier)."""
    p = np.asarray(poly, dtype=float)
    if len(p) < 4:
        return [tuple(map(float, q)) for q in p]
    j = int(np.hypot(*(p - p[0]).T).argmax())
    a = _rdp(p[:j + 1], tol)
    b = _rdp(np.vstack((p[j:], p[:1])), tol)
    return [tuple(map(float, q)) for q in np.vstack((a[:-1], b[:-1]))]


def _unit(v: np.ndarray) -> np.ndarray:
    n = math.hypot(*v)
    return v / n if n > 1e-12 else np.zeros(2)


def _eval(c: np.ndarray, u: np.ndarray) -> np.ndarray:
    v = 1 - u
    return (v ** 3)[:, None] * c[0] + (3 * u * v * v)[:, None] * c[1] + (3 * u * u * v)[:, None] * c[2] + (u ** 3)[:, None] * c[3]


def _generate(p: np.ndarray, u: np.ndarray, t1: np.ndarray, t2: np.ndarray) -> np.ndarray:
    v = 1 - u
    b0, b1, b2, b3 = v ** 3, 3 * u * v * v, 3 * u * u * v, u ** 3
    a1, a2 = t1 * b1[:, None], t2 * b2[:, None]
    tmp = p - (p[0] * (b0 + b1)[:, None] + p[-1] * (b2 + b3)[:, None])
    c00, c01, c11 = (a1 * a1).sum(), (a1 * a2).sum(), (a2 * a2).sum()
    x0, x1 = (a1 * tmp).sum(), (a2 * tmp).sum()
    det = c00 * c11 - c01 * c01
    seg = math.hypot(*(p[-1] - p[0]))
    al, ar = (((x0 * c11 - x1 * c01) / det, (c00 * x1 - c01 * x0) / det) if abs(det) > 1e-12 else (0.0, 0.0))
    if al < 1e-6 * seg or ar < 1e-6 * seg:
        al = ar = seg / 3
    return np.array([p[0], p[0] + t1 * al, p[-1] + t2 * ar, p[-1]])


def _reparam(c: np.ndarray, p: np.ndarray, u: np.ndarray) -> np.ndarray:
    d1 = 3 * (c[1:] - c[:-1])
    d2 = 2 * (d1[1:] - d1[:-1])
    v = 1 - u
    q = _eval(c, u) - p
    q1 = (v * v)[:, None] * d1[0] + (2 * u * v)[:, None] * d1[1] + (u * u)[:, None] * d1[2]
    q2 = v[:, None] * d2[0] + u[:, None] * d2[1]
    den = (q1 * q1).sum(1) + (q * q2).sum(1)
    return np.clip(np.where(np.abs(den) > 1e-12, u - (q * q1).sum(1) / np.where(den == 0, 1, den), u), 0, 1)


def _fit(p: np.ndarray, t1: np.ndarray, t2: np.ndarray, err: float) -> list[np.ndarray]:
    if len(p) == 2:
        d = math.hypot(*(p[1] - p[0])) / 3
        return [np.array([p[0], p[0] + t1 * d, p[1] + t2 * d, p[1]])]
    u = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))))
    u = u / u[-1] if u[-1] > 0 else np.linspace(0, 1, len(p))
    for _ in range(5):
        c = _generate(p, u, t1, t2)
        dist = np.hypot(*(_eval(c, u) - p).T)
        k = int(dist[1:-1].argmax()) + 1
        if dist[k] <= err:
            return [c]
        u = _reparam(c, p, u)
    tc = _unit(p[k - 1] - p[k + 1])
    return _fit(p[:k + 1], t1, tc, err) + _fit(p[k:], -tc, t2, err)


def fit_cubic(poly: list[Pt], err: float, corner_deg: float = 40.0) -> list[Cubic]:
    """Courbes cubiques (p0, c1, c2, p3) d'un polygone fermé ; coins nets au-delà de `corner_deg`, erreur <= `err`."""
    p = np.asarray(poly, dtype=float)
    p = p[np.r_[True, np.hypot(*np.diff(p, axis=0).T) > 1e-9]] if len(p) else p
    if len(p) > 1 and math.hypot(*(p[0] - p[-1])) < 1e-9:
        p = p[:-1]
    n = len(p)
    if n < 3:
        return []
    vin, vout = p - np.roll(p, 1, 0), np.roll(p, -1, 0) - p
    cosa = (vin * vout).sum(1) / (np.hypot(*vin.T) * np.hypot(*vout.T))
    corners = set(np.flatnonzero(np.degrees(np.arccos(np.clip(cosa, -1, 1))) > corner_deg).tolist())
    cuts = sorted(corners) or [0, n // 2]
    out: list[Cubic] = []
    for k, s in enumerate(cuts):
        e = cuts[(k + 1) % len(cuts)]
        ids = [(s + i) % n for i in range(((e - s) % n or n) + 1)]
        t1 = _unit(p[(s + 1) % n] - p[s]) if s in corners else _unit(p[(s + 1) % n] - p[s - 1])
        t2 = _unit(p[(e - 1) % n] - p[e]) if e in corners else _unit(p[(e - 1) % n] - p[(e + 1) % n])
        for c in _fit(p[ids], t1, t2, err):
            out.append(tuple(tuple(float(v) for v in q) for q in c))
    return out


def flatten(beziers: list[Cubic], step_mm: float = 0.3) -> list[Pt]:
    """Polyligne fermée (sans point final dupliqué) approchant les courbes, pas ~ `step_mm`."""
    pts: list[Pt] = []
    for seg in beziers:
        c = np.asarray(seg, dtype=float)
        n = max(2, math.ceil(np.hypot(*np.diff(c, axis=0).T).sum() / step_mm))
        pts += [tuple(map(float, q)) for q in _eval(c, np.arange(n) / n)]
    return pts
