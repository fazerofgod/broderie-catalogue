"""Mise à l'échelle d'un objet (sans Qt) : régénération des points (vectoriel, lettrage) ou mise à l'échelle des points."""
from __future__ import annotations

import math
from dataclasses import replace

import pyembroidery as pe
from pyembroidery import EmbPattern

from core.atelier.digitize import LetteringSource, Region, VectorSource, stitch, stitch_polygons
from core.atelier.document import StitchObject, _copy, _pos

MAX_STITCH_MM = 12.1       # au-delà, un point est coupé en deux ou plus
MIN_STITCH_MM = 0.3        # en deçà, un point est supprimé
PLAIN_LIMIT = 0.2          # fichier de points : ±20 % autour de l'original
SOURCE_RANGE = (0.1, 10.0)  # vectoriel et lettrage : bornes de sécurité


def size(obj: StitchObject) -> tuple[float, float]:
    """Largeur et hauteur du motif non transformé, en 0,1 mm."""
    pts = _pos(obj.pattern)
    if not pts:
        return (0.0, 0.0)
    xs, ys = zip(*pts)
    return (max(xs) - min(xs), max(ys) - min(ys))


def scale_pattern(pat: EmbPattern, k: float) -> EmbPattern:
    """Coordonnées × k ; points > 12,1 mm coupés en parts égales, points < 0,3 mm supprimés (sauf le dernier d'un tracé)."""
    out = EmbPattern()
    out.threadlist = _copy(pat).threadlist
    prev: tuple[float, float, int] | None = None       # dernier point écrit (x, y, commande)
    sts = pat.stitches
    for i, (x, y, cmd) in enumerate(sts):
        x, y, c = x * k, y * k, cmd & pe.COMMAND_MASK
        if c == pe.STITCH and prev is not None and prev[2] == pe.STITCH:
            d = math.dist((x, y), prev[:2])
            # un point court avant un saut, une coupe, un changement de couleur ou la fin (nouage) est conservé
            if d < MIN_STITCH_MM * 10 and i + 1 < len(sts) and sts[i + 1][2] & pe.COMMAND_MASK == pe.STITCH:
                continue
            n = math.ceil(d / (MAX_STITCH_MM * 10))
            for i in range(1, n):
                out.stitches.append([prev[0] + (x - prev[0]) * i / n, prev[1] + (y - prev[1]) * i / n, cmd])
        out.stitches.append([x, y, cmd])
        prev = (x, y, c)
    return out


def scale_source(src, k: float):
    """Copie de la source à l'échelle k (mm × k) ; les paramètres en mm (densité…) restent inchangés."""
    def pts(ring):
        return [(x * k, y * k) for x, y in ring]
    if isinstance(src, LetteringSource):
        return replace(src, height_mm=src.height_mm * k, arc_mm=src.arc_mm * k, rings=[pts(r) for r in src.rings])
    regions = [Region(r.rgb, [pts(c) for c in r.contours], [[tuple(pts(list(cu))) for cu in b] for b in r.beziers])
               for r in src.regions]
    return replace(src, params=replace(src.params, width_mm=src.params.width_mm * k), regions=regions)


def apply_scale(obj: StitchObject, target: float) -> bool:
    """Amène l'objet au facteur cumulé `target` ; True si la valeur demandée a été ramenée dans les bornes."""
    plain = not isinstance(obj.source, (VectorSource, LetteringSource))
    lo, hi = (1 - PLAIN_LIMIT, 1 + PLAIN_LIMIT) if plain else SOURCE_RANGE
    new = min(hi, max(lo, target))
    clamped = abs(new - target) > 1e-9
    if abs(new - obj.scale) < 1e-9:
        return clamped
    threads = [t.color for t in obj.pattern.threadlist]         # couleurs courantes : la régénération repart des anciennes
    if plain:
        if obj.base is None:
            obj.base = _copy(obj.pattern)
        obj.pattern = _copy(obj.base) if abs(new - 1.0) < 1e-9 else scale_pattern(obj.base, new)
    else:
        obj.source = scale_source(obj.source, new / obj.scale)
        s = obj.source
        obj.pattern = stitch_polygons(s.rings, s.params, s.rgb) if isinstance(s, LetteringSource) else stitch(s)
    if len(obj.pattern.threadlist) == len(threads):              # structure de blocs inchangée : couleurs conservées
        for t, c in zip(obj.pattern.threadlist, threads):
            t.color = c
        if isinstance(obj.source, LetteringSource):
            obj.source.rgb = threads[0]
    obj.scale = new
    return clamped
