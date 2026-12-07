"""Rotation d'un motif par quarts de tour horaires (sans miroir), sans Qt.

Convention : repère écran (X vers la droite, Y vers le BAS, unité 0,1 mm), rotation de 90° HORAIRE à
l'écran par quart de tour : (x, y) -> (cx - (y - cy), cy + (x - cx)). Le haut du motif passe à droite
(1 quart), en bas (2) ou à gauche (3). Centre de rotation = centre de la boîte des points cousus.

- `rotate_design` : transforme un `Design` en mémoire (même centre, dimensions échangées pour 1 et 3).
- `rotated_exp_bytes` : produit l'EXP tourné (octets) pour l'envoi et le VÉRIFIE par relecture. Le
  fichier source n'est jamais ouvert en écriture. Les sauts, coupes et changements de couleur sont
  conservés ; le dessin est recentré sur l'origine par `bernina_export.build_exp` comme tout EXP produit.
  Les coordonnées tournent autour d'un centre ENTIER : aucune erreur d'arrondi, aucun point déplacé.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path

from core.i18n import tr
from core.formats.design import Block, Design
from core.formats.exp import exp_to_pattern, parse_exp
from core.formats.reader import MAX_FILE_SIZE, read_design

TOLERANCE_MM = 1.0          # dimensions relues vs attendues (identique à transfer.DIM_TOLERANCE_MM)
_POINT_TOL = 1.0            # 0,1 mm : écart toléré par point après relecture (arrondis entiers : 0 attendu)


class RotationError(Exception):
    """Rotation impossible ou résultat non conforme (message en français)."""


@dataclass(frozen=True)
class RotationReport:
    quarter_turns: int
    stitches_source: int
    stitches_out: int
    blocks_source: int
    blocks_out: int
    size_mm_source: tuple[float, float]         # (largeur, hauteur)
    size_mm_expected: tuple[float, float]
    size_mm_out: tuple[float, float]
    bytes_len: int
    max_point_error: float = 0.0                # 0,1 mm, pire écart point à point après relecture
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:                       # un rapport n'existe que pour un résultat vérifié
        return True


def normalize_turns(quarter_turns: int) -> int:
    return int(quarter_turns) % 4


def _rot(x: float, y: float, cx: float, cy: float, q: int) -> tuple[float, float]:
    dx, dy = x - cx, y - cy
    if q == 1:
        return cx - dy, cy + dx
    if q == 2:
        return cx - dx, cy - dy
    if q == 3:
        return cx + dy, cy - dx
    return x, y


def rotate_point(x: float, y: float, cx: float, cy: float, quarter_turns: int) -> tuple[float, float]:
    """Point (0,1 mm) tourné autour de (cx, cy)."""
    return _rot(x, y, cx, cy, normalize_turns(quarter_turns))


def _center(design: Design) -> tuple[float, float]:
    if design.bounds is None:
        return 0.0, 0.0
    b = design.bounds
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def rotate_design(design: Design, quarter_turns: int) -> Design:
    """Copie tournée de `design` (90° horaire par quart ; centre conservé ; largeur/hauteur échangées pour
    1 et 3). Aucun point perdu ; `design` n'est pas modifié. 0 quart : copie indépendante identique."""
    q = normalize_turns(quarter_turns)
    cx, cy = _center(design)
    blocks: list[Block] = []
    bounds = None
    for blk in design.blocks:
        runs = [[_rot(x, y, cx, cy, q) for x, y in run] for run in blk.runs]
        blocks.append(Block(runs, blk.stitches))
        for run in runs:
            for x, y in run:
                bounds = (x, y, x, y) if bounds is None else (
                    min(bounds[0], x), min(bounds[1], y), max(bounds[2], x), max(bounds[3], y))
    return replace(design, blocks=blocks, bounds=bounds, colors=list(design.colors),
                   warnings=list(design.warnings))


def expected_size_mm(width_mm: float, height_mm: float, quarter_turns: int) -> tuple[float, float]:
    """Dimensions après rotation (échangées pour 1 et 3)."""
    return (height_mm, width_mm) if normalize_turns(quarter_turns) % 2 else (width_mm, height_mm)


def _rotate_pattern(pattern, q: int):
    """Tourne en place les points d'un `pyembroidery.EmbPattern` autour du centre ENTIER des points cousus."""
    import pyembroidery as pe
    xs, ys = [], []
    for x, y, cmd in pattern.stitches:
        c = cmd & pe.COMMAND_MASK
        if c == pe.END:
            break
        if c == pe.STITCH:
            xs.append(x)
            ys.append(y)
    if not xs:
        raise RotationError(tr("Aucun point cousu à tourner."))
    cx, cy = round((min(xs) + max(xs)) / 2), round((min(ys) + max(ys)) / 2)
    for s in pattern.stitches:
        s[0], s[1] = _rot(s[0], s[1], cx, cy, q)
    return pattern


def rotated_exp_from_bytes(data: bytes, quarter_turns: int, *, design: Design | None = None
                           ) -> tuple[bytes, RotationReport]:
    """Comme `rotated_exp_bytes` pour un EXP déjà en mémoire. `design` : relecture déjà faite (facultatif)."""
    src = design if design is not None else parse_exp(data)
    return _rotate_and_check(exp_to_pattern(data), src, quarter_turns)


def rotated_exp_bytes(source_path: str | os.PathLike, quarter_turns: int) -> tuple[bytes, RotationReport]:
    """EXP tourné (octets) du motif `source_path` (EXP ou autre format lisible), vérifié par relecture :
    mêmes nombres de points et de blocs, tous les points à leur place, dimensions = attendues (±1 mm).
    Lève `RotationError` sinon. Le fichier source n'est ouvert qu'en lecture."""
    p = Path(source_path)
    try:
        if p.stat().st_size > MAX_FILE_SIZE:
            raise RotationError(tr("Fichier trop volumineux."))
        if p.suffix.lower() == ".exp":
            data = p.read_bytes()
            return rotated_exp_from_bytes(data, quarter_turns)
    except OSError as exc:
        raise RotationError(tr("Fichier illisible : {reason}", reason=exc.strerror or exc)) from exc
    design = read_design(p)
    if not design.ok:
        raise RotationError(tr("Motif illisible : {reason}", reason=design.error))
    try:
        import pyembroidery
        pattern = pyembroidery.read(str(p))
    except Exception as exc:  # noqa: BLE001
        raise RotationError(tr("Motif illisible : {reason}", reason=type(exc).__name__)) from exc
    if pattern is None:
        raise RotationError(tr("Motif illisible : format corrompu ou non pris en charge."))
    return _rotate_and_check(pattern, design, quarter_turns)


def _rotate_and_check(pattern, source: Design, quarter_turns: int) -> tuple[bytes, RotationReport]:
    from core.bernina_export import BerninaExportError, build_exp
    q = normalize_turns(quarter_turns)
    if not source.ok:
        raise RotationError(tr("Motif illisible : {reason}", reason=source.error))
    if source.bounds is None or source.stitch_count <= 0:
        raise RotationError(tr("Motif vide : rien à tourner."))
    _rotate_pattern(pattern, q)
    try:
        build = build_exp(pattern)
    except BerninaExportError as exc:
        raise RotationError(str(exc)) from exc
    data = build.data
    back = parse_exp(data)
    if not back.ok:
        raise RotationError(tr("Contrôle de l'EXP tourné : {detail}", detail=back.error))
    if back.warnings:
        raise RotationError(tr("Contrôle de l'EXP tourné : {detail}", detail=" ".join(back.warnings)))
    if back.stitch_count != source.stitch_count:
        raise RotationError(tr("Contrôle de l'EXP tourné : {got} points au lieu de {expected} (points perdus ou ajoutés).",
                            got=back.stitch_count, expected=source.stitch_count))
    if len(back.blocks) != len(source.blocks):
        raise RotationError(tr("Contrôle de l'EXP tourné : nombre de blocs de couleur différent."))
    sw, sh = source.width_mm, source.height_mm
    exp_w, exp_h = expected_size_mm(sw, sh, q)
    bw, bh = back.width_mm, back.height_mm
    if abs(bw - exp_w) > TOLERANCE_MM or abs(bh - exp_h) > TOLERANCE_MM:
        raise RotationError(tr("Contrôle de l'EXP tourné : dimensions {w} x {h} mm au lieu de {ew} x {eh} mm.",
                            w=f"{bw:.1f}", h=f"{bh:.1f}", ew=f"{exp_w:.1f}", eh=f"{exp_h:.1f}"))
    # Points un à un : source tournée autour de son centre puis translatée du même vecteur que la boîte.
    ref = rotate_design(source, q)
    dx = (back.bounds[0] + back.bounds[2]) / 2 - (ref.bounds[0] + ref.bounds[2]) / 2
    dy = (back.bounds[1] + back.bounds[3]) / 2 - (ref.bounds[1] + ref.bounds[3]) / 2
    worst = 0.0
    for i, (a, b) in enumerate(zip(ref.blocks, back.blocks)):
        pa = [pt for run in a.runs for pt in run]
        pb = [pt for run in b.runs for pt in run]
        if len(pa) != len(pb):
            raise RotationError(tr("Contrôle de l'EXP tourné : bloc {block} : {got} points au lieu de {expected}.",
                                    block=i + 1, got=len(pb), expected=len(pa)))
        for (ax, ay), (bx, by) in zip(pa, pb):
            err = max(abs(ax + dx - bx), abs(ay + dy - by))
            worst = max(worst, err)
            if err > _POINT_TOL:
                raise RotationError(tr("Contrôle de l'EXP tourné : point déplacé dans le bloc {block}.", block=i + 1))
    rep = RotationReport(q, source.stitch_count, back.stitch_count, len(source.blocks), len(back.blocks),
                         (sw, sh), (exp_w, exp_h), (bw, bh), len(data), worst, tuple(source.warnings))
    return data, rep
