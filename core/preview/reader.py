"""Lecture des tracés d'aperçu (pyembroidery) et des palettes .inf, sans Qt."""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field

import pyembroidery

MAX_SEGMENTS = 6000         # au-delà : décimation des points
INF_MAX_BYTES = 1 << 20
INF_MAX_COLORS = 4096

Blocks = list[list[list[tuple[float, float]]]]      # blocs de couleur > tracés continus > points
Bounds = tuple[float, float, float, float]          # x0, y0, x1, y1 (unités de 0,1 mm)


@dataclass
class Trace:
    blocks: Blocks
    indices: list[int]                  # indice de couleur d'ORIGINE de chaque bloc conservé
    bounds: Bounds                      # avant décimation
    threads: list[int] = field(default_factory=list)    # threadlist (0xRRGGBB)


def decimate(blocks: Blocks) -> Blocks:
    total = sum(len(run) for b in blocks for run in b)
    if total <= MAX_SEGMENTS:
        return blocks
    step = math.ceil(total / MAX_SEGMENTS)
    out: Blocks = []
    for b in blocks:
        runs = []
        for run in b:
            kept = run[::step]
            if kept[-1] != run[-1]:
                kept.append(run[-1])
            runs.append(kept)
        out.append(runs)
    return out


def trace_from_pattern(pat) -> Trace | None:
    """Tracés par bloc de couleur, sans sauts ni coupes ; None si vide.

    Les blocs vides sont supprimés mais l'indice de couleur reste celui du bloc d'origine :
    chaque COLOR_CHANGE (et NEEDLE_SET après des points) compte, comme dans pyembroidery."""
    if pat is None:
        return None
    blocks: Blocks = [[]]
    idxs = [0]
    color = 0
    run: list[tuple[float, float]] | None = None
    prev: tuple[float, float] | None = None
    for x, y, cmd in pat.stitches:
        c = cmd & pyembroidery.COMMAND_MASK
        pt = (float(x), float(y))
        if c == pyembroidery.STITCH:
            if run is None:
                run = [prev] if prev is not None else []
                blocks[-1].append(run)
            run.append(pt)
            prev = pt
        elif c in (pyembroidery.JUMP, pyembroidery.TRIM):
            run, prev = None, pt
        elif c in (pyembroidery.COLOR_CHANGE, pyembroidery.STOP, pyembroidery.NEEDLE_SET):
            run, prev = None, pt
            if c == pyembroidery.COLOR_CHANGE or (c == pyembroidery.NEEDLE_SET and blocks[-1]):
                color += 1
            if blocks[-1]:
                blocks.append([])
                idxs.append(color)
            else:
                idxs[-1] = color
        elif c == pyembroidery.END:
            break
    kept = [([r for r in b if len(r) >= 2], i) for b, i in zip(blocks, idxs)]
    kept = [(b, i) for b, i in kept if b]
    if not kept:
        return None
    xs = [p[0] for b, _ in kept for r in b for p in r]
    ys = [p[1] for b, _ in kept for r in b for p in r]
    threads = [int(t.color) & 0xFFFFFF for t in (getattr(pat, "threadlist", None) or [])
               if getattr(t, "color", None) is not None]
    return Trace(decimate([b for b, _ in kept]), [i for _, i in kept],
                 (min(xs), min(ys), max(xs), max(ys)), threads)


def thread_for(threads: list[int], block_index: int) -> int:
    """Couleur du bloc d'indice d'origine `block_index` (dernier fil si la liste est trop courte)."""
    return threads[min(block_index, len(threads) - 1)]


def within_tolerance(a: Bounds, b: Bounds) -> bool:
    """Largeur et hauteur de `a` à max(2 mm = 20 unités, 3 %) de celles de `b`."""
    for da, db in ((a[2] - a[0], b[2] - b[0]), (a[3] - a[1], b[3] - b[1])):
        if abs(da - db) > max(20.0, 0.03 * db):
            return False
    return True


# --- .inf (gros-boutiste) --------------------------------------------------------------------
@dataclass(frozen=True)
class InfColor:
    rgb: int
    brand: str
    name: str


def parse_inf(data: bytes) -> list[InfColor] | None:
    """Palette .inf : délègue à `core.palettes.parse_inf` (lecteur unique, strict) ; None si invalide."""
    from core import palettes
    try:
        if len(data) > INF_MAX_BYTES:
            return None
        entries = palettes.parse_inf(data)
    except palettes.PaletteError:
        return None
    if not 1 <= len(entries) <= INF_MAX_COLORS:
        return None
    return [InfColor(e.rgb, e.brand or "", e.name or "") for e in entries]


def read_inf(path: str) -> list[InfColor] | None:
    try:
        with open(path, "rb") as f:
            return parse_inf(f.read(INF_MAX_BYTES + 1))
    except OSError:
        return None
