"""Chaîne complète : image -> régions vectorielles -> points de broderie."""
from __future__ import annotations

import logging
import math
import os

import pyembroidery as pe
from PIL import Image
from pyembroidery import EmbPattern, EmbThread

from core.atelier.digitize import trace
from core.atelier.digitize.bezier import fit_cubic, flatten, simplify
from core.atelier.digitize.fill import running, tatami
from core.atelier.digitize.params import DigitizeParams, OpenRing, PathSource, Pt, Region, VectorSource
from core.atelier.digitize.quantize import quantize
from core.i18n import tr

log = logging.getLogger(__name__)
on_fallback = None      # appelé (depuis n'importe quel fil) avec le message d'erreur quand ZigZag échoue et que le moteur interne prend le relais
TRIM_MM = 2.0          # saut plus long : coupe du fil
UNDERLAY_MM = 2.5      # écart des rangées de sous-couche


def vectorize(img: "Image.Image | str | os.PathLike", params: DigitizeParams) -> VectorSource:
    """Quantifie, trace et ajuste des Bézier ; ValueError si aucune forme. Coordonnées en mm (origine = coin de l'image)."""
    path = ""
    if not isinstance(img, Image.Image):
        path = os.fspath(img)
        with Image.open(path) as f:
            img = f.copy()
    labels, palette, mmpp = quantize(img, params)
    s = min(1.0, max(0.0, params.smoothing))
    tol_px, err_mm = 0.6 + 1.4 * s, (0.3 + 0.7 * s) * mmpp
    min_px = params.min_area_mm2 / (mmpp * mmpp)
    regions: list[Region] = []
    for lab, rgb in enumerate(palette):
        for loops in trace.shapes(labels == lab):
            holes = [h for h in loops[1:] if -trace.area(h) >= min_px]
            if trace.area(loops[0]) + sum(trace.area(h) for h in holes) < min_px:
                continue
            curves = []
            for loop in [loops[0]] + holes:
                pts = [(x * mmpp, y * mmpp) for x, y in simplify(loop, tol_px)]
                curves.append(fit_cubic(pts, err_mm))
            if not curves[0]:
                continue
            curves = [c for c in curves if c]
            regions.append(Region(rgb, [flatten(c) for c in curves], curves))
    if not regions:
        raise ValueError(tr("Aucune forme détectée dans l'image."))
    return VectorSource(path, params, regions)


def _travel(pat: EmbPattern, cur: tuple[float, float] | None, to: tuple[float, float]) -> None:
    if cur is None or math.dist(cur, to) > 0.01:
        if cur is not None and math.dist(cur, to) > TRIM_MM * 10:
            pat.add_command(pe.TRIM)
        pat.add_stitch_absolute(pe.JUMP, *to)


def _assemble(shapes: list[tuple[int, list[list[Pt]]]], p: DigitizeParams, opts: dict | None = None) -> EmbPattern:
    """ZigZag d'abord, repli sur le moteur interne (binaire absent ou en erreur) ; `opts["strict"]` : ZigzagError au lieu du repli."""
    from core.atelier import zigzag
    strict = bool(opts and opts.get("strict"))
    if zigzag.available():
        try:
            return zigzag.shapes_to_pattern(shapes, p, opts=opts)
        except zigzag.ZigzagError as e:
            if strict:
                raise
            log.warning("ZigZag a échoué, moteur interne : %s", e)
            if on_fallback is not None:
                on_fallback(str(e))
    elif strict:
        raise zigzag.ZigzagError("moteur ZigZag indisponible")
    return _assemble_internal(shapes, p)


def _run_open(poly: list[Pt], step: float) -> list[Pt]:
    """Trait ouvert au point droit : sommets conservés, arêtes subdivisées, sans retour au départ."""
    out: list[Pt] = []
    for a, b in zip(poly, poly[1:]):
        n = max(1, math.ceil(math.dist(a, b) / step))
        out += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]
    return out + poly[-1:]


def _assemble_internal(shapes: list[tuple[int, list[list[Pt]]]], p: DigitizeParams) -> EmbPattern:
    """Points par forme (rgb, contours) dans l'ordre donné : sous-couche, remplissage, contour ; centré sur l'origine, 0,1 mm."""
    xs = [x for _, rr in shapes for ring in rr for x, _ in ring]
    ys = [y for _, rr in shapes for ring in rr for _, y in ring]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    pat = EmbPattern()
    cur: tuple[float, float] | None = None
    last: int | None = None
    for rgb, rr in shapes:
        if rgb != last:
            if last is not None:
                pat.add_command(pe.COLOR_CHANGE)
            t = EmbThread()
            t.color = rgb
            pat.add_thread(t)
            last = rgb
        shifted = [[(x - cx, y - cy) for x, y in ring] for ring in rr if not isinstance(ring, OpenRing)]
        opened = [[(x - cx, y - cy) for x, y in ring] for ring in rr if isinstance(ring, OpenRing)]
        lines: list[list[tuple[float, float]]] = []
        if shifted and p.underlay:
            lines += tatami(shifted, p.fill_angle + 90, UNDERLAY_MM, p.stitch_mm, -p.pull_comp_mm)
        if shifted:
            lines += tatami(shifted, p.fill_angle, p.density_mm, p.stitch_mm, p.pull_comp_mm)
        if p.outline:
            lines += [running(ring, p.stitch_mm) for ring in shifted]
        lines += [_run_open(ring, p.stitch_mm) for ring in opened]       # un trait ouvert ne se remplit pas : toujours au point droit
        for line in lines:
            pts = [(x * 10, y * 10) for x, y in line]
            _travel(pat, cur, pts[0])
            for q in pts:
                pat.add_stitch_absolute(pe.STITCH, *q)
            cur = pts[-1]
    pat.add_command(pe.END)
    return pat


def stitch(source: VectorSource, opts: dict | None = None) -> EmbPattern:
    """Points par région dans l'ordre de la palette."""
    return _assemble([(r.rgb, [flatten(b) for b in r.beziers]) for r in source.regions], source.params, opts)


def stitch_polygons(polys: list[list[Pt]], params: DigitizeParams, rgb: int, opts: dict | None = None) -> EmbPattern:
    """Remplit des contours (mm, Y vers le bas ; règle pair-impair : les trous sont respectés) d'un seul fil ; ValueError si vide."""
    rings = [r for r in polys if len(r) >= 3]
    if not rings:
        raise ValueError(tr("Aucune forme à remplir."))
    return _assemble([(rgb, rings)], params, opts)


def stitch_path(src: PathSource, opts: dict | None = None) -> EmbPattern:
    """Points d'un objet tracé : aplatit les cubiques puis assemble ; ValueError si vide."""
    rings = src.rings()
    if not rings:
        raise ValueError(tr("Aucune forme à remplir."))
    return _assemble([(src.rgb, rings)], src.params, opts)


def digitize(img: "Image.Image | str | os.PathLike", params: DigitizeParams) -> tuple[VectorSource, EmbPattern]:
    src = vectorize(img, params)
    return src, stitch(src)
