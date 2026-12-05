"""Blocs de couleur d'un motif, cliquables (sans Qt) : liste, repérage sous le curseur, rendu avec surbrillance.

Règles des « blocs » (parties colorées)
- Un bloc = la suite de points cousus entre deux changements de couleur, dans l'ordre de couture. Son
  `index` est celui de `Design.blocks` (et de `Design.colors`), donc aussi le numéro d'entrée - 1 du .INF
  d'un EXP. Les blocs sans point cousu (blocs vides) ne sont PAS listés mais gardent leur index.
- Sauts (JUMP) et coupes (TRIM) interrompent le tracé : ni longueur ni segment cousu n'est compté entre
  deux tracés. Une coupe/un saut ne crée jamais de nouveau bloc.
- STOP (pause d'appliqué) : selon le lecteur il est ignoré (`lift`, même bloc) ou converti en changement
  de couleur par `bernina_export` (alors un bloc de plus, même couleur répétée dans l'INF). `parts()`
  reflète exactement le `Design` lu : un STOP lu comme `lift` ne coupe pas le bloc.
- `length_mm` = somme des segments cousus du bloc ; `bbox_mm` = boîte (minx, miny, maxx, maxy) en mm dans
  le repère du dessin (Y vers le bas).
- Rotation : les fonctions prennent `rotation` en quarts de tour horaires (cf. `core.rotate`) ; les
  coordonnées « affichées » sont celles de `rotate_design(design, rotation)` (même centre).
"""
from __future__ import annotations

import math
import weakref
from dataclasses import dataclass

from PIL import Image, ImageFilter

from core import palettes
from core.formats.design import Design
from core.preview.renderer import render_design
from core.rotate import normalize_turns, rotate_design, rotate_point

_CELL = 30.0                # 3 mm : taille des cases de l'index spatial (unité 0,1 mm)
_MAX_CELLS_PER_SEG = 400    # un segment exceptionnellement long est échantillonné au lieu d'être étalé


@dataclass(frozen=True)
class ColorPart:
    index: int
    rgb: int                                            # couleur actuelle du bloc (0xRRGGBB)
    stitch_count: int
    bbox_mm: tuple[float, float, float, float]
    length_mm: float

    @property
    def hex(self) -> str:
        return f"#{self.rgb:06X}"


def current_rgb(design: Design, index: int) -> int:
    c = design.colors[index] if index < len(design.colors) else None
    return c.rgb if c is not None else palettes.default_rgb(index)


def parts(design: Design, colors: dict[int, int] | None = None) -> list[ColorPart]:
    """Blocs non vides dans l'ordre de couture. `colors` (facultatif) : couleurs forcées par index."""
    out: list[ColorPart] = []
    for i, blk in enumerate(design.blocks):
        if blk.empty:
            continue
        x0 = y0 = math.inf
        x1 = y1 = -math.inf
        length = 0.0
        for run in blk.runs:
            px = py = None
            for x, y in run:
                x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
                if px is not None:
                    length += math.hypot(x - px, y - py)
                px, py = x, y
        rgb = colors[i] if colors and i in colors else current_rgb(design, i)
        out.append(ColorPart(i, rgb, blk.stitches, (x0 / 10, y0 / 10, x1 / 10, y1 / 10), length / 10))
    return out


class _Index:
    """Grille de segments cousus (coordonnées du dessin d'origine, unité 0,1 mm)."""

    def __init__(self, design: Design) -> None:
        self.segs: list[tuple[float, float, float, float, int]] = []
        self.cells: dict[tuple[int, int], list[int]] = {}
        for i, blk in enumerate(design.blocks):
            for run in blk.runs:
                if len(run) == 1:
                    run = [run[0], run[0]]
                for (ax, ay), (bx, by) in zip(run, run[1:]):
                    n = len(self.segs)
                    self.segs.append((ax, ay, bx, by, i))
                    for c in self._cells(ax, ay, bx, by):
                        self.cells.setdefault(c, []).append(n)

    @staticmethod
    def _cells(ax, ay, bx, by):
        cx0, cx1 = sorted((int(ax // _CELL), int(bx // _CELL)))
        cy0, cy1 = sorted((int(ay // _CELL), int(by // _CELL)))
        if (cx1 - cx0 + 1) * (cy1 - cy0 + 1) <= _MAX_CELLS_PER_SEG:
            return [(cx, cy) for cx in range(cx0, cx1 + 1) for cy in range(cy0, cy1 + 1)]
        steps = max(cx1 - cx0, cy1 - cy0) * 2 + 1
        return list({(int((ax + (bx - ax) * k / steps) // _CELL), int((ay + (by - ay) * k / steps) // _CELL))
                     for k in range(steps + 1)})

    def nearest(self, x: float, y: float, tol: float) -> int | None:
        r = int(tol // _CELL) + 1
        cx, cy = int(x // _CELL), int(y // _CELL)
        seen: set[int] = set()
        best: tuple[float, int] | None = None
        for gx in range(cx - r, cx + r + 1):
            for gy in range(cy - r, cy + r + 1):
                for n in self.cells.get((gx, gy), ()):
                    if n in seen:
                        continue
                    seen.add(n)
                    ax, ay, bx, by, blk = self.segs[n]
                    d = _dist_seg(x, y, ax, ay, bx, by)
                    # égalité : le bloc cousu en dernier est dessiné par-dessus, donc « sous le doigt »
                    if d <= tol and (best is None or d < best[0] - 1e-9 or (abs(d - best[0]) <= 1e-9 and blk > best[1])):
                        best = (d, blk)
        return None if best is None else best[1]


def _dist_seg(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


_cache: dict[int, tuple[weakref.ref, _Index]] = {}


def _index_for(design: Design) -> _Index:
    """Index mis en cache par objet `Design` (ne pas modifier le design après coup)."""
    key = id(design)
    hit = _cache.get(key)
    if hit is not None and hit[0]() is design:
        return hit[1]
    if len(_cache) > 8:
        for k in [k for k, (r, _) in _cache.items() if r() is None]:
            del _cache[k]
        while len(_cache) > 8:
            _cache.pop(next(iter(_cache)))
    idx = _Index(design)
    _cache[key] = (weakref.ref(design), idx)
    return idx


def part_at(design: Design, x_mm: float, y_mm: float, tolerance_mm: float = 1.0, rotation: int = 0) -> int | None:
    """Index du bloc dont un segment COUSU passe le plus près du point (x_mm, y_mm), à `tolerance_mm` près ;
    None si aucun. Le point est exprimé dans le repère du dessin AFFICHÉ (tourné de `rotation` quarts de
    tour horaires, comme `rotate_design`) ; Y vers le bas. Index spatial en cache : un clic coûte quelques
    cases, pas un balayage de tous les points."""
    if design.bounds is None or tolerance_mm < 0:
        return None
    x, y = x_mm * 10.0, y_mm * 10.0
    q = normalize_turns(rotation)
    if q:
        b = design.bounds
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        x, y = rotate_point(x, y, cx, cy, -q)
    return _index_for(design).nearest(x, y, tolerance_mm * 10.0)


def _fade(rgb: int, amount: float = 0.72) -> int:
    r, g, b = (rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255
    f = lambda c: round(c + (236 - c) * amount)       # noqa: E731 - vers un gris très clair
    return (f(r) << 16) | (f(g) << 8) | f(b)


def render_parts(design: Design, colors_by_index: dict[int, int] | None, size_px: int = 256,
                 rotation: int = 0, highlight: int | None = None) -> Image.Image | None:
    """Image RGBA (fond transparent) du motif tourné de `rotation` quarts de tour, chaque bloc dans la
    couleur de `colors_by_index` (sinon sa couleur actuelle). Avec `highlight` (index de bloc) : les autres
    blocs sont éclaircis et le bloc est cerclé d'un halo ambre. None si rien à dessiner."""
    if design.bounds is None:
        return None
    colors_by_index = colors_by_index or {}
    d = rotate_design(design, rotation) if normalize_turns(rotation) else design
    cols = [colors_by_index.get(i, current_rgb(design, i)) for i in range(len(d.blocks))]
    if highlight is None or not 0 <= highlight < len(d.blocks) or d.blocks[highlight].empty:
        return render_design(d, cols, size_px)
    base = render_design(d, [_fade(c) for c in cols], size_px)
    if base is None:
        return None
    from core.formats.design import Block
    only = Design(blocks=[blk if i == highlight else Block() for i, blk in enumerate(d.blocks)],
                  stitch_count=d.stitch_count, bounds=d.bounds, colors=d.colors, format=d.format)
    top = render_design(only, cols, size_px)             # mêmes bornes : même transformation, même taille
    if top is None or top.size != base.size:
        return base
    alpha = top.getchannel("A")
    halo_a = alpha.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(2))
    halo = Image.new("RGBA", base.size, (255, 176, 0, 0))
    halo.putalpha(halo_a.point(lambda v: min(255, v * 2)))
    base.alpha_composite(halo)
    base.alpha_composite(top)
    return base
