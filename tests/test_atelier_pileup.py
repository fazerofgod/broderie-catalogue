"""thread_pileup vectorisé = boucle d'origine ; clé du cache indépendante de la translation."""
import random

import numpy as np
import pyembroidery as pe
from pyembroidery import EmbPattern, EmbThread

from core.atelier import document as D


def _reference(pat, cell_mm=1.0, limit_mm=12.0):
    """Implémentation d'origine (boucle par point), gardée comme référence."""
    grid, prev = {}, None
    for x, y, cmd in pat.stitches:
        c = cmd & pe.COMMAND_MASK
        if c != pe.STITCH:
            prev = (x, y) if c == pe.JUMP else None
            continue
        if prev is not None:
            n = max(int(np.hypot(x - prev[0], y - prev[1]) / 1.0), 1)
            t = (np.arange(n) + 0.5) / n
            px, py = (prev[0] + (x - prev[0]) * t) / 10, (prev[1] + (y - prev[1]) * t) / 10
            w = np.hypot(x - prev[0], y - prev[1]) / 10 / n
            for k in zip(np.floor(px / cell_mm).astype(int).tolist(), np.floor(py / cell_mm).astype(int).tolist()):
                grid[k] = grid.get(k, 0.0) + w
        prev = (x, y)
    return sum(1 for v in grid.values() if v > limit_mm) * cell_mm ** 2


def _pattern(seed: int, n: int = 3000, span: float = 150.0) -> EmbPattern:
    rnd, pat = random.Random(seed), EmbPattern()
    t = EmbThread()
    t.color = 0xFF0000
    pat.threadlist.append(t)
    for i in range(n):
        x, y = rnd.uniform(-span, span), rnd.uniform(-span, span)
        r = rnd.random()
        pat.add_stitch_absolute(pe.JUMP if r < 0.03 else pe.TRIM if r < 0.05 else pe.COLOR_CHANGE if r < 0.06 else pe.STITCH, x, y)
    pat.add_command(pe.END)
    return pat


def test_vectorised_equals_reference():
    for seed in range(4):
        pat = _pattern(seed, span=40.0 + 30 * seed)            # petites surfaces : beaucoup de cellules au-dessus du seuil
        assert D.thread_pileup(pat) == _reference(pat) and _reference(pat) > 0
        assert D.thread_pileup(pat, 2.0, 6.0) == _reference(pat, 2.0, 6.0)


def test_empty_and_jump_only():
    assert D.thread_pileup(EmbPattern()) == 0.0
    p = EmbPattern()
    p.add_stitch_absolute(pe.JUMP, 0, 0)
    p.add_stitch_absolute(pe.JUMP, 50, 50)
    assert D.thread_pileup(p) == 0.0


def test_cache_key_ignores_translation_only():
    obj = D.StitchObject(_pattern(1), "o")
    calls = []

    def fn(o):
        calls.append(1)
        return 1.0
    D.cached_pileup(obj, fn)
    obj.dx, obj.dy = 55.0, -20.0
    D.cached_pileup(obj, fn)
    assert len(calls) == 1
    obj.angle = 10
    D.cached_pileup(obj, fn)
    obj.scale = 1.1
    D.cached_pileup(obj, fn)
    assert len(calls) == 3


def test_adopt_pileup_transfers_value():
    a, b = D.StitchObject(_pattern(2), "a"), D.StitchObject(_pattern(3), "b")
    v = D.cached_pileup(a)
    b.pattern = a.pattern
    D.adopt_pileup(a, b)
    assert D.cached_pileup(b, D.thread_pileup) == v
